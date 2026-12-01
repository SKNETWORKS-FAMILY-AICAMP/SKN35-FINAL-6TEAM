"""Furniture catalog coverage for its administrator. Fictional identity, fake DB."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import interior_admin, interior_admin_ops, pc_admin_auth
from app.domains.interior import catalog_health

HEALTH = "/api/interior-admin/catalog/health"
IDENTITY = pc_admin_auth.AdminIdentity(11, interior_admin.INTERIOR_COMPANY_ID, "fingerprint")


def _app(identity=IDENTITY):
    app = FastAPI()
    app.state.interior_admin_sessions = pc_admin_auth.AdminSessions()
    app.include_router(interior_admin_ops.router)
    if identity is not None:
        app.dependency_overrides[interior_admin._require_inventory_admin] = lambda: identity
    return app


def test_catalog_health_requires_a_furniture_admin():
    with TestClient(_app(identity=None), base_url="https://testserver") as client:
        assert client.get(HEALTH).status_code == 401


def test_catalog_health_is_scoped_to_the_admin(monkeypatch):
    calls = []

    def read(company_id, account_id):
        calls.append((company_id, account_id))
        return {
            "checked_at": "2026-12-01T00:00:00Z",
            "source": catalog_health.SOURCE,
            "total": 0,
            "categories": [],
            "price_status": [],
            "data_status": [],
            "price_basis": [],
            "revisions": [],
            "fx_date_min": None,
            "fx_date_max": None,
            "compatibility": [],
        }

    monkeypatch.setattr(catalog_health, "catalog_health", read)
    with TestClient(_app(), base_url="https://testserver") as client:
        response = client.get(HEALTH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert calls == [(interior_admin.INTERIOR_COMPANY_ID, 11)]


def test_catalog_health_sql_uses_the_catalog_scope(monkeypatch):
    statements = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, params):
            statements.append((sql, params))

        def fetchall(self):
            return [("wardrobe", 3, 3, 3, 2, 3)]

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self):
            pass

    monkeypatch.setattr(catalog_health, "get_connection", Connection)
    catalog_health._cache.clear()
    data = catalog_health.catalog_health(4242, 11)
    sql, params = statements[0]
    assert "FROM buildwise_interior.catalog_items" in sql and "a.account_id=%s" in sql
    assert params == (4242, interior_admin.INTERIOR_COMPANY_ID, 11)
    assert data["total"] == 3 and data["categories"][0]["in_stock"] == 2
    assert data["fx_date_max"] == catalog_health.FX_DATE
    assert data["categories"][0]["reviewed"] is None
    assert data["provenance_note"]
