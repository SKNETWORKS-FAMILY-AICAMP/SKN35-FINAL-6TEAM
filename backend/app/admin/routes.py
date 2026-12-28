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
from app.admin.security import current_staff, get_db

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
            db, "staff.updated", f"새 사용자 가입: {body.display_name.strip()}", actor="시스템"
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


# ---------- 판매 분석 (2026-12-28 사용자 지시, 옛 이름 마케팅) ----------


@router.get("/api/admin/merchandising")
def merchandising(
    period: Literal["7d", "30d", "90d", "all"] = "all",
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """중점 관리·판매 상위·저회전·재고 부족 품목과 품목 편중. period 로 기간을 좁힌다."""
    return _handle(service.merchandising, db, staff, period)


class MerchAskBody(BaseModel):
    """재고·상품 구성을 두고 묻는 말."""

    question: str = Field(max_length=1000)
    period: Literal["7d", "30d", "90d", "all"] = "all"


@router.get("/api/admin/merchandising/chat")
def merch_chat(staff=Depends(current_staff), db=Depends(get_db)):
    """판매 분석 에이전트와 주고받은 말 (2026-12-28 사용자 지시)."""
    return service.merch_chat(db)


@router.post("/api/admin/merchandising/ask")
def ask_about_merch(payload: MerchAskBody, staff=Depends(current_staff), db=Depends(get_db)):
    """재고·상품 구성을 두고 AI 에 묻는다. 물을 때만 부른다."""
    return _handle(service.ask_about_merch, db, staff, payload.question, payload.period)


class FocusBody(BaseModel):
    reason: str = Field(default="", max_length=200)
    plan: str = Field(default="", max_length=50)


@router.post("/api/admin/merchandising/focus/{part_id}")
def add_focus(part_id: int, payload: FocusBody, staff=Depends(current_staff), db=Depends(get_db)):
    """에이전트가 추천한 품목을 관리자가 중점 관리로 확정한다."""
    return _handle(service.add_focus, db, staff, part_id, payload.reason, payload.plan)


@router.post("/api/admin/merchandising/focus/{part_id}/drop")
def drop_focus(part_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.drop_focus, db, staff, part_id)


@router.get("/api/admin/customers/counts")
def customer_count_list(staff=Depends(current_staff), db=Depends(get_db)):
    """고객 관리 화면 위 숫자 (2026-12-28 사용자 지시)."""
    return service.customer_counts(db, staff)


@router.get("/api/admin/customers")
def customers(
    q: str = "",
    status: str = "",
    # 2026-12-28 에 더한 조회 조건
    grade: Literal["", "vip", "buyer", "talker", "blocked"] = "",
    since: str = "",
    until: str = "",
    bought: Literal["", "yes", "no"] = "",
    only: Literal["", "fresh", "watch", "big"] = "",
    sort: Literal["", "joined", "talked", "bought", "spent", "orders", "watch"] = "",
    asc: bool = False,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    return service.customers(
        db,
        staff,
        q.strip()[:40],
        status,
        grade=grade,
        since=since[:10],
        until=until[:10],
        bought=bought,
        only=only,
        sort=sort,
        asc=asc,
    )


class SendBody(BaseModel):
    target: Literal["SALES", "CENTER"]
    title: str = Field(max_length=120)
    note: str = Field(default="", max_length=1000)
    user_ids: list[int] = Field(default_factory=list, max_length=500)
    group_key: str = Field(default="", max_length=20)


class DoneBody(BaseModel):
    note: str = Field(default="", max_length=500)


class AskBody(BaseModel):
    question: str = Field(max_length=1000)


@router.get("/api/admin/customers/handoffs")
def customer_handoffs(
    target: Literal["", "SALES", "CENTER"] = "",
    open_only: bool = False,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """고객을 판매 관리·센터장에 넘긴 이력 (2026-12-28 사용자 요청)."""
    return service.customer_handoffs(db, staff, target, open_only)


@router.post("/api/admin/customers/handoffs")
def send_customers(payload: SendBody, staff=Depends(current_staff), db=Depends(get_db)):
    """고른 고객을 다른 자리로 넘긴다."""
    return _handle(
        service.send_customers,
        db,
        staff,
        payload.target,
        payload.title,
        payload.note,
        payload.user_ids,
        payload.group_key,
    )


@router.post("/api/admin/customers/handoffs/{handoff_id}/done")
def finish_handoff(
    handoff_id: int, payload: DoneBody, staff=Depends(current_staff), db=Depends(get_db)
):
    """넘긴 건을 처리했다고 표시한다."""
    return _handle(service.finish_handoff, db, staff, handoff_id, payload.note)


@router.get("/api/admin/customers/chat")
def customer_chat(staff=Depends(current_staff), db=Depends(get_db)):
    """고객 관리 에이전트와 주고받은 말 (2026-12-28 사용자 요청)."""
    return service.customer_chat(db)


@router.post("/api/admin/customers/ask")
def ask_about_customers(payload: AskBody, staff=Depends(current_staff), db=Depends(get_db)):
    """고객 명단을 두고 AI 에 묻는다."""
    return _handle(service.ask_about_customers, db, staff, payload.question)


@router.get("/api/admin/customers/blocks")
def customer_blocks(staff=Depends(current_staff), db=Depends(get_db)):
    """이용 제한 내역 (2026-12-28 사용자 요청)."""
    return service.block_history(db, staff)


@router.get("/api/admin/customers/insight")
def customer_insight(staff=Depends(current_staff), db=Depends(get_db)):
    """고객 관리 에이전트가 짚어 주는 명단 (2026-12-28 사용자 요청)."""
    return service.customer_insight(db, staff)


@router.get("/api/admin/customers/{user_id}")
def customer(user_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.customer_detail, db, staff, user_id)


class NoteBody(BaseModel):
    body: str = Field(max_length=1000)


@router.post("/api/admin/customers/{user_id}/notes")
def add_customer_note(
    user_id: int, payload: NoteBody, staff=Depends(current_staff), db=Depends(get_db)
):
    """고객 쪽지를 남긴다 (2026-12-28 사용자 요청)."""
    return _handle(service.add_customer_note, db, staff, user_id, payload.body)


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


class BlockIn(BaseModel):
    """이용 제한 (2026-12-28 사용자 지시: 기간을 숫자로 직접 넣는다).

    amount·unit 으로 "30 분"·"7 일" 을 주거나, until 로 끝 시각을 바로 준다.
    둘 다 비면 풀 때까지 이어진다.
    """

    reason: str = Field(max_length=300)
    amount: int = Field(default=0, ge=0, le=100000)
    unit: Literal["minute", "hour", "day"] = "day"
    until: str = Field(default="", max_length=30)


@router.post("/api/admin/customers/{user_id}/block")
def block(user_id: int, body: BlockIn, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(
        service.block_customer, db, staff, user_id, body.reason, body.amount, body.unit, body.until
    )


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
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    return _handle(service.sales_stats, db, staff, period)


# 기간 선택과 상관없이 늘 오늘 치라 주소를 따로 둔다 (2026-12-28 사용자 지시).
@router.get("/api/admin/stats/today")
def sales_today(staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.today_board, db, staff)


@router.get("/api/admin/stats/calendar")
def sales_calendar(
    month: str = "",
    date: str = "",
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """일별 구매 달력과 고른 날 하루의 구매 목록 (2026-12-28 사용자 지시)."""
    return _handle(service.sales_calendar, db, staff, month, date)


class SalesAskBody(BaseModel):
    """관리자가 판매 숫자를 두고 묻는 말. period 는 화면에서 보고 있는 기간이다."""

    question: str = Field(max_length=1000)
    period: Literal["day", "week", "month"] = "day"


@router.get("/api/admin/sales/chat")
def sales_chat(staff=Depends(current_staff), db=Depends(get_db)):
    """판매 통계 에이전트와 주고받은 말 (2026-12-28 사용자 지시)."""
    return service.sales_chat(db)


@router.post("/api/admin/sales/ask")
def ask_about_sales(payload: SalesAskBody, staff=Depends(current_staff), db=Depends(get_db)):
    """판매 숫자를 두고 AI 에 묻는다. 물을 때만 부르므로 화면만 열어 두면 요금이 없다."""
    return _handle(service.ask_about_sales, db, staff, payload.question, payload.period)


# ---------- 상담·이슈 ----------


@router.get("/api/admin/consultations")
def consultation_list(
    # 상태는 자료로 다시 판정한다 (2026-12-27). service.STATE_KINDS 와 같은 값이어야 한다.
    kind: Literal[
        "",
        "live",
        "stalled",
        "quoted",
        "purchased",
        "done",
        "unanswered",
        "blank",
        "issue",
        # 이슈 안에서 갈래로 더 좁혀 본다 (2026-12-28 사용자 지시).
        "issue:CLAIM",
        "issue:INQUIRY",
        "issue:ISSUE",
        "issue:ERROR",
        "issue:SALES",
        "issue:ABUSE",
        # 견적서가 나온 상담. 구매까지 갔는지로 더 좁힌다 (2026-12-28).
        "today",
        "quote",
        "quote:BOUGHT",
        "quote:NOT",
    ] = "",
    limit: int = 200,
    # 상담이 들어온 날로 거른다 (2026-12-28). 'YYYY-MM-DD', 비면 전체.
    since: str = "",
    until: str = "",
    # 참이면 오래된 것부터 (2026-12-28).
    oldest: bool = False,
    # 'priority' 면 급한 것부터 (2026-12-28).
    order: Literal["", "priority", "suggest"] = "",
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """상담 목록과 탭 수치. 고객 관리는 이슈가 아니라 상담 전체를 다룬다."""
    return {
        "items": service.consultations(db, kind, limit, since, until, oldest, order),
        "counts": service.consultation_counts(db, since, until),
    }


class AskIn(BaseModel):
    """직원이 AI 에게 보내는 말."""

    body: str = Field(min_length=1, max_length=1000)


@router.get("/api/admin/consultations/find")
def consultation_find(
    q: str = "",
    limit: int = 12,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """아이디나 대화 내용으로 상담을 찾는다 (2026-12-28 사용자 지시)."""
    return {"items": service.find_consultations(db, q, min(max(limit, 1), 30))}


@router.post("/api/admin/abuse/scan")
def abuse_scan_all(staff=Depends(current_staff), db=Depends(get_db)):
    """DB 전체에서 욕설을 찾는다 (2026-12-28 사용자 지시).

    상담을 열어야만 검사가 돌면 안 본 상담은 영영 안 걸린다. 이 주소는 전부 훑고,
    확실한 욕설이 나온 상담에는 클레임 이슈를 연다.
    """
    return service.scan_all_abuse(db)


@router.post("/api/admin/consultations/{consultation_id}/ask")
def consultation_ask(
    consultation_id: int,
    payload: AskIn,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """이 상담을 두고 AI 에게 묻는다.

    보내기 한 번이 AI 호출 한 번이다(요금이 든다). 오간 말은 쌓아 둔다.
    """
    try:
        return {"chat": service.ask_about_consultation(db, staff, consultation_id, payload.body)}
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except service.llm.AgentModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None


@router.post("/api/admin/consultations/{consultation_id}/analysis")
def consultation_analyze(
    consultation_id: int,
    again: bool = False,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """이 상담을 AI 로 분석한다.

    요금이 들어 직원이 눌렀을 때만 부르고, 한 번 한 것은 저장해 다시 부르지 않는다.
    again=true 면 다시 부른다. AI 가 꺼져 있으면 503 으로 알린다.
    """
    try:
        return {"analysis": service.analyze_consultation(db, consultation_id, again=again)}
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except service.llm.AgentModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None


# --- 상담 하나를 깊게 보는 칸 (2026-12-28) -------------------------------------


@router.get("/api/admin/consultations/{consultation_id}/detail")
def consultation_detail(
    consultation_id: int,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """설문, 이 고객의 지난 상담, 재연락, 메모 이력."""
    found = service.consultation_detail(db, consultation_id)
    if not found:
        raise HTTPException(status_code=404, detail="상담을 찾을 수 없습니다.")
    return found


class FollowupIn(BaseModel):
    due_on: str = Field(default="", max_length=10)
    reason: str = Field(default="", max_length=500)


@router.put("/api/admin/consultations/{consultation_id}/followup")
def consultation_followup_set(
    consultation_id: int,
    body: FollowupIn,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """재연락 날짜를 잡거나 고친다. 날짜를 비우면 지운다."""
    return {"followup": service.set_followup(db, staff, consultation_id, body.due_on, body.reason)}


@router.post("/api/admin/consultations/{consultation_id}/followup/done")
def consultation_followup_done(
    consultation_id: int,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """재연락을 마쳤다고 표시한다."""
    return {"followup": service.finish_followup(db, consultation_id)}


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


@router.post("/api/admin/consultations/{consultation_id}/notes")
def consultation_note_add(
    consultation_id: int,
    body: NoteIn,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """메모를 한 줄 쌓는다. 앞의 메모를 덮어쓰지 않는다."""
    return {"notes": service.add_note(db, staff, consultation_id, body.body)}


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
def document_list(staff=Depends(current_staff), db=Depends(get_db)):
    return service.documents(db, staff)


@router.get("/api/admin/documents/{doc_id}")
def document(doc_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.document_detail, db, staff, doc_id)


@router.post("/api/admin/documents", status_code=201)
def document_create(body: DocumentIn, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.save_document, db, staff, body.title, body.kind, body.content)


@router.put("/api/admin/documents/{doc_id}")
def document_update(
    doc_id: int, body: DocumentIn, staff=Depends(current_staff), db=Depends(get_db)
):
    return _handle(service.save_document, db, staff, body.title, body.kind, body.content, doc_id)


class RagQuery(BaseModel):
    query: str = Field(min_length=2, max_length=300)


@router.post("/api/admin/documents/search")
def document_search(body: RagQuery, staff=Depends(current_staff), db=Depends(get_db)):
    from app.admin import company_policy_rag

    return [e.as_dict() for e in company_policy_rag.retrieve(db, body.query, limit=5)]


@router.get("/api/admin/policy")
def policy(staff=Depends(current_staff), db=Depends(get_db)):
    return service.policy(db, staff)


@router.put("/api/admin/policy")
def policy_update(body: dict, staff=Depends(current_staff), db=Depends(get_db)):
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
def staff_list(staff=Depends(current_staff), db=Depends(get_db)):
    return service.staff_list(db, staff)


@router.patch("/api/admin/staff/{user_id}")
def staff_patch(user_id: int, body: StaffPatch, staff=Depends(current_staff), db=Depends(get_db)):
    return _handle(service.update_staff, db, staff, user_id, body.model_dump(exclude_none=True))


@router.post("/api/admin/invite-codes", status_code=201)
def invite(body: InviteIn, staff=Depends(current_staff), db=Depends(get_db)):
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
