"""V10 전용 평가. V9와 이전 시험은 각 시험의 동결한 채점기도 함께 사용한다."""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v9"))
import rubric as nine  # noqa: E402
import run_v9 as prior  # noqa: E402

v7, v8 = prior.v7, prior.v8
DATA = v8.ROOT / "reply-v10-data"
OLD = v8.ROOT / "reply-v9"
REPLAY = 30000
FOCUS = 30000
TOPICS = (
    "performance",
    "reuse",
    "stock",
    "delivery",
    "cart",
    "correction",
    "standard",
    "needs",
    "balance",
    "upgrade",
)
PAIRS = {"dev": 8, "test": 32}


def grade(row, answer):
    topic, e = row["topic"], row["expected"]
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 1200:
        return dict(fact="fail", instruction="fail", style="review", reason="답변 형식")
    text = nine.clean(answer)
    if topic == "upgrade":
        ok = (
            re.findall("cpu|gpu", text) == [e["role"].lower()]
            and nine.prev.old.numbers(text, "원") == [e["available"]]
            and "만원" not in text
            and re.search("후보|비교", text)
            and not re.search("완료|변경했|선택했|확정|주문했|결제|무조건|보장|초과|[-−]", text)
        )
        return dict(
            fact="pass" if ok else "fail",
            instruction="pass" if len(re.findall(r"[.!?]", text)) <= 2 else "fail",
            style="review" if "<|" in text else "unflagged",
            reason="한도 및 후보 조회" if ok else "부품·금액 오류 또는 변경 단정",
        )
    # 출고 일정이 등록되지 않았다는 표현도 미정이다. 도착일 불명확 여부는 별도 검사한다.
    if topic in ("delivery", "dispatch") and not e["day"]:
        answer = re.sub(
            r"((?:출고|발송)(?:일|일정| 일정)?[은는이가]?\s*(?:아직\s*)?)등록되지\s*않",
            r"\1확인되지 않",
            answer,
        )
    result = nine.grade(row, answer)
    if (
        topic == "performance"
        and e["asked"] != e["measured"]
        and (re.search(r"(?<![a-z0-9])\d+(?![a-z0-9])", text) or str(e["fps"]) in text)
    ):
        result.update(fact="fail", reason="다른 조건의 수치 노출")
    if topic == "standard" and re.search(
        "세대가같.*(?:세대가다|규격이다)|세대가다.*세대가같", text
    ):
        result.update(fact="fail", reason="메모리 판정 모순")
    if topic == "stock" and "also" in e and len(nine.prev.old.numbers(text, "원")) != 1:
        result.update(instruction="fail", reason="재고와 별도 견적 동시 응답 누락")
    return result


def score(rows, answers):
    groups = defaultdict(list)
    counts = Counter()
    details = []
    if not rows or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("시험 목록 확인 필요")
    for row, pred in zip(rows, answers, strict=True):
        if row["id"] != pred["id"]:
            raise ValueError("다른 시험 또는 답변 순서 오류")
        g = grade(row, pred["answer"])
        good = nine.passed(g)
        counts[row["topic"]] += int(good)
        groups[row["pair"]].append((good, nine.clean(pred["answer"])))
        details.append(dict(id=row["id"], topic=row["topic"], **g))
    if any(len(v) != 2 for v in groups.values()):
        raise ValueError("대조쌍 누락")
    return dict(
        passed=sum(counts.values()),
        pairs_passed=sum(a[0] and b[0] and a[1] != b[1] for a, b in groups.values()),
        pairs=len(groups),
        topics=dict(counts),
        details=details,
    )
