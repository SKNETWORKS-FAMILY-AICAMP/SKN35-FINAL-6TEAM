"""Supervised furniture retrieval with scenario-held validation and a final-block ablation."""

import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from app.rag.dpr_bert import Adam

from . import bge
from .train_bge import CACHE, DATA, SEED, TEMPERATURE, rows, training_split

GROUPS = DATA / "bge_conditions"
OUTPUT = DATA.parent / "models/interior_bge_conditions"
PROJECTION = "onnx::MatMul_3147_quantized"
ACTIVATION = "/encoder/layer.23/intermediate/intermediate_act_fn/Mul_1_output_0"
RESIDUAL = "/encoder/layer.23/output/Add_output_0"
SPLIT_HASH = {
    "train": "a3895006f59b5fe5511c9895d86ab5e1a97414488e3ccf1f86e190a5b0162637",
    "validation": "444cbb17052157d122cec82ab215442973ef88c9e2f8ecfe1e938f939b593e31",
}


def group_rows(name, checksum):
    path = GROUPS / (name + ".jsonl")
    if bge.digest(path) != checksum:
        raise ValueError(f"분할 체크섬 불일치: {name}")
    result = []
    for row in rows(path):
        scenario = row["scenario"]
        variants = row["variants"]
        if len(variants) not in (1, 2) or (
            len(variants) == 2 and set(variants[0]["gold"]) & set(variants[1]["gold"])
        ):
            raise ValueError(f"조건 대조 레이블 오류: {scenario}")
        for item in variants:
            result.append(
                {
                    "question": "\n".join(filter(None, (scenario, item["detail"]))),
                    "gold": item["gold"],
                    "pair_id": scenario if len(variants) == 2 else None,
                    "scenario": scenario,
                }
            )
    return result


