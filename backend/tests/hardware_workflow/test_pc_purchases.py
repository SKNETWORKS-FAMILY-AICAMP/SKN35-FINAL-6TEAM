"""Checkout persists the server-approved configuration and can safely be retried."""

import json
import os
from contextlib import closing
from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from mysql.connector import IntegrityError

from app.contracts import pc_consult as c
from app.db.connection import get_connection
from app.db.reference_quotes import ReferenceQuoteConflict
from app.domains.hardware.pc_consultation.inventory import deduct_purchase_stock
from app.events.service import SessionEventLog
from app.recorder import purchases


@pytest.fixture
def sale(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.rowcount = 1
    monkeypatch.setattr(purchases, "get_pooled_connection", lambda: connection)
    log = SessionEventLog("fixture-session", 1, customer_id=27, current_requirement_version=1)
    original = c.QuoteIn.model_validate(
        {
            "version": 1,
            "selected": {"cooler": 2},
            "survey": {
                "mode": "replacement",
                "budget": 200000,
                "purposes": ["gaming"],
                "resolution": "fhd",
                "frameRate": "60",
                "workScale": "basic",
                "problems": ["heat"],
                "problemNote": "",
                "owned": {"cpu": {"category": "cpu", "part_id": 1, "name": "테스트 CPU"}},
            },
        }
    )
    draft = c.QuoteOut.model_validate(
        {
            "quote_id": "fixture-quote",
            "consultation_id": log.id,
            "version": 1,
            "status": "CONFIRMED",
            "currency": "KRW",
            "created_at": datetime.now(UTC),
            "total_amount": 40000,
            "validation": {"basis": "api", "status": "PASS", "checks": []},
            "items": [
                {
                    "category": "cooler",
                    "part_name_snapshot": name,
                    "source_key": f"fixture-{i}",
                    "part_id": i,
                    "unit_price": price,
                    "quantity": qty,
                    "price_checked_at": None,
                }
                for i, name, price, qty in [
                    (2, "테스트 CPU 쿨러", 30000, 1),
                    (3, "테스트 팬", 5000, 2),
                ]
            ],
        }
    )
    return connection, cursor, (log, draft, original, "fixture-run")


def stock_updates(cursor):
    return [params for (sql, params), _ in cursor.execute.call_args_list if "UPDATE parts" in sql]


def test_consent_saves_once_and_restores_configuration_without_treating_a_fan_as_cpu_cooler(sale):
    conn, cursor, args = sale
    cursor.fetchone.side_effect = [{"session_id": args[0].id}, None, None]
    receipt = purchases.save(*args, preferences={"cpu": "AMD"})
    header = next(
        call
        for call in cursor.execute.call_args_list
        if "INSERT INTO reference_quotes" in call.args[0]
    )
    snapshot = json.loads(header.args[1][-1])
    assert snapshot["customer_id"] == 27
    assert snapshot["preferences"] == {"cpu": "AMD"}
    assert receipt.total_amount == sum(item.quantity * item.unit_price for item in receipt.items)
    assert {role: part.part_id for role, part in receipt.configuration.items()} == {
        "cpu": 1,
        "cooler": 2,
    }
    assert cursor.executemany.call_args.args[1] == [
        (1, "fixture-quote", "fixture-2", "테스트 CPU 쿨러", 1, 30000),
        (1, "fixture-quote", "fixture-3", "테스트 팬", 2, 5000),
    ]
    assert stock_updates(cursor) == [
        (1, "docyx", 1, 1, 2, "fixture-2", 30000, 1),
        (1, "docyx", 2, 1, 3, "fixture-3", 5000, 2),
    ]
    conn.commit.assert_called_once()
    conn.reset_mock()
    cursor.fetchone.side_effect = [
        {"session_id": args[0].id},
        {"consent_snapshot": receipt.model_dump_json()},
    ]
    assert purchases.save(*args, preferences={}) == receipt
    assert not stock_updates(cursor)
    cursor.executemany.assert_not_called()
    conn.commit.assert_not_called()


@pytest.mark.parametrize("mode", ["bundled", "reuse"])
def test_free_cooler_stays_on_receipt_but_only_purchased_fans_reduce_stock(sale, mode):
    _, cursor, args = sale
    log, draft, original, _ = args
    original.cooling = c.Cooling(mode=mode)
    draft.items[0].unit_price = 0
    draft.total_amount = 10000
    cursor.fetchone.side_effect = [{"session_id": log.id}, None, None]
    receipt = purchases.save(*args, preferences={})
    assert len(receipt.items) == 2
    assert stock_updates(cursor) == [(1, "docyx", 2, 1, 3, "fixture-3", 5000, 2)]


def test_stock_conflict_prevents_receipt_and_commit(sale):
    conn, cursor, args = sale
    cursor.fetchone.side_effect = [{"session_id": args[0].id}, None, None]
    cursor.rowcount = 0
    with pytest.raises(ReferenceQuoteConflict, match="테스트 CPU 쿨러"):
        purchases.save(*args, preferences={})
    cursor.executemany.assert_not_called()
    conn.commit.assert_not_called()
    conn.close.assert_called_once()


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="실제 DB 롤백 검증")
def test_purchase_stock_requires_matching_shop_price_source_and_available_quantity(sale):
    fan = sale[2][1].items[1]
    with closing(get_connection()) as db, db.cursor() as cur:
        assert not db.autocommit
        try:
            cur.execute(
                "INSERT INTO parts(category,brand,name,specs,current_price,stock_quantity)"
                " VALUES ('cooler','fixture',%s,JSON_OBJECT('_provenance',"
                "JSON_OBJECT('source','docyx','source_key',%s)),%s,3)",
                (str(uuid4()), fan.source_key, fan.unit_price),
            )
            fan.part_id = cur.lastrowid
            for company, item in [
                (2, fan),
                (1, fan.model_copy(update={"source_key": "other"})),
                (1, fan.model_copy(update={"unit_price": 1})),
                (1, fan.model_copy(update={"quantity": -1})),
            ]:
                with pytest.raises(ReferenceQuoteConflict):
                    deduct_purchase_stock(cur, company, [item])
            deduct_purchase_stock(cur, 1, [fan])
            with pytest.raises(ReferenceQuoteConflict):
                deduct_purchase_stock(cur, 1, [fan])
            cur.execute("SELECT stock_quantity FROM parts WHERE part_id=%s", (fan.part_id,))
            assert cur.fetchone() == (1,)
            cur.execute("UPDATE parts SET stock_quantity=NULL WHERE part_id=%s", (fan.part_id,))
            with pytest.raises(ReferenceQuoteConflict):
                deduct_purchase_stock(cur, 1, [fan])
        finally:
            db.rollback()


def test_one_failed_line_never_commits_a_partial_purchase(sale):
    conn, cursor, args = sale
    cursor.fetchone.side_effect = [{"session_id": args[0].id}, None, None]
    cursor.executemany.side_effect = IntegrityError("test item failure")
    with pytest.raises(IntegrityError):
        purchases.save(*args, preferences={})
    assert len(stock_updates(cursor)) == 2
    conn.commit.assert_not_called()
    conn.close.assert_called_once()


def test_owner_check_precedes_any_consent_write(sale):
    conn, cursor, args = sale
    cursor.fetchone.return_value = None
    with pytest.raises(ReferenceQuoteConflict):
        purchases.save(*args, preferences={})
    sql, params = cursor.execute.call_args.args
    assert "customer_id=%s FOR UPDATE" in sql
    assert params == (1, "fixture-session", 27)
    conn.commit.assert_not_called()
