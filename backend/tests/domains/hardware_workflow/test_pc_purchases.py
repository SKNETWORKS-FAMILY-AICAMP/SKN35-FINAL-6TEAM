"""Checkout persists the server-approved configuration and can safely be retried."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from mysql.connector import IntegrityError

from app.contracts import pc_consult as c
from app.db.reference_quotes import ReferenceQuoteConflict
from app.events.service import SessionEventLog
from app.recorder import purchases


@pytest.fixture
def sale(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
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
    conn.commit.assert_called_once()
    conn.reset_mock()
    cursor.fetchone.side_effect = [
        {"session_id": args[0].id},
        {"consent_snapshot": receipt.model_dump_json()},
    ]
    assert purchases.save(*args, preferences={}) == receipt
    cursor.executemany.assert_not_called()
    conn.commit.assert_not_called()


def test_one_failed_line_never_commits_a_partial_purchase(sale):
    conn, cursor, args = sale
    cursor.fetchone.side_effect = [{"session_id": args[0].id}, None, None]
    cursor.executemany.side_effect = IntegrityError("test item failure")
    with pytest.raises(IntegrityError):
        purchases.save(*args, preferences={})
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
