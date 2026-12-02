"""Live ONNX benchmark comparing BM25, MiniLM, multilingual-e5-large, and BGE-M3-INT8 reranker."""

import argparse
import json
import math
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qdrant_client import QdrantClient

from app.core.config import REPO_ROOT
from app.domains.hardware.pc_consultation.reviewed_documents import manufacturer_points
from app.domains.hardware.rag_sources import load_extended_hardware_points
from app.domains.interior.consultation.retrieval import (
    DEFAULT_CARDS,
    DEFAULT_EXPANDED,
    DEFAULT_SUPPLEMENT,
    _load_points,
)
from app.rag.dataset_builder import read_triplets
from app.rag.evaluate import QUESTIONS
from app.rag.hard_negative_experiment import PROBES
from app.rag.loader import load_corpus
from app.rag.points import Point, build_points
from app.rag.qdrant_store import QdrantStore
from app.rag.reranker import LexicalProximityReranker
from app.rag.search import search
from app.rag.training import read_questions

DEFAULT_REPORT_PATH = REPO_ROOT / "data" / "rag" / "evaluation" / "e5_bge_reranker_benchmark.json"
DEFAULT_CACHE_DIR = REPO_ROOT / "backend" / ".cache" / "rag-model-cache"
BGE_METHOD = "e5_large_hybrid_bge_reranker_v2_m3_int8"
DEFAULT_CANDIDATE_K = 8


def score_ranking(
    ranked_keys: list[str], gold_keys: list[str], foil_key: str | None = None
) -> dict[str, Any]:
    """Compute Hit@1, Hit@3, MRR@5, and foil/negative win for a single ranked list."""
    rank_map = {key: idx for idx, key in enumerate(ranked_keys, start=1)}
    gold_rank = min((rank_map[k] for k in gold_keys if k in rank_map), default=None)
    hit1 = int(gold_rank == 1)
    hit3 = int(gold_rank is not None and gold_rank <= 3)
    mrr5 = (1.0 / gold_rank) if (gold_rank is not None and gold_rank <= 5) else 0.0
    win = None
    foil_rank = None
    if foil_key:
        foil_rank = rank_map.get(foil_key)
        win = int(gold_rank is not None and (foil_rank is None or gold_rank < foil_rank))
    return {
        "gold_rank": gold_rank,
        "foil_rank": foil_rank,
        "hit_at_1": hit1,
        "hit_at_3": hit3,
        "mrr_at_5": mrr5,
        "foil_win": win,
    }


def aggregate_scores(
    items: list[dict[str, Any]], elapsed_s: float, *, latencies_ms: list[float] | None = None
) -> dict[str, Any]:
    n = len(items)
    if n == 0:
        return {"questions": 0}
    foil_items = [row["foil_win"] for row in items if row["foil_win"] is not None]
    summary: dict[str, Any] = {
        "questions": n,
        "hit_at_1": sum(row["hit_at_1"] for row in items),
        "hit_at_1_rate": round(sum(row["hit_at_1"] for row in items) / n, 4),
        "hit_at_3": sum(row["hit_at_3"] for row in items),
        "hit_at_3_rate": round(sum(row["hit_at_3"] for row in items) / n, 4),
        "mrr_at_5": round(sum(row["mrr_at_5"] for row in items) / n, 4),
        "avg_query_ms": round((elapsed_s * 1000.0) / n, 2),
    }
    if foil_items:
        summary["foil_wins"] = sum(foil_items)
        summary["foil_questions"] = len(foil_items)
        summary["foil_win_rate"] = round(sum(foil_items) / len(foil_items), 4)
    if latencies_ms:
        summary["p50_query_ms"] = round(statistics.median(latencies_ms), 2)
        summary["p95_query_ms"] = round(sorted(latencies_ms)[math.ceil(0.95 * n) - 1], 2)
    return summary


@dataclass
class RankedQuery:
    candidates: list[dict[str, Any]]
    elapsed_ms: float


def _timed_rankings(
    queries: list[str], rank: Callable[[int, str], list[dict[str, Any]]]
) -> list[RankedQuery]:
    if queries:
        rank(0, queries[0])
    rankings = []
    for index, query in enumerate(queries):
        started = time.perf_counter_ns()
        candidates = rank(index, query)
        rankings.append(RankedQuery(candidates, (time.perf_counter_ns() - started) / 1e6))
    return rankings


