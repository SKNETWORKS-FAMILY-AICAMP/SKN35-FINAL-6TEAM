"""Exercise the live-call boundary without any credentials or external requests."""

import json
from contextlib import contextmanager
from threading import Event
from urllib.error import HTTPError
from uuid import uuid5

import pytest

from app.domains.hardware.pc_consultation import advisor, complete, service
from app.domains.hardware.pc_consultation.reviewed_documents import document, manufacturer_points
from app.domains.hardware.quote_graph.adapters import ServiceUnavailable
from app.rag.dual_adapter_dpr import DualAdapterDPR
from app.rag.embeddings import DIMENSION
from app.rag.loader import load_corpus
from app.rag.points import POINT_NAMESPACE, Point, build_points


def response(**overrides):
    answer = {
        "text": "GPU에 사용할 금액을 알려 주세요.",
        "grounding": "clarification",
        "intent": "ask_gpu_budget",
        "amount": None,
        "citations": [],
        **overrides,
    }
    return {
        "status": "completed",
        "id": "resp_test",
        "model": "gpt-5-mini-test",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(answer)}],
            }
        ],
    }


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    points = [*build_points(load_corpus()), *manufacturer_points()]
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key-not-a-credential")
    monkeypatch.setattr(advisor, "_index", lambda: (points, None, None))


def test_quote_search_uses_verified_source_payloads_when_the_local_index_is_unavailable(
    offline, monkeypatch
):
    def unavailable(*args):
        raise ServiceUnavailable("테스트 색인 미설치")

    monkeypatch.setattr(complete.LocalServices, "retrieve", unavailable)
    build = complete._SelectedBuild([], [])
    question = "CB16GS4800 노트북용 메모리"
    filters = {"verification_status": "verified", "brand": "Crucial"}

    hits = build.retrieve(question, filters)

    assert hits[0]["chunk_key"] == "BW20261119:CHK-HW19-014"
    assert all(hit["verification_status"] == "verified" for hit in hits)
    assert all(hit["source_key"] and hit["publisher"] and hit["source_url"] for hit in hits)
    assert build.retrieve(question, {**filters, "brand": "fixture-unmatched-brand"}) == []


def test_consultation_indexes_and_searches_with_evaluated_dpr(monkeypatch, tmp_path):
    embeds = []
    local_only_values = []

    # Synthetic backbone keeps the test offline while exercising the shipped adapter weights.
    class Backbone:
        def embed_documents(self, texts):
            embeds.append("documents")
            return ([1.0] + [0.0] * (DIMENSION - 1) for _ in texts)

        def embed_query(self, text):
            return [1.0] + [0.0] * (DIMENSION - 1)

    def open_backbone(*, cache_dir, local_files_only):
        assert cache_dir == str(tmp_path)
        local_only_values.append(local_files_only)
        return Backbone()

    monkeypatch.setenv("BUILDWISE_RAG_MODEL_CACHE", str(tmp_path))
    monkeypatch.setattr(advisor, "LocalEmbedder", open_backbone)
    staged_vectors = tmp_path / "staged.npz"
    live_vectors = tmp_path / "pc-consultation-dpr-v1.npz"
    with monkeypatch.context() as preparing:
        preparing.setattr(advisor, "QdrantClient", lambda *args: pytest.fail("Unexpected index"))
        advisor.prepare_document_vectors(staged_vectors)
        advisor.prepare_document_vectors(staged_vectors)
    assert not live_vectors.exists()
    staged_vectors.rename(live_vectors)
    points = advisor._load_production_points()
    _, encoder, store = index = advisor._build_index(points)
    assert isinstance(encoder, DualAdapterDPR)
    try:
        schema = store.client.get_collection(store.collection).config.metadata["buildwise"]
        assert schema["embedding_model"] == "dpr_minilm_dual"
        assert schema["embedding_revision"] == (
            "6746cfb5b847c1a999c305cdfcbabffdf1ec7dd1389444eb017caaab1425f64e"
        )
        monkeypatch.setattr(advisor, "_index", lambda: index)
        mode, sources = advisor._retrieve("CB16GS4800 노트북용 메모리", {})
        assert mode == "hybrid" and sources
        assert embeds == ["documents"]
        assert local_only_values == [False, False, True]
    finally:
        store.client.close()


