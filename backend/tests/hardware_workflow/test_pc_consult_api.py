"""Public entry points, anonymous ownership, replay and quote approval boundaries."""

import asyncio
import json
from copy import deepcopy

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.api.pc_consult import stream
from app.api.pc_sessions import COOKIE
from app.contracts.pc_consult import Candidate
from app.core.config import REPO_ROOT
from app.domains.hardware.pc_consultation import service
from app.domains.hardware.pc_consultation.parts_db import PartsCatalogError
from app.main import create_app

SURVEY = {
    "mode": "replacement",
    "budget": 200_000,
    "purposes": ["other"],
    "resolution": "fhd",
    "frameRate": "60",
    "workScale": "basic",
    "problems": ["storage"],
    "problemNote": "",
    "owned": {"storage": {"category": "storage", "name": "테스트 보유 부품", "part_id": None}},
}


def test_published_contract_matches_the_running_app():
    path = REPO_ROOT / "contracts" / "pc-consult.openapi.json"
    assert create_app().openapi() == json.loads(path.read_text(encoding="utf-8"))


def test_messages_cite_the_reviewed_product_scope_before_general_search(monkeypatch):
    from app.domains.hardware.pc_consultation import advisor, designer, official_references

    assert (
        official_references.retrieve(
            "블렌더 렌더링용 PC인데 NZXT H5 Flow (2024) 최대 GPU 길이가 몇 mm인가요?"
        )
        is None
    )

    def unexpected(*args, **kwargs):
        pytest.fail("공식 문헌 상담에서 전체 검색이나 외부 모델을 호출했습니다.")

    monkeypatch.setattr(advisor, "search_passages", unexpected)
    monkeypatch.setattr(designer, "enabled", unexpected)
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}/messages"

    for question, url_part, expected in [
        ("ThinkPad T14 Gen 4 인텔 모델 RAM 슬롯은 몇 개예요?", "Gen_4_Intel", "슬롯 1개"),
        ("T14 5세대 인텔 램 슬롯은 몇 개예요?", "Gen_5_Intel", "슬롯 2개"),
        ("ThinkPad T14 Gen5 (Intel) RAM 슬롯은 몇 개야?", "Gen_5_Intel", "슬롯 2개"),
        ("B650 토마호크 Ryzen 8500G 조합에서 M2_2를 쓸 수 있나요?", "msi.com", "M2_2"),
        ("발로란트 144FPS 권장 사양이 어떻게 돼요?", "playvalorant.com", "144 FPS"),
        ("롤 권장 사양 알려 주세요.", "riotgames.com", "1920×1080"),
        ("배그 권장 사양 알려 주세요.", "support.pubg.com", "16GB"),
        ("배그가 아니라 발로란트 권장 사양만 알려줘", "playvalorant.com", "144 FPS"),
        ("프리미어로 4K 편집할 건데 메모리 16GB면 될까요?", "helpx.adobe.com", "32GB"),
        ("OBS에서 하드웨어 인코딩하려면 어떤 GPU가 필요한가요?", "obsproject.com", "NVENC"),
        ("AutoCAD 2027에서 대형 3D 작업 사양은요?", "autodesk.com", "12GB"),
        ("블렌더 렌더링 권장 사양은요?", "blender.org", "32GB"),
        (
            "ThinkPad에서 여분의 메모리 자리가 있는지 보고 부품 번호도 대조하려면 어떤 조회 방법을 써요?",
            "support.lenovo.com",
            "Parts Lookup",
        ),
    ]:
        response = client.post(path, json={"text": question})
        assert response.status_code == 200, response.text
        result = response.json()
        assert len(result["sources"]) == 1 and url_part in result["sources"][0]["url"]
        assert expected in result["text"]
        assert result["messages"][-1]["sources"] == result["sources"]

    for question in [
        "ThinkPad T14 Gen 5 AMD의 RAM 슬롯이 몇 개예요?",
        "ThinkPad T14 Gen 5 (Intel)용 AS 부품 번호는?",
        "B650 토마호크 MAX의 M2_2 슬롯을 쓸 수 있나요?",
        "맥북에서 프리미어 4K 편집에 메모리 얼마나 필요해요?",
        "맥에서 프리미어 4K 편집에 메모리 얼마나 필요해요?",
        "프리미어 24.0 4K 편집 RAM 요구사항 알려 주세요.",
        "26.0 버전의 프리미어 4K 편집 메모리는?",
        "AutoCAD LT 3D 권장 사양 알려 주세요.",
        "AutoCAD 2027 LT의 권장 GPU는?",
        "모바일 배틀그라운드 최소 사양 알려 주세요.",
        "크롬북에서 리그 오브 레전드 권장 사양 알려 주세요.",
        "프리미어 말고 다빈치 4K 편집 사양 알려줘",
    ]:
        response = client.post(path, json={"text": question})
        assert response.status_code == 200, response.text
        assert response.json()["sources"] == []


