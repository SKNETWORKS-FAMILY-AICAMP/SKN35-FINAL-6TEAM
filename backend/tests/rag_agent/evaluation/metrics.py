"""1215 검색 평가. 순위가 없는 경우와 평가할 수 없는 경우를 구별한다."""

import json
from pathlib import Path
from statistics import mean

DATA = Path(__file__).parent / "datasets"


def load_cases(domain, folder=DATA):
    cases = []
    seen = set()
    for number, line in enumerate(
        (folder / f"{domain}.jsonl").read_text(encoding="utf-8").splitlines(), 1
    ):
        row = json.loads(line)
        gold = row["gold"]
        if (
            row["domain"] != domain
            or row["type"] not in ("normal", "exception")
            or not all(
                isinstance(row[k], str) and row[k].strip()
                for k in ("id", "question", "expected_answer")
            )
            or row["id"] in seen
            or not isinstance(gold, list)
            or any(not isinstance(k, str) or not k.strip() for k in gold)
            or bool(gold) != (row["type"] == "normal")
        ):
            raise ValueError(f"{domain}.jsonl {number}행의 ID, 분류 또는 근거를 확인하세요")
        seen.add(row["id"])
        cases.append(row)
    if not cases:
        raise ValueError(f"{domain} 평가 질문 없음")
    return cases


def score(case, keys, available, error=""):
    top = keys[:5]
    result = {"top5": top, "rank": None, "hit1": None, "hit3": None, "hit5": None, "rr5": None}
    if error:
        return result | {"status": "Blocked", "reason": error}
    if case["type"] == "exception":
        return result | {"status": "N/T", "reason": "상담 답변 확인 필요"}
    if available.isdisjoint(case["gold"]):
        return result | {"status": "Blocked", "reason": "검색 대상에 기대 문단 없음"}
    rank = next((i for i, key in enumerate(top, 1) if key in case["gold"]), None)
    return {
        "top5": top,
        "rank": rank,
        "hit1": int(rank == 1),
        "hit3": int(bool(rank and rank <= 3)),
        "hit5": int(rank is not None),
        "rr5": 1 / rank if rank else 0,
        "status": "Pass" if rank else "Fail",
        "reason": "" if rank else ("상위 5건에 기대 문단 없음" if top else "검색 결과 없음"),
    }


def summarize(rows):
    valid = [r for r in rows if r["hit5"] is not None]
    return {
        "total": len(rows),
        "scored": len(valid),
        **{s: sum(r["status"] == s for r in rows) for s in ("Pass", "Fail", "Blocked", "N/T")},
        **{
            name: mean(r[key] for r in valid) if valid else None
            for name, key in (
                ("Hit@1", "hit1"),
                ("Hit@3", "hit3"),
                ("Hit@5", "hit5"),
                ("MRR@5", "rr5"),
            )
        },
    }