def test_document_vector_cache_rebuilds_for_changed_inputs_and_damage(tmp_path):
    class Encoder:
        def embed_documents(self, texts):
            for text in texts:
                embedded.append(text)
                yield [1.0] + [0.0] * (DIMENSION - 1)

    embedded = []
    encoder = Encoder()
    path = tmp_path / "vectors.npz"
    original = manufacturer_points()[0]
    changed = Point(original.id, original.payload | {"chunk_text": "변경 테스트 자료"}, None)

    advisor._cached_document_vectors(encoder, [original], "checkpoint-v1", path)
    advisor._cached_document_vectors(encoder, [changed], "checkpoint-v1", path)
    advisor._cached_document_vectors(encoder, [changed], "checkpoint-v2", path)
    path.write_bytes(b"invalid test cache")
    advisor._cached_document_vectors(encoder, [changed], "checkpoint-v2", path)

    assert embedded[0] == original.payload["chunk_text"]
    assert embedded[1:] == [changed.payload["chunk_text"]] * 3

    with pytest.raises(FileExistsError):
        advisor._cached_document_vectors(
            encoder, [changed], "checkpoint-v2", path / "cache.npz", required=True
        )


def test_prepare_document_vectors_requires_a_cache_directory(monkeypatch, tmp_path):
    monkeypatch.delenv("BUILDWISE_RAG_MODEL_CACHE", raising=False)
    with pytest.raises(RuntimeError, match="BUILDWISE_RAG_MODEL_CACHE"):
        advisor.prepare_document_vectors(tmp_path / "staged.npz")


def test_first_search_uses_verified_corpus_while_dense_index_is_building(monkeypatch):
    entered, finish = Event(), Event()
    calls = []

    def build(points):
        calls.append(points)
        entered.set()
        assert finish.wait(5)
        return points, "encoder", "store"

    advisor._start_index.cache_clear()
    monkeypatch.setattr(advisor, "_build_index", build)
    try:
        mode, sources = advisor._retrieve("CB16GS4800 메모리", {})
        assert mode == "keyword" and sources
        assert entered.wait(2)
        assert advisor._index()[1:] == (None, None)
        finish.set()
        advisor._start_index()[1].result(timeout=2)
        assert advisor._index()[1:] == ("encoder", "store")
        assert len(calls) == 1
    finally:
        finish.set()
        advisor._start_index.cache_clear()


def test_local_preview_uses_its_adapter_and_cites_the_official_page(monkeypatch):
    point = manufacturer_points()[0]
    key = "preview:test-energy-standard"
    url = "https://example.test/computers.pdf#page=5"
    preview_point = Point(
        uuid5(POINT_NAMESPACE, key),
        point.payload
        | {
            "chunk_key": key,
            "chunk_text": "데스크톱 유휴 전력 시험 예시 문단",
            "source_url": url,
            "document_type": advisor.preview.DOCUMENT_TYPE,
            "metadata": {},
        },
        None,
    )

    class Encoder:
        token_limit = 128

        def embed_query(self, text):
            return [1.0] + [0.0] * (DIMENSION - 1)

        def embed_documents(self, texts):
            return (self.embed_query(text) for text in texts)

    @contextmanager
    def open_encoder():
        yield Encoder(), "preview-checkpoint"

    monkeypatch.setenv("BUILDWISE_RAG_LOCAL_PREVIEW", "1")
    monkeypatch.delenv("BUILDWISE_RAG_PREVIEW_VECTORS_DIR", raising=False)
    monkeypatch.setattr(advisor.preview, "open_encoder", open_encoder)
    monkeypatch.setattr(advisor.preview, "load_points", lambda: [preview_point])
    monkeypatch.setattr(advisor, "build_points", lambda corpus: [])
    monkeypatch.setattr(advisor, "manufacturer_points", list)
    monkeypatch.setattr(advisor, "load_extended_hardware_points", list)
    advisor._start_index.cache_clear()
    try:
        mode, sources = advisor._retrieve("데스크톱 유휴 전력 시험 조건이 뭔가요?", {})
        assert mode == "hybrid"
        assert sources[0]["url"] == url and sources[0]["origin"] == "공식 기술 자료"
        _, _, store = advisor._index()
        assert store.model_schema["embedding_revision"] == "preview-checkpoint"
    finally:
        advisor._start_index.cache_clear()


