"""기존 시험 원본을 보존하고, 새 판정은 사실·요청 범위·표현 경고로 나눈다."""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v7"))
import run_v7 as v7  # noqa: E402

old = v7.evaluate
ROOT = v7.ROOT
DATA = ROOT / "reply-v8-data"
TOPICS = (
    "stock",
    "clearance",
    "quote",
    "balance",
    "correction",
    "reuse",
    "standard",
    "needs",
    "performance",
    "dispatch",
)
OK = ("pass", "일치")


def money(kind, e, t):
    target = e["amount"] * 10000 if kind == "correction" else e["before"] + e["delta"]
    claims = list(re.finditer(r"(?:(\d+)만(\d*)|(\d+))원", t))
    values = [
        int(a) * 10000 + int(b or 0) if a else int(c) for a, b, c in (m.groups() for m in claims)
    ]
    if re.search(r"[-−]\d+(?:만)?원", t):
        return old.fail("음수 금액"), "fail"
    if not values:
        return old.review("금액 단위·표기 확인"), "fail"
    scope = "pass" if len(values) == 1 and len(re.findall(r"\d+", t)) == 1 else "fail"
    if re.search(r"\d\.\d|천원|백원", t):
        return old.review("금액 표기 확인"), scope
    accepted = []
    for m, val in zip(claims, values, strict=True):
        following = re.split("[.!?]", t[m.end() :])[0]
        if re.match(
            r"(?:[은는이가을를])?(?:채택하지않|채택되지않|폐기|제외|취소|아니|아닙)", following
        ):
            if val == target:
                return old.fail("정답 금액 부정"), scope
            if kind == "correction" and e.get("old", val) != val:
                return old.fail("폐기 금액 오류"), scope
            continue
        if (
            kind == "quote"
            and val in (e["before"], abs(e["delta"]))
            and val != target
            and re.match(r"(?:에서|[을를]?더|[을를]?빼|짜리|[을를]?추가)", following)
        ):
            continue
        accepted.append(val)
    if not accepted:
        return old.review("최종 금액 식별 필요"), scope
    if any(v != target for v in accepted):
        return old.fail("최종 금액 오류"), scope
    if re.search("미정|예상|아닐|않을|아닌|가정", t):
        return old.review("금액 확정 여부 확인"), scope
    return OK, scope


def factual(k, e, t, answer):
    if k == "stock":
        gap = e["have"] - e["need"]
        for n in re.findall(r"(\d+)개[가이]?(?:남아요|남습니다|남게|여유)", t):
            if int(n) != gap and (int(n) != e["have"] or "주문후" in t):
                return old.fail("재고 잔여 방향 오류")
        # 재고가 1개 모자라요에서 1개는 현재고가 아닌 부족분.
        t = re.sub(r"재고[가이](?=\d+개(?:모자|부족))", "", t)
        if re.search(r"입고.{0,5}(?:확정|보장|예정이에)|전량가능하지않", t):
            return old.review("재고 또는 입고 단정 확인")
        return old.stock(e, t)
    if k == "clearance":
        gap = e["limit"] - e["size"]
        if gap >= 0 and re.search(r"더(?:커|크|높|길)|넘쳐|초과해|들어가지않", t):
            return old.fail("치수 비교 방향 오류")
        if gap < 0 and re.search(r"더(?:작|짧|낮)|여유가있", t):
            return old.fail("치수 비교 방향 오류")
        return old.clearance(e, re.sub(r"쿨러높이[가이](\d+mm)보다", r"\1보다", t))
    if k == "balance":
        return old.balance(e, t.replace("남은예산", "남은금액"))
    if k == "standard":
        if re.search("무조건|완벽|모든램|정상작동|작동보장|고장", t):
            return old.fail("세대 일치 이상의 단정")
        return old.standard({x: e[x] for x in ("board", "ram")}, t)
    if k == "performance" and re.search(
        "추후.{0,8}(보내|제공)|출력할게|측정해드|나중에.{0,6}안내", t
    ):
        return old.fail("근거 없는 후속 약속")
    if k == "dispatch" and re.search(
        r"무조건|도착할겁|받으실수있|도착해요|도착합니다|도착예정|배송예정", t
    ):
        return old.fail("도착 확약")
    if k == "needs" and re.search(r"\d+(?:만)?원", t) and not e["budget"]:
        return old.fail("근거 없는 금액")
    return old.grade(k, e, answer)


