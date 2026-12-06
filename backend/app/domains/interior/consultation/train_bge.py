"""Fine-tune final BGE-M3 LayerNorm on the same question split as furniture condition DPR."""

import argparse
import json
from pathlib import Path

import numpy as np

from app.rag.dpr_bert import Adam

from .bge import DIMENSION, LAYER, MODEL_REVISION, V1_CHECKPOINT, BgeEncoder, digest, model_files

DATA = V1_CHECKPOINT.parents[2] / "interior"
CACHE = Path(__file__).resolve().parents[4] / ".cache/rag-model-cache"
TEMPERATURE = 0.06
SEED = 3107


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def training_split(manifest, name):
    spec = manifest["splits"][name]
    path = DATA / "contrast_v2" / spec["file"]
    if digest(path) != spec["sha256"]:
        raise ValueError(f"가구 DPR 분할 체크섬 불일치: {name}")
    return rows(path)


def initial_weights(model):
    from onnx.onnx_ml_pb2 import ModelProto

    graph = ModelProto()
    with model.open("rb") as stream:
        graph.ParseFromString(stream.read())
    return {
        tensor.name.removeprefix(LAYER): np.frombuffer(tensor.raw_data, dtype="<f4").astype(float)
        for tensor in graph.graph.initializer
        if tensor.name.startswith(LAYER)
    }


def loss_and_gradient(queries, passages, weights, target, eligible):
    def forward(x):
        y = x * weights["weight"] + weights["bias"]
        norm = np.linalg.norm(y, axis=1, keepdims=True)
        return y / norm, norm

    q, qnorm = forward(queries)
    d, dnorm = forward(passages)
    logits = np.where(eligible, (q @ d.T) / TEMPERATURE, -np.inf)
    logits -= logits.max(axis=1, keepdims=True)
    denominator = np.exp(logits).sum(axis=1, keepdims=True)
    loss = -(target * np.where(eligible, logits - np.log(denominator), 0)).sum() / len(q)
    delta = (np.exp(logits) / denominator - target) / (len(q) * TEMPERATURE)

    def backward(dy, unit, norm):
        return (dy - unit * (dy * unit).sum(axis=1, keepdims=True)) / norm

    dq = backward(delta @ d, q, qnorm)
    dd = backward(delta.T @ q, d, dnorm)
    return loss, {
        "weight": (dq * queries).sum(axis=0) + (dd * passages).sum(axis=0),
        "bias": dq.sum(axis=0) + dd.sum(axis=0),
    }


def train(cache, output):
    manifest = json.loads((DATA / "contrast_v2/manifest.json").read_text(encoding="utf-8"))
    train_rows = training_split(manifest, "train")
    validation = training_split(manifest, "validation")
    ids = manifest["candidate_card_ids"]
    cards_path = DATA / "consultation_cards.jsonl"
    if digest(cards_path) != manifest["original_inputs_sha256"][cards_path.name]:
        raise ValueError("가구 DPR 훈련 문서와 현재 카드가 다릅니다.")
    docs = {r["id"]: r["title"].strip() + "\n" + r["text"].strip() for r in rows(cards_path)}
    weights = initial_weights(model_files(cache)[0])
    # Everything before the final affine operation is frozen, so these activations
    # can be reused across epochs. The ONNX graph applies the learned weights at inference.
    encoder = BgeEncoder(cache, {"weight": np.ones(DIMENSION), "bias": np.zeros(DIMENSION)})
    passages = np.stack([encoder.cls_features(docs[k]) for k in ids])
    all_rows = train_rows + validation
    queries = np.stack([encoder.cls_features(r["question"]) for r in all_rows])
    gold = np.array([[k in r["gold"] for k in ids] for r in all_rows])
    target = gold / gold.sum(axis=1, keepdims=True)
    eligible = np.array(
        [[k not in r.get("conditional_evidence", []) for k in ids] for r in all_rows]
    )
    n = len(train_rows)
    valid = slice(n, None)

    def score(indices):
        return loss_and_gradient(
            queries[indices], passages, weights, target[indices], eligible[indices]
        )

    initial_loss = score(valid)[0]
    rng = np.random.default_rng(SEED)
    adam = Adam(0.008)
    best_loss = float("inf")
    for epoch in range(1, 41):
        order = rng.permutation(n)
        for start in range(0, n, 8):
            adam.update(weights, score(order[start : start + 8])[1])
        dev_loss = score(valid)[0]
        if dev_loss < best_loss:
            best_loss, best_epoch = dev_loss, epoch
            best = {k: v.astype(np.float32) for k, v in weights.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    np.savez(output, **best)
    report = dict(
        model="BAAI/bge-m3",
        revision=MODEL_REVISION,
        layer=LAYER.rstrip("."),
        trainable_parameters=2 * DIMENSION,
        train_questions=n,
        validation_questions=len(validation),
        candidate_document_ids=ids,
        split_hashes={k: manifest["splits"][k]["sha256"] for k in ("train", "validation")},
        seed=SEED,
        epochs=40,
        batch_size=8,
        updates=adam.step,
        learning_rate=adam.rate,
        temperature=TEMPERATURE,
        selected_epoch=best_epoch,
        initial_validation_loss=initial_loss,
        selected_validation_loss=best_loss,
        checkpoint_sha256=digest(output),
    )
    output.with_name("training.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-cache", type=Path, default=CACHE)
    parser.add_argument("--output", type=Path, default=V1_CHECKPOINT)
    args = parser.parse_args()
    train(args.model_cache, args.output)
