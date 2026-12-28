"""Identify quote totals and prepare server-calculated facts for the consultation model."""

import re
from decimal import Decimal

from app.voice.normalize import parse_sino

from .catalog import LABELS

_GPU = re.compile(r"gpu|그래픽\s*카드|글카", re.I)
_TOTAL = re.compile(r"(?:총|전체|본체)\s*예산|예산\s*전체|총액|합계")
_TARGET = re.compile(
    rf"(?P<gpu>{_GPU.pattern})|(?P<total>{_TOTAL.pattern})|"
    r"(?P<cpu>cpu|프로세서)|메인보드|(?<!프로그)램|메모리|ssd|파워|케이스|쿨러|모니터|저장장치",
    re.I,
)
_MONEY = re.compile(
    r"(?<![\d.,\-−])(?P<negative>[\-−]\s*)?(?:"
    r"(?<![가-힣])(?P<spoken>[일이삼사오육칠팔구십백천]{1,12}만(?:\s*[일이삼사오육칠팔구]?천)?)\s*원"
    r"|(?P<number>\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?P<unit>만(?:\s*(?P<tail>\d+)\s*(?P<thousand>천)?\s*원|\s*원?)|천\s*원|원))"
)
_WITHDRAW = re.compile(r"취소|철회|미정|해제|없애|풀어|정하지")
_HOLD = re.compile(r"확정\s*(?:전|아니|하지|안)|지\s*(?:마|말|않)")
_NEGATIVE = re.compile(rf"{_HOLD.pattern}|말고")
_ASSUMPTION = re.compile(
    r"가정(?!용)|만약|비교|(?:한|된|쓴|간|올린|잡는|바꾼|늘린|줄인)다면|"
    r"(?:쓰|잡|하|되|올리|내리|바꾸|늘리|줄이|맞추|가)으?면(?!서)|"
    r"한다고\s*치면|(?:만|원)이면|어떨|어때|한다고\s*하면"
)
_RECALL = re.compile(r"원래|처음|기존|확정한|정했던|얼마였|기억")
_GPU_ALLOWANCE = re.compile(
    rf"(?:{_GPU.pattern})(?:에|는|은|만|에는|으로)?\s*(?:예산|한도|배정액)?[은는이가을를]?\s*(?:최대|약|한)?\s*{_MONEY.pattern}",
    re.I,
)


def hypothetical(text: str, *, include_negative=True) -> bool:
    # "A 말고 B"는 교체할 수 있지만, 변경 보류는 의도 모델의 분류와 무관하게 유지한다.
    negative = _NEGATIVE if include_negative else _HOLD
    return bool(_ASSUMPTION.search(text) or negative.search(text))


def _amounts(text, implicit_gpu=False, *, implicit_total=False, include_cpu=False):
    # Bind each amount to its own part, even in "총예산 150만, GPU 50만, CPU 30만".
    start = 0
    for match in _MONEY.finditer(text):
        targets = list(_TARGET.finditer(text, start, match.start()))
        target = (
            targets[-1].lastgroup
            if targets
            else (
                "gpu"
                if implicit_gpu and not start
                else "total"
                if implicit_total and not start
                else None
            )
        )
        if (
            include_cpu
            and not targets
            and re.search(r"(?:예산|본체\s*한도)[은는이가]?\s*$", text[start : match.start()])
        ):
            target = "total"
        start = match.end()
        if match["negative"] or (target == "cpu" and not include_cpu):
            continue
        if spoken := match["spoken"]:
            digits = "".join(spoken.split())
            parsed = parse_sino(digits, 0)
            if not parsed or parsed[1] != len(digits):
                continue
            amount = parsed[0]
        else:
            number, unit, tail = match["number"], match["unit"], match["tail"]
            if tail and (len(tail) > (1 if match["thousand"] else 4) or "." in number):
                continue
            amount = Decimal(number.replace(",", "")) * (
                10_000 if "만" in unit else 1000 if "천" in unit else 1
            ) + int(tail or 0) * (1000 if match["thousand"] else 1)
        if target and 0 < amount <= 1_000_000_000 and amount == int(amount):
            yield target, int(amount)


