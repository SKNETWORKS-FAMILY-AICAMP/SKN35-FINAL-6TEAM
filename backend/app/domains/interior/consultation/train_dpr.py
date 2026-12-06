"""Train and verify a furniture DPR checkpoint using the train and validation splits."""

import argparse
import json
import platform
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np

from app.domains.interior.consultation.benchmark import card_rank, evaluate, open_encoder
from app.domains.interior.consultation.retrieval import (
    DEFAULT_CARDS,
    DEFAULT_MODEL_CACHE,
    _load_points,
)
from app.rag.dual_adapter_dpr import (
    AdapterSettings,
    BackboneCache,
    DualAdapterDPR,
    train_adapter,
    unit_features,
)
from app.rag.embeddings import DIMENSION, MODEL_NAME, MODEL_REVISION, TOKEN_LIMIT
from app.rag.training import _text_key, read_questions

SEED = 20261124
RECIPES = (
    AdapterSettings(rank=16, lr=0.0005, epochs=4, batch_size=1),
    AdapterSettings(batch_size=1),
)
DEFAULT_OUTPUT = DEFAULT_CARDS.parent.parent / "models" / "interior_dpr"
CHECKPOINT_NAME = "dpr_minilm_dual.npz"
REPORT_NAME = "training.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def dense_validation(cache, rows, card_ids, model=None):
    passages = np.stack([cache.passages[key] for key in card_ids])
    queries = np.stack([cache.queries[row["id"]] for row in rows])
    if model is not None:
        passages = model.passage_adapter.forward(passages)[0]
        queries = model.query_adapter.forward(queries)[0]

    questions = []
    for row, similarities in zip(rows, queries @ passages.T, strict=True):
        scores = dict(zip(card_ids, similarities.tolist(), strict=True))
        ranked = sorted(card_ids, key=lambda key: (-scores[key], key))
        gold_rank = card_rank(ranked, row["gold"])
        negative_rank = card_rank(ranked, [row["negative"]])
        questions.append(
            {
                "id": row["id"],
                "ranked_card_ids": ranked,
                "first_gold_rank": gold_rank,
                "reviewed_negative_rank": negative_rank,
                "gold_minus_negative_cosine": max(scores[key] for key in row["gold"])
                - scores[row["negative"]],
            }
        )

    total = len(questions)
    ranks = [row["first_gold_rank"] for row in questions]
    return {
        "mrr": sum(1 / rank for rank in ranks) / total,
        "hit_at_1": sum(rank == 1 for rank in ranks) / total,
        "hit_at_3": sum(rank <= 3 for rank in ranks) / total,
        "scored_questions": total,
        "negative_ahead_of_gold": sum(
            row["reviewed_negative_rank"] < row["first_gold_rank"] for row in questions
        ),
        "questions": questions,
    }


def verify_checkpoint(model, restored, probe, passages):
    query = restored.embed_query(probe)
    documents = list(restored.embed_documents(passages))
    np.testing.assert_allclose(query, model.embed_query(probe), rtol=0, atol=1e-12)
    np.testing.assert_allclose(documents, list(model.embed_documents(passages)), rtol=0, atol=1e-12)
    vectors = np.asarray([query, *documents])
    if vectors.shape != (1 + len(passages), DIMENSION) or restored.token_limit != TOKEN_LIMIT:
        raise ValueError("Reloaded checkpoint has an incompatible embedding shape or input limit.")
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-12)
    if not all(
        head.params["W2"].any() for head in (restored.query_adapter, restored.passage_adapter)
    ):
        raise ValueError("Both DPR adapters must contain learned weights.")


