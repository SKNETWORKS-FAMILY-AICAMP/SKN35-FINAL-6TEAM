"""PC V7 QLoRA 학습, 검증 세트 선택 및 동결한 세 모델의 동일 조건 비교."""

import argparse
import gc
import json
import math
import random
import sys
import time
from pathlib import Path

import build
import evaluate

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import experiment as pc  # noqa: E402

sys.path.insert(0, str(pc.SHARED))
ROOT = pc.ROOT / "var/buildwise-pc"
V6 = ROOT / "reply-v6"
SEED = 20261208
BATCH = 12
# rank, peak learning rate, dropout, epochs
TRIALS = {
    "v7-a": (8, 5e-5, 0.0, 1),
    "v7-b": (8, 2e-4, 0.0, 1),
    "v7-c": (16, 5e-5, 0.0, 1),
    "v7-d": (16, 2e-4, 0.0, 1),
    "v7-e": (16, 2e-4, 0.05, 1),
    "v7-f": (16, 2e-4, 0.05, 2),
}
WEIGHT = "adapter/adapter_model.safetensors"


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    if path.exists():
        raise FileExistsError(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf8")
    tmp.replace(path)


def prior():
    selection = read(V6 / "selection.json")
    name = pc.choose(selection["scores"])
    folder = V6 / name
    cfg = read(folder / "run.json")
    if (
        name != selection["selected"]
        or selection["files"] != pc.fingerprint()
        or cfg["input_sha256"] != selection["files"]
        or (cfg["r"], cfg["lr"]) != pc.TRIALS[name]
        or pc.digest(folder / WEIGHT) != read(folder / "complete.json")["adapter_sha256"]
    ):
        raise ValueError("V6 코드·데이터·어댑터가 선택 당시와 다릅니다.")
    return name


def inputs():
    data = {s: build.load(HERE / f"{s}.jsonl") for s in ("train", "dev", "test")}
    build.validate(data)
    for split, items in data.items():
        if items != build.rows(split):
            raise ValueError(f"V7 데이터 재현 실패 {split}")
    fixed = pc.read_data()
    data["regression"] = [
        r for s in ("dev", "test") for r in fixed[s] if r["id"] in evaluate.LEGACY
    ]
    if len(data["regression"]) != len(evaluate.LEGACY):
        raise ValueError("V6 회귀 문항 누락")
    return data


def manifest():
    selected = prior()
    files = [
        HERE / n
        for n in (
            "train.jsonl",
            "dev.jsonl",
            "test.jsonl",
            "build.py",
            "cases.py",
            "evaluate.py",
            "run_v7.py",
        )
    ]
    files.extend([V6 / selected / WEIGHT, V6 / selected / "adapter/adapter_config.json"])
    return {
        "files": {str(p.relative_to(pc.ROOT)): pc.digest(p) for p in files},
        "v6_inputs": pc.fingerprint(),
        "v6": selected,
        "seed": SEED,
        "batch": BATCH,
        "max_new_tokens": pc.MAX_NEW,
        "decoding": "greedy",
        "trials": {k: list(v) for k, v in TRIALS.items()},
    }


def choose(scores):
    if set(scores) != set(TRIALS):
        raise ValueError("모든 V7 검증 결과가 필요합니다.")

    def order(name):
        result = scores[name]
        counts = result["counts"]
        if result["pairs_total"] != 60 or sum(counts.values()) != 120:
            raise ValueError("검증 건수 오류")
        return (
            -result["pairs_passed"],
            -counts.get("pass", 0),
            counts.get("fail", 0),
            *TRIALS[name],
            name,
        )

    return min(TRIALS, key=order)


def collate(examples, pad):
    # 왼쪽 패딩으로 마지막 위치를 맞춘 뒤 답변을 예측하는 꼬리 구간만 출력한다.
    width = max(len(ids) for ids, _ in examples) - 1
    targets = max(len(ids) - prefix for ids, prefix in examples)
    tokens, labels, mask = [], [], []
    for ids, prefix in examples:
        missing = width + 1 - len(ids)
        tokens.append([pad] * missing + ids[:-1])
        mask.append([0] * missing + [1] * (len(ids) - 1))
        labels.append([-100] * (targets - len(ids) + prefix) + ids[prefix:])
    return tokens, mask, labels


def train_variant(rt, tok, samples, folder, params):
    from peft import LoraConfig, get_peft_model

    torch = rt.torch
    torch.manual_seed(SEED)
    rng = random.Random(SEED)
    rank, lr, dropout, epochs = params
    model = rt.load_model()
    model.requires_grad_(False)
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(
        model,
        LoraConfig(
            r=rank,
            lora_alpha=2 * rank,
            lora_dropout=dropout,
            target_modules=["q_proj", "v_proj"],
            task_type="CAUSAL_LM",
        ),
    )
    model.train()
    trainable = {n: p for n, p in model.named_parameters() if p.requires_grad}
    if not trainable or any("lora_" not in n or not p.is_cuda for n, p in trainable.items()):
        raise RuntimeError("학습 대상 파라미터 오류")
    opt = torch.optim.AdamW(trainable.values(), lr=lr, weight_decay=0.01)
    steps = math.ceil(len(samples) / BATCH) * epochs
    warmup = 10
    folder.mkdir()
    cfg = {
        "base": rt.MODEL,
        "revision": rt.REV,
        "r": rank,
        "alpha": 2 * rank,
        "lr": lr,
        "dropout": dropout,
        "epochs": epochs,
        "steps": steps,
        "warmup": warmup,
        "scheduler": "cosine",
        "batch": BATCH,
        "seed": SEED,
        "optimizer": "AdamW",
        "weight_decay": 0.01,
        "clip_norm": 1.0,
        "trainable": sum(p.numel() for p in trainable.values()),
        "rows": len(samples),
        "objective": "last assistant response plus EOT",
        "quantization": "NF4",
        "dtype": "bf16",
    }
    write(folder / "run.json", cfg)
    torch.cuda.reset_peak_memory_stats()
    torch.cuda.synchronize()
    start = time.monotonic()
    step = 0
    count = 0
    loss_sum = 0.0
    with (folder / "metrics.jsonl").open("x", encoding="utf8") as log:
        for epoch in range(epochs):
            order = list(samples)
            rng.shuffle(order)
            for i in range(0, len(order), BATCH):
                step += 1
                scale = (
                    step / warmup
                    if step <= warmup
                    else (1 + math.cos(math.pi * (step - warmup) / (steps - warmup))) / 2
                )
                opt.param_groups[0]["lr"] = lr * scale
                batch = order[i : i + BATCH]
                ids, mask, labels = [
                    torch.tensor(x, device="cuda") for x in collate(batch, tok.eos_token_id)
                ]
                logits = model(
                    input_ids=ids,
                    attention_mask=mask,
                    use_cache=False,
                    logits_to_keep=labels.shape[1],
                ).logits
                loss = torch.nn.functional.cross_entropy(
                    logits.flatten(0, 1).float(), labels.flatten(), ignore_index=-100
                )
                loss.backward()
                norm = torch.nn.utils.clip_grad_norm_(
                    trainable.values(), 1.0, error_if_nonfinite=True
                )
                opt.step()
                opt.zero_grad(set_to_none=True)
                n = sum(len(v) - prefix for v, prefix in batch)
                count += n
                loss_sum += loss.item() * n
                del loss, logits
                if step == 1 or step % 25 == 0 or step == steps:
                    point = {
                        "epoch": epoch + 1,
                        "step": step,
                        "steps": steps,
                        "targets": count,
                        "mean_loss": loss_sum / count,
                        "grad_norm": norm.item(),
                        "lr": lr * scale,
                        "seconds": round(time.monotonic() - start, 3),
                        "peak_MiB": round(torch.cuda.max_memory_allocated() / 2**20, 1),
                    }
                    print(json.dumps(point), file=log, flush=True)
                    print(
                        folder.name,
                        step,
                        steps,
                        round(point["mean_loss"], 4),
                        point["seconds"],
                        flush=True,
                    )
    model.peft_config["default"].base_model_name_or_path = rt.MODEL
    model.peft_config["default"].revision = rt.REV
    model.save_pretrained(folder / "adapter", safe_serialization=True, save_embedding_layers=False)
    write(
        folder / "complete.json",
        {
            **point,
            "adapter_sha256": pc.digest(folder / WEIGHT),
            "config_sha256": pc.digest(folder / "adapter/adapter_config.json"),
        },
    )


def verify_variant(folder):
    run = read(folder / "run.json")
    end = read(folder / "complete.json")
    cfg = read(folder / "adapter/adapter_config.json")
    rank, lr, dropout, epochs = TRIALS[folder.name]
    if (
        end["adapter_sha256"] != pc.digest(folder / WEIGHT)
        or end["config_sha256"] != pc.digest(folder / "adapter/adapter_config.json")
        or cfg["r"] != rank
        or cfg["lora_alpha"] != 2 * rank
        or cfg["lora_dropout"] != dropout
        or set(cfg["target_modules"]) != {"q_proj", "v_proj"}
        or cfg["revision"] != run["revision"]
        or (run["r"], run["lr"], run["dropout"], run["epochs"]) != (rank, lr, dropout, epochs)
        or run["batch"] != BATCH
        or run["rows"] != 3000
        or run["seed"] != SEED
        or end["step"] != math.ceil(3000 / BATCH) * epochs
        or end["step"] != run["steps"]
        or not math.isfinite(end["mean_loss"])
    ):
        raise ValueError(f"어댑터 검사 실패 {folder.name}")


def load_model(rt, root, name):
    from peft import PeftModel

    if name == "base":
        return rt.load_model().eval()
    if name == "v6":
        return pc.load_variant(rt, V6, prior())
    folder = root / name
    verify_variant(folder)
    if read(folder / "run.json")["revision"] != rt.REV:
        raise ValueError("기본 모델 버전 오류")
    return PeftModel.from_pretrained(rt.load_model(), folder / "adapter", is_trainable=False).eval()


def predict(rt, tok, model, items):
    torch = rt.torch
    encoded = [rt.encode_prompt(tok, pc.prompt(evaluate.blind(item))) for item in items]
    if max(map(len, encoded)) + pc.MAX_NEW > pc.LIMIT:
        raise ValueError("평가 입력 길이 초과")
    results = []
    with torch.inference_mode():
        for start in range(0, len(items), BATCH):
            subset = encoded[start : start + BATCH]
            width = max(map(len, subset))
            ids = torch.tensor(
                [[tok.eos_token_id] * (width - len(x)) + x for x in subset], device="cuda"
            )
            mask = torch.tensor(
                [[0] * (width - len(x)) + [1] * len(x) for x in subset], device="cuda"
            )
            torch.cuda.synchronize()
            begin = time.monotonic()
            output = model.generate(
                input_ids=ids,
                attention_mask=mask,
                do_sample=False,
                num_beams=1,
                use_cache=True,
                pad_token_id=tok.eos_token_id,
                max_new_tokens=pc.MAX_NEW,
            )
            torch.cuda.synchronize()
            elapsed = round(time.monotonic() - begin, 4)
            texts = tok.batch_decode(output[:, width:], skip_special_tokens=True)
            for offset, text in enumerate(texts):
                results.append(
                    {
                        "id": items[start + offset]["id"],
                        "answer": text.strip(),
                        "batch_seconds": elapsed,
                    }
                )
    return results


def result_for(split, items, predictions):
    if [p["id"] for p in predictions] != [item["id"] for item in items]:
        raise ValueError("평가 질문과 답변 순서 불일치")
    if split == "regression":
        return {
            p["id"]: list(evaluate.grade(*evaluate.LEGACY[p["id"]], p["answer"]))
            for p in predictions
        }
    report = evaluate.score(items, predictions)
    report["seconds"] = round(sum(p["batch_seconds"] for p in predictions[::BATCH]), 4)
    report["mean_chars"] = round(sum(len(p["answer"]) for p in predictions) / len(items), 2)
    return report


def assess(root, name, splits, data, rt=None, tok=None):
    model = None
    reports = {}
    for split in splits:
        path = root / f"{split}-{name}.jsonl"
        if not path.exists():
            if rt is None:
                raise FileNotFoundError(path)
            if model is None:
                model = load_model(rt, root, name)
                predict(rt, tok, model, [{"id": "warm", "question": "안녕하세요."}])
            predictions = predict(rt, tok, model, data[split])
            temp = path.with_suffix(".tmp")
            temp.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in predictions), "utf8"
            )
            temp.replace(path)
        report = result_for(split, data[split], build.load(path))
        reports[split] = report
        print(split, name, report.get("counts", ""), report.get("pairs_passed", ""), flush=True)
    return reports