def redesign_budget(text):
    """Only a single, explicit tower amount can start an unambiguous budget revision."""
    if "예산" not in text or not re.search(
        r"재설계|재견적|다시\s*(?:설계|견적|짜|구성)|(?:설계|견적|구성)[을를]?\s*다시", text
    ):
        return None
    if re.search(r"추가|할인|더\s*(?:올|늘|줄)|모니터|말아|하지\s*마", text) or any(
        m.lastgroup != "total" for m in _TARGET.finditer(text)
    ):
        return None
    amounts = list(_amounts(text, implicit_total=True))
    if len(amounts) == 1 and confirmed_amount(text, "total", amounts[0][1]):
        return amounts[0][1]
    return None


def conflicting_budget(text, state):
    """Check explicit budget statements, excluding component prices and hypothetical scenarios."""
    for clause in re.split(r"[!?。\n]|(?<!\d)\.|,\s+|(?:하지만|반면)", text):
        if not re.search(r"예산|한도|배정액", clause):
            continue
        if _ASSUMPTION.search(clause) and not re.search(r"변경했|확정했|반영했", clause):
            continue
        if re.search(r"판매가|잔액|남은\s*예산|초과|절약|추가\s*비용|가격", clause):
            continue
        for role, value in _amounts(clause, implicit_total=True):
            field = "gpu_krw" if role == "gpu" else "budget_krw"
            if value != state.get(field) and (
                field in state or re.search(r"확정|변경했|반영했|설정했", clause)
            ):
                return True
    return False


def asks_total_budget(question):
    # 이전 값을 제외하고 현재 값을 묻는 문장은 변경 보류가 아니다.
    question = re.sub(
        r"(?:처음|원래|이전)(?:\s*예산)?\s*말고\s*(?=바뀐|바꾼|현재|지금|변경한|수정한)",
        "",
        question,
    )
    return (
        "예산" in question
        and not _GPU.search(question)
        and not _MONEY.search(question)
        and not hypothetical(question)
        and not asks_for_progress(question)
    )


def withdraws_condition(text):
    return bool(_WITHDRAW.search(text) and not _NEGATIVE.search(text))


def withdrawn_amount(text, field):
    # Omission alone is not evidence of a withdrawal in a bounded conversation history.
    for clause in re.split(r"[,，.\n]|(?:그리고|대신)", text):
        if not withdraws_condition(clause):
            continue
        if (
            field == "gpu"
            and _GPU.search(clause)
            and re.search(r"예산|배정|한도|상한|금액", clause)
        ):
            return True
        if field == "total" and _TOTAL.search(clause):
            return True
    return False


def confirmed_amount(text, field, amount):
    """A predicted amount needs a matching, unambiguous customer utterance."""
    if (
        hypothetical(text)
        or _RECALL.search(text)
        or re.search(r"[?？]|시세|판매가|가격|구매했|얼마짜리", text)
    ):
        return False
    return {n for role, n in _amounts(text, implicit_total=True) if role == field} == {amount}


def gpu_amounts(question, awaiting):
    if not _GPU.search(question) and (not awaiting or _TOTAL.search(question)):
        return None
    values = {value for target, value in _amounts(question, awaiting) if target == "gpu"}
    digits = question.strip().replace(",", "")
    if awaiting and digits.isdecimal() and len(digits) <= 10:
        values.add(int(digits))
    return values


