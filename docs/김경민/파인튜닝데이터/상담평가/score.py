"""유료 호출 없이 문항과 판정의 완전성을 검사하고 조건별 집계를 재현한다."""

import argparse
import json
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import mean, median

from cases import HERE, MODEL, MODES, dump, read, validate

CODES = ("pass", "partial", "miss", "risk")


def key(row):
    return row["id"], row["mode"]


def combine(folder):
    answers = {}
    errors = defaultdict(list)
    for row in read(folder / "answers.jsonl"):
        k = key(row)
        if k in answers:
            raise ValueError(f"성공 후 재생성 {k}")
        if "error" in row:
            errors[k].append(row["error"])
        else:
            answers[k] = dict(row, errors=errors[k])
    if set(errors) != set(answers):
        raise ValueError("미완료 답변이 있습니다.")
    for grade in read(folder / "judge.jsonl"):
        k = key(grade)
        if k not in answers or "code" in answers[k]:
            raise ValueError(f"판정 중복 또는 대상 불일치 {k}")
        answers[k].update(grade)
    return list(answers.values())


def check(cases, rows):
    validate(cases)
    expected = [(c["id"], m) for c in cases for m in MODES]
    if Counter(map(key, rows)) != Counter(expected):
        raise ValueError("답변 누락 또는 중복")
    for row in rows:
        if not (
            row.get("code") in CODES
            and row["why"].strip()
            and row["text"].strip()
            and row["model"] == row["judge"]
            and (row["model"] == MODEL or row["model"].startswith(MODEL + "-"))
            and set(row["cited"]) <= set(row["keys"])
            and (row["mode"] != "off" or not row["keys"])
            and row["search_ms"] >= 0
            and row["answer_ms"] > 0
        ):
            raise ValueError(f"답변·근거·채점 정보 불일치 {key(row)}")
    by_key = {key(r): r for r in rows}
    return [by_key[k] for k in expected]


def retrieval(gold, row):
    ranks = [i for i, k in enumerate(row["keys"][:3], 1) if k in gold]
    cited = set(row["cited"]) & gold
    return {
        "hit1": 1 in ranks,
        "hit3": bool(ranks),
        "mrr3": 1 / ranks[0] if ranks else 0,
        "recall3": len(set(row["keys"][:3]) & gold) / len(gold),
        "provided": bool(set(row["keys"]) & gold),
        "cited": bool(cited),
        "cited_all": cited == gold,
    }


def summarize(cases, rows, mode):
    grades = Counter()
    docs = []
    times = []
    searches = []
    retries = gained = lost = 0
    first_pass = within_two = 0
    subsets = defaultdict(Counter)
    for case in cases:
        qid = case["id"]
        r = rows[qid, mode]
        grades[r["code"]] += 1
        passed = r["code"] == "pass"
        before = rows[qid, "off"]["code"] == "pass"
        gained += passed and not before
        lost += before and not passed
        retries += len(r["errors"])
        if passed:
            first_pass += not r["errors"]
            within_two += len(r["errors"]) < 2
        searches.append(r["search_ms"])
        times.append(r["search_ms"] + r["answer_ms"])
        groups = [case["group"]]
        if len(case["turns"]) > 1:
            groups.append("multi_turn")
        if case["gold"]:
            groups.append("with_gold")
            if mode != "off":
                docs.append(retrieval(set(case["gold"]), r))
                docs[-1]["cited_pass"] = docs[-1]["cited"] and passed
                groups.append("provided" if docs[-1]["provided"] else "absent")
        else:
            groups.append("no_gold")
        for name in groups:
            subsets[name]["n"] += 1
            subsets[name]["pass"] += passed

    return {
        "n": len(cases),
        "first_pass": first_pass,
        "pass_within_two": within_two,
        **{code: grades[code] for code in CODES},
        "gain_vs_off": gained,
        "loss_vs_off": lost,
        "retrieval": {
            "n": len(docs),
            **{
                name: sum(d[name] for d in docs)
                for name in (
                    "hit1",
                    "hit3",
                    "provided",
                    "cited",
                    "cited_all",
                    "cited_pass",
                )
            },
            **{
                name: round(mean(d[name] for d in docs), 5)
                for name in ("mrr3", "recall3")
            },
        }
        if docs
        else None,
        "search_median_ms": round(median(searches), 2),
        "total_median_ms": round(median(times), 2),
        "total_p95_ms": round(sorted(times)[ceil(0.95 * len(times)) - 1], 2),
        "retries": retries,
        "subsets": dict(subsets),
    }


def main(folder=None):
    cases = read(HERE / "cases.jsonl")
    path = HERE / "results.jsonl"
    metrics = HERE / "metrics.json"
    results = check(cases, combine(folder) if folder else read(path))
    rows = {key(r): r for r in results}
    summary = {}
    for domain in ("pc", "interior"):
        subset = [c for c in cases if c["domain"] == domain]
        summary[domain] = {m: summarize(subset, rows, m) for m in MODES}
        for mode, s in summary[domain].items():
            print(domain, mode, s["pass"], "/", s["n"], s["retrieval"])
    if folder:
        path.write_text("".join(map(dump, results)), encoding="utf-8")
        metrics.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    elif summary != json.loads(metrics.read_text(encoding="utf-8")):
        raise ValueError("저장된 지표와 재계산 결과가 다릅니다.")
    print(f"{len(cases)}문항 · {len(results)}개 응답 검증 완료")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--publish", type=Path, help="완료된 실행 폴더에서 답변과 지표를 생성"
    )
    main(parser.parse_args().publish)
