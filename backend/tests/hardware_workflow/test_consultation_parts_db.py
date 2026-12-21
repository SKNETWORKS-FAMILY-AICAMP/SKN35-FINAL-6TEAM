"""The database reader must preserve real identifiers, evidence and price provenance."""

import json
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock

import mysql.connector
import pytest

from app.domains.hardware.pc_consultation import parts_db


def test_local_qvl_requires_exact_kit_and_preserves_shop_verdict():
    board = dict(
        category="motherboard",
        id=1,
        model_number="PRIME B650M-R",
        source_key="verified-motherboard-35d749467cf4dcb9",
    )
    specs = dict(
        ram_type="DDR5",
        ram_form_factor="DIMM",
        speed_mtps=5600,
        modules_per_item=1,
        module_capacity_gb=16,
        capacity_gb=16,
        manufacturer_part_number="KF556C36BBE-16",
    )
    kit = dict(category="ram", id=2, brand="Kingston", model_number="KF556C36BBE-16", specs=specs)

    def records(existing=()):
        return list(parts_db.reviewed_documents.memory_records([board, kit], existing))

    # The 5600 kit has no Ryzen 9000 entry on this board, even though the 5200 kit does.
    assert [r["conditions"]["cpu_family"] for r in records()] == ["Ryzen 8000"]
    kit["model_number"] = "KF552C40BB-16"
    specs.update(manufacturer_part_number=kit["model_number"], speed_mtps=5200)
    rows = records()
    assert {r["conditions"]["cpu_family"] for r in rows} == {"Ryzen 8000", "Ryzen 9000"}
    assert all(
        r["compatibility_id"] < 0
        and r["support_status"] == "CONDITIONAL"
        and r["conditions"]["kits"] == 1
        and r["source_url"].startswith("https://www.asus.com/")
        for r in rows
    )
    assert len(records([{**rows[0], "support_status": "UNSUPPORTED"}])) == 1
    assert not records([{**rows[0], "support_status": "UNSUPPORTED", "conditions": {}}])
    for field, changed in (
        ("speed_mtps", 5600),
        ("modules_per_item", 2),
        ("capacity_gb", 32),
        ("manufacturer_part_number", "KF556C36BBE-16-V2"),
    ):
        kit["specs"] = {**specs, field: changed}
        assert not records()
    kit["specs"] = specs
    board["model_number"] += " WIFI"
    assert not records()


def case_record(part_id, color):
    specs = {
        "color": color,
        "_provenance": {
            "source": "docyx",
            "source_key": f"test-case-{color.lower()}",
            "raw_name": "Database test case",
            "price_status": "test",
            "price_basis": "USD_FX_REFERENCE",
        },
    }
    return {
        "part_id": part_id,
        "category": "case",
        "brand": "Test",
        "name": "Database test case [0123456789ab]",
        "model_number": f"Test {color}",
        "specs": json.dumps(specs),
        "power_draw_w": None,
        "current_price": Decimal("37500.00"),
        "price_checked_at": datetime(2026, 11, 1, 0, 0),
    }


def test_reads_shop_rows_and_only_their_pairwise_evidence(monkeypatch):
    db = MagicMock()
    catalog_cursor = db.cursor.return_value.__enter__.return_value
    white_record = case_record(196, "White")
    del white_record["price_checked_at"]
    catalog_cursor.fetchall.return_value = [case_record(171, "Black"), white_record]
    evidence = [{"compatibility_id": 1}]
    lookup = MagicMock(return_value=evidence)
    monkeypatch.setattr(parts_db, "get_connection", lambda: db)
    monkeypatch.setattr(parts_db, "list_compatibility", lookup)

    snapshot = parts_db.load_catalog(1, category="case")

    statement, parameters = catalog_cursor.execute.call_args.args
    assert "shop.company_id=%s" in statement and "source'=shop.source" in statement
    assert "p.stock_quantity>0" in statement
    assert "currency" not in statement
    assert "price_checked_at" not in statement
    assert parameters[:3] == (1, "docyx", 1)
    assert "LIMIT %s" in statement and parameters[-1] == parts_db.CANDIDATE_LIMIT
    lookup.assert_called_once_with(db, part_ids=[171, 196])
    assert snapshot.compatibility == evidence
    black, white = snapshot.parts
    assert (black["name"], white["name"]) == (
        "Database test case · Black",
        "Database test case · White",
    )
    assert black["id"] == 171 and black["price"] == 37500 and black["company_id"] == 1
    assert black["price_checked_at"] == "2026-11-01T00:00:00+00:00"
    assert white["price_checked_at"] is None
    assert black["data_status"] == "unverified" and black["price_status"] == "test"
    assert black["price_basis"] == "USD_FX_REFERENCE" and black["currency"] == "KRW"
    assert black["power_draw_w"] is None
    db.close.assert_called_once()


