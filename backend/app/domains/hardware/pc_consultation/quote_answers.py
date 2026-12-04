"""Start a PC quote and explain the shop's selected purchase lines in conversation."""

import re

from .catalog import LABELS
from .flow import purpose

_PC = re.compile(r"컴퓨터|데스크[톱탑]|조립|본체|피[시씨]|(?<![a-z])pc(?![a-z])", re.I)
_PART = r"(?:그래픽\s*카드|메인보드|메모리|모니터|케이스|쿨러|파워|부품|(?<![a-z])(?:cpu|gpu|ram|ssd)(?![a-z]))"
_PART_AMOUNT = re.compile(_PART + r"\s*(?:에|은|는|예산[은는이가]?)?\s*$", re.I)
_NEW_DESKTOP = re.compile(
    r"(?:새|신규|조립)\s*(?:피[씨시]|PC|컴퓨터|데스크[톱탑]|본체)(?:\s*한\s*대)?[를을]?\s*"
    r"(?:견적|조립|구성|설계|맞|짜|추천)",
    re.I,
)
_BUILD = re.compile(r"견적|맞추|맞춰|맞출|조립해|구성해|짜\s*주|짜\s*줘|추천|사고\s*싶")
_BUDGET = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:만\s*원?|천\s*원|원)")
_RESOLUTION = re.compile(r"(?<![a-z\d])(?:[fq]hd|4k|1080p|1440p|2160p)(?![a-z\d])", re.I)
_FRAME_RATE = re.compile(r"(?<!\d)(\d{2,3})\s*(?:Hz|헤르츠|fps|프레임)", re.I)
_NON_REQUEST = re.compile(
    r"만약|라면|다면|어떨|비교|차이|보장|(?:지|고)\s*(?:않|싶지\s*않)"
    r"|(?:하|내|짜|맞추|맞춰|받|바꾸)지\s*(?:마|말)|말아\s*줘|안\s*(?:맞추|맞춰|살|사요|하려)"
    r"|견적.{0,5}(?:말고|아니|필요\s*없)|(?:호환|연결|지원)\s*(?:되|돼|해|하나)"
)
_USES = {
    "게임": re.compile(r"게임|게이밍|배그|롤(?:용|을|이랑|하고|이요|이에요|$)"),
    "영상 편집": re.compile(r"영상\s*(?:편집|작업)|프리미어|다빈치"),
    "이미지 편집": re.compile(r"이미지\s*편집|사진\s*(?:편집|보정)|포토샵"),
    "사무": re.compile(r"사무|문서\s*작업"),
}
_INTAKE = "PC 견적을 준비할게요."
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


def survey_reminder(question: str, survey: dict) -> str | None:
    if not re.fullmatch(
        r"(?:.*?설문지?(?:에|에서)\s*(?:이미\s*|다\s*)?(?:적|입력|작성|썼|말했).{0,10}"
        r"(?:잖아(?:요)?|는데요|뒀어요)|(?:제 |내 )?설문(?:지| 내용| 조건)?\s*(?:보여|알려)\s*(?:줘|주세요))[.!? ]*",
        question.strip(),
    ):
        return None
    summary = f"설문에서 {purpose(survey)} 용도로 예산 {survey['budget']:,}원을 확인했어요."
    if "heat" in survey.get("problems", []):
        return summary + " 발열이 심하다고 하셨으니, 우선 무거운 작업을 멈추고 본체를 식혀 주세요."
    return summary + " 이 조건을 기준으로 상담을 이어갈게요."


