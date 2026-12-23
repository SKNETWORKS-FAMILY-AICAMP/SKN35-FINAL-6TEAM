"""Isolated, bounded guest sessions. Confirmation lasts for this session only."""

import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from mysql.connector import Error as MySQLError

from app import recorder
from app.contracts.pc_consult import MessageOut, QuoteIn, QuoteOut, Survey
from app.contracts.schemas import EventError, EventType, Team, WorkStatus
from app.db.accounts import AccountUnavailable, CustomerIdentity, validate_customer_identity
from app.domains.hardware.pc_consultation.flow import ClarificationNeeded
from app.events.service import SessionEventLog, append_event

COOKIE = "bw_pc_guest"
SESSION_TTL = 2 * 60 * 60


@dataclass
class GuestSession:
    log: SessionEventLog
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    operation_lock: Lock = field(default_factory=Lock)
    touched: float = field(default_factory=monotonic)
    active: int = 0
    survey: Survey | None = None
    pending_survey: Survey | None = None
    draft: QuoteOut | None = None
    draft_input: QuoteIn | None = None
    approval_run_id: str | None = None
    closed: bool = False
    messages: list[MessageOut] = field(default_factory=list)
    design: dict = field(default_factory=dict)
    assessments: dict = field(default_factory=dict)
    conditions: dict | None = None
    condition_note: str = ""
    candidate_preferences: dict[str, str] = field(default_factory=dict)
    draft_preferences: dict[str, str] = field(default_factory=dict)
    candidate_explanations: dict[str, dict] = field(default_factory=dict)

    def history(self) -> list[dict]:
        return [{"role": m.role, "content": m.content[:1000]} for m in self.messages[-24:]]

    def add_message(self, role, text, sources=()) -> MessageOut:
        if len(self.messages) >= 200:
            raise HTTPException(429, "이 상담의 대화 한도에 도달했습니다. 새 상담을 시작해 주세요.")
        message = MessageOut(
            id=len(self.messages) + 1,
            created_at=datetime.now(UTC),
            role=role,
            content=text,
            sources=list(sources),
        )
        recorder.messages(self.log, [message])
        self.messages.append(message)
        return message

    def survey_inputs(self, survey: Survey, cooling=None) -> dict:
        return {
            **survey.model_dump(),
            "_cooling": cooling.model_dump() if cooling else {},
            "_preferences": self.candidate_preferences.copy(),
            **({"_conditions": self.conditions.copy()} if self.conditions is not None else {}),
            "_design": self.design,
            "_assessments": self.assessments,
        }

    def check_survey(self, survey: Survey) -> None:
        if self.survey != survey:
            raise HTTPException(
                409, "설문이 바뀌었습니다. 현재 설문으로 상담을 다시 시작해 주세요."
            )

    @contextmanager
    def work(self, team: Team, label: str, *, final: bool = False):
        # Called inside operation_lock. Reserve space for all work events before doing any work.
        if len(self.log.events) + 6 > 4096:
            raise HTTPException(
                429, "이 상담의 최대 작업 수에 도달했습니다. 새 상담을 시작해 주세요."
            )
        run_id = str(uuid4())

        def record(kind, status, message, *, actor=None, error=None):
            append_event(
                None,
                self.log,
                type=kind,
                status=status,
                message=message,
                run_id=run_id,
                team=actor,
                error=error,
            )

        @contextmanager
        def validation_stage():
            record(
                EventType.task_started, WorkStatus.running, "부품 검증 시작", actor=Team.validation
            )
            try:
                yield
            except Exception:
                record(
                    EventType.task_failed,
                    WorkStatus.failed,
                    "부품 검증 실패",
                    actor=Team.validation,
                )
                raise
            record(
                EventType.task_completed,
                WorkStatus.completed,
                "부품 검증 결과 산출",
                actor=Team.validation,
            )

        record(EventType.run_started, WorkStatus.running, label)
        record(EventType.task_started, WorkStatus.running, label, actor=team)
        try:
            yield validation_stage
        except ClarificationNeeded as exc:
            record(EventType.task_needs_input, WorkStatus.needs_input, str(exc), actor=team)
            record(EventType.run_needs_input, WorkStatus.needs_input, str(exc))
            raise HTTPException(
                422,
                f"{exc}\n설문 창을 접어 채팅으로 답한 뒤, 설문 확인 창에서 ‘다시 시도’를 눌러 주세요.",
            ) from exc
        except Exception as exc:
            safe_detail = (
                str(exc.detail) if isinstance(exc, HTTPException) else "작업을 처리하지 못했습니다."
            )
            retryable = not isinstance(exc, HTTPException) or exc.status_code >= 500
            error = EventError(code="CONSULTATION_FAILED", message=safe_detail, retryable=retryable)
            record(EventType.task_failed, WorkStatus.failed, safe_detail, actor=team, error=error)
            record(EventType.run_failed, WorkStatus.failed, safe_detail, error=error)
            raise
        record(EventType.task_completed, WorkStatus.completed, f"{label} 완료", actor=team)
        if final:
            record(
                EventType.run_completed, WorkStatus.completed, "현재 상담의 견적 승인을 마쳤습니다."
            )
        else:
            record(
                EventType.run_needs_input, WorkStatus.needs_input, f"{label} 완료 · 고객 입력 대기"
            )


class GuestSessions:
    def __init__(self, company_id: int, *, capacity: int = 128):
        self.company_id = company_id
        self.capacity = capacity
        self._items: dict[str, GuestSession] = {}
        self._lock = Lock()

    def create(self, *, customer: CustomerIdentity | None = None) -> GuestSession:
        customer_id = None
        if customer is not None:
            if not isinstance(customer, CustomerIdentity) or customer.company_id != self.company_id:
                raise HTTPException(403, "이 기업의 고객 계정을 확인할 수 없습니다.")
            try:
                customer_id = validate_customer_identity(customer)
            except AccountUnavailable as error:
                raise HTTPException(403, str(error)) from error
            except (MySQLError, OSError, ValueError) as error:
                raise HTTPException(
                    503, "고객 계정을 확인할 수 없습니다. 다시 시도해 주세요."
                ) from error
        with self._lock:
            cutoff = monotonic() - SESSION_TTL
            expired = [k for k, s in self._items.items() if s.touched < cutoff and not s.active]
            for key in expired:
                del self._items[key]
            if len(self._items) >= self.capacity:
                raise HTTPException(503, "현재 상담이 가득 찼습니다. 잠시 후 다시 시도해 주세요.")
            key = str(uuid4())
            session = GuestSession(SessionEventLog(key, self.company_id, customer_id=customer_id))
            self._items[key] = session
            return session

    def discard(self, session_id: str) -> None:
        with self._lock:
            self._items.pop(session_id, None)

    def _get(self, key: str, token: str | None) -> GuestSession:
        session = self._items.get(key)
        if (
            session is None
            or (not session.active and monotonic() - session.touched >= SESSION_TTL)
            or not token
            or not secrets.compare_digest(session.token.encode(), token.encode())
        ):
            raise HTTPException(404, "상담 세션이 없거나 만료되었습니다. 새 상담을 시작해 주세요.")
        return session

    def read(self, key: str, token: str | None) -> GuestSession:
        with self._lock:
            return self._get(key, token)

    @contextmanager
    def visit(self, key: str, token: str | None):
        with self._lock:
            session = self._get(key, token)
            session.active += 1
        try:
            with session.operation_lock:
                yield session
        finally:
            with self._lock:
                session.touched = monotonic()
                session.active -= 1
