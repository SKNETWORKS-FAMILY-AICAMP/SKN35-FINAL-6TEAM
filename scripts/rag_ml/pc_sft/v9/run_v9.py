"""오프라인 사전 점검과 GPU에서만 실행할 V9 QLoRA 비교."""

import argparse
import gc
import math
from collections import Counter
from pathlib import Path

from rubric import DATA, HERE, N_TRAIN, PAIRS, TOPICS, passed, prev, summarize, v7, v8

pc = v8.pc
BASELINES = ("base", "v6", "v7-e", "v8-30k")
GRID = {
    f"r{rank}-lr{lr:g}": (rank, lr, 0.05, 1) for rank in [16, 32, 64] for lr in [0.0001, 0.0002]
}
PILOT = 12000
FINAL = "v9-100k"
PRIOR = v8.ROOT / "reply-v8"


def inputs():
    audit = v7.read(DATA / "audit.json")
    if pc.digest(DATA / "sources.json") != audit["files"]["sources.json"]:
        raise ValueError("제조사 근거 목록 변경")
    seen = set()
    rows = {}
    for s, n in {"train": N_TRAIN, **{k: 2 * v * len(TOPICS) for k, v in PAIRS.items()}}.items():
        file = DATA / (s + ".jsonl")
        if pc.digest(file) != audit["files"][file.name]:
            raise ValueError("생성 시점과 다른 입력")
        group = v7.build.load(file)
        if len(group) != n or Counter(x["topic"] for x in group) != audit[s]["topics"]:
            raise ValueError("수량 불일치")
        for r in group:
            if (
                r["id"] in seen
                or not r["id"].startswith("v9-" + s + "-")
                or r["source"] != "synthetic"
                or ("answer" in r) != (s == "train")
                or ("expected" in r) == (s == "train")
            ):
                raise ValueError("중복·출처·분할 오류")
            seen.add(r["id"])
            v8.messages(r)
        if s != "train" and (
            len(set(x["question"] for x in group)) != n // 2
            or set(Counter(x["pair"] for x in group).values()) != {2}
        ):
            raise ValueError("평가 쌍 오류")
        rows[s] = group
    return rows


def previous():
    chosen = v7.read(PRIOR / "selection.json")
    if v8.choose(chosen["scores"]) != chosen["selected"] or chosen["selected"] != "v8-30k":
        raise ValueError("V8 선택 기록 확인")
    config = v7.read(PRIOR / "environment.json")
    v8.verify_adapter(PRIOR / "v8-30k", config["revision"], config["tokens"]["v8-30k"])
    frozen = v8.manifest()
    v7.frozen(PRIOR / "manifest.json", frozen, True)
    return frozen, config["revision"]


def manifest():
    old, revision = previous()
    files = [
        HERE / "rubric.py",
        HERE / "run_v9.py",
        DATA / "audit.json",
        DATA / "local-tokens.json",
        PRIOR / "v8-30k" / v7.WEIGHT,
        PRIOR / "v8-30k/adapter/adapter_config.json",
    ]
    return dict(
        inputs={str(p.relative_to(pc.ROOT)): pc.digest(p) for p in files},
        previous=old,
        revision=revision,
        grid={k: list(v) for k, v in GRID.items()},
        pilot=PILOT,
        train=N_TRAIN,
        seed=v7.SEED,
        batch=v7.BATCH,
    )