def intake(question: str, history: list[dict]) -> str | None:
    budgets, part_budgets = [], []
    for amount in _BUDGET.finditer(question):
        if part := _PART_AMOUNT.search(question[: amount.start()]):
            part_budgets.append(f"{part[0].strip()} {amount[0]}")
        elif not re.match(r"\s*[을를]?\s*(?:더|추가|이상|할인)", question[amount.end() :]):
            budgets.append(amount[0])
    resolutions = _RESOLUTION.findall(question)
    rates = _FRAME_RATE.findall(question)
    uses = [use for use, pattern in _USES.items() if pattern.search(question)]
    # Continue only our own intake and only a reply that supplies an intake field.
    previous = (
        history[-1].get("content", "") if history and history[-1].get("role") == "assistant" else ""
    )
    continuing = previous.startswith(_INTAKE) and bool(budgets or uses or resolutions or rates)
    request = _BUILD.search(question) and (
        _PC.search(question) or ("견적" in question and (uses or budgets))
    )
    bare_request = re.fullmatch(
        r"(?:새\s*)?견적(?:을|\s*상담)?\s*(?:맞추|맞춰|짜|시작|받|부탁|내\s*주|내\s*줘)[^?.!]{0,13}[?.!]*",
        question.strip(),
    )
    if (
        re.search(r"노트북|완제품|완본체|업그레이드|기존\s*(?:PC|컴퓨터)", question, re.I)
        or (re.search(_PART, question, re.I) and not _NEW_DESKTOP.search(question))
        or _NON_REQUEST.search(question)
        or not (request or bare_request or continuing)
    ):
        return None
    if continuing:
        # The confirmation line contains supplied uses; questions below it are only suggestions.
        confirmed = previous.split("\n")[0]
        budgets = budgets or _BUDGET.findall(confirmed)
        uses = uses or [use for use in _USES if f"용도 {use}" in confirmed]
        resolutions = resolutions or _RESOLUTION.findall(confirmed)
        rates = rates or _FRAME_RATE.findall(confirmed)
    lines = [_INTAKE]
    if len(budgets) == 1:
        lines[0] += f" 예산 {budgets[0]}."
    if uses:
        lines[0] += " " + ", ".join(f"용도 {use}" for use in uses) + "."
    resolution = resolutions[0].upper() if len(resolutions) == 1 else ""
    rate = f"{rates[0]}Hz" if len(rates) == 1 else ""
    if display := " ".join(filter(None, (resolution, rate))):
        lines[0] += f" 화면 목표 {display}."
    if part_budgets:
        lines.append("말씀하신 부품 조건은 " + ", ".join(part_budgets) + "입니다.")
    if len(budgets) != 1:
        lines.append("본체에 쓸 총예산은 얼마인가요?")
    elif not uses:
        lines.append("게임, 영상 편집, 사무 중 주로 어떤 작업을 하시나요?")
    if len(budgets) == 1 and uses:
        if "게임" in uses and not (rate and resolution):
            lines.append("조건 입력에서 게임 화면의 해상도와 프레임은 기본값으로 두셔도 돼요.")
        else:
            lines.append(
                "조건 입력에서 용도와 세부 목표를 확인하면 판매처의 부품 후보를 비교할 수 있어요."
            )
    return "\n".join(lines)


def progress(budget: int, items: list[dict], missing: list[str]) -> str:
    total = sum(item["unit_price"] * item["quantity"] for item in items)
    balance = budget - total
    lines = [f"현재 선택한 부품 소계는 {total:,}원입니다."]
    if items:
        for item in items:
            name, price, quantity = item["part_name_snapshot"], item["unit_price"], item["quantity"]
            lines.append(f"· {name} {price:,}원" + (f" × {quantity}개" if quantity > 1 else ""))
        if any(item["price_status"] == "test" for item in items):
            lines.append("시험용 카탈로그 가격입니다.")
        if any(item["price_basis"] == "USD_FX_REFERENCE" for item in items):
            lines.append("달러 가격을 원화로 환산한 참고 금액이 포함돼요.")
        if any(item["price_status"] in {"unconfirmed", "unverified"} for item in items):
            lines.append("판매처 확인이 필요한 가격이 포함돼요.")
    lines.append(
        f"총예산 {budget:,}원에서 {balance:,}원 남았어요."
        if balance >= 0
        else f"총예산 {budget:,}원을 {-balance:,}원 초과했어요."
    )
    if missing:
        lines.append(
            "아직 선택할 부품은 " + ", ".join(LABELS[role] for role in missing) + "입니다."
        )
    else:
        lines.append("견적 화면에서 호환성 검사와 최종 금액을 확인할 수 있어요.")
    return "\n".join(lines)
