"""Keep customer constraints separate from model actions and catalog facts."""

import re

from . import quote_answers
from .catalog import LABELS
from .flow import ClarificationNeeded

# A snapshot can omit older conditions outside the model's conversation window.
_AMOUNTS = {"budget_krw": "total", "gpu_krw": "gpu"}


_WITHDRAWAL = re.compile(r"취소|철회|해제|없애|풀어|상관\s*없|무관|빼\s*줘|말고|대신")
_TERMS = {
    "keep": r"재사용|보유|유지",
    "exclude": r"제외|배제",
    "prefer": r"선호",
    "uses": r"용도|사용\s*목적",
    "items": r"교체\s*대상",
    "resolution": r"해상도",
    "fps": r"프레임|fps",
    "hz": r"주사율|hz",
    "scope": r"모니터\s*포함|예산\s*범위",
}
_TRAITS = (r"소음|조용|정숙", r"색|화이트|블랙|컬러", r"브랜드|제조사")


def _withdrawals(field, previous, clause):
    if re.fullmatch(r"\s*(?:기존\s*)?(?:모든\s*조건|조건[을은]?\s*(?:전부|모두|다))\s*", clause):
        return set(previous)
    # 특정 부품이나 선호를 지칭한 경우 필드 전체보다 우선한다.
    named = {
        value
        for value in previous
        if isinstance(value, str) and value.casefold() in clause.casefold()
    }
    if not named and field in {"prefer", "exclude"}:
        named = {
            value
            for value in previous
            if any(re.search(t, clause) and re.search(t, value) for t in _TRAITS)
        }
    if not named and re.search(_TERMS[field], clause, re.I):
        return set(previous)
    return named


def _apply_change(state, values, question):
    # 철회 동사 앞 절의 대상만 지운다. 같은 항목의 다른 선호도 보존한다.
    clauses = []
    for part in re.split(r"[,，.。!?\n]|그리고|지만|유지하고|그대로(?:고|두고)", question):
        if match := _WITHDRAWAL.search(part):
            clauses.append(part[: match.start()])
    for field in _TERMS.keys() & state.keys():
        old = state[field]
        previous = old if isinstance(old, list) else [old]
        withdrawn = set().union(*(_withdrawals(field, previous, c) for c in clauses))
        kept = [v for v in previous if v not in withdrawn]
        if field in values and isinstance(old, list):
            removed = {v.casefold() for v in withdrawn}
            values[field] = [v for v in values[field] if v.casefold() not in removed]
            if not values[field]:
                values.pop(field)
        if not kept:
            state.pop(field)
        elif isinstance(old, list):
            if (
                field in values
                and field in {"prefer", "exclude", "keep", "uses"}
                and not any(
                    re.search(re.escape(v) + r"\s*만", question, re.I) for v in values[field]
                )
            ):
                values[field] = list(dict.fromkeys([*kept, *values[field]]))
            state[field] = kept


def update(previous, hint, question):
    plan = hint.plan if hint else None
    if (
        not plan
        or plan.intent not in {"build", "upgrade", "change", "recommend"}
        or quote_answers.hypothetical(question, include_negative=plan.intent != "change")
    ):
        return previous
    values = plan.model_dump(include=set(_TERMS), exclude_none=True)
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
    if plan.intent == "change":
        _apply_change(state, values, question)
    for field, other in (("prefer", "exclude"), ("exclude", "prefer")):
        if field in values and other in state:
            opposite = {v.casefold() for v in values[field]}
            remaining = [v for v in state[other] if v.casefold() not in opposite]
            if remaining:
                state[other] = remaining
            else:
                state.pop(other)
    state.update(values)
    for field, role in _AMOUNTS.items():
        amount = getattr(plan, field)
        if amount and quote_answers.confirmed_amount(question, role, amount):
            state[field] = amount
    return state


_CPU_REQUEST = re.compile(
    r"(인텔|intel|amd|에이엠디)\s*(?:cpu|씨피유)?\s*(?:만|을|를|으?로(?:만)?|걸로)?\s*"
    r"(?:쓰고\s*싶|하고\s*싶|사용|원해|부탁|바꿔|변경해|바꾸고\s*싶|구성해|해\s*줘|쓸래|필수|$)",
    re.I,
)


def cpu_brand(text):
    """Only a direct request for a CPU changes the brand, never a comparison or GPU question."""
    if re.search(r"비교|어때|어떨|인가요|할까|다면|라면|바꾸면|하지\s*마|싶지\s*않|[?？]", text):
        return None
    match = _CPU_REQUEST.search(text)
    if not match or (
        re.search(r"그래픽\s*카드|gpu|라데온|아크", text, re.I)
        and not re.search(r"cpu|씨피유", text, re.I)
    ):
        return None
    return "Intel" if match[1].casefold() in ("인텔", "intel") else "AMD"


_INTEGRATED = re.compile(
    r"내장\s*그래픽(?:\s*카드)?(?:만(?:\s*사용)?|으로만|으로\s*(?:사용|구성))|외장\s*(?:그래픽(?:\s*카드)?|GPU)\s*없이",
    re.I,
)


def build_options(survey):
    """Separate constraints enforced by the catalog from free-form model requirements."""
    note = survey.get("problemNote", "")
    if survey["mode"] != "new":
        return None, False, note
    brand = survey.get("_conditions", {}).get("cpu_brand") or cpu_brand(note)
    integrated = bool(_INTEGRATED.search(note)) and not re.search(
        r"내장\s*그래픽.{0,10}(?:싫|말고|않|하지\s*마|하지\s*말|[?？])", note
    )
    remaining = _INTEGRATED.sub("", note) if integrated else note
    if brand:
        remaining = _CPU_REQUEST.sub("", remaining)
    # 이미 설문에 반영된 일반 요청만 정리한다. 게임명·추가 예산 등은 원문을 보존한다.
    if brand or integrated:
        rest = re.sub(
            r"[\s.!,]|그리고|난|나는|저는|전|알맞게|추천해\s*줘|맞춰\s*줘|조립|컴퓨터|본체|pc|새|어(?:요)?$",
            "",
            remaining,
            flags=re.I,
        )
        if "gaming" in survey["purposes"]:
            rest = re.sub(r"(?:고성능|고사양)?(?:게임|게음|게이밍)(?:용|을하고싶어?)?", "", rest)
        if "other" in survey["purposes"]:
            rest = rest.replace("사무용", "")
        if survey["budget"] % 10000 == 0:
            rest = re.sub(
                rf"(?:예산은?)?{survey['budget'] // 10000}만원(?:정도)?(?:있는데)?",
                "",
                rest,
                count=1,
            )
        if not rest:
            remaining = ""
    return brand, integrated, remaining.strip()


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
