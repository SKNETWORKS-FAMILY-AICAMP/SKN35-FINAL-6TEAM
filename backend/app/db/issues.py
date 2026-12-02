"""Maintain PC issue state and its append-only, company-scoped history."""

import json
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from hashlib import sha256

from app.core.clock import utcnow
from app.db.accounts import GUEST_LOGIN
from app.db.connection import get_connection

_STATUSES = frozenset({"received", "classified", "working", "done"})
_MAX_ID = 2**64 - 1
_HISTORY_FIELDS = (
    "seq,actor_id,previous_status,status,previous_assignee_id,assignee_id,note,created_at"
)


class _Assignment(Enum):
    UNCHANGED = "unchanged"


class IssueNotFound(LookupError):
    """The company does not have the requested issue."""


class IssueActorNotAllowed(PermissionError):
    """The actor is not an eligible staff account for the company."""


class IssueHistoryConflict(ValueError):
    """The idempotency key was already used for different input."""


@dataclass(frozen=True)
class IssueHistoryEntry:
    seq: int
    actor_id: int
    previous_status: str
    status: str
    previous_assignee_id: int | None
    assignee_id: int | None
    note: str | None
    created_at: datetime


@dataclass(frozen=True)
class IssueHistoryPage:
    items: list[IssueHistoryEntry]
    next_after: int | None


def _check_ids(*ids: int) -> None:
    if any(type(value) is not int or not 1 <= value <= _MAX_ID for value in ids):
        raise ValueError("기업, 이슈와 계정 ID는 양수여야 합니다.")


def _staff(cursor, company_id, actor_id, assignee_id=None, *, lock=False) -> set[int]:
    cursor.execute(
        "SELECT account_id FROM accounts WHERE company_id=%s AND account_id IN (%s,%s) "
        "AND CAST(role AS BINARY) IN ('staff','admin') AND LOWER(login_id)<>%s "
        "ORDER BY account_id" + (" FOR UPDATE" if lock else ""),
        (company_id, actor_id, assignee_id, GUEST_LOGIN),
    )
    eligible = {row["account_id"] for row in cursor.fetchall()}
    if actor_id not in eligible:
        raise IssueActorNotAllowed("이 기업의 직원 또는 관리자만 이슈를 처리할 수 있습니다.")
    return eligible


