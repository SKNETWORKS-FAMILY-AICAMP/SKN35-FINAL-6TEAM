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


@pytest.fixture
def pc_model(monkeypatch):
    from app.domains.hardware.pc_consultation import advisor, designer

    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(designer, "enabled", lambda: False)
    requests = []

    def provider(_key, request):
        data = json.loads(request["input"])
        requests.append(data)
        keys = [row["chunk_key"] for row in data["evidence"][:1]]
        answer = {
            "text": f"모델이 작성한 답변 {len(requests)}",
            "grounding": "documents" if keys else "clarification",
            "intent": "chat",
            "amount": None,
            "citations": keys,
        }
        return {
            "status": "completed",
            "model": advisor.MODEL,
            "id": "resp_fixture",
            "output": [
                {
                    "role": "assistant",
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(answer)}],
                }
            ],
        }

    monkeypatch.setattr(advisor, "_request_openai", provider)
    return requests


def test_budget_recall_uses_user_turns_and_keeps_hypotheses_out_of_confirmed_amounts(
    pc_model, monkeypatch
):
    monkeypatch.setattr(service.advisor, "_retrieve", lambda *_: ("keyword", []))
    client = TestClient(create_app())
    route = "/api/pc-consult/sessions"
    survey = {**SURVEY, "mode": "new", "budget": 1_500_000, "owned": {}}

    def ask(text):
        reply = client.post(path, json={"text": text, "survey": survey})
        assert reply.status_code == 200, reply.text
        assert reply.json()["action"] is None
        return reply.json()["text"]

    path = f"{route}/{client.post(route).json()['session_id']}/messages"
    ask("그래픽카드에만 50만 원을 쓸게요. 전체 예산에서 나머지 부품에 얼마까지 쓸 수 있어요?")
    assert pc_model[-1]["current"]["budget_plan"]["other_parts_krw"] == 1_000_000
    ask("아직 구매한 건 없어요. 그래픽카드만 65만 원으로 올린다고 가정하면 얼마가 남아요?")
    assert pc_model[-1]["current"]["budget_plan"] == {
        "total_krw": 1_500_000,
        "confirmed_gpu_krw": 500_000,
        "hypothetical_gpu_krw": 650_000,
        "other_parts_krw": 850_000,
    }
    recall = "그럼 제가 원래 확정한 그래픽카드 예산과 전체 예산은 각각 얼마였죠?"
    message = ask(recall)
    assert "500,000" in message and "1,500,000" in message and "650,000" not in message
    assert len(pc_model) == 2
    ask("이제 65만 원으로 확정할게요.")
    assert "hypothetical_gpu_krw" not in pc_model[-1]["current"]["budget_plan"]
    assert "650,000" in ask("지금 확정한 GPU 예산이 얼마죠?")
    assert "500,000" in ask("처음 GPU 예산이 얼마였죠?")
    path = f"{route}/{client.post(route).json()['session_id']}/messages"
    assert "확인되지" in ask(recall)


def test_radeon_questions_reach_the_model_with_evidence_history_and_corrections(pc_model):
    app = create_app()
    client = TestClient(app)
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}/messages"
    questions = [
        "라데온 GPU를 쓰는데 인텔 CPU도 쓸 수 있어요?",
        "MSI MAG B650 TOMAHAWK WIFI예요. 지금 메인보드는 그대로 두고 싶어요.",
        "그럼 보드까지 교체한다고 가정하면 추천이 왜 달라져요?",
        "아까 원래 조건에서는요?",
        "이름을 잘못 봤어요. 실제 보드는 MSI MAG B550 TOMAHAWK예요.",
        "그러면 기존 보드를 살리는 쪽은요?",
    ]
    for index, question in enumerate(questions):
        result = client.post(path, json={"text": question})
        assert result.status_code == 200, result.text
        assert result.json()["text"] == f"모델이 작성한 답변 {index + 1}"
        assert pc_model[-1]["question"] == question
        assert [m["text"] for m in pc_model[-1]["history"] if m["role"] == "user"] == questions[
            :index
        ]
        assert result.json()["messages"][-1]["sources"] == result.json()["sources"]
    for turn, key in ((0, "RADEON_INTEL"), (1, "AM5"), (2, "AM5"), (4, "AM4"), (5, "AM4")):
        assert "PCREF:PLATFORM:" + key in [r["chunk_key"] for r in pc_model[turn]["evidence"]]
    for turn in (4, 5):
        assert all("B650" not in r["title"] for r in pc_model[turn]["evidence"])
    assert not app.state.pc_sessions.read(session, client.cookies.get(COOKIE)).candidate_preferences


