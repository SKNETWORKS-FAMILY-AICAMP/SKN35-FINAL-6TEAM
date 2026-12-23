"""V12 사전 검사와 수동 CUDA 실행. 클라우드 생성, 자료 전송, 배포 작업은 없다."""

import argparse
import gc
from collections import Counter
from pathlib import Path

from assessment import (
    ALL,
    DATA,
    FINAL,
    HERE,
    OLD,
    V10,
    V11,
    audit,
    nine,
    pc,
    plan,
    previous,
    score,
    ten,
    track,
    v7,
    v8,
)

DEV = {**plan.DEV, "dev12": score}
EXAMS = {**plan.EXAMS, "test12": score}
GRID = {f"r{r}-lr{lr:g}": (r, lr, 0.05, 1) for r in (16, 32) for lr in (0.0001, 0.0002)}
MIX = 25000
SIZES = {"focus": 12500, "dev": 144, "test": 576}
FLOORS = {"v7": 100, "v8": 118, "v9": 793, "v10": 634, "test": 226}
PRIOR = previous.prior


def inputs():
    data = plan.inputs()
    meta = v7.read(DATA / "audit.json")
    for path, digest in meta["files"].items():
        if pc.digest(DATA / path) != digest:
            raise ValueError("V12 입력 변경 " + path)
    if meta["v9_digest"] != pc.digest(nine.DATA / "train.jsonl") or meta[
        "v11_digest"
    ] != pc.digest(previous.DATA / "focus.jsonl"):
        raise ValueError("과거 원본 변경")
    old = data["focus"][:12500]
    for name, n in SIZES.items():
        rows = v7.build.load(DATA / f"{name}.jsonl")
        train = name == "focus"
        tag = "train" if train else name
        if (
            len(rows) != n
            or len({x["id"] for x in rows}) != n
            or Counter(x["topic"] for x in rows) != meta[name]["topics"]
            or set(Counter(x["pair"] for x in rows).values()) != {2}
        ):
            raise ValueError("분할 수량 오류")
        for row in rows:
            if (
                not row["id"].startswith(f"v12-{tag}-")
                or row["source"] != "synthetic"
                or ("answer" in row) != train
                or ("expected" in row) == train
                or v8.messages(row) != v8.messages(v7.evaluate.blind(row))
            ):
                raise ValueError("입력 경계 오류")
        if train:
            # V11과 V12의 50행 블록을 번갈아 배치한다. 시범과 전체에서 대조쌍을 보존한다.
            data["focus"] = [
                x
                for i in range(0, n, 50)
                for source in (old, rows)
                for x in source[i : i + 50]
            ]
        else:
            data[name + "12"] = rows
    data["original"]["test12"] = data["test12"]
    for pilot in (True, False):
        _, m = plan.counts(MIX, pilot)
        sub = data["focus"][:m]
        if (
            set(Counter(x["pair"] for x in sub).values()) != {2}
            or sub[0:50] != old[:50]
            or sum(x["id"].startswith("v12-") for x in sub) != m // 2
        ):
            raise ValueError("보강 비율 또는 대조쌍 변경")
    train = data["base"] + data["focus"]
    keys = {v7.build.key(x["question"]) for x in train}
    facts = {x["facts"] for x in train}
    for s in (*DEV, *EXAMS):
        for x in data["original"].get(s, data[s]):
            if v7.build.key(x["question"]) in keys:
                raise ValueError("학습 질문 유출 " + s)
        if any(x["facts"] in facts for x in data[s]):
            raise ValueError("독립 평가 근거 중복 " + s)
    v7.frozen(DATA / "regressions-74.json", audit(data["v9"]), True)
    return data


def encode(data, tok, *, retain):
    samples, raw = plan.encode(data, tok, retain=retain)
    stats = {plan.key(MIX, p): raw[plan.key(MIX, p)] for p in (True, False)}
    stats["max_prompt"] = raw["max_prompt"] | {
        s: max(len(v8.encode(tok, x)) for x in data[s]) for s in ("dev12", "test12")
    }
    return samples, stats