def test_actual_release_search_and_trusted_source_attachment(offline, monkeypatch):
    key = "BW20261119:CHK-HW19-014"

    def provider(token, request):
        assert token == "fixture-key-not-a-credential"
        assert request["model"] == "gpt-5-mini"
        assert request["text"]["format"]["strict"] and not request["store"]
        assert token not in json.dumps(request)
        data = json.loads(request["input"])
        assert key in [s["chunk_key"] for s in data["evidence"]]
        return response(
            text="CB16GS4800은 노트북용 262핀 SO-DIMM입니다.",
            intent="chat",
            grounding="documents",
            citations=[key],
        )

    monkeypatch.setattr(advisor, "_request_openai", provider)
    result = advisor.advise("CB16GU4800과 CB16GS4800 중 노트북에 쓸 모델이 뭔가요?", {}, [])
    assert result["retrieval_mode"] == "keyword"
    assert result["response_id"] == "resp_test"
    assert [s["chunk_key"] for s in result["sources"]] == [key]
    assert result["sources"][0]["url"].startswith("https://content.crucial.com/")


@pytest.mark.parametrize(
    ("question", "key"),
    [
        ("MONTECH APX 650W ATX 파워 길이와 규격", "POWER:MONTECH-APX-650W"),
        ("Peerless Assassin 120 SE DTPC 열 시험대 125~260 W", "THERMALRIGHT:PA120-SE:DTPC"),
        (
            "ASUS TUF GAMING B850-PLUS WIFI Ryzen 7000 CT32G48C40U5.M16A1 메모리 QVL",
            "ASUS:B850-PLUS-WIFI:RYZEN7000:CT32G48C40U5.M16A1",
        ),
    ],
)
def test_manufacturer_passages_searchable_without_quote_and_unique_in_quote(offline, question, key):
    _, results = advisor._retrieve(question, {})
    assert document(key) in results
    _, with_selection = advisor._retrieve(question, {"check_documents": [document(key)]})
    assert [row["chunk_key"] for row in with_selection].count(key) == 1


def test_current_build_passage_can_be_cited_but_is_not_carried_into_another_quote(
    offline, monkeypatch
):
    from app.domains.hardware.pc_consultation.catalog import validate_selection

    rows = [
        {
            "id": 1,
            "category": "case",
            "name": "Test case",
            "specs": {
                "max_cpu_cooler_mm": 170,
                "max_cpu_cooler_mm_source_url": "https://example.test/case",
            },
        },
        {
            "id": 2,
            "category": "cooler",
            "name": "Test cooler",
            "specs": {"height_mm": 155, "height_mm_source_url": "https://example.test/cooler"},
        },
    ]
    checks = validate_selection({"case": 1, "cooler": 2}, rows)
    case, cooler = next(c["sources"] for c in checks if c["check_type"] == "COOLER_CLEARANCE")
    context = {"check_documents": [case, cooler]}
    question = "선택한 케이스에서 이 CPU 쿨러가 들어가는 근거를 알려주세요."

    def provider(token, request):
        prompt = json.loads(request["input"])
        assert "check_documents" not in prompt["current"]
        evidence = {s["chunk_key"]: s for s in prompt["evidence"]}
        assert "170" in evidence[case["chunk_key"]]["text"]
        assert "155" in evidence[cooler["chunk_key"]]["text"]
        return response(
            text="케이스 허용 높이는 170 mm, 쿨러 기본 높이는 155 mm입니다.",
            intent="chat",
            grounding="documents",
            citations=[case["chunk_key"], cooler["chunk_key"]],
        )

    monkeypatch.setattr(advisor, "_request_openai", provider)
    result = advisor.advise(question, context, [])
    assert result["sources"] == [case, cooler]
    _, other_sources = advisor._retrieve(question, {})
    assert {source["chunk_key"] for source in other_sources}.isdisjoint(
        [case["chunk_key"], cooler["chunk_key"]]
    )


