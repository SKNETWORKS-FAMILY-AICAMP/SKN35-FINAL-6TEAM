"""Inventory requests through the running FastAPI app with fictional accounts and stock."""

from unittest.mock import Mock, call

import pytest
from fastapi.testclient import TestClient

from app.api import pc_admin_auth as auth
from app.api.pc_admin import COOKIE, PREFIX
from app.contracts.pc_inventory import MAX_PART_ID, MAX_STOCK_QUANTITY
from app.domains.hardware.pc_consultation import inventory
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID
from app.main import create_app

SESSION = f"{PREFIX}/session"
PARTS = f"{PREFIX}/parts"
WRITE = {"X-PC-Admin-Request": "1"}
LOGIN = {"login_id": "inventory-test-admin", "password": "fictional-test-password"}
FIXTURE_HASH = "inventory-test-hash"
IDENTITY = auth.AdminIdentity(
    42, SHOP_COMPANY_ID, auth._credential_fingerprint(LOGIN["login_id"], FIXTURE_HASH)
)
SESSION_DATA = {"company_id": SHOP_COMPANY_ID, "company_name": "테스트 기업"}
PART_ID = 9_007_199_254_740_993
PART = {"part_id": str(PART_ID), "name": "테스트 GPU", "stock_quantity": 30}


@pytest.fixture
def client(monkeypatch):
    def authenticate(login_id, password):
        if password != LOGIN["password"]:
            return None
        if login_id == "inventory-test-staff":
            raise auth.AdminRequired
        return IDENTITY if login_id == LOGIN["login_id"] else None

    monkeypatch.setattr(auth, "authenticate", authenticate)
    monkeypatch.setattr(
        auth,
        "read_admin",
        lambda identity: SESSION_DATA["company_name"] if identity == IDENTITY else None,
    )
    with TestClient(create_app(), base_url="https://testserver") as test_client:
        yield test_client


def login(client):
    response = client.post(SESSION, json=LOGIN, headers=WRITE)
    assert response.status_code == 200
    assert response.json() == SESSION_DATA
    return response


def test_inventory_requires_admin_session_even_for_a_pc_guest(client):
    assert client.post("/api/pc-consult/sessions").status_code == 201
    assert client.get(SESSION).status_code == 401
    assert client.get(PARTS).status_code == 401
    denied = client.patch(
        f"{PARTS}/{PART_ID}/stock",
        json={"stock_quantity": 33, "expected_stock_quantity": 30},
        headers=WRITE,
    )
    assert denied.status_code == 401


def test_invalid_credentials_and_staff_are_denied_without_setting_a_cookie(client):
    wrong = client.post(
        SESSION, json={**LOGIN, "password": "incorrect-test-password"}, headers=WRITE
    )
    staff = client.post(SESSION, json={**LOGIN, "login_id": "inventory-test-staff"}, headers=WRITE)
    assert wrong.status_code == 401
    assert staff.status_code == 403
    assert "set-cookie" not in wrong.headers
    assert "set-cookie" not in staff.headers
    assert client.get(SESSION).status_code == 401


def test_invalid_login_input_omits_password_from_validation_response(client):
    password = "invalid-test-value" * auth.MAX_PASSWORD_CHARS
    response = client.post(SESSION, json={**LOGIN, "password": password}, headers=WRITE)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert "invalid-test-value" not in response.text
    assert response.json()["detail"][0]["loc"] == ["body", "password"]
    assert "input" not in response.json()["detail"][0]


