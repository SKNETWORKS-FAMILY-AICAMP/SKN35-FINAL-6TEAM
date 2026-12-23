"""Domain changes through real routes and session stores, with an explicit fake DB."""

from unittest.mock import MagicMock, Mock

import pytest

from app.api import interior_admin, pc_admin
from app.api import pc_admin_auth as auth
from app.api.customers import STOREFRONTS
from app.domains.hardware.pc_consultation import inventory
from app.domains.interior import admin_inventory
from tests.domains.hardware_workflow.test_customer_api import client as client
from tests.domains.hardware_workflow.test_customer_api import customer_database as customer_database

WRITE = {"X-Buildwise-Customer-Request": "1"}
DIRECTIONS = [("pc", "interior"), ("interior", "pc")]
LOGIN = {"login_id": "domain-switch-fixture", "password": "fictional-domain-password"}


@pytest.fixture
def domain_flow(flow):
    flow.begin(
        "domain selection",
        "cookie → session → scoped response",
        inputs={"directions": "pc↔interior"},
        mode="real FastAPI/session stores + explicit Mock DB",
        exclusions="No browser UI, real DB writes, or furniture consultation engine",
    )
    return flow


def signup(client, storefront):
    response = client.post(f"/api/customers/{storefront}/signup", json=LOGIN, headers=WRITE)
    assert response.status_code == 201
    return response


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_customer_switch_requires_target_domain_session(client, domain_flow, source, target):
    signup(client, source)
    actual = client.get(f"/api/customers/{target}/session")
    domain_flow.equal("target domain unauthenticated status", 401, actual.status_code)


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_customer_switch_returns_target_company_even_with_spoofed_header(
    client, domain_flow, source, target
):
    signup(client, source)
    signup(client, target)
    response = client.get(
        f"/api/customers/{target}/session",
        headers={"X-Company-Id": str(STOREFRONTS[source].company_id)},
    )
    assert response.status_code == 200
    domain_flow.equal(
        "target company", STOREFRONTS[target].company_id, response.json()["company_id"]
    )


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_customer_cookie_replay_in_other_domain_is_rejected(client, domain_flow, source, target):
    response = signup(client, source)
    original = response.cookies[f"bw_customer_{source}"]
    client.cookies.clear()
    denied = client.get(
        f"/api/customers/{target}/session",
        headers={"Cookie": f"bw_customer_{target}={original}"},
    )
    domain_flow.equal("cross-domain cookie rejected", 401, denied.status_code)


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_target_logout_preserves_source_domain_session(client, domain_flow, source, target):
    signup(client, source)
    signup(client, target)
    assert client.delete(f"/api/customers/{target}/session", headers=WRITE).status_code == 204
    response = client.get(f"/api/customers/{source}/session")
    domain_flow.equal("other domain remains authenticated", 200, response.status_code)


def test_interior_session_does_not_restore_logged_out_pc_consultation(client, domain_flow):
    signup(client, "pc")
    signup(client, "interior")
    created = client.post(
        "/api/pc-consult/sessions", headers={"X-Buildwise-Customer-Session": "required"}
    )
    assert created.status_code == 201
    session_id = created.json()["session_id"]
    assert client.delete("/api/customers/pc/session", headers=WRITE).status_code == 204
    denied = client.get(f"/api/pc-consult/sessions/{session_id}/messages")
    domain_flow.equal("PC consultation ownership denied", 404, denied.status_code)


def test_unknown_domain_does_not_fall_back_to_pc(client, domain_flow):
    signup(client, "pc")
    response = client.get("/api/customers/unsupported/session")
    domain_flow.equal("unknown domain rejected", 422, response.status_code)


