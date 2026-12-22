"""V8 오프라인 입력 점검, CUDA 학습과 같은 입력을 사용한 모델 비교."""

import argparse
import gc
import math
import random
from collections import Counter
from pathlib import Path

from score import DATA, HERE, ROOT, TOPICS, summarize, v7

pc = v7.pc
PARAMS = v7.TRIALS["v7-e"][:3]
TRIALS = {
    "v8-3k": (3000, 1),
    "v8-10k": (10000, 1),
    "v8-30k": (30000, 1),
    "control-3k-x10": (3000, 10),
}
SYSTEM = pc.SYSTEM + (
    " 아래는 서버에서 확인한 최신 조건입니다. 한도·재고·견적은 서버 판정대로 설명하세요. "
    "금액 한 개만 요청하면 그 금액만 답하세요. 치수와 메모리 세대 판정을 전체 호환으로 확대하지 마세요."
)


def messages(row):
    history = row["history"]
    if len(history) not in (2, 4):
        raise ValueError("대화 순서 오류")
    turns = [dict(role="system", content=SYSTEM + "\n" + row["facts"])]
    turns.extend(
        dict(role="assistant" if i % 2 else "user", content=t) for i, t in enumerate(history)
    )
    turns.append(dict(role="user", content=row["question"]))
    if any(not t["content"].strip() or "<|" in t["content"] for t in turns):
        raise ValueError("잘못된 입력")
    return turns


def encode(tok, row):
    turns = messages(row)
    prefix = tok.apply_chat_template(turns, tokenize=True, add_generation_prompt=True)
    if "answer" not in row:
        if len(prefix) + pc.MAX_NEW > pc.LIMIT:
            raise ValueError("평가 길이 초과")
        return prefix
    answer = row["answer"]
    ids = tok.apply_chat_template([*turns, dict(role="assistant", content=answer)], tokenize=True)
    if (
        "<|" in answer
        or ids[: len(prefix)] != prefix
        or ids[-1] != tok.eos_token_id
        or len(ids) > pc.LIMIT
        or not 2 <= len(ids) - len(prefix) <= pc.MAX_NEW
    ):
        raise ValueError(f"학습 경계 오류 {row['id']}")
    return ids, len(prefix)