def test_session_cookie_and_logout_revoke_old_token(client):
    assert client.post(SESSION, json=LOGIN).status_code == 403
    response = login(client)
    cookie = response.headers["set-cookie"].lower()
    for attribute in ("httponly", "secure", "samesite=strict", f"path={PREFIX}"):
        assert attribute in cookie
    assert response.headers["cache-control"] == "no-store"
    token = client.cookies.get(COOKIE)
    assert token
    assert client.get(SESSION).json() == SESSION_DATA
    assert client.delete(SESSION).status_code == 403
    assert client.delete(SESSION, headers=WRITE).status_code == 204
    assert client.get(SESSION, headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401


def test_wrong_company_and_removed_admin_are_denied_and_sessions_revoked(client, monkeypatch):
    store = client.app.state.pc_admin_sessions
    wrong_company = auth.AdminIdentity(42, SHOP_COMPANY_ID + 1, bytes(32))
    token = store.create(wrong_company)
    assert client.get(PARTS, headers={"Cookie": f"{COOKIE}={token}"}).status_code == 403
    assert store.get(token) is None

    login(client)
    monkeypatch.setattr(auth, "read_admin", lambda identity: None)
    assert client.get(PARTS).status_code == 403
    assert client.get(PARTS).status_code == 401


@pytest.mark.parametrize("credential", ["login_id", "password_hash"])
def test_rotated_pc_credentials_revoke_existing_session_before_stock_access(
    client, monkeypatch, credential
):
    response = login(client)
    token = response.cookies[COOKIE]
    current = {"login_id": LOGIN["login_id"], "password_hash": FIXTURE_HASH}
    current[credential] = "changed-admin-credential"

    def read_admin(identity):
        auth.require_current_credentials(identity, **current)
        return SESSION_DATA["company_name"]

    set_stock = Mock()
    monkeypatch.setattr(auth, "read_admin", read_admin)
    monkeypatch.setattr(inventory, "set_stock", set_stock)
    blocked = client.patch(
        f"{PARTS}/{PART_ID}/stock",
        json={"stock_quantity": 33, "expected_stock_quantity": 30},
        headers=WRITE,
    )
    assert blocked.status_code == 401
    assert blocked.headers["cache-control"] == "no-store"
    assert client.app.state.pc_admin_sessions.get(token) is None
    assert client.get(SESSION).status_code == 401
    set_stock.assert_not_called()


def test_inventory_query_paginates_with_a_full_precision_cursor(client, monkeypatch):
    list_stock = Mock(
        side_effect=[
            {"items": [PART], "next_after": str(PART_ID)},
            {"items": [], "next_after": None},
        ]
    )
    monkeypatch.setattr(inventory, "list_stock", list_stock)
    login(client)
    first = client.get(PARTS, params={"query": " 테스트 GPU ", "limit": 1})
    assert first.status_code == 200
    assert first.json()["items"] == [PART]
    second = client.get(PARTS, params={"after": first.json()["next_after"]})
    assert second.status_code == 200
    assert second.json() == {"items": [], "next_after": None}
    assert client.get(PARTS, params={"after": str(MAX_PART_ID + 1)}).status_code == 422
    assert client.get(PARTS, params={"after": "001"}).status_code == 422
    assert client.get(PARTS, params={"limit": 101}).status_code == 422
    assert list_stock.call_args_list == [
        call(SHOP_COMPANY_ID, IDENTITY.account_id, query="테스트 GPU", after=0, limit=1),
        call(SHOP_COMPANY_ID, IDENTITY.account_id, query="", after=PART_ID, limit=50),
    ]


def test_inventory_saves_absolute_stock_and_rejects_stale_changes(client, monkeypatch):
    quantity = 30

    def set_stock(company_id, account_id, part_id, *, stock_quantity, expected_stock_quantity):
        nonlocal quantity
        assert (company_id, account_id) == (SHOP_COMPANY_ID, IDENTITY.account_id)
        if part_id != PART_ID:
            return None
        if expected_stock_quantity != quantity:
            raise inventory.StockConflict
        quantity = stock_quantity
        return {**PART, "stock_quantity": quantity}

    monkeypatch.setattr(inventory, "set_stock", set_stock)
    login(client)

    def save(expected, stock, *, part_id=PART_ID, headers=WRITE):
        return client.patch(
            f"{PARTS}/{part_id}/stock",
            json={"stock_quantity": stock, "expected_stock_quantity": expected},
            headers=headers,
        )

    assert save(30, 33, headers={}).status_code == 403
    for expected, stock in ((30, 33), (33, 32), (32, 0)):
        response = save(expected, stock)
        assert response.status_code == 200
        assert response.json() == {**PART, "stock_quantity": stock}
    assert save(32, 31).status_code == 409
    assert save(0, 1, part_id=1).status_code == 404
    assert quantity == 0


@pytest.mark.parametrize("invalid", ["33", 33.0, True, -1, None, MAX_STOCK_QUANTITY + 1])
def test_inventory_rejects_invalid_json_quantities_before_saving(client, monkeypatch, invalid):
    set_stock = Mock()
    monkeypatch.setattr(inventory, "set_stock", set_stock)
    login(client)
    response = client.patch(
        f"{PARTS}/{PART_ID}/stock",
        json={"stock_quantity": invalid, "expected_stock_quantity": 30},
        headers=WRITE,
    )
    assert response.status_code == 422
    set_stock.assert_not_called()
