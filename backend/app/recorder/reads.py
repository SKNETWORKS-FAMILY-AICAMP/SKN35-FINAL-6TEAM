"""Administrator reads over recorded consultations. Every query is bound to one company."""

from __future__ import annotations

import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any

from app.db.connection import get_connection

KST = timedelta(hours=9)
SESSION_TTL = timedelta(hours=2)
LIVE_ONLY = " AND JSON_UNQUOTE(JSON_EXTRACT(s.requirements, '$._source.kind'))='live'"


def _today_start_utc(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    local = (now + KST).replace(hour=0, minute=0, second=0, microsecond=0)
    return (local - KST).replace(tzinfo=None)


def _loads(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _traffic(include_test: bool) -> str:
    return "" if include_test else LIVE_ONLY


def activity(status: str, last_run: str | None, last_at: datetime | None, now: datetime) -> str:
    """What the administrator should read from a session at a glance."""
    if status == "quote_confirmed":
        return "confirmed"
    if last_at is not None and now - last_at > SESSION_TTL:
        return "expired"
    if last_run == "failed":
        return "failed"
    if last_run == "running":
        return "running"
    if last_run in {"needs_input", "needs_revision", "completed"}:
        return "waiting"
    return "new"


_LIST_COLUMNS = """
    s.session_id, s.created_at, s.status, s.last_event_seq,
    JSON_UNQUOTE(JSON_EXTRACT(s.requirements, '$._source.kind')) AS traffic,
    JSON_EXTRACT(s.requirements, '$.survey') AS survey,
    (SELECT COUNT(*) FROM consultation_messages m
       WHERE m.company_id=s.company_id AND m.session_id=s.session_id) AS messages,
    (SELECT MAX(e.occurred_at) FROM agent_events e
       WHERE e.company_id=s.company_id AND e.session_id=s.session_id) AS last_at,
    (SELECT r.status FROM workflow_runs r
       WHERE r.company_id=s.company_id AND r.session_id=s.session_id
       ORDER BY r.started_at DESC LIMIT 1) AS last_run,
    (SELECT COUNT(*) FROM issues i
       WHERE i.company_id=s.company_id AND i.session_id=s.session_id AND i.status<>'done')
       AS open_issues,
    (SELECT JSON_EXTRACT(e.artifact, '$.snapshot') FROM pc_quote_records e
       WHERE e.company_id=s.company_id AND e.session_id=s.session_id
         AND JSON_UNQUOTE(JSON_EXTRACT(e.artifact, '$.kind'))='quotation'
       ORDER BY e.occurred_at DESC LIMIT 1) AS last_quote,
    (SELECT COUNT(*) FROM agent_events e
       WHERE e.company_id=s.company_id AND e.session_id=s.session_id) AS recorded_events
"""


def _survey_brief(survey: dict | None) -> dict | None:
    if not survey:
        return None
    return {
        "mode": survey.get("mode"),
        "budget": survey.get("budget"),
        "purposes": survey.get("purposes") or [],
    }


def _quote_brief(snapshot: dict | None) -> dict | None:
    if not snapshot:
        return None
    return {
        "quote_id": snapshot.get("quote_id"),
        "version": snapshot.get("version"),
        "status": snapshot.get("status"),
        "total_amount": snapshot.get("total_amount"),
        "items": len(snapshot.get("items") or []),
    }


def _list_row(row: tuple, now: datetime) -> dict:
    (
        session_id,
        created_at,
        status,
        last_event_seq,
        traffic,
        survey,
        messages,
        last_at,
        last_run,
        open_issues,
        last_quote,
        recorded_events,
    ) = row
    return {
        "session_id": session_id,
        "created_at": created_at.replace(tzinfo=UTC),
        "last_activity_at": (last_at or created_at).replace(tzinfo=UTC),
        "status": status,
        "activity": activity(status, last_run, last_at or created_at, now),
        "traffic": traffic or "unknown",
        "survey": _survey_brief(_loads(survey)),
        "messages": int(messages),
        "last_run_status": last_run,
        "open_issues": int(open_issues),
        "last_quote": _quote_brief(_loads(last_quote)),
        "missing_events": max(0, int(last_event_seq) - int(recorded_events)),
    }


def list_consultations(
    company_id: int,
    *,
    include_test: bool,
    before: tuple[datetime, str] | None,
    limit: int,
) -> dict:
    now = datetime.now(UTC).replace(tzinfo=None)
    where = " WHERE s.company_id=%s" + _traffic(include_test)
    params: list[Any] = [company_id]
    if before:
        where += " AND (s.created_at < %s OR (s.created_at = %s AND s.session_id < %s))"
        params += [before[0], before[0], before[1]]
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT"
            + _LIST_COLUMNS
            + " FROM consultation_sessions s"
            + where
            + " ORDER BY s.created_at DESC, s.session_id DESC LIMIT %s",
            (*params, limit + 1),
        )
        rows = cursor.fetchall()
    items = [_list_row(row, now) for row in rows[:limit]]
    last = rows[limit - 1] if len(rows) > limit else None
    return {
        "items": items,
        "next_before": (
            f"{last[1].replace(tzinfo=UTC).isoformat()}|{last[0]}" if last is not None else None
        ),
    }


def summary(company_id: int, *, include_test: bool) -> dict:
    today = _today_start_utc()
    traffic = _traffic(include_test)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*), COALESCE(SUM(s.created_at >= %s), 0) FROM consultation_sessions s"
            " WHERE s.company_id=%s" + traffic,
            (today, company_id),
        )
        total_sessions, today_sessions = cursor.fetchone()
        cursor.execute(
            "SELECT r.status, COUNT(*) FROM workflow_runs r JOIN consultation_sessions s"
            " ON s.company_id=r.company_id AND s.session_id=r.session_id"
            " WHERE r.company_id=%s AND r.started_at >= %s" + traffic + " GROUP BY r.status",
            (company_id, today),
        )
        runs = {status: int(count) for status, count in cursor.fetchall()}
        cursor.execute(
            "SELECT COALESCE(SUM(JSON_UNQUOTE(JSON_EXTRACT(e.error, '$.retryable'))='true'), 0),"
            " COUNT(*)"
            " FROM agent_events e JOIN consultation_sessions s"
            " ON s.company_id=e.company_id AND s.session_id=e.session_id"
            " WHERE e.company_id=%s AND e.type='run.failed' AND e.occurred_at >= %s" + traffic,
            (company_id, today),
        )
        system_failures, failures = cursor.fetchone()
        cursor.execute(
            "SELECT JSON_UNQUOTE(JSON_EXTRACT(e.artifact, '$.snapshot.status')), COUNT(*)"
            " FROM pc_quote_records e JOIN consultation_sessions s"
            " ON s.company_id=e.company_id AND s.session_id=e.session_id"
            " WHERE e.company_id=%s AND e.occurred_at >= %s"
            " AND JSON_UNQUOTE(JSON_EXTRACT(e.artifact, '$.kind'))='quotation'"
            + traffic
            + " GROUP BY 1",
            (company_id, today),
        )
        quotes = {status: int(count) for status, count in cursor.fetchall()}
        cursor.execute(
            "SELECT i.issue_id, i.session_id, i.kind, i.status, i.reason, i.created_at"
            " FROM issues i JOIN consultation_sessions s"
            " ON s.company_id=i.company_id AND s.session_id=i.session_id"
            " WHERE i.company_id=%s AND i.status<>'done'"
            + traffic
            + " ORDER BY i.created_at DESC LIMIT 20",
            (company_id,),
        )
        issues = [
            {
                "issue_id": int(issue_id),
                "session_id": session_id,
                "kind": kind,
                "status": status,
                "reason": reason,
                "created_at": created_at.replace(tzinfo=UTC),
            }
            for issue_id, session_id, kind, status, reason, created_at in cursor.fetchall()
        ]
        cursor.execute(
            "SELECT COUNT(*) FROM issues i JOIN consultation_sessions s"
            " ON s.company_id=i.company_id AND s.session_id=i.session_id"
            " WHERE i.company_id=%s AND i.status<>'done'" + traffic,
            (company_id,),
        )
        open_issues_total = int(cursor.fetchone()[0] or 0)
        cursor.execute(
            "SELECT r.session_id, r.run_id, COALESCE(r.finished_at, r.started_at), e.message,"
            " JSON_EXTRACT(e.error, '$.retryable')"
            " FROM workflow_runs r JOIN consultation_sessions s"
            " ON s.company_id=r.company_id AND s.session_id=r.session_id"
            " JOIN agent_events e ON e.company_id=r.company_id AND e.session_id=r.session_id"
            " AND e.run_id=r.run_id AND e.type='run.failed'"
            " WHERE r.company_id=%s AND r.status='failed' AND r.started_at >= %s"
            + traffic
            + " ORDER BY 3 DESC LIMIT 20",
            (company_id, today),
        )
        failed_runs = [
            {
                "session_id": session_id,
                "run_id": run_id,
                "at": at.replace(tzinfo=UTC),
                "message": message,
                "system": bool(_loads(retryable)),
            }
            for session_id, run_id, at, message, retryable in cursor.fetchall()
        ]
    return {
        "since": today.replace(tzinfo=UTC),
        "include_test": include_test,
        "sessions_total": int(total_sessions),
        "sessions_today": int(today_sessions),
        "runs_today": runs,
        "open_issues_total": open_issues_total,
        "failed_runs_today": int(failures),
        "system_failures_today": int(system_failures),
        "quotes_today": {
            "drafted": quotes.get("DRAFT", 0),
            "confirmed": quotes.get("CONFIRMED", 0),
        },
        "open_issues": issues,
        "failed_runs": failed_runs,
    }


