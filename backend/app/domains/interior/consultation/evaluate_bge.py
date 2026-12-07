"""Compare locked, unseen furniture questions with identical candidate documents and ranking."""

import argparse
import json
import unicodedata
from contextlib import closing
from pathlib import Path
from statistics import mean

from qdrant_client import QdrantClient

from app.rag.dual_adapter_dpr import DualAdapterDPR
from app.rag.embeddings import LocalEmbedder
from app.rag.qdrant_store import QdrantStore
from app.rag.reranker import create_reranker

from . import bge
from .benchmark import SEARCH_FILTERS
from .encoder import open_encoder
from .retrieval import (
    COLLECTION,
    DEFAULT_CARDS,
    DEFAULT_MODEL_CACHE,
    DEFAULT_SUPPLEMENT,
    _load_points,
)
from .train_bge import rows

DATA = DEFAULT_CARDS.parent
HOLDOUT = DATA / "bge_m3_holdout.jsonl"
HOLDOUT_SHA = "8a6bf1bce7093f149a9668288a6e6fe29448bec1d06609bc930f1dccbfa4eca2"
DPR = bge.CHECKPOINT.parents[1] / "interior_dpr_condition_v2/dpr_minilm_dual.npz"
PREVIEW_DPR = (
    DATA.parent / "staging/2026-12-03-official-knowledge/interior_dpr_blind/consultation-dpr.npz"
)


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def unseen():
    if bge.digest(HOLDOUT) != HOLDOUT_SHA:
        raise ValueError("사전에 고정한 평가 파일이 변경되었습니다.")
    evaluation = rows(HOLDOUT)
    questions = {normalized(row["question"]) for row in evaluation}
    if len(questions) != len(evaluation):
        raise ValueError("중복 평가 질문")
    prior_files = [
        *DATA.glob("consultation_*.jsonl"),
        *(DATA / "contrast_v2").glob("*.jsonl"),
        *(DATA.parent / "training/interior_finetune_v2").glob("*.jsonl"),
        *PREVIEW_DPR.parents[1].glob("interior*/*.jsonl"),
        DATA.parents[2] / "docs/김경민/파인튜닝데이터/기존_질문별_기록.jsonl",
    ]
    for path in prior_files:
        for row in rows(path):
            texts = [row.get("question", ""), row.get("query", ""), *row.get("turns", [])]
            if any(normalized(t) in questions for t in texts if isinstance(t, str)):
                raise ValueError(f"과거 질문과 중복: {path.name}")
    return evaluation


def score(points, evaluation, encoder, schema):
    ids = {
        p.payload["chunk_key"] for p in points if p.payload["metadata"]["category"] == "침실 상담"
    }
    reranker = create_reranker("lexical")
    ranked = {"dense": [], "hybrid_lexical": []}
    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, COLLECTION, model_schema=schema)
        store.upsert(points, encoder.embed_documents(p.payload["chunk_text"] for p in points))
        for row in evaluation:
            query = row["question"]
            vector = encoder.embed_query(query)
            for key, mode in (("dense", "vector"), ("hybrid_lexical", "hybrid")):
                hits = store.search(
                    query, vector, mode=mode, filters=SEARCH_FILTERS, limit=max(12, len(ids))
                )
                payloads = [hit.payload for hit in hits]
                if mode == "hybrid":
                    payloads = reranker.rerank(query, payloads)
                ranking = [p["chunk_key"] for p in payloads]
                if set(ranking) != ids or not set(row["gold"]) <= ids:
                    raise ValueError("모델별 검색 후보나 정답 범위 불일치")
                rank = min(ranking.index(k) + 1 for k in row["gold"])
                ranked[key].append({"top3": ranking[:3], "gold_rank": rank})
    return {
        key: {
            "top1": sum(r["gold_rank"] == 1 for r in values),
            "hit_at_3": sum(r["gold_rank"] <= 3 for r in values),
            "mrr": mean(1 / r["gold_rank"] for r in values),
            "questions": values,
        }
        for key, values in ranked.items()
    }


def evaluate(python):
    evaluation = unseen()
    points = _load_points(DEFAULT_CARDS, DEFAULT_SUPPLEMENT)
    results = {}
    with open_encoder(DEFAULT_MODEL_CACHE, python, model="minilm") as (encoder, _):
        for name, path in (("condition_dpr", DPR), ("preview_consultation_dpr", PREVIEW_DPR)):
            model = DualAdapterDPR.load(path, embedder=encoder)
            schema = {**LocalEmbedder.profile.model_schema(), "checkpoint_sha256": bge.digest(path)}
            results[name] = {"model": schema, **score(points, evaluation, model, schema)}
    for model in ("bge-base", "bge-trained"):
        schema = bge.model_schema(bge.V1_CHECKPOINT)
        if model == "bge-base":
            del schema["checkpoint_sha256"]
        with open_encoder(
            DEFAULT_MODEL_CACHE, python, model="bge-v1" if model == "bge-trained" else model
        ) as (encoder, _):
            results[model] = {"model": schema, **score(points, evaluation, encoder, schema)}
    report = {
        "holdout_sha256": HOLDOUT_SHA,
        "questions": len(evaluation),
        "indexed_cards": len(points),
        "corpus_sha256": {p.name: bge.digest(p) for p in (DEFAULT_CARDS, DEFAULT_SUPPLEMENT)},
        "results": results,
    }
    (bge.V1_CHECKPOINT.parent / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n")
    for name, model in results.items():
        print(
            name,
            {
                m: {k: v for k, v in model[m].items() if k != "questions"}
                for m in ("dense", "hybrid_lexical")
            },
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoder-python", type=Path)
    evaluate(parser.parse_args().encoder_python)
