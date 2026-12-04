"""Furniture customer routes: login, seller isolation and stateless consultation turns."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from mysql.connector import OperationalError

from app.api import interior_consult as api
from app.core.config import REPO_ROOT
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID
from app.domains.interior.consultation.layout import check_layout, parse_plan
from app.domains.interior.consultation.quote_catalog import QuoteItem
from app.domains.interior.consultation.quote_dialogue import QuoteRequest
from app.domains.interior.consultation.requirements import Requirements
from app.domains.interior.consultation.retrieval import Evidence
from app.domains.interior.consultation.service import Reply
from app.main import create_app

PRODUCTS = "/api/interior-consult/products"
MESSAGES = "/api/interior-consult/messages"
WRITE = {"X-Buildwise-Customer-Request": "1"}
CASES = json.loads(
    (REPO_ROOT / "data/fixtures/interior_layout_cases.json").read_text(encoding="utf-8")
)["cases"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("BUILDWISE_RECORDER", "off")
    with TestClient(create_app(), base_url="https://testserver") as client:
        yield client


@pytest.fixture
def signed_in(monkeypatch):
    def sign_in(company_id=INTERIOR_COMPANY_ID):
        session = SimpleNamespace(identity=SimpleNamespace(company_id=company_id, account_id=21))

        def read(request, storefront, *, revalidate=False):
            assert storefront == "interior" and revalidate
            return session

        monkeypatch.setattr(api, "session_from_cookie", read)

    monkeypatch.setattr(api.records, "record", lambda customer, body, respond: respond())
    sign_in()
    return sign_in


@pytest.fixture
def rows(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    monkeypatch.setattr(api, "get_pooled_connection", lambda: connection)
    return cursor


def product(category, sku, product_type, image="https://www.ikea.com/a.jpg", **size):
    specs = json.dumps({"product_type": product_type, **size})
    return category, sku, f"가상 제품 {sku}", 10_000, "흰색", 3, specs, image


def unavailable(*_args, **_kwargs):
    raise FileNotFoundError("index")


def test_requests_without_an_interior_login_are_refused(client):
    for response in (
        client.get(PRODUCTS, params={"role": "bed"}),
        client.post(MESSAGES, json={"question": "침대 추천"}, headers=WRITE),
    ):
        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"


def test_products_follow_the_signed_in_seller_and_the_quote_engine_rule(client, signed_in, rows):
    signed_in(17)
    rows.fetchall.return_value = [
        product("chair_stool_bench", "bench", "Bench", width_mm=900),
        product("chair_stool_bench", "c1", "Chair", width_mm=500, depth_mm=520, height_mm=800),
        product("chair", "c2", "", image="http://shop.test/a.jpg", width_mm="500", depth_mm=-1),
    ]
    response = client.get(PRODUCTS, params={"role": "chair", "company_id": INTERIOR_COMPANY_ID})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["price_note"] is None
    assert [item["sku"] for item in body["items"]] == ["c1", "c2"]
    first, second = body["items"]
    assert (first["width_mm"], first["depth_mm"], first["height_mm"]) == (500, 520, 800)
    assert first["stock"] == 3 and first["image_url"] == "https://www.ikea.com/a.jpg"
    # Values a room cannot use are left empty instead of being guessed.
    assert second["width_mm"] is second["depth_mm"] is second["image_url"] is None
    assert second["product_type"] is None
    sql, params = rows.execute.call_args.args
    assert "i.company_id=%s" in sql and "i.stock>0 AND i.price>0" in sql
    assert params == (17, "chair_stool_bench", "chair")


def test_products_report_an_unavailable_catalog_and_an_unknown_role(client, signed_in, rows):
    assert client.get(PRODUCTS, params={"role": "lamp"}).status_code == 422
    rows.execute.side_effect = OperationalError("secret-host")
    response = client.get(PRODUCTS, params={"role": "bed"})
    assert response.status_code == 503
    assert "secret-host" not in response.text


def test_quote_conditions_travel_in_the_request_and_reach_the_next_turn(
    client, signed_in, monkeypatch
):
    asked = []

    def find(company_id, categories, *, room_mm=None):
        asked.append((company_id, categories, room_mm))
        return {"bed": QuoteItem("가상 침대", "b1", 300_000, 1000, 2000, "흰색")}

    monkeypatch.setattr("app.domains.interior.consultation.quote_dialogue.find_quote_items", find)
    signed_in(17)
    first = client.post(MESSAGES, json={"question": "침대 견적 내줘"}, headers=WRITE)
    assert first.status_code == 200, first.text
    assert first.json()["kind"] == "quote"
    assert first.json()["memory"]["basket"]["categories"] == ["bed"]
    assert asked == []

    second = client.post(
        MESSAGES,
        json={"question": "예산은 50만 원이야", "memory": first.json()["memory"]},
        headers=WRITE,
    )
    assert second.status_code == 200, second.text
    assert "300,000원" in second.json()["text"]
    assert second.json()["memory"]["basket"]["budget"] == 500_000
    assert asked == [(17, ("bed",), None)]
    # Another request starts from nothing because the server keeps no conversation.
    third = client.post(MESSAGES, json={"question": "예산은 50만 원이야"}, headers=WRITE)
    assert third.json()["memory"]["basket"]["categories"] == []


def test_policy_answers_use_the_signed_in_seller(client, signed_in, monkeypatch):
    def policy(question, *, domain, company_id):
        assert (domain, company_id) == ("interior", 17)
        return {"text": "[1] 3만 원", "sources": [{"title": "배송 정책 (v2)", "url": None}]}

    monkeypatch.setattr(api, "answer_policy", policy)
    signed_in(17)
    body = client.post(MESSAGES, json={"question": "배송비 얼마예요?"}, headers=WRITE).json()
    assert body["kind"] == "policy"
    assert body["sources"] == [{"title": "배송 정책 (v2)", "url": None, "text": None}]


def test_consultation_cards_receive_the_conditions_and_the_plan(client, signed_in, monkeypatch):
    card = Evidence(
        "k", "통로", "본문", ({"title": "자료", "url": "https://example.test/a"},), ("통로",)
    )

    def consult(question, *, retriever, state, plan):
        assert retriever == "cards"
        assert state == Requirements(active=True, room_mm=(3000, 4000), passage_mm=700)
        assert plan.room_mm == (3000, 4000) and plan.keep_clear[0].width == 800
        return Reply(state, "배치 답", (card,))

    monkeypatch.setattr(api, "open_retriever", lambda: nullcontext("cards"))
    monkeypatch.setattr(api, "consult", consult)
    memory = {"requirements": {"active": True, "room_mm": [3000, 4000], "passage_mm": 700}}
    response = client.post(
        MESSAGES,
        json={"question": "이 배치 어때?", "memory": memory, "plan": CASES[0]["plan"]},
        headers=WRITE,
    )
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == "consultation"
    assert response.json()["sources"] == [
        {"title": "자료", "url": "https://example.test/a", "text": "통로"}
    ]
    assert response.json()["memory"]["requirements"]["room_mm"] == [3000, 4000]


def test_missing_cards_are_reported_without_the_server_path(client, signed_in, monkeypatch):
    monkeypatch.setattr(api, "open_retriever", unavailable)
    response = client.post(
        MESSAGES, json={"question": "작은방에 침대와 책상을 어떻게 놓을까?"}, headers=WRITE
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "상담 자료를 아직 연결하지 않았습니다."


@pytest.mark.parametrize(
    "body",
    [
        {"question": ""},
        {"question": "   "},
        {"question": "가" * 2001},
        {"question": "침대", "company_id": 17},
        {"question": "침대", "memory": {"basket": {"categories": ["lamp"]}}},
        {"question": "침대", "memory": {"requirements": {"area_pyeong": "NaN"}}},
        {"question": "침대", "plan": {"room_mm": [3000, 4000]}},
        {"question": "침대", "plan": {**CASES[0]["plan"], "bed": [0, 0, 0, 2000]}},
    ],
)
def test_malformed_turns_are_rejected(client, signed_in, monkeypatch, body):
    monkeypatch.setattr(api, "open_retriever", unavailable)
    assert client.post(MESSAGES, json=body, headers=WRITE).status_code == 422


def test_an_absurd_area_is_refused_instead_of_breaking_the_reply():
    with pytest.raises(api.HTTPException) as refused:
        api._memory(Requirements(area_pyeong=api.Decimal("1E+20")), QuoteRequest())
    assert refused.value.status_code == 422


def test_turns_need_the_customer_request_header(client, signed_in):
    assert client.post(MESSAGES, json={"question": "침대"}).status_code == 403


def test_memory_round_trip_keeps_every_engine_condition():
    state = Requirements(
        active=True,
        area_pyeong=api.Decimal("6.5"),
        room_mm=(3000, 4000),
        bed_mm=(1000, 2000),
        desk_mm=(1200, 600),
        chair_mm=700,
        passage_mm=600,
        divider_mm=900,
        intent="zone",
        ceiling_drilling=False,
        divider_topic="독립형 스크린",
        rail_manufacturer="가상",
    )
    memory = api._memory(state, QuoteRequest(True, 500_000, ("bed", "desk"), True))
    memory = type(memory).model_validate_json(memory.model_dump_json())
    assert api._requirements(memory) == state
    assert QuoteRequest(**memory.basket.model_dump()) == QuoteRequest(
        True, 500_000, ("bed", "desk"), True
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_layout_cases_shared_with_the_screen(case):
    """The browser reads the same file, so both sides must reach the same verdict."""
    checked = check_layout(parse_plan(case["plan"]), min_passage_mm=case["wanted"])
    assert (checked.status, checked.passage_mm, list(checked.reasons)) == (
        case["status"],
        case["passage_mm"],
        case["reasons"],
    )