class MacTokenizer:
    """현재 오프라인 Llama 3.1 텍스트 템플릿. GPU의 실제 AutoTokenizer와 통계를 대조한다."""

    def __init__(self, revision):
        from tokenizers import Tokenizer

        path = pc.ROOT / "var/buildwise-serverless/base" / revision
        cfg = v7.read(path / "tokenizer_config.json")
        if "26 Jul 2024" not in cfg["chat_template"] or cfg["eos_token"] != "<|eot_id|>":
            raise ValueError("템플릿 확인 필요")
        self.encoder = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.eos_token_id = self.encoder.token_to_id(cfg["eos_token"])

    def apply_chat_template(self, turns, tokenize, add_generation_prompt=False):
        text = "<|begin_of_text|>"
        for turn in turns:
            text += f"<|start_header_id|>{turn['role']}<|end_header_id|>\n\n"
            if turn["role"] == "system":
                text += "Cutting Knowledge Date: December 2023\nToday Date: 26 Jul 2024\n\n"
            text += turn["content"].strip() + "<|eot_id|>"
        if add_generation_prompt:
            text += "<|start_header_id|>assistant<|end_header_id|>\n\n"
        return self.encoder.encode(text, add_special_tokens=False).ids


def encode_all(data, tok, *, retain):
    report = {}
    count = targets = width = longest = 0
    samples = []
    for i in range(0, N_TRAIN, v7.BATCH):
        batch = [v8.encode(tok, r) for r in data["train"][i : i + v7.BATCH]]
        ids, masks, labels = v7.collate(batch, tok.eos_token_id)
        for (seq, p), tokens, mask, y in zip(batch, ids, masks, labels, strict=True):
            if (
                [x for x in y if x != -100] != seq[p:]
                or [x for x, m in zip(tokens, mask, strict=True) if m] != seq[:-1]
                or tokens[-(len(seq) - p) :] != seq[p - 1 : -1]
            ):
                raise ValueError("마지막 응답 학습 경계 오류")
            count += len(seq)
            targets += len(seq) - p
            width = max(width, len(seq))
            longest = max(longest, len(seq) - p)
        if retain:
            samples.extend(batch)
        n = i + len(batch)
        if n in (PILOT, N_TRAIN):
            report[str(n)] = dict(
                steps=math.ceil(n / v7.BATCH),
                tokens=count,
                targets=targets,
                max_seq=width,
                max_target=longest,
            )
        if n % 12000 == 0:
            print("토큰 확인", n, flush=True)
    for split in PAIRS:
        report[split] = dict(max_prompt=max(len(v8.encode(tok, x)) for x in data[split]))
    return samples, report


def choose(dev):
    if set(dev) != set(GRID):
        raise ValueError("여섯 설정 필요")
    ordered = [r["id"] for r in next(iter(dev.values()))["details"]]
    for s in dev.values():
        ids = [r["id"] for r in s["details"]]
        if (
            ids != ordered
            or s["pairs"] != len(TOPICS) * PAIRS["dev"]
            or len(set(ids)) != len(ids)
            or len(ids) != s["pairs"] * 2
            or not all(x.startswith("v9-dev-") for x in ids)
        ):
            raise ValueError("동일한 검증 자료로만 설정 선택")
    return min(
        GRID,
        key=lambda k: (
            -dev[k]["pairs_passed"],
            -dev[k]["passed"],
            dev[k]["counts"]["fact"].get("fail", 0),
            *GRID[k],
        ),
    )


def validate(folder, params, n, env):
    cfg = v7.read(folder / "run.json")
    end = v7.read(folder / "complete.json")
    adapter = v7.read(folder / "adapter/adapter_config.json")
    stats = env["tokens"][str(n)]
    rank, lr, dropout, epochs = params
    expected = {
        "r": rank,
        "alpha": 2 * rank,
        "lr": lr,
        "dropout": dropout,
        "epochs": epochs,
        "rows": n,
        "steps": stats["steps"],
        "seed": v7.SEED,
        "batch": v7.BATCH,
        "revision": env["revision"],
        "quantization": "NF4",
    }
    logs = v7.build.load(folder / "metrics.jsonl")
    if (
        any(cfg[k] != v for k, v in expected.items())
        or not logs
        or [x["step"] for x in logs]
        != sorted({1, *range(25, stats["steps"] + 1, 25), stats["steps"]})
        or not all(math.isfinite(r["mean_loss"]) and math.isfinite(r["grad_norm"]) for r in logs)
        or any(end[k] != v for k, v in logs[-1].items())
        or end["targets"] != stats["targets"]
        or adapter["r"] != rank
        or adapter["lora_alpha"] != 2 * rank
        or adapter["lora_dropout"] != dropout
        or set(adapter["target_modules"]) != {"q_proj", "v_proj"}
        or adapter["revision"] != env["revision"]
        or end["adapter_sha256"] != pc.digest(folder / v7.WEIGHT)
        or end["config_sha256"] != pc.digest(folder / "adapter/adapter_config.json")
    ):
        raise ValueError(f"모델/로그 불일치 {folder.name}")


