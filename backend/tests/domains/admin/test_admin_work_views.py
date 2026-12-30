# ruff: noqa: F811  (pytest fixture 를 다른 시험 파일에서 가져온다)
from test_admin_api import client, login  # noqa: F401
from test_admin_work_api import quote_ids

from app.admin import store

BASE = "/api/admin/work"
GETS = ["/quotes", "/quotes/1", "/stock", "/stock/1/moves", "/orders", "/approvals", "/history"]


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
    login(client, "tech_bw")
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
    # 2026-12-24: 재고 목록이 부품 기준이 되어, 어드민 입출고 기록이 없는 부품도 함께 나온다.
    # 기록이 있는 부품만 합과 맞고, 없는 부품은 팀이 가진 수량을 그대로 보여 준다.
    with_moves = 0
    for item in stock:
        moves = client.get(f"{BASE}/stock/{item['part_id']}/moves").json()
        if not moves:
            continue
        with_moves += 1
        assert item["on_hand"] == sum(m["delta"] for m in moves) == moves[-1]["balance"]
    assert with_moves, "입출고 기록이 있는 부품이 하나는 있어야 한다"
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


def test_history_keeps_date_and_person_and_center_reads_sent_records(client):
    login(client, "admin_bw")
    active = next(c for c in client.get("/api/admin/customers").json() if c["status"] != "BLOCKED")
    client.post(f"/api/admin/customers/{active['user_id']}/block-request", json={"reason": "시험"})
    history = {i["key"]: i for i in client.get(f"{BASE}/history").json()}
    assert history
    for item in history.values():
        assert item["created_at"]
        assert not item["open"] or (item["decided_at"] is None and item["decided_by"] is None)
    # 앞 시험에서 승인한 발주: 승인한 때와 사람이 남는다
    order = next(i for i in history.values() if i["kind"] == "po" and i["status"] == "CONFIRMED")
    assert order["decided_at"] and order["decided_by"]

    # 감지 해제는 표에 시각 칸이 없어 이벤트로 날짜를 남긴다
    flag = next(i for i in history.values() if i["kind"] == "block" and i["open"])
    assert client.post(f"/api/admin/abuse-flags/{flag['flag_id']}/dismiss").status_code == 200
    after = {i["key"]: i for i in client.get(f"{BASE}/history").json()}[flag["key"]]
    assert after["open"] is False and after["decided_at"] and after["decided_by"]

    # 담아 보낸 기록은 서버가 다시 읽는다. 없는 번호는 빠진다
    sent = client.post(
        "/api/admin/center/chat",
        json={"message": "확인해 줘", "records": [order["key"], flag["key"], "po:999999"]},
    ).json()
    assert {r["key"] for r in sent["records"]} == {order["key"], flag["key"]}
    assert "기록 2건" in sent["reply"]
    # 부서별 작업과 처음 요청을 정리해 준다
    told = {r["key"]: r for r in sent["records"]}
    works = [(s["dept"], s["text"]) for s in told[order["key"]]["story"]]
    assert ("sales", "견적 합계와 품목 금액을 맞춰 봄") in works
    assert works[-1][0] is None and works[-1][1].startswith("발주 승인")
    assert told[flag["key"]]["request"].endswith("고객 차단 요청")
    # 이어서 물으면 그 기록의 사실로 답한다
    for question, words in (
        ("누가 했어?", order["decided_by"]),
        ("되돌릴 수 있어?", "아직 없습니다"),
    ):
        asked = {"message": question, "records": [order["key"]], "asked": True}
        assert words in client.post("/api/admin/center/chat", json=asked).json()["reply"]