def budget_question(question, total, history, *, has_selection):
    """새 부품 배정액은 전체 예산에서 빼고, 기존 견적의 교체는 차액만 반영한다."""
    text = "".join(question.split())
    balance = re.search(
        r"다른부품|나머[지진]|남[아는았나을지죠게거]|잔액|차액|초과|부족|모자라", text
    )
    if not balance and not re.search(r"얼마|한도|최대", text):
        return None
    if _NEGATIVE.search(text) or re.search(
        r"추천|골라|후보|비교|확정|취소|재설계|할인|배송|결제|구매했|추가|시세|성능|"
        r"더(?:쓰|쓴|주|들|올|배정)|(?:교체해|바꿔|올려|변경해)(?:줘|주세요)|"
        r"(?:원|만)[이가]?남았|나눠|할부|[~～]|\d+개",
        text,
    ):
        return None
    roles = [m.lastgroup for m in _TARGET.finditer(question) if m.lastgroup != "total"]
    if not roles or None in roles or len(roles) != len(set(roles)):
        return None
    money = list(_MONEY.finditer(question))
    bound = question
    # "GPU와 CPU에 각각 A, B"의 순서를 살리고, 금액이 더 있거나 대안이면 추정하지 않는다.
    if "각각" in text and len(roles) == 2 and len(money) in (2, 3):
        start = question.index("각각")
        left, right = money[-2:]
        before = [m.lastgroup for m in _TARGET.finditer(question[:start]) if m.lastgroup != "total"]
        if (
            before == roles
            and start < left.start()
            and re.fullmatch(r"[\s,와과랑및]+", question[left.end() : right.start()])
        ):
            bound = question[:start] + roles[0] + left[0] + ", " + roles[1] + right[0]
    amounts = list(_amounts(bound, implicit_total=True, include_cpu=True))
    values = dict(amounts)
    if len(money) != len(amounts) or len(values) != len(amounts):
        return None
    change = re.search(r"교체|바꾸|바꿔|상향|업그레이드", text)
    alternatives = re.search(r"또는|혹은|(?:GPU|CPU|카드|프로세서)(?:나|든)", text, re.I)
    if change and has_selection:
        if "total" in values:
            return None
        if len(roles) > 1 and not (alternatives or re.search(r"각각|따로", text)):
            return None
        if not values and not re.search(r"한도|최대|얼마까지", text):
            return None
        if values and (len(roles) != 1 or set(values) != set(roles)):
            return None
        return {role: values.get(role) for role in roles}
    explicit = values.pop("total", None)
    if not balance or set(values) != set(roles):
        return None
    if alternatives or (change and not ("예산" in text and hypothetical(question))):
        return None
    if has_selection and not re.search(r"다른부품|나머지부품", text):
        return None
    if explicit:
        index = next(i for i, (target, _) in enumerate(amounts) if target == "total")
        prefix = question[: money[index].start()]
        if not re.search(r"총|본체|예산|전체", prefix) or re.search(r"남은|잔여|잔액", prefix):
            return None
    total = explicit or total or budget_plan(question, history, None).get("total_krw")
    if not total:
        return "나머지 부품 예산을 계산하려면 본체 전체 예산을 알려 주세요."
    allocation = ", ".join(
        f"{'그래픽카드' if k == 'gpu' else 'CPU'}에 {v:,}원" for k, v in values.items()
    )
    gap = total - sum(values.values())
    return f"본체 예산 {total:,}원에서 {allocation}을 배정하면 " + (
        f"다른 부품에 쓸 수 있는 금액은 {gap:,}원입니다."
        if gap >= 0
        else f"예산을 {-gap:,}원 초과해요."
    )