def _issue(cursor, company_id, issue_id, *, lock=False):
    cursor.execute(
        "SELECT status,assignee_id FROM issues WHERE company_id=%s AND issue_id=%s"
        + (" FOR UPDATE" if lock else ""),
        (company_id, issue_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise IssueNotFound("이 기업에서 해당 이슈를 찾을 수 없습니다.")
    return row


def _entry(row: dict) -> IssueHistoryEntry:
    return IssueHistoryEntry(**{**row, "created_at": row["created_at"].replace(tzinfo=UTC)})


def append_issue_history(
    company_id: int,
    issue_id: int,
    actor_id: int,
    *,
    idempotency_key: str,
    note: str | None = None,
    status: str | None = None,
    assignee_id: int | _Assignment | None = _Assignment.UNCHANGED,
) -> IssueHistoryEntry:
    """Record a note or state/assignment change, preserving the result for retries.

    Omit assignee_id to keep the current assignment. Pass None to clear it.
    A caller must authenticate actor_id before passing it to this repository.
    """
    _check_ids(company_id, issue_id, actor_id)
    if (
        not isinstance(idempotency_key, str)
        or not 8 <= len(idempotency_key) <= 80
        or not idempotency_key.isascii()
        or not idempotency_key.isprintable()
        or idempotency_key != idempotency_key.strip()
    ):
        raise ValueError("재시도 키는 양끝 공백 없는 8~80자의 ASCII 문자열이어야 합니다.")
    if note is not None and (not isinstance(note, str) or not note.strip() or len(note) > 2000):
        raise ValueError("메모는 공백을 제외한 내용이 있고 2,000자 이하여야 합니다.")
    if status is not None and (not isinstance(status, str) or status not in _STATUSES):
        raise ValueError("지원하지 않는 이슈 상태입니다.")
    update_assignment = assignee_id is not _Assignment.UNCHANGED
    requested_assignee = None if assignee_id is _Assignment.UNCHANGED else assignee_id
    if requested_assignee is not None:
        _check_ids(requested_assignee)
    request_hash = sha256(
        json.dumps([actor_id, note, status, update_assignment, requested_assignee]).encode()
    ).digest()

    scope = (company_id, issue_id)
    with closing(get_connection()) as connection, connection.cursor(dictionary=True) as cursor:
        # Explicitly use current reads on TiDB even if the session default is optimistic.
        cursor.execute("BEGIN /*T! PESSIMISTIC */")
        try:
            eligible = _staff(cursor, company_id, actor_id, requested_assignee, lock=True)
            previous = _issue(cursor, *scope, lock=True)
            cursor.execute(
                f"SELECT {_HISTORY_FIELDS},request_hash FROM issue_history "
                "WHERE company_id=%s AND issue_id=%s AND idempotency_key=%s FOR UPDATE",
                (*scope, idempotency_key),
            )
            prior_request = cursor.fetchone()
            if prior_request is not None:
                if prior_request.pop("request_hash") != request_hash:
                    raise IssueHistoryConflict("이미 다른 이슈 변경 요청에 사용된 키입니다.")
                entry = _entry(prior_request)
            else:
                if requested_assignee is not None and requested_assignee not in eligible:
                    raise ValueError("이 기업의 직원 또는 관리자만 담당자로 지정할 수 있습니다.")
                entry = _append(
                    cursor,
                    scope,
                    actor_id,
                    previous,
                    status or previous["status"],
                    requested_assignee if update_assignment else previous["assignee_id"],
                    note,
                    idempotency_key,
                    request_hash,
                )
            connection.commit()
            return entry
        except BaseException:
            connection.rollback()
            raise


def _append(cursor, scope, actor_id, previous, status, assignee_id, note, key, request_hash):
    changed = (status, assignee_id) != (previous["status"], previous["assignee_id"])
    if not changed and note is None:
        raise ValueError("이슈 상태나 담당자를 변경하거나 메모를 입력해 주세요.")

    cursor.execute(
        "SELECT seq FROM issue_history WHERE company_id=%s AND issue_id=%s "
        "ORDER BY seq DESC LIMIT 1 FOR UPDATE",
        scope,
    )
    latest = cursor.fetchone()
    seq = latest["seq"] + 1 if latest is not None else 1
    created_at = utcnow()
    if changed:
        cursor.execute(
            "UPDATE issues SET status=%s,assignee_id=%s WHERE company_id=%s AND issue_id=%s",
            (status, assignee_id, *scope),
        )
    cursor.execute(
        "INSERT INTO issue_history (company_id,issue_id,seq,actor_id,previous_status,status,"
        "previous_assignee_id,assignee_id,note,idempotency_key,request_hash,created_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            *scope,
            seq,
            actor_id,
            previous["status"],
            status,
            previous["assignee_id"],
            assignee_id,
            note,
            key,
            request_hash,
            created_at,
        ),
    )
    return IssueHistoryEntry(
        seq,
        actor_id,
        previous["status"],
        status,
        previous["assignee_id"],
        assignee_id,
        note,
        created_at.replace(tzinfo=UTC),
    )


def list_issue_history(
    company_id: int, issue_id: int, actor_id: int, *, after: int = 0, limit: int = 50
) -> IssueHistoryPage:
    """Read history in append order, with a per-issue sequence cursor."""
    _check_ids(company_id, issue_id, actor_id)
    if type(after) is not int or not 0 <= after <= _MAX_ID:
        raise ValueError("조회 커서는 0 이상의 정수여야 합니다.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("한 번에 이슈 이력을 1~100건 조회할 수 있습니다.")

    with closing(get_connection()) as connection, connection.cursor(dictionary=True) as cursor:
        _staff(cursor, company_id, actor_id)
        _issue(cursor, company_id, issue_id)
        cursor.execute(
            f"SELECT {_HISTORY_FIELDS} FROM issue_history "
            "WHERE company_id=%s AND issue_id=%s AND seq>%s ORDER BY seq LIMIT %s",
            (company_id, issue_id, after, limit + 1),
        )
        rows = cursor.fetchall()
    items = [_entry(row) for row in rows[:limit]]
    return IssueHistoryPage(items, items[-1].seq if len(rows) > limit else None)
