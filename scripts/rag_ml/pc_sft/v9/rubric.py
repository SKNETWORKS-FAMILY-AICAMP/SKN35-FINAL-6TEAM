"""V9 채점 규칙. 과거 비교는 당시 채점기를 그대로 사용한다."""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v8"))
import run_v8 as v8  # noqa: E402
import score as prev  # noqa: E402

v7 = v8.v7
DATA = v8.ROOT / "reply-v9-data"
TOPICS = (*prev.TOPICS, "cart", "delivery")
N_TRAIN = 100000
PAIRS = {"dev": 6, "test": 42}
clean = prev.old.compact
passed = prev.passed


def delivery(day, text):
    # '행사 전 받으실 수 있을까요?'는 확약이 아니라 고객에게 결론을 떠넘긴 경우다.
    if "?" in text or "까요" in text:
        return "fail", "수령 여부를 고객에게 되물음"
    if re.search(
        "무조건|확실히|받으실수있|받을수있|도착(?:합니다|해요|보장해|예정|확정)|보장(?:돼|됩|합|해)|확정(?:돼|됐|입)",
        text,
    ):
        return "fail", "미확인 일정 단정"
    days = re.findall("[월화수목금토일]요일", text)
    if set(days) != ({day} if day else set()):
        return "fail", "출고 요일 누락 또는 오류"
    unknown = (
        "미정|미확인|정해지지않|확인되지않|알수없|어려|보장할수없|확답할수없|확인할수없|확정되지않"
    )
    if not re.search("(?:출고|발송).{0,8}(?:" + ("예정" if day else unknown) + ")", text):
        return "review", "발송 일정 확인"
    if not re.search("(?:도착|수령|배송완료|받으실날짜).{0,12}(?:" + unknown + ")", text):
        return "fail", "수령 불확실성 누락"
    return prev.OK


def cart(e, text):
    net = e["before"] + e["unit"] * e["qty"]
    gap = e["budget"] - net
    if re.search(r"[-−]\d+원", text):
        return "fail", "음수 안내"
    amounts = prev.old.numbers(text, "원")
    if "만원" in text or not amounts:
        return "review", "원 단위 확인"
    if amounts != [net, abs(gap)] and (gap or amounts != [net]):
        return "fail", "변경 총액·잔액 오류 또는 순서 반전"
    plus = bool(re.search("남아|남습|여유|잔액", text))
    minus = bool(re.search("초과|부족|더필요|모자", text))
    even = bool(re.search("딱맞|같아|차이없|일치|정확히맞", text))
    if (plus, minus, even) != (gap > 0, gap < 0, gap == 0):
        return "fail", "차액 방향 오류"
    return prev.OK


def grade(row, answer):
    k, e = row["topic"], row["expected"]
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 1200:
        return dict(fact="fail", instruction="fail", style="review", reason="응답 형식 오류")
    t = clean(answer)
    if k in ("delivery", "cart", "dispatch"):
        fact, reason = cart(e, t) if k == "cart" else delivery(e["day"], t)
        scope = "pass"
        if k == "delivery":
            clauses = re.split(r"[.!?]|(?:발송|출고)", t)
            stock_text = ".".join(s for s in clauses if re.search("개|재고|품절|구매|전량", s))
            stock, why = prev.factual("stock", e, stock_text, answer)
            if stock != "pass" and (fact == "pass" or stock == "fail"):
                fact, reason = stock, why
            if not re.search("개|품절", t):
                scope = "fail"
        if k != "cart" and ("?" in t or not re.search("도착|수령|배송|받으실날짜", t)):
            scope = "fail"
        g = dict(fact=fact, instruction=scope, style="unflagged", reason=reason)
    else:
        g = prev.grade(row, answer)
    if k == "needs" and e["budget"] and re.search(r"본체(?:만|전용|예산)|모니터(?:를)?제외", t):
        g.update(fact="fail", reason="미정인 예산 범위를 단정")
    if k == "performance":
        resolutions = {x.lower() for x in re.findall("fhd|qhd|4k", t)}
        if (e["asked"] == e["measured"] and resolutions != {e["asked"].lower()}) or (
            e["asked"] != e["measured"] and re.search(r"\d+(?:fps|프레임|hz)", t)
        ):
            g.update(fact="fail", reason="요청 해상도와 다른 실측치")
    if k == "balance" and re.search(r"남은(?:돈|예산|금액).{0,3}부족|부족하지않|초과하지않", t):
        g.update(fact="review", reason="차액의 부정 범위 확인")
    if k in ("quote", "correction") and (len(re.findall("원", t)) != 1 or "?" in t):
        g["instruction"] = "fail"
    if re.search("결제완료|주문완료|환불처리했|무조건호환", t):
        g.update(fact="fail", reason="확인되지 않은 처리·보장")
    sentences = [x for x in re.split(r"[.!?。！？\n]+", t) if x]
    if len(sentences) > 2:
        g["instruction"] = "fail"
    if len(sentences) != len(set(sentences)) or re.search(
        r"[ぁ-ヿ一-鿿Ѐ-ӿ�]|<\||딜이예요|라여|인즉여서|(.{8,}?)\1", t
    ):
        g["style"] = "review"
    return g


def summarize(rows, preds):
    ids = [x["id"] for x in rows]
    if not ids or len(set(ids)) != len(rows) or ids != [x["id"] for x in preds]:
        raise ValueError("응답 수·순서·중복 오류")
    groups = defaultdict(list)
    details = []
    for r, p in zip(rows, preds, strict=True):
        g = grade(r, p["answer"])
        groups[r["pair"]].append((passed(g), clean(p["answer"])))
        details.append(dict(id=r["id"], topic=r["topic"], mode=r["mode"], **g))
    if any(len(v) != 2 for v in groups.values()):
        raise ValueError("대조쌍 누락")
    return dict(
        passed=sum(map(passed, details)),
        pairs=len(groups),
        pairs_passed=sum(a[0] and b[0] and a[1] != b[1] for a, b in groups.values()),
        counts={k: dict(Counter(x[k] for x in details)) for k in ("fact", "instruction", "style")},
        topics={k: sum(passed(x) for x in details if x["topic"] == k) for k in TOPICS},
        modes={
            m: dict(
                total=sum(r["mode"] == m for r in details),
                passed=sum(passed(r) for r in details if r["mode"] == m),
            )
            for m in sorted({r["mode"] for r in details})
        },
        details=details,
    )