def replacement_answer(request, items, budget, gpu_limit):
    prices = {i["category"]: i["unit_price"] for i in items if i["category"] in request}
    gap = budget - sum(i["unit_price"] * i["quantity"] for i in items)
    lines = []
    for role, new in request.items():
        label = LABELS[role]
        if role not in prices:
            lines.append(f"견적에 교체할 {label} 구매 금액이 없어요.")
            continue
        old = prices[role]
        limit = old + gap
        if role == "gpu" and gpu_limit:
            limit = min(limit, gpu_limit)
        if new is None:
            lines.append(
                f"{label} 교체 한도는 {limit:,}원입니다."
                if limit >= 0
                else f"{label}을 빼도 예산이 {-limit:,}원 부족해요."
            )
            continue
        delta = new - old
        left = gap - delta
        lines.append(
            f"기존 {label} {old:,}원 대신 {new:,}원 제품을 고르면 "
            + (f"{delta:,}원이 추가돼요. " if delta >= 0 else f"{-delta:,}원이 절약돼요. ")
            + f"교체 후 합계는 {budget - left:,}원이고 "
            + (f"{left:,}원이 남아요." if left >= 0 else f"{-left:,}원이 부족해요.")
        )
        if role == "gpu" and gpu_limit and new > gpu_limit:
            lines.append(f"그래픽카드 한도 {gpu_limit:,}원을 넘어가요.")
    return ("한 부품씩 따로 교체할 때 기준이에요. " if len(request) > 1 else "") + " ".join(lines)


def budget_plan(question, history, total, *, note=""):
    """Reconstruct spoken allowances from user turns, never from generated prices."""
    confirmed = scenario = first = None
    follow_up = False
    survey_total = total
    turns = [m.get("content", m.get("text", "")) for m in history if m.get("role") == "user"]
    # The first survey can go straight to /plan without a chat turn. Newer chat changes win.
    initial = [line for line in note.splitlines() if _GPU_ALLOWANCE.search(line)]
    turns = [*initial, *turns, question]
    for index, text in enumerate(turns):
        scenario_turn = bool(_ASSUMPTION.search(text))
        implicit = follow_up and (scenario_turn or bool(re.search(r"확정|변경|바꿔", text)))
        amounts = list(_amounts(text, implicit))
        gpu = [n for part, n in amounts if part == "gpu"]
        follow_up = bool(_GPU.search(text) or gpu)
        if _NEGATIVE.search(text):
            continue
        if scenario_turn:
            scenario = gpu[0] if len(gpu) == 1 else None
            # 같은 질문에 적힌 전체 한도는 이번 가정 계산에만 쓴다.
            totals = [n for part, n in amounts if part == "total"]
            if index == len(turns) - 1 and scenario and len(totals) == 1 and not total:
                total = totals[0]
            continue
        if withdrawn_amount(text, "gpu") and not gpu:
            confirmed = scenario = None
            continue
        if _RECALL.search(text) or re.search(
            r"시세|판매가|가격|샀|구매했|얼마짜리|맞[아나]|가능할까|괜찮", text
        ):
            continue
        for part, amount in amounts:
            if part == "total" and not survey_total:
                total = amount
        if len(gpu) == 1 and re.search(
            r"예산|쓸게|쓰겠|잡아|잡을|확정|배정|바꿔|변경|정할|정했|까지|한도|(?:만|원)(?:으로)?(?:이?요)?[.!]?$",
            text,
        ):
            confirmed, scenario = gpu[0], None
            first = first or confirmed
    plan = {}
    if confirmed is not None:
        plan["confirmed_gpu_krw"] = confirmed
        if first != confirmed:
            plan["initial_gpu_krw"] = first
    if scenario is not None:
        plan["hypothetical_gpu_krw"] = scenario
    if total and (plan or _GPU.search(question) or re.search(r"cpu|프로세서", question, re.I)):
        plan["total_krw"] = total
        current = scenario if hypothetical(question) else confirmed
        if current:
            plan["other_parts_krw"] = total - current
    return plan


def recalled_budget(question, history, total, *, note=""):
    if not (_RECALL.search(question) and _GPU.search(question) and "예산" in question):
        return None
    if (
        _MONEY.search(question)
        or hypothetical(question)
        or not re.search(r"얼마|알려|기억|뭐였", question)
    ):
        return None
    plan = budget_plan(question, history, total, note=note)
    amount = plan.get("confirmed_gpu_krw")
    if "처음" in question:
        amount = plan.get("initial_gpu_krw", amount)
    text = (
        f"확정한 그래픽카드 예산은 {amount:,}원입니다."
        if amount
        else "대화에서 확정한 그래픽카드 예산은 확인되지 않습니다."
    )
    if total := plan.get("total_krw"):
        text += f" 전체 예산은 {total:,}원입니다."
    return text


