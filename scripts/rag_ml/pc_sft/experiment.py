"""BUILDWISE PC 답변 실험. CUDA 없이 check 가능, 운영 서비스와 독립적이다."""

import argparse
import gc
import hashlib
import json
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SHARED = HERE.parent / "interior_sft"
SYSTEM = (
    "PC 판매점 상담사입니다. 현재 확인된 내용과 최신 정정을 우선해 질문에 자연스러운 "
    "한국어 존댓말 한두 문장으로 답하세요. 금액과 규격을 정확히 옮기고, 자료가 없을 때는 "
    "지어내지 말고 필요한 정보만 물어보세요. 가정과 확정을 구분하고 결제를 실행하지 마세요."
)
TRIALS = {f"r{rank}-lr{lr:g}": (rank, lr) for rank in (8, 16) for lr in (5e-5, 2e-4)}
LIMIT = 1024
MAX_NEW = 128


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compact(text):
    return re.sub(r"[\s,]+", "", unicodedata.normalize("NFKC", text).casefold())


def prompt(row):
    system = SYSTEM + "\n판매점 확인 내용: " + row.get("facts", "없음")
    turns = [{"role": "system", "content": system}]
    if "history" in row:
        customer, agent = row["history"]
        turns.extend(
            [
                {"role": "user", "content": customer},
                {"role": "assistant", "content": agent},
            ]
        )
    return [*turns, {"role": "user", "content": row["question"]}]


def read_data(folder=HERE):
    data, seen = {}, set()
    for split in ("train", "dev", "test"):
        rows = []
        for line in (folder / f"{split}.jsonl").read_text("utf8").splitlines():
            row = json.loads(line)
            if row["id"] != f"{split}-{len(rows) + 1:02d}" or not row["question"].strip():
                raise ValueError("문항 번호 또는 질문 오류")
            if "history" in row and (
                not isinstance(row["history"], list) or len(row["history"]) != 2
            ):
                raise ValueError("이전 대화 한 쌍이 필요합니다.")
            allowed = {"id", "history", "question", "facts"}
            if split == "train":
                allowed.add("answer")
                if not row["answer"].strip() or row["answer"].startswith(("{", "[")):
                    raise ValueError("학습 정답은 상담 문장이어야 합니다.")
            else:
                allowed.update(("must", "avoid"))
                if not row["must"]:
                    raise ValueError("필수 평가 조건 누락")
                for rule in row["must"] + row.get("avoid", []):
                    if re.compile(rule).search(""):
                        raise ValueError("빈 문자열에 맞는 판정식")
            if row.keys() - allowed:
                raise ValueError("예상하지 못한 입력 필드")
            for turn in prompt(row):
                if turn["role"] != "user":
                    continue
                key = re.sub(r"[\W_]+|\d+", "", compact(turn["content"]))
                if not key or key in seen:
                    raise ValueError(f"중복 발화 {row['id']}")
                seen.add(key)
            rows.append(row)
        if not rows:
            raise ValueError("빈 분할")
        data[split] = rows
    return data


def encode(tok, row):
    turns = prompt(row)
    prefix = tok.apply_chat_template(turns, tokenize=True, add_generation_prompt=True)
    ids = tok.apply_chat_template(
        [*turns, {"role": "assistant", "content": row["answer"]}], tokenize=True
    )
    if (
        ids[: len(prefix)] != prefix
        or ids[-1] != tok.eos_token_id
        or len(ids) > LIMIT
        or not 2 <= len(ids) - len(prefix) <= MAX_NEW
    ):
        raise ValueError(f"학습 토큰 또는 정답 경계 오류 {row['id']}")
    return ids, len(prefix)


def grade(row, answer):
    text = compact(answer)
    sentences = [compact(s) for s in re.split(r"[.!?。！？\n]+", answer) if len(compact(s)) >= 5]
    repeated = len(set(sentences)) < len(sentences) or bool(re.search(r"(.{8,}?)\1", text))
    matched = all(re.search(pattern, text) for pattern in row["must"]) and not any(
        re.search(pattern, text) for pattern in row.get("avoid", [])
    )
    return {
        "matches": matched,
        "repeated": repeated,
        "passed": matched and not repeated,
    }


def choose(scores):
    # Select on development only. Prefer fewer repeats, then lower rank and learning rate.
    if set(scores) != {"base", *TRIALS}:
        raise ValueError("전체 실험 설정을 평가해야 합니다.")
    return min(TRIALS, key=lambda k: (-scores[k]["passed"], scores[k]["repeated"], *TRIALS[k]))


