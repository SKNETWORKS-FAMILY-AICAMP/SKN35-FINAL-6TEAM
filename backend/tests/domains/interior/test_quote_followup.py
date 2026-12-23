"""Regression cases use fictional stock and exercise state separately from wording."""

import pytest

from app.domains.interior.consultation import quote_dialogue as quotes
from app.domains.interior.consultation.followup import QuoteFacts, memory_only
from app.domains.interior.consultation.quote_catalog import QuoteItem
from app.domains.interior.consultation.requirements import Requirements, update_requirements


def test_possession_is_not_synonymous_with_leaving_the_basket():
    owned = quotes.update_owned([], "거울과 벤치는 계속 쓰고, 의자는 구매에서 빼요.")
    assert owned == ["거울", "벤치"]
    assert quotes.update_owned(owned, "매장에 벤치가 없어요?") == owned
    assert quotes.update_owned(owned, "예산만 낮출게요.") == owned
    assert quotes.update_owned(owned, "거울은 처분했고 의자는 이미 있어요.") == ["벤치", "의자"]
    assert memory_only("지금 한도와 갖고 있는 가구가 뭐였죠?")


def test_noun_after_measurement_and_store_question_reach_catalog(monkeypatch):
    q = "3.2m × 3.5m 방에서 쓸 거예요. 25만 원이면 어떤 식탁이 있고 가격은 얼마죠?"
    room = update_requirements(Requirements(), q).room_mm
    assert room == (3200, 3500)
    found = []

    def find(company, roles, *, room_mm):
        found.append((company, roles, room_mm))
        return {}

    monkeypatch.setattr(quotes, "find_quote_items", find)
    reply = quotes.build_quote_reply(q, quotes.QuoteRequest(), company_id=42, room_mm=room)
    assert found == [(42, ("table",), room)]
    assert reply.facts["missing"] == ["식탁"]
    assert quotes.update_owned([], q) == []


@pytest.mark.parametrize(("budget", "balance"), [(200_000, 3400), (196_600, 0), (180_000, -16600)])
def test_followup_keeps_reference_and_reads_fresh_price(monkeypatch, budget, balance):
    fetched = []

    def find(company, roles, *, room_mm, skus):
        fetched.append((company, roles, skus))
        return {"desk": QuoteItem("가상 책상", "keep", 196_600, 800, 600, "하양")}

    monkeypatch.setattr(quotes, "find_quote_items", find)
    r = quotes.build_quote_reply(
        f"예산을 {budget:,}원으로 정정할게요. 같은 제품이면 얼마나 남죠?",
        quotes.QuoteRequest(True, 240000, ("desk",)),
        company_id=42,
        room_mm=None,
        offered={"desk": {"sku": "keep", "name": "가상 책상"}},
    )
    assert fetched == [(42, ("desk",), {"desk": "keep"})]
    assert r.facts["remaining_krw"] == balance


def test_singular_reference_requires_disambiguation_before_lookup():
    prior = quotes.QuoteRequest(True, 320000, ("desk", "chair"))
    offered = {role: {"sku": role, "name": role} for role in prior.categories}
    reply = quotes.build_quote_reply(
        "그 제품은 얼마죠?", prior, company_id=42, room_mm=None, offered=offered
    )
    assert reply.facts == {"needs_reference": True}
    assert reply.state == prior


def test_draft_must_match_roles_and_exact_values():
    facts = QuoteFacts.for_question(
        "그 상품 가격과 예산에서 남는 금액은요?",
        quotes.QuoteRequest(True, 200000, ("desk",)),
        {"items": {"desk": {"name": "가상 책상", "price": 162800}}, "remaining_krw": 37200},
        [],
    )
    assert facts.accepts("가상 책상은 16만 2천 800원이고 37,200원이 남아요.")
    assert not facts.accepts("가상 책상은 37,200원이고 162,800원이 남아요.")
    assert not facts.accepts("가상 책상은 162,800원이고 37,000원이 남아요.")
    assert not facts.accepts("가상 책상은 162,800원이고 37,200원이 부족해요.")


