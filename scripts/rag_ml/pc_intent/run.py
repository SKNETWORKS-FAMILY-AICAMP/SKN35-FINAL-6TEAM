"""Offline PC purchase intent training, validation and paired evaluation."""

import argparse
import gc
import hashlib
import json
import math
import random
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLED = (HERE / "runtime.py").is_file()
DATA = HERE if BUNDLED else HERE.parents[2] / "var/buildwise-pc/intent-v1"
SPLITS = ("train", "validation", "test")
NEW_VALIDATION = "validation_new"
V5_VALIDATION = "validation_v5"
EXTRA_VALIDATIONS = {
    "intent-v4": (NEW_VALIDATION,),
    "intent-v5": (NEW_VALIDATION, V5_VALIDATION),
}
ROUTES = {"recommend", "compare", "price", "compatibility", "spec", "stock", "support"}
INTENTS = ROUTES | {"build", "upgrade", "change", "what_if", "recall", "accept", "unclear"}
NUMBERS = {"budget_krw", "gpu_krw", "trial_budget_krw", "trial_gpu_krw", "hz", "fps"}
LISTS = {"uses", "keep", "exclude", "prefer", "items"}
CATEGORIES = {
    "scope": {"tower", "with_monitor"},
    "resolution": {"FHD", "QHD", "4K"},
    "ask": {"budget", "usage", "target", "scope", "reference"},
}
FORMAT = "PC 구매 상담의 마지막 고객 의도를 JSON 객체 하나로만 출력한다. "
ROUTE = "intent는 recommend(추천), compare(비교), price(가격), compatibility(호환), spec(사양·구성), stock(재고), support(고장·수리)"
PROMPTS = {
    "route": FORMAT + ROUTE + " 중 하나다. intent만 출력한다.",
    "plan": FORMAT
    + ROUTE
    + ", build(신규 조립), upgrade(기존 PC 개선), change(확정 변경), what_if(가정), recall(기존 조건 조회), accept(추천안 수락), unclear(대상 불명) 중 하나다. "
    "현재 유효한 고객 조건만 누적하고 정정·철회는 반영한다. 없으면 키를 생략한다. "
    "budget_krw(전체), gpu_krw(GPU), trial_budget_krw·trial_gpu_krw(가정만)는 원 정수. "
    "scope(tower/with_monitor), uses(게임·앱·용도), resolution(FHD/QHD/4K), hz(화면 주사율), fps(명시한 목표 프레임), "
    "keep(재사용), exclude(제외), prefer(선호), items(현재 문의 대상). uses,keep,exclude,prefer,items는 문자열 배열. "
    "후보 지칭을 실제 이름으로 해석한다. 본체만 구매할 때 tower. 용도는 주 목적부터 통용 정식 명칭으로 기록한다. "
    "예: 배그→배틀그라운드, 롤→리그 오브 레전드, 글카→그래픽카드, 램→메모리. "
    "추가 질문이 꼭 필요할 때만 ask(budget/usage/target/scope/reference)를 넣는다. "
    "가격과 예산, 주사율과 목표 프레임을 구분하고 사양·모델·답을 지어내지 않는다.",
}
MAX_LENGTH = 1024
MAX_NEW = 256


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def valid(target, task):
    if not isinstance(target, dict) or type(target.get("intent")) is not str:
        return False
    if task == "route":
        return set(target) == {"intent"} and target["intent"] in ROUTES
    if target["intent"] not in INTENTS or target.keys() - NUMBERS - LISTS - CATEGORIES.keys() - {
        "intent"
    }:
        return False
    for k, v in target.items():
        if k in NUMBERS and not (type(v) is int and 0 < v <= 1_000_000_000):
            return False
        if k in LISTS and not (
            isinstance(v, list)
            and v
            and all(type(x) is str and x.strip() for x in v)
            and len(v) == len(set(v))
        ):
            return False
        if k in CATEGORIES and not (type(v) is str and v in CATEGORIES[k]):
            return False
    if ({"trial_budget_krw", "trial_gpu_krw"} & target.keys()) and target["intent"] != "what_if":
        return False
    return not set(target.get("prefer", [])).intersection(target.get("exclude", []))


def messages(row):
    return [{"role": "system", "content": PROMPTS[row["task"]]}] + [
        {"role": "user" if i % 2 == 0 else "assistant", "content": text}
        for i, text in enumerate(row["turns"])
    ]


