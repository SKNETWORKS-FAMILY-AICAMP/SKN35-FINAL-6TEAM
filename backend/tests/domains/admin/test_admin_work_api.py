# ruff: noqa: F811  (pytest fixture 를 다른 시험 파일에서 가져온다)
from test_admin_api import client, login  # noqa: F401

from app.admin import store

BASE = "/api/admin/work"


def quote_ids():
    connection = store.connect()
    try:
        return [r[0] for r in connection.execute("SELECT quote_id FROM quotes ORDER BY quote_id")]
    finally:
        connection.close()


def test_every_work_route_needs_login(client):
    client.cookies.clear()
    assert client.post(f"{BASE}/s1", json={"quote_id": 1}).status_code == 401
    assert client.get(f"{BASE}/runs").status_code == 401
    assert client.get(f"{BASE}/runs/1").status_code == 401
    assert client.post(f"{BASE}/runs/1/decision", json={"approve": True}).status_code == 401
    assert client.post(f"{BASE}/demo-stock", json={"quote_id": 1}).status_code == 401


def test_agent_cannot_decide_or_make_demo_stock(client):
    login(client, "tech_bw")
    assert client.post(f"{BASE}/runs/1/decision", json={"approve": True}).status_code == 403
    assert client.post(f"{BASE}/demo-stock", json={"quote_id": 1}).status_code == 403


def test_demo_stock_then_s1_leaves_evidence(client):
    login(client, "admin_bw")
    quote_id = quote_ids()[0]
    made = client.post(f"{BASE}/demo-stock", json={"quote_id": quote_id})
    assert made.status_code == 200 and made.json()["demo"] is True and made.json()["registered"]
    started = client.post(f"{BASE}/s1", json={"quote_id": quote_id})
    assert started.status_code == 200, started.text
    run_id = started.json()["run_id"]
    detail = client.get(f"{BASE}/runs/{run_id}").json()
    assert detail["run"]["status"] == started.json()["status"]
    assert detail["steps"] and detail["tool_runs"] and detail["requests"]
    assert all("path" not in output for output in detail["outputs"])
    assert any(r["run_id"] == run_id for r in client.get(f"{BASE}/runs").json())


def test_unknown_quote_and_run_are_404(client):
    login(client, "admin_bw")
    before = len(client.get(f"{BASE}/runs").json())
    assert client.post(f"{BASE}/s1", json={"quote_id": 999999}).status_code == 404
    assert client.post(f"{BASE}/demo-stock", json={"quote_id": 999999}).status_code == 404
    assert len(client.get(f"{BASE}/runs").json()) == before  # 없는 견적은 실행을 만들지 않는다
    assert client.get(f"{BASE}/runs/999999").status_code == 404
    assert client.post(f"{BASE}/runs/999999/decision", json={"approve": True}).status_code == 404


def test_deciding_a_run_that_is_not_waiting_is_409(client):
    login(client, "admin_bw")
    quote_id = quote_ids()[1]
    client.post(f"{BASE}/demo-stock", json={"quote_id": quote_id})
    run_id = client.post(f"{BASE}/s1", json={"quote_id": quote_id}).json()["run_id"]
    first = client.post(f"{BASE}/runs/{run_id}/decision", json={"approve": True})
    assert first.status_code in (200, 409)
    assert client.post(f"{BASE}/runs/{run_id}/decision", json={"approve": True}).status_code == 409


def test_demo_stock_records_who_added_it(client):
    me = login(client, "admin_bw")
    quote_id = quote_ids()[2]
    connection = store.connect()
    try:
        part = connection.execute(
            "SELECT part_id FROM parts ORDER BY part_id DESC LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "UPDATE quote_items SET part_id = ? WHERE quote_item_id = "
            "(SELECT MIN(quote_item_id) FROM quote_items WHERE quote_id = ?)",
            (part, quote_id),
        )
        connection.execute("DELETE FROM admin_stock_moves WHERE part_id = ?", (part,))
        connection.execute("DELETE FROM admin_stock_items WHERE part_id = ?", (part,))
        assert client.post(f"{BASE}/demo-stock", json={"quote_id": quote_id}).status_code == 200
        move = connection.execute(
            "SELECT run_id, approved_by FROM admin_stock_moves WHERE part_id = ?", (part,)
        ).fetchone()
        assert move["run_id"] is not None and move["approved_by"] == me["user_id"]
        step = connection.execute(
            "SELECT kind, approved_by FROM admin_work_steps WHERE run_id = ?", (move["run_id"],)
        ).fetchone()
        assert (step["kind"], step["approved_by"]) == ("ACTION", me["user_id"])
    finally:
        connection.close()
