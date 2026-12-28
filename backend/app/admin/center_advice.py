"""센터장이 조언할 때 보는 자료(2026-12-23 사용자 결정: 숫자만 읽지 말고 데이터로 의견을 낸다).

- 무엇을 묻는지: 분야 낱말(demand.py)과 상품 이름으로 찾는다.
- 무엇을 보는지: 최근 판매, 상담에서 찾은 분야, 재고, 회사 문서(RAG).
- 예측: 지난 주들로 세 방식을 맞혀 보고 오차가 가장 작은 것을 고른다. 자료가 적으면 예측하지 않는다.
매입가와 이익은 자료에 없다. 없는 것은 없다고 말한다.
"""

import logging
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import timedelta

from app.admin import company_policy_rag, service, store
from app.admin.demand import wanted_categories
from app.admin.service import _iso, kst_day_start

log = logging.getLogger(__name__)

LABEL = {
    "cpu": "CPU",
    "motherboard": "메인보드",
    "ram": "메모리",
    "gpu": "그래픽카드",
    "storage": "저장장치",
    "psu": "파워",
    "case": "케이스",
    "cooler": "쿨러",
    "bed": "침대",
    "desk": "책상",
    "chair": "의자",
    "wardrobe": "옷장",
    "sofa": "소파",
    "table": "테이블",
}
DAYS, WEEKS = 30, 8
POLICY = r"환불|반품|교환|청약|철회|보증|A/?S|배송|정책|규정|약관|응대|매뉴얼|법"
BUSINESS = (
    r"판매|매출|팔리|팔린|팔아|전략|라인업|리스트|목록|상품 구성|마케팅|행사|할인|트렌드|전망|예측"
)
_TOPICS = (
    (r"환불|반품|교환|청약|철회", r"교환|반품|환불"),
    (r"A/?S|보증", r"AS|보증"),
    (r"배송", r"배송"),
    (r"응대|욕설|악성", r"응대|악성"),
)
_FOLLOW = r"^(그럼|그러면|그건|그거|그중|왜|그래서|그 )"
_REPORTED = r"저번|지난번|전에|하라던|라던데|라더라|하더라|하라고|말씀하"


# ---------- 예측 ----------


def _trend(weeks: list[int]) -> float:
    n, mid = len(weeks), (len(weeks) - 1) / 2
    mean = sum(weeks) / n
    slope = sum((i - mid) * (v - mean) for i, v in enumerate(weeks)) / sum(
        (i - mid) ** 2 for i in range(n)
    )
    return max(0.0, mean + slope * (n - mid))


_METHODS: dict[str, Callable[[list[int]], float]] = {
    "지난주와 같음": lambda weeks: float(weeks[-1]),
    "최근 3주 평균": lambda weeks: sum(weeks[-3:]) / 3,
    "추세": _trend,
}


def forecast(weeks: list[int]) -> dict | None:
    """다음 7일 판매 수. 지난 주마다 그 전 주들만 보고 맞혀 본 평균 오차로 방식을 고른다."""
    first = next((i for i, count in enumerate(weeks) if count), len(weeks))
    known = weeks[first:]
    if len(known) < 5:
        return None
    errors = {
        name: sum(abs(method(known[:i]) - known[i]) for i in range(3, len(known)))
        / (len(known) - 3)
        for name, method in _METHODS.items()
    }
    best = min(errors, key=errors.get)
    return {
        "다음 7일 예상 판매": round(_METHODS[best](known)),
        "평균 오차": round(errors[best], 1),
        "방식": best,
        "본 주": len(known),
    }


# ---------- 자료 모으기 ----------


def _wanted(db, since: str) -> Counter:
    said = defaultdict(list)
    for row in db.execute(
        """SELECT m.consultation_id, m.content FROM messages m
           JOIN consultations c ON c.consultation_id = m.consultation_id
           WHERE m.role = 'user' AND c.created_at >= ?""",
        (since,),
    ).fetchall():
        said[row["consultation_id"]].append(row["content"])
    count = Counter()
    for row in store.rows(
        db.execute(
            "SELECT consultation_id, requirements FROM consultations WHERE created_at >= ?",
            (since,),
        )
    ):
        count.update(
            wanted_categories(
                store.current_storefront(),
                store.loads(row["requirements"], {}),
                said[row["consultation_id"]],
            )
        )
    return count


