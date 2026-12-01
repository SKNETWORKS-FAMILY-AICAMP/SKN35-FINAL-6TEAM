"""Verify PC quote and policy writes without a connection to the shared database."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from mysql.connector import IntegrityError

from app.db import register_pc_policy
from app.db.reference_quotes import (
    Policy,
    PolicyFees,
    ReferenceQuoteConflict,
    price_quote,
    store_reference_quote,
)

CREATED = datetime(2026, 1, 1, tzinfo=UTC)
FEE_FIELDS = {
    "shipping_fee": 0,
    "free_shipping_over": None,
    "assembly_fee": 0,
    "discount_rate": "0",
}


@pytest.fixture
def draft():
    return {
        "quote_id": "test-quote-1",
        "consultation_id": "test-consultation-1",
        "created_at": "2026-01-01T09:00:00+09:00",
        "version": 1,
        "currency": "KRW",
        "status": "DRAFT",
        "total_amount": 101,
        "items": [
            {
                "source_key": "test-item-1",
                "part_name_snapshot": "Fixture part",
                "quantity": 1,
                "unit_price": 101,
            },
        ],
    }


def policy_row(**overrides):
    values = FEE_FIELDS | overrides
    return {
        "policy_id": 12,
        "version": 1,
        "fees": json.dumps(values),
        "effective_at": CREATED.replace(tzinfo=None),
    }


def saved_row(**overrides):
    return {
        "session_id": "test-consultation-1",
        "requirement_version": 2,
        "quote_version": 1,
        "currency": "KRW",
        "subtotal": Decimal(101),
        "total_amount": Decimal(101),
        "created_at": CREATED.replace(tzinfo=None),
        "status": "DRAFT",
        "policy_id": 12,
        **overrides,
    }


def call(cursor, draft, **options):
    return store_reference_quote(cursor, 7, "test-consultation-1", 2, draft, **options)


def test_policy_uses_subtotal_for_shipping_and_rounds_to_won():
    fees = PolicyFees.model_validate(
        FEE_FIELDS
        | {"shipping_fee": 10, "free_shipping_over": 101, "assembly_fee": 3, "discount_rate": "0.5"}
    )
    policy = Policy(12, 7, 1, CREATED, fees)
    above = price_quote(policy, 101)
    assert above.fee_breakdown() == {"shipping_fee": 0, "assembly_fee": 3, "discount": 50}
    assert above.total_amount == 54
    assert price_quote(policy, 100).total_amount == 63


@pytest.mark.parametrize(
    ("policy", "result"),
    [
        (None, "no_policy"),
        (policy_row(assembly_fee=1), "policy_requires_contract"),
        (policy_row(assembly_fee=-1), "invalid_policy"),
    ],
)
def test_quotes_without_an_applicable_policy_remain_event_only(draft, policy, result):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [{"session_id": "test-consultation-1"}, None, policy]

    assert call(cursor, draft) == result

    _, _, policy_lookup = cursor.execute.call_args_list
    assert "ORDER BY effective_at DESC, version DESC" in policy_lookup.args[0]
    assert policy_lookup.args[1] == (7, CREATED.replace(tzinfo=None))
    assert not any("INSERT" in entry.args[0] for entry in cursor.execute.call_args_list)
    cursor.executemany.assert_not_called()


def test_a_draft_and_its_items_are_saved_under_the_successful_survey_version(draft):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {"session_id": "test-consultation-1"},
        None,
        policy_row(),
        None,
    ]

    assert call(cursor, draft) == "saved"

    version_check, write = cursor.execute.call_args_list[-2:]
    assert "requirement_version=%s AND quote_version=%s" in version_check.args[0]
    assert version_check.args[1] == (7, "test-consultation-1", 2, 1)
    values = write.args[1]
    assert values[:9] == (7, "test-consultation-1", 2, "test-quote-1", 1, 12, "DRAFT", 101, 101)
    assert json.loads(values[9]) == {"shipping_fee": 0, "assembly_fee": 0, "discount": 0}
    assert json.loads(values[10])["policy_id"] == 12
    assert values[11] == CREATED.replace(tzinfo=None)
    assert cursor.executemany.call_args.args[1] == [
        (7, "test-quote-1", "test-item-1", "Fixture part", 1, 101)
    ]


def test_a_policy_adjusted_quote_needs_an_explicit_validated_price(draft):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {"session_id": "test-consultation-1"},
        None,
        policy_row(assembly_fee=10),
        None,
    ]
    fees = PolicyFees.model_validate(FEE_FIELDS | {"assembly_fee": 10})
    pricing = price_quote(Policy(12, 7, 1, CREATED, fees), 101)

    assert call(cursor, draft | {"total_amount": 111}, pricing=pricing) == "saved"
    assert cursor.execute.call_args.args[1][7:9] == (101, 111)


@pytest.mark.parametrize(
    ("incoming", "existing", "promote"),
    [("DRAFT", "DRAFT", False), ("CONFIRMED", "DRAFT", True), ("DRAFT", "CONFIRMED", False)],
)
def test_replays_and_confirmation_reuse_saved_policy_and_items(draft, incoming, existing, promote):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {"session_id": "test-consultation-1"},
        saved_row(status=existing),
    ]
    cursor.fetchall.return_value = [
        {
            "source_ref": "test-item-1",
            "name_snapshot": "Fixture part",
            "quantity": 1,
            "unit_price": Decimal(101),
        },
    ]

    assert call(cursor, draft | {"status": incoming}) == "saved"

    statements = [entry.args[0] for entry in cursor.execute.call_args_list]
    assert not any("FROM policies" in sql or "INSERT" in sql for sql in statements)
    assert any(sql.startswith("UPDATE reference_quotes") for sql in statements) is promote
    cursor.executemany.assert_not_called()


def test_confirming_an_unsaved_draft_cannot_attach_a_later_policy(draft):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [{"session_id": "test-consultation-1"}, None]

    assert call(cursor, draft | {"status": "CONFIRMED"}) == "draft_not_saved"
    assert cursor.execute.call_count == 2
    cursor.executemany.assert_not_called()


def test_conflicting_same_version_raises_without_inserting(draft):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {"session_id": "test-consultation-1"},
        None,
        policy_row(),
        {"quote_id": "other-test-quote"},
    ]

    with pytest.raises(ReferenceQuoteConflict, match="동일한 견적 버전"):
        call(cursor, draft)

    assert not any("INSERT" in entry.args[0] for entry in cursor.execute.call_args_list)
    cursor.executemany.assert_not_called()


def test_quote_item_write_error_propagates_to_the_callers_transaction(draft):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [
        {"session_id": "test-consultation-1"},
        None,
        policy_row(),
        None,
    ]
    cursor.executemany.side_effect = IntegrityError(errno=1452)

    with pytest.raises(IntegrityError):
        call(cursor, draft)


def test_registering_same_approved_policy_is_idempotent():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    fees = PolicyFees.model_validate(FEE_FIELDS)
    cursor.fetchone.side_effect = [{"company_id": 7}, policy_row()]

    assert register_pc_policy.register_v1(connection, 7, CREATED, fees) == 12

    assert cursor.execute.call_count == 2
    connection.commit.assert_called_once_with()
    connection.rollback.assert_not_called()


def test_first_registration_inserts_the_explicit_terms_and_normalizes_effective_time():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [{"company_id": 7}, None]
    cursor.lastrowid = 12
    fees = PolicyFees.model_validate(FEE_FIELDS)

    new_id = register_pc_policy.register_v1(
        connection, 7, datetime.fromisoformat("2026-01-01T09:00:00+09:00"), fees
    )

    assert new_id == 12
    query, values = cursor.execute.call_args.args
    assert "INSERT INTO policies" in query
    assert values == (7, fees.model_dump_json(), CREATED.replace(tzinfo=None))
    connection.commit.assert_called_once_with()


def test_registering_different_v1_terms_rolls_back():
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [{"company_id": 7}, policy_row(assembly_fee=1)]

    with pytest.raises(ValueError, match="다른 내용"):
        register_pc_policy.register_v1(
            connection, 7, CREATED, PolicyFees.model_validate(FEE_FIELDS)
        )

    connection.rollback.assert_called_once_with()
    connection.commit.assert_not_called()


def test_policy_cli_validates_input_without_connecting_by_default(monkeypatch, tmp_path):
    read = MagicMock(side_effect=AssertionError("dry run must not connect"))
    monkeypatch.setattr(register_pc_policy, "get_connection", read)
    fixture_file = tmp_path / "test-policy.json"
    fixture_file.write_text(json.dumps(FEE_FIELDS), encoding="utf-8")

    assert (
        register_pc_policy.main(
            [
                "--company-id",
                "7",
                "--effective-at",
                "2026-01-01T09:00:00+09:00",
                "--fees-file",
                str(fixture_file),
            ]
        )
        == 0
    )

    read.assert_not_called()