def test_quote_retrieval_excludes_other_cooler_but_allows_an_explicit_comparison(offline):
    context = {
        "check_documents": [{"chunk_key": "selected-cooler"}],
        "selected": {"쿨러": {"name": "Thermalright Peerless Assassin 120 SE"}},
    }
    passages = {p.payload["chunk_key"]: p.payload for p in advisor._index()[0]}
    noctua = passages["BW20261119:CHK-HW19-020"]
    assert not advisor._matches_quote_or_question(noctua, "지금 선택한 쿨러 높이는?", context)
    assert advisor._matches_quote_or_question(noctua, "NH-D15 G2로 바꾸면 높이는?", context)
    crucial = passages["BW20261119:CHK-HW19-014"]
    assert advisor._matches_quote_or_question(crucial, "CB16GS4800은 어떤 규격인가요?", context)


def test_explicit_white_case_request_produces_preview_with_conversational_answer(
    offline, monkeypatch
):
    monkeypatch.setattr(
        advisor,
        "_request_openai",
        lambda *_: response(
            text="검증된 화이트 케이스 변경안을 확인해 보세요.",
            grounding="catalog",
            intent="chat",
        ),
    )
    for request in ("케이스를 화이트로 바꿔 줘", "화이트 케이스로 바꿔 주세요"):
        assert advisor.advise(request, {}, [])["intent"] == "white_case"
    assert advisor.advise("케이스를 화이트로 바꾸지 마세요", {}, [])["intent"] == "chat"


def test_staging_is_limited_to_reviewed_profiles_for_the_named_game(offline):
    _, sources = advisor._retrieve("배틀필드 6는 어떤 권장 사양이 있나요?", {})
    reviewed = [s for s in sources if s["chunk_key"].startswith("BW20261119FIT:")]
    assert {s["chunk_key"] for s in reviewed} == {
        "BW20261119FIT:CHK-FIT-001",
        "BW20261119FIT:CHK-FIT-002",
        "BW20261119FIT:CHK-FIT-003",
    }
    assert all(s["url"].startswith("https://www.ea.com/") for s in reviewed)


@pytest.mark.parametrize(
    ("question", "awaiting", "stated", "intent", "amount"),
    [
        ("GPU에는 45만원", False, 450000, "gpu_budget", 450000),
        ("45만 원으로", True, 450000, "gpu_budget", 450000),
        ("450,000", True, 450000, "gpu_budget", 450000),
        ("전체 예산은 45만원", True, 450000, "chat", None),
        ("GPU를 바꾸고 싶어요. 총 예산은 80만원", False, 800000, "ask_gpu_budget", None),
        ("총 예산은 80만원이고 GPU엔 35만 원", False, 350000, "gpu_budget", 350000),
        ("GPU는 40만원까지", False, 800000, "ask_gpu_budget", None),
    ],
)
def test_gpu_intent_cannot_invent_money_or_spend_the_total_budget(
    question, awaiting, stated, intent, amount
):
    proposed = advisor._Reply(
        text="예산 확인",
        grounding="clarification",
        intent="gpu_budget",
        amount=stated,
        citations=[],
    )
    assert advisor._budget_intent(proposed, question, {"awaiting_gpu_budget": awaiting}) == (
        intent,
        amount,
    )


