"""Keep customer constraints separate from model actions and catalog facts."""

import re

from . import quote_answers
from .catalog import LABELS
from .flow import ClarificationNeeded

# The training target is a snapshot of the user's active conditions after a correction.
_FIELDS = {"uses", "prefer", "exclude", "keep", "items", "resolution", "fps", "hz", "scope"}
_AMOUNTS = {"budget_krw": "total", "gpu_krw": "gpu"}


def update(previous, hint, question):
    plan = hint.plan if hint else None
    if (
        not plan
        or plan.intent not in {"build", "upgrade", "change", "recommend"}
        or quote_answers.hypothetical(question, include_negative=plan.intent != "change")
    ):
        return previous
    values = plan.model_dump(include=_FIELDS, exclude_none=True)
    state = dict(previous)
    withdrawn = {
        field
        for field, role in _AMOUNTS.items()
        if plan.intent == "change"
        and not getattr(plan, field)
        and quote_answers.withdrawn_amount(question, role)
    }
    for field in withdrawn:
        state.pop(field, None)
    # 짧은 이력에서 사라진 조건과 고객이 철회한 조건을 구분한다.
    carries_amount = bool(plan.budget_krw or plan.gpu_krw)
    reset = not withdrawn and (not carries_amount or quote_answers.withdraws_condition(question))
    if plan.intent == "change" and (values or reset):
        for field in _FIELDS:
            state.pop(field, None)
    state.update(values)
    for field, role in _AMOUNTS.items():
        amount = getattr(plan, field)
        if amount and quote_answers.confirmed_amount(question, role, amount):
            state[field] = amount
    return state


def matches(row, terms):
    if not terms:
        return False
    specs = row["specs"]
    fields = (
        row.get("name"),
        row.get("brand"),
        row.get("model_number"),
        specs.get("chipset"),
        specs.get("color"),
    )
    return any(
        re.search(r"(?<![a-z0-9])" + re.escape(term.strip()) + r"(?![a-z0-9])", field, re.I)
        for term in terms
        for field in fields
        if isinstance(field, str)
    )


def retained(conditions, owned):
    """Only an exact catalog identity can become an owned component."""
    kept = set()
    for term in conditions.get("keep", []):
        candidates = []
        for role, row in owned.items():
            labels = {role, LABELS[role], row["name"], row.get("model_number")}
            if role == "storage":
                labels.add(row["specs"].get("type"))
            if term.casefold() in {s.casefold() for s in labels if isinstance(s, str)}:
                candidates.append(role)
        if len(candidates) != 1:
            raise ClarificationNeeded(
                "재사용할 부품은 부품 교체 설문에서 정확한 보유 상품을 선택해 주세요."
            )
        kept.update(candidates)
    return kept


def check_survey(state, survey):
    if state.get("scope") == "with_monitor":
        raise ClarificationNeeded("모니터 예산을 제외하고 본체에 사용할 금액을 알려 주세요.")
    if state.get("budget_krw", survey["budget"]) != survey["budget"]:
        raise ClarificationNeeded(
            "대화와 설문의 예산이 달라요. 확정할 본체 예산을 설문에서 확인해 주세요."
        )
    if state.get("resolution", survey["resolution"]).lower() != survey["resolution"].lower():
        raise ClarificationNeeded("대화에서 요청한 해상도와 설문 설정을 확인해 주세요.")
    if (
        "gaming" in survey["purposes"]
        and "fps" in state
        and str(state["fps"]) != survey["frameRate"]
    ):
        raise ClarificationNeeded("대화에서 요청한 목표 프레임과 설문 설정을 확인해 주세요.")