def check(folder):
    info = json.loads((folder / "manifest.json").read_text("utf8"))
    if info["version"] != 1 or info["prompts"] != PROMPTS:
        raise ValueError("데이터와 학습 지침 버전이 다릅니다.")
    groups, seen, rows, utterances = {}, {}, {}, {}
    extra = EXTRA_VALIDATIONS.get(info.get("dataset"), ())
    for split in (*SPLITS, *extra):
        file = folder / f"{split}.jsonl"
        if digest(file) != info["files"][file.name]:
            raise ValueError(f"{split} SHA-256 mismatch")
        rows[split] = [json.loads(line) for line in file.read_text("utf8").splitlines()]
        stats = Counter()
        for i, row in enumerate(rows[split]):
            turns = row["turns"]
            group = row["group"]
            task = row["task"]
            if not (
                turns
                and len(turns) % 2
                and all(
                    isinstance(t, str) and t.strip() and "<|" not in t and "|>" not in t
                    for t in turns
                )
                and task in PROMPTS
                and valid(row["target"], task)
            ):
                raise ValueError(f"{split}:{i + 1} 데이터 형식 오류")
            if extra and task == "route" and row["source"] != "aihub102":
                source = "synthetic_route" if split == "train" else "authored_route"
                if split not in ("train", *extra) or row["source"] != source or len(turns) != 1:
                    raise ValueError("가상 Route 분할 오류")
            elif row["source"] == "aihub102":
                if split in extra:
                    raise ValueError("신규 검증에는 별도 작성한 사례만 허용합니다.")
                if task != "route" or row["locator"][0] != (
                    "Training" if split == "train" else "Validation"
                ):
                    raise ValueError("AI Hub 분할 오류")
            elif task != "plan" or row["source"] != (
                "synthetic" if split == "train" else "authored"
            ):
                raise ValueError("합성 분할 오류")
            if group in groups:
                raise ValueError("평가 그룹 중복")
            groups[group] = split
            for utterance in turns[::2]:
                part = re.sub(r"\W", "", unicodedata.normalize("NFKC", utterance).casefold())
                if utterances.setdefault(part, split) != split:
                    raise ValueError("분할 간 고객 발화 중복")
            text = " ".join(turns[::2])
            normalized = re.sub(r"\W", "", unicodedata.normalize("NFKC", text).casefold())
            if normalized in seen:
                raise ValueError(f"중복 입력 {split}:{i + 1} ({group}) / {seen[normalized]}")
            seen[normalized] = group
            stats[row["source"] + "/" + row["target"]["intent"]] += 1
        if not stats or stats != info["counts"][split]:
            raise ValueError("분할별 건수 불일치")
        if split in extra and {r["task"] for r in rows[split]} != set(PROMPTS):
            raise ValueError("신규 검증에 Route와 Plan이 모두 필요합니다.")
        print(
            split, len(rows[split]), dict(sorted(Counter(e["source"] for e in rows[split]).items()))
        )
    return rows


def tokenize(tok, rows):
    samples = []
    for split, entries in rows.items():
        sizes = []
        for row in entries:
            prompt = messages(row)
            prefix = tok.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True)
            ids = tok.apply_chat_template(
                [*prompt, {"role": "assistant", "content": dumps(row["target"])}], tokenize=True
            )
            if (
                ids[: len(prefix)] != prefix
                or ids[-1] != tok.eos_token_id
                or not 2 <= len(ids) - len(prefix) <= MAX_NEW
                or len(ids) > MAX_LENGTH
            ):
                raise ValueError(f"{split} 토큰 길이 또는 정답 경계 오류. 학습을 중단합니다.")
            sizes.append(len(ids))
            if split == "train":
                samples.append((ids, len(prefix)))
        print(split, "max tokens", max(sizes))
    return samples


