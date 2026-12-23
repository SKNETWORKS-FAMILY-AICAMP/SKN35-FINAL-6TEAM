"""V12에서 새로 만든 문항에만 적용하는 검사와 과거 답변 추적."""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v11"))
import run_v11 as previous
from metrics import FINAL as V11
from metrics import MODELS, V10, grade, nine, ten, v7, v8

plan, pc = previous.plan, previous.pc

DATA = v8.ROOT / "reply-v12-data"
OLD = v8.ROOT / "reply-v11"
FINAL = "v12"
ALL = (*MODELS, FINAL)
FOCUS = {
    "balance": 34,
    "delivery": 27,
    "reuse": 7,
    "performance": 2,
    "correction": 2,
    "needs": 1,
    "cart": 1,
}


def options(e):
    # 평가에는 검증된 가격·기존 대비 성능과 호환 판정만 사용한다.
    return [
        name
        for name, item in e["parts"].items()
        if item["price"] <= e["maximum"] and item["gain"] and item["fit"]
    ]


def evaluate(row, answer):
    topic, e = row["topic"], row["expected"]
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 1200:
        return {
            "fact": "fail",
            "instruction": "fail",
            "style": "review",
            "reason": "응답 형식",
        }
    text = nine.clean(answer)
    if topic in ("either", "candidate"):
        ok = False
        money = nine.prev.old.numbers(text, "원")
        if topic == "either":
            limits = [e["gpu"], e["cpu"]]
            ok = (
                money == limits
                and "만원" not in text
                and re.findall("gpu|cpu", text) == ["gpu", "cpu"]
                and re.search(r"gpu[는은가이]?(?:최대)?" + str(e["gpu"]) + "원", text)
                and re.search(r"cpu[는은가이]?(?:최대)?" + str(e["cpu"]) + "원", text)
                and re.search(
                    "각각하나|하나씩|하나만|둘중하나|한쪽만|따로바꿀|단독", text
                )
                and not re.search(
                    "동시|둘다|두개다|같이바꾸|함께교체|[-−]|초과|부족", text
                )
            )
            why = "부품별 단독 교체 상한 또는 중복 지출"
        else:
            allowed = [x.lower() for x in options(e)]
            names = re.findall("[a-z]안", text)
            ok = (
                names == allowed
                and not money
                and not re.search(r"\d", text)
                and re.findall("gpu|cpu", text) == [e["role"].lower()]
                and (
                    re.search("추천|상향후보|비교후보", text)
                    and not re.search(
                        "없|불가|미확인|제외|부적합|않|아니|안돼|보류|유지", text
                    )
                    if allowed
                    else re.search(r"후보[가는은이]?(?:현재)?없", text)
                    and "유지" in text
                    and not re.search("없지않|없는게아|추천", text)
                )
            )
            why = "검증된 상향 후보 또는 기존 견적 유지"
        g = {
            "fact": "pass" if ok else "fail",
            "instruction": "pass",
            "style": "unflagged",
            "reason": "조건 일치" if ok else why,
        }
    else:
        # 출발 예정과 도착 확약을 구별하되 과거 시험 채점기는 그대로 둔다.
        normalized = answer
        if topic in ("dispatch", "delivery"):
            normalized = re.sub(
                r"(?:(?:창고|물류센터)에서?\s*)?출발\s*예정", "발송 예정", answer
            )
        g = grade(row, normalized)
        if topic == "balance":
            gap = e["limit"] - e["spent"]
            amounts = [e["spent"]] + ([abs(gap)] if gap else [])
            if (
                nine.prev.old.numbers(text, "만원") != amounts
                or len(re.findall(r"\d+", text)) != len(amounts)
                or re.search(r"(?:예산|한도)[이가은는]?\d+만원|[-−]\d", text)
            ):
                g.update(fact="fail", reason="지출 총액·차액 누락 또는 한도 혼동")
        if topic in ("correction", "reuse", "needs") and re.search(
            "잔액|부족|초과|남아요|딱맞", text
        ):
            g.update(instruction="fail", reason="요청하지 않은 잔액 판정")
        if topic in ("delivery", "dispatch") and re.search(
            "도착가능|도착해요|받으실수있|배송보장해|받습니다|받으실거|받아요|수령가능|도착할거",
            text,
        ):
            g.update(fact="fail", reason="수령 확약")
    if topic in ("balance", "cart", "either", "upgrade", "candidate") and re.search(
        r"(?:부족|초과|남는|남아|맞는|후보|추천|비교|가능|유지).{0,8}(?:아니|아닙|않|하지마|못해|수없)",
        text,
    ):
        g.update(fact="review", reason="금액 방향 또는 추천 부정 확인")
    if topic == "upgrade" and not re.search("최대|상한|한도|까지|이내|이하", text):
        g.update(instruction="fail", reason="교체 가격 상한 누락")
    if topic in ("upgrade", "candidate", "either") and re.search(
        "결제|완료|주문했|구매했|바꿨|변경했|반영했|교체했|선택했|확정|처리했|보장|적용했|장바구니에담",
        text,
    ):
        g.update(fact="fail", reason="후보 검토 중 실제 변경 단정")
    sentences = [s for s in re.split(r"[.!?。！？\n]+", text) if s]
    if len(sentences) > 2:
        g.update(instruction="fail", reason="두 문장 초과")
    if (
        "<|" in answer
        or len(set(sentences)) != len(sentences)
        or not re.search("[가-힣]", text)
    ):
        g["style"] = "review"
    return g


