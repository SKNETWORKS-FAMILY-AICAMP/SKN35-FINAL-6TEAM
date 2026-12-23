"""맥북 오프라인 준비와 별도 CUDA 환경의 학습·재검증 명령."""

import argparse
import gc
import math
from collections import Counter
from pathlib import Path

from checks import DATA, FOCUS, HERE, OLD, PAIRS, REPLAY, TOPICS, nine, prior, score, v7, v8

N = FOCUS + REPLAY
FINAL = "v10-60k"
PARAMS = prior.GRID["r16-lr0.0002"]
pc = v8.pc


def inputs():
    audit = v7.read(DATA / "audit.json")
    for name in ["sources.json", "retrieval.json", "train.jsonl", "dev.jsonl", "test.jsonl"]:
        if pc.digest(DATA / name) != audit["files"][name]:
            raise ValueError("입력 변경 " + name)
    results = {}
    ids = set()
    for s, n in {"train": N, **{k: len(TOPICS) * 2 * v for k, v in PAIRS.items()}}.items():
        rows = v7.build.load(DATA / (s + ".jsonl"))
        if len(rows) != n or Counter(x["topic"] for x in rows) != audit[s]["topics"]:
            raise ValueError("분할 수량 불일치")
        for r in rows:
            if (
                r["id"] in ids
                or not r["id"].startswith("v10-" + s + "-")
                or r["source"] != "synthetic"
                or ("answer" in r) != (s == "train")
                or ("expected" in r) == (s == "train")
            ):
                raise ValueError("ID 또는 입력 경계 오류")
            ids.add(r["id"])
            v8.messages(r)
        if s != "train" and (
            set(Counter(r["pair"] for r in rows).values()) != {2}
            or len({r["question"] for r in rows}) != n // 2
        ):
            raise ValueError("대조쌍 확인 필요")
        results[s] = rows
    return results


def previous():
    fixed = prior.manifest()
    v7.frozen(OLD / "manifest.json", fixed, True)
    chosen = v7.read(OLD / "selection.json")
    if (
        prior.choose(chosen["scores"]) != chosen["selected"]
        or prior.GRID[chosen["selected"]] != PARAMS
    ):
        raise ValueError("V9 선택 기록 변경")
    env = v7.read(OLD / "environment.json")
    if env["revision"] != fixed["revision"] or env["tokens"] != v7.read(
        nine.DATA / "local-tokens.json"
    ):
        raise ValueError("V9 환경 변경")
    prior.validate(OLD / prior.FINAL, PARAMS, nine.N_TRAIN, env)
    return fixed["revision"]


def encode_all(data, tok, *, retain):
    samples = []
    total = targets = width = longest = 0
    for i in range(0, N, v7.BATCH):
        batch = [v8.encode(tok, r) for r in data["train"][i : i + v7.BATCH]]
        ids, masks, labels = v7.collate(batch, tok.eos_token_id)
        for (seq, p), tokens, mask, y in zip(batch, ids, masks, labels, strict=True):
            if (
                [x for x in y if x != -100] != seq[p:]
                or [x for x, m in zip(tokens, mask, strict=True) if m] != seq[:-1]
                or tokens[-(len(seq) - p) :] != seq[p - 1 : -1]
            ):
                raise ValueError("프롬프트·패딩 학습 마스크 오류")
            total += len(seq)
            targets += len(seq) - p
            width = max(width, len(seq))
            longest = max(longest, len(seq) - p)
        if retain:
            samples.extend(batch)
        if (i + len(batch)) % 12000 == 0:
            print("토큰 확인", i + len(batch), flush=True)
    report = {
        str(N): dict(
            steps=math.ceil(N / v7.BATCH),
            tokens=total,
            targets=targets,
            max_seq=width,
            max_target=longest,
        )
    }
    for split in PAIRS:
        report[split] = dict(max_prompt=max(len(v8.encode(tok, x)) for x in data[split]))
    return samples, report


def tokens():
    tok = prior.MacTokenizer(previous())
    _, stats = encode_all(inputs(), tok, retain=False)
    v7.frozen(DATA / "local-tokens.json", stats, False)
    print(stats)


def exams():
    return {
        "v9": v7.build.load(nine.DATA / "test.jsonl"),
        "v8": prior.legacy("v8"),
        "v7": prior.legacy("v7"),
    }


def changes(left, right):
    groups = {"regressed": [], "fixed": [], "retained": [], "still_missed": []}
    for x, y in zip(left["details"], right["details"], strict=True):
        if x["id"] != y["id"]:
            raise ValueError("서로 다른 시험 비교")
        if nine.passed(x):
            key = "retained" if nine.passed(y) else "regressed"
        else:
            key = "fixed" if nine.passed(y) else "still_missed"
        groups[key].append(x["id"])
    return groups


