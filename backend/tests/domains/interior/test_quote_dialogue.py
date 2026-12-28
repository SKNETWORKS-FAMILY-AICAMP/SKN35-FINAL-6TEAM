"""Customer quotes against explicitly fictional catalog rows."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.api import interior_consult as api
from app.companies import policy_consultation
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


@pytest.fixture
def run_cli(monkeypatch, capsys):
    requests = []
    monkeypatch.setattr(cli.llm, "enabled", lambda: True)
    # Shipping questions still go through policy routing, but this fictional seller has no policy.
    monkeypatch.setattr(policy_consultation, "load_policy", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        cli,
        "open_retriever",
        lambda *a, **kw: nullcontext(
            SimpleNamespace(
                search_official=lambda q: None,
                search=lambda *a, **kw: [],
            )
        ),
    )

    def generate(schema, instructions, inputs, *, verbosity):
        assert verbosity == "low"
        requests.append(inputs)
        return schema(
            text=f"가상 모델 응답 {len(requests)}",
            citations=[doc["id"] for doc in inputs["documents"]],
        )

    monkeypatch.setattr(cli.llm, "generate", generate)

    def run(*questions, company=None):
        args = ["consult"]
        if company:
            args.extend(["--company-id", str(company)])
        for question in questions:
            args.extend(["-q", question])
        assert cli.main(args) == 0
        output = capsys.readouterr().out.split("상담> ")[1:]
        assert len(output) == len(questions) == len(requests)
        for i, (printed, req) in enumerate(zip(output, requests, strict=True)):
            assert printed.splitlines()[0] == f"가상 모델 응답 {i + 1}"
            assert [line["content"] for line in req["history"] if line["role"] == "user"] == list(
                questions[:i]
            )
        return requests

    return run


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
    if no_match is None:
        assert shop == []
    else:
        assert shop[0] == (17, reply.state.categories, (3200, 4000))


def test_asks_budget_then_prices_basket_and_revises_items_and_budget(shop, run_cli):
    clarify, first, over, owned = run_cli(
        "침대랑 책상 견적 부탁해요",
        "30만원이요",
        "예산을 20만원으로 낮춰주세요",
        "침대는 이미 있어요. 책상만요.",
    )
    assert clarify["server"]["catalog"]["needs_budget"]
    assert (
        first["server"]["catalog"]["subtotal_krw"] == 250_000
        and first["server"]["catalog"]["remaining_krw"] == 50_000
    )
    assert first["server"]["catalog"]["items"]["desk"]["sku"] == "TEST-DESK"
    assert first["server"]["catalog"]["items"]["desk"]["source_url"] == "https://shop.example/desk"
    assert over["server"]["catalog"]["remaining_krw"] == -50_000
    assert (
        owned["server"]["catalog"]["subtotal_krw"] == 70_000
        and "bed" not in owned["server"]["catalog"]["items"]
    )
    assert shop[-1] == (INTERIOR_COMPANY_ID, ("desk",), None)


def test_only_purchased_roles_are_quoted_in_the_selected_company(shop, run_cli):
    result, partial = run_cli(
        "방 320×400cm예요. 침대는 그대로 쓰고 책상 견적 10만 원으로요.",
        "의자도 추가해 주세요.",
        company=91,
    )
    assert shop == [(91, ("desk",), (3200, 4000)), (91, ("desk", "chair"), (3200, 4000))]
    catalog = result["server"]["catalog"]
    assert catalog["subtotal_krw"] == 70_000 and "bed" not in catalog["items"]
    assert "IKEA UK" not in catalog["price_basis"]
    partial = partial["server"]["catalog"]
    assert partial["missing"] == ["의자"] and partial["subtotal_krw"] == 70_000
    assert partial["remaining_krw"] is None


def test_room_reply_and_incremental_budget_keep_the_requested_item(shop, run_cli):
    initial, measured, lower = run_cli(
        "30만원으로 살 수 있는 책상을 찾고 있어요.",
        "320×400cm",
        "예산을 10만원 줄여주세요.",
    )
    assert initial["server"]["catalog"]["fit_check"] is None
    assert initial["server"]["catalog"]["items"]["desk"]["sku"] == "TEST-DESK"
    assert measured["server"]["catalog"]["fit_check"] == "individual_footprints"
    assert lower["conditions"]["basket"]["budget"] == 200_000
    assert lower["server"]["catalog"]["remaining_krw"] == 130_000
    assert shop[-1] == (INTERIOR_COMPANY_ID, ("desk",), (3200, 4000))


def test_budget_first_then_furniture_selection(shop, run_cli):
    clarify, quote = run_cli("50만원이요.", "침대랑 책상이요.")
    assert clarify["server"]["catalog"]["needs_categories"]
    assert (
        quote["server"]["catalog"]["subtotal_krw"]
        == quote["server"]["catalog"]["remaining_krw"]
        == 250_000
    )


def test_ownership_predicate_applies_to_grouped_items(shop, run_cli):
    [reply] = run_cli("침대와 의자는 이미 있어요. 책상 견적을 20만원으로 부탁해요.")
    assert shop[-1][1] == ("desk",) and reply["server"]["catalog"]["subtotal_krw"] == 70_000


@pytest.mark.parametrize(
    "condition", ["흰색 책상과 의자 두 개", "책상과 책장", "원목 책상", "배송비 포함 책상"]
)
def test_cannot_silently_drop_quantity_extra_product_or_cost_condition(condition, shop, run_cli):
    clarification, budget, basic = run_cli(
        f"{condition} 30만 원으로 견적 부탁해요",
        "예산은 35만원이요",
        "기본형으로 해 주세요.",
    )
    assert clarification["server"]["catalog"]["unchecked_constraint"]
    assert budget["server"]["catalog"]["pending_constraint"]
    assert "items" not in budget["server"]["catalog"]
    assert basic["server"]["catalog"]["items"]["desk"]["sku"] == "TEST-DESK"
    assert basic["conditions"]["basket"]["budget"] == 350_000
    assert len(shop) == 1


def test_quote_unavailable_has_no_total_or_products(monkeypatch, run_cli):
    def unavailable(*args, **kwargs):
        raise OSError("test connection unavailable")

    monkeypatch.setattr(quote_dialogue, "find_quote_items", unavailable)
    question = "50만 원으로 침대랑 책상 견적 내줘"
    [reply] = run_cli(question)
    assert reply["server"]["catalog"] == {"available": False}
    result = quote_dialogue.build_quote_reply(
        question, quote_dialogue.QuoteRequest(), company_id=17, room_mm=None
    )
    assert result is not None
    assert result.recommended_skus == () and result.no_matching_products is None


def test_item_policy_question_is_answered_between_two_quote_turns(shop, run_cli, monkeypatch):
    def policy(question, *, domain, company_id):
        assert (domain, company_id) == ("interior", 74)
        if not ("배송비" in question or "설치비" in question):
            return None
        return {
            "status": {"shipping_fee": "published"},
            "passages": [{"title": "시험 정책", "url": "", "text": "시험 판매사 안내"}],
        }

    monkeypatch.setattr(api, "lookup_policy", policy)
    quoted, shipping, installation, revised, combined = run_cli(
        "30만원으로 침대와 책상 견적 내줘",
        "책상 배송비 얼마예요?",
        "침대 설치비 견적은요?",
        "침대는 빼고요",
        "배송비 포함 총 견적은요?",
        company=74,
    )
    assert quoted["server"]["catalog"]["subtotal_krw"] == 250_000
    for turn in (shipping, installation):
        assert turn["documents"][0]["source"] == "시험 정책" and "catalog" not in turn["server"]
    assert set(revised["server"]["catalog"]["items"]) == {"desk"}
    assert combined["server"]["catalog"]["unchecked_constraint"] and "policy" in combined["server"]
    assert len(shop) == 2


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("운송비로 28,900원이 추가되면 예산이 얼마나 남나요?", ("운송비", 28900)),
        ("설치비 2만 원을 더하면요? 총액은 얼마예요?", ("설치비", 20000)),
        ("배송비가 45,000원 더 들어요. 합계가 얼마죠?", ("배송비", 45000)),
        ("배송비가 실제 3만원 맞나요?", None),
        ("배송비 3만원에 설치비 4만원을 더하면 얼마죠?", None),
        ("조립비가 2만원 더 들어요? 실제 금액 알려줘", None),
    ],
)
def test_extra_charge_assumptions(text, expected):
    assert quote_dialogue.cost_hypothesis(text) == expected
