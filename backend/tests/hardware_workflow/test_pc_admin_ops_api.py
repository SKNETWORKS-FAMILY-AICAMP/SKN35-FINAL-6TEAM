"""Administrator operations routes through the running FastAPI app with fictional accounts."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api import pc_admin_auth as auth
from app.api.pc_admin import PREFIX
from app.domains.hardware.pc_consultation import catalog_health
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID, SHOP_SOURCE
from app.main import create_app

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
