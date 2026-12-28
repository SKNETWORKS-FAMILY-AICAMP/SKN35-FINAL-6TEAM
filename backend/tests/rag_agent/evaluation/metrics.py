"""1221 검색 평가. 순위가 없는 경우와 평가할 수 없는 경우를 구별한다."""

import json
from math import ceil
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
        kind = row.get("kind")
        if kind is not None:
            n = len(gold)
            if len(set(gold)) != n or not {
                "단일 근거": n == 1,
                "대체 근거": n >= 2,
                "복합 근거": 2 <= n <= 5,
                "예외 대응": n == 0
                and domain == "pc"
                and row.get("route") in {"seller", "policy", "exact"},
            }.get(kind, False):
                raise ValueError(f"{row['id']} 근거 유형 또는 개수 오류")
        seen.add(row["id"])
        cases.append(row)
    if not cases:
        raise ValueError(f"{domain} 평가 질문 없음")
    return cases


def score(case, keys, available, error="", *, mode=None, calls=None):
    top = keys[:5]
    result = {"top5": top, "rank": None, "hit1": None, "hit3": None, "hit5": None, "rr5": None}
    if error:
        return result | {"status": "Blocked", "reason": error}
    if case["type"] == "exception":
        if mode is None or not case.get("route"):
            return result | {"status": "N/T", "reason": "예외 경로 기록 필요"}
        route = case["route"]
        if route != "exact" and calls is None:
            return result | {"status": "Blocked", "reason": "부품 검색 호출 기록 없음"}
        ok = mode == route and not keys and (route == "exact" or calls == 0)
        return result | {
            "status": "Pass" if ok else "Fail",
            "calls": calls,
            "reason": f"경로 {mode} · 반환 {len(keys)}건"
            + (f" · 부품 검색 {calls}회" if calls is not None else ""),
        }
    required = set(case["gold"])
    both = case.get("kind") == "복합 근거"
    if not required <= available if both else available.isdisjoint(required):
        return result | {"status": "Blocked", "reason": "검색 대상에 필요한 문단 없음"}
    rank = None
    for i in range(1, len(top) + 1):
        found = set(top[:i])
        if required <= found if both else required & found:
            rank = i
            break
    return {
        "top5": top,
        "rank": rank,
        "hit1": int(rank == 1),
        "hit3": int(bool(rank and rank <= 3)),
        "hit5": int(rank is not None),
        "rr5": 1 / rank if rank else 0,
        "status": "Pass" if rank else "Fail",
        "reason": "" if rank else ("상위 5건에서 필요한 근거 미충족" if top else "검색 결과 없음"),
    }


def summarize(rows):
    valid = [r for r in rows if r["hit5"] is not None]
    times = sorted(r["ms"] for r in valid if r.get("ms") is not None)
    return {
        "avg_ms": mean(times) if times else None,
        "p95_ms": times[ceil(len(times) * 0.95) - 1] if times else None,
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