_PROGRESS = re.compile(
    r"(?:전체|부품|구성|견적|금액|가격|선택|구매)(?:의|한|한부품)?(?:합계|총액|소계)"
    r"|(?:지금까지|여태)(?:선택한|고른|담은)?(?:부품)?(?:은|는|이|가|들|전부|다)*"
    r"(?:총얼마|얼마|총액|소계|합계)"
    r"|(?:선택한부품|고른부품|이구성|이견적|현재견적|전체견적|총금액|견적금액|남은예산|잔여예산|예산잔액)"
    r"(?:은|는|이|가|을|를|으로|까지)?(?:얼마|합계|총액|알려|보여|확인|계산|정리|남|[?!.]*$)"
    r"|(?:예산|금액).{0,5}(?:얼마나?남|얼마나?초과|초과했|남았|넘었)"
    r"|(?:이구성|이견적|선택한부품).{0,8}예산(?:안|내|을넘)"
    r"|^(?:현재|지금)?(?:총얼마|합계|소계|총액|남은예산|견적얼마|얼마남)(?:예요|에요|인가요|야|아요|았어요|죠|나요|줘)?[?!.]*$"
)


def asks_for_progress(question: str) -> bool:
    return bool(_PROGRESS.search("".join(question.split())))


def changed_total(question: str) -> int | None:
    """설문 전 예산만 명시적으로 정정한 발화에 한정한다."""
    text = "".join(question.split())
    if (
        hypothetical(question)
        or re.search(
            r"[?？]|이전|원래|예전|취소|미정|대략|추가|더올|나중|검토|추천|포함|제외|남은|차액|잔액|않|없|말아|아니|고민|계획중",
            text,
        )
        or len(list(_MONEY.finditer(question))) != 1
        or [m.lastgroup for m in _TARGET.finditer(question)] != ["total"]
    ):
        return None
    if not re.search(
        r"(?:총|본체|전체)예산(?:은|을|이|대신)?(?:최종|이제)?[\d,]+(?:만|천)?원(?:으로|로|이)?(?:(?:정정|수정|변경|확정|다시잡|잡|바꿔|해|할)[가-힣]{0,5}|에요|맞아요)[.!]?$",
        text,
    ):
        return None
    return next((n for role, n in _amounts(question) if role == "total"), None)


def selected_price_order(question: str, selected: dict) -> str | None:
    """현재 구매할 CPU와 그래픽카드의 가격 비교만 처리한다."""
    text = "".join(question.lower().split())
    if not {"cpu", "gpu"} <= selected.keys() or re.search(
        r"추천|교체|바꾸|골라|선택해|바꿔|후보|업그레이드|시세|다른|할인|배송|중고|[0-9]|가격대|올려|상향|설계|예산|장바구니|사줘",
        text,
    ):
        return None
    if "성능" in text.replace("성능말고", "") or re.search(
        r"보드|메모리|램|파워|쿨러|ssd|케이스|저장", text
    ):
        return None
    named = bool(_GPU.search(text) and re.search("cpu|프로세서", text))
    if not named and not (
        len(selected) == 2 and re.search("두부품|두제품|둘중|둘만|단가를비교", text)
    ):
        return None
    expensive = bool(re.search("비싼|비싸|가격이높", text))
    cheap = bool(re.search("저렴|더싼|더싸|가격이낮", text))
    if cheap == expensive or not re.search("어느|어떤|뭐|알려|말해|궁금|얼마|쪽|비교|적어", text):
        return None
    return "high" if expensive else "low"


