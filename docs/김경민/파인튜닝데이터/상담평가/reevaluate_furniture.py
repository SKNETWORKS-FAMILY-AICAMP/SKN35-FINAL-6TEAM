"""이전 최종 답변과 현재 서비스 답변을 순서를 바꿔 두 번 판정한다. 직접 실행 시 저장 결과만 검증한다."""

from collections import Counter
from statistics import mean

import judge
from cases import HERE, read
from compare_furniture import dataset


def grade_finals(case, previous, current, docs, budget, run):
    if run not in (1, 2):
        raise ValueError("판정 회차 불일치")
    k = case["id"]
    if (
        previous["id"] != k
        or current["id"] != k
        or previous["model"] != current["model"]
    ):
        raise ValueError("문항 또는 생성 모델 불일치")
    answers = {
        (k, "previous"): previous["after"]["final"],
        (k, "current"): current["final"],
    }
    # 같은 문항에 쓰는 셔플 시드가 고정되어 두 후보를 반대로 넘기면 제시 순서도 바뀐다.
    modes = ["previous", "current"]
    if run == 2:
        modes.reverse()
    grades = judge.assess([case], answers, docs, budget, alternatives={k: modes})
    if any(
        g["judge"] != current["model"] or g["rubric_version"] != judge.FURNITURE_VERSION
        for g in grades
    ):
        raise ValueError("채점 모델 또는 기준 불일치")
    return {
        g["mode"]: {
            field: g[field] for field in ("decision", "action", "risk", "why", "code")
        }
        for g in grades
    }


def summarize(rows):
    cases, originals = dataset()
    pairs = {r["id"]: r for r in read(HERE / "furniture_pairs.jsonl")}
    flagged = {
        r["id"]
        for r in read(HERE / "furniture_audit.jsonl")
        if "repeat" in r
        and judge.consensus(originals[r["id"]]["text"], r["repeat"]) == "review"
    }
    if Counter(r["id"] for r in rows) != Counter(cases.keys()):
        raise ValueError("57문항 누락 또는 중복")
    results = {}
    for row in rows:
        k = row["id"]
        baseline = pairs[k]["after"]["final"]
        if (
            row["version"] != judge.FURNITURE_VERSION
            or row["model"] != originals[k]["model"]
            or pairs[k]["model"] != row["model"]
            or any(row["previous"][f] != baseline[f] for f in ("text", "cited"))
        ):
            raise ValueError("모델·기준·이전 답변 불일치")
        if not set(row["provided"]) <= set(row["keys"]) or any(
            not row[step]["text"].strip()
            or not set(row[step]["cited"]) <= set(row["provided"])
            for step in ("draft", "final")
        ):
            raise ValueError("답변 또는 근거 불일치")
        rounds = row["reviews"]
        if len(rounds) != 2 or any(r.keys() != {"previous", "current"} for r in rounds):
            raise ValueError("두 회차의 전후 판정이 필요합니다.")
        result = results[k] = {
            side: judge.consensus(row[step]["text"], [r[side] for r in rounds])
            for side, step in (("previous", "previous"), ("current", "final"))
        }
        if ("recheck" in row) != (k in flagged):
            raise ValueError("불일치 검토 대상 불일치")
        if k in flagged:
            result["recheck"] = judge.consensus(originals[k]["text"], row["recheck"])
            if "pilot" in row:
                result["pilot"] = judge.consensus(
                    originals[k]["text"], row["pilot"]["grades"]
                )
    print(
        "기존 불일치", {k: g["recheck"] for k, g in results.items() if "recheck" in g}
    )
    for side, step in (("previous", "previous"), ("current", "final")):
        passed = {k for k, g in results.items() if g[side] == "pass"}
        cited = {
            r["id"] for r in rows if set(r[step]["cited"]) & set(cases[r["id"]]["gold"])
        }
        print(
            side,
            dict(Counter(g[side] for g in results.values())),
            "후속 통과",
            sum(len(cases[k]["turns"]) > 1 for k in passed),
            "정답 인용",
            len(cited),
            "인용 및 통과",
            len(passed & cited),
            "평균 길이",
            round(mean(len(r[step]["text"]) for r in rows), 1),
            "240자 초과",
            sum(len(r[step]["text"]) > 240 for r in rows),
        )
    print(
        "판정 변화",
        dict(Counter((g["previous"], g["current"]) for g in results.values())),
    )
    return results


if __name__ == "__main__":
    summarize(read(HERE / "furniture_57_v2.jsonl"))