def test_radeon_discussion_uses_survey_and_keeps_sessions_separate(pc_model):
    app = create_app()
    survey = {
        **SURVEY,
        "owned": {
            "gpu": {"category": "gpu", "name": "Radeon RX 6600 XT", "part_id": None},
            "motherboard": {
                "category": "motherboard",
                "name": "MSI MAG B550 TOMAHAWK",
                "part_id": None,
            },
        },
    }
    for fields in ({"survey": survey}, {}):
        client = TestClient(app)
        session = client.post("/api/pc-consult/sessions").json()["session_id"]
        reply = client.post(
            f"/api/pc-consult/sessions/{session}/messages",
            json={"text": "보드를 유지한다면 CPU를 어떻게 고르죠?", **fields},
        )
        assert reply.status_code == 200, reply.text
        assert not pc_model[-1]["history"]
    assert pc_model[0]["current"]["survey"]["owned"] == survey["owned"]
    assert any(r["chunk_key"].endswith(":AM4") for r in pc_model[0]["evidence"])
    assert not pc_model[1]["current"]


def test_selected_socket_mismatch_is_reported_from_catalog(catalog_snapshot, pc_model, monkeypatch):
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}"
    survey = {**SURVEY, "mode": "new", "budget": 1_500_000, "owned": {}}
    assert client.post(path + "/plan", json={"survey": survey}).is_success
    board = next(row for row in catalog_snapshot.parts if row["id"] == 201)
    board["specs"]["socket"] = "M2"
    reply = client.post(
        path + "/messages",
        json={
            "text": "현재 CPU와 메인보드가 호환되나요?",
            "survey": survey,
            "selected": {"cpu": 101, "motherboard": 201},
        },
    )
    assert reply.is_success, reply.text
    text = reply.json()["text"]
    assert "호환 불가" in text and "M1" in text and "M2" in text
    assert not pc_model


def test_radeon_discussion_uses_selected_parts_and_the_cpu_shortlist(
    catalog_snapshot, pc_model, monkeypatch
):
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    indexed = {row["id"]: row for row in catalog_snapshot.parts}
    indexed[401]["specs"]["chipset"] = "Radeon RX 6600"
    indexed[201]["specs"]["socket"] = "AM5"
    survey = {**SURVEY, "mode": "new", "budget": 1_200_000, "owned": {}}
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}"
    assert client.post(path + "/plan", json={"survey": survey}).status_code == 200
    candidates = client.post(
        path + "/candidates",
        json={"survey": survey, "selected": {}, "category": "cpu", "budget": survey["budget"]},
    ).json()
    first = candidates["passed"][0]
    result = client.post(
        path + "/messages",
        json={
            "text": "이 그래픽카드를 골랐는데 왜 이 CPU를 추천해요? 인텔은 못 써요?",
            "survey": survey,
            "selected": {"gpu": 401, "motherboard": 201},
        },
    )
    assert result.status_code == 200, result.text
    context = pc_model[-1]["current"]
    assert context["selected"]["motherboard"]["specs"]["socket"] == "AM5"
    assert context["selected"]["gpu"]["specs"]["chipset"] == "Radeon RX 6600"
    assert first["reason"] == context["shortlists"]["cpu"]["reason"]
    assert first["part"]["name"] in context["shortlists"]["cpu"]["shown"]


def test_delegated_build_action_requires_an_active_shortlist(
    catalog_snapshot, pc_model, monkeypatch
):
    designer = service.designer
    generate = designer.generate
    observed_steps = []

    def classify(schema, instruction, data):
        if schema is designer.Preference:
            observed_steps.append(data["candidate_step"])
            return schema(
                apply_recommended_build=True,
                category=None,
                requirement="전체 선택을 위임",
                clarification="",
            )
        return generate(schema, instruction, data)

    monkeypatch.setattr(designer, "enabled", lambda: True)
    monkeypatch.setattr(designer, "generate", classify)
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}"
    survey = {**SURVEY, "mode": "new", "budget": 1_200_000, "owned": {}}
    message = {"text": "조건에 맞는 조합 선택은 맡길게요"}
    assert client.post(path + "/plan", json={"survey": survey}).is_success
    assert client.post(path + "/messages", json=message).json()["action"] is None
    candidates = client.post(
        path + "/candidates",
        json={"survey": survey, "selected": {}, "category": "cpu", "budget": 500_000},
    )
    assert candidates.json()["passed"]
    assert (
        client.post(path + "/messages", json=message).json()["action"] == "apply_recommended_build"
    )
    assert observed_steps == [None, "cpu"]
    assert all("action" not in row for row in client.get(path + "/messages").json())


