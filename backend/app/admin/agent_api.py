"""5역할 에이전트 실행기(agent_runtime)를 어드민 서버에 붙이는 API. 주소는 /api/admin/agent.

- 로그인·범위는 팀 어드민 것을 그대로 쓴다: current_staff, current_storefront·
  current_company_id. 요청 본문으로 회사·도메인을 받지 않는다.
- SQLite(시연·로컬): backend/.admin_data/ 아래 도메인별 파일(git 무시 폴더).
- MySQL(팀 모드): MySQLStore + MySQLTeamStock(팀 재고 읽기만). migration 021(PC)·010(가구)
  표가 없으면 서버는 그대로 돌고 이 API만 503을 돌려준다. 이 파일은 표를 만들지 않는다.
- 외부 AI(LLM) 호출 없음. 검수된 외부 자료가 0건이라 검색기는 빈 목록이다.
"""

import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.admin import agent_intake, store
from app.admin.agent_runtime import (
    AgentRuntime,
    DomainEvent,
    MySQLStore,
    MySQLTeamStock,
    ReviewedRetriever,
    RuntimeErrorCode,
    SellerBots,
    SellerScope,
    decide_as,
    revert_as,
)
from app.admin.agent_runtime.common import KST
from app.admin.security import current_staff, get_db

router = APIRouter(prefix="/api/admin/agent")

NOT_READY = "에이전트 표 미적용: migration 021(PC)·010(가구)을 먼저 적용해야 합니다."


def _sqlite_path():
    suffix = "_team" if store.current_mode() == "team" else ""
    path = store.database_path().with_name(
        f"admin_agent_{store.current_storefront()}{suffix}.sqlite3"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _mysql_runtime() -> AgentRuntime:
    import mysql.connector
    from mysql.connector.constants import ClientFlag

    settings = store._mysql_settings()
    # FOUND_ROWS: UPDATE 결과 수를 "맞은 행"으로 센다(정지 해제 결과가 달라지지 않게).
    settings["client_flags"] = [ClientFlag.FOUND_ROWS]
    settings["autocommit"] = True
    settings["buffered"] = True
    try:
        connection = mysql.connector.connect(**settings)
    except mysql.connector.Error:
        raise HTTPException(503, "에이전트 DB에 연결하지 못했습니다.") from None
    try:
        db = MySQLStore(
            lambda: connection,
            integrity_errors=(mysql.connector.errors.IntegrityError,),
        )
        return AgentRuntime(store=db, stock_reader=MySQLTeamStock(connection))
    except RuntimeErrorCode:
        connection.close()
        raise HTTPException(503, NOT_READY) from None
    except BaseException:
        connection.close()
        raise


@contextmanager
def _runtime() -> Iterator[AgentRuntime]:
    """요청마다 실행기를 하나 열고 닫는다(연결을 요청 사이에 나누지 않는다)."""
    if store.is_mysql_backend():
        runtime = _mysql_runtime()
    else:
        try:
            runtime = AgentRuntime(_sqlite_path())
        except RuntimeErrorCode as error:
            raise HTTPException(503, str(error)) from None
    try:
        yield runtime
    except RuntimeErrorCode as error:
        raise HTTPException(422, str(error)) from None
    finally:
        runtime.close()


def _scope(staff: dict) -> SellerScope:
    try:
        return SellerScope.from_staff(
            staff,
            storefront=store.current_storefront(),
            company_id=store.current_company_id(),
        )
    except RuntimeErrorCode as error:
        raise HTTPException(403, str(error)) from None


def _demo_allowed() -> bool:
    return store.current_mode() != "team" and not store.is_mysql_backend()


def _pending(runtime: AgentRuntime, storefront: str, company_id: int) -> list[dict]:
    rows = runtime.db.execute(
        "SELECT a.approval_id,a.action,a.status,t.task_id,t.role,t.kind,t.payload_json,"
        "t.created_at FROM approvals a JOIN tasks t ON t.task_id=a.task_id "
        "WHERE a.storefront=? AND a.company_id=? AND a.status='PENDING' "
        "ORDER BY a.approval_id DESC LIMIT 100",
        (storefront, company_id),
    ).fetchall()
    items = []
    for row in rows:
        item = {key: row[key] for key in ("approval_id", "action", "status", "task_id")}
        item.update({key: row[key] for key in ("role", "kind", "created_at")})
        item["payload"] = json.loads(row["payload_json"])
        items.append(item)
    return items


def _utc_text(value) -> str:
    """승인함 다른 항목(…Z 형식)과 같은 순서로 정렬되게 UTC 문자열로 맞춘다."""
    try:
        moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=KST)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def inbox_items() -> list[dict]:
    """승인함(work/approvals)에 함께 보일 에이전트 승인 건. 설계 S6 "승인함 하나로".

    에이전트 표가 없거나(503) 열 수 없으면 빈 목록을 돌려준다. 승인함 전체가 멈추지 않게 한다.
    """
    storefront, company_id = store.current_storefront(), store.current_company_id()
    try:
        with _runtime() as runtime:
            rows = runtime.db.execute(
                "SELECT a.approval_id,a.action,a.status,a.decision_by,a.decided_at,"
                "t.role,t.payload_json,t.created_at FROM approvals a "
                "JOIN tasks t ON t.task_id=a.task_id "
                "WHERE a.storefront=? AND a.company_id=? "
                "ORDER BY a.approval_id DESC LIMIT 100",
                (storefront, company_id),
            ).fetchall()
    except HTTPException:
        return []
    items = []
    for row in rows:
        payload = json.loads(row["payload_json"])
        items.append(
            {
                "key": f"agent:{row['approval_id']}",
                "kind": "agent",
                "open": row["status"] == "PENDING",
                "status": row["status"],
                "at": _utc_text(row["decided_at"] or row["created_at"]),
                "created_at": _utc_text(row["created_at"]),
                "decided_at": _utc_text(row["decided_at"]) if row["decided_at"] else None,
                "decision_by": row["decision_by"],
                "approval_id": row["approval_id"],
                "action": row["action"],
                "role": row["role"],
                "customer": payload.get("customer_ref"),
                "terminated_consultations": payload.get("terminated_consultations"),
            }
        )
    return items


