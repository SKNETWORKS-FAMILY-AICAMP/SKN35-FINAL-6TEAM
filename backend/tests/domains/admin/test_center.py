import json
import os
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.admin import center, service, store
from app.admin.work import audit
from app.db.connection import get_connection


@pytest.mark.parametrize(
    "value",
    [
        datetime(2026, 12, 10, 15, 0, 0, 123456),
        datetime(2026, 12, 11, 0, 0, 0, 123456, tzinfo=timezone(timedelta(hours=9))),
    ],
)
def test_mysql_consultation_time_identifies_the_utc_instant(value):
    assert store._MySQLCursor._value(value) == "2026-12-10T15:00:00.123456Z"


def test_briefing_sales_at_kst_midnight(tmp_path, monkeypatch):
    midnight = datetime(2026, 12, 10, 15, tzinfo=UTC)
    monkeypatch.setattr(
        center, "kst_day_start", lambda days_ago=0: midnight - timedelta(days=days_ago)
    )
    with closing(store.connect(tmp_path / "admin.sqlite3")) as db:
        store.init_schema(db)
        audit.init_schema(db)
        db.execute("INSERT INTO users VALUES (1, '테스트 고객', ?)", (store.now(),))
        for at, amount in [
            ("2026-12-10T14:59:59.999Z", 19000),
            ("2026-12-10T15:00:00.000Z", 42000),
            ("2026-12-11T15:00:00.000Z", 87000),
        ]:
            db.execute(
                """INSERT INTO quotes (user_id, consultation_type, payment_reference, paid_at,
                                       total_amount, performance_goal_snapshot, created_at)
                   VALUES (1, 'NEW_BUILD', ?, ?, ?, '{}', ?)""",
                (at, at, amount, at),
            )

        sales = center.gather(db, ["sales"])[0]["판매 관리"]

    assert (sales["어제 결제"], sales["어제 매출(원)"]) == (1, 19000)
    assert (sales["오늘 결제"], sales["오늘 매출(원)"]) == (1, 42000)