def unique_fields(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("duplicate key")
    return d


def rag_queries(state):
    """Preview technical search terms only. Prices, stock and budget checks stay local."""
    if state.get("ask") or state.get("intent") not in {
        "build",
        "upgrade",
        "recommend",
        "compare",
        "spec",
        "compatibility",
        "change",
        "what_if",
    }:
        return []
    terms = [*state.get("items", []), *state.get("keep", [])]
    if state.get("resolution"):
        terms.append(state["resolution"])
    if state.get("fps"):
        terms.append(f"{state['fps']}fps")
    if state.get("intent") == "compatibility":
        terms.append("호환")
    return [
        " ".join(filter(None, [use, *terms])) for use in state.get("uses", [""]) if use or terms
    ]


def score(rows, outputs):
    correct = Counter()
    gold = Counter()
    predicted = Counter()
    per_field = Counter()
    totals = Counter()
    for row, text in zip(rows, outputs, strict=True):
        expected = row["target"]
        try:
            got = json.loads(text, object_pairs_hook=unique_fields)
            if not valid(got, row["task"]):
                raise ValueError("invalid")
            correct["valid_json_schema"] += 1
        except ValueError:
            got = {}
        a, b = expected["intent"], got.get("intent")
        gold[a] += 1
        predicted[b] += 1
        if a == b:
            correct[a] += 1
            correct["intent"] += 1
        correct["exact"] += int(expected == got)
        if queries := rag_queries(expected):
            correct["search_total"] += 1
            correct["search_match"] += int(queries == rag_queries(got))
        elif row["task"] == "plan":
            correct["skip_total"] += 1
            correct["skip_match"] += int(bool(got) and not rag_queries(got))
        for k in (expected.keys() | got.keys()) - {"intent"}:
            totals[k] += 1
            per_field[k] += int(got.get(k) == expected.get(k))
    n = len(rows)
    metrics = {
        "n": n,
        "valid": correct["valid_json_schema"] / n,
        "accuracy": correct["intent"] / n,
        "macro_f1": sum(2 * correct[k] / (gold[k] + predicted[k]) for k in gold) / len(gold),
        "exact_match": correct["exact"] / n,
        "per_intent": {k: [correct[k], gold[k]] for k in sorted(gold)},
        "fields": {k: [per_field[k], totals[k]] for k in sorted(totals)},
    }
    if correct["search_total"] + correct["skip_total"]:
        metrics["query_match"] = [correct["search_match"], correct["search_total"]]
        metrics["skip_match"] = [correct["skip_match"], correct["skip_total"]]
    return metrics


def show_progress(label, done, total, detail=""):
    bar = ("#" * (20 * done // total)).ljust(20, "-")
    text = f"{label} [{bar}] {done / total:6.2%} | {done}/{total}{detail}"
    if sys.stdout.isatty():
        print("\r\033[2K" + text, end="\n" if done == total else "", flush=True)
    else:
        print(text, flush=True)


def training_progress(metrics):
    eta = metrics["eta_seconds"]
    remaining = "계산 중" if eta is None else f"{math.ceil(eta / 60)}분"
    show_progress(
        "학습",
        metrics["step"],
        metrics["total"],
        f" | loss {metrics['loss']:.4f} | 남은 학습 {remaining}",
    )


def evaluate(out, rows, splits, tok, *, progress=False):
    from peft import PeftModel
    from runtime import load_model

    complete = json.loads((out / "complete.json").read_text("utf8"))
    if digest(out / "adapter/adapter_model.safetensors") != complete["adapter_sha256"]:
        raise ValueError("어댑터 해시 오류")
    model = PeftModel.from_pretrained(load_model(), out / "adapter", is_trainable=False).eval()
    for split in splits:
        print(f"{split} | {len(rows[split])}건 | 기본 모델과 학습 모델 비교", flush=True)
        evaluate_split(out, rows, split, tok, model, progress=progress)


def evaluate_split(out, rows, split, tok, model, *, progress):
    from runtime import generate
    from train import write_json

    report = {}
    for task in PROMPTS:
        subset = [r for r in rows[split] if r["task"] == task]
        prompts = [messages(r) for r in subset]

        def answers(prompts, task, label):
            outputs = []
            for prompt in prompts:
                outputs.append(
                    generate(model, tok, prompt, max_new_tokens=40 if task == "route" else MAX_NEW)
                )
                if progress:
                    show_progress(f"{split} {task} {label}", len(outputs), len(prompts))
            return outputs

        with model.disable_adapter():
            base = answers(prompts, task, "base")
        tuned = answers(prompts, task, "adapter")
        report[task] = {"base": score(subset, base), "adapter": score(subset, tuned)}
        if progress:
            for label, metrics in report[task].items():
                print(
                    f"{task} {label} | Accuracy {metrics['accuracy']:.2%} | "
                    f"Exact Match {metrics['exact_match']:.2%}",
                    flush=True,
                )
        else:
            print(task, dumps(report[task]), flush=True)
        write_json(
            out / f"{split}-{task}-predictions.json",
            [
                {"group": r["group"], "base": a, "adapter": b}
                for r, a, b in zip(subset, base, tuned, strict=True)
            ],
        )
    write_json(out / f"{split}-metrics.json", report)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["check", "train", "resume", "validation", "test"])
    parser.add_argument("--dataset", choices=["v1", "v2", "v3", "v4", "v5"], default="v1")
    parser.add_argument("--run")
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args(argv)
    name = f"pc-{args.dataset}" if args.run is None else args.run
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,55}", name):
        parser.error("실행 이름은 영문, 숫자, -, _ 조합입니다.")
    data = DATA.parent / f"intent-{args.dataset}"
    manifest = data / "manifest.json"
    if not manifest.is_file():
        parser.error(f"데이터 파일이 없습니다. {manifest}")
    info = json.loads(manifest.read_text("utf8"))
    if info.get("dataset", "intent-v1") != data.name:
        parser.error("선택한 버전과 데이터 폴더의 manifest가 다릅니다.")
    out = data / "runs" / name
    print(f"{args.dataset.upper()} | {args.mode} | {data}", flush=True)
    rows = check(data)
    if args.mode == "check":
        print("데이터 검사 통과. 학습은 실행하지 않았습니다.")
        return
    splits = (
        ["test"] if args.mode == "test" else ["validation", *EXTRA_VALIDATIONS.get(data.name, ())]
    )
    print(f"결과 폴더 | {out}", flush=True)
    if args.mode == "train" and out.exists():
        parser.error("기존 실행을 보존합니다. 새 학습에는 --run으로 다른 이름을 지정하세요.")
    if args.mode == "resume" and (
        (out / "complete.json").exists() or not (out / "resume.pt").is_file()
    ):
        parser.error("완료된 실행이거나 재개할 체크포인트가 없습니다.")
    if args.mode in {"validation", "test"}:
        if not (out / "complete.json").is_file():
            parser.error("학습 완료 기록이 없습니다.")
        splits = [s for s in splits if not (out / f"{s}-metrics.json").is_file()]
        if not splits:
            print(f"기존 평가 결과를 보존합니다. {out}")
            return
    if not BUNDLED:
        sys.path.insert(0, str(HERE.parent / "interior_sft"))
    from runtime import BASE, load_tokenizer, torch
    from train import SEED, fit

    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise SystemExit("CUDA BF16 GPU가 필요합니다.")
    if not (BASE / "tokenizer.json").is_file() or not any(BASE.glob("*.safetensors")):
        raise SystemExit(f"기존 기본 모델 폴더를 확인하세요. {BASE}")
    tok = load_tokenizer()
    samples = tokenize(tok, rows)
    files = [{"file": "manifest.json", "sha256": digest(manifest)}]
    if args.mode in {"train", "resume"}:
        resume = args.mode == "resume"
        out.mkdir(parents=True, exist_ok=resume)
        random.Random(SEED).shuffle(samples)
        torch.manual_seed(SEED)
        torch.cuda.manual_seed_all(SEED)
        fit(
            out,
            tok,
            samples,
            files,
            max_length=MAX_LENGTH,
            lr=5e-5,
            resume=resume,
            system=PROMPTS,
            on_progress=training_progress if args.progress else None,
        )
        # PEFT can retain cyclic references to the training model until collection.
        gc.collect()
        torch.cuda.empty_cache()
    config = json.loads((out / "run.json").read_text("utf8"))
    if config["input_sha256"] != files or config["system"] != PROMPTS:
        raise ValueError("학습 당시 데이터와 다릅니다.")
    evaluate(out, rows, splits, tok, progress=args.progress)
    for split in splits:
        report = out / f"{split}-metrics.json"
        if not report.is_file():
            raise SystemExit(f"평가 결과 파일이 없습니다. {report}")
        print(f"{split} | {report}")
    print("시험 완료" if args.mode == "test" else "검증 완료")


if __name__ == "__main__":
    main()
