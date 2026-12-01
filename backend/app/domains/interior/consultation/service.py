"""Combine room requirements, cited consultation cards, and measured layout checks."""

from dataclasses import dataclass
from typing import Literal

from .layout import LayoutCheck, LayoutPlan, check_layout
from .requirements import (
    Requirements,
    has_ambiguous_dimensions,
    is_bedroom_request,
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


def _topics(state: Requirements, question: str, checking: bool) -> list[str]:
    topics = ["침대 책상 배치"]
    if not checking and state.room_mm is None:
        topics.append("방 실측")
    if state.intent != "privacy":
        topics.append("구역 구분")
    if state.intent != "zone":
        topics.append("독립형 스크린" if state.ceiling_drilling is False else "커튼 공간 분리")
        if state.intent == "privacy" and state.ceiling_drilling is not False:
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
    current = state or Requirements()
    question = question.strip()
    if not 1 <= len(question) <= 2000:
        raise ValueError("상담 질문을 1~2,000자로 입력해 주세요.")
    checking_plan = plan is not None and ("도면" in question or "배치" in question)
    if not checking_plan and not is_bedroom_request(question, current):
        return Reply(
            current,
            "작은방의 침대·책상 배치와 공간 분리를 도와드릴 수 있어요. 어떤 배치를 원하시나요?",
            status="out_of_scope",
        )

    if has_ambiguous_dimensions(question, current):
        return Reply(current, "새로 알려주신 치수가 방, 침대, 책상 중 어느 것인지 알려주세요.")
    current = update_requirements(current, question)
    used: dict[str, Evidence] = {}
    for topic in _topics(current, question, checking=plan is not None):
        for card in retriever.search(f"{topic} {question}", topics=(topic,), limit=1):
            used.setdefault(card.key, card)

    evidence = tuple(used.values())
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
        sections.append(_questions(current))
    if not evidence and result is None:
        status = "insufficient"
    return Reply(current, "\n\n".join(sections), evidence, result, status)
