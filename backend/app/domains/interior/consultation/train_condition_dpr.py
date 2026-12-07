"""Train furniture DPR on paired customer conditions and score locked evaluation questions."""

import argparse
import json
import platform
from collections import defaultdict
from contextlib import closing
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

import numpy as np
from qdrant_client import QdrantClient

from app.domains.interior.consultation.benchmark import (
    SEARCH_FILTERS,
    make_retrievers,
    measure_retrievers,
    open_encoder,
)
from app.domains.interior.consultation.retrieval import (
    COLLECTION,
    DEFAULT_CARDS,
    DEFAULT_MODEL_CACHE,
    _load_points,
)
from app.domains.interior.consultation.train_dpr import (
    CHECKPOINT_NAME,
    REPORT_NAME,
    digest,
    verify_checkpoint,
)
from app.domains.interior.consultation.train_dpr import (
    DEFAULT_OUTPUT as PRIOR_OUTPUT,
)
from app.rag.dual_adapter_dpr import (
    AdapterSettings,
    BackboneCache,
    DualAdapterDPR,
    train_adapter,
    unit_features,
)
from app.rag.embeddings import DIMENSION, MODEL_NAME, MODEL_REVISION, TOKEN_LIMIT
from app.rag.qdrant_store import QdrantStore
from app.rag.training import _text_key, read_questions

DATA = DEFAULT_CARDS.parent / "contrast_v2"
DEFAULT_OUTPUT = PRIOR_OUTPUT.with_name("interior_dpr_condition_v2")
SEEDS = (20261124, 20261202, 3107)
RECIPES = (
    AdapterSettings(rank=8, lr=0.0003, epochs=12, batch_size=1),
    AdapterSettings(rank=16, lr=0.0005, epochs=16, batch_size=1),
    AdapterSettings(rank=24, lr=0.0005, epochs=28, batch_size=1),
    AdapterSettings(rank=32, lr=0.0005, epochs=48, batch_size=1),
)


def read_split(manifest, name):
    spec = manifest["splits"][name]
    path = DATA / spec["file"]
    if digest(path) != spec["sha256"]:
        raise ValueError(f"Unexpected checksum for {path.name}.")
    rows = read_questions(path)
    if len(rows) != spec["rows"]:
        raise ValueError(f"Unexpected question count for {path.name}.")
    return rows


def verify_partition(partitions, eligible):
    seen_ids, seen_questions, seen_contexts, seen_pairs = set(), set(), set(), set()
    for rows in partitions:
        ids = {row["id"] for row in rows}
        text = {_text_key(row["question"]) for row in rows}
        contexts = {_text_key(row["turns"][0]) for row in rows}
        pairs = defaultdict(list)
        if (
            len(ids) != len(rows)
            or len(text) != len(rows)
            or seen_ids & ids
            or seen_questions & text
            or seen_contexts & contexts
        ):
            raise ValueError("Questions or scenario contexts overlap across splits.")
        for row in rows:
            if row["question"] != "\n".join(row["turns"]):
                raise ValueError(f"Two turns do not match question {row['id']}.")
            if not row.get("pair_id"):
                continue
            pair_id = row["pair_id"]
            labels = [*row["gold"], row["negative"], *row["conditional_evidence"]]
            if (
                pair_id in seen_pairs
                or len(labels) != len(set(labels))
                or not set(labels) <= eligible
                or not row["negative_reason"].strip()
                or row["is_test_data"] is not True
            ):
                raise ValueError(f"Invalid contrast labels for {row['id']}.")
            pairs[pair_id].append(row)
        for pair_id, variants in pairs.items():
            if len(variants) != 2:
                raise ValueError(f"Expected two variants for {pair_id}.")
            left, right = variants
            if (
                left["turns"][0] != right["turns"][0]
                or left["family"] != right["family"]
                or left["scenario_group"] != right["scenario_group"]
                or left["gold"] != [right["negative"]]
                or right["gold"] != [left["negative"]]
            ):
                raise ValueError(f"Contrast conditions or labels do not flip in {pair_id}.")
        seen_ids.update(ids)
        seen_questions.update(text)
        seen_contexts.update(contexts)
        seen_pairs.update(pairs)


def query_features(encoder, rows):
    return unit_features([encoder.embed_query(row["question"]) for row in rows])


def ranking_metrics(questions):
    pairs = defaultdict(list)
    for row in questions:
        if row["pair_id"]:
            pairs[row["pair_id"]].append(row)
    by_family = defaultdict(list)
    for variants in pairs.values():
        by_family[variants[0]["family"]].append(variants)

    def pair_metrics(groups):
        return {
            "both_gold_ahead": sum(all(row["gold_ahead_of_negative"] for row in p) for p in groups),
            "both_hit_at_1": sum(all(row["gold_rank"] == 1 for row in p) for p in groups),
            "pairs": len(groups),
        }

    return {
        "hit_at_1": sum(row["gold_rank"] == 1 for row in questions),
        "hit_at_3": sum(row["gold_rank"] <= 3 for row in questions),
        "gold_ahead_of_negative": sum(row["gold_ahead_of_negative"] for row in questions),
        "questions": len(questions),
        **pair_metrics(list(pairs.values())),
        "by_family": {family: pair_metrics(groups) for family, groups in by_family.items()},
    }


