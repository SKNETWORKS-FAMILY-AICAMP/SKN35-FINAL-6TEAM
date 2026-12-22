"""Keep customer-provided bedroom requirements across consultation turns."""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Literal

_NUM = r"(?<![\d.,+\-])(?:\d{1,3}(?:,\d{3})+|\d{1,6})(?:\.\d{1,3})?(?![\d.])"
_UNIT = r"mm|cm|m"
_PAIR = (
    rf"(?:가로\s*[:=]?\s*)?(?P<width>{_NUM})\s*(?P<width_unit>{_UNIT})?\s*"
    rf"(?:[x×*]|[,\s]*(?:세로|길이|깊이)\s*[:=]?)\s*"
    rf"(?P<depth>{_NUM})\s*(?P<depth_unit>{_UNIT})?(?![a-z0-9])"
)
_LABEL = r"(?P<label>작은\s*방|침실|방|침대\s*프레임|침대|책상)"
_QUALIFIER = (
    r"(?:의|은|는|이|가)?\s*(?:(?:안쪽|내부|실측|치수|크기)\s*)*(?:은|는|이|가)?\s*[:=]?\s*"
)
_UNITLESS_PAIR = r"(\d{1,5}(?:\.\d{1,3})?)\s*[,×x*]\s*(\d{1,5}(?:\.\d{1,3})?)"
_ROOM_WITHOUT_UNIT = re.compile(
    r"(?:침실|방)"
    + _QUALIFIER
    + _UNITLESS_PAIR
    + r"(?![\d.]|\s*(?:[,×x*]\s*\d|[a-z]|밀리|센티|미터|만?\s*원))"
)
_ROOM_UNIT_PROMPT = re.compile(
    rf"(?:침실|방){_QUALIFIER}(?:{_UNITLESS_PAIR})?(?:의|은|는|이|가)?\s*(?:단위|(?:cm|mm|m)인)"
)
_UNIT_REPLY = re.compile(
    r"(?:(?:네|당연히)[,\s]+)*(?:" + _UNITLESS_PAIR + r"\s*)?"
    r"(mm|cm|m|밀리미터|센티미터|센티|미터)\s*(?:지요|지|죠|이에요|예요|에요|입니다|요)?"
    r"(?:[,\s]+당연히)?(?=\s*(?:$|[.!]|,\s+|그리고\s))"
)
_SIZES = re.compile(_LABEL + _QUALIFIER + _PAIR)
_SIZE = re.compile(_PAIR)
_ROOM_AFTER_SIZE = re.compile(
    _PAIR + r"\s*(?:짜리\s*)?(?:작은\s*방|침실|방)(?=[은는이에을를에서\s,.!?]|$)"
)
_BARE_SIZE_END = re.compile(r"\s*(?:이(?:에요|예요|고요|고|라고요)|입니다|예요|에요)?\s*[.!]?\s*$")
_ROOM_CORRECTION_END = re.compile(
    r"\s*(?:으로|로)\s*(?:다시\s*(?:쟀|재|측정)|수정|정정)[가-힣\s]*[.!]?\s*$"
)
_REJECTION = re.compile(r"\s*(?:가|이|은|는)?\s*(?:아니라|아니고|아닌|아니에요|아닙니다)")
_PYEONG = re.compile(rf"(?P<area>{_NUM})\s*평(?!형|방미터)")
_ROOM_AREA = re.compile(rf"(?:방|침실)(?:은|는|이|가)?\s*{_NUM}\s*평(?!형|방미터)")
_HOME_AREA_PREFIX = re.compile(
    r"(?:아파트|오피스텔|집|주택|공급|전용)(?:\s*전체)?(?:\s*면적)?(?:은|는|이|가)?\s*$"
)
_LENGTH = rf"(?P<number>{_NUM})\s*(?P<unit>{_UNIT})(?![a-z0-9])"
_SINGLE = re.compile(_LENGTH)
_CHAIR = re.compile(
    r"의자(?:를|는|가)?\s*(?:(?:빼는|뺀|뺄|당기는|당길|사용|이동|뒤로)\s*)"
    r"(?:공간|거리|여유|폭|데)?(?:은|는|이|가)?\s*[:=]?\s*" + _LENGTH
)
_PASSAGE = re.compile(
    r"(?P<prefix>최소|희망|목표)?\s*(?:통로|동선)(?:\s*(?:폭|너비|넓이|여유))?"
    rf"(?:은|는|이|가|을|를)?\s*(?P<constraint>최소|희망|목표)?\s*[:=]?\s*{_LENGTH}"
    r"\s*(?P<wish>이상|(?:정도|는|은)?\s*(?:필요|원하|원해|원합|확보|있어야|남겨))?"
)
_DIVIDER = re.compile(
    r"(?:파티션|스크린|칸막이)(?:의)?\s*(?:받침|안정대)(?:이|가|은|는)?\s*"
    r"(?:통로\s*쪽(?:으로)?\s*)?(?:돌출|깊이|폭)?\s*[:=]?\s*" + _LENGTH
)
_PRIVACY = re.compile(
    r"안\s*보(?:이게|였으면|이면|여야)|보이지\s*않(?:게|았으면|도록)|눈에\s*안\s*띄|"
    r"시선\s*(?:차단|가리|가려|이\s*안\s*닿게)|"
    r"가리고\s*싶|가려\s*(?:줘|주|졌으면)|숨기고\s*싶"
)
_ZONE = re.compile(
    r"(?:공부(?:하는)?\s*(?:곳|자리|공간|쪽)|분위기|영역|구역|자리|공간)\s*만\s*(?:나누|나눠|나눌|구분|분리)|"
    r"(?:시각적으로|분위기로|러그로|조명으로)\s*(?:(?:공간|구역|자리)\s*(?:을|를)?\s*)?"
    r"(?:나누|나눠|나눌|구분|분리)|시선\s*차단(?:은|이|할)?\s*(?:말고|안\s*해도|필요\s*없|까지는\s*필요\s*없)|"
    r"(?:안\s*가려도|가리(?:지는|지)?\s*않아도|가리지\s*말고|가리고\s*싶지\s*않|"
    r"가릴\s*필요(?:는)?\s*(?:없|없이))"
)
_CEILING = r"천장(?:에|은|을|도)?\s*(?:구멍(?:을|은|이)?\s*)?"
_DRILLING_DENIED = re.compile(
    _CEILING + r"(?:무\s*타공|(?:못|안)\s*(?:뚫|내|타공)|(?:타공(?:은|이|을)?|뚫기|뚫을|낼)\s*"
    r"(?:(?:할\s*)?수\s*)?(?:불가|금지|없|못|어렵|안\s*(?:돼|되)))"
)
_DRILLING_ALLOWED = re.compile(
    _CEILING + r"(?:타공(?:은|이|을)?\s*(?:(?:할\s*)?수\s*)?(?:가능|있)|"
    r"(?:뚫어도|내도)\s*(?:괜찮|돼|되)|(?:뚫을|낼)\s*수\s*있)"
)
_DRILLING_UNKNOWN = re.compile(
    _CEILING
    + r"(?:타공(?:은|이|을)?\s*(?:가능한지|해도\s*되는지)|(?:뚫어도|내도)\s*(?:되는지|될지))"
)
_CHOICE = re.compile(r"아니면|또는|혹은|어떻게\s*할지\s*모르")
_BEDROOM_TERMS = re.compile(
    r"침대|침실|책상|작은\s*방|방\s*(?:치수|실측|가로|가구|배치)|"
    r"공간\s*(?:을\s*)?(?:분리|나누|나눠|나눌|구분)|시선\s*차단|"
    r"옷장|붙박이장|서랍장|슬라이딩\s*도어|여닫이|벙커\s*침대|로프트\s*침대|"
    r"수납\s*침대|전도\s*방지|결로|외벽|콘센트|소파|식탁|매트리스|무타공"
)
_FOLLOWUP_TERMS = re.compile(
    r"파티션|칸막이|스크린|커튼|러그|조명|방문|창문|서랍|의자|통로|가로|세로"
)
_STUDY_ZONE = re.compile(r"(?:공부|학습|작업)(?:하는|할|용)?\s*(?:곳|자리|공간|구역|쪽)")
_DESK_SCREEN = re.compile(r"파티션\s*책상|책상\s*부착|책상.{0,18}가림판|가림판.{0,12}책상")
_FLOOR_SCREEN = re.compile(
    r"(?:독립형|바닥형|자립형)\s*(?:파티션|스크린|가림막)?|바닥에\s*세[우워]"
)
_ADHESIVE_RAIL = re.compile(r"(?:접착(?:식)?|붙이는|테이프형)\s*(?:커튼\s*)?레일")
_RAIL_DETAILS = re.compile(
    r"^레일|(?:커튼|접착식)\s*레일|모델명|제품이(?:에요|고요)|설치면|부착면|벽지|(?:벽|천장).{0,6}(?:재질|석고|타일|콘크리트)|"
    r"커튼.{0,6}무게|허용\s*하중|\d\s*(?:kg|킬로|그램)"
)
_DISMISSED = re.compile(
    r"\s*(?:제품|브랜드|모델)?\s*(?:은|는|이|가|을|를)?\s*(?:말고|대신|빼고|제외|아니|아닌|싫|필요\s*없|"
    r"안\s*(?:쓰|쓸|써|하|할|달)|쓰지\s*않)"
)
_MATERIAL_OR_LOAD_WORDS = re.compile(
    r"\d+(?:\.\d+)?\s*(?:kg|g|킬로그램|킬로|그램)|부착면|설치면|표면|재질|벽지|벽|천장|"
    r"석고보드|석고|타일|콘크리트|커튼|무게|괜찮나요|가능한가요|가능해요|되나요|"
    r"(?:쓸|붙일|달|설치할|사용할)\s*수\s*(?:있나요|있을까요)|"
    r"(?:써도|붙여도|달아도|설치해도|사용해도)\s*(?:되나요|될까요)|"
    r"입니다|이에요|예요|이고요|인데요|인데|이고|에서|에|은|는|이|가|도|면|요|[\s,.?!]+"
)
_DIVIDER_FOLLOWUPS = {
    "파티션 책상": re.compile(r"가림판|어느\s*쪽|오른쪽|왼쪽|가림\s*높이"),
    "독립형 스크린": re.compile(r"받침|가림\s*높이|벽.{0,4}고정"),
    "접착식 커튼 레일": _RAIL_DETAILS,
}
_SCALE_MM = {"m": 1000, "cm": 10, "mm": 1}