def test_customer_starts_quote_and_checks_partial_budget_by_message(catalog_snapshot, monkeypatch):
    from app.domains.hardware.pc_consultation import advisor, designer
    from app.domains.hardware.pc_consultation.parts_db import CatalogSnapshot

    def read(**options):
        if options.get("include_market"):
            return catalog_snapshot
        return CatalogSnapshot(
            [row for row in catalog_snapshot.parts if row["id"] in options["part_ids"]], []
        )

    monkeypatch.setattr(service, "_read", read)
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}"

    def ask(text, **fields):
        reply = client.post(path + "/messages", json={"text": text, **fields})
        assert reply.status_code == 200, reply.text
        result = reply.json()
        assert result["sources"] == [] and result["messages"][-1]["content"] == result["text"]
        return result["text"]

    opened = ask("150만 원으로 PC 한 대 맞춰줘.")
    assert "예산 150만 원" in opened and "어떤 작업" in opened
    next_turn = ask("게임용이에요.")
    assert "150만 원" in next_turn and "게임" in next_turn and "해상도" in next_turn
    display = ask("QHD 144Hz로 할게요")
    assert all(t in display for t in ("150만 원", "용도 게임", "QHD 144Hz", "조건 입력"))
    survey = {**SURVEY, "mode": "new", "owned": {}, "purposes": ["gaming"], "budget": 1_500_000}
    assert client.post(path + "/plan", json={"survey": survey}).status_code == 200
    monkeypatch.setattr(
        designer, "generate", lambda *_: pytest.fail("금액 계산에서 설계 모델을 호출했습니다.")
    )
    monkeypatch.setattr(
        advisor, "_retrieve", lambda *_: pytest.fail("금액 계산에서 문서 검색을 호출했습니다.")
    )
    empty = ask("남은 예산 얼마예요?")
    assert "소계는 0원" in empty and "1,500,000원 남았어요" in empty
    assert "아직 선택할 부품은 CPU" in empty
    cpu = next(row for row in catalog_snapshot.parts if row["id"] == 101)
    partial = ask("선택한 부품 합계 알려줘", selected={"cpu": 101})
    assert f"{cpu['name']} {cpu['price']:,}원" in partial
    assert f"{survey['budget'] - cpu['price']:,}원 남았어요" in partial
    assert "아직 선택할 부품은 메인보드" in partial


