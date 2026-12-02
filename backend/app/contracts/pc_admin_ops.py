"""Wire models for the shop administrator's operations screens."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.contracts.pc_consult import Input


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
    reviewed: int | None = Field(
        description="사람이 확인한 칸이 있는 상품 수. 상품마다 확인 기록이 없는 카탈로그는 null"
    )


class CatalogHealthOut(BaseModel):
    """Coverage of the connected catalog.

    Counts in `categories` and `total` are counted from the shared DB. For a catalog whose
    provenance is not stored per row, `provenance_note` says that source, price basis, FX date
    and data status are catalog-level facts from its load record.
    """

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
    provenance_note: str | None = None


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
    open_issues_total: int = Field(
        description="열린 이슈 전체 수. open_issues 는 최근 20건만 담는다"
    )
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


# ── 운영: 인계·실행·팀·견적·고객 반응 ───────────────────────────────────

IssueStatus = Literal["received", "classified", "working", "done"]


class IssueRow(BaseModel):
    issue_id: int
    session_id: str
    kind: str
    status: IssueStatus
    reason: str
    assignee_id: int | None
    assignee_label: str | None
    created_at: datetime
    traffic: str


class IssueUpdateIn(Input):
    """화면이 본 상태와 담당자를 함께 보낸다. 그 사이 다른 관리자가 바꿨으면 409."""

    expected_status: IssueStatus
    expected_assignee_id: int | None
    status: IssueStatus | None = None
    assign: Literal["self", "release"] | None = None


class RunListRow(BaseModel):
    run_id: str
    session_id: str
    status: str
    label: str
    team: str | None
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    failure: str | None
    system_failure: bool


class TeamStat(BaseModel):
    team: str
    tasks: int
    failed: int
    finished: int
    p50_ms: int | None
    p95_ms: int | None


class TeamStatsOut(BaseModel):
    since: datetime
    include_test: bool
    teams: list[TeamStat]


class QuoteRow(BaseModel):
    quote_id: str
    session_id: str
    run_id: str | None
    version: int
    status: str
    total_amount: int
    items: int
    validation_status: str | None
    workflow_status: str | None
    fees_applied: bool
    recorded_at: datetime


class FeedbackSummaryOut(BaseModel):
    include_test: bool
    sessions: int
    recorded_since: datetime | None
    without_survey: int
    purposes: list[ValueCount]
    modes: list[ValueCount]
    budget_bands: list[ValueCount]
    quoted_not_confirmed: int
    confirmed: int
    stopped_at: list[ValueCount]
    issue_kinds: list[ValueCount]
    satisfaction: float | None = Field(description="고객이 직접 남긴 평가. 아직 받지 않아 null")
    uncollected: list[str]
