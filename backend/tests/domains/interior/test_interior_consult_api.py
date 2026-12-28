"""Furniture customer routes: login, seller isolation and stateless consultation turns."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mysql.connector import OperationalError

from app.api import interior_consult as api
from app.core.config import REPO_ROOT
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID
from app.domains.interior.consultation.layout import check_layout, parse_plan
from app.domains.interior.consultation.quote_catalog import QuoteItem
from app.domains.interior.consultation.quote_dialogue import QuoteRequest
from app.domains.interior.consultation.requirements import Requirements, room_unit_confirmation
from app.domains.interior.consultation.retrieval import Evidence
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

    conversations = {}

    def record(customer, body, respond):
        key = customer.company_id, customer.account_id, body.session_id
        history, memory = conversations.get(key, ([], None))
        answer = respond(history, memory)
        conversations[key] = (
            [
                *history,
                {"role": "user", "content": body.question},
                {"role": "assistant", "content": answer.text},
            ],
            answer.memory,
        )
        return answer

    monkeypatch.setattr(api.records, "record", record)
    sign_in()
    return sign_in


@pytest.fixture(autouse=True)
def model_requests(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    search = SimpleNamespace(search_official=lambda _: None, search=lambda *args, **kw: [])
    monkeypatch.setattr(api, "open_retriever", lambda: nullcontext(search))
    calls = []

    def respond(_key, payload):
        data = json.loads(payload["input"])
        calls.append(data)
        catalog = data["server"].get("catalog", {})
        text = f"테스트 모델 답변 {len(calls)}"
        if "subtotal_krw" in catalog:
            text += f" 상품 소계는 {catalog['subtotal_krw']:,}원이에요."
        result = {"text": text, "citations": [0] if data["documents"] else []}
        return {
            "status": "completed",
            "output": [
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(result)}],
                }
            ],
        }

    monkeypatch.setattr(api.llm, "request_openai", respond)
    return calls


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
    # An unbound request starts a new session.
    third = client.post(MESSAGES, json={"question": "예산은 50만 원이야"}, headers=WRITE)
    assert third.json()["memory"]["basket"]["categories"] == []


@pytest.mark.parametrize(
    ("prompt", "reply", "room_mm"),
    [
        (
            "먼저 방 크기 단위만 확인해주세요 — ‘400,600’이 cm인지 mm인지요?",
            "cm지 당연히",
            [4000, 6000],
        ),
        ("방 크기 단위는요?", "당연히 400,600 cm지", [4000, 6000]),
        ("방 크기 400,600이 cm인가요?", "350,600cm예요", [3500, 6000]),
    ],
)
def test_room_unit_reply_continues_the_same_quote(
    client, signed_in, monkeypatch, prompt, reply, room_mm
):
    monkeypatch.setattr(api, "open_retriever", unavailable)
    find = MagicMock(return_value={})
    monkeypatch.setattr("app.domains.interior.consultation.quote_dialogue.find_quote_items", find)
    compose = MagicMock(
        side_effect=[
            (prompt, []),
            ("알려주신 방 크기로 확인했어요.", []),
        ]
    )
    monkeypatch.setattr(api.generation, "compose", compose)
    session_id = str(uuid4())
    for question in (
        "방 크기는 400,600 정도예요. 책상이랑 의자는 집에 있고 옷장이랑 침대 추천해줘. 예산은 400만원.",
        reply,
    ):
        response = client.post(
            MESSAGES,
            headers=WRITE,
            json={"session_id": session_id, "turn_id": str(uuid4()), "question": question},
        )
        assert response.status_code == 200, response.text
        assert response.json()["kind"] == "quote"
    memory = response.json()["memory"]
    assert memory["requirements"]["room_mm"] == room_mm
    assert memory["basket"]["budget"] == 4_000_000
    assert set(memory["basket"]["categories"]) == {"wardrobe", "bed"}
    assert find.call_args.kwargs["room_mm"] == tuple(room_mm)
    assert compose.call_args.args[0] == reply


@pytest.mark.parametrize(
    ("first", "prompt"),
    [
        ("방 400,600 정도예요.", "방에 놓을 책상의 단위가 cm인가요?"),
        ("방 400,600원 정도예요.", "방 크기 단위는요?"),
        ("침대 400,600 정도예요.", "방 크기 단위는요?"),
        ("침실 300×400, 작은 방 200×250 정도예요.", "방 크기 단위는요?"),
    ],
)
def test_room_unit_needs_one_customer_room_and_a_matching_question(first, prompt):
    history = [{"role": "user", "content": first}, {"role": "assistant", "content": prompt}]
    assert room_unit_confirmation("cm지", history) is None


def test_policy_answers_use_the_signed_in_seller(client, signed_in, monkeypatch):
    def policy(question, *, domain, company_id):
        assert (domain, company_id) == ("interior", 17)
        return {
            "status": {"shipping_fee": "published"},
            "passages": [{"title": "배송 정책 (v2)", "url": None, "text": "3만 원"}],
        }

    monkeypatch.setattr(api, "lookup_policy", policy)
    signed_in(17)
    body = client.post(MESSAGES, json={"question": "배송비 얼마예요?"}, headers=WRITE).json()
    assert body["kind"] == "policy"
    assert body["sources"] == [{"title": "배송 정책 (v2)", "url": None, "text": None}]


def test_mixed_unit_reply_and_manual_survey_edits_reach_the_seller_quote(
    client, signed_in, monkeypatch
):
    prompt = "먼저 단위가 무엇인지 알려 주세요(600×700 mm인지, cm인지, 또는 다른 단위인지)."
    quotes = []

    def find(company_id, categories, *, room_mm=None):
        quotes.append((categories, room_mm))
        return {
            role: QuoteItem(f"가상 {role}", role, 300_000, 900, 500, "흰색") for role in categories
        }

    monkeypatch.setattr("app.domains.interior.consultation.quote_dialogue.find_quote_items", find)
    compose = MagicMock(
        side_effect=[(prompt, []), ("세 가구를 확인했어요.", []), ("다시 계산했어요.", [])]
    )
    monkeypatch.setattr(api.generation, "compose", compose)
    sid = str(uuid4())

    def ask(text, **fields):
        resp = client.post(
            MESSAGES,
            headers=WRITE,
            json={"session_id": sid, "turn_id": str(uuid4()), "question": text, **fields},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    ask("방크기는 600,700 정도 되고 책상이랑 의자는 집에 있어.")
    answer = ask(
        "당연히 cm지. 그리고 난 침대, 옷장, 소파를 사고 싶어. 전체적인 예산은 500만원정도야"
    )
    assert answer["memory"]["requirements"]["room_mm"] == [6000, 7000]
    assert set(answer["memory"]["basket"]["categories"]) == {"bed", "wardrobe", "sofa"}
    assert answer["memory"]["basket"]["budget"] == 5_000_000
    assert {s["title"] for s in answer["sources"]} == {"가상 bed", "가상 wardrobe", "가상 sofa"}
    ask(
        "그럼 견적은 얼마예요?",
        screen_note=json.dumps(
            {
                "step": "pick",
                "room_mm": [4800, 5200],
                "wanted": ["bed"],
                "owned_mm": {"chair": {}},
                "budget_krw": 700000,
                "subtotal_krw": 1,
            }
        ),
    )
    assert quotes[-1] == (("bed",), (4800, 5200))
    assert compose.call_args.args[2]["owned_furniture"] == ["의자"]
    facts = compose.call_args.kwargs["facts"]["catalog"]
    assert facts["subtotal_krw"] == 300000 and facts["remaining_krw"] == 400000


@pytest.mark.parametrize(
    ("question", "budget"),
    [
        ("배송비가 3만 원이면 예산 안에 들어?", 500_000),
        ("설치비가 5만 원 더 붙어도 돼?", 500_000),
        ("책상 가격이 20만 원이면 얼마 남지?", 500_000),
        ("예산을 10만 원 줄여줘.", 400_000),
    ],
)
def test_survey_budget_reaches_model_and_memory_once(
    client, signed_in, monkeypatch, model_requests, question, budget
):
    monkeypatch.setattr(api, "lookup_policy", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "app.domains.interior.consultation.quote_dialogue.find_quote_items",
        lambda *args, **kwargs: {},
    )
    screen = {"step": "pick", "room_mm": [3200, 4000], "budget_krw": budget, "wanted": ["bed"]}
    if question.endswith("?"):
        screen["recommendation"] = "interpret"
    response = client.post(
        MESSAGES,
        headers=WRITE,
        json={
            "session_id": str(uuid4()),
            "turn_id": str(uuid4()),
            "question": question,
            "memory": {"basket": {"budget": 500_000, "categories": ["bed"]}},
            "screen_note": json.dumps(screen),
        },
    )
    assert response.status_code == 200, response.text
    basket = response.json()["memory"]["basket"]
    assert basket["budget"] == budget
    assert basket["categories"] == ["bed"]
    assert response.json()["action"] is None
    assert model_requests[-1]["conditions"]["basket"] == basket


def test_consultation_cards_receive_the_conditions_and_the_plan(
    client, signed_in, monkeypatch, model_requests
):
    card = Evidence(
        "k",
        "통로",
        "검색된 문서 원문",
        ({"title": "자료", "url": "https://example.test/a"},),
        ("통로",),
    )
    unused = Evidence(
        "z", "다른 자료", "미인용 원문", ({"title": "미인용", "url": "https://example.test/b"},), ()
    )
    search = SimpleNamespace(
        search_official=lambda _: None, search=lambda *args, **kw: [card, unused]
    )
    monkeypatch.setattr(api, "open_retriever", lambda: nullcontext(search))
    memory = {"requirements": {"active": True, "room_mm": [3000, 4000], "passage_mm": 700}}
    response = client.post(
        MESSAGES,
        json={"question": "이 배치 어때?", "memory": memory, "plan": CASES[0]["plan"]},
        headers=WRITE,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["text"] == "테스트 모델 답변 1" and data["kind"] == "consultation"
    assert data["sources"] == [{"title": "자료", "url": "https://example.test/a", "text": None}]
    request = model_requests[0]
    assert request["conditions"]["requirements"]["room_mm"] == [3000, 4000]
    assert request["server"]["plan"]["keep_clear"][0]["width"] == 800
    assert request["server"]["layout"]["status"] == CASES[0]["status"]
    assert request["documents"][0]["fact"] == card.text


def test_followups_restore_owned_history_and_honor_corrections(
    client, signed_in, monkeypatch, model_requests
):
    monkeypatch.setattr(
        "app.domains.interior.consultation.quote_dialogue.find_quote_items", lambda *a, **kw: {}
    )

    def ask(session, text, **fields):
        response = client.post(
            MESSAGES,
            headers=WRITE,
            json={"session_id": session, "turn_id": str(uuid4()), "question": text, **fields},
        )
        assert response.status_code == 200, response.text
        return response.json()

    sid = str(uuid4())
    first = "방은 300×400cm, 예산은 70만 원이에요. 기존 책상은 두고 침대를 보고 있어요."
    ask(sid, first)
    ask(
        sid,
        "그럼 창가를 비우려면 어디부터 재요?",
        screen_reply="이 문장을 그대로 보내면 안 됩니다.",
    )
    assert model_requests[-1]["history"][0]["content"] == first
    assert model_requests[-1]["conditions"]["requirements"]["room_mm"] == [3000, 4000]
    assert model_requests[-1]["conditions"]["basket"]["categories"] == ["bed"]
    assert model_requests[-1]["conditions"]["basket"]["budget"] == 700000
    assert "그대로 보내면" not in str(model_requests[-1])
    ask(sid, "다시 재 보니 방은 320×400cm이고 예산은 55만 원이에요.")
    assert model_requests[-1]["server"]["changed_conditions"]["budget"] == 550_000
    ask(sid, "그러면요?", memory={"basket": {"budget": 1}})
    assert model_requests[-1]["conditions"]["requirements"]["room_mm"] == [3200, 4000]
    assert model_requests[-1]["conditions"]["basket"]["budget"] == 550000
    for session in (str(uuid4()), sid):
        if session == sid:
            signed_in(17)
        ask(session, "그러면요?")
        assert model_requests[-1]["history"] == []
        assert "room_mm" not in model_requests[-1]["conditions"]["requirements"]


@pytest.mark.parametrize(
    "output",
    [
        {"text": "다시 볼 링크 https://example.test", "citations": []},
        {"text": "상담 답변", "citations": [99]},
        {
            "text": "이 문장은 검색된 문서 원문이므로 상담 답변에 그대로 옮겨 쓰면 안 되는 테스트 자료입니다.",
            "citations": [0],
        },
    ],
)
def test_generated_answer_must_have_valid_text_and_references(
    client, signed_in, monkeypatch, output
):
    card = Evidence(
        "k",
        "자료",
        "이 문장은 검색된 문서 원문이므로 상담 답변에 그대로 옮겨 쓰면 안 되는 테스트 자료입니다.",
        ({"title": "자료", "url": "https://example.test"},),
        (),
    )
    monkeypatch.setattr(
        api,
        "open_retriever",
        lambda: nullcontext(
            SimpleNamespace(search_official=lambda _: None, search=lambda *args, **kw: [card])
        ),
    )
    monkeypatch.setattr(
        api.llm,
        "request_openai",
        lambda *args: {
            "status": "completed",
            "output": [
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(output)}],
                }
            ],
        },
    )
    result = client.post(MESSAGES, json={"question": "한쪽을 비울까요?"}, headers=WRITE)
    assert result.status_code == 503
    assert card.text not in result.text


def test_generated_inline_citation_is_retried_before_the_message_is_saved(
    client, signed_in, monkeypatch
):
    emitted = iter(["가상 모델 문장[0]", "가상 모델이 다시 작성한 문장"])
    monkeypatch.setattr(
        api.llm,
        "generate",
        lambda *_, verbosity: api.generation.FurnitureReply(text=next(emitted), citations=[]),
    )
    response = client.post(MESSAGES, json={"question": "출입구는 어떻게 재나요?"}, headers=WRITE)
    assert response.status_code == 200 and response.json()["text"] == "가상 모델이 다시 작성한 문장"
    assert response.json()["sources"] == []


def test_followup_keeps_the_new_advice_without_repeating_the_same_clarification(monkeypatch):
    question = "출입문과 창문 위치를 알려주실래요?"

    def generate(*_args, verbosity):
        assert verbosity == "low"
        return api.generation.FurnitureReply(
            text="먼저 책상 옆의 빈 벽을 재 보세요. " + question, citations=[]
        )

    monkeypatch.setattr(api.llm, "generate", generate)
    history = [
        {"role": "assistant", "content": "방 치수를 확인했어요. " + question},
        {"role": "user", "content": "예산만 줄일게요."},
    ]
    answer, _ = api.generation.compose(
        "어디부터 재요?", history, {}, [], facts={}, seller_sources=[]
    )
    assert answer == "먼저 책상 옆의 빈 벽을 재 보세요."
    fresh, _ = api.generation.compose("어디부터 재요?", [], {}, [], facts={}, seller_sources=[])
    assert fresh.endswith(question)


def test_disabled_model_does_not_show_cards_as_chat(client, signed_in, monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
    response = client.post(MESSAGES, json={"question": "어느 쪽을 먼저 재나요?"}, headers=WRITE)
    assert response.status_code == 503
    assert "모델" in response.json()["detail"]


@pytest.fixture
def base_server(monkeypatch):
    monkeypatch.setenv("BUILDWISE_INTERIOR_GENERATOR", "local-base")
    monkeypatch.setenv("BUILDWISE_INTERIOR_MODEL", "fixture-base")
    connection = MagicMock()
    monkeypatch.setattr(api.generation, "HTTPConnection", connection)
    response = connection.return_value.getresponse.return_value
    response.status = 200

    def emit(content, model="fixture-base", finish="stop"):
        message = {"role": "assistant", "content": json.dumps(content)}
        choice = {"message": message, "finish_reason": finish}
        response.read.return_value = json.dumps({"model": model, "choices": [choice]}).encode()

    return connection, emit


def test_window_glare_advice_is_specific_and_cited(client, signed_in, base_server, monkeypatch):
    connection, _ = base_server
    monkeypatch.setattr(api, "open_retriever", MagicMock(side_effect=AssertionError))
    question = (
        "집에서 모니터로 일할 때 창문에서 들어오는 햇빛이 화면에 반사돼요. "
        "창문을 기준으로 책상과 모니터를 어느 방향으로 놓는 게 좋을까요?"
    )
    result = client.post(MESSAGES, json={"question": question}, headers=WRITE)
    assert result.is_success, result.text
    data = result.json()
    assert "직각" in data["text"] and "평행" not in data["text"]
    assert data["sources"][0]["url"].startswith("https://www.osha.gov/")
    connection.assert_not_called()


def test_base_quote_total_and_remaining_use_catalog_without_gpu(
    monkeypatch, base_server, model_requests
):
    connection, _ = base_server
    history = api.QuoteHistory([], {"owned": [], "offered": {}})
    stock = {
        "bed": QuoteItem(
            "가상 침대", "b1", 241_385, 1000, 2000, "흰색", "https://example.test/bed"
        ),
        "desk": QuoteItem(
            "가상 책상", "d1", 69_463, 1000, 500, "흰색", "https://example.test/desk"
        ),
    }
    monkeypatch.setattr(
        "app.domains.interior.consultation.quote_dialogue.find_quote_items",
        lambda *args, **kw: stock,
    )
    monkeypatch.setattr(api, "open_retriever", MagicMock(side_effect=AssertionError))
    question = (
        "가로 320cm, 세로 400cm 방이에요. 예산 50만원 안에서 침대와 책상을 하나씩 "
        "추천하고 합계와 남는 예산을 알려 주세요."
    )
    body = api.c.FurnitureMessageIn(question=question)
    result = api._answer(17, body, question, history, None)
    assert result.kind == "quote" and result.action is None
    assert all(n in result.text for n in ("241,385원", "69,463원", "310,848원", "189,152원"))
    assert {s.url for s in result.sources} == {i.source_url for i in stock.values()}
    assert history.snapshot["reply_basis"] == "verified_fields"
    assert {i["sku"] for i in history.snapshot["offered"].values()} == {"b1", "d1"}
    connection.assert_not_called()
    assert model_requests == []


def test_base_model_uses_masked_seller_facts_and_cited_cards_only(base_server, model_requests):
    connection, emit = base_server
    emit({"text": "가상 침대와 의자 사이의 폭을 확인하세요.", "citations": [0]})
    card = Evidence(
        "k", "통로", "가상 배치 근거", ({"title": "통로", "url": "https://example.test"},), ()
    )
    facts = {"catalog": {"subtotal_krw": 150000}}
    text, sources = api.generation.compose(
        "통로를 어떻게 재요?",
        [{"role": "user", "content": "fixture@example.test"}],
        {"room_mm": [3000, 4000]},
        [card],
        facts=facts,
        seller_sources=[{"title": "가상 판매점"}],
    )
    assert text.startswith("가상 침대") and [s["title"] for s in sources] == ["통로"]
    connection.assert_called_once_with("127.0.0.1", 18761, timeout=300)
    method, path, body, headers = connection.return_value.request.call_args.args
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert headers == {"Content-Type": "application/json"}
    payload = json.loads(body)
    assert payload["model"] == "fixture-base"
    assert payload["response_format"]["json_schema"]["name"] == "FurnitureReply"
    inputs = json.loads(payload["messages"][1]["content"])
    assert inputs["history"][0]["content"] == "[이메일]"
    assert inputs["server"] == facts and inputs["documents"][0]["fact"] == card.text
    assert inputs["conditions"]["room_mm"] == [3000, 4000]
    assert model_requests == []


def test_base_quote_missing_unit_prices_uses_verified_items(
    client, signed_in, monkeypatch, base_server, model_requests
):
    def find(company_id, categories, *, room_mm=None):
        return {
            "bed": QuoteItem("가상 침대", "b1", 300_000, 1000, 2000, "흰색"),
            "desk": QuoteItem("가상 책상", "d1", 80_000, 1000, 500, "흰색"),
        }

    monkeypatch.setattr("app.domains.interior.consultation.quote_dialogue.find_quote_items", find)
    connection, emit = base_server
    emit({"text": "합계는 380,000원입니다.", "citations": []})
    result = client.post(
        MESSAGES,
        json={"question": "방은 320×400cm이고 예산 50만원으로 침대랑 책상을 맞춰줘."},
        headers=WRITE,
    )
    assert result.status_code == 200 and result.json()["kind"] == "quote"
    assert connection.call_count == 2
    assert "가상 침대 300,000원" in result.json()["text"]
    assert "가상 책상 80,000원" in result.json()["text"]
    assert model_requests == []


def test_base_intent_cannot_select_for_a_price_or_deferral(base_server, model_requests):
    _, emit = base_server
    emit({"intent": "select_all_recommended"})
    for question in ("그 구성이면 얼마예요?", "아직 담지 말아줘"):
        assert api.generation.recommendation_intent(question, [], ["bed"]) == "chat"
    emit({"intent": "show_candidates"})
    assert api.generation.recommendation_intent("침대 추천해 줘", [], ["bed"]) == "preview"
    assert model_requests == []


def test_hypothetical_prices_use_the_last_seller_basket_without_mutating_it(
    monkeypatch, base_server
):
    connection, _ = base_server
    history = api.QuoteHistory([], {"owned": [], "offered": {}})
    stock = {
        "bed": QuoteItem("가상 침대", "b1", 240000, 900, 1900, "흰색"),
        "desk": QuoteItem("가상 책상", "d1", 250000, 1200, 600, "흰색"),
    }
    screen = {
        "step": "pick",
        "room_mm": [3200, 4000],
        "budget_krw": 500000,
        "wanted": ["bed", "desk"],
        "recommendation": "preview",
        "subtotal_krw": 1,
    }
    monkeypatch.setattr(api.recommendation, "recommend", lambda *a, **kw: stock.copy())
    monkeypatch.setattr(
        api,
        "lookup_policy",
        lambda *a, **kw: {"status": {"shipping_fee": "unpublished"}, "passages": []},
    )

    def find(company_id, roles, *, room_mm, skus):
        assert company_id == 17 and room_mm == (3200, 4000)
        assert skus == {"bed": "b1", "desk": "d1"}
        return {r: stock[r] for r in roles if r in stock}

    monkeypatch.setattr(api.catalog, "find_quote_items", find)
    sid = uuid4()
    memory = None

    def ask(question):
        nonlocal memory
        body = api.c.FurnitureMessageIn(
            question=question, session_id=sid, turn_id=uuid4(), screen_note=json.dumps(screen)
        )
        result = api._answer(17, body, question, history, memory)
        assert result.action is None
        assert result.memory.basket.budget == 500000
        assert result.memory.basket.categories == ("bed", "desk")
        memory = result.memory
        history.extend(
            [{"role": "user", "content": question}, {"role": "assistant", "content": result.text}]
        )
        return result.text

    assert "490,000" in ask("침대랑 책상 추천해줘.")
    screen.update(recommendation="interpret", offered_skus={"desk": "untrusted"})
    original = json.dumps(history.snapshot["offered"], sort_keys=True)
    assert history.snapshot["offered"]["desk"]["price"] == 250000
    shipping = ask("배송비가 3만 원이면 예산 안에 들어?")
    assert "520,000" in shipping and "20,000" in shipping and "초과" in shipping
    install = ask("설치비가 5만 원 더 붙어도 돼?")
    assert "540,000" in install and "570,000" in install and "70,000" in install
    desk = ask("책상 가격이 20만 원이면 얼마 남지?")
    assert "440,000" in desk and "60,000" in desk and "남" in desk
    assert json.dumps(history.snapshot["offered"], sort_keys=True) == original
    assert "확인되지" in ask("실제 배송비는 얼마예요?")
    stock["bed"] = QuoteItem("가상 침대", "b1", 300000, 900, 1900, "흰색")
    updated = ask("책상 가격이 20만 원이면 얼마 남지?")
    assert "현재 판매가" in updated and "잔액은 0원" in updated
    del stock["bed"]
    missing = ask("배송비가 3만 원이면 예산 안에 들어?")
    assert "확인" in missing and "520,000" not in missing
    connection.assert_not_called()


def test_recall_validates_one_model_response_without_reclassifying_or_retrying(
    base_server, monkeypatch
):
    connection, emit = base_server
    emit({"text": "예산은 50만 원이고 책상이 집에 있어요.", "citations": []})
    monkeypatch.setattr(api, "open_retriever", unavailable)
    question = "지금 방 크기랑 예산, 이미 갖고 있는 가구와 새로 살 가구를 다시 정리해줘."
    screen = {
        "step": "pick",
        "room_mm": [3200, 4000],
        "budget_krw": 200000,
        "wanted": ["desk"],
        "owned_mm": {"bed": {}},
        "recommendation": "interpret",
    }
    body = api.c.FurnitureMessageIn(
        question=question, session_id=uuid4(), turn_id=uuid4(), screen_note=json.dumps(screen)
    )
    history = [{"role": "user", "content": "예산은 50만 원입니다."}]
    result = api._answer(17, body, question, history)
    assert connection.call_count == 1
    payload = json.loads(connection.return_value.request.call_args.args[2])
    inputs = json.loads(payload["messages"][1]["content"])
    assert not inputs["history"] and not inputs["documents"]
    assert inputs["conditions"] == {
        "방 크기(mm)": [3200, 4000],
        "현재 예산(원)": 200000,
        "보유 가구": ["침대"],
        "새로 살 가구": ["책상"],
    }
    assert "200,000" in result.text and "3.2×4" in result.text
    assert "침대" in result.text and "책상" in result.text and "50만" not in result.text
    assert not result.sources and result.action is None


def test_furniture_adapter_keeps_its_original_protocol(base_server, monkeypatch, model_requests):
    connection, _ = base_server
    monkeypatch.setenv("BUILDWISE_INTERIOR_GENERATOR", "local-qlora")
    response = connection.return_value.getresponse.return_value
    response.read.return_value = b'{"text":"show_candidates","citations":[]}'
    assert api.generation.recommendation_intent("책상을 추천해 줘", [], ["desk"]) == "preview"
    _, path, body, _ = connection.return_value.request.call_args.args
    assert path == "/generate" and json.loads(body)["task"] == "recommendation_intent"
    assert model_requests == []


@pytest.mark.parametrize(
    "failure", ["offline", "redirect", "size", "model", "cut", "format", "source"]
)
def test_base_failure_never_calls_openai(client, signed_in, base_server, model_requests, failure):
    connection, emit = base_server
    response = connection.return_value.getresponse.return_value
    reply = {"text": "가상 응답", "citations": []}
    if failure == "offline":
        connection.return_value.request.side_effect = TimeoutError
    elif failure == "redirect":
        response.status = 302
    elif failure == "size":
        response.read.return_value = b" " * 65537
    elif failure == "model":
        emit(reply, model="another")
    elif failure == "cut":
        emit(reply, finish="length")
    elif failure == "format":
        emit({"text": "누락"})
    else:
        emit({**reply, "citations": [42]})
    result = client.post(MESSAGES, json={"question": "문을 열 공간은 어떻게 재요?"}, headers=WRITE)
    assert result.status_code == 503
    assert model_requests == []
    connection.return_value.close.assert_called()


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


def test_long_valid_reply_gets_one_edit_and_survives_editor_failure(monkeypatch):
    draft = "가구를 옮길 경로에 요철이 있는지 확인해 보세요. " * 13
    requests = []

    def generate(schema, instructions, inputs, *, verbosity):
        requests.append(inputs)
        if len(requests) == 2:
            raise api.llm.ModelError("편집 요청 실패")
        return schema(text=draft, citations=[])

    monkeypatch.setattr(api.llm, "generate", generate)
    text, references = api.generation.compose(
        "무엇부터 재요?", [], {}, [], facts={}, seller_sources=[]
    )
    assert text == draft.strip() and references == []
    assert len(requests) == 2 and requests[1]["draft"] == text


@pytest.mark.parametrize(
    ("question", "allowed"),
    [
        ("벽지예요.", True),
        ("커튼 무게는 2kg이에요.", True),
        ("가상레일사 말고 다른 거요.", False),
        ("아직 제품을 안 골랐어요.", False),
        ("다른 회사 제품을 쓸게요.", False),
        ("가상 레일사 레일의 설치면은요?", True),
    ],
)
def test_generation_scopes_product_facts_to_customer_choice(question, allowed, model_requests):
    product = Evidence(
        "fixture",
        "시험용 레일",
        "특정 제품 전용 한도",
        ({"title": "가상 사양", "url": "https://example.test/fixture"},),
        (),
        ("가상 레일사", "가상 레일"),
    )
    history = [{"role": "user", "content": "가상레일사 접착식 커튼 레일을 보고 있어요."}]
    seller = {"title": "가상 판매점", "text": "판매점 조회 결과"}
    _, sources = api.generation.compose(
        question, history, {}, [product], facts={}, seller_sources=[seller]
    )
    docs = model_requests[-1]["documents"]
    assert len(docs) == 1 + allowed
    assert docs[-1]["fact"] == seller["text"]
    assert docs[0]["id"] == 0 and sources[0]["title"] == docs[0]["source"]
    assert ("특정 제품 전용 한도" in str(docs)) == allowed


def test_assistant_mention_does_not_select_manufacturer(model_requests):
    product = Evidence(
        "fixture",
        "시험용",
        "특정 제품 전용 한도",
        ({"title": "가상 사양", "url": "https://example.test/fixture"},),
        (),
        ("가상회사",),
    )
    history = [{"role": "assistant", "content": "가상회사 접착식 커튼 레일을 말씀하시나요?"}]
    api.generation.compose("벽지예요.", history, {}, [product], facts={}, seller_sources=[])
    assert model_requests[-1]["documents"] == []


@pytest.mark.parametrize("edit", ["short", "uncited", "longer"])
def test_short_edit_keeps_references_or_falls_back(monkeypatch, edit):
    card = Evidence(
        "fixture", "개폐", "가상 근거", ({"title": "예시", "url": "https://example.test"},), ()
    )
    draft = "문과 서랍을 여는 범위와 가구 외곽을 대조해 보세요. " * 12
    short = "가구 외곽과 문·서랍이 움직이는 범위를 대조해 보세요."

    def generate(schema, instructions, inputs, *, verbosity):
        if "draft" not in inputs:
            return schema(text=draft, citations=[0])
        assert inputs["draft_citations"] == [0]
        return schema(
            text=draft + short if edit == "longer" else short,
            citations=[] if edit == "uncited" else [0],
        )

    monkeypatch.setattr(api.llm, "generate", generate)
    text, used = api.generation.compose("어떻게 재요?", [], {}, [card], facts={}, seller_sources=[])
    assert text == (short if edit == "short" else draft.strip())
    assert used[0]["title"] == "예시"


def test_retry_removes_unrelated_spec_without_reassigning_citations(monkeypatch):
    # 수치는 검증용 가상 데이터다.
    cards = [
        Evidence(
            "example",
            "SMÅSTAD 침대",
            "검사용 하부 높이 123cm",
            ({"title": "가상 제품", "url": "https://example.test/bed"},),
            (),
        ),
        Evidence(
            "general",
            "개폐",
            "서랍 이동 범위 확인",
            ({"title": "일반 자료", "url": "https://example.test/path"},),
            (),
        ),
    ]
    requests = []

    def generate(schema, instructions, inputs, *, verbosity):
        requests.append([d["id"] for d in inputs["documents"]])
        if len(requests) == 1:
            return schema(text="하부가 123cm이므로 걸리지 않아요.", citations=[0])
        return schema(text="서랍을 다 뺐을 때의 외곽을 표시하세요.", citations=[1])

    monkeypatch.setattr(api.llm, "generate", generate)
    text, used = api.generation.compose(
        "서랍이 침대에 걸릴까요?", [], {}, cards, facts={}, seller_sources=[]
    )
    assert requests == [[0, 1], [1]]
    assert "123" not in text and used[0]["title"] == "일반 자료"


@pytest.mark.parametrize(
    ("question", "reply", "blocked"),
    [
        ("천장 높이만 확인해요.", "PAX 옷장은요.", True),
        ("팍스 옷장입니다.", "PAX 옷장은요.", False),
        ("304.540.37 침대는요?", "SMÅSTAD 침대입니다.", False),
        ("팍스 말고 다른 옷장이요.", "PAX 옷장은요.", True),
        ("침대는요?", "높이 240cm입니다.", True),
        ("팍스는요?", "높이 240cm입니다.", False),
        ("방이 240cm예요.", "높이 240cm입니다.", False),
    ],
)
def test_product_spec_context(question, reply, blocked):
    cards = [
        Evidence("a", "PAX", "가상 치수 240cm", (), ()),
        Evidence("b", "SMÅSTAD", "가상 치수 240cm", (), ()),
    ]
    assert api.generation.unrelated_spec(reply, question, cards) is blocked


def test_edit_cannot_turn_a_conditional_check_into_approval(monkeypatch):
    draft = "치수를 확인하기 전에는 판단하기 어려워요. " * 14
    emitted = iter([draft, "가능해요."])
    monkeypatch.setattr(
        api.llm,
        "generate",
        lambda *_, verbosity: api.generation.FurnitureReply(text=next(emitted), citations=[]),
    )
    text, _ = api.generation.compose("될까요?", [], {}, [], facts={}, seller_sources=[])
    assert text == draft.strip()


def test_edit_preserves_measurements_supported_by_cited_evidence():
    draft = "가상 제품의 높이 121cm와 너비를 대조하고 표면 색상을 확인하세요."
    evidence = "검사용 가상 수치 121cm, 높이와 폭 확인"
    assert api.generation.preserves_checks(draft, "높이 121cm와 폭을 재세요.", evidence)
    assert not api.generation.preserves_checks(draft, "높이와 폭을 재세요.", evidence)
    assert not api.generation.preserves_checks(draft, "높이 121cm를 확인하세요.", evidence)


@pytest.mark.parametrize(
    ("question", "expected", "irrelevant"),
    [
        ("침대가 보여도 돼요. 공부 분위기만 내고 싶어요.", "바닥·조명", "펼친 받침"),
        ("의자를 당길 때 지나갈 자리는요?", "등받이 끝", "최대 돌출"),
        ("맨 아래 칸을 당길 때는요?", "최대 돌출", "등받이 끝"),
        ("앞에 판을 물려서 가리고 싶어요.", "장착부 규격", "펼친 받침"),
        ("복층 평면도를 그려야 해요.", "기존 가구의 외곽", "등받이 끝"),
    ],
)
def test_latest_request_guides_measurements_only_in_consultation(
    question, expected, irrelevant, monkeypatch
):
    generate = MagicMock(return_value=api.generation.FurnitureReply(text="시험 답변", citations=[]))
    monkeypatch.setattr(api.llm, "generate", generate)
    history = [{"role": "user", "content": "가림판을 세우고 싶어요."}]
    api.generation.compose(question, history, {}, [], facts={}, seller_sources=[])
    instructions = generate.call_args.args[1]
    assert expected in instructions and irrelevant not in instructions
    api.generation.compose(question, history, {}, [], facts={"policy": {}}, seller_sources=[])
    assert expected not in generate.call_args.args[1]


@pytest.mark.parametrize(
    ("draft", "short", "incomplete"),
    [
        ("다락은 면적 산정 기준을 확인해 구분해요.", "다락 포함 여부를 봐요.", "다락도 봐요."),
        ("커튼을 접어 둔 상태의 통로를 확인해요.", "걷었을 때 통로를 봐요.", "통로를 봐요."),
        ("서랍을 끝까지 열어 돌출을 재세요.", "최대 돌출을 재요.", "돌출을 재요."),
    ],
)
def test_edit_preserves_measurement_conditions(draft, short, incomplete):
    assert api.generation.preserves_checks(draft, short, "")
    assert not api.generation.preserves_checks(draft, incomplete, "")


@pytest.mark.parametrize(
    ("question", "topic", "reply", "check"),
    [
        ("책상에 가림판을 붙여도 되나요?", "책상 부착형 스크린", "눈높이를 보세요.", "장착부"),
        ("서랍 앞은 비워 둬야 하나요?", "서랍 인출", "주변을 살펴보세요.", "끝까지"),
    ],
)
def test_placement_check_uses_only_cited_topics(monkeypatch, question, topic, reply, check):
    source = {"title": "검사용 근거", "url": "https://example.test"}
    cards = [
        Evidence("other", "다른 근거", "별도 주제", (source,), ("다른 주제",)),
        Evidence("example", "설치 근거", "가상 점검", (source, source), (topic,)),
    ]
    fake = MagicMock()
    monkeypatch.setattr(api.llm, "generate", fake)

    def compose(text, citations):
        fake.return_value = api.generation.FurnitureReply(text=text, citations=citations)
        return api.generation.compose(question, [], {}, cards, facts={}, seller_sources=[])[0]

    assert compose(reply, []) == compose(reply, [0]) == reply
    completed = compose(reply, [2])
    assert check in completed and completed.endswith(reply)
    assert compose(completed, [2]) == completed


def test_clear_profanity_gets_a_notice_and_keeps_the_conversation_memory(
    client, signed_in, model_requests
):
    from app.consultation import safety

    memory = {"requirements": {}, "basket": {"categories": ["bed"], "active": True}}
    response = client.post(
        MESSAGES, json={"question": "씨발 침대 추천해", "memory": memory}, headers=WRITE
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "screen" and body["text"] == safety.PROFANITY_NOTICE
    assert body["sources"] == []
    assert body["memory"]["basket"]["categories"] == ["bed"]
    assert model_requests == []


def test_a_blocked_customer_cannot_ask_confirm_or_buy(
    client, signed_in, model_requests, monkeypatch
):
    from app.consultation import safety

    looked_up = []

    def read(storefront, account_id):
        looked_up.append((storefront, account_id))
        return True

    monkeypatch.setattr(safety, "_read_block", read)
    purchase = {
        "session_id": str(uuid4()),
        "quote_id": str(uuid4()),
        "room_mm": [3000, 4000],
        "items": [{"sku": "fixture-bed", "role": "bed", "unit_price": 100_000}],
    }
    for route, body in (
        (MESSAGES, {"question": "침대 추천해 주세요"}),
        ("/api/interior-consult/quotes/confirm", purchase),
        ("/api/interior-consult/purchases", purchase),
    ):
        response = client.post(route, json=body, headers=WRITE)
        assert response.status_code == 403, (route, response.text)
        assert response.json()["detail"] == safety.BLOCKED_DETAIL
        assert response.headers["cache-control"] == "no-store"
    assert looked_up == [("interior", 21)] * 3
    assert model_requests == []
