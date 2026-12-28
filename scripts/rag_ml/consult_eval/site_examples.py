"""자동 평가의 분모를 유지하면서 각 분야와 유형에서 실제 문답 두 건을 고른다."""

import json
from collections import defaultdict
from itertools import combinations

from full_inputs import read, sha
from site_exam import EXAM, ROOT, TYPES, validate
from site_score import metrics


def select_pair(cases):
    # 오류 문구는 전체 점수와 CSV에 남기되, 대조할 본문이 있는 사례만 발표에 사용한다.
    def rank(pair):
        x, y = pair
        results = {tuple(m["answer"] for m in row["metrics"]) for row in pair}
        different = any(len(set(row)) > 1 for row in results)
        gold = [r["case"]["gold"] for r in pair]
        contrast = any(
            gold[0].get(k) != gold[1].get(k) for k in ("key", "status", "role")
        )
        if "gap" in gold[0]:
            contrast = (gold[0]["gap"] < 0) != (gold[1]["gap"] < 0)
        if "prior" in x["case"]:

            def raised(r):
                c = r["case"]
                old = c["prior"]
                return c["gold"]["amount"] > (
                    old["budget_krw"]
                    if "budget_krw" in old
                    else old["basket"]["budget"]
                )

            contrast = raised(x) != raised(y)
        width = max(len(v[-1]) for r in pair for v in r["replies"])
        return (
            len(results),
            different,
            any(all(row) for row in results),
            contrast,
            width <= 155,
            -width,
        )

    return max(combinations(cases, 2), key=rank)


def examples():
    groups = defaultdict(list)
    digest = sha(EXAM)
    for q, a, b in zip(
        validate(list(read(EXAM))),
        read(ROOT / "buildwise.jsonl"),
        read(ROOT / "sol.jsonl"),
        strict=True,
    ):
        if any(r["exam"] != digest or r["id"] != q["id"] for r in [a, b]):
            raise ValueError("다른 시험의 응답")
        if any(r["error"] or len(r["steps"]) != len(q["turns"]) for r in [a, b]):
            continue
        groups[q["domain"], q["kind"]].append(
            {
                "case": q,
                "metrics": [metrics(q, r) for r in [a, b]],
                "replies": [[s["text"] for s in r["steps"]] for r in [a, b]],
                "calls": [r["calls"] for r in [a, b]],
                "basis": [r["steps"][-1]["basis"] for r in [a, b]],
            }
        )
    return [
        case
        for d in ("pc", "interior")
        for k in TYPES
        for case in select_pair(groups[d, k])
    ]


if __name__ == "__main__":
    selected = examples()
    (ROOT / "examples.json").write_text(
        json.dumps(selected, ensure_ascii=False, indent=2)
    )
    print("원문 비교", len(selected), "건")