def predict(rt, tok, out, name, split, rows):
    from peft import PeftModel

    if name in ("base", "v6", "v7-e"):
        model = v7.load_model(rt, v8.ROOT / "reply-v7", name)
    else:
        folder = PRIOR if name == "v8-30k" else out
        model = PeftModel.from_pretrained(
            rt.load_model(), folder / name / "adapter", is_trainable=False
        ).eval()
    if split == "v7":
        return v7.predict(rt, tok, model, rows)
    results = []
    with rt.torch.inference_mode():
        for offset in range(0, len(rows), v7.BATCH):
            batch = rows[offset : offset + v7.BATCH]
            ids = [v8.encode(tok, r) for r in batch]
            width = max(map(len, ids))
            output = model.generate(
                input_ids=rt.torch.tensor(
                    [[tok.eos_token_id] * (width - len(x)) + x for x in ids], device="cuda"
                ),
                attention_mask=rt.torch.tensor(
                    [[0] * (width - len(x)) + [1] * len(x) for x in ids], device="cuda"
                ),
                do_sample=False,
                num_beams=1,
                use_cache=True,
                pad_token_id=tok.eos_token_id,
                max_new_tokens=pc.MAX_NEW,
            )
            texts = tok.batch_decode(output[:, width:], skip_special_tokens=True)
            results.extend(
                dict(id=r["id"], answer=text.strip()) for r, text in zip(batch, texts, strict=True)
            )
    return results


def legacy(split):
    path = v7.HERE if split == "v7" else v8.DATA
    return [r | dict(mode="legacy") for r in v7.build.load(path / "test.jsonl")]


def replay():
    """저장된 V8 답변의 원점수를 대조하고 새 기준의 미통과 목록을 남긴다."""
    result = {}
    for split, tag, report in [("v8", "test", "comparison"), ("v7", "regression", "regression")]:
        rows = legacy(split)
        answers = v7.read(PRIOR / f"{tag}-v8-30k.json")
        old = prev.summarize(rows, answers)
        if old != v7.read(PRIOR / f"{report}.json")["v8-30k"]:
            raise ValueError("V8 기록 불일치")
        new = summarize(rows, answers)
        cases = [
            dict(
                id=row["id"],
                topic=row["topic"],
                facts=row["facts"],
                history=row.get("history", []),
                question=row["question"],
                answer=pred["answer"],
                previous_pass=passed(before),
                grade=g,
            )
            for row, pred, before, g in zip(
                rows, answers, old["details"], new["details"], strict=True
            )
            if not passed(g)
        ]
        result[split] = dict(
            original=old["passed"],
            strict=new["passed"],
            pairs=new["pairs_passed"],
            topics={k: new["topics"][k] for k in prev.TOPICS},
            cases=cases,
        )
    return result


def changes(rows, answers):
    # 두 모델에 동일한 엄격 기준을 적용한다. 과거 채점기의 점수는 따로 보관한다.
    before, after = [summarize(rows, answers[k])["details"] for k in ("v8-30k", FINAL)]
    groups = {"fixed": [], "regressed": [], "still_missed": [], "retained": []}
    for a, b in zip(before, after, strict=True):
        if passed(a):
            group = "retained" if passed(b) else "regressed"
        else:
            group = "fixed" if passed(b) else "still_missed"
        groups[group].append(a["id"])
    return groups


