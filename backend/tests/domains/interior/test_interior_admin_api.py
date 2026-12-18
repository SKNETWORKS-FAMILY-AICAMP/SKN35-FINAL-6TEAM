from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import interior_admin, pc_admin, pc_admin_auth
from app.domains.interior import admin_inventory

_SESSION = "/api/interior-admin/session"
_WRITE_HEADERS = {"X-Interior-Admin-Request": "1"}
_LOGIN = {"login_id": "furniture-fixture-admin", "password": "a-furniture-fixture-password"}


@pytest.fixture(scope="module")
def fixture_password_hash():
    return pc_admin_auth.hash_password(_LOGIN["password"])


@pytest.fixture
def interior_client(monkeypatch, fixture_password_hash):
    account = {
        "role": "admin",
        "login_id": _LOGIN["login_id"],
        "password_hash": fixture_password_hash,
    }
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value

    def execute(query, parameters):
        assert "FROM buildwise_interior.accounts" in query
        assert "JOIN buildwise_interior.companies" in query
        assert "CAST(c.domain_id AS BINARY)='interior'" in query
        assert parameters[0] == interior_admin.INTERIOR_COMPANY_ID
        if query.startswith("SELECT a.account_id"):
            cursor.fetchone.return_value = (
                (11, account["role"], account["password_hash"])
                if parameters[1] == account["login_id"]
                else None
            )
        else:
            assert "FROM buildwise_interior.catalog_items" in query
            assert "i.company_id=c.company_id" in query
            assert "CAST(a.role AS BINARY)='admin'" in query
            assert parameters[1] == 11
            cursor.fetchone.return_value = (
                ("가구 테스트 기업", 7, account["login_id"], account["password_hash"])
                if account["role"] == "admin"
                else None
            )

    cursor.execute.side_effect = execute
    monkeypatch.setattr(interior_admin, "get_connection", lambda: connection)
    app = FastAPI()
    app.state.interior_admin_sessions = pc_admin_auth.AdminSessions()
    app.state.pc_admin_sessions = pc_admin_auth.AdminSessions()
    app.include_router(interior_admin.router)
    app.include_router(pc_admin.router)
    with TestClient(app, base_url="https://testserver") as client:
        yield client, account


def test_furniture_admin_sees_scoped_catalog_and_can_log_out(interior_client):
    client, _ = interior_client
    assert client.get(_SESSION).status_code == 401
    response = client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS)
    assert response.status_code == 200
    assert response.json() == {
        "company_id": interior_admin.INTERIOR_COMPANY_ID,
        "company_name": "가구 테스트 기업",
        "catalog_item_count": 7,
    }
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("bw_interior_admin=")
    assert all(
        flag in cookie
        for flag in ("Path=/api/interior-admin", "HttpOnly", "SameSite=strict", "Secure")
    )
    assert client.get(_SESSION).json() == response.json()
    # Even replayed as a PC cookie, this token was created in the furniture store only.
    token = response.cookies[interior_admin.COOKIE]
    assert (
        client.get("/api/pc-admin/session", headers={"Cookie": f"bw_pc_admin={token}"}).status_code
        == 401
    )
    assert client.delete(_SESSION).status_code == 403
    assert client.delete(_SESSION, headers=_WRITE_HEADERS).status_code == 204
    assert client.get(_SESSION).status_code == 401


def test_furniture_login_checks_role_and_password_without_echoing_input(interior_client):
    client, account = interior_client
    assert client.post(_SESSION, json=_LOGIN).status_code == 403
    assert (
        client.post(
            _SESSION, json={**_LOGIN, "password": "wrong-fixture-password"}, headers=_WRITE_HEADERS
        ).status_code
        == 401
    )
    response = client.post(_SESSION, json={"password": _LOGIN["password"]}, headers=_WRITE_HEADERS)
    assert response.status_code == 422
    assert _LOGIN["password"] not in response.text
    account["role"] = "staff"
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 403
    assert client.get(_SESSION).status_code == 401


def test_furniture_session_rechecks_database_role(interior_client):
    client, account = interior_client
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 200
    account["role"] = "staff"
    assert client.get(_SESSION).status_code == 403
    assert client.get(_SESSION).status_code == 401