@pytest.mark.parametrize("company_id", [2, 0, None, True, "1"])
def test_unassigned_company_cannot_open_catalog(monkeypatch, company_id):
    connect = MagicMock()
    monkeypatch.setattr(parts_db, "get_connection", connect)
    assert parts_db.load_catalog(company_id) == parts_db.CatalogSnapshot([], [])
    connect.assert_not_called()


def test_platform_query_scopes_all_three_products_and_binds_the_selected_cpu():
    rows = {11: {"category": "cpu", "part_id": 11}, 22: {"category": "motherboard", "part_id": 22}}
    sql, params = parts_db._platform_query(
        "board.part_id", 1, rows, "motherboard", {"cpu": 8, "ram": 32}
    )
    assert params == [1, parts_db.SHOP_SOURCE, 1, 11, 8, 32]
    assert "currency" not in sql
    assert "price_checked_at" not in sql
    for alias in ("cpu", "board", "kit"):
        assert f"{alias}.specs->>'$._provenance.source'=shop.source" in sql
        assert f"{alias}.current_price>0" in sql
        assert f"{alias}.current_price=FLOOR({alias}.current_price)" in sql
    assert "c.check_type='CPU_SUPPORT'" in sql and "m.check_type='MEMORY_QVL'" in sql
    assert "cpu.part_id=%s" in sql and "board.part_id=%s" not in sql


def test_candidates_require_a_compatible_platform_with_room_for_the_rest_of_the_build(monkeypatch):
    db = MagicMock()
    cursor = db.cursor.return_value.__enter__.return_value
    bought_gpu = case_record(400, "Black") | {"category": "gpu", "current_price": 500_000}
    cursor.fetchall.side_effect = [[bought_gpu], []]
    monkeypatch.setattr(parts_db, "get_connection", lambda: db)
    monkeypatch.setattr(parts_db, "list_compatibility", lambda *args, **kwargs: [])

    parts_db.load_catalog(
        1,
        category="cpu",
        part_ids=[400],
        budget=300_000,
        all_candidates=True,
        survey={
            "mode": "new",
            "budget": 1_200_000,
            "_design": {"minimum_prices": {"gpu": 400_000, "case": 50_000, "psu": 80_000}},
        },
    )

    statement, params = cursor.execute.call_args.args
    assert "cpu.current_price + board.current_price + kit.current_price<=%s" in statement
    assert params[-2:] == (570_000, 300_000)


def test_market_prices_respect_the_designed_floor_and_ssd_before_taking_the_minimum(monkeypatch):
    db = MagicMock()
    cursor = db.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = []
    monkeypatch.setattr(parts_db, "get_connection", lambda: db)

    parts_db.load_catalog(
        1,
        include_market=True,
        survey={
            "mode": "replacement",
            "_design": {"minimum_specs": {"gpu": 8}, "requires_ssd": True},
        },
    )

    statement, params = cursor.execute.call_args.args
    assert "p.category<>%s" in statement
    assert "JSON_EXTRACT(p.specs,'$.vram_gb')" in statement
    assert "p.category<>'storage' OR UPPER" in statement
    assert statement.index("$.vram_gb") < statement.index("ranked WHERE pos=1")
    assert params == (1, parts_db.SHOP_SOURCE, 1, "gpu", 8)


def test_failed_connection_cannot_fall_back_to_a_snapshot(monkeypatch):
    connect = MagicMock(side_effect=mysql.connector.Error("test host unavailable"))
    monkeypatch.setattr(parts_db, "get_connection", connect)
    with pytest.raises(parts_db.PartsCatalogError, match="부품 DB") as raised:
        parts_db.load_catalog(1)
    assert "test host" not in str(raised.value)


def test_memory_generation_and_partner_evidence_limit_rows_in_sql(monkeypatch):
    db = MagicMock()
    cursor = db.cursor.return_value.__enter__.return_value
    board = case_record(711, "Black") | {"category": "motherboard"}
    specs = json.loads(board["specs"])
    board["specs"] = json.dumps({**specs, "ram_type": "DDR5", "ram_form_factor": "DIMM"})
    cursor.fetchall.side_effect = [[board], []]
    monkeypatch.setattr(parts_db, "get_connection", lambda: db)
    monkeypatch.setattr(parts_db, "list_compatibility", lambda *a, **kw: [])
    parts_db.load_catalog(1, part_ids=[711], category="ram", budget=150_000)
    query, params = cursor.execute.call_args.args
    assert "DDR5" in params and "DIMM" in params
    assert query.index("ram_type") < query.index("LIMIT")
    assert params[-3:] == ("MEMORY_QVL", 711, parts_db.CANDIDATE_LIMIT)
    assert "peer.specs->>'$._provenance.source'=p.specs->>'$._provenance.source'" in query
