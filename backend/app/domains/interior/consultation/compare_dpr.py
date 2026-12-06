"""Build a separate furniture DPR index and compare it on the locked final split."""

import argparse
import json
import platform
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from os import link
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from qdrant_client import QdrantClient

from app.domains.interior.consultation.benchmark import (
    SEARCH_FILTERS,
    TOP_K,
    make_retrievers,
    measure_retrievers,
    open_encoder,
)
from app.domains.interior.consultation.retrieval import (
    COLLECTION,
    DEFAULT_CARDS,
    DEFAULT_INDEX,
    DEFAULT_MODEL_CACHE,
    _load_points,
)
from app.domains.interior.consultation.train_dpr import (
    CHECKPOINT_NAME,
    DEFAULT_OUTPUT,
    REPORT_NAME,
    digest,
)
from app.rag.dual_adapter_dpr import DualAdapterDPR, unit_features
from app.rag.embeddings import DIMENSION, MODEL_NAME, MODEL_REVISION, TOKEN_LIMIT
from app.rag.qdrant_store import QdrantStore
from app.rag.training import read_questions

CANDIDATE_COLLECTION = "buildwise_interior_consultation_dpr"


def verify_collection(client, store, points, vectors):
    expected = {str(point.id): point.payload for point in points}
    actual = {str(point.id): point.payload for point in store.evidence_points(None)}
    count = client.count(store.collection, exact=True).count
    if actual != expected or count != len(expected):
        raise ValueError(f"Persisted cards differ from the source in {store.collection}.")
    records, cursor = client.scroll(
        store.collection, limit=count, with_payload=False, with_vectors=["dense"]
    )
    by_id = {str(record.id): record.vector["dense"] for record in records}
    if cursor is not None or by_id.keys() != expected.keys():
        raise ValueError(f"Persisted vector IDs differ from the source in {store.collection}.")
    np.testing.assert_allclose(
        np.asarray([by_id[str(point.id)] for point in points]),
        unit_features(vectors),
        atol=1e-6,
        rtol=1e-6,
    )
    return count


def verify_schema_rejection(store):
    try:
        store.evidence_points(None)
    except ValueError as error:
        if "Incompatible model or vector configuration" in str(error):
            return
        raise
    raise ValueError("Qdrant accepted an incompatible encoder schema.")