@pytest.fixture
def furniture_inventory(monkeypatch, interior_client):
    client, account = interior_client
    company_id = interior_admin.INTERIOR_COMPANY_ID
    items = {
        9007199254740993: ("테스트 책상", "White", "TEST-A", 11),
        9007199254740994: ("테스트 책상", "White", "TEST-B", 20),
    }
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value

    def execute(query, parameters):
        assert "buildwise_interior.accounts" in query
        assert "buildwise_interior.companies" in query
        assert "CAST(a.role AS BINARY)='admin'" in query
        assert "CAST(c.domain_id AS BINARY)='interior'" in query
        company_scope = (company_id, company_id, 11)
        if query.startswith("SELECT a.login_id,a.password_hash"):
            assert parameters == company_scope
            cursor.fetchone.return_value = (
                (account["login_id"], account["password_hash"])
                if account["role"] == "admin"
                else None
            )
            return
        assert "buildwise_interior.catalog_items" in query and "i.company_id" in query
        if query.startswith("UPDATE"):
            new_stock, *scope, item_id, old_stock = parameters
            assert tuple(scope) == company_scope
            assert items[item_id][-1] == old_stock
            assert "SET i.stock=%s" in query and "i.stock=%s" in query
            items[item_id] = (*items[item_id][:3], new_stock)
            cursor.rowcount = 1
        elif "FOR UPDATE" in query:
            assert parameters[:3] == company_scope
            item_id = parameters[3]
            cursor.fetchone.return_value = (item_id, *items[item_id]) if item_id in items else None
        else:
            assert parameters[:3] == company_scope
            after, name, color, sku, limit = parameters[3:]
            assert name == color == sku
            assert all(f"i.{column}" in query for column in ("name", "color", "sku"))
            cursor.fetchall.return_value = [
                (item_id, *item)
                for item_id, item in items.items()
                if item_id > after
                and any(name.casefold() in value.casefold() for value in item[:3])
            ][:limit]

    cursor.execute.side_effect = execute
    monkeypatch.setattr(admin_inventory, "get_connection", lambda: connection)
    return client, account, connection


def test_furniture_inventory_filters_and_paginates_after_login(furniture_inventory):
    client, _, _ = furniture_inventory
    path = "/api/interior-admin/items"
    assert client.get(path).status_code == 401
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 200
    first = client.get(path, params={"query": " White ", "limit": 1}).json()
    assert first["items"] == [
        {
            "part_id": "9007199254740993",
            "name": "테스트 책상 · White · TEST-A",
            "stock_quantity": 11,
        }
    ]
    assert first["next_after"] == "9007199254740993"
    second = client.get(
        path, params={"query": "test-b", "limit": 1, "after": first["next_after"]}
    ).json()
    assert second["items"][0]["part_id"] == "9007199254740994"
    assert second["next_after"] is None
    assert client.get(path, params={"after": "18446744073709551616"}).status_code == 422


def test_furniture_stock_update_is_authorized_and_rejects_stale_values(furniture_inventory):
    client, account, connection = furniture_inventory
    path = "/api/interior-admin/items/9007199254740993/stock"
    payload = {"expected_stock_quantity": 11, "stock_quantity": 0}
    assert client.patch(path, json=payload, headers=_WRITE_HEADERS).status_code == 401
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 200
    assert client.patch(path, json=payload).status_code == 403
    assert (
        client.patch(
            path, json={**payload, "stock_quantity": -1}, headers=_WRITE_HEADERS
        ).status_code
        == 422
    )
    updated = client.patch(path, json=payload, headers=_WRITE_HEADERS)
    assert updated.status_code == 200
    assert updated.json()["stock_quantity"] == 0
    assert client.patch(path, json=payload, headers=_WRITE_HEADERS).status_code == 409
    unknown = client.patch(
        "/api/interior-admin/items/77/stock", json=payload, headers=_WRITE_HEADERS
    )
    assert unknown.status_code == 404
    connection.commit.assert_called_once_with()
    account["role"] = "staff"
    assert client.get("/api/interior-admin/items").status_code == 403
    assert client.get("/api/interior-admin/items").status_code == 401


def test_furniture_password_rotation_blocks_existing_session_and_requires_login(
    furniture_inventory,
):
    client, account, connection = furniture_inventory
    response = client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS)
    assert response.status_code == 200
    token = response.cookies[interior_admin.COOKIE]
    new_password = "furniture-replacement-fixture-password"
    account["password_hash"] = pc_admin_auth.hash_password(new_password)

    blocked = client.patch(
        "/api/interior-admin/items/9007199254740993/stock",
        json={"stock_quantity": 0, "expected_stock_quantity": 11},
        headers=_WRITE_HEADERS,
    )
    assert blocked.status_code == 401
    assert blocked.headers["cache-control"] == "no-store"
    assert client.app.state.interior_admin_sessions.get(token) is None
    assert client.get(_SESSION).status_code == 401
    connection.commit.assert_not_called()
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 401
    replacement = client.post(
        _SESSION, json={**_LOGIN, "password": new_password}, headers=_WRITE_HEADERS
    )
    assert replacement.status_code == 200
    assert client.get("/api/interior-admin/items").status_code == 200


def test_furniture_login_id_change_blocks_existing_session(interior_client):
    client, account = interior_client
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 200
    account["login_id"] = "new-furniture-fixture-admin"
    assert client.get(_SESSION).status_code == 401
    assert client.post(_SESSION, json=_LOGIN, headers=_WRITE_HEADERS).status_code == 401
    replacement = client.post(
        _SESSION, json={**_LOGIN, "login_id": account["login_id"]}, headers=_WRITE_HEADERS
    )
    assert replacement.status_code == 200