@dataclass(frozen=True)
class Requirements:
    active: bool = False
    area_pyeong: Decimal | None = None
    room_mm: tuple[int, int] | None = None
    bed_mm: tuple[int, int] | None = None
    desk_mm: tuple[int, int] | None = None
    chair_mm: int | None = None
    passage_mm: int | None = None
    divider_mm: int | None = None
    intent: Literal["privacy", "zone"] | None = None
    ceiling_drilling: bool | None = None
    divider_topic: Literal["파티션 책상", "독립형 스크린", "접착식 커튼 레일"] | None = None
    rail_manufacturer: str | None = None


def _normalize(message: str) -> str:
    return unicodedata.normalize("NFKC", message).strip().casefold()


def room_unit_confirmation(message: str, history: Sequence[dict[str, str]]) -> str | None:
    """Apply a unit only to room dimensions supplied by the customer in the preceding turn."""
    reply = _UNIT_REPLY.match(_normalize(message))
    if not reply or len(history) < 2:
        return None
    user, assistant = history[-2:]
    if user["role"] != "user" or assistant["role"] != "assistant":
        return None
    pairs = _ROOM_WITHOUT_UNIT.findall(_normalize(user["content"]))
    if len(pairs) != 1:
        return None
    prompt = _normalize(assistant["content"])
    if not _ROOM_UNIT_PROMPT.search(prompt) and not (
        "단위" in prompt
        and pairs[0] in re.findall(_UNITLESS_PAIR, prompt)
        and not re.search(r"(?:책상|침대|의자|옷장|소파|식탁)\s*(?:크기|치수)?\s*단위", prompt)
    ):
        return None
    width, depth = reply.group(1, 2) if reply[1] else pairs[0]
    unit = {"밀리미터": "mm", "센티미터": "cm", "센티": "cm", "미터": "m"}.get(reply[3], reply[3])
    return f"방 {width}×{depth}{unit}"


