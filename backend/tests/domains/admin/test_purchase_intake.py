"""구매 확정(reference_quotes)을 어드민 견적 사본으로 가져오는 길."""

from contextlib import closing

import pytest

from app.admin import service, store
from app.admin.intake import purchases

WHEN = "2026-12-23T01:02:03.000Z"


def _quote(quote_id, session_id, mode="new", total=1_250_000.0):
    return {
        "quote_id": quote_id,
        "session_id": session_id,
        "customer_id": 21,
        "currency": "KRW",
        "total_amount": total,
        "created_at": WHEN,
        "mode": mode,
        "survey": '{"mode": "new", "budget": 1500000}',
    }


def _item(item_id, quote_id, source_ref, name, price=500_000.0, quantity=1):
    return {
        "quote_item_id": item_id,
        "quote_id": quote_id,
        "source_ref": source_ref,
        "name_snapshot": name,
        "quantity": quantity,
        "unit_price": price,
    }


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "current_mode", lambda: "demo")
    with closing(store.connect(tmp_path / "team.sqlite3")) as connection:
        store.init_schema(connection)
        connection.execute("INSERT INTO users VALUES (21,'고객 #21',?)", (WHEN,))
        connection.execute(
            "INSERT INTO consultations(consultation_id,user_id,purpose,requirements,created_at) VALUES (7,21,'PC 상담','{}',?)",
            (WHEN,),
        )
        connection.execute("""CREATE TABLE admin_team_session_map (company_id INTEGER,
            session_id TEXT, consultation_id INTEGER)""")
        connection.execute(
            "INSERT INTO admin_team_session_map VALUES (?,'ses-1',7)",
            (store.current_company_id(),),
        )
        yield connection


def _run(monkeypatch, connection, domain, quotes, items, parts):
    monkeypatch.setattr(purchases, "read", lambda *_: (quotes, items, parts))
    return purchases.sync(connection, domain, store.current_company_id(), lambda value: value)


def test_confirmed_purchase_becomes_a_quote_with_items(db, monkeypatch):
    counts = _run(
        monkeypatch,
        db,
        "pc",
        [_quote("uuid-a", "ses-1")],
        [
            _item(11, "uuid-a", "src-cpu", "시험 CPU"),
            _item(12, "uuid-a", "src-gpu", "시험 그래픽카드"),
        ],
        {"src-cpu": 101, "src-gpu": 202},
    )
    assert counts == {"purchases": 1, "purchase_items": 2}
    (quote,) = store.rows(db.execute("SELECT * FROM quotes"))
    assert quote["quote_id"] == 1  # 영수증 UUID 에 어드민 숫자 번호를 지어 준다
    assert quote["payment_reference"] == "uuid-a"
    assert (quote["user_id"], quote["consultation_type"]) == (21, "NEW_BUILD")
    assert quote["total_amount"] == 1_250_000.0 and quote["paid_at"] == WHEN
    assert store.rows(
        db.execute("SELECT part_id, part_name_snapshot FROM quote_items ORDER BY quote_item_id")
    ) == [
        {"part_id": 101, "part_name_snapshot": "시험 CPU"},
        {"part_id": 202, "part_name_snapshot": "시험 그래픽카드"},
    ]
    page = service.payment_page(db, search="", today=False, offset=0, limit=10)
    assert [p["payment_reference"] for p in page["payments"]] == ["uuid-a"]


def test_numbers_stay_the_same_and_changed_amounts_are_updated(db, monkeypatch):
    _run(
        monkeypatch, db, "pc", [_quote("uuid-a", "ses-1")], [_item(11, "uuid-a", "src", "품목")], {}
    )
    _run(
        monkeypatch,
        db,
        "pc",
        [_quote("uuid-a", "ses-1", mode="upgrade", total=900_000.0)],
        [_item(11, "uuid-a", "src", "품목 이름 바뀜", price=900_000.0)],
        {"src": 7},
    )
    (quote,) = store.rows(db.execute("SELECT * FROM quotes"))
    assert (quote["quote_id"], quote["total_amount"]) == (1, 900_000.0)
    assert quote["consultation_type"] == "UPGRADE"
    (item,) = store.rows(db.execute("SELECT * FROM quote_items"))
    assert (item["part_id"], item["part_name_snapshot"]) == (7, "품목 이름 바뀜")


