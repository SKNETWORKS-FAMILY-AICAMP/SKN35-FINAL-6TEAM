"""Fictional catalog rows exercise customer pricing and furniture footprints."""

from unittest.mock import MagicMock

import pytest

from app.domains.interior.consultation import quote_catalog


def row(category, sku, price, size, product_type):
    specs = {"product_type": product_type}
    if size:
        specs.update(width_mm=size[0], depth_mm=size[1])
    return category, f"가상 제품 {sku}", sku, price, specs, "흰색"


@pytest.fixture
def catalog(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    monkeypatch.setattr(quote_catalog, "get_pooled_connection", lambda: connection)
    return cursor


def test_quote_uses_only_seller_priced_stock_and_matching_product_types(catalog):
    catalog.fetchall.return_value = [
        row("table", "side", 1000, (400, 400), "Bedside table"),
        row("chair_stool_bench", "bench", 2000, (800, 400), "Bench"),
        row("chair_stool_bench", "chair1", 3000, (500, 500), "Chair"),
        row("table", "table1", 5000, (800, 800), "Dining table"),
    ]
    result = quote_catalog.find_quote_items(17, ("table", "chair"))
    assert [(item.sku, item.price) for item in result.values()] == [
        ("table1", 5000),
        ("chair1", 3000),
    ]
    assert all(item.source_url is None for item in result.values())
    sql, params = catalog.execute.call_args.args
    assert "i.company_id=%s" in sql and "c.domain_id AS BINARY)='interior'" in sql
    assert "i.stock>0 AND i.price>0" in sql
    assert params == (17, "table", "chair_stool_bench", "chair")


def test_room_fit_chooses_lowest_jointly_feasible_price_including_rotation(catalog):
    catalog.fetchall.return_value = [
        row("desk", "unknown", 1000, None, "Desk"),
        row("desk", "big", 2000, (1900, 1900), "Desk"),
        row("desk", "small", 3000, (800, 1400), "Desk"),
        row("bed", "bed1", 5000, (2000, 1000), "Bed frame"),
    ]
    found = quote_catalog.find_quote_items(17, ("bed", "desk"), room_mm=(1800, 2000))
    assert [r.sku for r in found.values()] == ["bed1", "small"]
    assert quote_catalog.find_quote_items(17, ("bed", "desk"), room_mm=(1400, 2000)) == {}
    assert quote_catalog.find_quote_items(17, ("bed", "desk"))["desk"].sku == "unknown"


def test_two_individually_affordable_items_may_need_a_different_footprint(catalog):
    catalog.fetchall.return_value = [
        row("desk", "desk1", 5000, (1100, 800), "Desk"),
        row("bed", "wide", 10000, (1500, 1900), "Bed frame"),
        row("bed", "narrow", 11000, (1000, 1900), "Bed frame"),
    ]
    found = quote_catalog.find_quote_items(17, ("bed", "desk"), room_mm=(2000, 2000))
    assert found["bed"].sku == "narrow" and found["desk"].sku == "desk1"


def test_desk_surface_compares_stock_within_budget_and_room_and_keeps_a_reference(catalog):
    catalog.fetchall.return_value = [
        row("desk", "saving", 86000, (900, 500), "Desk"),
        row("desk", "outside", 90000, (4100, 3400), "Desk"),
        row("desk", "worktop", 135000, (1350, 650), "Desk"),
        row("desk", "costly", 250000, (1550, 800), "Desk"),
    ]

    def select(surface, budget, **kwargs):
        return quote_catalog.select_desk(5, (3200, 2900), budget, surface, **kwargs)

    small, choice = select(None, 155000)
    assert small["desk"].sku == "saving" and choice["basis"] == "lowest_price"
    wide, choice = select("wide", 155000)
    assert wide["desk"].sku == "worktop" and choice["comparison"]["price"] == 86000
    held, choice = select("wide", 120000, sku="worktop")
    assert held["desk"].sku == "worktop" and not choice["within_budget"]
    assert select("wide", 120000)[0]["desk"].sku == "saving"
    assert select("compact", 260000)[0]["desk"].sku == "saving"
    assert select("wide", 150000, sku="gone") == ({}, {})
