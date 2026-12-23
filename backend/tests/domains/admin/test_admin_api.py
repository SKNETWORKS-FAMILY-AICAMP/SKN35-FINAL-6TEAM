"""어드민 API 검사 — 설계 10장 비기능: 권한(401·403) 우선.

임시 SQLite 에 빌드와이즈 시연 데이터를 로컬 규칙 에이전트(과금 없음)로 만든 뒤 API 로 확인한다.
"추가만" 방식(2026-11-24): 회사는 빌드와이즈 하나라 기업 분리(404) 검사는 없애고, 팀 테이블 읽기 검사를 더했다.
"""

import pytest
from fastapi.testclient import TestClient

from app.admin import company_policy_rag, seed, store


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = tmp_path_factory.mktemp("admin") / "admin.sqlite3"
    patcher = pytest.MonkeyPatch()
    patcher.setenv("ADMIN_SQLITE_PATH", str(path))
    patcher.setenv("BUILDWISE_ADMIN_AGENT_PROVIDER", "local")
    patcher.setattr(company_policy_rag, "_embedder", lambda: None)  # 테스트는 키워드 검색만
    company_policy_rag.public_points.cache_clear()
    connection = store.connect(path)
    seed.build(connection, spec={"days": 3, "daily": (1, 3)}, openai_recent=0, seed="test-35")
    patcher.setenv("BUILDWISE_ADMIN_AGENT_PROVIDER", "local")
    connection.close()
    from app.admin.server import build

    with TestClient(build()) as test_client:
        yield test_client
    patcher.undo()


