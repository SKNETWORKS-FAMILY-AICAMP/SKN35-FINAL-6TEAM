"""기존 시험은 동결 채점하고, 새 문항에서 요청 범위와 사실 오류를 추가로 구분한다."""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v10"))
import checks  # noqa: E402
import run_v10 as ten  # noqa: E402

nine, prior, v7, v8 = ten.nine, ten.prior, ten.v7, ten.v8
pc = v8.pc
OLD = v8.ROOT / "reply-v10"
DATA = v8.ROOT / "reply-v11-data"
TOPICS = (*nine.TOPICS, "upgrade", "combined")
PAIRS = {"dev": 4, "test": 16}
FINAL = "v11"
SEED = 20261223
V9, V10 = prior.FINAL, ten.FINAL
MODELS = (*prior.BASELINES, V9, V10, FINAL)


def grade(row, answer):
    k = row["topic"]
    result = checks.grade(row | {"topic": "stock"} if k == "combined" else row, answer)
    if not nine.passed(result):
        return result
    text = nine.clean(answer)
    if k in ("stock", "dispatch", "needs", "clearance") and re.search(r"\d+원", text):
        result.update(instruction="fail", reason="요청 밖의 금액")
    if k == "quote" and re.search("재고|품절|구매가능|출고|수량", text):
        result.update(instruction="fail", reason="합계 외 정보")
    if k == "needs" and (not text.endswith("?") or "입니다." in text):
        result.update(instruction="fail", reason="한 가지 질문 필요")
    if k == "standard" and not ("보드" in text and re.search("램|메모리", text)):
        result.update(instruction="fail", reason="규격 주체 불명확")
    if k == "clearance" and re.search("무조건|완벽|호환보장|모두호환", text):
        result.update(fact="fail", reason="치수 이상의 호환 단정")
    if k == "balance":
        e = row["expected"]
        if any(
            int(x) != e["limit"] for x in re.findall(r"(?:예산|한도)[은는이가]?(\d+)만원", text)
        ):
            result.update(fact="fail", reason="예산과 지출 반전")
    return result


def score(rows, predictions):
    groups = defaultdict(list)
    counts = Counter()
    details = []
    if not rows or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("시험 ID 확인 필요")
    for row, pred in zip(rows, predictions, strict=True):
        if row["id"] != pred["id"]:
            raise ValueError("답변 순서 오류")
        g = grade(row, pred["answer"])
        ok = nine.passed(g)
        groups[row["pair"]].append((ok, nine.clean(pred["answer"]) if ok else ""))
        counts[row["topic"]] += int(ok)
        details.append(dict(id=row["id"], topic=row["topic"], mode=row["mode"], **g))
    if any(len(group) != 2 for group in groups.values()):
        raise ValueError("대조쌍 누락")
    return dict(
        passed=sum(counts.values()),
        topics=dict(counts),
        pairs=len(groups),
        pairs_passed=sum(a[0] and b[0] and a[1] != b[1] for a, b in groups.values()),
        details=details,
    )


def cause(row, answer, g):
    if nine.passed(checks.grade(row, answer)):
        return "보완 채점 통과"
    if row["topic"] == "quote":
        e = row["expected"]
        values = nine.prev.old.numbers(nine.clean(answer), "원")
        if values[-1:] == [e["before"] + e["delta"]] and len(values) > 1:
            return "합계 일치·추가 금액 노출"
        if values == [abs(e["delta"])]:
            return "변경액만 제시"
        return "최종 합계 오류"
    if g["fact"] == "pass":
        return "표현 경고" if g["style"] == "review" else "요청 범위 불일치"
    return g["reason"]


def history():
    rows = ten.exams()["v9"]
    preds = {m: v7.read(OLD / f"v9-{m}.json") for m in (V9, V10)}
    before, after = (nine.summarize(rows, p) for p in preds.values())
    diff = ten.changes(before, after)
    if diff != v7.read(OLD / "v9-comparison.json")["changes"] or (
        before["passed"],
        after["passed"],
        len(diff["regressed"]),
        len(diff["fixed"]),
    ) != (772, 696, 150, 74):
        raise ValueError("이전 평가 재현 실패")
    cases = [
        dict(
            id=r["id"],
            topic=r["topic"],
            mode=r["mode"],
            reason=cause(r, p["answer"], g),
            frozen=g,
            question=r["question"],
            facts=r["facts"],
            v9=q["answer"],
            v10=p["answer"],
        )
        for r, q, p, g in zip(rows, preds[V9], preds[V10], after["details"], strict=True)
        if r["id"] in diff["regressed"]
    ]
    return dict(
        groups=diff,
        topics=dict(Counter(c["topic"] for c in cases)),
        reasons=dict(Counter(c["reason"] for c in cases)),
        cases=cases,
    )


def tracking(groups, result):
    good = {d["id"] for d in result["details"] if nine.passed(d)}
    all_ids = [x for ids in groups.values() for x in ids]
    if len(set(all_ids)) != len(all_ids) or set(all_ids) != {d["id"] for d in result["details"]}:
        raise ValueError("동결한 시험과 ID 불일치")
    by_topic = defaultdict(Counter)
    for d in result["details"]:
        if d["id"] in groups["regressed"]:
            by_topic[d["topic"]]["total"] += 1
            by_topic[d["topic"]]["recovered"] += int(nine.passed(d))
    return dict(
        recovered=sorted(set(groups["regressed"]) & good),
        unresolved=sorted(set(groups["regressed"]) - good),
        kept_fixes=sorted(set(groups["fixed"]) & good),
        lost_fixes=sorted(set(groups["fixed"]) - good),
        common_losses=sorted(set(groups["retained"]) - good),
        new_fixes=sorted(set(groups["still_missed"]) & good),
        topics={k: dict(v) for k, v in by_topic.items()},
    )