def manifest(data):
    old = plan.manifest()
    v7.frozen(OLD / "manifest.json", old, True)
    env = v7.read(OLD / "environment.json")
    if env["revision"] != old["revision"] or env["tokens"] != v7.read(
        previous.DATA / "local-tokens.json"
    ):
        raise ValueError("V11 환경 변경")
    selection = v7.read(OLD / "selection.json")
    if (
        selection["selected"]
        != plan.choose(selection["scores"], {k: data[k] for k in plan.DEV})
        or selection["selected"] != "add12500-r32-lr0.0001"
    ):
        raise ValueError("V11 선정 결과 변경")
    PRIOR.validate(
        OLD / V11,
        plan.GRID[selection["selected"]][1],
        112500,
        env | {"tokens": {"112500": env["tokens"]["full-12500"]}},
    )
    original = v7.read(OLD / "prediction-files.json")
    paths = [OLD / f"{s}-{V11}.json" for s in (*plan.DEV, "v9")] + [
        OLD / f"v9-{V10}.json"
    ]
    if any(pc.digest(p) != original[p.name] for p in paths):
        raise ValueError("과거 답변 변경")
    scores = {
        s: g(data[s], v7.read(OLD / f"{s}-{V11}.json")) for s, g in plan.DEV.items()
    }
    v7.frozen(OLD / "final-dev.json", scores, True)
    paths.extend(
        [
            HERE / f
            for f in ("assessment.py", "scenarios.py", "build_v12.py", "run_v12.py")
        ]
    )
    paths.extend(
        [
            DATA / "audit.json",
            DATA / "local-tokens.json",
            OLD / "manifest.json",
            OLD / "selection.json",
            OLD / "prediction-files.json",
            OLD / "v9-comparison.json",
            OLD / V11 / v7.WEIGHT,
            OLD / V11 / "adapter/adapter_config.json",
            previous.DATA / "v10-audit.json",
        ]
    )
    return {
        "revision": env["revision"],
        "seed": v7.SEED,
        "batch": v7.BATCH,
        "max_new": pc.MAX_NEW,
        "decoding": "greedy",
        "grid": {k: list(v) for k, v in GRID.items()},
        "files": {str(p.relative_to(pc.ROOT)): pc.digest(p) for p in paths},
    }


def choose(scores, dev, baseline):
    if (
        set(scores) != set(GRID)
        or set(dev) != set(DEV)
        or set(baseline) != set(plan.DEV)
    ):
        raise ValueError("설정·개발 시험 누락")
    summary = {}
    for name, results in scores.items():
        if set(results) != set(DEV):
            raise ValueError("개발 시험 누락")
        rates = []
        losses = {}
        for split, rows in dev.items():
            result = results[split]
            ids = [x["id"] for x in rows]
            if (
                not ids
                or any("-dev-" not in key for key in ids)
                or len(set(ids)) != len(ids)
                or [g["id"] for g in result["details"]] != ids
                or result["pairs"] * 2 != len(ids)
            ):
                raise ValueError("개발 자료에 한해 같은 순서로 비교")
            rates.append(result["pairs_passed"] / result["pairs"])
            if split in baseline:
                losses[split] = len(ten.changes(baseline[split], result)["regressed"])
        retained = 1 - sum(losses.values()) / sum(
            r["passed"] for r in baseline.values()
        )
        # 이미 통과했던 문항의 유지율과 가장 약한 대조쌍 성적을 함께 본다.
        summary[name] = {
            "minimum": min(rates),
            "retained": retained,
            "losses": losses,
            "total": sum(r["passed"] for r in results.values()),
            "criterion": min(rates) * retained,
        }

    def order(k):
        x = summary[k]
        return (-x["criterion"], -x["retained"], -x["total"], GRID[k])

    return {"selected": min(scores, key=order), "summary": summary}


