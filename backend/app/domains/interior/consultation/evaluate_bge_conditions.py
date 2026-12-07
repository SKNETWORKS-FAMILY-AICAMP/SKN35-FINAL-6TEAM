"""Evaluate sealed minimal pairs and queries whose gold documents never entered training."""

import argparse
import json
from contextlib import closing
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient

from app.rag.dual_adapter_dpr import DualAdapterDPR
from app.rag.embeddings import LocalEmbedder
from app.rag.qdrant_store import QdrantStore
from app.rag.reranker import create_reranker

from . import bge
from .benchmark import SEARCH_FILTERS
from .encoder import open_encoder
from .evaluate_bge import DPR, HOLDOUT, PREVIEW_DPR, normalized
from .retrieval import (
    COLLECTION,
    DEFAULT_CARDS,
    DEFAULT_EXPANDED,
    DEFAULT_MODEL_CACHE,
    DEFAULT_SUPPLEMENT,
    _load_points,
)
from .train_bge import DATA, rows
from .train_bge_conditions import OUTPUT, dataset, group_rows

SEALED = {
    "test": "94f6f5bfc11f3117b1ad49358d90110c1bf80bd2fd85ae2462d6d8d880566053",
    "transfer": "42eb75c4bdc6d4e6f7a9cdf55cba34d8b939277c3b2681159f06892305108896",
}


def audited_tests():
    cards, train, dev, _ = dataset()
    suites = {k: group_rows(k, v) for k, v in SEALED.items()}
    files = [
        HOLDOUT,
        *DATA.glob("consultation_*.jsonl"),
        *(DATA / "contrast_v2").glob("*.jsonl"),
        *(DATA.parent / "training/interior_finetune_v2").glob("*.jsonl"),
        *PREVIEW_DPR.parents[1].glob("interior*/*.jsonl"),
        DATA.parents[2] / "docs/김경민/파인튜닝데이터/기존_질문별_기록.jsonl",
    ]
    known = set()

    def remember(text):
        if isinstance(text, str) and text:
            known.add(normalized(text))
            known.add(normalized(text.split("\n")[0]))

    for r in train + dev:
        remember(r["question"])
    for path in files:
        for r in rows(path):
            for t in [r.get("question"), r.get("query"), *r.get("turns", [])]:
                remember(t)
    for name, records in suites.items():
        questions = [normalized(r["question"]) for r in records]
        contexts = {normalized(r["scenario"]) for r in records}
        if len(set(questions)) != len(records) or known.intersection([*questions, *contexts]):
            raise ValueError(f"평가 문장 또는 상황 중복: {name}")
        known.update(questions)
        known.update(contexts)
    ids = {c["id"] for c in cards}
    for r in suites["transfer"]:
        if ids.issuperset(r["gold"]):
            raise ValueError("전이 평가에 새 문서가 없습니다.")
    return suites


def measure(points, records, enc, schema):
    reranker = create_reranker("lexical")
    runs = {"dense": [], "hybrid_lexical": []}
    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, COLLECTION, model_schema=schema)
        store.upsert(points, enc.embed_documents(p.payload["chunk_text"] for p in points))
        for r in records:
            query = r["question"]
            v = enc.embed_query(query)
            for mode in runs:
                if mode == "dense":
                    hits = store.search(query, v, filters=SEARCH_FILTERS, limit=3, mode="vector")
                    payloads = [h.payload for h in hits]
                else:
                    hits = store.search(query, v, filters=SEARCH_FILTERS, limit=12)
                    payloads = reranker.rerank(query, [h.payload for h in hits], limit=3)
                top = [p["chunk_key"] for p in payloads]
                runs[mode].append(
                    dict(top3=top, hit1=top[0] in r["gold"], hit3=bool(set(top) & set(r["gold"])))
                )
    for mode, results in runs.items():
        pairs = {}
        for r, result in zip(records, results, strict=True):
            if r["pair_id"]:
                pairs.setdefault(r["pair_id"], []).append(result["hit1"])
        runs[mode] = dict(
            n=len(records),
            top1=sum(r["hit1"] for r in results),
            top3=sum(r["hit3"] for r in results),
            both=sum(all(p) for p in pairs.values()),
            pairs=len(pairs),
            rankings=results,
        )
    return runs


def evaluate(python):
    suites = audited_tests()
    live = _load_points(DEFAULT_CARDS, DEFAULT_SUPPLEMENT)
    expanded = _load_points(DEFAULT_CARDS, DEFAULT_SUPPLEMENT, DEFAULT_EXPANDED)
    report = dict(test_sha256=SEALED, cases=suites, results={})
    for name in ("minilm", "bge-base", "bge-v1", "bge-trained"):
        with open_encoder(
            DEFAULT_MODEL_CACHE, python, model="bge-conditions" if name == "bge-trained" else name
        ) as (encoder, info):
            if name == "minilm":
                encoder = DualAdapterDPR.load(DPR, embedder=encoder)
                schema = {
                    **LocalEmbedder.profile.model_schema(),
                    "checkpoint_sha256": bge.digest(DPR),
                }
            else:
                schema = bge.model_schema(
                    bge.V1_CHECKPOINT if name == "bge-v1" else bge.CANDIDATE_CHECKPOINT
                )
                if name == "bge-base":
                    del schema["checkpoint_sha256"]
                elif schema["checkpoint_sha256"] != info["checkpoint_sha256"]:
                    raise ValueError("평가 모델 불일치")
            result = {
                "model": schema,
                "test": measure(live, suites["test"], encoder, schema),
                "transfer": measure(expanded, suites["transfer"], encoder, schema),
            }
            report["results"][name] = result
            print(
                name,
                [
                    (suite, metric, {k: v for k, v in s.items() if k != "rankings"})
                    for suite in suites
                    for metric, s in result[suite].items()
                ],
                flush=True,
            )
    # Resample shared contexts together: two variants of the same scenario are dependent observations.
    rng = np.random.default_rng(3107)
    contexts = {}
    for i, r in enumerate(suites["test"]):
        contexts.setdefault(r["scenario"], []).append(i)
    groups = list(contexts.values())
    intervals = {}
    for name in ("bge-base", "bge-v1"):
        for mode in ("dense", "hybrid_lexical"):
            current = report["results"]["bge-trained"]["test"][mode]["rankings"]
            previous = report["results"][name]["test"][mode]["rankings"]
            difference = np.array(
                [int(a["hit1"]) - int(b["hit1"]) for a, b in zip(current, previous, strict=True)]
            )
            sums = np.array([difference[g].sum() for g in groups])
            sizes = np.array(list(map(len, groups)))
            draws = rng.integers(len(groups), size=(10000, len(groups)))
            ci = np.quantile(sums[draws].sum(axis=1) / sizes[draws].sum(axis=1), [0.025, 0.975])
            intervals[f"{name}/{mode}"] = dict(delta=float(difference.mean()), interval=ci.tolist())
    report["paired_scenario_bootstrap"] = intervals
    (OUTPUT / "evaluation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--encoder-python", type=Path)
    evaluate(p.parse_args().encoder_python)