@pytest.mark.parametrize("reject_first", [0, 10])
def test_gpu_first_response_matches_full_ranking_and_extends_on_demand(
    catalog_snapshot, monkeypatch, reject_first
):
    # Fictional GPU rows. Arrange DB order opposite to sales rank and track model work.
    sample = next(row for row in catalog_snapshot.parts if row["id"] == 402)
    catalog_snapshot.parts[:] = [row for row in catalog_snapshot.parts if row["category"] != "gpu"]
    for index in reversed(range(30)):
        catalog_snapshot.parts.append(
            {
                **sample,
                "id": 1000 + index,
                "source_key": f"fixture-gpu-{index}",
                "name": f"테스트 GPU {index}",
                "sold_units": 30 - index,
                "specs": {**sample["specs"], "tier": 0 if index < reject_first else 3},
            }
        )
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    generate = service.designer.generate
    batches = []

    def count_assessments(schema, instruction, data):
        if schema is service.designer.Assessments:
            batches.append(len(data["candidates"]))
        return generate(schema, instruction, data)

    monkeypatch.setattr(service.designer, "generate", count_assessments)
    survey = {**SURVEY, "mode": "new", "purposes": ["gaming"], "owned": {}, "budget": 2_000_000}
    body = {"survey": survey, "selected": {}, "category": "gpu", "budget": 500_000}
    baseline = deepcopy(survey)
    service.plan(baseline)
    expected = service.candidates({**body, "survey": baseline})["passed"]
    assert len(expected) == 30 - reject_first
    assert batches == [10, 10, 10]

    client = TestClient(create_app())
    base = (
        "/api/pc-consult/sessions/" + client.post("/api/pc-consult/sessions").json()["session_id"]
    )
    assert client.post(base + "/plan", json={"survey": survey}).status_code == 200
    batches.clear()

    def fetch(payload):
        response = client.post(base + "/candidates", json=payload)
        assert response.status_code == 200
        return response.json()["passed"]

    # Apply the same public response serialization to the full-list reference.
    expected = [Candidate.model_validate(item).model_dump(mode="json") for item in expected]
    assert fetch(body) == expected[:10]
    assert len(batches) == 1 + reject_first // 10
    for size in range(20, len(expected) + 1, 10):
        assert fetch(body) == expected[:size]
    assert fetch(body) == expected
    assert batches == [10, 10, 10]
    assert fetch({**body, "budget": 499_999}) == expected[:10]


