"""Fictional seller inventory with independently retrieved product references."""

import json
from unittest.mock import patch
from uuid import uuid4

from app.api import interior_consult
from app.contracts.interior_consult import FurnitureMessageIn
from app.domains.interior.consultation import recommendation
from app.domains.interior.consultation.quote_catalog import QuoteItem


def product(sku, price, width, kind):
    return QuoteItem(sku, sku, price, width, 600, "white", f"https://example.test/{sku}", 900, kind)


def test_retrieved_fit_and_budget_determine_the_product_in_the_actual_chat(monkeypatch):
    sofas = [
        product("two", 100, 1400, "2-seat sofa"),
        product("three", 220, 1900, "3-seat sofa"),
        product("missing-doc", 130, 1800, "3-seat sofa"),
        product("over", 470, 2100, "3-seat sofa"),
    ]
    desks = [product("small", 90, 700, "desk"), product("wide", 140, 1400, "desk")]

    def stock(company, roles, *, room_mm, skus):
        assert company == 17 and room_mm == (3000, 6000)
        return {
            role: [
                i
                for i in (sofas if role == "sofa" else desks)
                if role not in skus or i.sku == skus[role]
            ]
            for role in roles
        }

    monkeypatch.setattr(recommendation, "_available_items", stock)
    refs = {
        i.source_url: {"chunk_key": f"INTCAT:IKEA:{i.sku}", "target": i.name}
        for i in sofas + desks
        if i.sku != "missing-doc"
    }
    monkeypatch.setattr(recommendation, "_references", lambda: refs)

    def answer(budget, locked=None):
        body = FurnitureMessageIn(
            session_id=uuid4(),
            turn_id=uuid4(),
            question="추천한 걸로 가자",
            screen_note=json.dumps(
                {
                    "recommendation": "quote",
                    "step": "pick",
                    "budget_krw": budget,
                    "room_mm": [3000, 6000],
                    "wanted": ["sofa", "desk"],
                    "selected_skus": locked or {},
                    "subtotal_krw": 1,
                }
            ),
        )
        return interior_consult._answer(
            17,
            body,
            body.question,
            [{"role": "user", "content": "3인용 소파와 상판이 넓은 책상이 필요해"}],
        )

    assert [s.title for s in answer(400).sources] == ["three", "wide"]
    assert [s.title for s in answer(320).sources] == ["three", "small"]
    assert [s.title for s in answer(400, {"desk": "small"}).sources] == ["three", "small"]
    assert answer(200).sources == []
    with patch.dict(refs, {}, clear=True):
        assert answer(400).sources == []
