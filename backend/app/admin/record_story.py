"""처리 이력에서 센터장에게 보낸 기록을 읽기 쉽게 정리한다(코드만, AI 호출 없음).

기록마다 처음 요청이 무엇이었는지, 어느 부서가 어떤 작업을 언제 했는지 저장된 단계에서 뽑고,
이유·처리한 사람·다시 처리하는 방법처럼 기록으로 답할 수 있는 질문에 답한다. 기록에 없는 것은 없다고 말한다.
"""

import re

from app.admin import service, store

DEPT_NAME = {
    "cs": "고객 관리",
    "sales": "판매 관리",
    "stock": "재고 관리",
    "doc": "운영 관리",
    "center": "센터장",
}
# 업무 실행 기록에 저장된 역할 이름(5역할)
_ROLE_DEPT = {
    "상담·클레임": "cs",
    "판매·고객관리": "sales",
    "재고": "stock",
    "서류·경영": "doc",
    "센터장": "center",
}
_TEAM_DEPT = {"SALES": "sales", "STOCK": "stock", "DOCS": "doc"}
# 센터장 규칙 검토를 통과한 담당 작업
_FORM_WORK = {
    "QUOTE_CHECK": ("sales", "견적 합계와 품목 금액을 맞춰 봄"),
    "STOCK_CHANGE": ("stock", "팔린 수량만큼 뺄 재고를 계산"),
    "STOCK_CHECK": ("stock", "안전재고보다 모자란 부품을 확인"),
    "PURCHASE_ORDER": ("stock", "발주 수량을 계산해 초안 작성"),
}
_STATUS = {
    "NEW": "접수",
    "CLASSIFIED": "분류됨",
    "IN_PROGRESS": "처리 중",
    "DONE": "완료",
}
_RESULT = {"BLOCKED": "고객 차단", "DISMISSED": "감지 해제", "APPROVED": "승인", "REJECTED": "반려"}


def plain_reason(text: str) -> str:
    """'unregistered: 재고에 …'처럼 앞에 붙은 규칙 코드를 뺀다."""
    return re.sub(r"^[a-z_]+: (?=[가-힣])", "", text or "")


def _step(dept: str | None, text: str, at: str | None, who: str | None = None) -> dict:
    """dept 가 None 이면 사람이 한 일이고 who 가 그 이름이다."""
    return {"dept": dept, "who": who or DEPT_NAME.get(dept, "관리자"), "text": text, "at": at}


def _run_story(db, run_id: int) -> list[dict]:
    story, planned = [], False
    for row in store.rows(
        db.execute(
            """SELECT s.role, s.kind, s.status, s.reason, s.created_at, f.display_name AS name
               FROM admin_work_steps s LEFT JOIN admin_staff f ON f.staff_id = s.approved_by
               WHERE s.run_id = ? ORDER BY s.seq""",
            (run_id,),
        )
    ):
        reason, at = plain_reason(row["reason"]), row["created_at"]
        form = re.match(r"([A-Z_]+) 규칙 검토$", reason)
        if reason.startswith("계획:"):
            if planned:
                story.append(_step("center", "다시 처리 시작", at))
            planned = True
        elif row["kind"] == "APPROVAL" and row["status"] == "WAITING":
            story.append(_step("center", "관리자에게 발주 승인을 요청", at))
        elif row["kind"] == "APPROVAL":
            text = "발주 승인" if row["status"] == "OK" else "발주 반려"
            story.append(_step(None, text + (f": {reason}" if reason else ""), at, row["name"]))
        elif row["status"] in ("REJECTED", "ERROR"):
            story.append(_step(_ROLE_DEPT.get(row["role"], "center"), f"멈춤: {reason}", at))
        elif form and form[1] in _FORM_WORK:
            story.append(_step(*_FORM_WORK[form[1]], at))
        elif reason:
            story.append(_step(_ROLE_DEPT.get(row["role"], "center"), reason, at))
    return story


def _ticket_story(detail: dict) -> list[dict]:
    ticket = detail["ticket"]
    story = []
    for row in detail["logs"]:
        if row["action"] == "CREATED":
            story.append(_step("cs", "상담 내용을 이슈로 정리", row["created_at"]))
        elif row["action"] == "CLASSIFIED":
            dept = _TEAM_DEPT.get(ticket["department_code"] or "", "cs")
            story.append(_step("cs", f"{DEPT_NAME[dept]} 부서 일로 분류", row["created_at"]))
        elif row["memo"]:
            memo = re.sub(
                r"\b(NEW|CLASSIFIED|IN_PROGRESS|DONE)\b", lambda m: _STATUS[m[1]], row["memo"]
            )
            story.append(_step(None, memo, row["created_at"], row["actor_name"]))
    return story


