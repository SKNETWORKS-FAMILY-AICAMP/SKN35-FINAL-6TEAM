"""Fictional seller inventory with independently retrieved product references."""

import json
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

from app.api import interior_consult
from app.contracts.interior_consult import FurnitureMessageIn
from app.domains.interior.consultation import recommendation
from app.domains.interior.consultation.quote_catalog import QuoteItem


def test_price_or_deferral_cannot_select_the_basket():
    generation = interior_consult.generation
    with (
        patch.object(generation, "local_enabled", return_value=False),
        patch.object(generation.llm, "generate") as model,
    ):
        model.return_value.intent = "select_all_recommended"
        for question in (
            "그 구성이면 얼마예요?",
            "아직 담지 말아줘",
            "가격만 알려주세요",
            "그 조합에서 소파 빼면 얼마예요?",
        ):
            assert generation.recommendation_intent(question, [], ["bed"]) == "chat"
        model.return_value.intent = "price_current_basket"
        assert generation.recommendation_intent("그 구성이면 얼마예요?", [], ["bed"]) == "price"
    with (
        patch.object(generation, "local_enabled", return_value=True),
        patch.object(generation, "_local_reply") as local,
    ):
        for label, intent in (
            ("select_all_recommended", "quote"),
            ("show_candidates", "preview"),
            ("잘 모르겠어요", "chat"),
        ):
            local.return_value.text = label
            assert generation.recommendation_intent("이 구성으로 부탁해요", [], ["bed"]) == intent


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

    def answer(
        budget, locked=None, mode="quote", wish="3인용 소파와 상판이 넓은 책상이 필요해", **screen
    ):
        body = FurnitureMessageIn(
            session_id=uuid4(),
            turn_id=uuid4(),
            question="추천한 걸로 가자",
            screen_note=json.dumps(
                {
                    "recommendation": mode,
                    "step": "pick",
                    "budget_krw": budget,
                    "room_mm": [3000, 6000],
                    "wanted": ["sofa", "desk"],
                    "selected_skus": locked or {},
                    "subtotal_krw": 1,
                    **screen,
                }
            ),
        )
        return interior_consult._answer(
            17,
            body,
            body.question,
            [{"role": "user", "content": wish}],
        )

    assert [s.title for s in answer(400).sources] == ["three", "wide"]
    assert [s.title for s in answer(320).sources] == ["three", "small"]
    assert [s.title for s in answer(400, {"desk": "small"}).sources] == ["three", "small"]
    assert answer(400).action == "apply_recommended_build"
    assert answer(400, mode="preview").action is None
    assert answer(200).action is None
    with patch.object(interior_consult.generation, "recommendation_intent", return_value="quote"):
        result = answer(
            400,
            {"desk": "wide"},
            mode="interpret",
            wish="소파와 책상이 필요해",
            offered_skus={"sofa": "two", "desk": "small"},
        )
        assert result.action == "apply_recommended_build"
        assert [s.title for s in result.sources] == ["two", "wide"]
    with patch.object(interior_consult.generation, "recommendation_intent", return_value="preview"):
        assert answer(400, mode="interpret").action is None
    with patch.object(interior_consult.generation, "recommendation_intent", return_value="price"):
        priced = answer(400, mode="interpret", offered_skus={"sofa": "three", "desk": "small"})
        assert priced.kind == "consultation" and priced.action is None
        assert [s.title for s in priced.sources] == ["three", "small"] and "310원" in priced.text
        assert not answer(400, mode="interpret", offered_skus={"desk": "small"}).sources
    sofas[1] = replace(sofas[1], height_mm=2410)
    assert [s.title for s in answer(400, wish="소파와 책상이 필요해", ceiling_mm=2300).sources] == [
        "two",
        "wide",
    ]
    assert answer(400, ceiling_mm=2300).action is None
    assert answer(400, {"sofa": "three"}, ceiling_mm=2300).action is None
    with patch.dict(refs, {}, clear=True):
        result = answer(400)
        assert result.sources == [] and result.action is None


def test_recommendation_does_not_consent_to_apply():
    generation = interior_consult.generation
    with (
        patch.object(generation, "_base_enabled", return_value=True),
        patch.object(generation, "_base_reply") as model,
    ):
        model.return_value.intent = "select_all_recommended"
        assert (
            generation.recommendation_intent("추천해 줘. 확정은 나중에 할게", [], ["desk"])
            == "preview"
        )
        assert generation.recommendation_intent("그대로 적용해 줘", [], ["desk"]) == "quote"