def features(cache, texts):
    """Cache CLS inputs to the final output projection and LayerNorm; upstream layers stay fixed."""
    import onnxruntime as ort
    from onnx.onnx_ml_pb2 import ModelProto
    from tokenizers import Tokenizer

    model, tokens = bge.model_files(cache)
    graph = ModelProto()
    graph.ParseFromString(model.read_bytes())
    names = [RESIDUAL, ACTIVATION + "_quantized", ACTIVATION + "_scale", ACTIVATION + "_zero_point"]
    for name, dtype in zip(names, (1, 2, 1, 2), strict=True):
        value = graph.graph.output.add()
        value.name = name
        value.type.tensor_type.elem_type = dtype
    arrays = {}
    for t in graph.graph.initializer:
        if t.name in (
            PROJECTION,
            "onnx::MatMul_3147_scale",
            "onnx::MatMul_3147_zero_point",
            bge.LAYER + "weight",
            bge.LAYER + "bias",
        ):
            dtype = {1: "<f4", 3: "i1"}[t.data_type]
            values = (
                np.frombuffer(t.raw_data, dtype=dtype)
                if t.raw_data
                else np.asarray(t.float_data if t.data_type == 1 else t.int32_data, dtype=dtype)
            )
            arrays[t.name] = values.reshape(tuple(t.dims)).copy()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    session = ort.InferenceSession(
        graph.SerializeToString(), opts, providers=["CPUExecutionProvider"]
    )
    del graph
    tokenizer = Tokenizer.from_file(str(tokens))
    tokenizer.no_padding()
    tokenizer.no_truncation()
    h, x = [], []
    for text in texts:
        ids = np.array([tokenizer.encode(text).ids], dtype=np.int64)
        if ids.shape[1] > bge.TOKEN_LIMIT:
            raise ValueError("학습 자료가 모델 한도를 넘었습니다.")
        residual, act, scale, zero = session.run(
            names, {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        )
        h.append(residual[0, 0].copy())
        x.append((act[0, 0].astype(np.float32) - float(zero)) * float(scale))
    return np.stack(h), np.stack(x), arrays


def dataset():
    manifest = json.loads((DATA / "contrast_v2/manifest.json").read_text(encoding="utf-8"))
    old = training_split(manifest, "train")
    validation = training_split(manifest, "validation") + group_rows(
        "validation", SPLIT_HASH["validation"]
    )
    new = group_rows("train", SPLIT_HASH["train"])
    cards = [
        r
        for f in ("consultation_cards.jsonl", "consultation_supplement.jsonl")
        for r in rows(DATA / f)
        if r["category"] == "침실 상담"
    ]
    train = old + new

    def contexts(records):
        return {r["question"].split("\n")[0] for r in records}

    if contexts(train) & contexts(validation):
        raise ValueError("훈련과 검증 상황이 겹칩니다.")
    return cards, train, validation, len(old)


def unit(x):
    norms = np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    return x / norms, norms


def forward(h, x, params):
    raw = h
    if "down" in params:
        raw = h + (x @ params["down"]) @ params["up"]
    centered = raw - raw.mean(axis=1, keepdims=True)
    sd = np.sqrt((centered**2).mean(axis=1, keepdims=True) + 1e-5)
    normed = centered / sd
    vectors, lengths = unit(normed * params["weight"] + params["bias"])
    return vectors, (normed, sd, lengths)


def backward(x, params, vectors, saved, grad):
    normed, sd, lengths = saved
    dy = (grad - vectors * (vectors * grad).sum(axis=1, keepdims=True)) / lengths
    grads = {"weight": (dy * normed).sum(axis=0), "bias": dy.sum(axis=0)}
    if "down" in params:
        dz = dy * params["weight"]
        dh = (
            dz - dz.mean(axis=1, keepdims=True) - normed * (dz * normed).mean(axis=1, keepdims=True)
        ) / sd
        grads["up"] = (x @ params["down"]).T @ dh
        grads["down"] = x.T @ (dh @ params["up"].T)
    return grads


def labels(records, ids):
    gold = np.array([[cid in r["gold"] for cid in ids] for r in records])
    if not gold.any(axis=1).all():
        raise ValueError("검색 후보에 정답이 없습니다.")
    eligible = np.array(
        [[cid not in r.get("conditional_evidence", []) for cid in ids] for r in records]
    )
    paired = {}
    for r in records:
        if r.get("pair_id"):
            paired.setdefault(r["pair_id"], set()).update(r["gold"])
    harder = []
    for r in records:
        negatives = (paired.get(r.get("pair_id"), set()) | {r.get("negative")}) - set(r["gold"])
        harder.append([cid in negatives for cid in ids])
    return gold / gold.sum(axis=1, keepdims=True), eligible, np.array(harder)


def metric(scores, records, ids):
    order = np.argsort(-scores, axis=1, kind="stable")
    rank = [
        next(i for i, k in enumerate(keys, 1) if ids[k] in r["gold"])
        for r, keys in zip(records, order, strict=True)
    ]
    pairs = {}
    singles = []
    for r, k in zip(records, rank, strict=True):
        if r.get("pair_id"):
            pairs.setdefault(r["pair_id"], []).append(k)
        else:
            singles.append(k)
    if any(len(v) != 2 for v in pairs.values()):
        raise ValueError("미완성 대조쌍")
    both = sum(v == [1, 1] for v in pairs.values())
    single = sum(k == 1 for k in singles)
    return {
        "top1": rank.count(1),
        "n": len(rank),
        "both": both,
        "pairs": len(pairs),
        "single": single,
        "singles": len(singles),
        "mrr": float(np.mean(1 / np.array(rank))),
    }


def selection(m):
    # The validation split contains rewritten conditions and independent single questions.
    return ((m["both"] / m["pairs"] + m["single"] / m["singles"]) / 2, m["mrr"])


def fit(h, x, original, arrays, ids, train, dev, active, rank):
    n = len(ids)
    params = {k: v.copy() for k, v in original.items()}
    rng = np.random.default_rng(SEED)
    if rank:
        params["down"] = rng.normal(0, 1 / np.sqrt(x.shape[1]), (x.shape[1], rank)).astype(
            np.float32
        )
        params["up"] = np.zeros((rank, h.shape[1]), np.float32)
    target, eligible, hard = labels(train, ids)
    ref = forward(h, x, original)[0]
    adam = Adam(0.001)
    history = []
    best = None
    best_epoch = 0
    for epoch in range(1, 31):
        order = rng.permutation(active)
        for start in range(0, len(order), 12):
            q = order[start : start + 12]
            batch = np.r_[np.arange(n), q + n]
            vec, saved = forward(h[batch], x[batch], params)
            docs, queries = vec[:n], vec[n:]
            scores = np.where(
                eligible[q], (queries @ docs.T) / TEMPERATURE + hard[q] * np.log(2), -np.inf
            )
            scores -= scores.max(axis=1, keepdims=True)
            exp = np.exp(scores)
            delta = (
                (exp / exp.sum(axis=1, keepdims=True) - target[q]) / (len(q) * TEMPERATURE)
            ).astype(np.float32)
            # Penalize loss of the public encoder's geometry on the labelled batch.
            grad = np.vstack((delta.T @ queries, delta @ docs)) - 2 * ref[batch] / len(batch)
            adam.update(params, backward(x[batch], params, vec, saved, grad))
        all_vectors = forward(h, x, params)[0]
        float_dev = metric(all_vectors[n + len(train) :] @ all_vectors[:n].T, dev, ids)
        if rank:
            packed = exported(params, arrays)
            delta_weight = (packed["projection"].astype(np.float32) - arrays[PROJECTION]) * float(
                arrays["onnx::MatMul_3147_scale"]
            )
            all_vectors = forward(h + x @ delta_weight, x, packed)[0]
        sims = all_vectors[n:] @ all_vectors[:n].T
        tr = metric(sims[: len(train)][active], [train[i] for i in active], ids)
        val = metric(sims[len(train) :], dev, ids)
        history.append(dict(epoch=epoch, train=tr, validation=val, float_validation=float_dev))
        if best is None or selection(val) > best:
            best, best_epoch, best_params = (
                selection(val),
                epoch,
                {k: v.copy() for k, v in params.items()},
            )
        if epoch - best_epoch >= 5:
            break
    return best_params, {
        "selected_epoch": best_epoch,
        "epochs_run": epoch,
        "optimizer_updates": adam.step,
        "history": history,
    }


def exported(params, arrays):
    weights = {k: params[k] for k in ("weight", "bias")}
    if "down" in params:
        base = arrays[PROJECTION]
        scale = float(arrays["onnx::MatMul_3147_scale"])
        # Keep the graph's original scalar scale and zero point. Only the integer weights change.
        weights["projection"] = np.clip(
            np.rint(base.astype(np.float32) + (params["down"] @ params["up"]) / scale), -128, 127
        ).astype(np.int8)
    return weights


def train_models(cache, output):
    start = time.monotonic()
    cards, train, dev, old_n = dataset()
    ids = [r["id"] for r in cards]
    texts = [r["title"].strip() + "\n" + r["text"].strip() for r in cards] + [
        r["question"] for r in train + dev
    ]
    h, x, arrays = features(cache, texts)
    original = {k: arrays[bge.LAYER + k] for k in ("weight", "bias")}
    ref = forward(h, x, original)[0]
    report = {
        "seed": SEED,
        "train": len(train),
        "validation": len(dev),
        "split_sha256": SPLIT_HASH,
        "base_validation": metric(ref[len(cards) + len(train) :] @ ref[: len(cards)].T, dev, ids),
        "selection": "mean of both-correct pair rate and single top1; then MRR, then simpler model",
        "batch_size": 12,
        "lr": 0.001,
        "max_epochs": 30,
        "patience": 5,
        "anchor_strength": 2,
        "hard_negative_weight": 2,
        "temperature": TEMPERATURE,
        "trials": {},
    }
    with np.load(bge.V1_CHECKPOINT, allow_pickle=False) as stored:
        v1 = forward(h, x, stored)[0]
    report["previous_data_diagnostic"] = {}
    for model, vectors in (("public", ref), ("v1", v1)):
        sims = vectors[len(cards) :] @ vectors[: len(cards)].T
        report["previous_data_diagnostic"][model] = {
            "old_train": metric(sims[:old_n], train[:old_n], ids),
            "old_validation": metric(sims[len(train) : len(train) + 12], dev[:12], ids),
            "current_validation": metric(sims[len(train) :], dev, ids),
        }
    best = None
    for name, count, rank in [
        ("old_data_norm", old_n, 0),
        ("old_data_projection", old_n, 8),
        ("augmented_norm", len(train), 0),
        ("augmented_projection", len(train), 8),
    ]:
        params, run = fit(h, x, original, arrays, ids, train, dev, np.arange(count), rank)
        weights = exported(params, arrays)
        encoder = bge.BgeEncoder(cache, weights)
        actual = np.array(
            list(encoder.embed_documents(texts[: len(cards)] + [r["question"] for r in dev]))
        )
        validation = metric(actual[len(cards) :] @ actual[: len(cards)].T, dev, ids)
        run.update(
            trainable_parameters=sum(a.size for a in params.values()),
            exported_validation=validation,
        )
        if rank:
            run["changed_int8_weights"] = int((weights["projection"] != arrays[PROJECTION]).sum())
            if run["changed_int8_weights"] == 0:
                raise ValueError("출력 투영 가중치가 변경되지 않았습니다.")
        report["trials"][name] = run
        if count == len(train) and (best is None or selection(validation) > best):
            best, selected, selected_weights = selection(validation), name, weights
        print(name, validation, flush=True)
        del encoder
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as staging:
        checkpoint = Path(staging) / "retriever.npz"
        np.savez_compressed(checkpoint, **selected_weights)
        report.update(
            selected=selected,
            checkpoint_sha256=bge.digest(checkpoint),
            fit_and_export_seconds=time.monotonic() - start,
            base_onnx_sha256=bge.FILES["model_int8.onnx"][-1],
            training_corpus_sha256={
                p.name: bge.digest(p)
                for p in (DATA / "consultation_cards.jsonl", DATA / "consultation_supplement.jsonl")
            },
        )
        record = Path(staging) / "training.json"
        record.write_text(json.dumps(report, indent=2) + "\n")
        checkpoint.replace(output / checkpoint.name)
        record.replace(output / record.name)
    print(selected, report["checkpoint_sha256"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-cache", type=Path, default=CACHE)
    p.add_argument("--output", type=Path, default=OUTPUT)
    args = p.parse_args()
    train_models(args.model_cache, args.output)