def market(db) -> dict:
    """분야와 상품마다 최근 30일 판매, 그 전 30일, 주별 판매, 재고를 모은다."""
    today = kst_day_start()
    recent, before = today - timedelta(days=DAYS - 1), today - timedelta(days=DAYS * 2 - 1)
    quotes = service._paid_quotes(
        db, "WHERE q.paid_at >= ?", (_iso(min(before, today - timedelta(weeks=WEEKS))),)
    )
    starts = [_iso(today - timedelta(weeks=WEEKS - n)) for n in range(WEEKS)]
    sold, past, revenue = Counter(), Counter(), Counter()
    by_name = Counter()
    weekly = defaultdict(lambda: [0] * WEEKS)
    for quote in quotes:
        paid = quote["paid_at"].replace("+00:00", ".000Z")
        # 어제까지를 7일씩 자른다. 오늘 판매는 하루가 끝나지 않아 예측에 넣지 않는다
        week = sum(paid >= start for start in starts) - 1
        for item in quote["items"]:
            category, count = item["category"], item["quantity"]
            if week >= 0 and paid < _iso(today):
                weekly[category][week] += count
            if paid >= _iso(recent):
                sold[category] += count
                revenue[category] += count * item["unit_price"]
                by_name[item["name"]] += count
            elif paid >= _iso(before):
                past[category] += count
    products = [
        {
            "상품": row["name"],
            "category": row["category"],
            "가격": round(row["current_price"]) if row["current_price"] else None,
            "최근 30일 판매": by_name[row["name"]],
            "남은 재고": row["on_hand"] if row["safety_stock"] is not None else None,
            "안전재고": row["safety_stock"],
        }
        for row in store.rows(
            db.execute(
                """SELECT p.name, p.category, p.current_price, i.safety_stock,
                          (SELECT COALESCE(SUM(m.delta), 0) FROM admin_stock_moves m
                           WHERE m.part_id = p.part_id) AS on_hand
                   FROM parts p LEFT JOIN admin_stock_items i ON i.part_id = p.part_id"""
            )
        )
    ]
    products.sort(key=lambda p: (-p["최근 30일 판매"], p["상품"]))
    return {
        "sold": sold,
        "past": past,
        "revenue": revenue,
        "wanted": _wanted(db, _iso(recent)),
        "weekly": weekly,
        "products": products,
    }


def _category(data: dict, key: str) -> dict:
    products = [p for p in data["products"] if p["category"] == key]
    selling = [p for p in products if p["최근 30일 판매"]]
    return {
        "분야": LABEL.get(key, key),
        "최근 30일 판매": data["sold"][key],
        "그 전 30일 판매": data["past"][key],
        "최근 30일 매출(원)": data["revenue"][key],
        "상담에서 찾은 건수": data["wanted"][key],
        "예측": forecast(data["weekly"][key]),
        "잘 팔린 상품": selling[:5],
        "안 팔린 상품": [p for p in reversed(products) if p["최근 30일 판매"] <= 1][:5],
        "상품 수": len(products),
    }


def _named(products: list[dict], text: str) -> list[dict]:
    """질문에 모델 번호(9800X3D, 13400F 등)나 상품 이름이 그대로 있으면 그 상품."""
    text = text.lower()
    return [
        p
        for p in products
        if p["상품"].lower() in text
        or any(
            re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text)
            for word in re.findall(r"[a-z0-9]{4,}", p["상품"].lower())
            if re.search(r"\d{3}", word)
        )
    ][:5]