def train_and_validate(encoder, directory, index_path):
    data = DEFAULT_CARDS.parent
    manifest_path = data / "consultation_split_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    train_spec = manifest["splits"]["train"]
    validation_spec = manifest["splits"]["validation"]
    train_path = data / "consultation_train.jsonl"
    validation_path = data / "consultation_validation.jsonl"
    inputs = {path.name: digest(path) for path in (DEFAULT_CARDS, train_path, validation_path)}
    expected = {
        DEFAULT_CARDS.name: manifest["inputs"][DEFAULT_CARDS.name],
        train_spec["file"]: train_spec["sha256"],
        validation_spec["file"]: validation_spec["sha256"],
    }
    if inputs != expected:
        raise ValueError("Cards, training data, or validation data differ from the split manifest.")

    fit = read_questions(train_path)
    dev = read_questions(validation_path, allow_empty_gold=True)
    groups = [{row["scenario_group"] for row in rows} for rows in (fit, dev)]
    if (
        [row["id"] for row in fit] != train_spec["ids"]
        or [row["id"] for row in dev] != validation_spec["ids"]
        or {row["id"] for row in fit} & {row["id"] for row in dev}
        or {_text_key(row["question"]) for row in fit} & {_text_key(row["question"]) for row in dev}
        or groups[0] & groups[1]
    ):
        raise ValueError("Train and validation IDs, questions, and groups must follow the split.")

    points = _load_points(DEFAULT_CARDS)
    texts = {point.payload["chunk_key"]: point.payload["chunk_text"] for point in points}
    eligible = sorted(
        point.payload["chunk_key"]
        for point in points
        if point.payload["metadata"]["category"] == "침실 상담"
        and point.payload["verification_status"] == "source_checked"
    )
    if eligible != manifest["corpus"]["consultation_card_ids"]:
        raise ValueError("Current consultation candidates differ from the split manifest.")
    ranked_dev = [row for row in dev if row["gold"]]
    if not ranked_dev or any(
        not row.get("negative") or not {row["negative"], *row["gold"]} <= set(eligible)
        for row in [*fit, *ranked_dev]
    ):
        raise ValueError("Training and ranked validation rows must reference eligible evidence.")
    tokens = {
        "cards": encoder.token_report({key: {"chunk_text": text} for key, text in texts.items()}),
        "train": encoder.token_report({row["id"]: {"chunk_text": row["question"]} for row in fit}),
    }
    if any(report["truncated_count"] for report in tokens.values()):
        raise ValueError("Training input exceeds the MiniLM tokenizer limit.")

    train_cache = BackboneCache.encode(encoder, fit, texts)
    fitted = [train_adapter(encoder, train_cache, fit, recipe, SEED) for recipe in RECIPES]
    dev_vectors = unit_features([encoder.embed_query(row["question"]) for row in ranked_dev])
    validation_cache = BackboneCache(
        dict(zip((row["id"] for row in ranked_dev), dev_vectors, strict=True)),
        train_cache.passages,
    )
    trials = []
    for recipe, (model, losses) in zip(RECIPES, fitted, strict=True):
        batches_per_epoch = len(fit)
        trials.append(
            {
                "settings": asdict(recipe),
                "mean_loss_by_epoch": np.asarray(losses)
                .reshape(-1, batches_per_epoch)
                .mean(axis=1)
                .tolist(),
                "validation_dense": dense_validation(validation_cache, ranked_dev, eligible, model),
            }
        )
    selected = max(
        range(len(trials)),
        key=lambda i: (
            trials[i]["validation_dense"]["mrr"],
            -trials[i]["validation_dense"]["negative_ahead_of_gold"],
        ),
    )
    model = fitted[selected][0]
    checkpoint = directory / CHECKPOINT_NAME
    model.save(checkpoint)
    checkpoint_sha256 = digest(checkpoint)
    restored = DualAdapterDPR.load(checkpoint, embedder=encoder)
    verify_checkpoint(model, restored, fit[0]["question"], list(texts.values()))
    adapted = SimpleNamespace(
        token_report=encoder.token_report,
        embed_query=restored.embed_query,
        embed_documents=restored.embed_documents,
    )
    replay = evaluate(DEFAULT_CARDS, validation_path, index_path, adapted)
    replay["model"]["adapter_checkpoint_sha256"] = checkpoint_sha256
    replay["methods"]["dense"] = "Qdrant cosine over furniture DPR embeddings"
    replay["methods"]["hybrid"] = "Qdrant RRF combining furniture DPR dense and lexical sparse"
    return {
        "inputs_sha256": inputs,
        "split_manifest_sha256": digest(manifest_path),
        "model": {
            "name": MODEL_NAME,
            "revision": MODEL_REVISION,
            "token_limit": TOKEN_LIMIT,
            "dimensions": DIMENSION,
        },
        "seed": SEED,
        "train_question_ids": [row["id"] for row in fit],
        "validation_question_ids": [row["id"] for row in dev],
        "validation_search_candidates": eligible,
        "token_report": tokens,
        "validation_dense_base": dense_validation(validation_cache, ranked_dev, eligible),
        "selection_rule": "Highest validation dense MRR, then fewer reviewed negatives ahead of "
        "gold, then first preset. The validation split has one ranked question.",
        "trials": trials,
        "selected_trial_index": selected,
        "checkpoint": {
            "file": CHECKPOINT_NAME,
            "sha256": checkpoint_sha256,
            "verified_query_vectors": 1,
            "verified_document_vectors": len(texts),
        },
        "validation_temporary_qdrant": replay,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-cache", type=Path, default=DEFAULT_MODEL_CACHE)
    parser.add_argument("--encoder-python", type=Path, help="Python with an existing ONNX Runtime")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error(f"Output already exists. Use a new --output directory: {output}")
    if not output.parent.is_dir():
        parser.error(f"Output parent does not exist: {output.parent}")
    with (
        TemporaryDirectory(prefix=".interior-dpr-", dir=output.parent) as scratch,
        open_encoder(args.model_cache, args.encoder_python, model="minilm") as (encoder, info),
    ):
        scratch = Path(scratch)
        staged = scratch / "run"
        staged.mkdir()
        report = train_and_validate(encoder, staged, scratch / "validation")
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