def _events(cursor, company_id: int, session_id: str, after: int, limit: int) -> list[dict]:
    cursor.execute(
        "SELECT seq, run_id, team, type, status, occurred_at, message, error, artifact"
        " FROM agent_events WHERE company_id=%s AND session_id=%s AND seq > %s"
        " ORDER BY seq LIMIT %s",
        (company_id, session_id, after, limit),
    )
    events = []
    for seq, run_id, team, kind, status, at, message, error, artifact in cursor.fetchall():
        artifact = _loads(artifact)
        events.append(
            {
                "seq": int(seq),
                "run_id": run_id,
                "team": team,
                "type": kind,
                "status": status,
                "occurred_at": at.replace(tzinfo=UTC),
                "message": message,
                "error": _loads(error),
                "artifact_kind": artifact.get("kind") if artifact else None,
            }
        )
    return events


def events_after(company_id: int, session_id: str, after: int) -> list[dict] | None:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM consultation_sessions WHERE company_id=%s AND session_id=%s",
            (company_id, session_id),
        )
        if cursor.fetchone() is None:
            return None
        return _events(cursor, company_id, session_id, after, 500)


def consultation(
    company_id: int, session_id: str, *, shop_source: str, shop_company: int
) -> dict | None:
    now = datetime.now(UTC).replace(tzinfo=None)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT" + _LIST_COLUMNS + " FROM consultation_sessions s"
            " WHERE s.company_id=%s AND s.session_id=%s",
            (company_id, session_id),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        head = _list_row(row, now)
        survey = _loads(row[5])
        cursor.execute(
            "SELECT message_id, role, channel, content, created_at FROM consultation_messages"
            " WHERE company_id=%s AND session_id=%s ORDER BY created_at, message_id LIMIT 400",
            (company_id, session_id),
        )
        messages = [
            {
                "message_id": int(message_id),
                "author": "customer" if role == "user" else "ai" if role == "assistant" else role,
                "channel": channel,
                "content": content,
                "created_at": created_at.replace(tzinfo=UTC),
            }
            for message_id, role, channel, content, created_at in cursor.fetchall()
        ]
        cursor.execute(
            "SELECT run_id, status, started_at, finished_at FROM workflow_runs"
            " WHERE company_id=%s AND session_id=%s ORDER BY started_at, run_id",
            (company_id, session_id),
        )
        runs = [
            {
                "run_id": run_id,
                "status": status,
                "started_at": started.replace(tzinfo=UTC),
                "finished_at": finished.replace(tzinfo=UTC) if finished else None,
            }
            for run_id, status, started, finished in cursor.fetchall()
        ]
        events = _events(cursor, company_id, session_id, 0, 500)
        cursor.execute(
            "SELECT JSON_EXTRACT(artifact, '$.snapshot'), run_id, occurred_at FROM pc_quote_records"
            " WHERE company_id=%s AND session_id=%s"
            " AND JSON_UNQUOTE(JSON_EXTRACT(artifact, '$.kind'))='quotation' ORDER BY occurred_at",
            (company_id, session_id),
        )
        quotes = []
        for snapshot, run_id, at in cursor.fetchall():
            snapshot = _loads(snapshot) or {}
            quotes.append({**snapshot, "run_id": run_id, "recorded_at": at.replace(tzinfo=UTC)})
        part_ids = sorted(
            {
                int(item["part_id"])
                for quote in quotes
                for item in quote.get("items", [])
                if item.get("part_id") is not None
            }
        )
        current: dict[int, dict] = {}
        if part_ids and company_id == shop_company:
            marks = ",".join(["%s"] * len(part_ids))
            cursor.execute(
                "SELECT part_id, current_price, stock_quantity FROM parts"
                f" WHERE part_id IN ({marks}) AND specs->>'$._provenance.source'=%s",
                (*part_ids, shop_source),
            )
            current = {
                int(part_id): {
                    "current_price": int(price) if price is not None else None,
                    "stock_quantity": stock,
                }
                for part_id, price, stock in cursor.fetchall()
            }
        for quote in quotes:
            for item in quote.get("items", []):
                part_id = item.get("part_id")
                now_part = current.get(int(part_id), {}) if part_id is not None else {}
                item["current_price"] = now_part.get("current_price")
                item["current_stock"] = now_part.get("stock_quantity")
        cursor.execute(
            "SELECT run_id, check_type, verdict, severity, reason,"
            " JSON_UNQUOTE(JSON_EXTRACT(inputs, '$.quote_id')), created_at"
            " FROM validation_results WHERE company_id=%s AND session_id=%s"
            " ORDER BY validation_id LIMIT 400",
            (company_id, session_id),
        )
        validations = [
            {
                "run_id": run_id,
                "check_type": check_type,
                "verdict": verdict,
                "severity": severity,
                "reason": reason,
                "quote_id": quote_id if quote_id not in (None, "null") else None,
                "created_at": created_at.replace(tzinfo=UTC),
            }
            for run_id, check_type, verdict, severity, reason, quote_id, created_at in (
                cursor.fetchall()
            )
        ]
        cursor.execute(
            "SELECT issue_id, kind, status, reason, assignee_id, created_at FROM issues"
            " WHERE company_id=%s AND session_id=%s ORDER BY created_at",
            (company_id, session_id),
        )
        issues = [
            {
                "issue_id": int(issue_id),
                "session_id": session_id,
                "kind": kind,
                "status": status,
                "reason": reason,
                "assignee_id": int(assignee) if assignee is not None else None,
                "created_at": created_at.replace(tzinfo=UTC),
            }
            for issue_id, kind, status, reason, assignee, created_at in cursor.fetchall()
        ]
    return {
        **head,
        "survey_detail": survey,
        "messages_list": messages,
        "runs": runs,
        "events": events,
        "quotes": quotes,
        "validations": validations,
        "issues": issues,
    }
