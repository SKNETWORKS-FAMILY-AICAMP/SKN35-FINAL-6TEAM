"""Issue handling, runs, team stats, quotes and feedback reads. Fictional accounts, fake DB."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.api import pc_admin_auth as auth
from app.api.pc_admin import PREFIX
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID
from app.main import create_app
from app.recorder import ops

WRITE = {"X-PC-Admin-Request": "1"}
LOGIN = {"login_id": "ops-issue-admin", "password": "fictional-test-password"}
IDENTITY = auth.AdminIdentity(
    88, SHOP_COMPANY_ID, auth._credential_fingerprint(LOGIN["login_id"], "ops-issue-hash")
)
NOW = datetime(2026, 12, 1, 6, 0)
ISSUE = {
    "issue_id": 5,
    "session_id": "0a1b2c3d-0000-4000-8000-00000000abcd",
    "kind": "system_failure",
    "status": "received",
    "reason": "상담 서버가 응답하지 않았습니다.",
    "assignee_id": None,
    "assignee_label": None,
    "created_at": NOW,
    "traffic": "test",
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(
        auth,
        "authenticate",
        lambda login_id, password: IDENTITY if password == LOGIN["password"] else None,
    )
    monkeypatch.setattr(auth, "read_admin", lambda identity: "테스트 기업")
    with TestClient(create_app(), base_url="https://testserver") as test_client:
        assert test_client.post(f"{PREFIX}/session", json=LOGIN, headers=WRITE).status_code == 200
        yield test_client


class FakeDb:
    """Records SQL. Answers the issue read-back with a configurable row."""

    def __init__(self, rows=None, rowcount=1, current=None, results=None):
        self.statements = []
        self.rows = rows or []
        # 조회마다 다른 결과가 필요하면 results 에 순서대로 둔다.
        self.results = list(results) if results is not None else None
        self.rowcount = rowcount
        self.current = current

    def connect(self):
        db = self

        class Cursor:
            rowcount = 0

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=()):
                db.statements.append((" ".join(sql.split()), params))
                self.rowcount = db.rowcount

            def fetchall(self):
                if db.results is not None:
                    return db.results.pop(0) if db.results else []
                return db.rows

            def fetchone(self):
                return db.current

        class Connection:
            def cursor(self):
                return Cursor()

            def commit(self):
                pass

            def close(self):
                pass

        return Connection()


def _issue_row(status="received", assignee=None):
    return (5, ISSUE["session_id"], "system_failure", status, "사유", assignee, NOW, None, "test")


def test_issue_routes_require_admin_and_write_header(client, monkeypatch):
    monkeypatch.setattr(ops, "update_issue", lambda *a, **k: ISSUE)
    body = {"expected_status": "received", "expected_assignee_id": None, "assign": "self"}
    assert client.patch(f"{PREFIX}/issues/5", json=body).status_code == 403
    assert client.patch(f"{PREFIX}/issues/5", json=body, headers=WRITE).status_code == 200
    client.delete(f"{PREFIX}/session", headers=WRITE)
    assert client.get(f"{PREFIX}/issues").status_code == 401


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ops.IssueConflict({}), 409),
        (ops.IssueNotFound(), 404),
        (ops.IssueTransitionError("뒤로"), 422),
    ],
)
def test_issue_errors_map_to_status_codes(client, monkeypatch, error, code):
    def fail(*_a, **_k):
        raise error

    monkeypatch.setattr(ops, "update_issue", fail)
    body = {"expected_status": "received", "expected_assignee_id": None, "status": "working"}
    response = client.patch(f"{PREFIX}/issues/5", json=body, headers=WRITE)
    assert response.status_code == code
    assert response.headers["cache-control"] == "no-store"


def test_update_issue_binds_company_and_the_view_the_admin_saw(monkeypatch):
    db = FakeDb(rowcount=1, current=_issue_row("received", 88))
    monkeypatch.setattr(ops, "get_connection", db.connect)
    result = ops.update_issue(
        SHOP_COMPANY_ID,
        88,
        5,
        expected_status="received",
        expected_assignee_id=None,
        status=None,
        assign="self",
    )
    assert result["assignee_id"] == 88
    sql, params = db.statements[0]
    assert "assignee_id <=> %s" in sql and "status=%s" in sql
    assert params == ("received", 88, SHOP_COMPANY_ID, 5, "received", None)


def test_update_issue_reports_a_conflict_when_someone_else_changed_it(monkeypatch):
    db = FakeDb(rowcount=0, current=_issue_row("working", 99))
    monkeypatch.setattr(ops, "get_connection", db.connect)
    with pytest.raises(ops.IssueConflict):
        ops.update_issue(
            SHOP_COMPANY_ID,
            88,
            5,
            expected_status="received",
            expected_assignee_id=None,
            status=None,
            assign="self",
        )


def test_update_issue_only_moves_forward(monkeypatch):
    monkeypatch.setattr(ops, "get_connection", FakeDb().connect)
    with pytest.raises(ops.IssueTransitionError):
        ops.update_issue(
            SHOP_COMPANY_ID,
            88,
            5,
            expected_status="working",
            expected_assignee_id=88,
            status="received",
            assign=None,
        )
    with pytest.raises(ops.IssueTransitionError):
        ops.update_issue(
            SHOP_COMPANY_ID,
            88,
            5,
            expected_status="done",
            expected_assignee_id=88,
            status="done",
            assign="release",
        )


def test_every_operations_query_is_bound_to_the_company(monkeypatch):
    db = FakeDb()
    monkeypatch.setattr(ops, "get_connection", db.connect)
    ops.list_issues(4242, include_test=False, open_only=True)
    ops.list_runs(4242, include_test=False, status="failed", limit=5)
    ops.team_stats(4242, include_test=True)
    ops.list_quotes(4242, include_test=False, limit=5)
    ops.feedback_summary(4242, include_test=False)
    assert len(db.statements) == 6
    for sql, params in db.statements:
        assert "company_id=%s" in sql, sql
        assert 4242 in params, sql
    live_filters = [sql for sql, _ in db.statements if "_source.kind" in sql]
    assert len(live_filters) == 5  # team_stats asked for test traffic too


def test_team_stats_measures_task_durations(monkeypatch):
    def at(second):
        return datetime(2026, 12, 1, 6, 0, second)

    rows = [
        ("s", "r1", "design", "task.started", at(0)),
        ("s", "r1", "design", "task.completed", at(10)),
        ("s", "r2", "design", "task.started", at(20)),
        ("s", "r2", "design", "task.failed", at(22)),
        ("s", "r3", "validation", "task.started", at(30)),
        ("s", "r3", "validation", "task.completed", at(31)),
    ]
    monkeypatch.setattr(ops, "get_connection", FakeDb(rows=rows).connect)
    stats = {team["team"]: team for team in ops.team_stats(1, include_test=True)["teams"]}
    assert stats["design"]["tasks"] == 2 and stats["design"]["failed"] == 1
    assert stats["design"]["p50_ms"] in (2000, 10000) and stats["design"]["p95_ms"] == 10000
    assert stats["validation"]["p50_ms"] == 1000


def test_feedback_summary_counts_only_what_was_recorded(monkeypatch):
    survey = '{"mode": "new", "budget": 1800000, "purposes": ["gaming", "video"]}'
    rows = [
        ("a", "active", NOW, survey, "부품 후보 조회", "needs_input", 0),
        ("b", "quote_confirmed", NOW, survey, "견적 재검증 및 승인", "completed", 2),
        ("c", "active", NOW, None, None, None, 0),
    ]
    monkeypatch.setattr(
        ops, "get_connection", FakeDb(results=[rows, [("system_failure", 1)]]).connect
    )
    data = ops.feedback_summary(1, include_test=True)
    assert data["sessions"] == 3 and data["without_survey"] == 1 and data["confirmed"] == 1
    assert {"value": "gaming", "count": 2} in data["purposes"]
    assert {"value": "100~200만 원", "count": 2} in data["budget_bands"]
    assert data["satisfaction"] is None and data["uncollected"]
