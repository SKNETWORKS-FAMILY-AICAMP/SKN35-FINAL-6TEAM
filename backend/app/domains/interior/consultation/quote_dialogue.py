"""Build a provisional furniture basket from the selected seller's catalog."""

import re
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal

from mysql.connector import Error as MySQLError

from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

from .quote_catalog import find_quote_items, select_desk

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
_COST = re.compile(
    r"(배송비|설치비|조립비|운송비|판매가|가격|상품가|물건값|잔액|차액)(?:은|는|이|가|을|를|로)?\s*$"
)
_SHOPPING = re.compile(
    r"견적|예산|구매|구입|판매가|가격|물건값|최저가|재고|살\s*건데|사고\s*싶|사려|얼마(?:예요|인가요)"
)
_PICK = re.compile(r"맞[춰추]|골라|추천")
_EDIT = re.compile(
    r"추가|빼|제외|포함|대신|바꿔|변경|낮춰|올려|줄여|더\s*(?:싸|저렴)|다시\s*(?:계산|견적)"
)
_POSSESSION = re.compile(
    r"보유(?:하고|중|해|함|입니다|\s*$)|(?:이미|갖고|가지고|집에)\s*있|(?:그대로|계속)\s*(?:쓰|써|쓸|둘|두|사용|유지)"
)
_EXCLUDE = re.compile(r"빼|제외|말고|대신|아니라|안\s*(?:살|사)|필요\s*없")
_DISPOSE = re.compile(
    r"처분|버렸|버릴|버려|더는\s*(?:안\s*쓰|없)|(?:은|는|이|가)\s*없(?:어|고|습니다)|있지\s*않"
)
_FURNISHING = re.compile(
    "|".join(_NAMES) + r"|벤치|스툴|거울|옷걸이|책꽂이|책장|선반|조명|모니터|서랍장|신발장"
)
_STORE = re.compile(r"매장|가게|판매|재고|어느|어떤|무슨")
_REFERENCE = re.compile(
    r"(?:그|같은|저)\s*(?:거|걸|것|제품|상품|책상|식탁|의자|침대|옷장|소파|조합)|추천\s*(?:한|하신|받은|해준)|골라\s*준"
)
_BALANCE = re.compile(
    r"잔액|차액|초과|부족|모자|남(?:는|은|을|아|았|나|죠|지|게|아요)|얼마.{0,6}남"
)
_ALTERNATIVE = re.compile(
    r"다른\s*(?:제품|상품|모델|걸|것|책상|의자|식탁|가구)|대안|대체\s*상품|새로\s*(?:골라|추천)|더\s*(?:싸|저렴)"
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


def _mentions(text: str):
    mentions = list(_FURNISHING.finditer(text))
    group = []
    for index, match in enumerate(mentions):
        end = mentions[index + 1].start() if index + 1 < len(mentions) else len(text)
        raw_tail = text[match.end() : end]
        tail = re.split(r"[.!?]", raw_tail, maxsplit=1)[0]
        group.append(match[0])
        # "침대와 책상은 보유" applies the final predicate to both coordinated items.
        if index + 1 < len(mentions) and re.fullmatch(
            r"\s*(?:와|과|이?랑|하고|그리고|및|[,·+])?\s*", raw_tail
        ):
            continue
        prefix = re.split(r"[.!?]", text[: match.start()])[-1]
        retained = re.search(r"(?:기존|쓰던|사용하던)\s*$", prefix) and re.match(
            r"\s*[은는을를]?\s*(?:두고|유지)", tail
        )
        home = re.search(r"(?:집에|갖고|가지고)\s*있는\s*$", prefix)
        bare_exists = re.match(
            r"\s*[은는이가]?\s*있(?:어요|고|습니다)", tail
        ) and not raw_tail.rstrip().endswith("?")
        owns = bool(
            retained
            or home
            or _POSSESSION.search(tail)
            or (bare_exists and not _STORE.search(prefix + tail))
        )
        store_availability = bool(
            _STORE.search(prefix + tail)
            and not home
            and not re.search(r"집에|제가\s*(?:갖|가지)|보유", prefix + tail)
        )
        disposed = bool(_DISPOSE.search(tail) and not store_availability)
        yield tuple(group), tail, owns and not store_availability and not disposed, disposed
        group.clear()


def update_owned(owned, text, *, screen_roles=None):
    if screen_roles is not None:
        owned = [name for name in owned if name not in _NAMES] + [
            _LABELS[role].split()[0] for role in screen_roles
        ]
    known = dict.fromkeys(owned)
    for names, tail, owns, disposed in _mentions(text):
        if disposed or (re.search(r"아니라|대신|말고", tail) and _POSSESSION.search(text)):
            for name in names:
                known.pop(name, None)
        elif owns:
            known.update(dict.fromkeys(names))
    return list(known)


_USE = re.compile(r"공부|학습|필기|독서|사무|업무|게임|게이밍")
_SURFACE = re.compile(
    r"(?:상판|작업\s*면|책상|공책|노트|교재|책(?!상)|자료|서류).{0,22}?(?:넓[게은었]|넉넉|펼[쳐치칠]|펴\s*(?:놓|두))"
    r"|(?:넓은|넉넉한|큰)\s*(?:상판|작업\s*면|책상)"
)
_COMPACT = re.compile(
    r"(?:작은|좁은|아담한|컴팩트한|콤팩트한)\s*(?:책상|상판)|(?:자리|공간).{0,8}(?:절약|덜\s*(?:쓰|차지)|아끼)"
)


def update_desk_preferences(previous, text):
    """Use positive customer statements; change only the preference the customer revised."""
    updated = dict(previous)
    for clause in re.split(r"[.!?;,]|지만", text):
        for match in _USE.finditer(clause):
            use = match[0]
            purpose = (
                "공부"
                if use in {"공부", "학습", "필기", "독서"}
                else "게임"
                if use in {"게임", "게이밍"}
                else "업무"
            )
            if re.match(
                r"(?:용)?(?:으로|은|는|가|이)?\s*(?:말고|대신|보다는|아니|안\s*[해하])",
                clause[match.end() :],
            ):
                if updated.get("purpose") == purpose:
                    updated.pop("purpose")
            else:
                updated["purpose"] = purpose
        for match in sorted(
            [*_SURFACE.finditer(clause), *_COMPACT.finditer(clause)], key=lambda m: m.start()
        ):
            surface = "wide" if match.re is _SURFACE else "compact"
            if re.match(
                r".{0,7}?(?:필요\s*없|원하지\s*않|않아도|싫|아니|말고|대신|보다는)",
                clause[match.end() :],
            ):
                if updated.get("surface") == surface:
                    updated.pop("surface")
            else:
                updated["surface"] = surface
    return updated


def _categories(text: str, current: tuple[str, ...]) -> tuple[str, ...]:
    included = []
    removed = set()
    only = False
    for names, tail, owns, _ in _mentions(text):
        roles = [_NAMES[name] for name in names if name in _NAMES]
        if owns or _EXCLUDE.search(tail):
            removed.update(roles)
        else:
            removed.difference_update(roles)
            included.extend(roles)
            only |= bool(re.match(r"(?:\s*프레임)?\s*만(?!원)", tail))
    previous = () if only else current
    return tuple(dict.fromkeys(role for role in (*previous, *included) if role not in removed))


def _won(match: re.Match) -> int | None:
    unit = match["unit"].strip()
    scale = 10_000 if unit.startswith("만") else 1000 if unit.startswith("천") else 1
    value = Decimal(match["number"].replace(",", "")) * scale
    return int(value) if value == value.to_integral_value() and value <= 10**15 else None


def _budget(text: str, matches: list[re.Match], previous: int | None) -> int | None:
    if not matches:
        return previous
    if (
        len(matches) == 2
        and re.fullmatch(r"\s*(?:에서|말고|대신)\s*", text[matches[0].end() : matches[1].start()])
        and re.match(r"\s*(?:으로|로)", text[matches[1].end() :])
    ):
        matches = [matches[1]]
    if (
        previous is not None
        and re.search(r"맞(?:죠|지|나요|을까요)|맞았나요", text)
        and not re.search(r"변경|정정|바꾸|바꿔|낮추|올리|줄이", text)
    ):
        return previous
    # A quoted unit price or a question repeating a balance is not a new spending limit.
    budget_mentions = [
        m
        for m in matches
        if re.search(r"(?:예산|한도)(?:만|은|는|이|가|을|를)?\s*$", text[: m.start()])
    ]
    if len(budget_mentions) == 1:
        matches = budget_mentions
    elif all(_COST.search(text[: m.start()]) for m in matches):
        return previous
    if len(matches) != 1 or re.search(r"\d\s*[~-]|[~-]\s*\d", text):
        return None
    match = matches[0]
    amount = _won(match)
    if amount is None:
        return None
    # "30만원으로 줄여요" sets a new total. "10만원 줄여요" subtracts a difference.
    suffix = text[match.end() :].strip()
    if re.match(
        r"(?:이?면|이라면)|(?:으로|로|만큼|더|을|를)?\s*"
        r"(?:줄이|낮추|깎으?|내리|올리|늘리|추가하)(?:면|지\s*(?:마|말|않))",
        suffix,
    ):
        return previous
    if change := re.match(
        r"(?:만큼|을|를)?\s*(?:더\s*)?(줄여|줄이|낮춰|낮추|깎|내려|내리|올려|올리|늘려|늘리|추가)",
        suffix,
    ):
        if previous is None:
            return None
        amount = (
            previous + amount if change[1].startswith(("올", "늘", "추가")) else previous - amount
        )
    return amount if 0 < amount <= 10**15 else previous


def includes_fees(question: str) -> bool:
    return bool(_TOTAL_COST.search(question))


def cost_hypothesis(question: str) -> tuple[str, int] | None:
    """Identify a fee to add or the single item whose price would change."""
    amounts = list(_MONEY.finditer(question))
    if len(amounts) != 1:
        return None
    amount = amounts[0]
    prefix = question[: amount.start()]
    label = _COST.search(prefix)
    if (
        label
        and label[1].endswith("비")
        and re.search(
            r"총액|합계|합치|합쳐|총\s*얼마|얼마|초과|예산|잔액|전체\s*비용|남거나|차액", question
        )
        and not re.search(
            r"실제|정책|무료|할인|환불|면제|제외|포함돼|포함된|맞나요|맞죠|안\s*내|않", question
        )
        and re.match(
            r"\s*(?:[이가도]?\s*(?:더\s*)?들(?:어|면)|[이가]?\s*추가(?:된다고|로|돼|되면)|[을를]?\s*더하(?:면|고)|까지\s*(?:제가\s*)?낼|(?:으로|로)\s*잡)",
            question[amount.end() :],
        )
    ):
        value = _won(amount)
        return (label[1], value) if value is not None else None
    if (
        not label
        or label[1] in ("잔액", "차액")
        or not re.match(
            r"\s*(?:이?면|이라면|(?:더\s*)?(?:붙|들|추가되)(?:어도|으면|면)|(?:이?라고|으로)\s*가정)",
            question[amount.end() :],
        )
    ):
        return None
    value = _won(amount)
    if value is None:
        return None
    if label[1].endswith("비"):
        return label[1], value
    names = _ITEM.findall(prefix)
    return (_NAMES[names[0]] if len(names) == 1 else ""), value


def hypothetical_total(items, budget, assumption, previous_fee=None):
    """Calculate against current seller prices without changing the quote."""
    target, value = assumption
    subtotal = sum(item.price for item in items.values())

    def result(total):
        if budget is None:
            return f"합계는 {total:,}원입니다. 전체 예산을 알려 주시면 잔액도 계산해 드릴게요."
        remaining = budget - total
        if remaining < 0:
            return f"합계는 {total:,}원으로 예산을 {-remaining:,}원 초과해요."
        if remaining == 0:
            return f"합계는 {total:,}원으로 예산과 딱 맞아 잔액은 0원이에요."
        return f"합계는 {total:,}원이고 {remaining:,}원이 남아요."

    if target.endswith("비"):
        total = subtotal + value
        text = f"상품 {subtotal:,}원에 {target} {value:,}원만 더하면 {result(total)}"
        if previous_fee and previous_fee[0].endswith("비") and previous_fee[0] != target:
            fee, extra = previous_fee
            text += f" 앞서 가정한 {fee} {extra:,}원까지 더하면 {result(total + extra)}"
        return text + " 말씀하신 금액으로 계산한 예시이며 실제 요금은 판매점 정책을 확인해 주세요."
    if target not in items:
        return "현재 구성에서 어떤 가구의 가격을 바꿔 계산할지 알려 주세요."
    other = ", ".join(f"{_LABELS[r]} {i.price:,}원" for r, i in items.items() if r != target)
    kept = f"{other}은 그대로 두고 " if other else ""
    return (
        f"{kept}{_LABELS[target]} 가격을 {value:,}원으로 가정하면 "
        f"{result(subtotal - items[target].price + value)} 배송비와 설치비는 제외했어요."
    )


def build_quote_reply(
    question: str,
    state: QuoteRequest,
    *,
    company_id: int,
    room_mm: tuple[int, int] | None,
    room_updated: bool = False,
    budget_from_screen: bool = False,
    physical_check: bool = False,
    offered: dict | None = None,
    desk_preferences: dict | None = None,
    preference_changed: bool = False,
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
        and (
            mentions
            or amounts
            or room_updated
            or _EDIT.search(text)
            or _BASIC.search(text)
            or _REFERENCE.search(text)
            or _BALANCE.search(text)
            or preference_changed
            or _PICK.search(text)
        )
    ):
        return None
    if re.search(r"배송|설치비|운송장|환불|반품", text) and not _TOTAL_COST.search(text):
        return None
    categories = _categories(text, state.categories)
    # The validated survey already includes this turn's adjustment.
    budget = state.budget if budget_from_screen else _budget(text, amounts, state.budget)
    quote = replace(state, active=True, budget=budget, categories=categories)
    kept = {name for names, _, owns, _ in _mentions(text) if owns for name in names}
    extra = next((m for m in _EXTRA.finditer(text) if m[0] not in kept), None)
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
    price_only = bool(
        re.search(r"가격|판매가|얼마|물건값|상품값|최저가", text) and not _BALANCE.search(text)
    )
    if not categories or (budget is None and not price_only):
        return QuoteReply(
            quote, facts={"needs_categories": not categories, "needs_budget": budget is None}
        )
    reference = bool(
        _REFERENCE.search(text)
        or _BALANCE.search(text)
        or (
            amounts
            and state.active
            and (not _PICK.search(text) or re.search(r"(?:예산|한도)만", text))
        )
    )
    alternatives = _ALTERNATIVE.search(text) or (
        not _REFERENCE.search(text) and re.search(r"(?:매장|가게|여기).{0,32}살\s*수\s*있", text)
    )
    pinned = (
        {}
        if alternatives or (preference_changed and not _REFERENCE.search(text)) or not reference
        else {role: item["sku"] for role, item in (offered or {}).items() if role in categories}
    )
    # A singular demonstrative cannot silently select a different item or a whole basket.
    if offered is not None and _REFERENCE.search(text) and not alternatives:
        named = [
            role
            for role in pinned
            if _LABELS[role].split()[0] in text or offered[role]["name"] in text
        ]
        if not named and len(pinned) == 1 and not _ITEM.search(text):
            named = list(pinned)
        if (
            len(named) == 1
            and not re.search(r"추가|빼|제외|포함|대신", text)
            and len(categories) > 1
            and not re.search(r"조합|합계|모두|둘\s*다", text)
        ):
            categories = tuple(named)
            pinned = {role: pinned[role] for role in named}
        elif not pinned or (
            len(pinned) > 1 and not named and not re.search(r"조합|합계|모두|둘\s*다|총", text)
        ):
            return QuoteReply(quote, facts={"needs_reference": True})
    filters = {"skus": pinned} if pinned else {}
    if offered and re.search(r"다른|대안|대체", text) and alternatives:
        filters["exclude_skus"] = tuple(
            item["sku"] for role, item in offered.items() if role in categories
        )
    try:
        selection = {}
        if desk_preferences is not None and categories == ("desk",):
            items, selection = select_desk(
                company_id,
                room_mm,
                budget,
                desk_preferences.get("surface"),
                sku=pinned.get("desk"),
                exclude_skus=filters.get("exclude_skus", ()),
            )
            if pinned and selection and offered["desk"].get("selection"):
                selection["original_basis"] = offered["desk"]["selection"]["basis"]
        else:
            items = find_quote_items(company_id, categories, room_mm=room_mm, **filters)
    except MySQLError, OSError, ValueError:
        return QuoteReply(quote, facts={"available": False})

    subtotal = sum(item.price for item in items.values())
    missing = [_LABELS[role] for role in categories if role not in items]
    recommended_skus = (
        tuple(items[key].sku for key in categories if key in items)
        if budget is None or subtotal <= budget
        else ()
    )
    facts = {
        "items": {role: asdict(item) for role, item in items.items()},
        "subtotal_krw": subtotal,
        "missing": missing,
        "remaining_krw": None if missing or budget is None else budget - subtotal,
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
    if pinned:
        facts["referenced_items"] = {role: offered[role]["name"] for role in pinned}
    if selection:
        facts["desk_selection"] = selection
    return QuoteReply(quote, recommended_skus, not recommended_skus, facts)