def login(client, login_id):
    client.cookies.clear()
    response = client.post(
        "/api/auth/login", json={"login_id": login_id, "password": seed.DEMO_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_login_required_and_wrong_password(client):
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/admin/dashboard").status_code == 401
    bad = client.post(
        "/api/auth/login", json={"login_id": "admin_bw", "password": "wrong-password"}
    )
    assert bad.status_code == 401


def test_admin_sees_every_menu(client):
    me = login(client, "admin_bw")
    assert me["role"] == "ADMIN" and me["company_name"] == "빌드와이즈"
    for path in (
        "/api/admin/dashboard",
        "/api/admin/customers",
        "/api/admin/abuse-flags",
        "/api/admin/stats/sales?period=week",
        "/api/admin/tickets",
        "/api/admin/departments",
        "/api/admin/documents",
        "/api/admin/policy",
        "/api/admin/staff",
        "/api/admin/office",
    ):
        assert client.get(path).status_code == 200, path


def test_agent_is_blocked_from_admin_menus(client):
    login(client, "tech_bw")
    for path in (
        "/api/admin/stats/sales",
        "/api/admin/documents",
        "/api/admin/policy",
        "/api/admin/staff",
    ):
        assert client.get(path).status_code == 403, path
    customers = client.get("/api/admin/customers").json()
    assert (
        client.post(
            f"/api/admin/customers/{customers[0]['user_id']}/block", json={"reason": "test"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/admin/customers/{customers[0]['user_id']}/block-request",
            json={"reason": "욕설 반복"},
        ).status_code
        == 200
    )


def test_missing_records_return_404(client):
    login(client, "admin_bw")
    assert client.get("/api/admin/customers/999999").status_code == 404
    assert client.get("/api/admin/tickets/999999").status_code == 404
    assert client.patch("/api/admin/tickets/999999", json={"status": "DONE"}).status_code == 404


def test_customer_detail_reads_team_tables(client):
    login(client, "admin_bw")
    customers = client.get("/api/admin/customers").json()
    assert customers and all(c["login_id"] == f"고객 #{c['user_id']}" for c in customers)
    buyer = next(c for c in customers if c["quotes"])
    detail = client.get(f"/api/admin/customers/{buyer['user_id']}").json()
    assert detail["quotes"] and detail["quotes"][0]["items"][0]["category"]


def test_agent_can_only_touch_own_or_unassigned_tickets(client):
    me = login(client, "tech_bw")
    tickets = client.get("/api/admin/tickets").json()
    others = [
        t
        for t in tickets
        if t["assignee_id"] not in (None, me["user_id"]) and t["status"] != "DONE"
    ]
    free = [t for t in tickets if t["assignee_id"] is None]
    if others:
        assert (
            client.patch(
                f"/api/admin/tickets/{others[0]['ticket_id']}", json={"status": "DONE"}
            ).status_code
            == 403
        )
    if free:
        claimed = client.patch(
            f"/api/admin/tickets/{free[0]['ticket_id']}",
            json={"assignee_id": me["user_id"], "status": "IN_PROGRESS"},
        )
        assert claimed.status_code == 200
        assert claimed.json()["ticket"]["assignee_id"] == me["user_id"]
        assert (
            client.patch(
                f"/api/admin/tickets/{free[0]['ticket_id']}", json={"department": "AS"}
            ).status_code
            == 403
        )


def test_block_and_unblock_records_history(client):
    login(client, "admin_bw")
    target = client.get("/api/admin/customers?status=ACTIVE").json()[0]["user_id"]
    blocked = client.post(f"/api/admin/customers/{target}/block", json={"reason": "욕설 3회 반복"})
    assert blocked.status_code == 200 and blocked.json()["customer"]["status"] == "BLOCKED"
    assert (
        client.post(f"/api/admin/customers/{target}/block", json={"reason": "again"}).status_code
        == 422
    )
    unblocked = client.post(f"/api/admin/customers/{target}/unblock").json()
    assert unblocked["customer"]["status"] == "ACTIVE" and unblocked["blocks"][0]["unblocked_at"]


def test_event_sequence_has_no_gaps(client):
    login(client, "admin_bw")
    events = client.get("/api/admin/events?after=0").json()
    seqs = [e["seq"] for e in events]
    assert seqs == list(range(1, len(seqs) + 1))
    tail = client.get(f"/api/admin/events?after={seqs[-3]}").json()
    assert [e["seq"] for e in tail] == seqs[-2:]


def test_signup_with_invite_code_once(client):
    client.cookies.clear()
    body = {
        "login_id": "new_tech",
        "password": "new-pass-1234",
        "display_name": "신입 기술",
        "invite_code": "BW-DEMO-AGENT",
    }
    first = client.post("/api/auth/signup/staff", json=body)
    assert (
        first.status_code == 201
        and first.json()["role"] == "AGENT"
        and first.json()["department_code"] == "CONSULT"
    )
    client.cookies.clear()
    again = client.post("/api/auth/signup/staff", json={**body, "login_id": "new_tech2"})
    assert again.status_code == 422


def test_document_upload_indexes_and_is_searchable(client):
    login(client, "admin_bw")
    created = client.post(
        "/api/admin/documents",
        json={
            "title": "회원 등급 혜택",
            "kind": "FAQ",
            "content": "# 회원 등급\n골드 회원은 조립비 30,000원을 면제한다. 실버 회원은 배송비를 면제한다.",
        },
    )
    assert created.status_code == 201 and created.json()["status"] == "INDEXED"
    hits = client.post(
        "/api/admin/documents/search", json={"query": "골드 회원 조립비 면제"}
    ).json()
    assert hits and hits[0]["title"].startswith("회원 등급 혜택")


def test_policy_validation(client):
    login(client, "admin_bw")
    assert (
        client.put("/api/admin/policy", json={"return_days": 3}).status_code == 422
    )  # 법정 7일보다 짧게 불가
    updated = client.put("/api/admin/policy", json={"shipping_fee": 2500, "quote_valid_days": 10})
    assert updated.status_code == 200 and updated.json()["shipping_fee"] == 2500


def test_one_click_demo_login_and_home_todo(client):
    client.cookies.clear()
    admin = client.post("/api/auth/demo", json={"role": "ADMIN"}).json()
    assert admin["role"] == "ADMIN" and admin["login_id"] == "admin_bw"
    home = client.get("/api/admin/dashboard").json()
    assert "unassigned" in home["cards"] and isinstance(home["todo"], list)
    agent = client.post("/api/auth/demo", json={"role": "AGENT"}).json()
    assert agent["role"] == "AGENT" and agent["login_id"] == "tech_bw"


def test_search_finds_customers_by_name_and_number(client):
    login(client, "admin_bw")
    found = client.get("/api/admin/search", params={"q": "가상고객"}).json()
    assert found["customers"] and all(
        c["login_id"].startswith("고객 #") for c in found["customers"]
    )
    number = found["customers"][0]["user_id"]
    by_number = client.get("/api/admin/search", params={"q": str(number)}).json()
    assert any(c["user_id"] == number for c in by_number["customers"])
    assert client.get("/api/admin/search", params={"q": " "}).json() == {
        "customers": [],
        "tickets": [],
    }