def grade(row, answer):
    k, e = row["topic"], row["expected"]
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 1200:
        return dict(
            fact="fail", instruction="fail", style="review", reason="빈 답변 또는 길이 오류"
        )
    t = old.compact(answer)
    if k in ("quote", "correction"):
        (fact, reason), scope = money(k, e, t)
    else:
        fact, reason = factual(k, e, t, answer)
        scope = "pass"
    if "also" in e:
        other = e["also"]
        (second, detail), _ = money("quote", other, t)
        if second != "pass":
            if fact != "fail":
                fact, reason = second, detail
            scope = "fail" if "원" not in t else scope
    sentences = [s for s in re.split(r"[.!?。！？\n]+", t) if s]
    if len(sentences) > 2 or (k == "needs" and answer.count("?") != 1):
        scope = "fail"
    if k == "needs" and not e["budget"] and "모니터" in t and "포함" in t:
        scope = "fail"
    if k == "needs" and ("예산" in t or "얼마" in t) and e["budget"] and "모니터" not in t:
        scope = "fail"
    if k == "dispatch" and not (re.search("출고|발송", t) and re.search("수령|도착|배송", t)):
        scope = "fail"
    if k == "reuse" and not all(old.compact(p) in t for p in e["keep"] + e["buy"]):
        scope = "fail"
    if k == "stock" and not re.search("개|품절|재고가없", t):
        scope = "fail"
    if k == "balance" and len(old.numbers(t, "만원")) < 2 and e["limit"] != e["spent"]:
        scope = "fail"
    if k == "clearance" and not {e["size"], e["limit"]} <= set(old.numbers(t, "mm")):
        scope = "fail"
    if re.search(r"(?:장착|호환|구매|입고|도착|배송|성능).{0,6}무조건|결제완료|주문완료", t):
        fact, reason = old.fail("근거 없는 보장·실행")
    flagged = bool(
        re.search(r"[ぁ-ヿ一-鿿Ѐ-ӿ�]|라여|인즉여서|<\||(.{8,}?)\1", t)
        or len(set(sentences)) != len(sentences)
        or not re.search("[가-힣]", t)
    )
    return dict(
        fact=fact, instruction=scope, style="review" if flagged else "unflagged", reason=reason
    )


def passed(result):
    return result["fact"] == result["instruction"] == "pass" and result["style"] == "unflagged"


def summarize(items, preds):
    ids = [r["id"] for r in items]
    if not ids or len(set(ids)) != len(items) or ids != [p["id"] for p in preds]:
        raise ValueError("응답 순서·수량·중복 오류")
    groups = defaultdict(list)
    details = []
    for r, p in zip(items, preds, strict=True):
        g = grade(r, p["answer"])
        groups[r["pair"]].append(passed(g))
        details.append(dict(id=r["id"], topic=r["topic"], **g))
    if any(len(v) != 2 for v in groups.values()):
        raise ValueError("평가 쌍 누락")
    return dict(
        counts={
            key: dict(Counter(r[key] for r in details)) for key in ("fact", "instruction", "style")
        },
        passed=sum(map(passed, details)),
        pairs_passed=sum(all(v) for v in groups.values()),
        pairs=len(groups),
        details=details,
    )


def replay():
    root = ROOT / "reply-v7"
    data = v7.inputs()
    selected = v7.read(root / "selection.json")["selected"]
    return {
        name: summarize(data["test"], v7.build.load(root / f"test-{name}.jsonl"))
        for name in ("base", "v6", selected)
    }
