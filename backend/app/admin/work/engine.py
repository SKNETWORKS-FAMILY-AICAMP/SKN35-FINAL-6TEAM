"""담당 요청 → 코드 검사 → 센터장 검토 → 한 번 재시도 → 사람에게 올림.

센터장 검토는 규칙 검사다. AI 판단도 사람 승인도 아니다.
"""

from collections.abc import Callable

from app.admin import store
from app.admin.work import audit, forms

REQUESTER = "판매·고객관리"
ATTEMPTS = 2  # 처음 1번 + 재시도 1번(제안값)


class Escalated(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def _same_request(request: dict, form_id: str) -> Callable[[dict], list[str]]:
    def review(response: dict) -> list[str]:
        if response.get("form_id") != form_id or store.dumps(
            response.get("request")
        ) != store.dumps(request):
            return ["요청한 내용과 다른 답입니다."]
        return []

    return review


def ask(
    db,
    run_id: int,
    to_role: str,
    form_id: str,
    request: dict,
    handler: Callable[[], dict],
    *,
    review: Callable[[dict], list[str]] | None = None,
) -> dict:
    review = review or _same_request(request, form_id)
    reasons: list[str] = []
    for attempt in range(1, ATTEMPTS + 1):
        response, reviewed = None, None
        asked_after = db.execute(
            "SELECT COALESCE(MAX(tool_run_id), 0) FROM admin_tool_runs"
        ).fetchone()[0]
        try:
            response = handler()  # 담당 작업은 트랜잭션 밖에서
            reasons = forms.check(db, run_id, form_id, request, response, after=asked_after)
            code_passed = not reasons
            if code_passed:
                reasons = reviewed = review(response)
            status = "REJECTED" if reasons else "OK"
        except Exception as failure:
            reasons, status = [f"담당 작업 실패: {failure}"], "ERROR"
        with store.transaction(db):
            db.execute(
                """INSERT INTO admin_team_requests (run_id, from_role, to_role, form_id, form_version, request,
                                                    response, status, attempt, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    REQUESTER,
                    to_role,
                    form_id,
                    forms.VERSION,
                    store.dumps(request),
                    None if response is None else store.dumps(response),
                    status,
                    attempt,
                    store.now(),
                ),
            )
            audit.add_step(
                db,
                run_id,
                to_role,
                "DRAFT",
                status,
                input={"form_id": form_id, "request": request},
                output=response,
                check=reasons if reviewed is None else [],
                attempt=attempt,
            )
            if reviewed is not None:
                audit.add_step(
                    db,
                    run_id,
                    "센터장",
                    "REVIEW",
                    "REJECTED" if reviewed else "OK",
                    check=reviewed,
                    reason=f"{form_id} 규칙 검토",
                    attempt=attempt,
                )
        if status == "OK":
            return response
    with store.transaction(db):
        audit.add_step(
            db,
            run_id,
            REQUESTER,
            "REVIEW",
            "REJECTED",
            check=reasons,
            reason=f"{form_id} {ATTEMPTS}번 실패, 사람 확인 필요",
            attempt=ATTEMPTS,
        )
        audit.set_status(db, run_id, "ESCALATED")
    raise Escalated(reasons)