def test_chat_filters_real_candidate_flow_and_keeps_sessions_isolated(
    catalog_snapshot, monkeypatch
):
    # Marked fixture SKUs, with both known and unverified desktop performance variants.
    indexed = {row["id"]: row for row in catalog_snapshot.parts}
    indexed[101]["brand"], indexed[102]["brand"] = "AMD", "Intel"
    for part_id, chipset, size in (
        (401, "GeForce RTX 3050", 8),
        (402, "GeForce RTX 3060 12GB", 12),
        (403, "Radeon RX 6600 XT", 8),
        (404, "GeForce RTX 3060", 8),
        (405, "GeForce RTX 4090 Laptop GPU", 16),
    ):
        indexed[part_id]["specs"].update(chipset=chipset, vram_gb=size)
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    app = create_app()
    survey = {**SURVEY, "mode": "new", "budget": 2_000_000, "owned": {}}

    def start():
        client = TestClient(app)
        prefix = (
            "/api/pc-consult/sessions/"
            + client.post("/api/pc-consult/sessions").json()["session_id"]
        )
        return client, prefix

    def choices(client, prefix, category):
        response = client.post(
            prefix + "/candidates",
            json={
                "survey": survey,
                "selected": {},
                "category": category,
                "budget": 500_000,
            },
        )
        assert response.status_code == 200
        data = response.json()
        return {r["part"]["part_id"] for key in ("passed", "needsReview") for r in data[key]}

    client, url = start()
    assert client.post(url + "/messages", json={"text": "Intel로만 바꿔줘"}).status_code == 200
    assert client.post(url + "/plan", json={"survey": survey}).status_code == 200
    assert choices(client, url, "cpu") == {102}
    assert choices(client, url, "gpu") == {401, 402, 403, 404, 405}
    why = client.post(url + "/messages", json={"text": "이 GPU는 왜 추천해요?"}).json()
    assert indexed[401]["name"] in why["text"] and "최저가" in why["text"]
    empty = client.post(
        url + "/candidates",
        json={"survey": survey, "selected": {}, "category": "gpu", "budget": 1000},
    ).json()
    assert not empty["passed"]
    why = client.post(url + "/messages", json={"text": "GPU가 왜 안 보여요?"}).json()
    assert "1,000원" in why["text"] and "충족한 상품이 없" in why["text"]
    assert (
        client.post(url + "/messages", json={"text": "GPU는 3060 이상만 원해"}).status_code == 200
    )
    assert choices(client, url, "gpu") == {402, 403}
    assert choices(client, url, "cpu") == {102}
    validation = client.post(
        url + "/validations", json={"survey": survey, "selected": {"gpu": 404}}
    )
    assert any(
        c["code"] == "PREFERENCE_GPU" and c["status"] == "FAIL" for c in validation.json()["checks"]
    )
    other, separate = start()
    assert (
        "후보를 조회하면"
        in other.post(separate + "/messages", json={"text": "왜 추천해?"}).json()["text"]
    )
    assert other.post(separate + "/plan", json={"survey": survey}).status_code == 200
    assert choices(other, separate, "cpu") == {101, 102}
    assert choices(other, separate, "gpu") == {401, 402, 403, 404, 405}

    # Add a measured 4060 fixture after the original shortlist assertions.
    indexed[406] = deepcopy(indexed[402])
    indexed[406].update(id=406, name="테스트 4060", source_key="fixture-406")
    indexed[406]["specs"].update(chipset="GeForce RTX 4060", vram_gb=8)
    catalog_snapshot.parts.append(indexed[406])
    assert client.post(url + "/messages", json={"text": "AMD CPU로 바꿔줘"}).status_code == 200
    assert choices(client, url, "cpu") == {101}
    assert choices(client, url, "gpu") == {402, 403, 406}
    change = client.post(url + "/messages", json={"text": "CPU를 AMD에서 인텔로 바꾸고 싶어"})
    assert change.status_code == 200 and "Intel" in change.json()["text"]
    revised_survey = {**survey, "budget": 6_000_000}
    budget_reply = client.post(
        url + "/messages",
        json={"text": "나 엄마한테 용돈 받아서 예산이 600만원이 되었어 다시 견적 짜줘"},
    )
    assert budget_reply.status_code == 200 and "새 예산" in budget_reply.json()["text"]
    assert client.post(url + "/plan", json={"survey": revised_survey}).status_code == 200
    survey = revised_survey
    assert choices(client, url, "cpu") == {102}
    assert client.post(url + "/messages", json={"text": "AMD CPU로 바꿔줘"}).status_code == 200
    reply = client.post(url + "/messages", json={"text": "GPU는 4060 이상으로 보여줘"})
    assert "RTX 4060 8GB" in reply.json()["text"]
    assert choices(client, url, "gpu") == {406}
    assert choices(client, url, "cpu") == {101}
    validation = client.post(
        url + "/validations", json={"survey": survey, "selected": {"gpu": 402}}
    )
    assert any(
        "RTX 4060" in c["message"] and c["status"] == "FAIL" for c in validation.json()["checks"]
    )
    for request, hint in (
        ("GPU는 4060 Ti 이상", "메모리 용량"),
        ("GPU는 RTX 9999 이상", "성능 자료"),
    ):
        assert hint in client.post(url + "/messages", json={"text": request}).json()["text"]
        assert choices(client, url, "gpu") == {406}
    assert (
        client.post(url + "/messages", json={"text": "RX 6600 XT 이상으로 보여줘"}).status_code
        == 200
    )
    assert choices(client, url, "gpu") == {403, 406}


@pytest.fixture
def visit(monkeypatch):
    app = create_app()
    client = TestClient(app)
    session = client.post("/api/pc-consult/sessions")
    assert session.status_code == 201
    url = "/api/pc-consult/sessions/" + session.json()["session_id"]
    monkeypatch.setattr(
        service,
        "plan",
        lambda survey: {
            "steps": ["storage"],
            "reasons": {},
            "allocations": {"storage": survey["budget"]},
            "criteria": [],
        },
    )
    assert client.post(url + "/plan", json={"survey": SURVEY}).status_code == 200
    return client, url, app