def _summarize_rankings(
    questions: list[dict[str, Any]],
    rankings: list[RankedQuery],
    retrieved: list[RankedQuery] | None = None,
) -> dict[str, Any]:
    trace = []
    latencies = []
    for index, (question, result) in enumerate(zip(questions, rankings, strict=True)):
        keys = [candidate["chunk_key"] for candidate in result.candidates]
        score = score_ranking(keys, question["gold"], question.get("foil"))
        latency = result.elapsed_ms
        stages = {"retrieval_ms": round(latency, 6)}
        if retrieved is not None:
            latency += retrieved[index].elapsed_ms
            stages = {
                "retrieval_ms": round(retrieved[index].elapsed_ms, 6),
                "rerank_ms": round(result.elapsed_ms, 6),
                "retrieved_keys": [c["chunk_key"] for c in retrieved[index].candidates],
            }
        latencies.append(latency)
        trace.append(
            {
                "id": question.get("id", str(index + 1)),
                "ranked_keys": keys,
                "latency_ms": round(latency, 6),
                **stages,
                **score,
            }
        )
    return {
        **aggregate_scores(trace, sum(latencies) / 1000, latencies_ms=latencies),
        "query_latency_method": "sum_of_warm_stages" if retrieved is not None else "observed",
        "per_question": trace,
    }


def _rerank(
    questions: list[dict[str, Any]], retrieved: list[RankedQuery], reranker: Any, candidate_k: int
) -> dict[str, Any]:
    rankings = _timed_rankings(
        [q["question"] for q in questions],
        lambda index, query: reranker.rerank(query, retrieved[index].candidates, limit=candidate_k),
    )
    return _summarize_rankings(questions, rankings, retrieved)


def _evaluate_lexical(points, questions, candidate_k):
    retrieved = _timed_rankings(
        [q["question"] for q in questions],
        lambda _, query: [hit.point.payload for hit in search(points, query, limit=candidate_k)],
    )
    return {
        "bm25": _summarize_rankings(questions, retrieved),
        "bm25_lexical_rerank": _rerank(
            questions, retrieved, LexicalProximityReranker(), candidate_k
        ),
    }


def _evaluate_hybrid(points, questions, *, embedder, candidate_k, vector_cache):
    contents = tuple((p.payload["chunk_key"], p.payload["chunk_text"]) for p in points)
    key = (embedder.profile.name, contents)
    if vector_cache is not None and key in vector_cache:
        vectors, index_ms = vector_cache[key]
        reused = True
    else:
        # Force model load before timing either query serving or one-time passage embedding.
        embedder.embed_query("상담 검색 모델 준비")
        started = time.perf_counter_ns()
        vectors = list(embedder.embed_documents(text for _, text in contents))
        index_ms = round((time.perf_counter_ns() - started) / 1e6, 2)
        reused = False
        if vector_cache is not None:
            vector_cache[key] = (vectors, index_ms)

    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, collection="benchmark", model_schema=embedder.model_schema())
        store.upsert(points, vectors)

        def rank(_, query):
            return [
                hit.payload
                for hit in store.search(query, embedder.embed_query(query), limit=candidate_k)
            ]

        rankings = _timed_rankings([q["question"] for q in questions], rank)
    return {
        **_summarize_rankings(questions, rankings),
        "index_ms": index_ms,
        "document_embeddings_reused": reused,
    }, rankings


def evaluate_suite(
    points: list[Point],
    questions: list[dict[str, Any]],
    *,
    embedders: dict[str, Any],
    cross_reranker: Any | None,
    candidate_k: int = DEFAULT_CANDIDATE_K,
    vector_cache: dict | None = None,
) -> dict[str, Any]:
    """Score a common candidate depth and trace one warm latency sample per question."""
    if candidate_k < 5:
        raise ValueError("candidate_k must be at least 5 for MRR@5")
    results = _evaluate_lexical(points, questions, candidate_k)
    for profile_key, embedder in embedders.items():
        method, retrieved = _evaluate_hybrid(
            points, questions, embedder=embedder, candidate_k=candidate_k, vector_cache=vector_cache
        )
        results[f"{profile_key}_hybrid"] = method
        if profile_key == "e5_large" and cross_reranker is not None:
            results[BGE_METHOD] = _rerank(questions, retrieved, cross_reranker, candidate_k)
    return results


