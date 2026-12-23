# ruff: noqa: F811  (pytest fixture 를 다른 시험 파일에서 가져온다)
from test_admin_api import client, login  # noqa: F401
from test_admin_work_api import quote_ids

from app.admin import store

BASE = "/api/admin/work"
GETS = ["/quotes", "/quotes/1", "/stock", "/stock/1/moves", "/orders", "/approvals"]


def test_every_view_route_needs_login(client):
    client.cookies.clear()
    for path in GETS:
        assert client.get(BASE + path).status_code == 401, path


def test_views_never_write(client):
    """GET 만 있고, 다른 방식은 405 로 막힌다."""
    login(client, "admin_bw")
    for path in GETS:
        assert client.post(BASE + path, json={}).status_code == 405, path


def test_quote_list_and_detail_follow_run_state(client):
    login(client, "tech_bw")  # 상담원도 볼 수 있다
    listed = client.get(f"{BASE}/quotes").json()
    assert listed and {
        "quote_id",
        "customer",
        "total_amount",
        "items_total",
        "item_count",
        "run",
    } <= set(listed[0])
    quote_id = listed[0]["quote_id"]
    assert all(q["run"] is None for q in listed if q["quote_id"] == quote_id)

    login(client, "admin_bw")
    client.post(f"{BASE}/demo-stock", json={"quote_id": quote_id})
    run_id = client.post(f"{BASE}/s1", json={"quote_id": quote_id}).json()["run_id"]
    detail = client.get(f"{BASE}/quotes/{quote_id}").json()
    assert detail["run"]["run_id"] == run_id and detail["steps"]
    assert detail["items"] and all("stocked" in i for i in detail["items"])
    assert detail["items_total"] == sum(i["quantity"] * i["unit_price"] for i in detail["items"])
    assert (
        next(q for q in client.get(f"{BASE}/quotes").json() if q["quote_id"] == quote_id)["run"][
            "run_id"
        ]
        == run_id
    )
    assert client.get(f"{BASE}/quotes/999999").status_code == 404


def test_stock_and_moves_are_a_ledger_sum(client):
    login(client, "admin_bw")
    quote_id = quote_ids()[0]
    client.post(f"{BASE}/demo-stock", json={"quote_id": quote_id})
    client.post(f"{BASE}/s1", json={"quote_id": quote_id})
    stock = client.get(f"{BASE}/stock").json()
    assert stock
    for item in stock:
        moves = client.get(f"{BASE}/stock/{item['part_id']}/moves").json()
        assert item["on_hand"] == sum(m["delta"] for m in moves) == moves[-1]["balance"]
    assert client.get(f"{BASE}/stock/999999/moves").status_code == 404


def test_orders_and_approvals_after_decision(client):
    login(client, "admin_bw")
    quote_id = quote_ids()[-1]  # 앞 시험들이 이미 처리한 견적과 겹치지 않게 마지막 견적을 쓴다
    client.post(f"{BASE}/demo-stock", json={"quote_id": quote_id})
    connection = (
        store.connect()
    )  # 시연 재고(10개)를 안전재고 밑으로 내려 발주 초안이 만들어지게 한다
    try:
        for item in client.get(f"{BASE}/quotes/{quote_id}").json()["items"]:
            connection.execute(
                "INSERT INTO admin_stock_moves (part_id, delta, reason, source_ref, created_at) VALUES (?, -8, '시험', ?, ?)",
                (item["part_id"], f"test:low:{item['part_id']}", store.now()),
            )
        connection.commit()
    finally:
        connection.close()
    started = client.post(f"{BASE}/s1", json={"quote_id": quote_id}).json()
    assert started["status"] == "WAITING_APPROVAL", started
    waiting = started["run_id"]
    order = next(o for o in client.get(f"{BASE}/orders").json() if o["run_id"] == waiting)
    assert (
        order["status"] == "DRAFT"
        and order["lines"]
        and "path" not in order
        and order["file_name"].endswith(".csv")
    )
    open_po = [a for a in client.get(f"{BASE}/approvals").json() if a["kind"] == "po" and a["open"]]
    assert any(a["run_id"] == waiting for a in open_po)

    assert client.post(f"{BASE}/runs/{waiting}/decision", json={"approve": True}).status_code == 200
    after = [
        a
        for a in client.get(f"{BASE}/approvals").json()
        if a["kind"] == "po" and a["run_id"] == waiting
    ]
    assert after and after[0]["open"] is False and after[0]["status"] == "CONFIRMED"
    assert (
        next(o for o in client.get(f"{BASE}/orders").json() if o["run_id"] == waiting)["status"]
        == "CONFIRMED"
    )