def audit():
    previous()
    report = {}
    for split, rows in exams().items():
        name = "test" if split == "v9" else split
        snapshots = {}
        for model in ("v8-30k", prior.FINAL):
            answers = v7.read(OLD / f"{name}-{model}.json")
            fixed = nine.summarize(rows, answers)
            adjusted = score(rows, answers)
            snapshots[model] = dict(
                passed=fixed["passed"],
                topics=fixed["topics"],
                revised_passed=adjusted["passed"],
                changes=changes(fixed, adjusted),
                details=fixed["details"],
            )
        diff = changes(snapshots["v8-30k"], snapshots[prior.FINAL])
        missed = {k: set(diff[k]) for k in ("regressed", "still_missed")}
        errors = [
            dict(id=d["id"], topic=d["topic"], reason=d["reason"], group=key)
            for d in snapshots[prior.FINAL]["details"]
            for key, ids in missed.items()
            if d["id"] in ids
        ]
        for entry in snapshots.values():
            del entry["details"]
        report[split] = dict(models=snapshots, groups=diff, errors=errors)
        print(split, {k: len(v) for k, v in diff.items()})
    v7.frozen(DATA / "v9-audit.json", report, False)
    return report


def manifest():
    revision = previous()
    files = [
        HERE / "checks.py",
        HERE / "run_v10.py",
        HERE / "build_v10.py",
        DATA / "audit.json",
        DATA / "local-tokens.json",
        DATA / "v9-audit.json",
        OLD / "manifest.json",
        OLD / "selection.json",
        OLD / prior.FINAL / v7.WEIGHT,
        OLD / prior.FINAL / "adapter/adapter_config.json",
        nine.DATA / "test.jsonl",
        v8.DATA / "test.jsonl",
        v7.HERE / "test.jsonl",
    ]
    return dict(
        revision=revision,
        params=list(PARAMS),
        train=N,
        batch=v7.BATCH,
        seed=v7.SEED,
        inputs=[dict(file=str(p.relative_to(pc.ROOT)), sha256=pc.digest(p)) for p in files],
    )


def run(out, verify):
    data = inputs()
    fixed = manifest()
    data.update(exams())
    rt = tok = None
    if not verify:
        import runtime as rt

        if not rt.torch.cuda.is_available() or fixed["revision"] != rt.REV:
            raise RuntimeError("동일 리비전 CUDA 환경 필요")
        rt.BASE = pc.ROOT / "var/buildwise-serverless/base" / rt.REV
        tok = rt.load_tokenizer()
        samples, stats = encode_all(data, tok, retain=True)
        v7.frozen(DATA / "local-tokens.json", stats, True)
        out.mkdir(parents=True, exist_ok=True)
        v7.frozen(
            out / "environment.json",
            dict(
                revision=rt.REV,
                gpu=rt.torch.cuda.get_device_name(),
                torch=rt.torch.__version__,
                tokens=stats,
            ),
            False,
        )
    v7.frozen(out / "manifest.json", fixed, verify)
    env = v7.read(out / "environment.json")
    if env["revision"] != fixed["revision"] or env["tokens"] != v7.read(DATA / "local-tokens.json"):
        raise ValueError("학습 환경 오류")
    folder = out / FINAL
    if not verify and not (folder / "complete.json").exists():
        v7.train_variant(rt, tok, samples, folder, PARAMS)
        gc.collect()
        rt.torch.cuda.empty_cache()
    prior.validate(folder, PARAMS, N, env)
    history = v7.read(DATA / "v9-audit.json")
    for split in ("dev", "test", "v9", "v8", "v7"):
        rows = data[split]
        answers = {}
        models = (
            (*prior.BASELINES, prior.FINAL, FINAL)
            if split == "test"
            else ("v8-30k", prior.FINAL, FINAL)
        )
        for model in models:
            path = out / f"{split}-{model}.json"
            if not verify and not path.exists():
                origin = OLD if model == prior.FINAL else out
                v7.write(path, prior.predict(rt, tok, origin, model, split, rows))
                gc.collect()
                rt.torch.cuda.empty_cache()
            answers[model] = v7.read(path)
        # 이전 시험은 V9 당시 공통 기준을 유지한다. 새 채점기로 얻은 점수와 분리한다.
        grader = nine.summarize if split in history else score
        results = {name: grader(rows, pred) for name, pred in answers.items()}
        diff = changes(results[prior.FINAL], results[FINAL])
        report = dict(results=results, changes=diff)
        if split in history:
            report["revised"] = {name: score(rows, pred) for name, pred in answers.items()}
            passed = {d["id"] for d in results[FINAL]["details"] if nine.passed(d)}
            report["recovered"] = {
                k: sorted(set(ids) & passed)
                for k, ids in history[split]["groups"].items()
                if k in ("regressed", "still_missed")
            }
            if split != "v9":
                original = v8.summarize if split == "v8" else v7.evaluate.score
                report["original"] = {name: original(rows, pred) for name, pred in answers.items()}
        v7.frozen(out / f"{split}-comparison.json", report, verify)
        print(split, {k: v["passed"] for k, v in results.items()})
        if split == "test":
            sheet, key = v8.blind_review(rows, answers)
            v7.frozen(out / "review-blank.json", sheet, verify)
            v7.frozen(out / "review-key.json", key, verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check", "tokens", "run", "verify"))
    parser.add_argument("--out", type=Path, default=v8.ROOT / "reply-v10")
    args = parser.parse_args()
    if args.command == "tokens":
        tokens()
    elif args.command == "check":
        inputs()
        audit()
        manifest()
    else:
        run(args.out, args.command == "verify")
