"""동일 입력 네 경로를 검증하고 답변, 의도 분류, 검색 및 부대 호출을 분리해 집계한다."""

import csv
import json
from collections import defaultdict
from statistics import median

from full_inputs import read, sha
from full_score import safe
from site_exam import EXAM, FOUR, FRESH, ROOT, TOTAL, TYPES, validate
from site_examples import select_pair
from site_run import amount
from site_score import metrics, revised

NAMES = {
    "buildwise": "BUILDWISE",
    "mini4o": "GPT-4o mini",
    "mini41": "GPT-4.1 mini",
    "sol": "GPT-6.2 Sol",
}
OLD = ROOT.parent / "site-1200"
DOMAINS = ("pc", "interior")


def save(name, obj):
    (ROOT / name).write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def sample(c, r, *, new):
    checks = metrics(c, r)
    checks["original"] = checks["answer"]
    checks["answer"] = revised(c, r)
    checks["error"] = bool(r["error"])
    if new:
        n = r["service_calls"]
        if not 0 <= n <= len(r["calls"]) or (
            n < len(r["calls"]) and not r.get("probe")
        ):
            raise ValueError("호출 구분 확인")
    return checks


def load_rows(cases, name, folder):
    rows = list(read(folder / f"{name}.jsonl"))
    digest = sha(EXAM)
    for c, r in zip(cases, rows, strict=True):
        if c["id"] != r["id"] or r["exam"] != digest or r["seconds"] < 0:
            raise ValueError("입력 및 결과 불일치")
    return rows


def audit(name, rows):
    gpu = name == "buildwise"
    prefix, sep = ("gpu", "-") if gpu else (name, "/")
    expected = {
        r["id"] + sep + str(j): j >= r["service_calls"]
        for r in rows
        for j in range(len(r["calls"]))
    }
    costs = [0.0, 0.0]
    calls = list(read(ROOT / f"{prefix}_calls.jsonl"))
    if len(calls) != len(expected) or {x["ref"] for x in calls} != set(expected):
        raise ValueError(f"{name} 호출 기록 불일치")
    info = {
        "calls": len(calls),
        "probes": sum(expected.values()),
        "direct": sum(r["service_calls"] == 0 for r in rows),
    }
    for x in calls:
        if not gpu:
            usd = amount(x["usage"], name)
            if abs(usd - x["usd"]) > 1e-10:
                raise ValueError("요금 불일치")
            costs[expected[x["ref"]]] += usd
    if gpu:
        bill = json.loads((ROOT / "billing_check.json").read_bytes())
        if bill["state"] not in ("EXITED", "STOPPED") or bill["volume"]:
            raise ValueError("Pod 상태 확인")
        info.update(usd=bill["balance_delta"], reserve=0, records=bill["records"])
    else:
        path = ROOT / f"{name}_uncertain.jsonl"
        info.update(
            usd=sum(costs),
            probe_usd=costs[1],
            reserve=sum(r["reserve"] for r in read(path)) if path.exists() else 0,
            models=sorted({r["response"]["model"] for r in calls}),
        )
    return info