def test_demo_sales_use_calendar_periods_and_one_conversion_per_payment(tmp_path, monkeypatch):
    # 2027년 1월 1일 한국 시각 자정. 날짜와 금액이 같은 별도 결제도 각각 유지한다.
    midnight = datetime(2026, 12, 31, 15, tzinfo=UTC)
    monkeypatch.setattr(service, "kst_day_start", lambda: midnight)
    with closing(store.connect(tmp_path / "demo.sqlite3")) as db:
        store.init_schema(db)
        db.execute("INSERT INTO users VALUES (21,'시험 고객',?)", (store.now(),))
        for n in range(3):
            db.execute(
                "INSERT INTO consultations(consultation_id,user_id,purpose,requirements,created_at) VALUES (?,21,'시험','{}','2026-12-31T15:00:00.000Z')",
                (n + 1,),
            )
        for ref in ("first", "second"):
            db.execute(
                """INSERT INTO quotes (user_id,consultation_type,payment_reference,paid_at,total_amount,
                   performance_goal_snapshot,created_at)
                   VALUES (21,'UPGRADE',?,'2026-12-31T15:30:00.000Z',5000,'{}',?)""",
                (ref, store.now()),
            )
        for period, first, last in (
            ("day", "12/19", "01/01"),
            ("week", "10/12주", "12/28주"),
            ("month", "2026-08", "2027-01"),
        ):
            stats = service.sales_stats(db, {}, period)
            assert stats["trend"][0]["label"] == first
            assert stats["trend"][-1] == {"label": last, "revenue": 10000, "orders": 2}
            assert stats["summary"]["conversion"] == 0.6667


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="MySQL 임시 테이블 집계 검사")
@pytest.mark.parametrize("storefront", ["interior", "pc"])
def test_team_payment_scope_and_day_in_mysql(monkeypatch, storefront, tmp_path):
    schema = "buildwise_interior" if storefront == "interior" else "dev_database"
    monkeypatch.setattr(store, "current_storefront", lambda: storefront)
    monkeypatch.setattr(store, "current_mode", lambda: "team")
    company = 2026113001 if storefront == "interior" else 1
    monkeypatch.setattr(store, "current_company_id", lambda: company)
    start = datetime(2026, 12, 10, 15, tzinfo=UTC)
    monkeypatch.setattr(
        service, "kst_day_start", lambda days_ago=0: start - timedelta(days=days_ago)
    )
    with closing(get_connection()) as db, db.cursor() as cur:
        # 이 연결에서만 같은 이름의 임시 표를 보며, 원본 표와 행은 사용하지 않는다.
        cur.execute(
            f"CREATE TEMPORARY TABLE {schema}.consultation_sessions "
            "(company_id BIGINT, session_id CHAR(36), customer_id BIGINT)"
        )
        cur.execute(
            f"INSERT INTO {schema}.consultation_sessions VALUES (%s,'s',21),(%s,'s',22)",
            (company, company + 1),
        )
        cur.execute(
            f"CREATE TEMPORARY TABLE {schema}.reference_quotes (company_id BIGINT, "
            "session_id CHAR(36) DEFAULT 's', quote_id CHAR(36), currency CHAR(3) DEFAULT 'KRW', "
            "status TEXT, consent_snapshot JSON, created_at DATETIME(6), total_amount DECIMAL(15,2))"
        )
        category = "bed" if storefront == "interior" else "storage"
        fields = ("sku", "role") if storefront == "interior" else ("source_key", "category")
        receipt = json.dumps({"items": [{fields[0]: k, fields[1]: category} for k in ("a", "b")]})
        cur.executemany(
            f"INSERT INTO {schema}.reference_quotes "
            "(company_id,quote_id,status,consent_snapshot,created_at,total_amount) VALUES (%s,%s,%s,%s,%s,%s)",
            [
                (company, "paid", "CONFIRMED", receipt, "2026-12-10 15:00:00", 42000),
                (company, "prior", "CONFIRMED", receipt, "2026-12-10 14:59:59.999999", 19000),
                (company, "next", "CONFIRMED", receipt, "2026-12-11 15:00:00", 87000),
                (company, "unpaid", "CONFIRMED", None, "2026-12-10 17:00:00", 10000),
                (company, "draft", "DRAFT", "{}", "2026-12-10 17:00:00", 10000),
                (company + 1, "paid", "CONFIRMED", receipt, "2026-12-10 17:00:00", 10000),
            ],
        )
        cur.execute(
            f"CREATE TEMPORARY TABLE {schema}.reference_quote_items (company_id BIGINT,"
            "quote_id CHAR(36),quote_item_id INT,source_ref TEXT,name_snapshot TEXT,quantity INT,unit_price INT)"
        )
        cur.execute(
            f"INSERT INTO {schema}.reference_quote_items VALUES "
            "(%s,'paid',1,'a','시험 A',1,40000),(%s,'paid',2,'b','시험 B',1,2000),"
            "(%s,'prior',3,'a','시험 A',1,19000),(%s,'paid',4,'a','다른 기업',1,10000)",
            (company, company, company, company + 1),
        )
        if storefront == "pc":
            cur.execute("CREATE TEMPORARY TABLE accounts (account_id BIGINT, company_id BIGINT)")
            cur.execute("INSERT INTO accounts VALUES (21,1),(22,2)")
            cur.execute(
                "CREATE TEMPORARY TABLE quotes (quote_id INT,user_id BIGINT,payment_reference TEXT,"
                "paid_at DATETIME,total_amount INT,created_at DATETIME,currency CHAR(3) DEFAULT 'KRW',"
                "consultation_type TEXT)"
            )
            cur.execute(
                "INSERT INTO quotes (quote_id,user_id,payment_reference,paid_at,total_amount) VALUES "
                "(1,21,'legacy','2026-12-10 18:00:00',5000),(2,22,'other','2026-12-10 18:00:00',10000),"
                "(3,21,'paid','2026-12-10 14:00:00',42000)"
            )
            cur.execute("CREATE TEMPORARY TABLE parts (part_id INT, category TEXT)")
            cur.execute("INSERT INTO parts VALUES (1,'storage')")
            cur.execute(
                "CREATE TEMPORARY TABLE quote_items (quote_id INT,quote_item_id INT,part_id INT,"
                "part_name_snapshot TEXT,quantity INT,unit_price INT)"
            )
            cur.execute(
                "INSERT INTO quote_items VALUES (1,1,1,'구형',1,5000),(3,2,1,'중복',1,42000)"
            )
        source = SimpleNamespace(cursor=db.cursor, close=lambda: None)
        monkeypatch.setattr(service, "get_pooled_connection", lambda: source)
        assert service.daily_payments(None, start) == (
            (1, 42000) if storefront == "interior" else (2, 47000)
        )
        assert service.daily_payments(None, start - timedelta(days=1)) == (1, 19000)

        # 팀 모드의 SQLite 어드민 사본에는 결제 사본이 없어도 원본과 일치해야 한다.
        extra = 5000 if storefront == "pc" else 0
        orders = 3 if storefront == "pc" else 2
        with closing(store.connect(tmp_path / "admin.sqlite3")) as admin:
            store.init_schema(admin)
            admin.execute("INSERT INTO users VALUES (21, '시험 고객', ?)", (store.now(),))
            admin.execute(
                "CREATE TABLE admin_team_session_map (company_id INT, session_id TEXT, consultation_id INT)"
            )
            for n, session in enumerate(("s", "no-purchase", "other"), 1):
                admin.execute(
                    "INSERT INTO consultations(consultation_id,user_id,purpose,requirements,created_at) VALUES (?,21,'시험','{}','2026-12-10T14:00:00.000Z')",
                    (n,),
                )
                admin.execute(
                    "INSERT INTO admin_team_session_map VALUES (?,?,?)", (company, session, n)
                )
            for period, length in (("day", 14), ("week", 12), ("month", 6)):
                stats = service.sales_stats(admin, {}, period)
                assert len(stats["trend"]) == length
                assert stats["summary"]["conversion"] == (0.6667 if storefront == "pc" else 0.3333)
                assert (
                    stats["summary"]["orders"] == sum(t["orders"] for t in stats["trend"]) == orders
                )
                assert (
                    stats["summary"]["revenue"]
                    == sum(t["revenue"] for t in stats["trend"])
                    == 61000 + extra
                )
                assert stats["category_share"] == [
                    {"category": category, "revenue": 61000 + extra, "ratio": 1.0}
                ]
                assert stats["top10"][0]["sold"] == 2
            customer = service.customers(admin, {})[0]
            quotes = service.customer_detail(admin, {}, 21)["quotes"]
            assert customer["quotes"] == len(quotes) == orders + 1
            assert customer["spent"] == sum(q["total_amount"] for q in quotes) == 148000 + extra
            assert len(next(q for q in quotes if q["quote_id"] == "paid")["items"]) == 2

            page = service.payment_page(admin, search="", today=False, offset=0, limit=50)
            assert not page["has_more"]
            for payment, quote in zip(page["payments"], quotes, strict=True):
                session = None if quote["quote_id"] == 1 else "s"
                assert payment == {**quote, "user_id": 21, "session_id": session}

            page = service.payment_page(admin, search="고객 #21", today=True, offset=0, limit=1)
            assert page["has_more"] is (storefront == "pc")
            if storefront == "pc":
                assert page["payments"][0]["payment_reference"] == "legacy"
                page = service.payment_page(admin, search="", today=True, offset=1, limit=1)
            assert not page["has_more"]
            (paid,) = page["payments"]
            assert (paid["quote_id"], paid["session_id"], paid["total_amount"]) == (
                "paid",
                "s",
                42000,
            )
            assert [i["name"] for i in paid["items"]] == ["시험 A", "시험 B"]
            assert (
                service.payment_page(admin, search="PAID", today=False, offset=0, limit=1) == page
            )
            empty = service.payment_page(admin, search="%", today=False, offset=0, limit=1)
            assert empty == {"payments": [], "has_more": False}