def _to_mm(number: str, unit: str) -> int | None:
    mm = Decimal(number.replace(",", "")) * _SCALE_MM[unit]
    if 0 < mm <= 100_000 and mm == mm.to_integral_value():
        return int(mm)
    return None


def _dimensions(match: re.Match[str]) -> tuple[int, int] | None:
    first_unit, last_unit = match.group("width_unit", "depth_unit")
    if not (unit := first_unit or last_unit):
        return None
    width = _to_mm(match["width"], first_unit or unit)
    depth = _to_mm(match["depth"], last_unit or unit)
    if width is not None and depth is not None:
        return width, depth
    return None


def _bare_dimensions(text: str, *, correction_only: bool = False) -> tuple[int, int] | None:
    match = _SIZE.match(text)
    if match:
        ending = text[match.end() :]
        if _ROOM_CORRECTION_END.fullmatch(ending) or (
            not correction_only and _BARE_SIZE_END.fullmatch(ending)
        ):
            return _dimensions(match)
    return None


def has_ambiguous_dimensions(message: str, state: Requirements) -> bool:
    if state.room_mm is None:
        return False
    text = _normalize(message)
    return (
        _bare_dimensions(text) is not None and _bare_dimensions(text, correction_only=True) is None
    )


def discusses_adhesive_rail(message: str, state: Requirements) -> bool:
    return state.divider_topic == "접착식 커튼 레일" or bool(
        _ADHESIVE_RAIL.search(_normalize(message))
    )