def tell(db, staff: dict, item: dict) -> dict:
    """기록 한 건에 request(처음 요청)와 story(누가 어떤 작업을 했는지)를 붙인다."""
    kind = item["kind"]
    quote = f"견적 {item['quote_id']}번" if item.get("quote_id") else "견적"
    if kind == "ticket":
        detail = service.ticket_detail(db, staff, item["ticket_id"])
        handoff = detail["handoff"] or {}
        request = handoff.get("customer_request") or item["title"]
        story = _ticket_story(detail)
    elif kind in ("po", "hold"):
        request = (
            f"{quote} 결제로 부족해진 부품 발주"
            if kind == "po"
            else f"{quote} 결제 내용을 재고에 반영"
        )
        story = _run_story(db, item["run_id"])
    else:
        asker = item.get("requested_by_name")
        if kind == "agent":
            request = "욕설로 끝난 상담이 반복된 고객의 이용 정지 여부 결정"
            if item.get("action") != "TEMPORARY_SUSPENSION":
                request = "자동 점검에서 올라온 일의 승인 여부 결정"
        else:
            request = f"{asker}의 고객 차단 요청" if asker else "비속어를 쓴 고객의 차단 여부 결정"
        first = "관리자에게 결정을 요청" if kind == "agent" else "상담에서 비속어를 감지"
        story = [
            _step(None, "고객 차단을 요청", item["created_at"], asker)
            if asker
            else _step("cs", first, item["created_at"])
        ]
        if not item["open"]:
            text = _RESULT.get(item["status"], item["status"])
            note = f": {item['note']}" if item["note"] else ""
            story.append(_step(None, text + note, item["decided_at"], item["decided_by"]))
    return item | {"request": request, "story": story}


def _name(item: dict) -> str:
    if item["kind"] == "ticket":
        return f"이슈 {item['ticket_id']}번"
    if item["kind"] == "po":
        return f"견적 {item['quote_id']}번 발주"
    if item["kind"] == "hold":
        return f"견적 {item['quote_id']}번 보류"
    return "이용 정지 건" if item["kind"] == "agent" else "고객 차단 건"


def _why(item: dict) -> str:
    stopped = [s["text"] for s in item["story"] if s["text"].startswith("멈춤: ")]
    if item["kind"] == "hold" and stopped:
        text = f"{stopped[-1].removeprefix('멈춤: ')} 때문에 멈췄습니다."
    elif item["kind"] == "po":
        text = "결제로 재고가 안전재고보다 모자라 발주 초안이 만들어졌습니다."
    else:
        text = f"처음 요청은 '{item['request']}'입니다."
    if item["open"]:
        text += " 아직 결정한 기록이 없고, 늦어진 이유는 기록에 없습니다."
    elif item["note"] and item["kind"] != "hold":
        text += f" 처리할 때 남긴 말은 '{item['note']}'입니다."
    return text


def _who(item: dict) -> str:
    if item["open"]:
        return "아직 처리한 사람이 없습니다."
    last = item["story"][-1] if item["story"] else None
    text = f"마지막 작업은 '{last['text']}'({last['who']})입니다. " if last else ""
    return text + (
        f"처리한 사람은 {item['decided_by']}입니다."
        if item["decided_by"]
        else "처리한 사람은 기록에 없습니다."
    )


def _again(item: dict) -> str:
    if item["open"]:
        return "위 기록의 처리하기를 누르면 바로 처리할 수 있습니다."
    return {
        "ticket": "이슈 다시 보기에서 상태를 처리 중으로 바꾸면 다시 처리할 수 있습니다.",
        "po": "결정이 끝난 발주를 되돌리는 기능은 아직 없습니다.",
        "hold": "이미 풀린 견적이라 다시 처리할 것이 없습니다.",
        "block": "고객 정보에서 차단하거나 차단을 풀 수 있습니다.",
        "agent": "처리 이력에서 이 기록을 펼치면 정지를 되돌릴 수 있습니다.",
    }[item["kind"]]


_ANSWERS = [
    (r"다시|재처리|되돌|취소|바꾸|바꿔|풀어|번복", _again),
    (r"왜|이유|원인|때문|늦", _why),
    (r"누가|누구|언제|담당|사람|날짜", _who),
]


def reply_to(message: str, records: list[dict]) -> str:
    """보낸 기록에 대한 질문. 낱말로 물음의 종류를 고르고 기록에 있는 사실로만 답한다."""
    for pattern, tell_about in _ANSWERS:
        if re.search(pattern, message):
            return "\n".join(f"{_name(item)}: {tell_about(item)}" for item in records)
    return (
        "이 요청은 정해진 답으로는 처리하지 못합니다. 지금은 AI 답변이 꺼져 있어 "
        "처리한 이유, 처리한 사람, 다시 처리하는 방법만 답할 수 있습니다."
    )


def summary(records: list[dict]) -> str:
    left = sum(item["open"] for item in records)
    lines = [f"보내 주신 기록 {len(records)}건을 어느 부서가 어떻게 처리했는지 정리했습니다."]
    if left:
        lines.append(f"아직 처리하지 않은 {left}건은 처리하기를 누르면 바로 시작합니다.")
    lines.append("이 기록으로 무엇을 해 드릴까요? 아래 입력칸에 적어 주세요.")
    return "\n".join(lines)