def _load_suites(
    *, include_full_3240: bool = False, v2_limit: int = 0
) -> dict[str, tuple[list[Point], list[dict[str, Any]]]]:
    suites: dict[str, tuple[list[Point], list[dict[str, Any]]]] = {}

    # Suite 1: Official PC 50 answerable+contrast questions on base verified corpus (99 points)
    base_hw_points = [
        p
        for p in [*build_points(load_corpus()), *manufacturer_points()]
        if p.payload["verification_status"] == "verified"
    ]
    q40_ans = [
        {"id": r["id"], "question": r["question"], "gold": r["gold"], "foil": None}
        for r in read_questions(QUESTIONS, allow_empty_gold=True)
        if r["gold"]
    ]
    q20_con = [
        {"id": r["id"], "question": r["question"], "gold": r["gold"], "foil": r.get("foil")}
        for r in read_questions(PROBES)
    ]
    base_size = len(base_hw_points)
    suites[f"pc_consultation_{len(q40_ans)}_base{base_size}"] = (base_hw_points, q40_ans)
    suites[f"pc_contrast_{len(q20_con)}_base{base_size}"] = (base_hw_points, q20_con)

    # Suite 2: Hardware v2 Validation (same-model fit/power & sibling pool)
    hw_val_triplets = read_triplets(
        REPO_ROOT / "data" / "rag" / "training" / "hardware_finetune_v2" / "validation.jsonl"
    )
    if v2_limit > 0 and len(hw_val_triplets) > v2_limit:
        # Deterministic stride sampling across query styles so all categories are represented.
        step = len(hw_val_triplets) / v2_limit
        sampled = [hw_val_triplets[int(i * step)] for i in range(v2_limit)]
    else:
        sampled = hw_val_triplets

    all_hw_by_key = {
        p.payload["chunk_key"]: p
        for p in [*base_hw_points, *load_extended_hardware_points()]
        if p.payload["verification_status"] == "verified"
    }
    val_pool_keys = sorted(
        {key for ex in hw_val_triplets for key in [*ex.gold, ex.negative] if key in all_hw_by_key}
    )
    hw_val_points = [all_hw_by_key[k] for k in val_pool_keys]
    hw_val_questions = [
        {"id": ex.id, "question": ex.question, "gold": list(ex.gold), "foil": ex.negative}
        for ex in sampled
    ]
    suites[f"pc_v2_validation_{len(hw_val_questions)}"] = (hw_val_points, hw_val_questions)

    if include_full_3240:
        full_pts = list(all_hw_by_key.values())
        suites[f"pc_contrast_{len(q20_con)}_full{len(full_pts)}"] = (full_pts, q20_con)

    # Suite 3: Interior holdout and v2 validation use the current consultation card corpus.
    interior_all = [
        p
        for p in _load_points(DEFAULT_CARDS, DEFAULT_SUPPLEMENT, DEFAULT_EXPANDED)
        if p.payload["categories"] == ["침실 상담"]
    ]
    holdout_path = REPO_ROOT / "data" / "rag" / "interior" / "contrast_v2" / "holdout.jsonl"
    holdout_rows = [
        {
            "id": r["id"],
            "question": r["question"],
            "gold": r["gold"],
            "foil": r.get("negative"),
        }
        for line in holdout_path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and (r := json.loads(line))
    ]
    int_val_triplets = read_triplets(
        REPO_ROOT / "data" / "rag" / "training" / "interior_finetune_v2" / "validation.jsonl"
    )
    int_val_questions = [
        {"id": ex.id, "question": ex.question, "gold": list(ex.gold), "foil": ex.negative}
        for ex in int_val_triplets
    ]
    card_count = len(interior_all)
    suites[f"interior_holdout_{len(holdout_rows)}_cards{card_count}"] = (interior_all, holdout_rows)
    suites[f"interior_v2_validation_{len(int_val_questions)}_cards{card_count}"] = (
        interior_all,
        int_val_questions,
    )
    return suites


def _digest(value: Any) -> str:
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(serialized.encode()).hexdigest()


def _suite_report(points: list[Point], questions: list[dict[str, Any]]) -> dict[str, Any]:
    keys = {p.payload["chunk_key"] for p in points}
    if len(keys) != len(points) or len({p.id for p in points}) != len(points):
        raise ValueError("Benchmark corpus has duplicate passage keys or point IDs")
    if len({q["id"] for q in questions}) != len(questions):
        raise ValueError("Benchmark suite has duplicate question IDs")
    for question in questions:
        foil = question.get("foil")
        expected = set(question["gold"]) | ({foil} if foil else set())
        if not question["gold"] or not expected <= keys or foil in question["gold"]:
            raise ValueError(f"Question {question['id']} has invalid or unavailable passage labels")
    return {
        "passages": len(points),
        "questions": len(questions),
        "corpus_sha256": _digest([(str(p.id), p.payload) for p in points]),
        "judgments_sha256": _digest(questions),
        "judgments": questions,
        "methods": {},
    }