@router.get("/overview")
def overview(staff=Depends(current_staff), db=Depends(get_db)):
    scope = _scope(staff)
    with _runtime() as runtime:
        # 우체부: 어드민이 읽어 둔 결제·상담 기록을 역할에 전달(같은 건은 한 번만, 1분에 한 번)
        intake = agent_intake.sync(db, runtime, scope.storefront, scope.company_id)
        return {
            "intake": intake,
            "storefront": scope.storefront,
            "company_id": scope.company_id,
            "backend": "mysql" if store.is_mysql_backend() else "sqlite",
            "demo_allowed": _demo_allowed(),
            "can_approve": scope.can_approve,
            "briefing": runtime.briefing(scope.storefront, scope.company_id),
            "pending": _pending(runtime, scope.storefront, scope.company_id),
        }


class AgentDecisionIn(BaseModel):
    approve: bool
    duration_minutes: int | None = Field(default=None, ge=1)


@router.post("/approvals/{approval_id}")
def decide(approval_id: int, body: AgentDecisionIn, staff=Depends(current_staff)):
    scope = _scope(staff)
    with _runtime() as runtime:
        return decide_as(
            runtime,
            scope,
            approval_id,
            approve=body.approve,
            duration_minutes=body.duration_minutes,
        )


class AgentAskIn(BaseModel):
    role: Literal["center", "consult", "sales", "stock", "docs"]
    intent: str = Field(min_length=1, max_length=40)
    arguments: dict[str, str] = Field(default_factory=dict)


@router.post("/ask")
def ask(body: AgentAskIn, staff=Depends(current_staff)):
    scope = _scope(staff)
    with _runtime() as runtime:
        bots = SellerBots(runtime, ReviewedRetriever([]))
        return bots.ask(scope, body.role, body.intent, **body.arguments)


def _customer_ref(ref: str) -> str:
    ref = ref.strip()
    if not ref or len(ref) > 120:
        raise HTTPException(422, "고객 번호가 올바르지 않습니다.")
    return ref


@router.get("/customers/{customer_ref}")
def customer(customer_ref: str, staff=Depends(current_staff)):
    scope = _scope(staff)
    ref = _customer_ref(customer_ref)
    with _runtime() as runtime:
        domain, company = scope.storefront, scope.company_id
        return {
            "customer_ref": ref,
            "restriction": runtime.restriction(domain, company, ref),
            "sanction": runtime.customer_overview(domain, company, ref)["sanction"],
            "history": runtime.sanction_history(domain, company, ref),
        }


@router.post("/customers/{customer_ref}/revert")
def revert(customer_ref: str, staff=Depends(current_staff)):
    scope = _scope(staff)
    ref = _customer_ref(customer_ref)
    with _runtime() as runtime:
        return {"customer_ref": ref, "reverted": revert_as(runtime, scope, ref)}


class AgentDemoProfanityIn(BaseModel):
    customer_ref: str = Field(default="demo-customer", min_length=1, max_length=120)


@router.post("/demo/profanity")
def demo_profanity(body: AgentDemoProfanityIn, staff=Depends(current_staff)):
    """시연 전용: 고객 쪽이 보낼 "욕설로 상담 일시정지" 확정 사건을 대신 넣는다(이슈 #171 전까지)."""
    if not _demo_allowed():
        raise HTTPException(409, "시연 사건은 SQLite 시연 모드에서만 넣을 수 있습니다.")
    scope = _scope(staff)
    serial = uuid.uuid4().hex[:12]
    event = DomainEvent(
        f"demo:profanity:{serial}",
        scope.storefront,
        scope.company_id,
        "consult.profanity_confirmed",
        datetime.now(KST).isoformat(timespec="seconds"),
        {
            "decision": "confirmed",
            "decision_version": "demo-v1",
            "session_status": "COMPLETED",
            "termination_reason": "PROFANITY",
            "customer_ref": body.customer_ref.strip(),
            "session_ref": f"demo-session-{serial}",
        },
    )
    with _runtime() as runtime:
        return runtime.process(event)