@pytest.fixture
def admin_domains(client, monkeypatch):
    specs = {
        "pc": ("pc_admin_sessions", pc_admin.COOKIE, f"{pc_admin.PREFIX}/parts", inventory),
        "interior": (
            "interior_admin_sessions",
            interior_admin.COOKIE,
            f"{interior_admin.PREFIX}/items",
            admin_inventory,
        ),
    }
    monkeypatch.setattr(auth, "read_admin", lambda identity: "Fictional PC shop")
    monkeypatch.setattr(interior_admin, "_read_inventory_admin", lambda identity: True)
    states = {}
    for domain, (store, cookie, path, repository) in specs.items():
        identity = auth.AdminIdentity(42, STOREFRONTS[domain].company_id, bytes(32))
        token = getattr(client.app.state, store).create(identity)
        item = {"part_id": "1", "name": f"Fictional {domain} item", "stock_quantity": 3}
        query = Mock(return_value={"items": [item], "next_after": None})
        monkeypatch.setattr(repository, "list_stock", query)
        states[domain] = {
            "cookie": cookie,
            "token": token,
            "path": path,
            "item": item,
            "query": query,
        }
    return states


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_admin_domain_switch_returns_its_own_product_for_same_pk(
    client, domain_flow, admin_domains, source, target
):
    for domain in (source, target):
        state = admin_domains[domain]
        client.cookies.set(state["cookie"], state["token"])
        response = client.get(state["path"])
        assert response.status_code == 200
        domain_flow.equal(f"{domain} product with PK=1", [state["item"]], response.json()["items"])
        args = state["query"].call_args.args
        domain_flow.equal(f"{domain} query company", STOREFRONTS[domain].company_id, args[0])


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_admin_cookie_replay_cannot_query_other_domain(
    client, domain_flow, admin_domains, source, target
):
    current, other = admin_domains[source], admin_domains[target]
    denied = client.get(other["path"], headers={"Cookie": f"{other['cookie']}={current['token']}"})
    domain_flow.equal("cross-domain administrator rejected", 401, denied.status_code)
    other["query"].assert_not_called()


@pytest.mark.parametrize("source,target", DIRECTIONS)
def test_revoked_target_token_after_switch(client, domain_flow, source, target):
    """두 판매점에 로그인한 뒤 로그아웃한 쪽의 이전 토큰으로 세션을 복원할 수 없다."""
    signup(client, source)
    cookie = f"bw_customer_{target}"
    previous = signup(client, target).cookies[cookie]
    path = f"/api/customers/{target}/session"
    assert client.get(path).status_code == 200
    assert client.delete(path, headers=WRITE).status_code == 204
    assert client.get(f"/api/customers/{source}/session").status_code == 200
    response = client.get(path, headers={"Cookie": f"{cookie}={previous}"})
    domain_flow.equal(f"{target} logged-out token rejected", 401, response.status_code)


@pytest.mark.parametrize("domain", ["pc", "interior"])
def test_admin_login_query_scope(client, domain, monkeypatch):
    """Verify SQL and bound company before issuing any session, using an empty account store."""
    pc, furniture = MagicMock(), MagicMock()
    monkeypatch.setattr(auth, "get_connection", pc)
    monkeypatch.setattr(interior_admin, "get_connection", furniture)
    target, other = (pc, furniture) if domain == "pc" else (furniture, pc)
    cursor = target.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = None
    response = client.post(
        f"/api/{domain}-admin/session", json=LOGIN, headers={f"X-{domain}-Admin-Request": "1"}
    )
    assert response.status_code == 401
    sql, params = cursor.execute.call_args.args
    table = "accounts" if domain == "pc" else "buildwise_interior.accounts"
    assert f"FROM {table} a " in sql
    assert f"CAST(c.domain_id AS BINARY)='{STOREFRONTS[domain].domain}'" in sql
    assert params == (STOREFRONTS[domain].company_id, LOGIN["login_id"])
    other.assert_not_called()


def test_interior_admin_outage_does_not_query_pc(client, monkeypatch):
    pc = Mock()
    monkeypatch.setattr(auth, "get_connection", pc)
    monkeypatch.setattr(
        interior_admin, "get_connection", Mock(side_effect=OSError("fixture outage"))
    )
    response = client.post(
        "/api/interior-admin/session", json=LOGIN, headers={"X-Interior-Admin-Request": "1"}
    )
    assert response.status_code == 503
    pc.assert_not_called()
    assert interior_admin.COOKIE not in response.cookies