@pytest.mark.parametrize(
    "answer",
    [
        response(citations=["other"], grounding="documents"),
        response(grounding="documents"),
        {**response(), "status": "incomplete"},
        {
            **response(),
            "output": [{"type": "message", "role": "assistant", "content": [{"type": "refusal"}]}],
        },
    ],
)
def test_incomplete_refused_and_ungrounded_replies_fail(offline, monkeypatch, answer):
    monkeypatch.setattr(advisor, "_request_openai", lambda *_: answer)
    with pytest.raises(advisor.AdvisorError):
        advisor.advise("RAM은 무엇을 선택할까요?", {}, [])


def test_nonexistent_inventory_source_cannot_authorize_a_stock_claim(offline, monkeypatch):
    monkeypatch.setattr(
        advisor,
        "_request_openai",
        lambda *_: response(grounding="catalog", text="매장 재고는 5개입니다."),
    )
    with pytest.raises(advisor.AdvisorError, match="재고"):
        advisor.advise("오늘 매장 재고는 몇 개인가요?", {}, [])


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("내일 주문하면 언제 받을 수 있어요?", "배송"),
        ("추천 목록에 이 GPU의 교환 기간은 왜 없나요?", "교환"),
        ("이 제품 교환 되나요?", "교환"),
        ("제가 결제한 모니터는 환불 승인됐나요?", "환불"),
        ("그 매장에 이 제품 몇 개 남았어요?", "재고"),
    ],
)
@pytest.mark.parametrize("provider", ["local", "openai"])
def test_seller_questions_bypass_shortlist_model_and_quote(
    question, expected, provider, monkeypatch
):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", provider)
    monkeypatch.setattr(service.designer, "generate", lambda *_: pytest.fail("Unexpected model"))
    monkeypatch.setattr(service, "_read", lambda **_: pytest.fail("Unexpected quote"))
    if provider == "openai":
        monkeypatch.setenv("OPENAI_API_KEY", "fixture")
        monkeypatch.setattr(
            advisor,
            "_request_openai",
            lambda *_: response(
                text=f"{expected}은 판매처에서 확인할 수 있어요.",
                grounding="insufficient",
                intent="chat",
            ),
        )
    if provider == "local":
        with pytest.raises(advisor.AdvisorError, match="상담 모델"):
            service.chat(question, {"budget": 100_000}, {}, [])
        return
    result = service.chat(question, {"budget": 100_000}, {}, [])
    assert expected in result["text"] and "판매처" in result["text"]
    assert result["sources"] == [] and result["retrieval_mode"] == "none"