def test_scope_errors_events_and_messages(visit, monkeypatch):
    client, url, app = visit
    other = TestClient(app)
    assert other.get(url + "/events", headers={"X-Company-Id": "1"}).status_code == 404
    assert other.get(url + "/messages").status_code == 404
    assert other.get(url + "/events/stream").status_code == 404
    assert client.get(url + "/events/stream", headers={"Last-Event-ID": "bad"}).status_code == 422

    def unavailable(*_args, **_kwargs):
        raise PartsCatalogError("카탈로그 연결 실패")

    monkeypatch.setattr(service, "candidates", unavailable)
    query = {"survey": SURVEY, "category": "storage", "selected": {}, "budget": 200_000}
    assert client.post(url + "/candidates", json=query).status_code == 503
    history = client.get(url + "/events").json()
    assert [e["seq"] for e in history] == list(range(1, len(history) + 1))
    assert history[-1]["type"] == "run.failed"
    assert history[-1]["error"]["retryable"]
    assert client.get(url + "/events", params={"after": history[-2]["seq"]}).json() == history[-1:]

    monkeypatch.setattr(service, "chat", lambda *_: {"text": "테스트 응답", "sources": []})
    response = client.post(url + "/messages", json={"text": "부품을 확인해 주세요."})
    assert response.status_code == 200
    messages = client.get(url + "/messages").json()
    assert messages == response.json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]


def test_approval_rechecks_prices_consent_and_versions(visit, monkeypatch):
    client, url, _ = visit
    catalog = {
        "items": [
            {
                "source_key": "test-storage",
                "category": "storage",
                "part_id": 123,
                "part_name_snapshot": "테스트 저장장치",
                "unit_price": 80000,
                "quantity": 1,
                "price_checked_at": None,
            }
        ],
        "total_amount": 80000,
        "validation": {"status": "CONDITIONAL", "basis": "api", "checks": []},
    }

    def quote(*_, validation_stage):
        with validation_stage():
            return deepcopy(catalog)

    monkeypatch.setattr(service, "quote", quote)
    request = {"survey": SURVEY, "selected": {"storage": 123}, "version": 1}
    draft = client.post(url + "/quotes", json=request).json()
    assert draft["status"] == "DRAFT"
    assert client.post(url + "/quotes", json=request).json() == draft
    confirm = {"quote_id": draft["quote_id"], "accept_conditions": False}
    target = url + "/quotes/1/confirm"
    assert client.post(target, json=confirm).status_code == 422
    confirm["accept_conditions"] = True
    catalog["items"][0]["unit_price"] = catalog["total_amount"] = 84000
    assert client.post(target, json=confirm).status_code == 409
    draft2 = client.post(url + "/quotes", json={**request, "version": 2}).json()
    assert client.post(target, json=confirm).status_code == 409
    confirm["quote_id"] = draft2["quote_id"]
    target = url + "/quotes/2/confirm"
    first = client.post(target, json=confirm)
    assert first.status_code == 200
    assert first.json()["storage"] == "session"
    assert first.json()["quote"]["status"] == "CONFIRMED"
    assert first.json()["quote"]["total_amount"] == 84000
    assert client.post(target, json=confirm).json() == first.json()
    assert client.post(url + "/plan", json={"survey": SURVEY}).status_code == 200
    assert client.post(target, json=confirm).status_code == 409


def test_refuses_client_prices_and_stale_survey(visit):
    client, url, _ = visit
    query = {
        "survey": SURVEY,
        "selected": {"storage": {"part_id": 123, "current_price": 0}},
        "version": 1,
    }
    assert client.post(url + "/quotes", json=query).status_code == 422
    query.update(survey={**SURVEY, "budget": 999999}, selected={"storage": 123})
    assert client.post(url + "/quotes", json=query).status_code == 409


def test_failed_replan_preserves_active_survey_and_design(visit, monkeypatch):
    client, url, app = visit
    session = app.state.pc_sessions.read(url.rsplit("/", 1)[1], client.cookies.get(COOKIE))
    session.design["existing"] = True

    def fail(inputs):
        inputs["_design"]["partial"] = True
        raise PartsCatalogError("테스트 카탈로그 연결 실패")

    monkeypatch.setattr(service, "plan", fail)
    assert (
        client.post(url + "/plan", json={"survey": {**SURVEY, "budget": 6_000_000}}).status_code
        == 503
    )
    assert session.survey.budget == SURVEY["budget"]
    assert session.design == {"existing": True}