def run(out, verify):
    data = inputs()
    fixed = manifest()
    rt = tok = None
    if not verify:
        import runtime as rt

        if not rt.torch.cuda.is_available() or fixed["revision"] != rt.REV:
            raise RuntimeError("기준 모델과 같은 리비전의 CUDA 환경 필요")
        rt.BASE = pc.ROOT / "var/buildwise-serverless/base" / rt.REV
        tok = rt.load_tokenizer()
        samples, tokens = encode_all(data, tok, retain=True)
        v7.frozen(DATA / "local-tokens.json", tokens, True)
        out.mkdir(parents=True, exist_ok=True)
        v7.frozen(
            out / "environment.json",
            dict(
                revision=rt.REV,
                gpu=rt.torch.cuda.get_device_name(),
                torch=rt.torch.__version__,
                tokens=tokens,
            ),
            False,
        )
    v7.frozen(out / "manifest.json", fixed, verify)
    env = v7.read(out / "environment.json")
    if env["revision"] != fixed["revision"] or env["tokens"] != v7.read(DATA / "local-tokens.json"):
        raise ValueError("실험 환경 불일치")

    def train(name, params, n):
        folder = out / name
        if not verify and not (folder / "complete.json").exists():
            v7.train_variant(rt, tok, samples[:n], folder, params)
            gc.collect()
            rt.torch.cuda.empty_cache()
        validate(folder, params, n, env)

    def assess(name, split):
        path = out / f"{split}-{name}.json"
        if not verify and not path.exists():
            v7.write(path, predict(rt, tok, out, name, split, data[split]))
            gc.collect()
            rt.torch.cuda.empty_cache()
        preds = v7.read(path)
        grader = {"v7": v7.evaluate.score, "v8": prev.summarize}.get(split, summarize)
        scores = grader(data[split], preds)
        print(
            name,
            split,
            scores.get("passed", scores["counts"].get("pass")),
            scores["pairs_passed"],
            flush=True,
        )
        return scores, preds

    dev = {}
    for name, params in GRID.items():
        train(name, params, PILOT)
        dev[name], _ = assess(name, "dev")
    best = choose(dev)
    v7.frozen(out / "selection.json", dict(selected=best, scores=dev), verify)
    # 전체 학습도 동일한 원본에서 새로 시작한다. 후보 검증 뒤에는 선택을 다시 하지 않는다.
    train(FINAL, GRID[best], N_TRAIN)
    v7.frozen(out / "final-dev.json", assess(FINAL, "dev")[0], verify)
    final = {}
    answers = {}
    for name in (*BASELINES, FINAL):
        final[name], answers[name] = assess(name, "test")
    v7.frozen(out / "comparison.json", final, verify)
    blind, key = v8.blind_review(data["test"], answers)
    v7.frozen(out / "review-blank.json", blind, verify)
    v7.frozen(out / "review-key.json", key, verify)
    for split in ("v7", "v8"):
        data[split] = legacy(split)
        history = {}
        predictions = {}
        for name in ("v8-30k", FINAL):
            history[name], predictions[name] = assess(name, split)
        v7.frozen(out / f"{split}-regression.json", history, verify)
        v7.frozen(out / f"{split}-changes.json", changes(data[split], predictions), verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check", "tokens", "run", "verify"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command in ("check", "tokens"):
        data = inputs()
        _, revision = previous()
        if args.command == "check":
            result = replay()
            v7.frozen(DATA / "v8-audit.json", result, False)
            print(
                "V8 저장 답변 재채점", {k: (v["original"], v["strict"]) for k, v in result.items()}
            )
        if args.command == "tokens":
            _, stats = encode_all(data, MacTokenizer(revision), retain=False)
            v7.frozen(DATA / "local-tokens.json", stats, False)
            print(stats)
        print("PASS", {s: len(rows) for s, rows in data.items()}, list(GRID))
    elif args.out is None:
        parser.error("--out 필요")
    else:
        run(args.out, args.command == "verify")
