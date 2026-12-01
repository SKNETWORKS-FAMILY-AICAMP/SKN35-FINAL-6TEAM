"""Wire models for the shop administrator's operations screens."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ValueCount(BaseModel):
    value: str | None
    count: int


class CatalogCategoryHealth(BaseModel):
    category: str
    total: int
    priced: int
    stock_known: int
    in_stock: int
    with_image: int
    reviewed: int


class CatalogHealthOut(BaseModel):
    """Coverage of the connected catalog. Every number is counted from the shared DB."""

    checked_at: datetime
    source: str
    total: int
    categories: list[CatalogCategoryHealth]
    price_status: list[ValueCount]
    data_status: list[ValueCount]
    price_basis: list[ValueCount]
    revisions: list[ValueCount]
    fx_date_min: str | None
    fx_date_max: str | None
    compatibility: list[ValueCount]


# ── 상담 기록 ─────────────────────────────────────────────────────────

Activity = Literal["confirmed", "expired", "failed", "running", "waiting", "new"]


class RecorderStatus(BaseModel):
    """이 서버 프로세스의 상담 기록기 상태. 꺼져 있으면 enabled 만 false 로 온다."""

    enabled: bool
    traffic: str | None = None
    queued: int = 0
    written: int = 0
    dropped: int = 0
    dead_letters: int = 0
    failures: int = 0
    sessions_with_gaps: int = 0
    last_ok_at: datetime | None = None
    last_error: str | None = None


class IssueOut(BaseModel):
    issue_id: int
    session_id: str
    kind: str
    status: Literal["received", "classified", "working", "done"]
    reason: str
    created_at: datetime
    assignee_id: int | None = None


class FailedRunOut(BaseModel):
    session_id: str
    run_id: str
    at: datetime
    message: str
    system: bool = Field(description="서버·외부 서비스 오류면 true, 고객 입력 문제면 false")


class QuoteCounts(BaseModel):
    drafted: int
    confirmed: int


class ConsultationSummaryOut(BaseModel):
    recorder: RecorderStatus
    since: datetime = Field(description="오늘(한국 시간 0시)의 시작 시각")
    include_test: bool
    sessions_total: int
    sessions_today: int
    runs_today: dict[str, int]
    failed_runs_today: int
    system_failures_today: int
    quotes_today: QuoteCounts
    open_issues: list[IssueOut]
    failed_runs: list[FailedRunOut]


class SurveyBrief(BaseModel):
    mode: str | None
    budget: int | None
    purposes: list[str]


class QuoteBrief(BaseModel):
    quote_id: str | None
    version: int | None
    status: str | None
    total_amount: int | None
    items: int


class ConsultationRow(BaseModel):
    session_id: str
    created_at: datetime
    last_activity_at: datetime
    status: str
    activity: Activity
    traffic: str
    survey: SurveyBrief | None
    messages: int
    last_run_status: str | None
    open_issues: int
    last_quote: QuoteBrief | None
    missing_events: int = Field(description="메모리 순번보다 적게 기록된 이벤트 수")


class ConsultationPage(BaseModel):
    items: list[ConsultationRow]
    next_before: str | None


class MessageRow(BaseModel):
    message_id: int
    author: Literal["customer", "ai", "system", "tool"]
    channel: str
    content: str
    created_at: datetime


class RunRow(BaseModel):
    run_id: str
    status: str
    started_at: datetime
    finished_at: datetime | None


class EventRow(BaseModel):
    seq: int
    run_id: str | None
    team: str | None
    type: str
    status: str
    occurred_at: datetime
    message: str
    error: dict[str, Any] | None
    artifact_kind: str | None


class QuoteItemRow(BaseModel):
    part_id: int
    category: str | None
    part_name_snapshot: str | None
    unit_price: int | None
    quantity: int | None
    price_checked_at: str | None = None
    price_basis: str | None = None
    price_status: str | None = None
    current_price: int | None = None
    current_stock: int | None = None


class QuoteSnapshot(BaseModel):
    quote_id: str
    version: int
    status: str
    currency: str
    total_amount: int
    created_at: datetime
    items: list[QuoteItemRow]
    validation: dict[str, Any]
    fees_applied: bool
    run_id: str
    recorded_at: datetime


class ValidationRow(BaseModel):
    run_id: str
    check_type: str
    verdict: str
    severity: str
    reason: str
    quote_id: str | None
    created_at: datetime


class ConsultationDetailOut(ConsultationRow):
    survey_detail: dict[str, Any] | None
    messages_list: list[MessageRow]
    runs: list[RunRow]
    events: list[EventRow]
    quotes: list[QuoteSnapshot]
    validations: list[ValidationRow]
    issues: list[IssueOut]
    recorder_gap: bool = Field(description="이 서버가 이 상담의 기록을 일부 버렸으면 true")