def test_messages_cite_the_reviewed_product_scope_before_general_search(monkeypatch, pc_model):
    from app.domains.hardware.pc_consultation import advisor, official_references

    assert (
        official_references.retrieve(
            "블렌더 렌더링용 PC인데 NZXT H5 Flow (2024) 최대 GPU 길이가 몇 mm인가요?"
        )
        is None
    )

    def unexpected(*args, **kwargs):
        pytest.fail("공식 문헌 상담에서 범위 밖 전체 검색을 호출했습니다.")

    monkeypatch.setattr(advisor, "search_passages", unexpected)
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
        assert expected in pc_model[-1]["evidence"][0]["text"]
        assert result["text"] == f"모델이 작성한 답변 {len(pc_model)}"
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


def test_customer_starts_quote_and_checks_partial_budget_by_message(
    catalog_snapshot, monkeypatch, pc_model
):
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

    monkeypatch.setattr(advisor, "_retrieve", lambda *_: ("keyword", []))
    questions = ["150만 원으로 PC 한 대 맞춰줘.", "게임용이에요.", "QHD 144Hz로 할게요"]
    for i, question in enumerate(questions):
        assert ask(question) == f"모델이 작성한 답변 {i + 1}"
        assert pc_model[-1]["question"] == question
        assert [m["text"] for m in pc_model[-1]["history"] if m["role"] == "user"] == questions[:i]
    survey = {**SURVEY, "mode": "new", "owned": {}, "purposes": ["gaming"], "budget": 1_500_000}
    assert client.post(path + "/plan", json={"survey": survey}).status_code == 200
    monkeypatch.setattr(
        designer, "generate", lambda *_: pytest.fail("금액 계산에서 설계 모델을 호출했습니다.")
    )
    monkeypatch.setattr(
        advisor, "_retrieve", lambda *_: pytest.fail("금액 계산에서 문서 검색을 호출했습니다.")
    )
    assert ask("남은 예산 얼마예요?") == "모델이 작성한 답변 4"
    empty = pc_model[-1]["current"]["quote_progress"]
    assert empty["subtotal_krw"] == 0 and empty["remaining_krw"] == 1_500_000
    assert "CPU" in empty["missing"]
    cpu = next(row for row in catalog_snapshot.parts if row["id"] == 101)
    assert ask("선택한 부품 합계 알려줘", selected={"cpu": 101}) == "모델이 작성한 답변 5"
    partial = pc_model[-1]["current"]["quote_progress"]
    assert partial["items"][0]["part_name_snapshot"] == cpu["name"]
    assert partial["subtotal_krw"] == cpu["price"]
    assert partial["remaining_krw"] == survey["budget"] - cpu["price"]
    assert "CPU" not in partial["missing"] and "메인보드" in partial["missing"]


def test_policy_turn_uses_survey_and_published_passage_without_a_script(monkeypatch, pc_model):
    from app.companies import policy_consultation

    monkeypatch.setattr(
        policy_consultation,
        "lookup_policy",
        lambda *a, **kw: {
            "status": {"shipping_fee": "published"},
            "passages": [
                {
                    "topic": "shipping_fee",
                    "title": "테스트 정책",
                    "url": "",
                    "text": "가상 배송비 3,000원",
                }
            ],
        },
    )
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    reply = client.post(
        f"/api/pc-consult/sessions/{session}/messages",
        json={"text": "배송비는요?", "survey": SURVEY},
    )
    assert reply.is_success and reply.json()["text"] == "모델이 작성한 답변 1"
    turn = pc_model[-1]
    assert turn["current"]["budget_krw"] == SURVEY["budget"]
    assert turn["current"]["policy_status"] == {"shipping_fee": "published"}
    assert turn["evidence"][0]["text"] == "가상 배송비 3,000원"