def score(points, base_passages, rows, base_queries, eligible, model=None):
    passages, queries = base_passages, base_queries
    if model is not None:
        passages = model.passage_adapter.forward(base_passages)[0]
        queries = model.query_adapter.forward(base_queries)[0]
    conditions = {"dense": "vector", "hybrid": "hybrid"}
    results = {}
    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, COLLECTION)
        if store.upsert(points, passages) != len(points):
            raise ValueError("Temporary scoring collection differs from cards.")
        for name, mode in conditions.items():
            per_question = []
            for row, vector in zip(rows, queries, strict=True):
                hits = store.search(
                    row["question"], vector, mode=mode, limit=len(eligible), filters=SEARCH_FILTERS
                )
                ranked = [hit.payload["chunk_key"] for hit in hits]
                if set(ranked) != eligible or len(ranked) != len(eligible):
                    raise ValueError("Temporary scoring indices must return the same candidates.")
                ranks = {key: rank for rank, key in enumerate(ranked, start=1)}
                gold = min(ranks[key] for key in row["gold"])
                negative = ranks[row["negative"]]
                per_question.append(
                    {
                        "id": row["id"],
                        "pair_id": row.get("pair_id"),
                        "family": row.get("family"),
                        "ranked_card_ids": ranked,
                        "gold_rank": gold,
                        "negative_rank": negative,
                        "gold_ahead_of_negative": gold < negative,
                    }
                )
            results[name] = {"metrics": ranking_metrics(per_question), "questions": per_question}
    return results


def selection_key(result):
    hybrid = result["hybrid"]["metrics"]
    dense = result["dense"]["metrics"]
    return (
        min(group["both_gold_ahead"] / group["pairs"] for group in hybrid["by_family"].values()),
        hybrid["both_gold_ahead"],
        dense["both_gold_ahead"],
        hybrid["hit_at_1"],
        dense["hit_at_1"],
        hybrid["hit_at_3"],
    )


def train_and_select(encoder, points, texts, fit, validation, eligible):
    train_cache = BackboneCache.encode(encoder, fit, texts)
    passages = np.stack([train_cache.passages[point.payload["chunk_key"]] for point in points])
    validation_queries = query_features(encoder, validation)
    trials, representatives = [], []
    for settings in RECIPES:
        seeds = []
        for seed in SEEDS:
            model, losses = train_adapter(encoder, train_cache, fit, settings, seed)
            validation_score = score(
                points, passages, validation, validation_queries, eligible, model
            )
            seeds.append(
                {
                    "seed": seed,
                    "optimizer_steps": len(losses),
                    "epoch_mean_losses": np.asarray(losses)
                    .reshape(-1, len(fit))
                    .mean(axis=1)
                    .tolist(),
                    "selection_key": selection_key(validation_score),
                    "validation": validation_score,
                }
            )
            if seed == SEEDS[0]:
                representatives.append(model)
        averaged = [
            mean(values) for values in zip(*(seed["selection_key"] for seed in seeds), strict=True)
        ]
        trials.append(
            {"settings": asdict(settings), "mean_selection_key": averaged, "seeds": seeds}
        )
        print(f"Rank {settings.rank}, {settings.epochs} epochs: {averaged}", flush=True)
    selected = max(range(len(trials)), key=lambda index: trials[index]["mean_selection_key"])
    return representatives[selected], trials, selected, passages, validation_queries


def compare_legacy(encoder, points, passages, rows, eligible, prior, candidate):
    gold_rows = [row for row in rows if row["gold"]]
    queries = query_features(encoder, gold_rows)
    results = {}
    for label, model in (("minilm", None), ("prior_dpr", prior), ("condition_dpr", candidate)):
        model_passages = passages if model is None else model.passage_adapter.forward(passages)[0]
        with closing(QdrantClient(":memory:")) as client:
            store = QdrantStore(client, COLLECTION)
            store.upsert(points, model_passages)
            retrieval_modes = make_retrievers(client, COLLECTION, model or encoder)
            turns, metrics = measure_retrievers(
                rows,
                sorted(eligible),
                {name: retrieval_modes[name] for name in ("dense", "hybrid")},
            )
        results[label] = {
            "search": score(points, passages, gold_rows, queries, eligible, model),
            "conversation_replay": turns,
            "hit_metrics": metrics,
        }
    return results