def run_live_benchmark(
    *,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    local_files_only: bool = False,
    include_full_3240: bool = False,
    output_path: Path = DEFAULT_REPORT_PATH,
    encoder_python: Path | None = None,
    suite_names: list[str] | None = None,
    v2_limit: int = 0,
) -> dict[str, Any]:
    """Compare suites with one resident ONNX checkpoint at a time."""
    from importlib.metadata import version

    from app.rag.onnx_worker import open_onnx_worker

    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    if v2_limit < 0:
        raise ValueError("v2_limit must be nonnegative")
    output_path = Path(output_path)
    if output_path.exists():
        raise FileExistsError(f"Choose a new benchmark report path: {output_path}")
    suites = _load_suites(include_full_3240=include_full_3240, v2_limit=v2_limit)
    if suite_names:
        if unknown := set(suite_names) - suites.keys():
            raise ValueError(f"Unknown suites {sorted(unknown)}. Available: {list(suites)}")
        suites = {name: suite for name, suite in suites.items() if name in suite_names}
    depth = DEFAULT_CANDIDATE_K
    suite_reports = {name: _suite_report(*suite) for name, suite in suites.items()}
    model_names: dict[str, str] = {}
    model_info: dict[str, dict[str, Any]] = {}
    worker_python = encoder_python or Path(sys.executable)
    env_info = {}
    for name, (points, questions) in suites.items():
        print(f"BM25 {name}: {len(points)} passages, {len(questions)} queries", flush=True)
        suite_reports[name]["methods"].update(_evaluate_lexical(points, questions, depth))

    e5_rankings: dict[str, list[RankedQuery]] = {}
    for key, profile in (("minilm", "minilm"), ("e5_large", "e5-large")):
        vector_cache: dict = {}
        with open_onnx_worker(
            worker_python, cache_dir, local_files_only=local_files_only
        ) as worker:
            if not env_info:
                env_info = worker.info()
            embedder = worker.embedder(profile)
            model_names[key] = embedder.profile.model_name
            for name, (points, questions) in suites.items():
                print(f"{key} {name}", flush=True)
                result, retrieved = _evaluate_hybrid(
                    points,
                    questions,
                    embedder=embedder,
                    candidate_k=depth,
                    vector_cache=vector_cache,
                )
                suite_reports[name]["methods"][f"{key}_hybrid"] = result
                if key == "e5_large":
                    e5_rankings[name] = retrieved
            model_info[key] = {
                **embedder.model_info(),
                "dimensions": embedder.dimension,
                "query_prefix": embedder.profile.query_prefix,
                "passage_prefix": embedder.profile.passage_prefix,
            }

    with open_onnx_worker(worker_python, cache_dir, local_files_only=local_files_only) as worker:
        reranker = worker.reranker("bge-m3-int8")
        model_names["cross_encoder_reranker"] = reranker.model_name
        for name, (_, questions) in suites.items():
            print(f"BGE INT8 {name}", flush=True)
            suite_reports[name]["methods"][BGE_METHOD] = _rerank(
                questions, e5_rankings[name], reranker, depth
            )
        model_info["cross_encoder_reranker"] = reranker.model_info()
    report = {
        "environment": {
            **env_info,
            "host_python": platform.python_version(),
            "qdrant_client": version("qdrant-client"),
            "logical_cpus": os.cpu_count(),
            "local_files_only": local_files_only,
            "hf_hub_offline": os.getenv("HF_HUB_OFFLINE"),
            "worker_python": str(worker_python),
        },
        "models": model_names,
        "model_artifacts": model_info,
        "protocol": {
            "candidate_k": depth,
            "sequential_queries": True,
            "warmup_queries_per_suite_and_stage": 1,
            "p95": "nearest rank",
            "reranked_latency": "sum of independently measured per-query retrieval and reranking stages",
            "document_embedding_time": "warm batch ingestion, excludes Qdrant upsert",
            "hybrid_store": "in-memory Qdrant sparse+dense RRF",
            "hardware_validation_limit": v2_limit or None,
            "pc_consultation_scope": "30 answerable questions of the 40-question evaluation file",
            "hardware_validation_scope": "fixed pool of labeled passages across the validation split",
        },
        "suites": suite_reports,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
        output.write("\n")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument(
        "--encoder-python", type=Path, help="ONNX Runtime Python 3.12/3.13 실행 파일"
    )
    parser.add_argument("--local-files-only", action="store_true")
    parser.add_argument("--full-3240", action="store_true")
    parser.add_argument("--suite", action="append", help="Run only this suite, optionally repeated")
    parser.add_argument("--v2-limit", type=int, default=0, help="Hardware validation sample size")
    parser.add_argument("--output", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args(argv)

    report = run_live_benchmark(
        cache_dir=args.cache_dir,
        local_files_only=args.local_files_only,
        include_full_3240=args.full_3240,
        output_path=args.output,
        encoder_python=args.encoder_python,
        suite_names=args.suite,
        v2_limit=args.v2_limit,
    )
    print(f"Saved {len(report['suites'])} benchmark suites to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