def named_manufacturer(message: str, names: Iterable[tuple[str, ...]]) -> str | None:
    """Use the canonical name only when the customer names one of the indexed manufacturers."""
    text = _normalize(message)
    if re.search(r"다른\s*(?:회사|브랜드|제조사)(?:의|에서|\s*제품)", text):
        return None
    matches = set()
    for aliases in names:
        # 긴 이름 뒤의 거절 표현을 짧은 별칭이 다시 긍정으로 인식하지 않게 한다.
        spellings = {
            r"\s*".join(re.escape(word) for word in _normalize(alias).split()) for alias in aliases
        }
        if not spellings:
            continue
        pattern = "|".join(sorted(spellings, key=len, reverse=True))
        for match in re.finditer(r"(?<!\w)(?:" + pattern + r")(?![a-z0-9])", text):
            if not _DISMISSED.match(text, match.end()):
                matches.add(aliases[0])
    return next(iter(matches)) if len(matches) == 1 else None


def is_bedroom_request(message: str, state: Requirements, manufacturer: str | None = None) -> bool:
    text = _normalize(message)
    if (
        _BEDROOM_TERMS.search(text)
        or _SIZES.search(text)
        or _ROOM_AREA.search(text)
        or _ROOM_AFTER_SIZE.search(text)
    ):
        return True
    if (_STUDY_ZONE.search(text) and _ZONE.search(text)) or (
        _ADHESIVE_RAIL.search(text) and ("커튼" in text or manufacturer)
    ):
        return True
    if state.divider_topic and _DIVIDER_FOLLOWUPS[state.divider_topic].search(text):
        return True
    if state.divider_topic == "접착식 커튼 레일" and manufacturer:
        return True
    return state.active and bool(
        _FOLLOWUP_TERMS.search(text)
        or _FLOOR_SCREEN.search(text)
        or _PYEONG.search(text)
        or _bare_dimensions(text)
        or _PRIVACY.search(text)
        or _ZONE.search(text)
        or _DRILLING_DENIED.search(text)
        or _DRILLING_ALLOWED.search(text)
        or _DRILLING_UNKNOWN.search(text)
    )