def run(encoder, directory):
    manifest_path = DATA / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    legacy_hashes = manifest["original_inputs_sha256"]
    if digest(DEFAULT_CARDS) != legacy_hashes[DEFAULT_CARDS.name]:
        raise ValueError("Original card corpus differs from the contrast manifest.")
    fit, validation = [read_split(manifest, name) for name in ("train", "validation")]
    eligible = set(manifest["candidate_card_ids"])
    verify_partition([fit, validation], eligible)
    points = _load_points(DEFAULT_CARDS)
    texts = {p.payload["chunk_key"]: p.payload["chunk_text"] for p in points}
    if {
        p.payload["chunk_key"]
        for p in points
        if p.payload["metadata"]["category"] == SEARCH_FILTERS["category"]
    } != eligible:
        raise ValueError("Eligible card set differs from the original consultation corpus.")
    training_tokens = encoder.token_report(
        {
            **{key: {"chunk_text": text} for key, text in texts.items()},
            **{row["id"]: {"chunk_text": row["question"]} for row in [*fit, *validation]},
        }
    )
    if training_tokens["truncated_count"]:
        raise ValueError("Training or validation data exceeds the MiniLM input limit.")
    model, trials, selected, passages, validation_queries = train_and_select(
        encoder, points, texts, fit, validation, eligible
    )
    path = directory / CHECKPOINT_NAME
    model.save(path)
    frozen = DualAdapterDPR.load(path, embedder=encoder)
    verify_checkpoint(model, frozen, fit[0]["question"], list(texts.values()))

    # Open and score the held-out files only after selecting and saving the candidate.
    holdout = read_split(manifest, "holdout")
    legacy_path = DEFAULT_CARDS.with_name("consultation_final_eval.jsonl")
    if digest(legacy_path) != legacy_hashes[legacy_path.name]:
        raise ValueError("Original final split differs from its recorded checksum.")
    legacy = read_questions(legacy_path, allow_empty_gold=True)
    verify_partition([fit, validation, holdout, legacy], eligible)
    eval_tokens = encoder.token_report(
        {row["id"]: {"chunk_text": row["question"]} for row in [*holdout, *legacy]}
    )
    if eval_tokens["truncated_count"]:
        raise ValueError("A held-out question exceeds the MiniLM input limit.")
    prior_report = json.loads((PRIOR_OUTPUT / REPORT_NAME).read_text(encoding="utf-8"))
    prior_path = PRIOR_OUTPUT / CHECKPOINT_NAME
    if digest(prior_path) != prior_report["checkpoint"]["sha256"]:
        raise ValueError("Prior checkpoint differs from its training report.")
    prior = DualAdapterDPR.load(prior_path, embedder=encoder)
    holdout_queries = query_features(encoder, holdout)
    models = {"minilm": None, "prior_dpr": prior, "condition_dpr": frozen}
    evaluation = {
        name: {
            "validation": score(
                points, passages, validation, validation_queries, eligible, adapter
            ),
            "new_holdout": score(points, passages, holdout, holdout_queries, eligible, adapter),
        }
        for name, adapter in models.items()
    }
    return {
        "dataset_manifest_sha256": digest(manifest_path),
        "dataset": manifest,
        "model": {
            "name": MODEL_NAME,
            "revision": MODEL_REVISION,
            "dimensions": DIMENSION,
            "token_limit": TOKEN_LIMIT,
        },
        "train_question_ids": [row["id"] for row in fit],
        "seeds": SEEDS,
        "selection_rule": "Mean validation score across three seeds. In order: worst hybrid family "
        "pair rate, hybrid pairs, dense pairs, hybrid Hit@1, dense Hit@1, hybrid Hit@3. "
        "Ties use the first recipe. The saved checkpoint uses the first predetermined seed.",
        "pair_success_rule": "Both context variants must put their gold card above their reviewed negative.",
        "trials": trials,
        "selected_trial_index": selected,
        "checkpoint": {
            "file": path.name,
            "sha256": digest(path),
            "seed": SEEDS[0],
            "settings": asdict(frozen.settings),
            "verified_vectors": {"queries": 1, "documents": len(texts)},
        },
        "prior_checkpoint_sha256": digest(prior_path),
        "token_reports": {
            "training_and_validation": training_tokens,
            "after_selection": eval_tokens,
        },
        "evaluation": evaluation,
        "original_final_regression": compare_legacy(
            encoder, points, passages, legacy, eligible, prior, frozen
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-cache", type=Path, default=DEFAULT_MODEL_CACHE)
    parser.add_argument("--encoder-python", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or not output.parent.is_dir():
        parser.error(f"Use a new output directory with an existing parent: {output}")
    with (
        TemporaryDirectory(prefix=".interior-condition-dpr-", dir=output.parent) as scratch,
        open_encoder(args.model_cache, args.encoder_python, model="minilm") as (encoder, info),
    ):
        staged = Path(scratch) / "run"
        staged.mkdir()
        report = run(encoder, staged)
        report["runtime"] = {
            "python": platform.python_version(),
            "architecture": platform.machine(),
            "numpy": version("numpy"),
            "qdrant_client": version("qdrant-client"),
            "encoder": info,
        }
        (staged / REPORT_NAME).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        staged.rename(output)
    print(output / CHECKPOINT_NAME)
    print(output / REPORT_NAME)


if __name__ == "__main__":
    main()
