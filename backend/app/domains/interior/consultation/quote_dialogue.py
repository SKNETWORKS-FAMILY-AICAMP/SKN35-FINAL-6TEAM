"""Build a provisional furniture basket from the selected seller's catalog."""

import re
import unicodedata
from dataclasses import dataclass, replace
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
    text: str
    recommended_skus: tuple[str, ...] = ()
    no_matching_products: bool | None = None  # None means matching could not be evaluated.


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
        if _OWNED.search(tail):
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


def quote_turn(
    question: str,
    state: QuoteRequest,
    *,
    company_id: int,
    room_mm: tuple[int, int] | None,
    room_updated: bool = False,
    physical_check: bool = False,
) -> tuple[QuoteRequest, str] | None:
    reply = build_quote_reply(
        question,
        state,
        company_id=company_id,
        room_mm=room_mm,
        room_updated=room_updated,
        physical_check=physical_check,
    )
    return (reply.state, reply.text) if reply is not None else None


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
            f"‘{condition}’ 조건까지 충족하는 금액은 현재 상품 자료만으로 확정하기 어려워요. "
            "침대 프레임·책상·의자·옷장·소파·식탁 중 각 1개씩의 기본 상품가로 비교하려면 "
            "‘기본형으로’라고 알려주세요.",
        )
    if quote.pending_constraint:
        if not _BASIC.search(text):
            return QuoteReply(
                quote, "앞서 요청하신 조건을 확인해야 해요. 조건 없이 각 1개씩 상품가를 볼까요?"
            )
        quote = replace(quote, pending_constraint=False)
    if not categories or budget is None:
        prompts = []
        if not categories:
            prompts.append(
                "새로 살 가구는 무엇인가요? 침대 프레임·책상·의자·옷장·소파·식탁을 고를 수 있어요."
            )
        if budget is None:
            prompts.append("전체 상품 예산은 얼마인가요? 예를 들어 ‘50만 원’처럼 알려주세요.")
        return QuoteReply(quote, " ".join(prompts))
    try:
        items = find_quote_items(company_id, categories, room_mm=room_mm)
    except MySQLError, OSError, ValueError:
        return QuoteReply(
            quote, "판매사의 상품 가격·재고를 조회할 수 없어 지금은 금액을 확인할 수 없어요."
        )

    lines = [f"총예산 {budget:,}원 · 요청 품목 각 1개 기준"]
    subtotal = 0
    missing = []
    quoted_skus = []
    for key in categories:
        item = items.get(key)
        if item is None:
            missing.append(_LABELS[key])
            continue
        subtotal += item.price
        quoted_skus.append(item.sku)
        size = f", {item.width_mm:,}×{item.depth_mm:,}mm" if item.width_mm and item.depth_mm else ""
        color = f", {item.color}" if item.color else ""
        lines.append(
            f"- {_LABELS[key]} · {item.name} (SKU {item.sku}{color}{size}) · {item.price:,}원"
        )
        if item.source_url:
            lines.append(f"  상품 출처 {item.source_url}")
    if missing:
        lines.append(f"{', '.join(missing)}의 조건에 맞는 가격·재고를 확인할 수 없어요.")
        if items:
            lines.append(
                f"확인된 품목 소계 {subtotal:,}원. 빠진 품목이 있어 전체 견적은 미정이에요."
            )
    else:
        difference = budget - subtotal
        balance = (
            f"남은 예산 {difference:,}원" if difference >= 0 else f"예산보다 {-difference:,}원 초과"
        )
        lines.append(f"상품 합계 {subtotal:,}원 · {balance}.")
        if difference < 0:
            lines.append(
                "확인된 최저가 조합도 예산을 넘어요. 제외할 품목이나 조정할 예산을 알려주세요."
            )
    if items:
        lines.append("배송·설치 비용은 별도 확인이 필요해요.")
        if "bed" in categories:
            lines.append(
                "침대는 프레임 1개 기준이에요. 매트리스 포함 여부는 상품 구성을 확인해 주세요."
            )
        if room_mm:
            if len(categories) == 2 and not missing:
                lines.append(
                    "방 치수 안에 두 가구의 직사각형 외곽이 겹치지 않는 조합이에요. 통로와 문 열림은 도면으로 확인해 주세요."
                )
            else:
                lines.append(
                    "방 치수와 각 가구의 외곽을 개별 비교했어요. 전체 배치와 통로는 도면으로 확인해 주세요."
                )
        else:
            lines.append(
                "방 안쪽 가로×세로를 알려주시면 그 크기에 들어가는 후보로 다시 계산할게요."
            )
        if company_id == INTERIOR_COMPANY_ID:
            lines.append(
                "IKEA UK 2026-11-30 표시가를 원화로 환산한 참고 견적이며 재고는 시연 수량이에요."
            )
    recommended_skus = tuple(quoted_skus) if subtotal <= budget else ()
    return QuoteReply(quote, "\n".join(lines), recommended_skus, not recommended_skus)