def paraphrases(rows, result):
    variants = {}
    for row, g in zip(rows, result["details"], strict=True):
        key = (row["topic"], *row["history"], row["facts"])
        variants.setdefault(key, []).append((row["question"], nine.passed(g)))
    if any(len(pair) != 2 or pair[0][0] == pair[1][0] for pair in variants.values()):
        raise ValueError("동일 조건에 다른 표현 두 가지 필요")
    return {
        "total": len(variants),
        "both": sum(a[1] and b[1] for a, b in variants.values()),
        "one": sum(a[1] != b[1] for a, b in variants.values()),
    }


def compare(split, rows, answers, independent):
    grader = EXAMS[split]
    if list(answers) != list(ALL):
        raise ValueError("동일한 여덟 모델 필요")
    results = {m: grader(rows, p) for m, p in answers.items()}
    final = results[FINAL]
    report = {
        "results": results,
        "changes": {m: ten.changes(results[m], final) for m in (V10, V11)},
    }
    minimum = max(FLOORS.get(split, 0), results[V11]["passed"], results[V10]["passed"])
    gate = {
        "required": minimum,
        "actual": final["passed"],
        "passed": final["passed"] >= minimum,
    }
    if len(independent) != len(rows):
        ids = {x["id"] for x in independent}
        filtered = {
            m: grader(independent, [p for p in predictions if p["id"] in ids])
            for m, predictions in answers.items()
        }
        report["independent"] = filtered
        floor = max(
            filtered[V11]["passed"],
            filtered[V10]["passed"],
            previous.INDEPENDENT_FLOORS[split],
        )
        gate.update(
            independent_required=floor, independent_actual=filtered[FINAL]["passed"]
        )
        gate["passed"] &= filtered[FINAL]["passed"] >= floor
    if split == "v9":
        focus = track(v7.read(DATA / "regressions-74.json")["groups"], final)
        last = previous.tracking(
            v7.read(previous.DATA / "v10-audit.json")["groups"], final
        )
        report.update(focus74=focus, focus150=last)
        gate.update(
            recovered=len(focus["recovered"]),
            unresolved=len(focus["unresolved"]),
            lost_fixes=len(focus["lost_fixes"]),
            common_losses=len(focus["common_losses"]),
            recovered150=len(last["recovered"]),
        )
        gate["passed"] &= (
            gate["recovered"] > 0
            and gate["recovered150"] >= 131
            and gate["lost_fixes"] == gate["common_losses"] == 0
        )
    if split in ("test", "test12"):
        # V11 시험과 새 표현 시험에서 핵심 주제별 하락도 따로 확인한다.
        keys = ("balance", "cart", "correction", "upgrade")
        if split == "test12":
            keys += ("either", "candidate")
        gate["declined"] = [
            k for k in keys if final["topics"][k] < results[V11]["topics"][k]
        ]
        gate["passed"] &= not gate["declined"]
    if split == "test12":
        group = {m: paraphrases(rows, r) for m, r in results.items()}
        report["paraphrases"] = group
        # 표현을 바꿔도 두 번 다 맞히는 경우가 실제로 늘었는지 확인한다.
        gate["passed"] &= (
            group[FINAL]["both"] > group[V11]["both"]
            and final["pairs_passed"] >= results[V11]["pairs_passed"]
        )
    report["gate"] = gate
    return report