def test_survey_and_clarification_follow_the_customer_from_chat_to_plan(
    catalog_snapshot, monkeypatch
):
    from app.domains.hardware.pc_consultation import advisor, designer

    survey = {
        **SURVEY,
        "budget": 1_000_000,
        "purposes": ["video"],
        "problems": ["heat"],
        "problemNote": "렌더링할 때 뜨거워요",
    }
    clarify = "가벼운 작업을 할 때도 컴퓨터가 꺼지나요?"
    customer = "측정값은 없어요. 영상 편집할 때 한 번 꺼졌어요."
    generate = designer.generate
    plans = []

    def model(schema, instruction, data):
        if schema is designer.Design:
            plans.append(data)
            if len(plans) == 1:
                return schema(steps=[], clarification=clarify, requires_ssd=False)
        return generate(schema, instruction, data)

    monkeypatch.setattr(designer, "generate", model)
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    received = []

    def reply(question, context, history):
        received.append((question, context, history))
        return advisor.local_reply("테스트 응답")

    monkeypatch.setattr(advisor, "advise", reply)
    client = TestClient(create_app())
    session_id = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session_id}"

    def ask(text, **fields):
        result = client.post(path + "/messages", json={"text": text, **fields})
        assert result.status_code == 200, result.text
        return result.json()["text"]

    reminder = ask("설문지에 적었잖아요", survey=survey)
    assert all(word in reminder for word in ("1,000,000원", "영상 편집", "발열"))
    assert client.post(path + "/plan", json={"survey": survey}).status_code == 422
    events = client.get(path + "/events").json()
    assert [e["type"] for e in events[-2:]] == ["task.needs_input", "run.needs_input"]
    assert client.get(path + "/messages").json()[-1]["content"] == clarify
    ask(customer)
    question, context, history = received.pop()
    assert question == customer and context["survey"] == survey
    assert history[-1] == {"role": "assistant", "content": clarify}
    assert client.post(path + "/plan", json={"survey": survey}).status_code == 200
    assert plans[-1]["survey"] == survey
    assert {"role": "user", "content": customer} in plans[-1]["history"]


def test_reviewed_survey_cannot_change_an_existing_quote(visit):
    client, path, _ = visit
    revised = {**SURVEY, "budget": 1_000_000}
    message = {"text": "설문지에 적었잖아요", "survey": revised}
    assert "1,000,000원" in client.post(path + "/messages", json=message).json()["text"]
    assert (
        client.post(path + "/messages", json={**message, "selected": {"cpu": 1}}).status_code == 409
    )
    assert (
        "200,000원"
        in client.post(path + "/messages", json={"text": message["text"]}).json()["text"]
    )


def test_sse_resumes_from_last_event_id(visit):
    client, url, app = visit
    history = client.get(url + "/events").json()
    cursor = history[-2]["seq"]

    async def receive():
        await asyncio.Event().wait()

    request = Request(
        {
            "type": "http",
            "app": app,
            "method": "GET",
            "path": url + "/events/stream",
            "headers": [
                (b"cookie", f"{COOKIE}={client.cookies[COOKIE]}".encode()),
                (b"last-event-id", str(cursor).encode()),
            ],
        },
        receive=receive,
    )

    async def read_next_event():
        response = await stream(request, url.rsplit("/", 1)[-1], after=0)
        assert response.media_type == "text/event-stream"
        chunks = response.body_iterator
        try:
            assert await anext(chunks) == ": connected\n\n"
            return await anext(chunks)
        finally:
            await chunks.aclose()

    lines = asyncio.run(read_next_event()).splitlines()
    assert lines[0] == f"id: {cursor + 1}"
    assert json.loads(lines[1].removeprefix("data: ")) == history[-1]
