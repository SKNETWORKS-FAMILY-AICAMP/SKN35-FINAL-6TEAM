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
