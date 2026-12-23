"""V11 맥북 점검 및 별도 CUDA 실험. 클라우드 자원을 생성하거나 자료를 전송하지 않는다."""

import argparse
import gc
from pathlib import Path

import plan
from metrics import (
    DATA,
    FINAL,
    MODELS,
    OLD,
    V9,
    V10,
    checks,
    history,
    pc,
    prior,
    ten,
    tracking,
    v7,
    v8,
)

FLOORS = {"v7": 95, "v8": 115, "v9": 772, "v10": 634}
INDEPENDENT_FLOORS = {"v8": 109, "v10": 560}


def compare(split, rows, answers, groups, policy, independent):
    grader = plan.EXAMS[split]
    results = {k: grader(rows, a) for k, a in answers.items()}
    final = results[FINAL]
    report = dict(results=results, changes={m: ten.changes(results[m], final) for m in (V9, V10)})
    if split == "v9":
        report["focus"] = tracking(groups, final)
        report["revised"] = {m: checks.score(rows, p) for m, p in answers.items()}
    if split in policy:
        fixed = {x["id"]: x["answer"] for x in policy[split]["records"]}
        report["server"] = {}
        for model, preds in answers.items():
            combined = [p | dict(answer=fixed.get(p["id"], p["answer"])) for p in preds]
            checked = grader(rows, combined)
            report["server"][model] = dict(
                passed=checked["passed"], changes=ten.changes(results[model], checked)
            )
    floor = FLOORS.get(split, 0)
    required = max(floor, results[V9]["passed"], results[V10]["passed"])
    report["gate"] = dict(
        required=required, actual=final["passed"], passed=final["passed"] >= required
    )
    if len(rows) != len(independent):
        ids = {r["id"] for r in independent}
        unseen = {
            m: grader(independent, [p for p in preds if p["id"] in ids])
            for m, preds in answers.items()
        }
        report["independent"] = unseen
        threshold = max(INDEPENDENT_FLOORS[split], unseen[V9]["passed"], unseen[V10]["passed"])
        report["gate"].update(
            independent_required=threshold, independent_actual=unseen[FINAL]["passed"]
        )
        report["gate"]["passed"] &= unseen[FINAL]["passed"] >= threshold
    return report


def run(out, verify):
    data = plan.inputs()
    fixed = plan.manifest()
    stats = v7.read(DATA / "local-tokens.json")
    rt = tok = samples = None
    if not verify:
        import runtime as rt

        if not rt.torch.cuda.is_available() or fixed["revision"] != rt.REV:
            raise RuntimeError("동일 리비전 CUDA 환경 필요")
        rt.BASE = pc.ROOT / "var/buildwise-serverless/base" / rt.REV
        tok = rt.load_tokenizer()
        samples, stats = plan.encode(data, tok, retain=True)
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
    v7.frozen(out / "overlap.json", data["overlap"], verify)
    env = v7.read(out / "environment.json")
    if env["tokens"] != stats or env["revision"] != fixed["revision"]:
        raise ValueError("실행 환경 변경")
    predictions = {}

    def train(name, setting, pilot):
        extra, params = setting
        n, m = plan.counts(extra, pilot)
        folder = out / name
        if not verify and not (folder / "complete.json").exists():
            print("학습", name, n, m, flush=True)
            v7.train_variant(rt, tok, samples["base"][:n] + samples["focus"][:m], folder, params)
            gc.collect()
            rt.torch.cuda.empty_cache()
        # 시범 학습은 총 건수가 같아도 보강 비율별 정답 토큰 수가 다르다.
        tokens = {str(n + m): stats[plan.key(extra, pilot)]}
        prior.validate(folder, params, n + m, env | dict(tokens=tokens))

    def predict(name, split):
        path = out / f"{split}-{name}.json"
        if not verify and not path.exists():
            origin = {V9: ten.OLD, V10: OLD}.get(name, out)
            rows = data["original"].get(split, data[split])
            blind = [v7.evaluate.blind(x) for x in rows]
            v7.write(path, prior.predict(rt, tok, origin, name, split, blind))
            gc.collect()
            rt.torch.cuda.empty_cache()
        predictions[path.name] = pc.digest(path)
        return v7.read(path)

    def assess(name):
        scores = {s: g(data[s], predict(name, s)) for s, g in plan.DEV.items()}
        print("개발", name, {s: r["passed"] for s, r in scores.items()}, flush=True)
        return scores

    dev = {}
    for name, setting in plan.GRID.items():
        train(name, setting, True)
        dev[name] = assess(name)
    best = plan.choose(dev, {s: data[s] for s in plan.DEV})
    v7.frozen(out / "selection.json", dict(selected=best, scores=dev), verify)
    train(FINAL, plan.GRID[best], False)
    v7.frozen(out / "final-dev.json", assess(FINAL), verify)
    groups = v7.read(DATA / "v10-audit.json")["groups"]
    policy = v7.read(DATA / "server-replay.json")
    gates = {}
    for split in plan.EXAMS:
        rows = data["original"][split]
        answers = {m: predict(m, split) for m in MODELS}
        report = compare(split, rows, answers, groups, policy, data[split])
        v7.frozen(out / f"{split}-comparison.json", report, verify)
        gates[split] = report["gate"]
        print("시험", split, {m: r["passed"] for m, r in report["results"].items()}, flush=True)
        if split == "test":
            sheet, mapping = v8.blind_review(rows, answers)
            v7.frozen(out / "review-blank.json", sheet, verify)
            v7.frozen(out / "review-key.json", mapping, verify)
        if split == "v9":
            focus = report["focus"]
            gates["focus"] = dict(
                recovered=len(focus["recovered"]),
                missed=len(focus["unresolved"]),
                lost_fixes=len(focus["lost_fixes"]),
                common_losses=len(focus["common_losses"]),
                passed=bool(focus["recovered"])
                and not focus["lost_fixes"]
                and not focus["common_losses"],
            )
    v7.frozen(out / "prediction-files.json", predictions, verify)
    v7.frozen(
        out / "gates.json",
        dict(
            checks=gates,
            automatic_pass=all(g["passed"] for g in gates.values()),
            human_review_required=True,
        ),
        verify,
    )


def check():
    data = plan.inputs()
    plan.manifest()
    audit = history()
    v7.frozen(DATA / "v10-audit.json", audit, True)
    import server

    v7.frozen(DATA / "server-replay.json", server.replay(audit["groups"]), True)
    v7.frozen(DATA / "overlap.json", data["overlap"], False)
    print(
        "PASS",
        {s: len(rows) for s, rows in data.items() if isinstance(rows, list)},
        len(plan.GRID),
        "설정",
    )
    print("신규 미통과", audit["topics"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["check", "tokens", "run", "verify"])
    parser.add_argument("--out", type=Path, default=v8.ROOT / "reply-v11")
    args = parser.parse_args()
    if args.command == "tokens":
        _, stats = plan.encode(plan.inputs(), prior.MacTokenizer(ten.previous()), retain=False)
        v7.frozen(DATA / "local-tokens.json", stats, False)
        print(stats)
    elif args.command == "check":
        check()
    else:
        run(args.out, args.command == "verify")