def test_recall_keeps_owned_and_wanted_furniture_separate():
    question = "지금 방 크기랑 예산, 이미 갖고 있는 가구와 새로 살 가구를 다시 정리해줘."
    facts = QuoteFacts.for_question(
        question, quotes.QuoteRequest(True, 200000, ("desk",)), {}, ["침대"], room_mm=(3200, 4000)
    )
    prefix = "방 크기는 3200mm x 4000mm이며 현재 예산은 20만 원입니다. "
    assert facts.accepts(prefix + "이미 침대를 갖고 있고 새로 구매할 가구는 책상입니다.")
    assert facts.accepts(" ".join(facts.sentences()))
    labeled = (
        "방 크기는 가로 3200mm × 세로 4000mm이며, 예산은 200,000 원입니다. "
        "이미 보유한 가구는 침대이고, 새로 살 가구는 책상입니다."
    )
    assert facts.accepts(labeled)
    assert not facts.accepts(labeled.replace("4000mm", "4100mm"))
    assert not facts.accepts(labeled.replace("3200mm", "3200cm"))
    for draft in (
        "이미 책상을 갖고 있고 새로 구매할 가구는 침대입니다.",
        "보유 가구는 침대입니다.",
        "이미 침대와 책상이 있고 새로 살 가구는 책상입니다.",
        "보유 가구는 침대입니다. 새로 살 가구는 책상과 의자입니다.",
        "보유 가구는 침대입니다. 책상은 사지 않습니다.",
    ):
        assert not facts.accepts(prefix + draft)
    assert not facts.accepts(" ".join(facts.sentences()).replace("200,000", "500,000"))


def test_recall_does_not_claim_unreported_ownership():
    facts = QuoteFacts.for_question(
        "지금까지 말한 방 크기와 현재 예산, 새로 살 가구를 다시 정리해줘.",
        quotes.QuoteRequest(True, 400000, ("bed", "desk")),
        {},
        [],
        room_mm=(3200, 4000),
    )
    summary = "방 크기는 가로 3200mm, 세로 4000mm이며 현재 예산은 400,000원입니다. "
    assert facts.accepts(summary + "새로 살 가구는 침대와 책상입니다.")
    assert not facts.accepts(summary + "새로 살 가구는 침대와 책상이며, 보유 가구는 없습니다.")
    assert not facts.accepts(summary + "새로 살 가구는 책상입니다.")


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("배송비가 3만 원이면 예산 안에 들어?", ("배송비", 30000)),
        ("설치비가 5만 원 더 붙어도 돼?", ("설치비", 50000)),
        ("책상 가격이 20만 원이면 얼마 남지?", ("desk", 200000)),
        ("소파 가격이 350,000원이라면?", ("sofa", 350000)),
        ("배송비가 3만 원 맞나요?", None),
        ("설치비는 얼마야?", None),
        ("예산을 10만 원 줄여줘.", None),
        ("예산은 20만원. 배송비 3만원은 확정인가요?", None),
    ],
)
def test_cost_hypothesis_only_uses_a_conditional_amount(question, expected):
    assert quotes.cost_hypothesis(question) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("예산을 27만 원에서 21만 원으로 낮춰요.", 210000),
        ("예산을 3만 원만큼 줄여요.", 240000),
        ("상품 가격이 21만 원 맞나요?", 270000),
        ("설치비가 5만 원 더 붙어도 돼?", 270000),
        ("예산을 10만 원 줄이면 어때?", 270000),
        ("예산을 10만 원 줄이지 마", 270000),
        ("예산을 30만 원 줄여줘.", 270000),
        ("예산을 3만 원 더 늘려줘", 300000),
    ],
)
def test_budget_correction_is_not_a_price_confirmation(text, expected):
    assert quotes._budget(text, list(quotes._MONEY.finditer(text)), 270000) == expected