def test_literal_sku_lookup_includes_metadata_and_excludes_nearby_models(offline, monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
    mode, known = advisor._retrieve("nt750qgk-k51ag 자료 보여주세요", {})
    assert mode == "exact" and known[0]["chunk_key"] == "JINBONG:CHK-SAM-001"
    unknown = advisor._retrieve("NT750QGK-K51AG-Z99 문서", {"purpose": "배틀필드 6"})
    assert unknown == ("exact", [])


def test_short_answer_reaches_advisor_with_original_survey_and_question(offline, monkeypatch):
    survey = {
        "mode": "replacement",
        "budget": 1_000_000,
        "purposes": ["video"],
        "owned": {},
        "problems": ["heat"],
        "problemNote": "4년째 쓰는 컴퓨터",
        "_design": {"reasons": {"cooler": "발열"}},
    }
    history = [{"role": "assistant", "content": "전에 냉각 부품을 교체한 적이 있나요?"}]
    question = "교체한 적 없어요"

    def classifier(schema, instruction, data):
        assert data["survey"]["budget"] == survey["budget"] and data["history"] == history
        return schema(
            apply_recommended_build=False,
            category=None,
            requirement="",
            clarification="용도와 예산을 알려주세요.",
        )

    def provider(_key, request):
        data = json.loads(request["input"])
        assert data["current"]["survey"]["problems"] == ["heat"]
        assert "_design" not in data["current"]["survey"]
        assert data["history"] == [{"role": "assistant", "text": history[0]["content"]}]
        assert data["question"] == question
        return response(text="먼저 무거운 작업을 멈추고 본체를 식혀 주세요.", intent="chat")

    monkeypatch.setattr(service.designer, "generate", classifier)
    monkeypatch.setattr(advisor, "_request_openai", provider)
    assert "식혀" in service.chat(question, survey, {}, history)["text"]


@pytest.mark.parametrize("provider", ["openai", "local"])
def test_overheating_guidance_accepts_unknown_measurement(provider, monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", provider)
    monkeypatch.setattr(service.designer, "enabled", lambda: False)
    if provider == "openai":
        monkeypatch.setenv("OPENAI_API_KEY", "fixture")

        def generate(_key, request):
            data = json.loads(request["input"])
            assert "발열" in request["instructions"]
            text = "작업을 멈추고 식혀 주세요. 가벼운 작업에서도 뜨거운가요?"
            if data["history"]:
                assert data["question"] == "측정값은 없어요"
                text = "통풍구 주변을 비워 주세요."
            return response(text=text, grounding="clarification", intent="chat")

        monkeypatch.setattr(advisor, "_request_openai", generate)
    if provider == "local":
        with pytest.raises(advisor.AdvisorError, match="상담 모델"):
            service.chat("케이스 내부 전체가 발열이 엄청 나요", None, {}, [])
        return
    first = service.chat("케이스 내부 전체가 발열이 엄청 나요", None, {}, [])["text"]
    assert "식혀" in first and first.count("?") == 1
    history = [{"role": "assistant", "content": first}]
    next_reply = service.chat("측정값은 없어요", None, {}, history)["text"]
    assert "통풍구" in next_reply and "?" not in next_reply


@pytest.mark.parametrize(
    ("question", "needed"),
    [
        ("제가 구입한 노트북에 모니터 몇 개까지 연결할 수 있나요?", "출력 포트"),
        ("가장 조용한 완본체를 추천해 주세요.", "측정"),
    ],
)
def test_missing_evidence_reaches_model_as_a_clarification(question, needed, offline, monkeypatch):
    monkeypatch.setattr(service.designer, "enabled", lambda: False)

    def generate(_key, request):
        assert json.loads(request["input"])["question"] == question
        return response(
            text=f"{needed} 정보를 알 수 있을까요?", grounding="clarification", intent="chat"
        )

    monkeypatch.setattr(advisor, "_request_openai", generate)
    reply = service.chat(question, None, {}, [])
    assert needed in reply["text"] and reply["sources"] == []


@pytest.mark.parametrize(
    "question",
    [
        "제 컴퓨터에 연결한 WD19 도크는 모니터 몇 대까지 지원하나요?",
        "조용한 PC를 조립하고 싶은데 어떤 부품부터 고를까요?",
        "메인보드에 램 슬롯이 몇 개 남았나요?",
    ],
)
def test_supported_hardware_queries_stay_on_the_consultation_path(question):
    assert advisor.seller_topic(question) is None


@pytest.mark.parametrize(
    "question",
    ["노트북 메모리를 직접 교환하는 방법은?", "CPU 쿨러 팬을 교환하려는데 규격이 어떻게 되나요?"],
)
def test_hardware_replacement_is_not_a_store_exchange(question, offline, monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
    assert advisor.seller_topic(question) is None
    mode, sources = advisor._retrieve(question, {})
    assert mode == "keyword"
    assert all("판매처" not in source["title"] for source in sources)


def test_no_api_key_stops_before_attempting_a_call(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(advisor, "dotenv_values", lambda *_args, **_kwargs: {})
    with pytest.raises(advisor.AdvisorError, match="OPENAI_API_KEY"):
        advisor.advise("안녕하세요", {}, [])


def test_provider_error_only_exposes_status(monkeypatch):
    def reject(request, *, timeout):
        assert 0 < timeout <= 60
        assert request.unredirected_hdrs["Authorization"] == "Bearer test-token"
        raise HTTPError(request.full_url, 401, "mock secret details", {}, None)

    monkeypatch.setattr(advisor.llm, "urlopen", reject)
    with pytest.raises(advisor.AdvisorError, match="401") as exc:
        advisor._request_openai("test-token", {})
    assert "secret" not in str(exc.value) and "test-token" not in str(exc.value)
