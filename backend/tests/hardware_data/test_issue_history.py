"""Issue state, history and authorization at the repository boundary."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, call

import pytest
from mysql.connector import IntegrityError

from app.db import issues

COMPANY_ID = 11
ISSUE_ID = 22
ACTOR_ID = 33
ASSIGNEE_ID = 44
KEY = "issue-request-1"
CREATED_AT = datetime(2026, 12, 1, 2, 3, 4, 5)


@pytest.fixture
def db(monkeypatch):
    connection = MagicMock()
    cursor = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.fetchall.return_value = [{"account_id": ACTOR_ID}, {"account_id": ASSIGNEE_ID}]
    monkeypatch.setattr(issues, "get_connection", lambda: connection)
    monkeypatch.setattr(issues, "utcnow", lambda: CREATED_AT)
    return connection, cursor


def _query(cursor, prefix):
    return next(
        recorded.args
        for recorded in cursor.execute.call_args_list
        if recorded.args[0].startswith(prefix)
    )


def _row(seq):
    return {
        "seq": seq,
        "actor_id": ACTOR_ID,
        "previous_status": "working",
        "status": "working",
        "previous_assignee_id": ASSIGNEE_ID,
        "assignee_id": ASSIGNEE_ID,
        "note": "상담 내용 확인",
        "created_at": CREATED_AT,
    }


def test_state_assignment_and_history_are_saved_together_with_company_scope(db):
    connection, cursor = db
    cursor.fetchone.side_effect = ({"status": "received", "assignee_id": None}, None, {"seq": 3})

    entry = issues.append_issue_history(
        COMPANY_ID,
        ISSUE_ID,
        ACTOR_ID,
        idempotency_key=KEY,
        note="상담 내용 확인",
        status="working",
        assignee_id=ASSIGNEE_ID,
    )

    assert cursor.execute.call_args_list[0] == call("BEGIN /*T! PESSIMISTIC */")
    query, params = _query(cursor, "SELECT account_id")
    assert "company_id=%s" in query and "FOR UPDATE" in query
    assert "('staff','admin')" in query and "LOWER(login_id)<>%s" in query
    assert params == (COMPANY_ID, ACTOR_ID, ASSIGNEE_ID, "system:pc-guest")
    query, params = _query(cursor, "SELECT status")
    assert "company_id=%s AND issue_id=%s FOR UPDATE" in query
    assert params == (COMPANY_ID, ISSUE_ID)
    assert _query(cursor, "UPDATE issues")[1] == ("working", ASSIGNEE_ID, COMPANY_ID, ISSUE_ID)
    assert _query(cursor, "INSERT INTO issue_history")[1][:10] == (
        COMPANY_ID,
        ISSUE_ID,
        4,
        ACTOR_ID,
        "received",
        "working",
        None,
        ASSIGNEE_ID,
        "상담 내용 확인",
        KEY,
    )
    assert entry == issues.IssueHistoryEntry(
        4,
        ACTOR_ID,
        "received",
        "working",
        None,
        ASSIGNEE_ID,
        "상담 내용 확인",
        CREATED_AT.replace(tzinfo=UTC),
    )
    connection.commit.assert_called_once_with()
    connection.rollback.assert_not_called()


@pytest.mark.parametrize("clear_assignment", [False, True])
def test_note_and_explicit_clear_treat_assignment_differently(db, clear_assignment):
    _, cursor = db
    cursor.fetchone.side_effect = ({"status": "working", "assignee_id": ASSIGNEE_ID}, None, None)
    changes = {"assignee_id": None} if clear_assignment else {}

    entry = issues.append_issue_history(
        COMPANY_ID, ISSUE_ID, ACTOR_ID, idempotency_key=KEY, note="확인", **changes
    )

    assert entry.seq == 1
    assert entry.previous_assignee_id == ASSIGNEE_ID
    assert entry.assignee_id == (None if clear_assignment else ASSIGNEE_ID)
    assert any(c.args[0].startswith("UPDATE issues") for c in cursor.execute.call_args_list) == (
        clear_assignment
    )


def test_retry_returns_original_entry_after_further_changes(db):
    connection, cursor = db
    cursor.fetchone.side_effect = ({"status": "working", "assignee_id": ASSIGNEE_ID}, None, None)
    request = {"idempotency_key": KEY, "note": "상담 내용 확인"}
    original = issues.append_issue_history(COMPANY_ID, ISSUE_ID, ACTOR_ID, **request)
    request_hash = _query(cursor, "INSERT INTO issue_history")[1][10]
    cursor.reset_mock()

    cursor.fetchone.side_effect = (
        {"status": "done", "assignee_id": None},
        {**_row(1), "request_hash": request_hash},
    )
    replay = issues.append_issue_history(COMPANY_ID, ISSUE_ID, ACTOR_ID, **request)

    assert replay == original
    assert all(c.args[0].startswith(("BEGIN", "SELECT")) for c in cursor.execute.call_args_list)
    assert _query(cursor, "SELECT seq,actor_id")[1] == (COMPANY_ID, ISSUE_ID, KEY)

    cursor.fetchone.side_effect = (
        {"status": "done", "assignee_id": None},
        {**_row(1), "request_hash": request_hash},
    )
    with pytest.raises(issues.IssueHistoryConflict):
        issues.append_issue_history(
            COMPANY_ID, ISSUE_ID, ACTOR_ID, idempotency_key=KEY, note="다른 메모"
        )
    assert connection.commit.call_count == 2
    connection.rollback.assert_called_once_with()


def test_history_insert_failure_rolls_back_issue_update(db):
    connection, cursor = db
    cursor.fetchone.side_effect = ({"status": "received", "assignee_id": None}, None, None)

    def reject_history(query, params=None):
        if query.startswith("INSERT INTO issue_history"):
            raise IntegrityError("test history constraint")

    cursor.execute.side_effect = reject_history
    with pytest.raises(IntegrityError):
        issues.append_issue_history(
            COMPANY_ID, ISSUE_ID, ACTOR_ID, idempotency_key=KEY, status="done"
        )

    _query(cursor, "UPDATE issues")
    connection.rollback.assert_called_once_with()
    connection.commit.assert_not_called()


def test_cross_company_or_reserved_accounts_do_not_reach_issue_history(db):
    connection, cursor = db
    cursor.fetchall.return_value = []

    with pytest.raises(issues.IssueActorNotAllowed):
        issues.append_issue_history(
            COMPANY_ID, ISSUE_ID, ACTOR_ID, idempotency_key=KEY, note="test"
        )

    assert cursor.execute.call_count == 2
    cursor.fetchone.assert_not_called()
    connection.rollback.assert_called_once_with()


def test_assignee_and_issue_must_be_in_company(db):
    connection, cursor = db
    cursor.fetchall.return_value = [{"account_id": ACTOR_ID}]
    cursor.fetchone.side_effect = ({"status": "working", "assignee_id": None}, None)
    with pytest.raises(ValueError, match="담당자"):
        issues.append_issue_history(
            COMPANY_ID, ISSUE_ID, ACTOR_ID, idempotency_key=KEY, assignee_id=ASSIGNEE_ID
        )

    cursor.fetchone.side_effect = None
    cursor.fetchone.return_value = None
    with pytest.raises(issues.IssueNotFound):
        issues.list_issue_history(COMPANY_ID, ISSUE_ID, ACTOR_ID)

    connection.commit.assert_not_called()


def test_history_is_paginated_by_the_scoped_sequence(db):
    _, cursor = db
    cursor.fetchone.return_value = {"status": "working", "assignee_id": ASSIGNEE_ID}
    cursor.fetchall.side_effect = ([{"account_id": ACTOR_ID}], [_row(3), _row(4)])

    page = issues.list_issue_history(COMPANY_ID, ISSUE_ID, ACTOR_ID, after=2, limit=1)

    assert [item.seq for item in page.items] == [3]
    assert page.next_after == 3
    query, params = _query(cursor, "SELECT seq,actor_id")
    assert "company_id=%s AND issue_id=%s AND seq>%s ORDER BY seq LIMIT %s" in query
    assert params == (COMPANY_ID, ISSUE_ID, 2, 2)