def _divider_context(
    state: Requirements, text: str, manufacturer: str | None
) -> tuple[str | None, str | None]:
    """Keep the installation option and its manufacturer scoped to the current subject."""
    topic = state.divider_topic
    if topic and not _DIVIDER_FOLLOWUPS[topic].search(text):
        # A named manufacturer can answer our rail question by itself. Naming a new
        # furniture subject from that manufacturer starts a different consultation topic.
        topic = (
            "접착식 커튼 레일"
            if topic == "접착식 커튼 레일" and manufacturer and not _BEDROOM_TERMS.search(text)
            else None
        )
    if _ZONE.search(text):
        topic = None
    options = (
        ("파티션 책상", _DESK_SCREEN),
        ("독립형 스크린", _FLOOR_SCREEN),
        ("접착식 커튼 레일", _ADHESIVE_RAIL),
    )
    mentions = [(m.end(), name) for name, pattern in options for m in pattern.finditer(text)]
    if mentions:
        selected = [(end, name) for end, name in mentions if not _DISMISSED.match(text, end)]
        topic = max(selected)[1] if selected else None
    if topic != "접착식 커튼 레일":
        manufacturer = None
    elif (
        not manufacturer
        and _RAIL_DETAILS.search(text)
        and not _MATERIAL_OR_LOAD_WORDS.sub("", text)
    ):
        manufacturer = state.rail_manufacturer
    return topic, manufacturer


def update_requirements(
    state: Requirements, message: str, manufacturer: str | None = None
) -> Requirements:
    """Merge explicit statements, retaining any facts the customer has not changed."""
    if not is_bedroom_request(message, state, manufacturer):
        return state

    text = _normalize(message)
    updates: dict[str, object] = {"active": True}
    for match in _ROOM_AFTER_SIZE.finditer(text):
        if dims := _dimensions(match):
            updates["room_mm"] = dims
    for match in _PYEONG.finditer(text):
        if _HOME_AREA_PREFIX.search(text[: match.start()]):
            continue
        area = Decimal(match["area"].replace(",", ""))
        if area > 0:
            updates["area_pyeong"] = None if _REJECTION.match(text, match.end()) else area

    for match in _SIZES.finditer(text):
        label = match["label"]
        key = "bed_mm" if label.startswith("침대") else "desk_mm" if label == "책상" else "room_mm"
        if rejection := _REJECTION.match(text, match.end()):
            correction = _SIZE.match(text[rejection.end() :].lstrip())
            updates[key] = _dimensions(correction) if correction else None
        elif dimensions := _dimensions(match):
            updates[key] = dimensions
    if state.active and (
        dimensions := _bare_dimensions(text, correction_only=state.room_mm is not None)
    ):
        updates["room_mm"] = dimensions

    for key, pattern in (("chair_mm", _CHAIR), ("divider_mm", _DIVIDER), ("passage_mm", _PASSAGE)):
        for match in pattern.finditer(text):
            if key == "passage_mm" and not any(match.group("prefix", "constraint", "wish")):
                continue
            if rejection := _REJECTION.match(text, match.end()):
                correction = _SINGLE.match(text[rejection.end() :].lstrip())
                updates[key] = (
                    _to_mm(correction["number"], correction["unit"]) if correction else None
                )
            elif length := _to_mm(match["number"], match["unit"]):
                updates[key] = length

    for key, choices in (
        ("intent", (("privacy", _PRIVACY), ("zone", _ZONE))),
        (
            "ceiling_drilling",
            ((True, _DRILLING_ALLOWED), (False, _DRILLING_DENIED), (None, _DRILLING_UNKNOWN)),
        ),
    ):
        matches = [
            (match.end(), value) for value, pattern in choices for match in pattern.finditer(text)
        ]
        if key == "intent" and len({value for _, value in matches}) > 1 and _CHOICE.search(text):
            continue
        if matches:
            updates[key] = max(matches, key=lambda item: item[0])[1]

    topic, manufacturer = _divider_context(state, text, manufacturer)
    return replace(state, **updates, divider_topic=topic, rail_manufacturer=manufacturer)
