"""가구 판정 편차와 이전 하락 문항을 저장한 결과로만 검증한다."""

from collections import Counter
from statistics import mean

import judge
from cases import HERE, read
from compare_furniture import dataset


def verify_grade(answer, grade):
    checks = judge.Checks.model_validate(
        {k: grade[k] for k in judge.Checks.model_fields}
    )
    if checks.grade(judge.sentences(answer["text"])) != grade:
        raise ValueError("단일 판정 불일치")


def summarize(rows):
    cases, originals = dataset()
    pairs = {r["id"]: r for r in read(HERE / "furniture_pairs.jsonl")}
    drift, loss = set(), set()
    for k, base in originals.items():
        previous = pairs[k]["before"]["draft"]
        if base["text"] != previous["text"]:
            raise ValueError("원본 초안 불일치")
        if (base["code"] == "pass") != (previous["code"] == "pass"):
            drift.add(k)
        if (
            pairs[k]["before"]["final"]["code"] == "pass"
            and pairs[k]["after"]["final"]["code"] != "pass"
        ):
            loss.add(k)
    if Counter(r["id"] for r in rows) != Counter(drift | loss):
        raise ValueError("검토 대상 누락 또는 중복")
    results = {}
    for row in rows:
        k = row["id"]
        if (
            row["model"] != originals[k]["model"]
            or ("repeat" in row) != (k in drift)
            or ("contrast" in row) != (k in loss)
        ):
            raise ValueError("검토 조건 불일치")
        result = results[k] = {}
        if k in drift:
            result["repeat"] = judge.consensus(originals[k]["text"], row["repeat"])
        if k not in loss:
            continue
        if row["fixed"]["provided"] != pairs[k]["after"]["provided"]:
            raise ValueError("고정 검색 조건 불일치")
        answers = {
            "previous": pairs[k]["after"]["final"],
            "fixed": row["fixed"]["final"],
        }
        if "updated" in row:
            answers["updated"] = row["updated"]["final"]
        for name in ("fixed", "updated", "pilot"):
            if name not in row:
                continue
            item = row[name]
            for step in ("draft", "final"):
                if not set(item[step]["cited"]) <= set(item["provided"]):
                    raise ValueError("제공되지 않은 문서 인용")
        if any(g.keys() != answers.keys() for g in row["contrast"]):
            raise ValueError("비교 답변 불일치")
        for name, answer in answers.items():
            result[name] = judge.consensus(
                answer["text"], [g[name] for g in row["contrast"]]
            )
        if "pilot" in row:
            pilot, checked = row["pilot"], row["checked"]
            prior = row.get("updated", row["fixed"])
            if (
                prior["provided"] != pilot["provided"]
                or not checked["final"]["text"].endswith(pilot["final"]["text"])
                or checked["final"]["cited"] != pilot["final"]["cited"]
            ):
                raise ValueError("보충 전후 비교 조건 불일치")
            verify_grade(prior["final"], pilot["grades"]["prior"])
            verify_grade(pilot["final"], pilot["grades"]["trial"])
            verify_grade(pilot["final"], checked["grades"]["before"])
            verify_grade(checked["final"], checked["grades"]["after"])
            result["checked"] = checked["grades"]["after"]["code"]
    print("판정 변동", len(drift), "하락", len(loss), "중복", len(drift & loss))
    for name in ("repeat", "previous", "fixed", "updated", "checked"):
        print(name, dict(Counter(r[name] for r in results.values() if name in r)))
    for name in ("previous", "fixed"):
        group = [
            (
                cases[r["id"]],
                (pairs[r["id"]]["after"] if name == "previous" else r[name])["final"],
            )
            for r in rows
            if r["id"] in loss
        ]
        print(
            name,
            "평균 글자",
            round(mean(len(a["text"]) for _, a in group), 2),
            "정답 인용",
            sum(bool(set(c["gold"]) & set(a["cited"])) for c, a in group),
        )
    return results


if __name__ == "__main__":
    for k, scores in summarize(read(HERE / "furniture_audit.jsonl")).items():
        print(k, scores)
