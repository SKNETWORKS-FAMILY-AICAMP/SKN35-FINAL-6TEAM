"""Administrator operations routes through the running FastAPI app with fictional accounts."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api import pc_admin_auth as auth
from app.api.pc_admin import PREFIX
from app.domains.hardware.pc_consultation import catalog_health
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID, SHOP_SOURCE
from app.main import create_app
from app.recorder.writer import Writer

SESSION = f"{PREFIX}/session"
HEALTH = f"{PREFIX}/catalog/health"
WRITE = {"X-PC-Admin-Request": "1"}
LOGIN = {"login_id": "ops-test-admin", "password": "fictional-test-password"}
IDENTITY = auth.AdminIdentity(
    77, SHOP_COMPANY_ID, auth._credential_fingerprint(LOGIN["login_id"], "ops-test-hash")
)
HEALTH_DATA = {
    "checked_at": datetime(2026, 12, 1, 6, 0, tzinfo=UTC),
    "source": SHOP_SOURCE,
    "total": 3,
    "categories": [
        {
            "category": "gpu",
            "total": 3,
            "priced": 3,
            "stock_known": 2,
            "in_stock": 1,
            "with_image": 3,
            "reviewed": 0,
        }
    ],
    "price_status": [{"value": "test", "count": 3}],
    "data_status": [{"value": "unverified", "count": 3}],
    "price_basis": [{"value": "USD_FX_REFERENCE", "count": 3}],
    "revisions": [{"value": "abc", "count": 3}],
    "fx_date_min": "2026-11-06",
    "fx_date_max": "2026-11-06",
    "compatibility": [{"value": "SUPPORTED", "count": 5}],
}


@pytest.fixture
def client(monkeypatch):
    def authenticate(login_id, password):
        if login_id == LOGIN["login_id"] and password == LOGIN["password"]:
            return IDENTITY
        return None

    monkeypatch.setattr(auth, "authenticate", authenticate)
    monkeypatch.setattr(
        auth, "read_admin", lambda identity: "테스트 기업" if identity == IDENTITY else None
    )
    with TestClient(create_app(), base_url="https://testserver") as test_client:
        yield test_client


def login(client):
    assert client.post(SESSION, json=LOGIN, headers=WRITE).status_code == 200


def test_catalog_health_requires_admin_session(client, monkeypatch):
    called = []
    monkeypatch.setattr(catalog_health, "catalog_health", lambda *a: called.append(a))
    assert client.post("/api/pc-consult/sessions").status_code == 201
    response = client.get(HEALTH)
    assert response.status_code == 401
    assert called == []


def test_catalog_health_is_scoped_to_the_signed_in_admin(client, monkeypatch):
    calls = []

    def read(company_id, account_id):
        calls.append((company_id, account_id))
        return HEALTH_DATA

    monkeypatch.setattr(catalog_health, "catalog_health", read)
    login(client)
    response = client.get(HEALTH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["total"] == 3
    assert body["price_status"] == [{"value": "test", "count": 3}]
    assert calls == [(SHOP_COMPANY_ID, IDENTITY.account_id)]


def test_catalog_health_reports_db_failure_as_503(client, monkeypatch):
    def broken(*_):
        raise OSError("db down")

    monkeypatch.setattr(catalog_health, "catalog_health", broken)
    login(client)
    response = client.get(HEALTH)
    assert response.status_code == 503
    assert "db down" not in response.text


def test_removed_admin_cannot_read_catalog_health(client, monkeypatch):
    monkeypatch.setattr(catalog_health, "catalog_health", lambda *_: HEALTH_DATA)
    login(client)
    monkeypatch.setattr(auth, "read_admin", lambda identity: None)
    assert client.get(HEALTH).status_code == 403


def test_catalog_health_sql_binds_company_and_admin(monkeypatch):
    statements = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params):
            statements.append((sql, params))
            self._last = sql

        def fetchall(self):
            return []

        def fetchone(self):
            return (None, None)

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self):
            pass

    monkeypatch.setattr(catalog_health, "get_connection", Connection)
    catalog_health._cache.clear()
    result = catalog_health.catalog_health(SHOP_COMPANY_ID, 77)
    assert result["total"] == 0
    assert statements
    for sql, params in statements:
        assert "a.account_id=%s" in sql
        assert params[:4] == (SHOP_COMPANY_ID, SHOP_COMPANY_ID, 77, SHOP_SOURCE)


# ── 상담 기록 읽기 ────────────────────────────────────────────────────

SUMMARY = f"{PREFIX}/consultations/summary"
LIST = f"{PREFIX}/consultations"
SESSION_ID = "0a1b2c3d-0000-4000-8000-00000000abcd"
NOW = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
SUMMARY_DATA = {
    "since": NOW,
    "include_test": False,
    "sessions_total": 2,
    "sessions_today": 1,
    "runs_today": {"needs_input": 2},
    "open_issues_total": 0,
    "failed_runs_today": 0,
    "system_failures_today": 0,
    "quotes_today": {"drafted": 1, "confirmed": 0},
    "open_issues": [],
    "failed_runs": [],
}
ROW = {
    "session_id": SESSION_ID,
    "created_at": NOW,
    "last_activity_at": NOW,
    "status": "active",
    "activity": "waiting",
    "traffic": "live",
    "survey": {"mode": "new", "budget": 1_500_000, "purposes": ["gaming"]},
    "messages": 2,
    "last_run_status": "needs_input",
    "open_issues": 0,
    "last_quote": None,
    "missing_events": 0,
}


def test_consultation_reads_require_admin(client, monkeypatch):
    from app.recorder import reads

    monkeypatch.setattr(reads, "summary", lambda *a, **k: SUMMARY_DATA)
    for path in (SUMMARY, LIST, f"{LIST}/{SESSION_ID}", f"{LIST}/{SESSION_ID}/events"):
        assert client.get(path).status_code == 401, path


def test_summary_hides_test_traffic_by_default_and_reports_recorder(client, monkeypatch):
    from app.recorder import reads

    calls = []
    monkeypatch.setattr(
        reads, "summary", lambda company_id, **k: calls.append((company_id, k)) or SUMMARY_DATA
    )
    login(client)
    body = client.get(SUMMARY).json()
    assert calls == [(SHOP_COMPANY_ID, {"include_test": False})]
    assert body["recorder"]["enabled"] in (True, False)
    client.get(SUMMARY, params={"include_test": "true"})
    assert calls[-1] == (SHOP_COMPANY_ID, {"include_test": True})


def test_admin_reads_queue_and_gaps_from_the_consultation_writer(client, monkeypatch):
    from app.recorder import reads

    writer = Writer(traffic="live", start_thread=False, maxsize=1)
    monkeypatch.setattr(client.app.state, "pc_recorder", writer)
    monkeypatch.setattr(reads, "summary", lambda *args, **kwargs: SUMMARY_DATA)

    def consultation(company_id, session_id, **kwargs):
        assert company_id == SHOP_COMPANY_ID
        return {
            **ROW,
            "session_id": session_id,
            "survey_detail": None,
            "messages_list": [],
            "runs": [],
            "events": [],
            "quotes": [],
            "validations": [],
            "issues": [],
        }

    monkeypatch.setattr(reads, "consultation", consultation)
    first = client.post("/api/pc-consult/sessions")
    dropped = client.post("/api/pc-consult/sessions")
    assert first.status_code == dropped.status_code == 201
    login(client)

    summary = client.get(SUMMARY).json()["recorder"]
    assert summary["enabled"] is True
    assert summary["traffic"] == "live"
    assert summary["queued"] == summary["dropped"] == summary["sessions_with_gaps"] == 1
    for session, expected_gap in ((first, False), (dropped, True)):
        session_id = session.json()["session_id"]
        assert client.get(f"{LIST}/{session_id}").json()["recorder_gap"] is expected_gap


def test_list_parses_cursor_and_scopes_company(client, monkeypatch):
    from app.recorder import reads

    calls = []

    def listing(company_id, **kwargs):
        calls.append((company_id, kwargs))
        return {"items": [ROW], "next_before": None}

    monkeypatch.setattr(reads, "list_consultations", listing)
    login(client)
    response = client.get(LIST, params={"before": f"{NOW.isoformat()}|{SESSION_ID}", "limit": 5})
    assert response.status_code == 200
    assert response.json()["items"][0]["activity"] == "waiting"
    company_id, kwargs = calls[0]
    assert company_id == SHOP_COMPANY_ID
    assert kwargs["before"] == (NOW.replace(tzinfo=None), SESSION_ID) and kwargs["limit"] == 5
    assert client.get(LIST, params={"before": "not-a-cursor"}).status_code == 422


def test_detail_404_and_rejects_non_uuid(client, monkeypatch):
    from app.recorder import reads

    monkeypatch.setattr(reads, "consultation", lambda *a, **k: None)
    monkeypatch.setattr(reads, "events_after", lambda *a, **k: None)
    login(client)
    assert client.get(f"{LIST}/{SESSION_ID}").status_code == 404
    assert client.get(f"{LIST}/{SESSION_ID}/events").status_code == 404
    assert client.get(f"{LIST}/not-a-session").status_code == 422


def test_every_consultation_query_is_bound_to_the_company(monkeypatch):
    from app.recorder import reads

    statements = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params):
            statements.append((" ".join(sql.split()), params))

        def fetchall(self):
            return []

        def fetchone(self):
            return (
                (0, 0)
                if statements[-1][0].startswith("SELECT COUNT") or "SUM(" in statements[-1][0]
                else None
            )

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self):
            pass

    monkeypatch.setattr(reads, "get_connection", Connection)
    reads.summary(4242, include_test=False)
    reads.list_consultations(4242, include_test=True, before=None, limit=5)
    reads.consultation(4242, SESSION_ID, shop_source=SHOP_SOURCE, shop_company=SHOP_COMPANY_ID)
    reads.events_after(4242, SESSION_ID, 0)
    assert statements
    for sql, params in statements:
        assert "company_id=%s" in sql, sql
        assert 4242 in params, sql
    live_only = [sql for sql, _ in statements if "_source.kind" in sql]
    assert live_only, "summary must filter test traffic by default"


def test_activity_reads_expiry_before_waiting():
    from app.recorder.reads import activity

    now = datetime(2026, 12, 1, 12, 0)
    assert activity("quote_confirmed", "completed", now, now) == "confirmed"
    assert activity("active", "needs_input", datetime(2026, 12, 1, 9, 0), now) == "expired"
    assert activity("active", "failed", now, now) == "failed"
    assert activity("active", "needs_input", now, now) == "waiting"
    assert activity("active", None, now, now) == "new"