def study(db, message: str, history: list[dict], *, everything: bool, documents: bool) -> dict:
    """질문에 필요한 자료. everything 은 AI 문장을 쓸 때 전체 분야를 함께 넣는다."""
    text = message
    keys = wanted_categories(store.current_storefront(), {}, [text])
    if not keys and re.search(_FOLLOW, message):  # "그럼 재고는?"처럼 이어 묻는 말
        said = [h["text"] for h in history if h["role"] == "me"]
        text = f"{said[-1]} {message}" if said else message
        keys = wanted_categories(store.current_storefront(), {}, [text])
    named_in = re.search(r"[A-Za-z]*\d{3,}[A-Za-z0-9]*", text)
    business = bool(keys or re.search(BUSINESS, text))
    found: dict = {"focus": [], "named": [], "overall": [], "documents": []}
    if business or named_in or everything:
        data = market(db)
        found["named"] = _named(data["products"], text)
        keys |= {p["category"] for p in found["named"]}
        found["focus"] = [_category(data, key) for key in sorted(keys)][:3]
        if everything or (business and not keys):
            order = sorted(
                set(data["sold"]) | set(data["wanted"]), key=lambda k: (-data["sold"][k], k)
            )
            found["overall"] = [_category(data, key) for key in order]
    if documents and (everything or re.search(POLICY, message, re.I)):
        try:
            hits = company_policy_rag.retrieve(db, message, limit=4)
            found["documents"] = [
                {"제목": h.title, "내용": h.text[:400], "우리 회사 문서": h.scope == "company"}
                for h in hits
            ]
        except Exception:  # 문서를 못 찾아도 대화는 이어져야 한다
            log.warning("문서 검색 실패", exc_info=True)
    return found


# ---------- AI 없이 쓰는 의견 ----------


def _names(products: list[dict], tail: Callable[[dict], str]) -> str:
    return ", ".join(f"{p['상품']}({tail(p)})" for p in products[:3])


def _stock_word(p: dict) -> str:
    if p["남은 재고"] is None:
        return "재고 등록 안 됨"
    return f"{p['남은 재고']}개 남음, 기준 {p['안전재고']}개"


def _lacking(products: list[dict]) -> list[dict]:
    return [p for p in products if p["남은 재고"] is None or p["남은 재고"] < p["안전재고"]]


def _category_opinion(cat: dict) -> list[str]:
    lines = []
    top, slow = cat["잘 팔린 상품"], cat["안 팔린 상품"]
    if not cat["최근 30일 판매"]:
        return [
            f"{cat['분야']} 분야는 최근 30일 판매가 없고, 상담에서는 {cat['상담에서 찾은 건수']}건 찾으셨습니다.",
            "판매 기록이 없어 무엇을 늘릴지는 아직 권해 드리기 어렵습니다.",
        ]
    lines.append(
        f"{cat['분야']} 분야는 최근 30일에 {cat['최근 30일 판매']}개 팔렸고,"
        f" 상담에서는 {cat['상담에서 찾은 건수']}건 찾으셨습니다."
    )
    lines.append(
        "제 의견은 목록을 한꺼번에 바꾸기보다, 팔리는 상품은 지키고 안 팔리는 상품부터 바꾸는 쪽입니다."
    )
    lines.append(f"- 지킬 상품: {_names(top, lambda p: str(p['최근 30일 판매']) + '개 판매')}")
    if lacking := _lacking(top):
        lines.append(f"- 재고부터 챙길 상품: {_names(lacking, _stock_word)}")
    if slow:
        lines.append(
            f"- 빼거나 할인해 볼 상품: {_names(slow, lambda p: str(p['최근 30일 판매']) + '개 판매')}"
        )
    if guess := cat["예측"]:
        lines.append(
            f"- 다음 7일 예상 판매: 약 {guess['다음 7일 예상 판매']}개"
            f" (지난 {guess['본 주']}주로 계산, 평균 오차 {guess['평균 오차']}개)"
        )
    return lines


def _product_opinion(p: dict) -> list[str]:
    count = p["최근 30일 판매"]
    price = f", 가격 {p['가격']:,}원" if p["가격"] else ""
    if count <= 1:
        advice = "더 들이지 말고 할인하거나 빼는 쪽입니다. 거의 팔리지 않았습니다."
    elif p["남은 재고"] is None:
        advice = "계속 파시되 재고부터 등록하는 쪽입니다. 지금은 몇 개 남았는지 알 수 없습니다."
    elif p["남은 재고"] < p["안전재고"]:
        advice = "계속 파시되 재고부터 채우는 쪽입니다. 남은 수가 기준보다 적습니다."
    else:
        advice = "지금처럼 두는 쪽입니다. 팔리고 있고 재고도 기준을 넘습니다."
    return [
        f"{p['상품']}: 최근 30일 {count}개 판매, {_stock_word(p)}{price}.",
        f"제 의견은 {advice}",
    ]