def build_candidate(path, schema, points, vectors):
    if path.exists():
        if not (path / "meta.json").is_file():
            raise ValueError(f"Candidate path already exists outside a Qdrant index: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".interior-candidate-", dir=path.parent) as scratch:
        staged = Path(scratch) / "index"
        with closing(QdrantClient(path=str(staged))) as client:
            store = QdrantStore(client, CANDIDATE_COLLECTION, model_schema=schema)
            if any(store.upsert(points, vectors) != len(points) for _ in range(2)):
                raise ValueError("Candidate upserts must retain one point per card.")
        with closing(QdrantClient(path=str(staged))) as client:
            store = QdrantStore(client, CANDIDATE_COLLECTION, model_schema=schema)
            verify_collection(client, store, points, vectors)
        staged.rename(path)


def adoption_summary(questions):
    ranked = [question for question in questions if question["gold"]]
    comparison = []
    for row in ranked:
        baseline = row["methods"]["base_hybrid"]
        candidate = row["methods"]["dpr_hybrid"]
        comparison.append(
            {
                "id": row["id"],
                "base_gold_rank": baseline["first_gold_rank"],
                "dpr_gold_rank": candidate["first_gold_rank"],
                "base_negative_rank": baseline["negative_rank"],
                "dpr_negative_rank": candidate["negative_rank"],
            }
        )
    improved = sum(row["dpr_gold_rank"] < row["base_gold_rank"] for row in comparison)
    regressed = sum(row["dpr_gold_rank"] > row["base_gold_rank"] for row in comparison)
    negative_ahead = {
        mode: sum(
            row["methods"][mode]["negative_rank"] < row["methods"][mode]["first_gold_rank"]
            for row in ranked
        )
        for mode in ranked[0]["methods"]
    }
    new_negative_ahead = sum(
        row["dpr_negative_rank"] < row["dpr_gold_rank"]
        and row["base_negative_rank"] >= row["base_gold_rank"]
        for row in comparison
    )
    return {
        "recommendation": "review_candidate"
        if improved and not regressed and not new_negative_ahead
        else "retain_base",
        "hybrid_gold_rank_improvements": improved,
        "hybrid_gold_rank_regressions": regressed,
        "hybrid_new_negatives_ahead_of_gold": new_negative_ahead,
        "negatives_ahead_of_gold": negative_ahead,
        "hybrid_comparison": comparison,
    }


def run_comparison(encoder, candidate_path):
    data = DEFAULT_CARDS.parent
    holdout = data / "consultation_final_eval.jsonl"
    manifest_path = data / "consultation_split_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    split = manifest["splits"]["final_eval"]
    cards_hash = digest(DEFAULT_CARDS)
    eval_hash = digest(holdout)
    if (
        cards_hash != manifest["inputs"][DEFAULT_CARDS.name]
        or eval_hash != split["sha256"]
        or holdout.name != split["file"]
    ):
        raise ValueError("Cards or final evaluation data differ from the locked split manifest.")

    checkpoint = DEFAULT_OUTPUT / CHECKPOINT_NAME
    trained = json.loads((DEFAULT_OUTPUT / REPORT_NAME).read_text(encoding="utf-8"))
    checkpoint_bytes = checkpoint.read_bytes()
    checkpoint_hash = sha256(checkpoint_bytes).hexdigest()
    if (
        checkpoint_hash != trained["checkpoint"]["sha256"]
        or cards_hash != trained["inputs_sha256"][DEFAULT_CARDS.name]
        or digest(manifest_path) != trained["split_manifest_sha256"]
    ):
        raise ValueError("Checkpoint, cards, or split differ from the selected training run.")
    restored = DualAdapterDPR.load(BytesIO(checkpoint_bytes), embedder=encoder)
    selected = trained["trials"][trained["selected_trial_index"]]["settings"]
    if (
        restored.settings.rank != 16
        or restored.settings.query_only
        or asdict(restored.settings) != selected
    ):
        raise ValueError("Expected the selected rank 16 checkpoint with both adapters.")

    rows = read_questions(holdout, allow_empty_gold=True)
    previously_used = set(trained["train_question_ids"] + trained["validation_question_ids"])
    if [row["id"] for row in rows] != split["ids"] or previously_used.intersection(split["ids"]):
        raise ValueError("Final question IDs must match the held-out split.")
    points = _load_points(DEFAULT_CARDS)
    texts = [point.payload["chunk_text"] for point in points]
    token_reports = {
        "cards": encoder.token_report({p.payload["chunk_key"]: p.payload for p in points}),
        "questions": encoder.token_report(
            {row["id"]: {"chunk_text": row["question"]} for row in rows}
        ),
    }
    if any(report["truncated_count"] for report in token_reports.values()):
        raise ValueError("A card or final question exceeds the MiniLM tokenizer limit.")
    base_vectors = list(encoder.embed_documents(texts))
    dpr_vectors = list(restored.embed_documents(texts))

    if candidate_path is None:
        candidate_path = DEFAULT_INDEX.with_name(
            f"qdrant-interior-dpr-rank16-{checkpoint_hash[:8]}"
        )
    candidate_path = candidate_path.resolve()
    baseline_path = DEFAULT_INDEX.resolve()
    if (
        candidate_path == baseline_path
        or candidate_path.is_relative_to(baseline_path)
        or baseline_path.is_relative_to(candidate_path)
    ):
        raise ValueError("Candidate and active baseline must use separate index paths.")
    with closing(QdrantClient(":memory:")) as base_client:
        base_store = QdrantStore(base_client, COLLECTION)
        schema = {
            **base_store.model_schema,
            "encoder": "furniture_dual_adapter_dpr",
            "adapter_checkpoint_sha256": checkpoint_hash,
            "cards_sha256": cards_hash,
            "dense_dimensions": DIMENSION,
        }
        build_candidate(candidate_path, schema, points, dpr_vectors)
        if base_store.upsert(points, base_vectors) != len(points):
            raise ValueError("Baseline index size differs from the source cards.")
        with closing(QdrantClient(path=str(candidate_path))) as candidate_client:
            base = make_retrievers(base_client, COLLECTION, encoder)
            dpr = make_retrievers(
                candidate_client, CANDIDATE_COLLECTION, restored, model_schema=schema
            )
            candidate_store = dpr["hybrid"][1]
            candidate_count = verify_collection(
                candidate_client, candidate_store, points, dpr_vectors
            )
            verify_schema_rejection(QdrantStore(candidate_client, CANDIDATE_COLLECTION))
            wrong_schema = {**schema, "adapter_checkpoint_sha256": "0" * 64}
            verify_schema_rejection(
                QdrantStore(candidate_client, CANDIDATE_COLLECTION, model_schema=wrong_schema)
            )
            pool = manifest["corpus"]["consultation_card_ids"]
            for store in (base_store, candidate_store):
                keys = sorted(p.payload["chunk_key"] for p in store.evidence_points(SEARCH_FILTERS))
                if keys != pool:
                    raise ValueError("Comparison indices must expose the same consultation cards.")
            methods = {
                "base_dense": base["dense"],
                "base_hybrid": base["hybrid"],
                "dpr_dense": dpr["dense"],
                "dpr_hybrid": dpr["hybrid"],
            }
            questions, metrics = measure_retrievers(rows, pool, methods)

    return {
        "inputs_sha256": {DEFAULT_CARDS.name: cards_hash, holdout.name: eval_hash},
        "checkpoint": {"path": str(checkpoint), "sha256": checkpoint_hash, "settings": selected},
        "model": {
            "name": MODEL_NAME,
            "revision": MODEL_REVISION,
            "dimensions": DIMENSION,
            "token_limit": TOKEN_LIMIT,
        },
        "candidate_index": {
            "path": str(candidate_path),
            "collection": CANDIDATE_COLLECTION,
            "collection_metadata": schema,
            "points": candidate_count,
            "source_links": sum(len(p.payload["metadata"]["sources"]) for p in points),
            "verified_reopen": True,
            "verified_base_and_wrong_checkpoint_rejection": True,
        },
        "baseline_index": {"collection": COLLECTION, "location": "temporary in-memory Qdrant"},
        "search": {
            "filters": SEARCH_FILTERS,
            "candidate_card_ids": pool,
            "ranking_limit": len(pool),
            "top_k": TOP_K,
            "dense": "Qdrant cosine",
            "hybrid": "Qdrant RRF combining dense and lexical sparse",
            "query": "Two customer turns joined with a newline",
        },
        "query_and_card_tokens": token_reports,
        "metrics": metrics,
        "questions": questions,
        "adoption": adoption_summary(questions),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-cache", type=Path, default=DEFAULT_MODEL_CACHE)
    parser.add_argument("--encoder-python", type=Path, help="Python with an existing ONNX Runtime")
    parser.add_argument("--candidate-index", type=Path)
    parser.add_argument(
        "--report", type=Path, default=DEFAULT_CARDS.with_name("consultation_final_comparison.json")
    )
    args = parser.parse_args()
    if args.report.exists():
        parser.error(f"Report already exists. Use a new --report path: {args.report}")
    with open_encoder(args.model_cache, args.encoder_python, model="minilm") as (encoder, info):
        result = run_comparison(encoder, args.candidate_index)
    result["runtime"] = {
        "python": platform.python_version(),
        "architecture": platform.machine(),
        "qdrant_client": version("qdrant-client"),
        "encoder": info,
    }
    with TemporaryDirectory(prefix=".interior-report-", dir=args.report.parent) as scratch:
        staged = Path(scratch) / "comparison.json"
        staged.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        link(staged, args.report)
    print(result["candidate_index"]["path"])
    print(args.report.resolve())


if __name__ == "__main__":
    main()