def inputs():
    data = {}
    ids = set()
    for split, n in (("train", 30000), ("dev", 120), ("test", 120)):
        rows = v7.build.load(DATA / f"{split}.jsonl")
        if len(rows) != n or Counter(x["topic"] for x in rows) != {k: n // 10 for k in TOPICS}:
            raise ValueError(f"{split} 수량 오류")
        for x in rows:
            if (
                x["id"] in ids
                or not x["id"].startswith(f"v8-{split}-")
                or ("answer" in x) != (split == "train")
                or ("expected" in x) == (split == "train")
                or x["source"] != "synthetic"
            ):
                raise ValueError("분할·정답·출처 오류")
            ids.add(x["id"])
        if split != "train" and set(Counter(x["pair"] for x in rows).values()) != {2}:
            raise ValueError("평가 쌍 불완전")
        data[split] = rows
    return data


def token_report(tok, data):
    samples = [encode(tok, x) for x in data["train"]]
    report = {}
    for name, (n, epochs) in TRIALS.items():
        part = samples[:n]
        report[name] = dict(
            steps=math.ceil(n / v7.BATCH) * epochs,
            tokens=sum(len(ids) for ids, _ in part) * epochs,
            targets=sum(len(ids) - p for ids, p in part) * epochs,
            max_seq=max(len(ids) for ids, _ in part),
            max_target=max(len(ids) - p for ids, p in part),
        )
    for split in ("dev", "test"):
        report[split] = dict(max_prompt=max(len(encode(tok, x)) for x in data[split]))
    return samples, report


def local_tokens(data):
    """맥북의 tokenizers로 고정 리비전의 도구 없는 텍스트 대화만 점검한다."""
    from tokenizers import Tokenizer

    rev = v7.read(ROOT / "reply-v7/v7-e/run.json")["revision"]
    base = pc.ROOT / "var/buildwise-serverless/base" / rev
    cfg = v7.read(base / "tokenizer_config.json")
    if "26 Jul 2024" not in cfg["chat_template"] or cfg["eos_token"] != "<|eot_id|>":
        raise ValueError("로컬 템플릿 확인 필요")
    backend = Tokenizer.from_file(str(base / "tokenizer.json"))

    class LocalTemplate:
        eos_token_id = backend.token_to_id(cfg["eos_token"])

        def apply_chat_template(self, turns, tokenize, add_generation_prompt=False):
            prompt = "<|begin_of_text|>"
            for turn in turns:
                prompt += f"<|start_header_id|>{turn['role']}<|end_header_id|>\n\n"
                if turn["role"] == "system":
                    prompt += "Cutting Knowledge Date: December 2023\nToday Date: 26 Jul 2024\n\n"
                prompt += turn["content"].strip() + "<|eot_id|>"
            if add_generation_prompt:
                prompt += "<|start_header_id|>assistant<|end_header_id|>\n\n"
            return backend.encode(prompt, add_special_tokens=False).ids

    tok = LocalTemplate()
    samples, stats = token_report(tok, data)
    for i in range(0, len(samples), v7.BATCH):
        batch = samples[i : i + v7.BATCH]
        ids, masks, labels = v7.collate(batch, tok.eos_token_id)
        for (values, p), seq, mask, label in zip(batch, ids, masks, labels, strict=True):
            if (
                [x for x in label if x != -100] != values[p:]
                or [x for x, w in zip(seq, mask, strict=True) if w] != values[:-1]
                or seq[-(len(values) - p) :] != values[p - 1 : -1]
            ):
                raise ValueError("답변 학습 위치 오류")
    v7.frozen(DATA / "local-tokens.json", stats, False)
    return stats


def manifest():
    selected = v7.read(ROOT / "reply-v7/selection.json")
    if v7.choose(selected["scores"]) != selected["selected"] or selected["selected"] != "v7-e":
        raise ValueError("V7 기준선 오류")
    folder = ROOT / "reply-v7/v7-e"
    v7.verify_variant(folder)
    files = [DATA / (s + ".jsonl") for s in ("train", "dev", "test")] + [
        HERE / "run_v8.py",
        HERE / "score.py",
        folder / v7.WEIGHT,
        folder / "adapter/adapter_config.json",
    ]
    return dict(
        files={p.name: pc.digest(p) for p in files},
        prior=v7.manifest(),
        trials={k: list(v) for k, v in TRIALS.items()},
        params=list(PARAMS),
    )


def choose(dev):
    if set(dev) != set(TRIALS):
        raise ValueError("누락된 학습 크기 또는 검증 외 모델")
    for scores in dev.values():
        if (
            scores["pairs"] != 60
            or len(scores["details"]) != 120
            or any(not x["id"].startswith("v8-dev-") for x in scores["details"])
        ):
            raise ValueError("검증 자료만 선택에 사용")
    return min(
        dev,
        key=lambda k: (
            -dev[k]["pairs_passed"],
            -dev[k]["passed"],
            dev[k]["counts"]["fact"].get("fail", 0),
            math.prod(TRIALS[k]),
            k,
        ),
    )


def verify_adapter(folder, revision, report):
    run = v7.read(folder / "run.json")
    end = v7.read(folder / "complete.json")
    cfg = v7.read(folder / "adapter/adapter_config.json")
    n, epochs = TRIALS[folder.name]
    rank, _, dropout = PARAMS
    if (
        run["revision"] != revision
        or cfg["revision"] != revision
        or run["rows"] != n
        or run["seed"] != v7.SEED
        or run["batch"] != v7.BATCH
        or run["epochs"] != epochs
        or run["steps"] != report["steps"]
        or end["step"] != report["steps"]
        or end["targets"] != report["targets"]
        or not math.isfinite(end["mean_loss"])
        or (run["r"], run["lr"], run["dropout"]) != PARAMS
        or (cfg["r"], cfg["lora_dropout"], cfg["lora_alpha"]) != (rank, dropout, rank * 2)
        or set(cfg["target_modules"]) != {"q_proj", "v_proj"}
        or pc.digest(folder / v7.WEIGHT) != end["adapter_sha256"]
        or pc.digest(folder / "adapter/adapter_config.json") != end["config_sha256"]
    ):
        raise ValueError(f"학습 결과 무결성 오류 {folder.name}")


def predict(rt, tok, root, name, items, *, legacy=False):
    if name in TRIALS:
        from peft import PeftModel

        model = PeftModel.from_pretrained(
            rt.load_model(), root / name / "adapter", is_trainable=False
        ).eval()
    else:
        model = v7.load_model(rt, ROOT / "reply-v7", name)
    if legacy:
        return v7.predict(rt, tok, model, items)
    # 모델별 대화 순서와 배치 내 패딩 폭을 고정한다.
    results = []
    with rt.torch.inference_mode():
        for i in range(0, len(items), v7.BATCH):
            rows = items[i : i + v7.BATCH]
            ids = [encode(tok, r) for r in rows]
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
                max_new_tokens=pc.MAX_NEW,
                use_cache=True,
                pad_token_id=tok.eos_token_id,
            )
            texts = tok.batch_decode(output[:, width:], skip_special_tokens=True)
            results.extend(
                dict(id=r["id"], answer=t.strip()) for r, t in zip(rows, texts, strict=True)
            )
    return results


