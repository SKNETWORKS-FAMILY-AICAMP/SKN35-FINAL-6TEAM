"""Interior quote rules covered by the unit QA cases, without a real database."""

from unittest.mock import MagicMock

from app.domains.interior.consultation import quote_catalog, quote_dialogue, requirements
from app.domains.interior.consultation.quote_catalog import QuoteItem
from app.domains.interior.consultation.quote_dialogue import QuoteRequest


def test_centimetres_are_converted_to_millimetres():
    assert requirements._to_mm("190", "cm") == 1900


def test_catalog_excludes_a_product_wider_than_the_available_room(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [
        ("desk", "테스트 책상", "QA-WIDE", 450000, {"width_mm": 2200, "depth_mm": 600}, ""),
        ("desk", "테스트 책상", "QA-EDGE", 450000, {"width_mm": 1900, "depth_mm": 600}, ""),
    ]
    monkeypatch.setattr(quote_catalog, "get_pooled_connection", lambda: connection)

    found = quote_catalog.find_quote_items(17, ("desk",), room_mm=(1900, 1500))

    assert found["desk"].sku == "QA-EDGE"
    assert found["desk"].width_mm == 1900


def test_quote_subtotal_uses_the_three_catalog_prices(monkeypatch):
    items = {
        name: QuoteItem(name, f"QA-{name}", price, 500, 500, "")
        for name, price in (("bed", 450000), ("desk", 90000), ("chair", 60000))
    }
    monkeypatch.setattr(quote_dialogue, "find_quote_items", lambda *_a, **_kw: items)
    state = QuoteRequest(active=True, categories=tuple(items), budget=600000)

    result = quote_dialogue.build_quote_reply(
        "견적 다시 보여주세요", state, company_id=17, room_mm=None
    )

    assert result.facts["subtotal_krw"] == 600000
    assert result.facts["remaining_krw"] == 0
    assert result.recommended_skus == ("QA-bed", "QA-desk", "QA-chair")


def test_lower_budget_does_not_recommend_the_over_budget_quote(monkeypatch):
    items = {"desk": QuoteItem("테스트 책상", "QA-DESK", 600000, 1200, 600, "")}
    monkeypatch.setattr(quote_dialogue, "find_quote_items", lambda *_a, **_kw: items)
    state = QuoteRequest(active=True, categories=("desk",), budget=600000)

    result = quote_dialogue.build_quote_reply(
        "예산을 50만원으로 변경해 주세요", state, company_id=17, room_mm=None
    )

    assert result.state.budget == 500000
    assert result.facts["remaining_krw"] == -100000
    assert result.recommended_skus == ()


def test_missing_priced_catalog_item_does_not_generate_a_recommendation(monkeypatch):
    monkeypatch.setattr(quote_dialogue, "find_quote_items", lambda *_a, **_kw: {})
    state = QuoteRequest(active=True, categories=("desk",), budget=500000)

    result = quote_dialogue.build_quote_reply("견적 보여주세요", state, company_id=17, room_mm=None)

    assert result.facts["items"] == {}
    assert result.facts["remaining_krw"] is None
    assert result.recommended_skus == ()


def test_exclude_future_policy():
    """UT-MD-12: run the date filter against an isolated, read-only policy row."""
    import sqlite3
    from contextlib import closing

    from app.db.reference_quotes import effective_policy

    with closing(sqlite3.connect(":memory:")) as db:

        class PolicyCursor:
            def execute(self, sql, params):
                query = (
                    "WITH policies AS (SELECT 1 policy_id, 17 company_id, 2 version, "
                    "'{}' fees, '2026-12-01 00:00:00' effective_at) " + sql.replace("%s", "?")
                )
                self.row = db.execute(query, (params[0], str(params[1]))).fetchone()

            def fetchone(self):
                return self.row

        cursor = PolicyCursor()
        assert effective_policy(cursor, 17, "2026-11-30T23:59:59+00:00") is None
