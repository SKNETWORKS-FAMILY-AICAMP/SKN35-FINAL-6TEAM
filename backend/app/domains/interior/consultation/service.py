"""Combine room requirements, cited consultation cards, and measured layout checks."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from .layout import LayoutCheck, LayoutPlan, check_layout
from .requirements import (
    Requirements,
    discusses_adhesive_rail,
    has_ambiguous_dimensions,
    is_bedroom_request,
    named_manufacturer,
    update_requirements,
)
from .retrieval import ConsultationRetriever, Evidence


@dataclass(frozen=True)
class Reply:
    state: Requirements
    text: str
    sources: tuple[Evidence, ...] = ()
    layout_check: LayoutCheck | None = None
    status: Literal["clarification", "checked", "insufficient", "out_of_scope"] = "clarification"


_EXPANDED_TOPIC_TRIGGERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("침대 치수", ("매트리스", "헤드보드", "프레임 외곽")),
    ("수납 침대", ("수납 침대", "수납침대", "침대 서랍", "하부 서랍")),
    ("벙커침대", ("벙커침대", "벙커 침대", "로프트", "천장고")),
    ("옷장", ("옷장", "슬라이딩", "여닫이")),
    ("붙박이장", ("붙박이장", "서랍장")),
    ("전도 방지", ("전도 방지", "넘어짐", "벽 고정")),
    ("책상 깊이", ("책상 깊이", "모니터", "작업 공간")),
    ("의자 공간", ("의자 회전", "바퀴", "보호 매트")),
    ("커튼 레일", ("커튼 레일", "브래킷", "vidga")),
    ("창문 위치", ("채광", "환기", "창문")),
    ("외벽 배치", ("외벽", "결로", "통풍")),
    ("무타공", ("무타공", "전월세", "임대")),
    ("작업등", ("작업등", "스탠드", "간접조명")),
    ("콘센트 위치", ("콘센트", "전선", "멀티탭")),
    ("소파 배치", ("소파", "식탁", "테이블")),
)
_FURNITURE_ITEM = re.compile(r"가구|소파|쇼파|매트리스|옷장|서랍장|침대|책장|책상|포장")
_ACCESS_POINT = re.compile(r"현관|복도|출입구|엘리베이터|승강기|계단")
_ACCESS_QUESTION = re.compile(r"배송|들어가|들어갈|들여|통과|옮기|옮길")
_PAX = re.compile(r"(?<![a-z0-9])(?:pax(?![a-z0-9])|팍스)(?:\s*팍스)?(?:\s*옷장)?")
_PAX_HEIGHT = re.compile(
    r"천장(?:\s*(?:고|높이|까지)|(?:이|은)?\s*(?:낮|높|몇|얼마|\d))|조립\s*(?:공간|높이)|상부\s*여유"
)
_LOFT_BED = re.compile(r"(?:로프트|벙커)\s*침대")
_SMASTAD = re.compile(
    r"(?<![a-z0-9])(?:sm[aå]stad(?![a-z0-9])(?:\s*스모스타드)?|스모스타드)"
    rf"\s*(?:(?:의|라는)\s*)?{_LOFT_BED.pattern}(?:\s*프레임)?"
)
_SMASTAD_SKU = re.compile(r"(?<![\d.])304[.\s]?540[.\s]?37(?!\d)")
_BED_SERIES = re.compile(r"(?<![a-z0-9])(?:sm[aå]stad(?![a-z0-9])|스모스타드)")
_RAIL_SERIES = re.compile(r"(?<![a-z0-9])(?:vidga(?![a-z0-9])|비드가)")
_MEASURE = re.compile(r"(?<![\d.])\d+(?:\.\d+)?\s*(?:mm|cm|kg)\b", re.I | re.ASCII)
_IKEA_SKU = re.compile(r"(?<![\d.])\d{3}[.\s]?\d{3}[.\s]?\d{2}(?!\d)")
_BED_INSTALLATION = re.compile(
    r"(?:설치|조립)(?!\s*(?:비|료|서비스|(?:를\s*)?해\s*주))|천장|매트리스|하부|연령|치수|높이|두께"
)
_REJECTED_MODEL = re.compile(
    r"\s*(?:의\s*)?(?:(?:로프트\s*침대|벙커\s*침대|옷장|모델|제품)(?:\s*프레임)?\s*)?"
    r"(?:은|는|이|가|을|를)?\s*(?:말고|대신|빼고|제외|아니)"
)


def _names_product(pattern: re.Pattern[str], question: str) -> bool:
    return any(not _REJECTED_MODEL.match(question, m.end()) for m in pattern.finditer(question))


def measures(text: str) -> set[str]:
    return {"".join(v.split()).casefold() for v in _MEASURE.findall(text)}


def unrelated_spec(answer: str, context: str, cards: list[Evidence]) -> bool:
    """모델명이 생략돼도 다른 제품 전용 문서에서만 가져온 수치는 걸러낸다."""
    context = unicodedata.normalize("NFKC", context).casefold()
    answer = unicodedata.normalize("NFKC", answer).casefold()

    numeric = measures(answer) - measures(context)
    unrelated = set()
    supported = set()
    for models in ((_PAX,), (_BED_SERIES, _SMASTAD_SKU), (_RAIL_SERIES,)):
        requested = any(_names_product(m, context) for m in models)
        if not requested and any(m.search(answer) for m in models):
            return True
        if numeric:
            for card in cards:
                if any(m.search(card.title.casefold()) for m in models):
                    (supported if requested else unrelated).update(measures(card.text))
    return bool(numeric & (unrelated - supported))


def purchase_topics(question: str) -> list[str]:
    """Identify physical purchase checks independently of quote and seller policy intent."""
    text = unicodedata.normalize("NFKC", question).casefold()
    topics = []
    if _FURNITURE_ITEM.search(text) and (
        "반입" in text or (_ACCESS_POINT.search(text) and _ACCESS_QUESTION.search(text))
    ):
        topics.append("대형 가구 반입")
    if _PAX_HEIGHT.search(text) and (_PAX.search(text) or "옷장" in text):
        topics.append("PAX 천장고" if _names_product(_PAX, text) else "옷장")
    if _BED_INSTALLATION.search(text):
        if _names_product(_SMASTAD_SKU, text) or (
            not _IKEA_SKU.search(text) and _names_product(_SMASTAD, text)
        ):
            topics.append("SMÅSTAD 로프트침대 설치")
        elif _LOFT_BED.search(text):
            topics.append("벙커침대")
    return topics


def physical_evidence(
    retriever: ConsultationRetriever, question: str, topics: list[str]
) -> list[Evidence]:
    return [
        card
        for topic in topics
        for card in retriever.search(f"{topic} {question}", topics=(topic,), limit=1)
    ]


def _expanded_topics(question: str) -> list[str]:
    lowered = question.casefold()
    return [
        topic
        for topic, triggers in _EXPANDED_TOPIC_TRIGGERS
        if any(trigger in lowered for trigger in triggers)
    ]


def _topics(state: Requirements, question: str, checking: bool) -> list[str]:
    if state.divider_topic and not checking:
        return [state.divider_topic]
    if (
        state.intent == "zone"
        and not checking
        and state.room_mm is None
        and not any(
            term in question
            for term in ("방문", "창문", "서랍", "통로", "의자", "배치", "실측", "치수")
        )
    ):
        return ["구역 구분"]
    topics = ["침대 책상 배치"]
    if not checking and state.room_mm is None:
        topics.append("방 실측")
    if state.intent != "privacy":
        topics.append("구역 구분")
    if state.intent != "zone":
        if state.ceiling_drilling is False:
            topics.insert(0, "독립형 스크린")
        else:
            topics.append("커튼 공간 분리")
            if state.intent == "privacy":
                topics.append("독립형 스크린")
        if any(term in question for term in ("파티션 책상", "가림판", "책상 부착")):
            topics.append("파티션 책상")
    if (
        checking
        or (state.room_mm and state.bed_mm and state.desk_mm)
        or any(term in question for term in ("방문", "창문", "서랍", "붙박이장"))
    ):
        topics.append("방문 개폐")
    return topics


def _plan_matches(state: Requirements, plan: LayoutPlan) -> bool:
    if state.room_mm is not None and state.room_mm != plan.room_mm:
        return False
    for dimensions, furniture in ((state.bed_mm, plan.bed), (state.desk_mm, plan.desk)):
        if dimensions is not None and sorted(dimensions) != sorted(
            (furniture.width, furniture.depth)
        ):
            return False
    if state.chair_mm is not None:
        desk, chair = plan.desk, plan.chair_space
        along_depth = chair.y + chair.depth == desk.y or desk.y + desk.depth == chair.y
        if state.chair_mm != (chair.depth if along_depth else chair.width):
            return False
    if state.divider_mm is None:
        return True
    if plan.divider is None:
        return False
    along_room_width = plan.passage.width <= plan.passage.depth
    return state.divider_mm == (plan.divider.width if along_room_width else plan.divider.depth)


def _cross_section(state: Requirements) -> str:
    if (
        state.room_mm is None
        or state.bed_mm is None
        or state.desk_mm is None
        or state.chair_mm is None
    ):
        return ""
    room, bed, desk, chair = state.room_mm[0], state.bed_mm[0], state.desk_mm[1], state.chair_mm
    divider = state.divider_mm or 0
    remaining = room - bed - desk - chair - divider
    terms = f"방 폭 {room:,} − 침대 폭 {bed:,} − 책상 깊이 {desk:,} − 의자 공간 {chair:,}"
    if divider:
        terms += f" − 파티션 받침 {divider:,}"
    if remaining < 0:
        result = f"{abs(remaining):,}mm가 부족해요."
    else:
        result = f"{remaining:,}mm가 남아요."
        if state.passage_mm is not None and remaining < state.passage_mm:
            result += f" 희망 통로 폭 {state.passage_mm:,}mm보다 좁아요."
    return f"가구를 맞은편 벽에 두고 모두 마주 보는 구간이라고 가정하면 {terms} 기준으로 {result}"


def _questions(state: Requirements) -> str:
    questions = []
    if state.intent is None:
        questions.append(
            "책상에서 침대를 가리고 싶으세요, 아니면 공부하는 구역만 구분하고 싶으세요?"
        )
    if state.room_mm is None:
        questions.append("방 안쪽 가로×세로를 알려주세요. 예를 들어 '방 320×400cm'처럼 적어주세요.")
    elif state.bed_mm is None or state.desk_mm is None:
        missing = [
            label
            for label, value in (
                ("침대 프레임 가로×길이", state.bed_mm),
                ("책상 가로×깊이", state.desk_mm),
            )
            if value is None
        ]
        questions.append(
            f"{'와 '.join(missing)}를 알려주세요. 프레임과 책상의 바깥 치수로 재면 돼요."
        )
    elif state.chair_mm is None:
        questions.append("책상 앞에서 의자를 뺐을 때 필요한 깊이를 알려주세요.")
    else:
        questions.append(
            "전체 배치를 확인할 수 있도록 방문·창문·서랍의 열림 범위가 표시된 평면을 알려주세요."
        )
    return " ".join(questions)


def consult(
    question: str,
    *,
    retriever: ConsultationRetriever,
    state: Requirements | None = None,
    plan: LayoutPlan | None = None,
) -> Reply:
    """Offline evaluation baseline for historical retrieval benchmarks."""
    current = state or Requirements()
    question = question.strip()
    if not 1 <= len(question) <= 2000:
        raise ValueError("상담 질문을 1~2,000자로 입력해 주세요.")
    checking_plan = plan is not None and ("도면" in question or "배치" in question)
    if not checking_plan and (topics := purchase_topics(question)):
        evidence = tuple(physical_evidence(retriever, question, topics))
        if not evidence:
            return Reply(
                current,
                "이 조건을 확인할 자료가 부족해요. 상품 모델이나 제품 링크와 실측값을 알려주세요.",
                status="insufficient",
            )
        return Reply(
            update_requirements(current, question),
            "\n\n".join(
                f"[{number}] {card.title}\n{card.text}" for number, card in enumerate(evidence, 1)
            ),
            evidence,
        )
    if (
        not checking_plan
        and isinstance(retriever, ConsultationRetriever)
        and (official := retriever.search_official(question))
    ):
        sections = []
        for number, card in enumerate(official, 1):
            source = card.sources[0]
            attribution = " · ".join(
                value
                for value in (source["publisher"], source["title"], source["edition"])
                if value
            )
            sections.append(
                f"[{number}] {card.title}\n{card.text}\n"
                f"출처 {attribution}\n이용 조건 {source['license']}"
            )
        return Reply(current, "\n\n".join(sections), tuple(official))
    product_cards = (
        retriever.product_cards("접착식 커튼 레일")
        if discusses_adhesive_rail(question, current)
        else []
    )
    manufacturer = named_manufacturer(question, (card.manufacturer_names for card in product_cards))
    if not checking_plan and not is_bedroom_request(question, current, manufacturer):
        return Reply(
            current,
            "작은방의 침대·책상 배치와 공간 분리를 도와드릴 수 있어요. 어떤 배치를 원하시나요?",
            status="out_of_scope",
        )

    if has_ambiguous_dimensions(question, current):
        return Reply(current, "새로 알려주신 치수가 방, 침대, 책상 중 어느 것인지 알려주세요.")
    current = update_requirements(current, question, manufacturer)
    if current.divider_topic == "접착식 커튼 레일":
        sources = tuple(
            card
            for card in product_cards
            if card.manufacturer_names[0] == current.rail_manufacturer
        )
        if not sources:
            return Reply(
                current,
                "이 레일을 설치할 수 있는지 확인할 제품 근거가 부족해요. "
                "제조사와 모델명, 붙일 면의 재질, 커튼 무게를 알려주세요. "
                "해당 모델의 설치 설명서에서 허용 부착면과 하중을 대조해야 해요.",
                status="insufficient",
            )
        details = [
            f"[{number}] {card.title}\n{card.text}" for number, card in enumerate(sources, 1)
        ]
        details.append(
            "사용할 레일의 정확한 모델명, 부착면과 커튼 무게를 해당 모델의 조건에 대조해 주세요."
        )
        return Reply(current, "\n\n".join(details), sources)
    used: dict[str, Evidence] = {}
    expanded = _expanded_topics(question)
    for topic in expanded:
        for card in retriever.search(f"{topic} {question}", topics=(topic,), limit=1):
            used.setdefault(card.key, card)
    for topic in _topics(current, question, checking=plan is not None):
        for card in retriever.search(f"{topic} {question}", topics=(topic,), limit=1):
            used.setdefault(card.key, card)

    cards = list(used.values())
    evidence = tuple(cards)
    sections: list[str] = []
    result = None
    if plan is not None and not _plan_matches(current, plan):
        sections.append(
            "지금 알려주신 치수와 배치 도면의 값이 달라요. 수정한 도면으로 다시 확인할 수 있어요."
        )
        status = "clarification"
    elif plan is not None:
        result = check_layout(plan, min_passage_mm=current.passage_mm)
        divider_needed = current.intent == "privacy" and plan.divider is None
        if result.status == "passed":
            subject = "침대와 책상 기본 배치" if divider_needed else "입력하신 배치"
            sections.append(
                f"{subject}가 입력된 영역의 충돌 검사를 통과했어요. 지정한 통로 폭은 {result.passage_mm:,}mm예요."
            )
        else:
            sections.append("제공하신 배치에서 조정할 곳이 있어요. " + " ".join(result.reasons))
        if any(zone.overlaps(plan.passage) for zone in plan.keep_clear):
            sections.append(
                "도면의 개폐 영역이 통로와 겹쳐요. 문이나 서랍을 열었을 때도 "
                "지나갈 수 있는 폭이 남는지 확인해 주세요."
            )
        if divider_needed:
            sections.append(
                "침대 가림막의 위치와 외곽 치수가 들어오면 가림막을 추가한 배치도 확인할 수 있어요."
            )
        status = "clarification" if divider_needed else "checked"
    else:
        if estimate := _cross_section(current):
            sections.append(estimate)
        status = "clarification"

    if evidence:
        sections.extend(
            f"[{number}] {card.title}\n{card.text}" for number, card in enumerate(evidence, start=1)
        )
    else:
        sections.append("이 질문을 뒷받침하는 가구 상담 문서를 찾지 못했어요.")
    if plan is None:
        if current.divider_topic == "파티션 책상":
            sections.append(
                "앉은 자리에서 가릴 방향을 기준으로 제품 가림판의 위치·높이·폭을 확인해 주세요."
            )
        elif current.divider_topic == "독립형 스크린":
            sections.append(
                "앉은 눈높이에서 가릴 범위와 받침의 돌출 폭을 재고, 의자를 뺐을 때의 통로도 확인해 주세요."
            )
        else:
            sections.append(_questions(current))
    if not evidence and result is None:
        status = "insufficient"
    return Reply(current, "\n\n".join(sections), evidence, result, status)