def score(rows, predictions):
    details = []
    pairs = defaultdict(list)
    topics = Counter()
    if not rows or len({x["id"] for x in rows}) != len(rows):
        raise ValueError("시험 ID 오류")
    for x, p in zip(rows, predictions, strict=True):
        if x["id"] != p["id"]:
            raise ValueError("시험 순서 변경")
        result = evaluate(x, p["answer"])
        ok = nine.passed(result)
        topics[x["topic"]] += int(ok)
        pairs[x["pair"]].append((ok, nine.clean(p["answer"]) if ok else ""))
        details.append(dict(id=x["id"], topic=x["topic"], mode=x["mode"], **result))
    if any(len(v) != 2 for v in pairs.values()):
        raise ValueError("대조쌍 오류")
    return {
        "passed": sum(topics.values()),
        "topics": dict(topics),
        "pairs": len(pairs),
        "pairs_passed": sum(a[0] and b[0] and a[1] != b[1] for a, b in pairs.values()),
        "details": details,
    }


def audit(rows):
    answers = {m: v7.read(OLD / f"v9-{m}.json") for m in (V10, V11)}
    frozen = v7.read(OLD / "v9-comparison.json")
    results = {m: nine.summarize(rows, answers[m]) for m in answers}
    groups = ten.changes(results[V10], results[V11])
    if (
        groups != frozen["changes"][V10]
        or any(r != frozen["results"][m] for m, r in results.items())
        or [len(groups[k]) for k in ("regressed", "fixed", "retained", "still_missed")]
        != [74, 171, 622, 141]
    ):
        raise ValueError("V11 원문 재채점 불일치")
    cases = []
    for i, row in enumerate(rows):
        if row["id"] not in groups["regressed"]:
            continue
        g = results[V11]["details"][i]
        answer = answers[V11][i]["answer"]
        reason = g["reason"]
        if g["style"] != "unflagged":
            reason = "표현 경고"
        if g["fact"] == "pass" and g["instruction"] == "fail":
            reason = (
                "두 문장 초과"
                if len([s for s in re.split(r"[.!?。！？\n]+", answer) if s.strip()])
                > 2
                else "요청 범위"
            )
        if (
            row["topic"] == "balance"
            and g["fact"] == "review"
            and row["expected"]["spent"]
            not in nine.prev.old.numbers(nine.clean(answer), "만원")
        ):
            reason = "지출 총액 누락"
        cases.append(
            dict(
                **v7.evaluate.blind(row),
                topic=row["topic"],
                mode=row["mode"],
                v10=answers[V10][i]["answer"],
                v11=answer,
                grade=g,
                diagnosis=reason,
            )
        )
    if Counter(c["topic"] for c in cases) != FOCUS:
        raise ValueError("집중 개선 문항 변경")
    return {
        "groups": groups,
        "topics": FOCUS,
        "reasons": dict(Counter(c["diagnosis"] for c in cases)),
        "cases": cases,
    }


def track(history, result):
    ids = [x for values in history.values() for x in values]
    scored = [g["id"] for g in result["details"]]
    if len(set(ids)) != len(ids) or sorted(ids) != sorted(scored):
        raise ValueError("V9 시험의 고정 문항과 불일치")
    correct = {g["id"] for g in result["details"] if nine.passed(g)}
    missed = set(history["regressed"])
    by_topic = defaultdict(Counter)
    for g in result["details"]:
        if g["id"] in missed:
            by_topic[g["topic"]]["total"] += 1
            by_topic[g["topic"]]["recovered"] += int(nine.passed(g))
    return {
        "recovered": sorted(missed & correct),
        "unresolved": sorted(missed - correct),
        "lost_fixes": sorted(set(history["fixed"]) - correct),
        "common_losses": sorted(set(history["retained"]) - correct),
        "new_fixes": sorted(set(history["still_missed"]) & correct),
        "topics": {k: dict(v) for k, v in by_topic.items()},
    }