def speed(rows):
    ts = sorted(r["seconds"] for r in rows)
    return (
        {
            "n": len(ts),
            "p50": median(ts),
            "p95": ts[(95 * len(ts) - 1) // 100],
            "mean": sum(ts) / len(ts),
        }
        if ts
        else {"n": 0}
    )


def change(cases, old, now):
    before = [sample(c, r, new=False) for c, r in zip(cases, old, strict=True)]
    after = [x["answer"] for x in now]
    plan = [i for i, x in enumerate(old) if x["error"] and x["calls"] == ["plan"]]
    groups = {}
    for group, ix in strata(cases).items():
        groups[group] = {
            "n": len(ix),
            "raw": sum(before[i]["original"] for i in ix),
            "before": sum(before[i]["answer"] for i in ix),
            "gains": sum(not before[i]["answer"] and after[i] for i in ix),
            "losses": sum(before[i]["answer"] and not after[i] for i in ix),
            "after": sum(after[i] for i in ix),
            "errors": sum(before[i]["error"] for i in ix),
        }
    return {
        "plan": len(plan),
        "resolved": sum(not now[i]["error"] for i in plan),
        "correct": sum(after[i] for i in plan),
        "groups": groups,
    }


def strata(cases):
    groups = defaultdict(list)
    for i, c in enumerate(cases):
        for key in ("all", c["domain"], c["domain"] + "/" + c["kind"]):
            groups[key].append(i)
    return groups


def scores(cases, runs, marks):
    result = {}
    for group, ix in strata(cases).items():
        out = {}
        for key in (
            "answer",
            "original",
            "intent",
            "rag1",
            "rag3",
            "error",
            "called",
            "direct",
        ):
            ids = ix
            if key in ("called", "direct"):
                ids = [
                    i
                    for i in ix
                    if all(
                        bool(rs[i]["service_calls"]) == (key == "called")
                        for rs in runs.values()
                    )
                ]
            else:
                ids = [i for i in ix if key in marks["buildwise"][i]]
            if not ids:
                continue
            tag = "answer" if key in ("called", "direct") else key
            out[key] = {
                "n": len(ids),
                **{m: sum(marks[m][i][tag] for i in ids) for m in runs},
            }
            if key in ("answer", "called"):
                out[key]["time"] = {
                    m: speed([rs[i] for i in ids]) for m, rs in runs.items()
                }
        result[group] = out
    return result


def export(cases, runs, marks, previous):
    groups = defaultdict(list)
    headers = [
        "문항",
        "분야",
        "유형",
        "첫 질문",
        "마지막 질문",
        "기대값",
        *(f"직전 {NAMES[key]} 재채점" for key in previous),
    ]
    for title in NAMES.values():
        headers.extend(
            title + " " + s
            for s in (
                "최초 답변",
                "최종 답변",
                "자동 통과",
                "기존 규칙",
                "오류",
                "상담 초",
                "호출 경로",
                "별도 분류 검사",
                "예측 의도",
                "의도 일치",
                "검색 1위",
                "검색 3위 이내",
                "검색 문단",
            )
        )
    with (ROOT / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(headers)
        for i, c in enumerate(cases):
            questions = c["turns"]
            line = [
                c["id"],
                c["domain"],
                c["kind"],
                questions[0] if len(questions) > 1 else "",
                questions[-1],
                json.dumps(c["gold"], ensure_ascii=False),
                *(revised(c, previous[m][i]) for m in previous),
            ]
            entry = {"case": c, "metrics": [], "replies": [], "calls": []}
            for m, rs in runs.items():
                r = rs[i]
                replies = [s["text"] for s in r["steps"]]
                path = r["calls"][: r["service_calls"]]
                a = marks[m][i]
                line.extend(
                    [
                        replies[0] if len(questions) > 1 and replies else "",
                        replies[-1] if len(replies) == len(questions) else "",
                        a["answer"],
                        a["original"],
                        r["error"],
                        round(r["seconds"], 4),
                        " > ".join(path) or "서버 직접 처리",
                        r.get("probe", False),
                        r["intent"],
                        *(a.get(k, "") for k in ("intent", "rag1", "rag3")),
                        " | ".join(r["retrieved"][:3]),
                    ]
                )
                entry["metrics"].append(a)
                entry["replies"].append(replies)
                entry["calls"].append(path)
            writer.writerow(map(safe, line))
            if all(len(x) == len(questions) for x in entry["replies"]):
                groups[c["domain"], c["kind"]].append(entry)
    save(
        "examples.json",
        [x for d in DOMAINS for k in TYPES for x in select_pair(groups[d, k])],
    )


def main():
    if FRESH:
        from site_fresh import verify

        verify()
    elif (
        not FOUR
        or sha(EXAM) != sha(OLD / "cases.jsonl")
        or sha(ROOT / "catalog.json") != sha(OLD / "catalog.json")
    ):
        raise ValueError("네 경로 시험 전용 입력 확인")
    cases = validate(list(read(EXAM)))
    runs = {name: load_rows(cases, name, ROOT) for name in NAMES}
    previous = (
        {} if FRESH else {m: load_rows(cases, m, OLD) for m in ("buildwise", "sol")}
    )
    marks = {
        m: [sample(c, r, new=True) for c, r in zip(cases, rs, strict=True)]
        for m, rs in runs.items()
    }
    costs = {m: audit(m, rs) for m, rs in runs.items()}
    total = sum(x["usd"] for x in costs.values())
    ceiling = total + sum(x["reserve"] for x in costs.values())
    result = scores(cases, runs, marks)
    if (
        ceiling > 20
        or result["all"]["answer"]["n"] != TOTAL
        or result["all"]["intent"]["n"] != 600
        or result["all"]["rag3"]["n"] != 200
    ):
        raise ValueError("비용 또는 분모 확인")
    changes = {m: change(cases, rs, marks[m]) for m, rs in previous.items()}
    save(
        "summary.json",
        {
            "exam": sha(EXAM),
            "costs": costs,
            "usd": total,
            "upper": ceiling,
            "changes": changes,
            "scores": result,
        },
    )
    export(cases, runs, marks, previous)
    print("검증 완료", len(cases) * len(runs), "건", round(total, 5), round(ceiling, 5))


if __name__ == "__main__":
    main()