def _overall_opinion(overall: list[dict]) -> list[str]:
    selling = [c for c in overall if c["최근 30일 판매"]]
    if not selling:
        return ["최근 30일 판매 기록이 없어 아직 판매 의견을 드리기 어렵습니다."]
    best = max(selling, key=lambda c: c["최근 30일 매출(원)"])
    lines = [
        f"최근 30일 매출은 {best['분야']} 분야가 가장 큽니다"
        f"({best['최근 30일 판매']}개, {best['최근 30일 매출(원)']:,}원)."
    ]
    missed = max(overall, key=lambda c: c["상담에서 찾은 건수"] - c["최근 30일 판매"])
    if missed["상담에서 찾은 건수"] > missed["최근 30일 판매"]:
        lines.append(
            f"제 의견은 {missed['분야']} 분야부터 손보는 쪽입니다. 상담에서 {missed['상담에서 찾은 건수']}건"
            f" 찾으셨는데 {missed['최근 30일 판매']}개만 팔렸습니다."
        )
    lacking = _lacking([p for c in selling for p in c["잘 팔린 상품"][:2]])
    if lacking:
        lines.append(f"- 잘 팔리는데 재고를 챙겨야 할 상품: {_names(lacking, _stock_word)}")
    return lines


def opinion(message: str, found: dict) -> str | None:
    """모은 자료로 쓰는 의견. 쓸 자료가 없으면 None."""
    lines: list[str] = []
    if re.search(POLICY, message, re.I) and found["documents"]:
        own = [d for d in found["documents"] if d["우리 회사 문서"]] or found["documents"]
        topic = next((title for asked, title in _TOPICS if re.search(asked, message, re.I)), None)
        if topic:  # 묻는 주제가 제목에 있는 문서를 먼저 본다
            own.sort(key=lambda d: not re.search(topic, d["제목"], re.I))
        found["documents"] = own[:1]  # 근거에는 실제로 옮긴 문서만 적는다
        lines.append(f"'{own[0]['제목']}' 문서에 이렇게 적혀 있습니다.")
        text = [line.lstrip("# ") for line in own[0]["내용"].splitlines() if line.strip()]
        lines.extend(text[1:7] if own[0]["내용"].startswith("# ") else text[:6])
        lines.append(
            "이 내용대로 안내하시길 권합니다. 법으로 다툴 일이면 전문가 확인이 필요합니다."
        )
        return "\n".join(lines)
    for p in found["named"]:
        lines.extend(_product_opinion(p))
    if not found["named"]:  # 상품 하나를 물으면 분야 전체를 다시 늘어놓지 않는다
        for cat in found["focus"]:
            lines.extend(_category_opinion(cat))
    if not lines and found["overall"]:
        lines.extend(_overall_opinion(found["overall"]))
    if not lines:
        return None
    if re.search(_REPORTED, message):
        lines.insert(
            0, "그때 하신 말씀은 제 기록에 없어서, 지금 적어 주신 내용과 판매 자료로 답합니다."
        )
    if found["focus"] and not found["named"]:
        lines.append(
            "매입가와 이익은 자료에 없어 넣지 못했습니다. 가격대나 제조사처럼 원하시는 방향을 알려 주시면 그 기준으로 다시 골라 드리겠습니다."
        )
    return "\n".join(lines)


def basis(found: dict) -> list[str]:
    """답 아래에 보여 줄 근거."""
    used = []
    if found["named"] or found["focus"] or found["overall"]:
        used += ["최근 30일 판매", "재고 장부", "최근 30일 상담"]
    return used + list(dict.fromkeys(d["제목"] for d in found["documents"]))


def unverified(reply: str, given: str) -> list[str]:
    """답에 나온 세 자리 이상 숫자 가운데 받은 자료에 없는 것. 지어낸 숫자를 드러낸다."""
    known = set(re.findall(r"\d+", given.replace(",", "")))
    return sorted(
        {n for n in re.findall(r"\d[\d,]*\d", reply) if len(n.replace(",", "")) >= 3}
        - {n for n in re.findall(r"\d[\d,]*\d", reply) if n.replace(",", "") in known}
    )