def test_failed_generation_can_retry_without_repeating_customer_turn(monkeypatch, pc_model):
    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}/messages"
    message = {"text": "소리가 자꾸 끊기는데 어디부터 확인하죠?"}
    with monkeypatch.context() as patch:
        patch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
        assert client.post(path, json=message).status_code == 503
    assert client.get(path).json() == []
    assert client.post(path, json=message).is_success
    assert pc_model[-1]["history"] == []
    assert [row["role"] for row in client.get(path).json()] == ["user", "assistant"]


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
    catalog_snapshot, monkeypatch, pc_model
):
    monkeypatch.setattr(service.designer, "enabled", lambda: True)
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
    scope = pc_model[-1]["current"]["shortlists"]["gpu"]
    assert indexed[401]["name"] in scope["shown"] and "가상 성능 자료" in scope["reason"]
    assert why["text"] == f"모델이 작성한 답변 {len(pc_model)}"
    empty = client.post(
        url + "/candidates",
        json={"survey": survey, "selected": {}, "category": "gpu", "budget": 1000},
    ).json()
    assert not empty["passed"]
    why = client.post(url + "/messages", json={"text": "GPU가 왜 안 보여요?"}).json()
    scope = pc_model[-1]["current"]["shortlists"]["gpu"]
    assert scope["budget"] == 1_000 and not scope["shown"]
    assert why["text"] == f"모델이 작성한 답변 {len(pc_model)}"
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
    assert other.post(separate + "/messages", json={"text": "왜 추천해?"}).is_success
    assert "shortlists" not in pc_model[-1]["current"]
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
    assert (
        change.status_code == 200 and change.json()["text"] == f"모델이 작성한 답변 {len(pc_model)}"
    )
    assert pc_model[-1]["current"]["preference_filter"] == {"cpu": "Intel"}
    revised_survey = {**survey, "budget": 6_000_000}
    budget_reply = client.post(
        url + "/messages",
        json={"text": "나 엄마한테 용돈 받아서 예산이 600만원이 되었어 다시 견적 짜줘"},
    )
    assert (
        budget_reply.status_code == 200
        and budget_reply.json()["text"] == f"모델이 작성한 답변 {len(pc_model)}"
    )
    assert pc_model[-1]["current"]["budget_krw"] == survey["budget"]
    assert client.post(url + "/plan", json={"survey": revised_survey}).status_code == 200
    survey = revised_survey
    assert choices(client, url, "cpu") == {102}
    assert client.post(url + "/messages", json={"text": "AMD CPU로 바꿔줘"}).status_code == 200
    reply = client.post(url + "/messages", json={"text": "GPU는 4060 이상으로 보여줘"})
    assert reply.json()["text"] == f"모델이 작성한 답변 {len(pc_model)}"
    assert pc_model[-1]["current"]["preference_filter"] == {"gpu": "RTX 4060 8GB"}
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
                return schema(
                    steps=[], clarification=clarify, requires_ssd=False, required_gpu_chipset=None
                )
        return generate(schema, instruction, data)

    monkeypatch.setattr(designer, "generate", model)
    monkeypatch.setattr(service, "_read", lambda **_: catalog_snapshot)
    received = []

    def reply(question, context, history):
        received.append((question, context, history))
        return {"text": "테스트 응답", "sources": []}

    monkeypatch.setattr(advisor, "advise", reply)
    client = TestClient(create_app())
    session_id = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session_id}"

    def ask(text, **fields):
        result = client.post(path + "/messages", json={"text": text, **fields})
        assert result.status_code == 200, result.text
        return result.json()["text"]

    reminder = ask("설문지에 적었잖아요", survey=survey)
    assert reminder == "테스트 응답" and received[-1][1]["survey"] == survey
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


def test_reviewed_survey_cannot_change_an_existing_quote(visit, pc_model):
    client, path, _ = visit
    revised = {**SURVEY, "budget": 1_000_000}
    message = {"text": "설문지에 적었잖아요", "survey": revised}
    assert client.post(path + "/messages", json=message).is_success
    assert pc_model[-1]["current"]["budget_krw"] == 1_000_000
    assert (
        client.post(path + "/messages", json={**message, "selected": {"cpu": 1}}).status_code == 409
    )
    assert client.post(path + "/messages", json={"text": message["text"]}).is_success
    assert pc_model[-1]["current"]["budget_krw"] == 200_000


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


def test_clear_profanity_gets_a_notice_and_never_reaches_the_model(pc_model):
    from app.consultation import safety

    client = TestClient(create_app())
    session = client.post("/api/pc-consult/sessions").json()["session_id"]
    path = f"/api/pc-consult/sessions/{session}/messages"
    reply = client.post(path, json={"text": "씨발 견적 다시 내"})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["text"] == safety.PROFANITY_NOTICE
    assert body["sources"] == [] and body["action"] is None
    assert [message["role"] for message in body["messages"]] == ["user", "assistant"]
    assert body["messages"][0]["content"] == "씨발 견적 다시 내"
    assert pc_model == []
