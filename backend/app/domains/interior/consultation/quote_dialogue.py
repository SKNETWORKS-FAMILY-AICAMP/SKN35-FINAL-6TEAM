"""Build a provisional furniture basket from the selected seller's catalog."""

import re
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal

from mysql.connector import Error as MySQLError

from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

from .quote_catalog import find_quote_items

_NAMES = {
    "침대": "bed",
    "책상": "desk",
    "의자": "chair",
    "옷장": "wardrobe",
    "소파": "sofa",
    "쇼파": "sofa",
    "식탁": "table",
}
_LABELS = {
    "bed": "침대 프레임",
    "desk": "책상",
    "chair": "의자",
    "wardrobe": "옷장",
    "sofa": "소파",
    "table": "식탁",
}
_ITEM = re.compile("|".join(_NAMES))
_MONEY = re.compile(
    r"(?<![\d.,-])(?P<number>\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<unit>만\s*원?|천\s*원|원)"
)
_SHOPPING = re.compile(r"견적|예산|구매|구입|살\s*건데|사고\s*싶|사려|얼마(?:예요|인가요)")
_PICK = re.compile(r"맞[춰추]|골라|추천")
_EDIT = re.compile(
    r"추가|빼|제외|포함|대신|바꿔|변경|낮춰|올려|줄여|더\s*(?:싸|저렴)|다시\s*(?:계산|견적)"
)
_OWNED = re.compile(
    r"빼|제외|말고|대신|보유|이미\s*있|갖고\s*있|^(?:\s*프레임)?\s*(?:은|는|이|가)?\s*있(?:어|고|는|습니다)"
    r"|그대로\s*(?:쓰|쓸|둘|두)|안\s*(?:살|사)|필요\s*없"
)
_LAYOUT = re.compile(r"배치|통로|도면|가림|가릴|가리개|커튼|창문|서랍|천장|책상\s*부착")
_EXTRA = re.compile(
    r"매트리스|협탁|책장|서랍장|수납장|수납함|거울|조명|러그|파티션|커튼|선반|화장대|행거|모니터암"
)
_FEATURES = re.compile(
    r"색상|색깔|(?:흰|검은|하얀|화이트|블랙|블루|그레이|베이지|갈색|회색|검정|아이보리|빨간|초록|분홍|원목|패브릭|가죽|철제|모듈|접이식|접는|높이\s*조절|수납형|브랜드|모델명|이케아|싱글|퀸|킹사이즈|벙커|이층|2층)"
    r"|(?:[2-9]|[1-9]\d+|두|세|네|다섯|여섯)\s*(?:개|대|인용|세트|인\s*용)|(?:[1-9]\d*)\s*인용"
)
_DIMENSION = re.compile(r"\d+(?:\.\d+)?\s*(?:mm|cm|m)\b", re.ASCII | re.I)
_TOTAL_COST = re.compile(
    r"(?:배송비?|설치비?|조립비?).{0,8}(?:포함|합쳐|까지)|(?:포함|합친).{0,8}(?:배송비|설치비)"
)
_BASIC = re.compile(
    r"기본(?:형|\s*조건)|(?:조건|색상)\s*(?:없이|무관)|각(?:각)?\s*(?:하나|한\s*[개대]|1\s*[개대])"
)


@dataclass(frozen=True)
class QuoteRequest:
    active: bool = False
    budget: int | None = None
    categories: tuple[str, ...] = ()
    pending_constraint: bool = False


@dataclass(frozen=True)
class QuoteReply:
    state: QuoteRequest
    recommended_skus: tuple[str, ...] = ()
    no_matching_products: bool | None = None  # None means matching could not be evaluated.
    facts: dict = field(default_factory=dict)


def _categories(text: str, current: tuple[str, ...]) -> tuple[str, ...]:
    mentions = list(_ITEM.finditer(text))
    included = []
    removed = set()
    group = []
    only = False
    for index, match in enumerate(mentions):
        end = mentions[index + 1].start() if index + 1 < len(mentions) else len(text)
        tail = text[match.end() : end]
        group.append(_NAMES[match[0]])
        # "침대와 책상은 보유" applies the final predicate to both coordinated items.
        if index + 1 < len(mentions) and re.fullmatch(
            r"\s*(?:와|과|이?랑|하고|그리고|및|[,·+])?\s*", tail
        ):
            continue
        retained = re.search(r"(?:기존|쓰던|사용하던)\s*$", text[: match.start()]) and re.match(
            r"\s*(?:은|는|을|를)?\s*(?:두고|유지|계속\s*(?:쓰|사용))", tail
        )
        if retained or _OWNED.search(tail):
            removed.update(group)
        else:
            included.extend(group)
            only |= bool(re.match(r"(?:\s*프레임)?\s*만(?!원)", tail))
        group.clear()
    previous = () if only else current
    return tuple(dict.fromkeys(role for role in (*previous, *included) if role not in removed))


