"""Administrator operations over recorded consultations: issues, runs, team stats, quotes, feedback.

Every query is bound to one company. Issue changes use the expected status and assignee as a
version, so two administrators cannot overwrite each other silently.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any

from app.db.connection import get_connection
from app.recorder.reads import _loads, _traffic

ISSUE_ORDER = ("received", "classified", "working", "done")
STATS_WINDOW = timedelta(days=7)


class IssueNotFound(Exception):
    """No issue with this id for the company."""


class IssueTransitionError(Exception):
    """The requested change is not allowed (moving backwards, changing a finished issue)."""


class IssueConflict(Exception):
    """Another administrator changed the issue first."""

    def __init__(self, current: dict):
        super().__init__("issue changed")
        self.current = current


def _utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value else None


# ── 인계·이슈 ────────────────────────────────────────────────────────


_ISSUE_COLUMNS = """
    i.issue_id, i.session_id, i.kind, i.status, i.reason, i.assignee_id, i.created_at,
    a.login_id,
    JSON_UNQUOTE(JSON_EXTRACT(s.requirements, '$._source.kind'))
"""
_ISSUE_FROM = """
    FROM issues i
    JOIN consultation_sessions s ON s.company_id=i.company_id AND s.session_id=i.session_id
    LEFT JOIN accounts a ON a.company_id=i.company_id AND a.account_id=i.assignee_id