def test_price_lookup_without_a_budget_and_explicit_alternative(monkeypatch):
    calls = []

    def find(company, roles, *, room_mm, **filters):
        calls.append(filters)
        return {"table": QuoteItem("가상 식탁", "T2", 83_000, 500, 600, "갈색")}

    monkeypatch.setattr(quotes, "find_quote_items", find)
    first = quotes.build_quote_reply(
        "이 매장의 식탁 가격은 얼마인가요?", quotes.QuoteRequest(), company_id=4, room_mm=None
    )
    assert first.facts["subtotal_krw"] == 83000 and first.facts["remaining_krw"] is None
    quotes.build_quote_reply(
        "아까 보던 식탁 대신 다른 식탁을 추천해 주세요.",
        quotes.QuoteRequest(True, 100000, ("table",)),
        company_id=4,
        room_mm=None,
        offered={"table": {"sku": "T1", "name": "처음 식탁"}},
    )
    assert calls == [{}, {"exclude_skus": ("T1",)}]


def test_desk_preferences_are_incremental_and_scoped_to_the_work_surface():
    prefs = quotes.update_desk_preferences({}, "업무용 책상이 필요해요.")
    assert prefs == {"purpose": "업무"}
    assert quotes.update_desk_preferences(prefs, "한도만 올리고 방은 넓게 쓸래요.") == prefs
    wide = quotes.update_desk_preferences(prefs, "서류를 펼쳐 놓을 큰 상판이면 좋겠어요.")
    assert wide == {"purpose": "업무", "surface": "wide"}
    assert quotes.update_desk_preferences(wide, "작은 책상으로 바꿀래요.")["surface"] == "compact"


def test_balance_only_accepts_short_correct_drafts_but_rejects_wrong_money_roles():
    fact = QuoteFacts.for_question(
        "그걸 사면 얼마 남을까요?",
        quotes.QuoteRequest(True, 241000, ("table",)),
        {"items": {"table": {"name": "가상 식탁", "price": 175300}}, "remaining_krw": 65700},
        [],
    )
    for answer in (
        "65,700원이 남아요.",
        "잔액은 65,700원이에요.",
        "가상 식탁을 사면 6만 5700원이 남아요.",
    ):
        assert fact.accepts(answer)
    for answer in (
        "175,300원이 남아요.",
        "65,700원이 부족해요.",
        "가격은 65,700원이고 65,700원이 남아요.",
    ):
        assert not fact.accepts(answer)
    assert fact.accepts("가상 식탁(175,300원)을 사면 65,700원이 남아요.")
    assert not fact.accepts("가상 식탁(65,700원)을 사면 65,700원이 남아요.")


def test_surface_reason_requires_the_customer_goal_and_actual_measurements():
    basket = quotes.QuoteRequest(True, 220000, ("desk",))
    catalog = {
        "items": {
            "desk": {"name": "가상 책상", "price": 154000, "width_mm": 1250, "depth_mm": 650}
        },
        "remaining_krw": 66000,
        "desk_selection": {"basis": "wide", "within_budget": True},
    }
    fact = QuoteFacts.for_question(
        "이걸 고른 이유가 뭔가요?",
        basket,
        catalog,
        ["벤치"],
        room_mm=(3100, 3500),
        preferences={"purpose": "공부", "surface": "wide"},
    )
    assert fact.accepts(
        "공부방에서 교재를 펼쳐 쓰기에 좋은 가상 책상을 골랐어요. 가로 125cm, 깊이 65cm예요."
    )
    assert not fact.accepts("공부방에서 교재를 펼치기 좋은 가상 책상은 150×65cm예요.")
    assert not fact.accepts("가상 책상이 154,000원이라 예산 안이에요.")
    repick = QuoteFacts.for_question(
        "서류를 펼쳐 둘 수 있게 새로 골라 주세요.",
        basket,
        catalog,
        ["벤치"],
        room_mm=(3100, 3500),
        preferences={"purpose": "업무", "surface": "wide"},
        preference_changed=True,
    )
    assert repick.accepts("가상 책상(1250×650mm)은 넓은 작업면이 있어요. 가격은 154,000원이에요.")
    assert not repick.accepts("가상 책상(1250×650mm)이 예산 안이에요.")