def test_center_briefings_are_kept_and_made_once_per_slot(client, monkeypatch):
    from app.admin import center

    slot = ("morning", "2000-01-01T00:00:00.000Z")
    monkeypatch.setattr(center, "briefing_slot", lambda *_: slot)
    first = client.get("/api/admin/center/briefing").json()
    assert (first["kind"], first["title"], first["made_by"]) == (
        "morning",
        "업무 시작 브리핑",
        "센터장",
    )
    client.get("/api/admin/center/briefing")
    slot = ("evening", slot[1])
    assert client.get("/api/admin/center/briefing").json()["kind"] == "evening"

    asked = client.post("/api/admin/center/briefings").json()
    assert asked["kind"] == "request" and asked["text"].startswith("센터장: ")
    kept = client.get("/api/admin/center/briefings").json()
    assert [b["kind"] for b in kept] == ["request", "evening", "morning"]
    assert kept[-1]["text"] == first["text"]
    # 브리핑 글은 부서 소식에 섞이지 않는다
    events = client.get("/api/admin/dashboard").json()["events"]
    assert all(e["type"] != "center.briefing" for e in events)


def test_each_person_sets_their_own_work_time(client):
    from datetime import UTC, datetime

    from app.admin import center

    login(client, "admin_bw")
    url = "/api/admin/center/work-time"
    basic = {"start": "09:00", "end": "18:00", "lead": 60, "evening_from": "17:00"}
    assert client.get(url).json() == basic
    for wrong in (
        {"start": "09:00", "end": "09:00", "lead": 0},
        {"start": "09:00", "end": "10:00", "lead": 60},
        {"start": "25:00", "end": "26:00", "lead": 0},
    ):
        assert client.put(url, json=wrong).status_code == 422
    mine = client.put(url, json={"start": "10:30", "end": "11:30", "lead": 10}).json()
    assert client.get(url).json() == mine and mine["evening_from"] == "11:20"
    client.post("/api/admin/center/briefings")
    assert client.get("/api/admin/center/briefing").json()["work_hours"] == "10:30~11:30"

    # 다른 사람의 시각과 브리핑은 그대로다
    login(client, "tech_bw")
    assert client.get(url).json() == basic
    assert client.get("/api/admin/center/briefings").json() == []
    assert client.put(url, json={"start": "08:00", "end": "17:00", "lead": 0}).status_code == 200

    def slot(time, day, hour, minute=0):  # 한국 시각으로 적는다
        moment = datetime(2026, 12, day, hour, minute, tzinfo=UTC) - center.KST
        return center.briefing_slot(time, moment)

    assert slot(basic, 23, 8, 59)[0] is None
    assert slot(basic, 23, 9) == ("morning", "2026-12-23T00:00:00.000Z")
    assert slot(basic, 23, 17)[0] == slot(basic, 23, 23, 59)[0] == "evening"
    night = {"start": "22:00", "end": "06:00", "lead": 30}
    assert slot(night, 24, 5) == ("morning", "2026-12-23T13:00:00.000Z")
    assert slot(night, 24, 5, 30) == ("evening", "2026-12-23T13:00:00.000Z")
    assert slot(night, 24, 12)[0] is None


def test_center_judgement_says_what_comes_first():
    from app.admin import center

    def facts(urgent=0, stopped=0, orders=0, flags=0, short=0):
        return {
            "상담·고객관리": {"급한 이슈": urgent},
            "재고 관리": {"부족 부품": short, "승인 대기 발주서": orders},
            "사람 결정 대기": {
                "발주 승인 대기": orders,
                "사람 확인 필요": stopped,
                "비속어 차단 확인": flags,
            },
        }

    assert center._judgement(facts(), "morning") == (
        "센터장: 지금 급한 이슈와 처리할 이슈는 없습니다."
    )
    busy = facts(urgent=1, stopped=1, orders=2, flags=2, short=7)
    evening = center._judgement(busy, "evening", 9)
    assert "오늘 9건을 끝냈고, 급한 이슈 1건 외에 처리할 이슈 5건이" in evening
    assert "오늘 안에" in evening and "내일 이어서" in evening
    assert "가장 먼저" in center._judgement(busy, "morning")
    assert "발주 초안이 없으니" in center._judgement(facts(short=3), "request")