"""


def _issue(row: tuple) -> dict:
    issue_id, session_id, kind, status, reason, assignee, created_at, login, traffic = row
    return {
        "issue_id": int(issue_id),
        "session_id": session_id,
        "kind": kind,
        "status": status,
        "reason": reason,
        "assignee_id": int(assignee) if assignee is not None else None,
        "assignee_label": login,
        "created_at": _utc(created_at),
        "traffic": traffic or "unknown",
    }


def list_issues(company_id: int, *, include_test: bool, open_only: bool) -> list[dict]:
    where = " WHERE i.company_id=%s" + _traffic(include_test)
    if open_only:
        where += " AND i.status<>'done'"
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT"
            + _ISSUE_COLUMNS
            + _ISSUE_FROM
            + where
            + " ORDER BY i.created_at DESC LIMIT 200",
            (company_id,),
        )
        return [_issue(row) for row in cursor.fetchall()]


def _read_issue(cursor, company_id: int, issue_id: int) -> dict | None:
    cursor.execute(
        "SELECT" + _ISSUE_COLUMNS + _ISSUE_FROM + " WHERE i.company_id=%s AND i.issue_id=%s",
        (company_id, issue_id),
    )
    row = cursor.fetchone()
    return _issue(row) if row else None


def update_issue(
    company_id: int,
    account_id: int,
    issue_id: int,
    *,
    expected_status: str,
    expected_assignee_id: int | None,
    status: str | None,
    assign: str | None,
) -> dict:
    """Move an issue forward or change who holds it. Raises IssueConflict on a stale view."""
    moves_back = status is not None and (
        status not in ISSUE_ORDER or ISSUE_ORDER.index(status) < ISSUE_ORDER.index(expected_status)
    )
    if moves_back:
        raise IssueTransitionError("이슈 상태는 앞으로만 바꿀 수 있습니다.")
    if expected_status == "done":
        raise IssueTransitionError("완료된 이슈는 바꿀 수 없습니다.")
    new_status = status or expected_status
    new_assignee = (
        account_id if assign == "self" else None if assign == "release" else expected_assignee_id
    )
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE issues SET status=%s, assignee_id=%s"
            " WHERE company_id=%s AND issue_id=%s AND status=%s AND assignee_id <=> %s",
            (
                new_status,
                new_assignee,
                company_id,
                issue_id,
                expected_status,
                expected_assignee_id,
            ),
        )
        changed = cursor.rowcount
        connection.commit()
        current = _read_issue(cursor, company_id, issue_id)
    if current is None:
        raise IssueNotFound
    if changed != 1 and (current["status"] != new_status or current["assignee_id"] != new_assignee):
        raise IssueConflict(current)
    return current


# ── 실행 기록 ────────────────────────────────────────────────────────


def list_runs(company_id: int, *, include_test: bool, status: str | None, limit: int) -> list[dict]:
    where = " WHERE r.company_id=%s" + _traffic(include_test)
    params: list[Any] = [company_id]
    if status:
        where += " AND r.status=%s"
        params.append(status)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT r.run_id, r.session_id, r.status, r.started_at, r.finished_at,"
            " (SELECT e.message FROM agent_events e WHERE e.company_id=r.company_id"
            "   AND e.session_id=r.session_id AND e.run_id=r.run_id AND e.type='run.started'"
            "   ORDER BY e.seq LIMIT 1),"
            " (SELECT e.team FROM agent_events e WHERE e.company_id=r.company_id"
            "   AND e.session_id=r.session_id AND e.run_id=r.run_id AND e.team IS NOT NULL"
            "   ORDER BY e.seq LIMIT 1),"
            " (SELECT e.message FROM agent_events e WHERE e.company_id=r.company_id"
            "   AND e.session_id=r.session_id AND e.run_id=r.run_id AND e.type='run.failed'"
            "   ORDER BY e.seq LIMIT 1),"
            " (SELECT JSON_UNQUOTE(JSON_EXTRACT(e.error, '$.retryable')) FROM agent_events e"
            "   WHERE e.company_id=r.company_id AND e.session_id=r.session_id"
            "   AND e.run_id=r.run_id AND e.type='run.failed' ORDER BY e.seq LIMIT 1)"
            " FROM workflow_runs r JOIN consultation_sessions s"
            " ON s.company_id=r.company_id AND s.session_id=r.session_id"
            + where
            + " ORDER BY r.started_at DESC LIMIT %s",
            (*params, limit),
        )
        rows = cursor.fetchall()
    runs = []
    for run_id, session_id, run_status, started, finished, label, team, failure, retry in rows:
        runs.append(
            {
                "run_id": run_id,
                "session_id": session_id,
                "status": run_status,
                "label": label or "실행",
                "team": team,
                "started_at": _utc(started),
                "finished_at": _utc(finished),
                "duration_ms": (
                    int((finished - started).total_seconds() * 1000) if finished else None
                ),
                "failure": failure,
                "system_failure": retry == "true",
            }
        )
    return runs


def _percentile(values: list[int], share: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(share * (len(ordered) - 1))))
    return ordered[index]


def team_stats(company_id: int, *, include_test: bool) -> dict:
    """Task counts, failures and durations per team over the last 7 days of recorded events."""
    since = (datetime.now(UTC) - STATS_WINDOW).replace(tzinfo=None)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.session_id, e.run_id, e.team, e.type, e.occurred_at"
            " FROM agent_events e JOIN consultation_sessions s"
            " ON s.company_id=e.company_id AND s.session_id=e.session_id"
            " WHERE e.company_id=%s AND e.occurred_at >= %s AND e.team IS NOT NULL"
            " AND e.type IN ('task.started','task.completed','task.failed')"
            + _traffic(include_test)
            + " ORDER BY e.session_id, e.seq LIMIT 20000",
            (company_id, since),
        )
        rows = cursor.fetchall()
    started: dict[tuple, datetime] = {}
    durations: dict[str, list[int]] = defaultdict(list)
    counts: Counter = Counter()
    failed: Counter = Counter()
    for session_id, run_id, team, kind, at in rows:
        key = (session_id, run_id, team)
        if kind == "task.started":
            started[key] = at
            counts[team] += 1
        elif key in started:
            durations[team].append(int((at - started.pop(key)).total_seconds() * 1000))
            if kind == "task.failed":
                failed[team] += 1
    teams = [
        {
            "team": team,
            "tasks": counts[team],
            "failed": failed[team],
            "finished": len(durations[team]),
            "p50_ms": _percentile(durations[team], 0.5),
            "p95_ms": _percentile(durations[team], 0.95),
        }
        for team in sorted(counts)
    ]
    return {"since": since.replace(tzinfo=UTC), "include_test": include_test, "teams": teams}


# ── 견적 ─────────────────────────────────────────────────────────────


def list_quotes(company_id: int, *, include_test: bool, limit: int) -> list[dict]:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT e.session_id, e.run_id, e.occurred_at, JSON_EXTRACT(e.artifact, '$.snapshot')"
            " FROM pc_quote_records e JOIN consultation_sessions s"
            " ON s.company_id=e.company_id AND s.session_id=e.session_id"
            " WHERE e.company_id=%s"
            " AND JSON_UNQUOTE(JSON_EXTRACT(e.artifact, '$.kind'))='quotation'"
            + _traffic(include_test)
            + " ORDER BY e.occurred_at DESC LIMIT %s",
            (company_id, limit),
        )
        rows = cursor.fetchall()
    quotes = []
    for session_id, run_id, at, snapshot in rows:
        data = _loads(snapshot) or {}
        validation = data.get("validation") or {}
        quotes.append(
            {
                "quote_id": data.get("quote_id") or "",
                "session_id": session_id,
                "run_id": run_id,
                "version": data.get("version") or 0,
                "status": data.get("status") or "DRAFT",
                "total_amount": data.get("total_amount") or 0,
                "items": len(data.get("items") or []),
                "validation_status": validation.get("status"),
                "workflow_status": validation.get("workflow_status"),
                "fees_applied": bool(data.get("fees_applied")),
                "recorded_at": _utc(at),
            }
        )
    return quotes


# ── 고객 반응 ────────────────────────────────────────────────────────

_BUDGET_BANDS = (
    (1_000_000, "100만 원 미만"),
    (2_000_000, "100~200만 원"),
    (3_000_000, "200~300만 원"),
    (None, "300만 원 이상"),
)


def _band(budget: int | None) -> str | None:
    if not budget:
        return None
    for limit, label in _BUDGET_BANDS:
        if limit is None or budget < limit:
            return label
    return None


def feedback_summary(company_id: int, *, include_test: bool) -> dict:
    """What recorded consultations say about demand and where they stop. Nothing is inferred."""
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT s.session_id, s.status, s.created_at, JSON_EXTRACT(s.requirements, '$.survey'),"
            " (SELECT e.message FROM agent_events e WHERE e.company_id=s.company_id"
            "   AND e.session_id=s.session_id AND e.type='run.started'"
            "   ORDER BY e.seq DESC LIMIT 1),"
            " (SELECT r.status FROM workflow_runs r WHERE r.company_id=s.company_id"
            "   AND r.session_id=s.session_id ORDER BY r.started_at DESC LIMIT 1),"
            " (SELECT COUNT(*) FROM pc_quote_records e WHERE e.company_id=s.company_id"
            "   AND e.session_id=s.session_id"
            "   AND JSON_UNQUOTE(JSON_EXTRACT(e.artifact, '$.kind'))='quotation')"
            " FROM consultation_sessions s WHERE s.company_id=%s"
            + _traffic(include_test)
            + " ORDER BY s.created_at DESC LIMIT 2000",
            (company_id,),
        )
        sessions = cursor.fetchall()
        cursor.execute(
            "SELECT i.kind, COUNT(*) FROM issues i JOIN consultation_sessions s"
            " ON s.company_id=i.company_id AND s.session_id=i.session_id"
            " WHERE i.company_id=%s" + _traffic(include_test) + " GROUP BY i.kind",
            (company_id,),
        )
        issue_kinds = [{"value": kind, "count": int(count)} for kind, count in cursor.fetchall()]
    purposes: Counter = Counter()
    modes: Counter = Counter()
    budgets: Counter = Counter()
    stopped: Counter = Counter()
    with_quote = confirmed = without_survey = 0
    first = None
    for _sid, status, created, survey, last_label, last_run, quote_events in sessions:
        first = created if first is None or created < first else first
        survey = _loads(survey)
        if survey:
            purposes.update(survey.get("purposes") or [])
            if survey.get("mode"):
                modes[survey["mode"]] += 1
            band = _band(survey.get("budget"))
            if band:
                budgets[band] += 1
        else:
            without_survey += 1
        if status == "quote_confirmed":
            confirmed += 1
        elif int(quote_events or 0) > 0:
            with_quote += 1
        if status != "quote_confirmed":
            stage = last_label or "설문 전"
            stopped[f"{stage} · {'실패' if last_run == 'failed' else '대기'}"] += 1

    def counts(counter: Counter) -> list[dict]:
        return [{"value": value, "count": count} for value, count in counter.most_common()]

    return {
        "include_test": include_test,
        "sessions": len(sessions),
        "recorded_since": _utc(first),
        "without_survey": without_survey,
        "purposes": counts(purposes),
        "modes": counts(modes),
        "budget_bands": counts(budgets),
        "quoted_not_confirmed": with_quote,
        "confirmed": confirmed,
        "stopped_at": counts(stopped)[:12],
        "issue_kinds": issue_kinds,
        # 고객이 직접 남기는 평가는 아직 받지 않는다. 화면은 '미수집'으로 보인다.
        "satisfaction": None,
        "uncollected": [
            "고객 만족도 평가",
            "추천을 고르지 않은 이유",
            "견적 수정 요청 사유",
            "결제로 이어졌는지",
        ],
    }