def _budget(text: str, matches: list[re.Match], previous: int | None) -> int | None:
    if not matches:
        return previous
    if len(matches) != 1 or re.search(r"\d\s*[~-]|[~-]\s*\d", text):
        return None
    match = matches[0]
    unit = match["unit"].strip()
    scale = 10_000 if unit.startswith("만") else 1000 if unit.startswith("천") else 1
    value = Decimal(match["number"].replace(",", "")) * scale
    if value != int(value):
        return None
    amount = int(value)
    # "30만원으로 줄여요" sets a new total. "10만원 줄여요" subtracts a difference.
    suffix = text[match.end() :].strip()
    if re.match(r"(?:만큼\s*|더\s*|을\s*|를\s*)?(?:줄|낮|깎|내려|올|늘|추가)", suffix):
        if previous is None:
            return None
        amount = previous + amount if re.search(r"올|늘|추가", suffix) else previous - amount
    return amount if 0 < amount <= 10**15 else None


def includes_fees(question: str) -> bool:
    return bool(_TOTAL_COST.search(question))


def build_quote_reply(
    question: str,
    state: QuoteRequest,
    *,
    company_id: int,
    room_mm: tuple[int, int] | None,
    room_updated: bool = False,
    physical_check: bool = False,
) -> QuoteReply | None:
    text = unicodedata.normalize("NFKC", question).strip()
    amounts = list(_MONEY.finditer(text))
    if physical_check and not (amounts or "견적" in text or "예산" in text):
        return None
    mentions = _ITEM.search(text)
    shopping = _SHOPPING.search(text)
    budget_only = (
        len(amounts) == 1
        and amounts[0].start() == 0
        and re.fullmatch(
            r"\s*(?:이요|이에요|입니다|정도(?:예요|요)?|이내(?:로)?|까지|이하|으로|로)?[.!?\s]*",
            text[amounts[0].end() :],
        )
    )
    if not shopping and _LAYOUT.search(text) and not amounts and not _EDIT.search(text):
        return None
    if not (
        shopping
        or budget_only
        or ((mentions or "가구" in text) and (amounts or _PICK.search(text)))
    ) and not (
        state.active
        and (mentions or amounts or room_updated or _EDIT.search(text) or _BASIC.search(text))
    ):
        return None
    if re.search(r"배송|설치비|운송장|환불|반품", text) and not _TOTAL_COST.search(text):
        return None
    categories = _categories(text, state.categories)
    budget = _budget(text, amounts, state.budget)
    quote = replace(state, active=True, budget=budget, categories=categories)
    extra = _EXTRA.search(text)
    feature = _FEATURES.search(_BASIC.sub("", text))
    # A dimension marked as the room's measurements can be used by the catalog lookup.
    size_constraint = bool(_DIMENSION.search(text)) and (
        room_mm is None
        or re.search(
            r"(?:침대|책상|의자|옷장|소파|식탁)(?:\s*(?:폭|너비|깊이|가로|세로|는|은|이|가))?\s*\d",
            text,
        )
    )
    if extra or feature or size_constraint or _TOTAL_COST.search(text):
        condition = (extra or feature)[0] if extra or feature else "요청하신 치수 또는 부대비용"
        return QuoteReply(
            replace(quote, pending_constraint=True),
            facts={"unchecked_constraint": condition},
        )
    if quote.pending_constraint:
        if not _BASIC.search(text):
            return QuoteReply(quote, facts={"pending_constraint": True})
        quote = replace(quote, pending_constraint=False)
    if not categories or budget is None:
        return QuoteReply(
            quote, facts={"needs_categories": not categories, "needs_budget": budget is None}
        )
    try:
        items = find_quote_items(company_id, categories, room_mm=room_mm)
    except MySQLError, OSError, ValueError:
        return QuoteReply(quote, facts={"available": False})

    subtotal = sum(item.price for item in items.values())
    missing = [_LABELS[role] for role in categories if role not in items]
    recommended_skus = (
        tuple(items[key].sku for key in categories if key in items) if subtotal <= budget else ()
    )
    facts = {
        "items": {role: asdict(item) for role, item in items.items()},
        "subtotal_krw": subtotal,
        "missing": missing,
        "remaining_krw": None if missing else budget - subtotal,
        "delivery_and_installation_included": False,
        "bed_price_is_frame_only": "bed" in categories,
        "fit_check": (
            "pair_footprints" if len(categories) == 2 and not missing else "individual_footprints"
        )
        if room_mm
        else None,
        "price_basis": "IKEA UK 표시가 환산, 시연 재고"
        if company_id == INTERIOR_COMPANY_ID
        else "판매점 카탈로그",
    }
    return QuoteReply(quote, recommended_skus, not recommended_skus, facts)