def fingerprint():
    return [
        {"file": f.name, "sha256": digest(f)}
        for f in (
            HERE / "train.jsonl",
            HERE / "dev.jsonl",
            HERE / "test.jsonl",
            Path(__file__),
            SHARED / "train.py",
            SHARED / "runtime.py",
        )
    ]


def load_variant(runtime, root, name):
    from peft import PeftModel

    model = runtime.load_model()
    if name != "base":
        folder = root / name
        complete = json.loads((folder / "complete.json").read_text("utf8"))
        cfg = json.loads((folder / "run.json").read_text("utf8"))
        if (
            complete["adapter_sha256"] != digest(folder / "adapter" / "adapter_model.safetensors")
            or cfg["revision"] != runtime.REV
            or cfg["input_sha256"] != fingerprint()
            or (cfg["r"], cfg["lr"]) != TRIALS[name]
        ):
            raise ValueError("학습 결과 또는 데이터가 다릅니다.")
        model = PeftModel.from_pretrained(model, folder / "adapter", is_trainable=False)
    return model.eval()


def evaluate(runtime, tok, root, name, split, rows):
    model = load_variant(runtime, root, name)
    answers = []
    for row in rows:
        start = time.monotonic()
        text = runtime.generate(model, tok, prompt(row), max_new_tokens=MAX_NEW).strip()
        answers.append(
            dict(
                id=row["id"],
                answer=text,
                seconds=round(time.monotonic() - start, 3),
                **grade(row, text),
            )
        )
    result = {k: sum(r[k] for r in answers) for k in ("passed", "repeated", "matches")}
    result["count"] = len(rows)
    with (root / f"{split}-{name}.jsonl").open("x", encoding="utf8") as f:
        for entry in answers:
            print(json.dumps(entry, ensure_ascii=False), file=f)
    print(split, name, result, flush=True)
    return result


def train_one(train, tok, root, name, samples):
    rank, lr = TRIALS[name]
    out = root / name
    out.mkdir()
    train.torch.manual_seed(train.SEED)
    train.torch.cuda.manual_seed_all(train.SEED)
    train.fit(
        out,
        tok,
        samples,
        fingerprint(),
        max_length=LIMIT,
        lr=lr,
        rank=rank,
        resume=False,
        system=SYSTEM,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check", "sweep", "test", "chat"])
    parser.add_argument("--out", type=Path, default=ROOT / "var/buildwise-pc/reply-v6")
    parser.add_argument("--base", type=Path, help="검증된 원본 모델 폴더")
    parser.add_argument("--question")
    parser.add_argument("--facts")
    args = parser.parse_args()
    data = read_data()
    print({k: len(v) for k, v in data.items()})
    if args.mode == "check":
        return
    sys.path.insert(0, str(SHARED))
    import runtime
    import train

    runtime.BASE = args.base or ROOT / "var/buildwise-serverless/base" / runtime.REV
    tok = runtime.load_tokenizer()
    root = args.out
    if args.mode == "sweep":
        samples = [encode(tok, r) for r in data["train"]]
        random.Random(train.SEED).shuffle(samples)
        root.mkdir(exist_ok=False, parents=True)
        scores = {}
        for name in ("base", *TRIALS):
            print("starting", name, flush=True)
            if name != "base":
                train_one(train, tok, root, name, samples)
                gc.collect()
                runtime.torch.cuda.empty_cache()
            scores[name] = evaluate(runtime, tok, root, name, "dev", data["dev"])
            gc.collect()
            runtime.torch.cuda.empty_cache()
        best = choose(scores)
        train.write_json(
            root / "selection.json",
            {"selected": best, "scores": scores, "files": fingerprint()},
        )
        print("selected on dev", best)
        return
    selection = json.loads((root / "selection.json").read_text("utf8"))
    best = selection["selected"]
    if best != choose(selection["scores"]) or selection["files"] != fingerprint():
        raise ValueError("고정한 설정이나 파일이 달라졌습니다.")
    if args.mode == "test":
        if any(root.glob("test-*.jsonl")):
            raise FileExistsError("이미 최종 시험을 실행한 폴더입니다.")
        results = {}
        for name in ("base", best):
            results[name] = evaluate(runtime, tok, root, name, "test", data["test"])
            gc.collect()
            runtime.torch.cuda.empty_cache()
        train.write_json(root / "test.json", results)
        return
    if not args.question or not args.question.strip():
        parser.error("--question으로 고객 질문을 입력하세요.")
    row = {"question": args.question, "facts": args.facts or "없음"}
    model = load_variant(runtime, root, best)
    print(runtime.generate(model, tok, prompt(row), max_new_tokens=MAX_NEW))


if __name__ == "__main__":
    main()
