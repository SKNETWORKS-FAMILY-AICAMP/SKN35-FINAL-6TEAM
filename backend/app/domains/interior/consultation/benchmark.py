"""Compare furniture retrieval methods on the validation split."""

import argparse
import json
import platform
import sys
from contextlib import closing
from functools import partialmethod
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

from app.rag.embeddings import DIMENSION, MODEL_NAME, MODEL_REVISION, TOKEN_LIMIT, LocalEmbedder

if __package__:
    from .encoder import open_encoder, worker
else:
    # The original standalone worker command also runs on an older ONNX interpreter.
    from encoder import open_encoder, worker

TOP_K = 3
SEARCH_FILTERS = {"category": "침실 상담", "verification_status": "source_checked"}


def card_rank(keys, ids):
    return next((rank for rank, key in enumerate(keys, start=1) if key in ids), None)


class TracedRetriever:
    def __init__(self, retriever, store):
        self.retriever = retriever
        self.store = store
        self.calls = []

    def product_cards(self, topic):
        return self.retriever.product_cards(topic)

    def search(self, query, *, topics, limit):
        evidence = self.retriever.search(query, topics=topics, limit=limit)
        candidates = self.store.evidence_points({**SEARCH_FILTERS, "topic": topics})
        self.calls.append(
            {
                "topics": topics,
                "candidate_count": len(candidates),
                "limit": limit,
                "card_ids": [card.key for card in evidence],
            }
        )
        return evidence


def make_retrievers(client, collection, encoder, *, model_schema=None):
    from app.domains.interior.consultation.retrieval import ConsultationRetriever
    from app.rag.qdrant_store import QdrantStore

    class DenseStore(QdrantStore):
        search = partialmethod(QdrantStore.search, mode="vector")

    store = QdrantStore(client, collection, model_schema=model_schema)
    dense_store = DenseStore(client, collection, model_schema=model_schema)
    return {
        "keyword": (ConsultationRetriever(store, None), store),
        "dense": (ConsultationRetriever(dense_store, encoder), dense_store),
        "hybrid": (ConsultationRetriever(store, encoder), store),
    }


def measure_retrievers(rows, pool, retrievers):
    from app.domains.interior.consultation.layout import parse_plan
    from app.domains.interior.consultation.service import consult

    questions = []
    for row in rows:
        negative = row["negative"]
        labels = set(row["gold"])
        if negative:
            labels.add(negative)
        if not labels <= set(pool):
            raise ValueError(f"Unknown search label for {row['id']}.")
        plan = parse_plan(row["layout"]) if "layout" in row else None
        methods = {}
        for method, (retriever, store) in retrievers.items():
            keys = [card.key for card in retriever.search(row["question"], limit=len(pool))]
            state = None
            turns = []
            for turn in row["turns"]:
                trace = TracedRetriever(retriever, store)
                reply = consult(turn, retriever=trace, state=state, plan=plan)
                state = reply.state
                turns.append(
                    {
                        "status": reply.status,
                        "room_mm": state.room_mm,
                        "bed_mm": state.bed_mm,
                        "desk_mm": state.desk_mm,
                        "layout_status": reply.layout_check.status if reply.layout_check else None,
                        "sources_in_display_order": [card.key for card in reply.sources],
                        "topic_searches": trace.calls,
                        "text": reply.text,
                    }
                )
            methods[method] = {
                "ranked_card_ids": keys,
                "top_3": keys[:TOP_K],
                "first_gold_rank": card_rank(keys, row["gold"]),
                "negative_rank": card_rank(keys, [negative]) if negative else None,
                "consultation_turns": turns,
            }
        questions.append(
            {
                "id": row["id"],
                "question": row["question"],
                "evaluation_kind": row["evaluation_kind"],
                "gold": row["gold"],
                "negative": negative,
                "expected_behavior": row["expected_behavior"],
                "methods": methods,
            }
        )

    ranked = [row for row in questions if row["gold"]]
    if not ranked:
        raise ValueError("Evaluation data has no row with a ranked gold card.")
    metrics = {}
    for method in retrievers:
        ranks = [row["methods"][method]["first_gold_rank"] for row in ranked]
        metrics[method] = {}
        for k in (1, TOP_K):
            hits = sum(rank is not None and rank <= k for rank in ranks)
            metrics[method][f"hit_at_{k}"] = {
                "hits": hits,
                "questions": len(ranked),
                "rate": hits / len(ranked),
            }
    return questions, metrics


def evaluate(cards_path, validation_path, index_path, encoder):
    # The model worker only needs app.rag.embeddings and can use an older interpreter.
    from qdrant_client import QdrantClient

    from app.domains.interior.consultation.retrieval import COLLECTION, _load_points, index_cards
    from app.rag.training import read_questions

    rows = read_questions(validation_path, allow_empty_gold=True)
    points = _load_points(cards_path)
    token_report = encoder.token_report(
        {row["id"]: {"chunk_text": row["question"]} for row in rows}
    )
    if token_report["truncated_count"]:
        raise ValueError("Validation questions exceed the MiniLM input limit.")
    count = index_cards(
        cards_path, index_path, encoder, model_schema=LocalEmbedder.profile.model_schema()
    )
    if count != len(points):
        raise ValueError("Temporary collection size does not match the cards file.")
    with closing(QdrantClient(path=str(index_path))) as client:
        retrievers = make_retrievers(client, COLLECTION, encoder)
        store = retrievers["hybrid"][1]
        pool = sorted(point.payload["chunk_key"] for point in store.evidence_points(SEARCH_FILTERS))
        questions, metrics = measure_retrievers(rows, pool, retrievers)
    return {
        "inputs_sha256": {
            path.name: sha256(path.read_bytes()).hexdigest()
            for path in (cards_path, validation_path)
        },
        "collection": COLLECTION,
        "indexed_cards": count,
        "filters": SEARCH_FILTERS,
        "candidate_card_ids": pool,
        "ranking_limit": len(pool),
        "top_k": TOP_K,
        "methods": {
            "keyword": "Consultation Python BM25 keyword fallback",
            "dense": "Qdrant cosine over base MiniLM embeddings",
            "hybrid": "Qdrant RRF combining base MiniLM dense and Qdrant lexical sparse",
        },
        "query_tokens": token_report,
        "model": {
            "name": MODEL_NAME,
            "revision": MODEL_REVISION,
            "dimensions": DIMENSION,
            "token_limit": TOKEN_LIMIT,
        },
        "metrics": metrics,
        "questions": questions,
    }


def main():
    from tempfile import TemporaryDirectory

    from app.domains.interior.consultation.retrieval import DEFAULT_CARDS, DEFAULT_MODEL_CACHE

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=Path, default=DEFAULT_CARDS)
    parser.add_argument(
        "--validation", type=Path, default=DEFAULT_CARDS.with_name("consultation_validation.jsonl")
    )
    parser.add_argument("--model-cache", type=Path, default=DEFAULT_MODEL_CACHE)
    parser.add_argument("--encoder-python", type=Path, help="Python with an existing ONNX Runtime")
    args = parser.parse_args()
    with (
        TemporaryDirectory(prefix="interior-baseline-") as scratch,
        open_encoder(args.model_cache, args.encoder_python, model="minilm") as (encoder, info),
    ):
        result = evaluate(args.cards, args.validation, Path(scratch) / "index", encoder)
    result["runtime"] = {
        "ranking_python": platform.python_version(),
        "qdrant_client": version("qdrant-client"),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "encoder": info,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--encode-worker"]:
        worker(Path(sys.argv[2]))
    else:
        main()