def current_balance_request(question: str) -> bool:
    text = "".join(question.split())
    if _MONEY.search(question) or re.search(
        r"추천|상향|교체|변경|바꾸|바꿔|올려|올리|낮춰|추가|다시짜|설계|선택해|할인|배송|수수료|반품|환불|제외|빼고|빼면|교환|다른부품|가정|만약|구매해|주문해|취소|성능|조정|업그레이드|바뀌|교체|높이|늘리|[0-9]",
        text,
    ):
        return False
    return bool(
        re.search(r"잔액|차액|남(?:은예산|거나|나|아|는지|았)|예산.{0,6}차이", text)
        and re.search(
            r"합계|소계|총액|총얼마|쓴금액|얼마들|다더하면|값의합|담은|고른|선택한|견적", text
        )
    )


def only_progress(question: str) -> bool:
    """견적 조회 한 가지에만 즉답한다. 가정·부품 변경·복합 요청은 상담으로 보낸다."""
    return bool(
        re.fullmatch(
            r"(?:지금까지|지금|현재|이번)?(?:선택한부품|고른부품|이구성|이?견적)?"
            r"(?:(?:견적(?:금액)?|총액|합계|소계|총금액|잔액|남은예산|잔여예산|예산잔액)"
            r"(?:(?:와|과|랑|하고|및)(?:잔액|남은예산|잔여예산|예산잔액))?"
            r"[이가은는을를]?(?:총?얼마(?:야|예요|에요|인가요|죠|인지알려줘)?|알려줘|알려주세요|보여줘)"
            r"|(?:예산[이가은는]?)?얼마나?남(?:았어|았나요|았어요|았지|았죠|았을까|아))"
            r"[?？!.]*",
            "".join(question.split()),
        )
    )


def progress_answer(summary: dict) -> str:
    total, gap = summary["subtotal_krw"], summary["remaining_krw"]
    if not summary["items"]:
        return f"아직 선택한 구매 부품이 없어요. 현재 예산은 {gap:,}원입니다."
    label = "지금까지 선택한 부품의 소계" if summary["missing"] else "현재 견적 합계"
    if gap == 0:
        return f"{label}는 {total:,}원으로 예산에 딱 맞아요."
    difference = f"{gap:,}원이 남아요." if gap > 0 else f"{-gap:,}원이 부족해요."
    return f"{label}는 {total:,}원이에요. {difference}"


def survey_answer(question, total, history, *, note=""):
    """The preview has no selected items or payment record to total."""
    text = "".join(question.split())
    if re.search(
        r"(?:실제|이미).{0,6}(?:(?:주문|결제)(?:까지|가|이|된|했|됐|완료|금액)|구매한금액)", text
    ):
        amount = budget_plan(question, history, total, note=note).get("confirmed_gpu_krw")
        detail = f"그래픽카드에 배정한 {amount:,}원은 예산입니다. " if amount else ""
        return detail + "현재 설문에서는 주문이나 결제가 진행되지 않았습니다."
    if re.search(r"견적(?:의)?(?:총액|합계|금액)|실제(?:총액|합계)", text):
        return (
            f"설문 예산은 {total:,}원입니다. 아직 부품 선택이 끝나지 않아 "
            "실제 견적 총액은 정해지지 않았습니다."
        )
    if (
        "설문" in text
        and re.search(r"(?:본체|총|전체)예산.{0,4}얼마", text)
        and not _GPU.search(text)
        and not hypothetical(question)
    ):
        return f"설문에 입력한 PC 예산은 {total:,}원입니다."
    return None


def progress(budget: int, items: list[dict], missing: list[str]) -> dict:
    subtotal = sum(item["unit_price"] * item["quantity"] for item in items)
    return {
        "items": [
            {
                key: item[key]
                for key in (
                    "part_name_snapshot",
                    "quantity",
                    "unit_price",
                    "price_status",
                    "price_basis",
                )
            }
            for item in items
        ],
        "subtotal_krw": subtotal,
        "remaining_krw": budget - subtotal,
        "missing": [LABELS[role] for role in missing],
    }