def frozen(path, value, verify):
    if verify or path.exists():
        if read(path) != value:
            raise ValueError(f"저장한 기록과 불일치 {path.name}")
    else:
        write(path, value)


def run(root, verify=False):
    data = inputs()
    fixed = manifest()
    rt = tok = None
    if not verify:
        import importlib.metadata as md

        import runtime as rt

        rt.BASE = pc.ROOT / "var/buildwise-serverless/base" / rt.REV
        tok = rt.load_tokenizer()
        samples = [pc.encode(tok, r) for r in data["train"]]
        root.mkdir(parents=True, exist_ok=True)
        frozen(
            root / "environment.json",
            {
                "device": rt.torch.cuda.get_device_name(),
                "cuda": rt.torch.version.cuda,
                "revision": rt.REV,
                "versions": {
                    k: md.version(k)
                    for k in (
                        "torch",
                        "peft",
                        "transformers",
                        "bitsandbytes",
                        "accelerate",
                        "tokenizers",
                        "safetensors",
                        "huggingface-hub",
                    )
                },
                "tokens": sum(len(ids) for ids, _ in samples),
                "targets": sum(len(ids) - prefix for ids, prefix in samples),
            },
            False,
        )
    frozen(root / "manifest.json", fixed, verify)
    env = read(root / "environment.json")
    dev = {}
    for name, params in TRIALS.items():
        folder = root / name
        if not verify and not (folder / "complete.json").exists():
            train_variant(rt, tok, samples, folder, params)
            gc.collect()
            rt.torch.cuda.empty_cache()
        verify_variant(folder)
        final = read(folder / "complete.json")
        if (
            final["targets"] != env["targets"] * params[3]
            or read(folder / "run.json")["revision"] != env["revision"]
        ):
            raise ValueError("학습 대상 토큰 수 또는 리비전 불일치")
        dev[name] = assess(root, name, ("dev",), data, rt, tok)["dev"]
        gc.collect()
    best = choose(dev)
    frozen(root / "selection.json", {"selected": best, "scores": dev}, verify)
    print("selected", best, flush=True)
    results = {}
    for name in ("base", "v6", best):
        results[name] = assess(root, name, ("test", "regression"), data, rt, tok)
        gc.collect()
    frozen(root / "comparison.json", results, verify)
    print("verified", best, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "run", "verify"))
    parser.add_argument("--out", type=Path, default=ROOT / "reply-v7")
    args = parser.parse_args()
    if args.mode == "check":
        print({s: len(v) for s, v in inputs().items()}, manifest()["v6"], len(TRIALS))
        return
    run(args.out, verify=args.mode == "verify")


if __name__ == "__main__":
    main()
