"""어드민 API (설계 7장). 회사는 빌드와이즈 하나, 직원 계정은 admin_staff ("추가만" 방식)."""

import os
import threading
from contextlib import closing
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from mysql.connector import Error as MySQLError
from pydantic import BaseModel, Field

from app.admin import events, llm, scenarios, security, service, store
from app.admin.intake.issues import IssueConflict
from app.admin.security import current_staff, get_db, require_admin

router = APIRouter()


def _handle(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except service.NotFound as error:
        raise HTTPException(404, str(error)) from None
    except service.Forbidden as error:
        raise HTTPException(403, str(error)) from None
    except (service.Invalid, ValueError) as error:
        raise HTTPException(422, str(error)) from None


# ---------- 인증 ----------


class LoginIn(BaseModel):
    login_id: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=4, max_length=100)


class SignupIn(LoginIn):
    display_name: str = Field(min_length=1, max_length=30)
    invite_code: str = Field(min_length=4, max_length=40)
    password: str = Field(min_length=8, max_length=100)


def _set_cookie(response: Response, token: str, *, secure: bool) -> None:
    response.set_cookie(
        security.session_cookie(),
        token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=security.SESSION_HOURS * 3600,
        path="/",
    )


@router.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response, db=Depends(get_db)):
    member = store.row(
        db.execute(
            "SELECT staff_id, password_hash, status FROM admin_staff WHERE login_id = ?",
            (body.login_id.strip(),),
        )
    )
    if not member or not security.verify_password(body.password, member["password_hash"]):
        raise HTTPException(401, "아이디 또는 비밀번호가 맞지 않습니다.")
    if member["status"] != "ACTIVE":
        raise HTTPException(403, "비활성화된 계정입니다. 관리자에게 문의해 주세요.")
    token = security.create_session(db, member["staff_id"])
    secure = security.secure_cookie(request)
    _set_cookie(response, token, secure=secure)
    response.set_cookie("bw_admin_mode", "demo", samesite="lax", path="/", secure=secure)
    return security.staff_for_token(db, token)


class DemoLoginIn(BaseModel):
    role: Literal["ADMIN", "AGENT"]


@router.post("/api/auth/demo")
def demo_login(body: DemoLoginIn, request: Request, response: Response, db=Depends(get_db)):
    """목업처럼 버튼 한 번으로 빌드와이즈 시연 계정에 들어간다. ADMIN_DEMO_LOGIN=0 이면 꺼진다."""
    if os.environ.get("ADMIN_DEMO_LOGIN", "1").strip().lower() in {"0", "false", "no", "off"}:
        raise HTTPException(404, "시연 로그인을 쓸 수 없습니다.")
    member = store.row(
        db.execute(
            """SELECT staff_id FROM admin_staff WHERE role = ? AND status = 'ACTIVE'
           ORDER BY (department_code IS NULL), staff_id LIMIT 1""",
            (body.role,),
        )
    )
    if not member:
        raise HTTPException(404, "시연 계정이 없습니다. 시드를 먼저 실행해 주세요.")
    token = security.create_session(db, member["staff_id"])
    secure = security.secure_cookie(request)
    _set_cookie(response, token, secure=secure)
    response.set_cookie("bw_admin_mode", "demo", samesite="lax", path="/", secure=secure)
    return security.staff_for_token(db, token)