def blind_review(rows, predictions):
    """가려진 모델 이름으로 동일 문항을 사람이 평가한다. 매핑 파일은 채점자에게 주지 않는다."""
    rng = random.Random(v7.SEED)
    sheet = []
    mapping = {}
    for i, row in enumerate(rows):
        names = list(predictions)
        rng.shuffle(names)
        for j, name in enumerate(names):
            code = f"{i + 1:03}-{j + 1}"
            mapping[code] = name
            sheet.append(
                dict(
                    code=code,
                    history=row["history"],
                    question=row["question"],
                    facts=row["facts"],
                    answer=predictions[name][i]["answer"],
                    naturalness=None,
                    helpful=None,
                    note="",
                )
            )
    return sheet, mapping


def run(out, verify):
    fixed = manifest()
    data = inputs()
    rt = tok = None
    if not verify:
        import runtime as rt

        if not rt.torch.cuda.is_available():
            raise RuntimeError("CUDA 전용 명령")
        rt.BASE = pc.ROOT / "var/buildwise-serverless/base" / rt.REV
        tok = rt.load_tokenizer()
        samples, report = token_report(tok, data)
        v7.frozen(DATA / "local-tokens.json", report, True)
        out.mkdir(parents=True, exist_ok=True)
        v7.frozen(
            out / "environment.json",
            dict(
                revision=rt.REV,
                gpu=rt.torch.cuda.get_device_name(),
                torch=rt.torch.__version__,
                tokens=report,
            ),
            False,
        )
    v7.frozen(out / "manifest.json", fixed, verify)
    env = v7.read(out / "environment.json")
    if env["revision"] != v7.read(ROOT / "reply-v7/v7-e/run.json")["revision"]:
        raise ValueError("기본 모델 리비전 불일치")

    def evaluate(name, split):
        path = out / f"{split}-{name}.json"
        if not verify and not path.exists():
            v7.write(path, predict(rt, tok, out, name, data[split], legacy=split == "regression"))
            gc.collect()
            rt.torch.cuda.empty_cache()
        preds = v7.read(path)
        return summarize(data[split], preds), preds

    dev = {}
    for name, (n, epochs) in TRIALS.items():
        folder = out / name
        if not verify and not (folder / "complete.json").exists():
            v7.train_variant(rt, tok, samples[:n], folder, (*PARAMS, epochs))
            gc.collect()
            rt.torch.cuda.empty_cache()
        verify_adapter(folder, env["revision"], env["tokens"][name])
        dev[name], _ = evaluate(name, "dev")
    selected = choose(dev)
    v7.frozen(out / "selection.json", dict(selected=selected, scores=dev), verify)
    scores = {}
    answers = {}
    for name in ("base", "v6", "v7-e", selected):
        scores[name], answers[name] = evaluate(name, "test")
    v7.frozen(out / "comparison.json", scores, verify)
    # 서버 판정이 없었던 과거 입력에서도 개선되는지, 모델 확정 후에만 확인한다.
    data["regression"] = v7.build.load(v7.HERE / "test.jsonl")
    regression = {name: evaluate(name, "regression")[0] for name in ("v7-e", selected)}
    v7.frozen(out / "regression.json", regression, verify)
    sheet, mapping = blind_review(data["test"], answers)
    v7.frozen(out / "review-blank.json", sheet, verify)
    v7.frozen(out / "review-key.json", mapping, verify)
    print({k: s["pairs_passed"] for k, s in scores.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["check", "tokens", "run", "verify"])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command in ("check", "tokens"):
        manifest()
        data = inputs()
        for rows in data.values():
            for row in rows:
                messages(row)
        if args.command == "tokens":
            print(local_tokens(data))
        print("PASS", {k: len(rows) for k, rows in data.items()})
    elif args.out is None:
        parser.error("--out 필요")
    else:
        run(args.out, args.command == "verify")