def test_purchase_without_a_known_consultation_is_skipped(db, monkeypatch):
    counts = _run(
        monkeypatch,
        db,
        "pc",
        [_quote("uuid-a", "ses-1"), _quote("uuid-b", "ses-없음")],
        [_item(11, "uuid-a", "src", "담김"), _item(12, "uuid-b", "src", "건너뜀")],
        {},
    )
    assert counts["purchases"] == 2  # 팀에서 읽은 건수는 그대로 알린다
    assert store.rows(db.execute("SELECT payment_reference FROM quotes")) == [
        {"payment_reference": "uuid-a"}
    ]
    assert store.rows(db.execute("SELECT part_name_snapshot FROM quote_items")) == [
        {"part_name_snapshot": "담김"}
    ]


def test_older_mirror_file_is_widened_without_losing_rows(tmp_path):
    """전에 만든 사본 DB 는 가구 구매를 받지 못했다. 열 때 모양만 바꾸고 행은 지키는지 본다."""
    path = tmp_path / "old.sqlite3"
    with closing(store.connect(path)) as connection:
        connection.executescript("""
            CREATE TABLE users (user_id INTEGER PRIMARY KEY, display_name TEXT, created_at TEXT);
            CREATE TABLE parts (part_id INTEGER PRIMARY KEY);
            CREATE TABLE quotes (
              quote_id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id INTEGER NOT NULL REFERENCES users(user_id),
              consultation_type VARCHAR(20) NOT NULL CHECK (consultation_type IN ('UPGRADE','NEW_BUILD')),
              payment_reference VARCHAR(191) NOT NULL UNIQUE, paid_at VARCHAR(30) NOT NULL,
              currency CHAR(3) NOT NULL DEFAULT 'KRW', total_amount REAL NOT NULL,
              performance_goal_snapshot TEXT NOT NULL, created_at VARCHAR(30) NOT NULL);
            CREATE TABLE quote_items (
              quote_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
              quote_id INTEGER NOT NULL REFERENCES quotes(quote_id),
              part_id INTEGER NOT NULL REFERENCES parts(part_id),
              part_name_snapshot VARCHAR(255) NOT NULL, quantity INTEGER NOT NULL,
              unit_price REAL NOT NULL, price_source_url TEXT, price_checked_at VARCHAR(30),
              configuration TEXT NOT NULL, selection_basis TEXT NOT NULL);
        """)
        connection.execute("INSERT INTO users VALUES (21,'고객 #21',?)", (WHEN,))
        connection.execute("INSERT INTO parts VALUES (101)")
        connection.execute(
            "INSERT INTO quotes VALUES (3,21,'UPGRADE','old-ref',?,'KRW',500000.0,'{}',?)",
            (WHEN, WHEN),
        )
        connection.execute(
            "INSERT INTO quote_items VALUES (9,3,101,'예전 품목',1,500000.0,NULL,NULL,'{}','{}')"
        )
    with closing(store.connect(path)) as connection:
        store.init_schema(connection)
        assert store.rows(connection.execute("SELECT payment_reference FROM quotes")) == [
            {"payment_reference": "old-ref"}
        ]
        assert store.rows(connection.execute("SELECT part_name_snapshot FROM quote_items")) == [
            {"part_name_snapshot": "예전 품목"}
        ]
        # 이제 가구 구매와 모르는 상품 식별값을 받을 수 있다
        connection.execute(
            "INSERT INTO quotes VALUES (4,21,'FURNITURE','new-ref',?,'KRW',700000.0,'{}',?)",
            (WHEN, WHEN),
        )
        connection.execute(
            "INSERT INTO quote_items VALUES (10,4,NULL,'소파',1,700000.0,NULL,NULL,'{}','{}')"
        )
        store.init_schema(connection)  # 두 번째 열기에서는 아무것도 바꾸지 않는다
        assert connection.execute("SELECT COUNT(*) FROM quote_items").fetchone()[0] == 2


def test_furniture_purchase_is_marked_as_furniture(db, monkeypatch):
    _run(
        monkeypatch,
        db,
        "interior",
        [_quote("uuid-f", "ses-1", mode=None)],
        [_item(21, "uuid-f", "SKU-1", "3인 소파")],
        {"SKU-1": 5},
    )
    (quote,) = store.rows(db.execute("SELECT * FROM quotes"))
    assert quote["consultation_type"] == "FURNITURE"
    (item,) = store.rows(db.execute("SELECT * FROM quote_items"))
    assert (item["part_id"], item["part_name_snapshot"]) == (5, "3인 소파")
