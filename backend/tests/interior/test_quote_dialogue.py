"""Customer quotes against explicitly fictional catalog rows."""

import pytest

from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID
from app.domains.interior.consultation import __main__ as cli
from app.domains.interior.consultation import quote_dialogue
from app.domains.interior.consultation.quote_catalog import QuoteItem


@pytest.fixture
def shop(monkeypatch):
    catalog = {
        "bed": QuoteItem("시험용 침대 프레임", "TEST-BED", 180000, 900, 1900, "흰색"),
        "desk": QuoteItem(
            "시험용 책상", "TEST-DESK", 70000, 1000, 500, "갈색", "https://shop.example/desk"
        ),
    }
    calls = []

    def find(company_id, categories, *, room_mm=None):
        calls.append((company_id, categories, room_mm))
        return {category: catalog[category] for category in categories if category in catalog}

    monkeypatch.setattr(quote_dialogue, "find_quote_items", find)
    return calls


def run_cli(capsys, *questions, company=None):
    args = ["consult"]
    if company:
        args.extend(["--company-id", str(company)])
    for question in questions:
        args.extend(["-q", question])
    assert cli.main(args) == 0
    return capsys.readouterr().out.split("상담> ")[1:]


@pytest.mark.parametrize(
    ("question", "skus", "no_match"),
    [
        ("책상과 침대 견적 25만 원으로 해주세요.", ("TEST-DESK", "TEST-BED"), False),
        ("책상과 의자 견적 25만 원으로 해주세요.", ("TEST-DESK",), False),
        ("침대와 책상 견적 20만 원으로 해주세요.", (), True),
        ("의자 견적 25만 원으로 해주세요.", (), True),
        ("침대 견적 내주세요.", (), None),
    ],
)
def test_quote_reply_reports_only_matching_skus(shop, question, skus, no_match):
    state = quote_dialogue.QuoteRequest()
    options = {"company_id": 17, "room_mm": (3200, 4000)}
    reply = quote_dialogue.build_quote_reply(question, state, **options)

    assert reply is not None
    assert reply.recommended_skus == skus
    assert reply.no_matching_products is no_match
    assert quote_dialogue.quote_turn(question, state, **options) == (reply.state, reply.text)
    if no_match is None:
        assert shop == []
    else:
        assert shop[0] == (17, reply.state.categories, (3200, 4000))


def test_asks_budget_then_prices_basket_and_revises_items_and_budget(shop, capsys):
    clarify, first, over, owned = run_cli(
        capsys,
        "침대랑 책상 견적 부탁해요",
        "30만원이요",
        "예산을 20만원으로 낮춰주세요",
        "침대는 이미 있어요. 책상만요.",
    )
    assert "전체 상품 예산" in clarify
    assert "상품 합계 250,000원" in first and "남은 예산 50,000원" in first
    assert "SKU TEST-DESK" in first and "https://shop.example/desk" in first
    assert "50,000원 초과" in over
    assert "상품 합계 70,000원" in owned and "TEST-BED" not in owned
    assert shop[-1] == (INTERIOR_COMPANY_ID, ("desk",), None)


def test_only_purchased_roles_are_quoted_in_the_selected_company(shop, capsys):
    result, partial = run_cli(
        capsys,
        "방 320×400cm예요. 침대는 그대로 쓰고 책상 견적 10만 원으로요.",
        "의자도 추가해 주세요.",
        company=91,
    )
    assert shop == [(91, ("desk",), (3200, 4000)), (91, ("desk", "chair"), (3200, 4000))]
    assert "70,000원" in result and "TEST-BED" not in result and "IKEA UK" not in result
    assert "의자" in partial and "소계 70,000원" in partial and "전체 견적은 미정" in partial
    assert "상품 합계" not in partial


def test_room_reply_and_incremental_budget_keep_the_requested_item(shop, capsys):
    initial, measured, lower = run_cli(
        capsys,
        "30만원으로 살 수 있는 책상을 찾고 있어요.",
        "320×400cm",
        "예산을 10만원 줄여주세요.",
    )
    assert "방 안쪽 가로×세로" in initial and "SKU TEST-DESK" in initial
    assert "방 치수" in measured
    assert "200,000원" in lower and "남은 예산 130,000원" in lower
    assert shop[-1] == (INTERIOR_COMPANY_ID, ("desk",), (3200, 4000))


def test_budget_first_then_furniture_selection(shop, capsys):
    clarify, quote = run_cli(capsys, "50만원이요.", "침대랑 책상이요.")
    assert "새로 살 가구" in clarify
    assert "상품 합계 250,000원" in quote and "남은 예산 250,000원" in quote


def test_ownership_predicate_applies_to_grouped_items(shop, capsys):
    [reply] = run_cli(capsys, "침대와 의자는 이미 있어요. 책상 견적을 20만원으로 부탁해요.")
    assert shop[-1][1] == ("desk",) and "상품 합계 70,000원" in reply


@pytest.mark.parametrize(
    "condition", ["흰색 책상과 의자 두 개", "책상과 책장", "원목 책상", "배송비 포함 책상"]
)
def test_cannot_silently_drop_quantity_extra_product_or_cost_condition(condition, shop, capsys):
    clarification, budget, basic = run_cli(
        capsys,
        f"{condition} 30만 원으로 견적 부탁해요",
        "예산은 35만원이요",
        "기본형으로 해 주세요.",
    )
    assert "기본" in clarification and "SKU" not in clarification
    assert "앞서 요청" in budget and "SKU" not in budget
    assert "TEST-DESK" in basic and "350,000원" in basic
    assert len(shop) == 1


def test_quote_unavailable_has_no_total_or_products(monkeypatch, capsys):
    def unavailable(*args, **kwargs):
        raise OSError("test connection unavailable")

    monkeypatch.setattr(quote_dialogue, "find_quote_items", unavailable)
    question = "50만 원으로 침대랑 책상 견적 내줘"
    [reply] = run_cli(capsys, question)
    assert "조회할 수 없어" in reply and "상품 합계" not in reply
    result = quote_dialogue.build_quote_reply(
        question, quote_dialogue.QuoteRequest(), company_id=17, room_mm=None
    )
    assert result is not None
    assert result.recommended_skus == () and result.no_matching_products is None


def test_item_policy_question_is_answered_between_two_quote_turns(shop, capsys, monkeypatch):
    def policy(question, *, domain, company_id):
        assert (domain, company_id) == ("interior", 74)
        return {"text": "시험 판매사 안내", "sources": [{"title": "시험 정책", "url": ""}]}

    monkeypatch.setattr(cli, "answer_policy", policy)
    quoted, shipping, installation, revised, combined = run_cli(
        capsys,
        "30만원으로 침대와 책상 견적 내줘",
        "책상 배송비 얼마예요?",
        "침대 설치비 견적은요?",
        "침대는 빼고요",
        "배송비 포함 총 견적은요?",
        company=74,
    )
    assert "상품 합계 250,000원" in quoted
    assert all("시험 정책" in answer and "SKU" not in answer for answer in (shipping, installation))
    assert "TEST-DESK" in revised and "TEST-BED" not in revised
    assert "부대비용" in combined and "상품 합계" not in combined
    assert len(shop) == 2