@router.post("/api/auth/signup/staff", status_code=201)
def signup(body: SignupIn, request: Request, response: Response, db=Depends(get_db)):
    code = store.row(
        db.execute(
            "SELECT * FROM admin_invite_codes WHERE code = ?", (body.invite_code.strip().upper(),)
        )
    )
    if not code or code["used_by"] or (code["expires_at"] and code["expires_at"] < store.now()):
        raise HTTPException(422, "기업 인증번호가 맞지 않거나 이미 사용되었습니다.")
    if db.execute(
        "SELECT 1 FROM admin_staff WHERE login_id = ?", (body.login_id.strip(),)
    ).fetchone():
        raise HTTPException(409, "이미 사용 중인 아이디입니다.")
    with store.transaction(db):
        staff_id = db.execute(
            """INSERT INTO admin_staff (login_id, password_hash, display_name, role, department_code, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                body.login_id.strip(),
                security.hash_password(body.password),
                body.display_name.strip(),
                code["role"],
                code["department_code"],
                store.now(),
            ),
        ).lastrowid
        db.execute(
            "UPDATE admin_invite_codes SET used_by = ?, used_at = ? WHERE code = ?",
            (staff_id, store.now(), code["code"]),
        )
        events.append(
            db, "staff.updated", f"새 직원 가입: {body.display_name.strip()}", actor="시스템"
        )
    token = security.create_session(db, staff_id)
    _set_cookie(response, token, secure=security.secure_cookie(request))
    return security.staff_for_token(db, token)


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    token = request.cookies.get(security.session_cookie())
    if token:
        with closing(store.connect()) as db:
            security.drop_session(db, token)
    secure = security.secure_cookie(request)
    response.delete_cookie(security.session_cookie(), path="/", secure=secure)
    # bw_admin_mode는 권한 판정에 쓰지 않지만 다음 화면에 남지 않도록 지운다.
    response.delete_cookie("bw_admin_mode", path="/", secure=secure)


@router.get("/api/auth/me")
def me(staff=Depends(current_staff)):
    return staff


# ---------- 홈 · 고객 · 악성 사용자 ----------


@router.get("/api/admin/dashboard")
def dashboard(staff=Depends(current_staff), db=Depends(get_db)):
    return service.dashboard(db, staff)


@router.get("/api/admin/search")
def search(q: str = "", staff=Depends(current_staff), db=Depends(get_db)):
    q = q.strip()[:40]
    return service.search(db, staff, q) if q else {"customers": [], "tickets": []}


@router.get("/api/admin/customers")
def customers(q: str = "", status: str = "", staff=Depends(current_staff), db=Depends(get_db)):
    return service.customers(db, staff, q.strip()[:40], status)


@router.get("/api/admin/customers/{user_id}")
def customer(user_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.customer_detail, db, staff, user_id)


@router.get("/api/admin/consultations/{consultation_id}/messages")
def consultation_messages(consultation_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.consultation_messages, db, staff, consultation_id)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=300)


@router.get("/api/admin/abuse-flags")
def abuse_flags(staff=Depends(current_staff), db=Depends(get_db)):
    return service.abuse_overview(db, staff)


@router.post("/api/admin/abuse-flags/{flag_id}/dismiss")
def dismiss(flag_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.dismiss_flag, db, staff, flag_id)


@router.post("/api/admin/customers/{user_id}/block")
def block(user_id: int, body: ReasonIn, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.block_customer, db, staff, user_id, body.reason)


@router.post("/api/admin/customers/{user_id}/unblock")
def unblock(user_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.unblock_customer, db, staff, user_id)


@router.post("/api/admin/customers/{user_id}/block-request")
def block_request(user_id: int, body: ReasonIn, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.request_block, db, staff, user_id, body.reason)


# ---------- 판매 통계 (관리자) ----------


@router.get("/api/admin/stats/sales")
def sales(
    period: Literal["day", "week", "month"] = "day",
    staff=Depends(require_admin),
    db=Depends(get_db),
):
    return _handle(service.sales_stats, db, staff, period)


# ---------- 상담·이슈 ----------


@router.get("/api/admin/tickets")
def ticket_list(
    status: str = "",
    department: str = "",
    mine: bool = False,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    return service.tickets(db, staff, status, department, mine)


@router.get("/api/admin/tickets/{ticket_id}")
def ticket(ticket_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.ticket_detail, db, staff, ticket_id)


class TicketPatch(BaseModel):
    status: Literal["NEW", "CLASSIFIED", "IN_PROGRESS", "DONE"] | None = None
    assignee_id: int | None = None
    department: str | None = None
    memo: str | None = Field(default=None, max_length=500)


@router.patch("/api/admin/tickets/{ticket_id}")
def ticket_patch(
    ticket_id: int, body: TicketPatch, staff=Depends(current_staff), db=Depends(get_db)
):
    changes = body.model_dump(exclude_unset=True)
    if changes.get("status") is None:
        changes.pop("status", None)
    if changes.get("department") is None:
        changes.pop("department", None)
    try:
        return _handle(service.update_ticket, db, staff, ticket_id, changes)
    except IssueConflict as error:
        raise HTTPException(409, str(error)) from None
    except (MySQLError, OSError) as error:
        raise HTTPException(
            503, "처리 결과를 확인하지 못했습니다. 새로고침 후 다시 시도해 주세요."
        ) from error


# ---------- 부서 · 2D 오피스 ----------


@router.get("/api/admin/departments")
def departments(staff=Depends(current_staff), db=Depends(get_db)):
    return service.departments_overview(db, staff)


@router.get("/api/admin/office")
def office(staff=Depends(current_staff), db=Depends(get_db)):
    return service.office(db, staff)


# ---------- 문서 · 정책 (관리자) ----------


class DocumentIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    kind: Literal["MANUAL", "POLICY", "FAQ"]
    content: str = Field(min_length=20, max_length=60_000)


@router.get("/api/admin/documents")
def document_list(staff=Depends(require_admin), db=Depends(get_db)):
    return service.documents(db, staff)


@router.get("/api/admin/documents/{doc_id}")
def document(doc_id: int, staff=Depends(require_admin), db=Depends(get_db)):
    return _handle(service.document_detail, db, staff, doc_id)


@router.post("/api/admin/documents", status_code=201)
def document_create(body: DocumentIn, staff=Depends(require_admin), db=Depends(get_db)):
    return _handle(service.save_document, db, staff, body.title, body.kind, body.content)


@router.put("/api/admin/documents/{doc_id}")
def document_update(
    doc_id: int, body: DocumentIn, staff=Depends(require_admin), db=Depends(get_db)
):
    return _handle(service.save_document, db, staff, body.title, body.kind, body.content, doc_id)


class RagQuery(BaseModel):
    query: str = Field(min_length=2, max_length=300)


@router.post("/api/admin/documents/search")
def document_search(body: RagQuery, staff=Depends(require_admin), db=Depends(get_db)):
    from app.admin import company_policy_rag

    return [e.as_dict() for e in company_policy_rag.retrieve(db, body.query, limit=5)]


@router.get("/api/admin/policy")
def policy(staff=Depends(require_admin), db=Depends(get_db)):
    return service.policy(db, staff)


@router.put("/api/admin/policy")
def policy_update(body: dict, staff=Depends(require_admin), db=Depends(get_db)):
    return _handle(service.update_policy, db, staff, body)


# ---------- 직원 (관리자) ----------


class StaffPatch(BaseModel):
    role: Literal["ADMIN", "AGENT"] | None = None
    status: Literal["ACTIVE", "INACTIVE"] | None = None
    department: str | None = None


class InviteIn(BaseModel):
    role: Literal["ADMIN", "AGENT"] = "AGENT"
    department: str
    days: int = Field(default=7, ge=1, le=30)


@router.get("/api/admin/staff")
def staff_list(staff=Depends(require_admin), db=Depends(get_db)):
    return service.staff_list(db, staff)


@router.patch("/api/admin/staff/{user_id}")
def staff_patch(user_id: int, body: StaffPatch, staff=Depends(require_admin), db=Depends(get_db)):
    return _handle(service.update_staff, db, staff, user_id, body.model_dump(exclude_none=True))


@router.post("/api/admin/invite-codes", status_code=201)
def invite(body: InviteIn, staff=Depends(require_admin), db=Depends(get_db)):
    return _handle(service.create_invite, db, staff, body.role, body.department, body.days)


# ---------- 실시간 (SSE) ----------


@router.get("/api/admin/events/stream")
async def stream(request: Request, after: int = 0, staff=Depends(current_staff)):
    start = int(request.headers.get("last-event-id") or after)
    return StreamingResponse(
        events.stream(start, request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/admin/events")
def events_after(after: int = 0, staff=Depends(current_staff), db=Depends(get_db)):
    return events.after(db, after)


# ---------- 시연: 가상 손님 상담을 흘려 실시간 반영 확인 ----------


class DemoIn(BaseModel):
    scenario: str
    ai: bool = False
    speed: Literal["fast", "normal"] = "fast"


@router.get("/api/admin/demo/scenarios")
def demo_scenarios(staff=Depends(current_staff)):
    return [
        {"key": s["key"], "label": s["label"], "expected": s["expected"][0]}
        for s in scenarios.SCENARIOS
    ]


@router.get("/api/admin/demo/info")
def demo_info(staff=Depends(current_staff)):
    available = llm.provider() == "openai"
    return {"ai_available": available, "model": llm.model_name() if available else None}


@router.post("/api/admin/demo/run", status_code=202)
def demo_run(body: DemoIn, staff=Depends(current_staff)):
    if store.current_mode() == "team":
        # 시연 손님은 시연 DB에만 만든다. 팀 데이터 화면에서 눌러도 보이지 않으므로 막는다.
        raise HTTPException(409, "시연 실행은 시연 데이터 모드에서만 할 수 있습니다.")
    scenario = next((s for s in scenarios.SCENARIOS if s["key"] == body.scenario), None)
    if scenario is None:
        raise HTTPException(404, "시나리오를 찾을 수 없습니다.")
    pause = 0.35 if body.speed == "fast" else 1.2
    thread = threading.Thread(
        target=scenarios.run_live,
        args=(scenario,),
        kwargs={"pause": pause, "ai": body.ai},
        daemon=True,
    )
    thread.start()
    return {"started": scenario["key"], "ai": body.ai, "speed": body.speed}