def run(out, verify):
    data = inputs()
    spec = manifest(data)
    stats = v7.read(DATA / "local-tokens.json")
    rt = tok = samples = None
    if not verify:
        import runtime as rt

        if not rt.torch.cuda.is_available() or rt.REV != spec["revision"]:
            raise RuntimeError("동일한 CUDA 환경과 기준 모델 필요")
        rt.BASE = pc.ROOT / "var/buildwise-serverless/base" / rt.REV
        tok = rt.load_tokenizer()
        samples, measured = encode(data, tok, retain=True)
        v7.frozen(DATA / "local-tokens.json", measured, True)
        out.mkdir(parents=True, exist_ok=True)
        v7.frozen(
            out / "environment.json",
            {
                "revision": rt.REV,
                "gpu": rt.torch.cuda.get_device_name(),
                "torch": rt.torch.__version__,
                "tokens": stats,
            },
            False,
        )
    env = v7.read(out / "environment.json")
    if env["tokens"] != stats or env["revision"] != spec["revision"]:
        raise ValueError("실행 환경 변경")
    v7.frozen(out / "manifest.json", spec, verify)
    v7.frozen(out / "overlap.json", data["overlap"], verify)
    files = {}

    def train(name, params, pilot):
        folder = out / name
        n, m = plan.counts(MIX, pilot)
        if not verify and not (folder / "complete.json").exists():
            print("학습", name, n, m, flush=True)
            v7.train_variant(
                rt, tok, samples["base"][:n] + samples["focus"][:m], folder, params
            )
            gc.collect()
            rt.torch.cuda.empty_cache()
        tokens = {str(n + m): stats[plan.key(MIX, pilot)]}
        PRIOR.validate(folder, params, n + m, env | {"tokens": tokens})

    def predict(name, split):
        file = out / f"{split}-{name}.json"
        if not verify and not file.exists():
            origin = {previous.V9: ten.OLD, V10: previous.OLD, V11: OLD}.get(name, out)
            prompts = [
                v7.evaluate.blind(x) for x in data["original"].get(split, data[split])
            ]
            v7.write(file, PRIOR.predict(rt, tok, origin, name, split, prompts))
            gc.collect()
            rt.torch.cuda.empty_cache()
        files[file.name] = pc.digest(file)
        return v7.read(file)

    def assess(name):
        scores = {s: g(data[s], predict(name, s)) for s, g in DEV.items()}
        print("개발", name, {s: x["passed"] for s, x in scores.items()}, flush=True)
        return scores

    trials = {}
    for name, params in GRID.items():
        train(name, params, True)
        trials[name] = assess(name)
    picked = choose(trials, {k: data[k] for k in DEV}, v7.read(OLD / "final-dev.json"))
    v7.frozen(out / "selection.json", picked | {"scores": trials}, verify)
    train(FINAL, GRID[picked["selected"]], False)
    v7.frozen(out / "final-dev.json", assess(FINAL), verify)
    gates = {}
    for split in EXAMS:
        rows = data["original"][split]
        answers = {name: predict(name, split) for name in ALL}
        report = compare(split, rows, answers, data[split])
        gates[split] = report["gate"]
        v7.frozen(out / f"{split}-comparison.json", report, verify)
        print(
            "시험",
            split,
            {m: x["passed"] for m, x in report["results"].items()},
            flush=True,
        )
        if split == "test12":
            sheet, mapping = v8.blind_review(rows, answers)
            v7.frozen(out / "review-blank.json", sheet, verify)
            v7.frozen(out / "review-key.json", mapping, verify)
    v7.frozen(out / "prediction-files.json", files, verify)
    v7.frozen(
        out / "gates.json",
        {
            "checks": gates,
            "automatic_pass": all(g["passed"] for g in gates.values()),
            "human_review_required": True,
        },
        verify,
    )


def check():
    import build_v12

    data = inputs()
    manifest(data)
    rows = {s: v7.build.load(DATA / f"{s}.jsonl") for s in SIZES}
    stats = build_v12.validate(rows)
    summary = v7.read(DATA / "audit.json")
    if any(stats[k] != summary[k] for k in rows):
        raise ValueError("분할 통계 불일치")
    h = v7.read(DATA / "regressions-74.json")
    v7.frozen(DATA / "calculator.json", build_v12.replay(h["groups"]), True)
    print(
        "PASS",
        len(data["base"]) + len(data["focus"]),
        "학습",
        sum(len(data[k]) for k in DEV),
        "개발",
        sum(len(x) for x in data["original"].values()),
        "시험",
        len(GRID),
        "설정",
    )
    print("집중 개선", h["topics"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["tokens", "check", "run", "verify"])
    parser.add_argument("--out", type=Path, default=v8.ROOT / "reply-v12")
    args = parser.parse_args()
    if args.command == "tokens":
        _, stats = encode(inputs(), PRIOR.MacTokenizer(ten.previous()), retain=False)
        v7.frozen(DATA / "local-tokens.json", stats, False)
        print(stats)
    elif args.command == "check":
        check()
    else:
        run(args.out, args.command == "verify")
