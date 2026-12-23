"""Exercise the live-call boundary without any credentials or external requests."""

import json
from contextlib import contextmanager
from threading import Event
from unittest.mock import Mock
from urllib.error import HTTPError
from uuid import uuid5

import pytest

from app.domains.hardware.pc_consultation import advisor, complete, intent, quote_answers, service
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
        "model": f"{advisor.MODEL}-test",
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


def test_optional_intent_only_supplements_search_or_asks_a_question(offline, monkeypatch):
    conn = Mock()
    monkeypatch.setattr(intent, "HTTPConnection", conn)
    monkeypatch.setenv("BUILDWISE_PC_INTENT", "off")
    assert intent.predict("배그용 추천", []) is None
    conn.assert_not_called()
    monkeypatch.setenv("BUILDWISE_PC_INTENT", "local-qlora")
    remote = conn.return_value.getresponse.return_value
    remote.status = 200
    hint = dict(intent="recommend", ask=None, query="배틀그라운드 QHD")
    remote.read.return_value = json.dumps(dict(text=json.dumps(hint))).encode()
    queries = []
    monkeypatch.setattr(advisor, "_retrieve", lambda q, ctx: (queries.append(q) or "keyword", []))
    generate = Mock(return_value=response(intent="chat"))
    monkeypatch.setattr(advisor, "_request_openai", generate)
    question = "배그용 추천해 줄래?"
    history = [
        {"role": "user", "text": "QHD 게임"},
        {"role": "assistant", "content": "어떤 게임인가요?"},
    ]
    advisor.advise(question, {}, history)
    conn.assert_called_once_with("127.0.0.1", 18762, timeout=10)
    method, path, data, _ = conn.return_value.request.call_args.args
    assert (method, path) == ("POST", "/generate")
    assert json.loads(data) == {"turns": ["QHD 게임", "어떤 게임인가요?", question]}
    assert queries == [question, f"QHD 게임 {hint['query']} {question}"]
    clarify = dict(intent="unclear", ask="reference", query="")
    remote.read.return_value = json.dumps(dict(text=json.dumps(clarify))).encode()
    result = advisor.advise("그건 어때요?", {}, [])
    assert result["text"] == intent.QUESTIONS["reference"]
    assert result["intent"] == "chat" and result["amount"] is None
    generate.assert_called_once()


def test_invalid_or_missing_local_model_keeps_original_search(offline, monkeypatch):
    monkeypatch.setenv("BUILDWISE_PC_INTENT", "local-qlora")
    conn = Mock()
    monkeypatch.setattr(intent, "HTTPConnection", conn)
    remote = conn.return_value.getresponse.return_value
    remote.status = 200
    unsafe = dict(intent="accept", ask=None, query="금액 변경", budget_krw=1)
    remote.read.side_effect = [
        TimeoutError(),
        b"{",
        b"x" * 8193,
        json.dumps(dict(text=json.dumps(unsafe))).encode(),
    ]
    queries = []
    monkeypatch.setattr(advisor, "_retrieve", lambda q, ctx: (queries.append(q) or "keyword", []))
    monkeypatch.setattr(advisor, "_request_openai", lambda *args: response(intent="chat"))
    for _ in range(4):
        assert advisor.advise("게임 추천", {}, [])["intent"] == "chat"
    assert queries == ["게임 추천"] * 4
    assert conn.return_value.close.call_count == 4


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
    with monkeypatch.context() as cold:
        cold.setattr(advisor, "_index", lambda: (advisor._load_production_points(), None, None))
        mode, sources = advisor._retrieve("CB16GS4800 노트북용 메모리", {})
        assert mode == "keyword" and sources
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
    monkeypatch.setattr(advisor, "MODEL", "gpt-5-mini")
    key = "BW20261119:CHK-HW19-014"

    def provider(token, request):
        assert token == "fixture-key-not-a-credential"
        assert request["model"] == "gpt-5-mini"
        assert request["text"]["format"]["strict"] and not request["store"]
        assert token not in json.dumps(request)
        data = json.loads(request["input"])
        assert key in [s["chunk_key"] for s in data["evidence"]]
        passage = next(s for s in data["evidence"] if s["chunk_key"] == key)
        assert "CB16GS4800은 노트북용 262핀 SO-DIMM" in passage["text"]
        assert data["question"] == "CB16GU4800과 CB16GS4800 중 노트북에 쓸 모델이 뭔가요?"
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
    assert result["text"] == "CB16GS4800은 노트북용 262핀 SO-DIMM입니다."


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


@pytest.mark.parametrize("suffix", ["", " 메모리와 저장 슬롯이 궁금해요"])
def test_product_scope_uses_metadata_and_rejects_unknown_variants(offline, suffix):
    _, sources = advisor._retrieve("ｎｔ750qgk-k51ag" + suffix, {})
    assert [s["chunk_key"] for s in sources] == ["JINBONG:CHK-SAM-001"]
    assert "NT750QGK-K51AG" in sources[0]["title"]
    for code in ("NT750QGK-K51AG-Z99", "M425R1GB4BB0-CWZ", "CB16GU4899"):
        assert advisor._retrieve(code + suffix, {}) == ("exact", [])


def test_product_questions_use_latest_user_code_and_keep_original_prompt(offline, monkeypatch):
    history = [
        {"role": "user", "content": "RZ09-0581x 사양 알려줘요."},
        {"role": "assistant", "content": "온보드 메모리입니다."},
    ]
    expected = "JINBONG:CHK-RAZER-003"

    def provider(_, request):
        data = json.loads(request["input"])
        assert data["question"] == question
        assert [r["chunk_key"] for r in data["evidence"]] == [expected]
        return response(
            text="슬롯형입니다.", intent="chat", grounding="documents", citations=[expected]
        )

    monkeypatch.setattr(advisor, "_request_openai", provider)
    for question in (
        "RZ09-0508x로 정정합니다. 램은요?",
        "그 모델의 최대 용량은요?",
        "저장장치 규격은요?",
    ):
        result = advisor.advise(question, {}, history)
        assert result["sources"][0]["chunk_key"] == expected
        history.extend(
            [
                {"role": "user", "content": question},
                {"role": "assistant", "content": "RZ09-0581x와 비교해 볼까요?"},
            ]
        )


def test_product_scope_keeps_slot_attribute_and_comparisons(offline):
    _, overview = advisor._retrieve("MAG B550 TOMAHAWK 자료", {})
    assert all("MAX WIFI" not in s["title"] for s in overview)
    _, shared = advisor._retrieve("MAG B550 TOMAHAWK의 M.2_2와 PCI_E2, PCI_E3을 동시에 쓰면?", {})
    assert any(s["chunk_key"] == "BW20261119:CHK-HW19-007" for s in shared)
    _, compared = advisor._retrieve("CB16GU4800과 CB16GS4800 핀 수 비교", {})
    assert any(s["chunk_key"] == "BW20261119:CHK-HW19-014" for s in compared)
    _, support = advisor._retrieve("AD5S560032G의 해당 노트북 메모리 슬롯과 XMP 지원은?", {})
    assert {"JINBONG:CHK-FW16-001", "JINBONG:CHK-FW16-002"} <= {s["chunk_key"] for s in support}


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


def test_response_model_must_match_configured_model(offline, monkeypatch):
    monkeypatch.setattr(advisor, "MODEL", "gpt-5.4-nano")
    answer = response(text="테스트 답변", intent="chat")
    monkeypatch.setattr(advisor, "_request_openai", lambda *_: answer)
    assert advisor.advise("안녕하세요", {}, [])["model"] == "gpt-5.4-nano-test"
    answer["model"] = "gpt-5-mini"
    with pytest.raises(advisor.AdvisorError):
        advisor.advise("안녕하세요", {}, [])


def test_hypothetical_cannot_apply_parts_or_overwrite_user_budget(offline, monkeypatch):
    def unexpected(*args):
        pytest.fail("가정 질문에서 부품을 변경하려 했습니다.")

    monkeypatch.setattr(service.designer, "generate", unexpected)
    monkeypatch.setattr(
        advisor,
        "_request_openai",
        lambda *_: response(text="가정 금액입니다.", intent="gpu_budget", amount=650000),
    )
    history = [
        {"role": "user", "content": "총예산 150만원, GPU 50만 원, CPU 25만원으로 확정"},
        {"role": "assistant", "content": "GPU 90만 원으로 확정했습니다."},
        {"role": "user", "content": "GPU 80만 원으로 바꾸지 마세요."},
    ]
    question = "GPU 예산을 65만원으로 바꾸면 얼마가 남나요?"
    answer = service.chat(question, None, {}, history)
    assert answer["intent"] == "chat" and answer["amount"] is None and "_preferences" not in answer
    assert quote_answers.budget_plan(question, history, None) == {
        "confirmed_gpu_krw": 500000,
        "hypothetical_gpu_krw": 650000,
        "total_krw": 1500000,
        "other_parts_krw": 850000,
    }
    assert quote_answers.gpu_amounts("GPU 50만 원, CPU 25만 원", False) == {500000}
    assert not quote_answers.gpu_amounts("GPU -50만원", False)
    assert (
        quote_answers.budget_plan("그럼 65만원으로 하면?", history, None)["hypothetical_gpu_krw"]
        == 650000
    )
    assert not quote_answers.hypothetical("그래픽카드를 그대로 쓰면서 CPU를 바꿀 수 있나요?")


@pytest.mark.parametrize(
    "unsupported",
    [
        "라이젠 1000~5000은 다 지원합니다.",
        "Ryzen 7 5800X3D도 가능합니다.",
        "AM5로 바로 교체 가능합니다.",
        "모든 라이젠이 호환됩니다.",
    ],
)
def test_corrected_board_cannot_inherit_unsupported_cpu_details(offline, monkeypatch, unsupported):
    key = "PCREF:PLATFORM:AM4"

    def provider(_, request):
        evidence = json.loads(request["input"])["evidence"]
        assert [s["chunk_key"] for s in evidence] == [key]
        return response(text=unsupported, intent="chat", grounding="documents", citations=[key])

    monkeypatch.setattr(advisor, "_request_openai", provider)
    history = [{"role": "user", "content": "MSI MAG B650 TOMAHAWK WIFI를 써요."}]
    result = advisor.advise(
        "잘못 봤어요. MSI MAG B550 TOMAHAWK입니다. 어떤 CPU가 맞나요?", {}, history
    )
    assert (
        unsupported not in result["text"] and "AM4" in result["text"] and "BIOS" in result["text"]
    )
    assert result["sources"] == [document(key)]
    assert advisor._cpu_reference("MAG B550 TOMAHAWK MAX WIFI의 CPU는요?", [], {}) is None
    assert not advisor._unsupported_cpu_detail(
        "라이젠 7000·8000·9000 시리즈", document("PCREF:PLATFORM:AM5")
    )


@pytest.mark.parametrize(
    ("status", "label"),
    [
        ("FAIL", "호환 불가"),
        ("CONDITIONAL", "조건부 지원"),
        ("UNKNOWN", "확인 필요"),
    ],
)
def test_selected_cpu_follows_server_compatibility_result(status, label):
    checks = [{"check_type": "CPU_SUPPORT", "result": status, "reason": "테스트 확인 근거"}]
    selected = {"cpu": {}, "motherboard": {}}
    result = service._compatibility_answer("선택한 CPU와 보드가 호환되나요?", checks, selected)
    assert label in result["text"] and "테스트 확인 근거" in result["text"]
    assert (
        service._compatibility_answer("CPU를 바꾸면 보드와 호환되나요?", checks, selected) is None
    )


def test_preview_does_not_turn_a_budget_into_a_purchase_or_final_total():
    survey = {"_preview": True, "budget": 1_200_000, "mode": "new", "purposes": ["gaming"]}
    history = [{"role": "user", "content": "GPU 예산 40만원으로 확정"}]

    def ask(question):
        return service.chat(question, survey, {}, history)["text"]

    assert "1,200,000" in ask("모니터는 따로 사요. 설문 기준 본체 예산은 얼마인가요?")
    assert "정해지지" in ask("아직 SSD는 안 골랐어요. 실제 견적 총액도 120만원인가요?")
    result = ask("실제 구매한 금액이 40만원인가요?")
    assert "400,000" in result and "결제가 진행되지" in result
    assert quote_answers.survey_answer("GPU 예산을 바꾸면 얼마나 남나요?", 1200000, []) is None


def test_intel_cpu_question_gets_an_explicit_board_verdict(offline, monkeypatch):
    key = "PCREF:PLATFORM:AM5"
    monkeypatch.setattr(
        advisor,
        "_request_openai",
        lambda *_: response(
            text="BIOS를 확인하세요.", intent="chat", grounding="documents", citations=[key]
        ),
    )
    history = [{"role": "user", "content": "보드는 MSI MAG B650 TOMAHAWK WIFI예요."}]
    result = advisor.advise("그대로 인텔 CPU 되나요?", {}, history)
    assert "인텔 CPU를 장착할 수 없습니다" in result["text"] and "AM5" in result["text"]
    assert result["sources"] == [document(key)]
    assert (
        "장착할 수 없습니다" not in advisor.advise("인텔 CPU 말고 라이젠은요?", {}, history)["text"]
    )


@pytest.mark.parametrize(
    "text", ["예산(confirmed_gpu_krw)은 50만 원입니다.", "quote_progress를 확인하세요."]
)
def test_internal_field_is_not_displayed(offline, monkeypatch, text):
    replies = iter([response(text=text), response(text="설문 예산입니다.", intent="chat")])
    monkeypatch.setattr(advisor, "_request_openai", lambda *_: next(replies))
    assert advisor.advise("예산은요?", {}, [])["text"] == "설문 예산입니다."
    with pytest.raises(advisor.AdvisorError):
        advisor._parse_reply(response(text=text), [])


def test_validation_list_does_not_prove_capacity_or_speed():
    source = {"chunk_key": "test", "text": "Full Validation 검증 목록에 AD5S560032G 포함"}
    reply = response(
        text="DDR5-5600 32GB입니다.", intent="chat", grounding="documents", citations=["test"]
    )
    with pytest.raises(advisor.AdvisorError):
        advisor._parse_reply(reply, [source])
    source["text"] += " (DDR5 5600 32 GB)"
    assert advisor._parse_reply(reply, [source])[1] == [source]


def test_single_document_limits_use_the_selected_product_only():
    memory = {"title": "테스트 메모리", "text": "Full Validation 목록에 각 품번이 포함된다."}
    slots = {"text": "총 저장장치 슬롯 3개"}
    assert "총 3개" in advisor._document_guidance("빈 슬롯은 몇 개인가요?", [slots])
    assert advisor._document_guidance("램 슬롯이 비어 있나요?", [slots]) is None
    ssd = {"text": "양면 M.2 2280 NVMe SSD를 최대 2TB까지 지원한다."}
    port = {"text": "M.2 사용 시 SATA3와 SATA4을 사용할 수 없다."}
    assert "조합" in advisor._document_guidance("혼용도 검증했나요?", [memory])
    assert "2TB" in advisor._document_guidance("양면 SSD 지원하나요?", [ssd])
    assert "옮겨" in advisor._document_guidance("SATA3에 연결했어요. 어떻게 하죠?", [port])
    assert advisor._document_guidance("SATA2에 연결했어요. 어떻게 하죠?", [port]) is None
    assert advisor._document_guidance("양면 SSD 지원하나요?", [ssd, memory]) is None


def test_answered_survey_mode_is_not_requested_again():
    answer = "나머지 부품의 예산은 85만 원입니다."
    text = (
        answer
        + " 다음으로는 새로 조립인지 기존 PC 교체인지 확인해야 해요. 새로 조립인가요, 기존 PC인가요?"
    )
    context = {"survey": {"mode": "new"}}
    assert advisor._omit_answered_mode(text, context) == answer
    repeated = answer + "\n새로 조립하는 건가요, 아니면 기존 PC를 교체하는 건가요?"
    assert advisor._omit_answered_mode(repeated, context) == answer
    assert advisor._omit_answered_mode(text, {}) == text
    follow_up = answer + " 기존에 쓰시던 모니터의 해상도는 얼마인가요?"
    assert advisor._omit_answered_mode(follow_up, context) == follow_up


def test_no_api_key_stops_before_attempting_a_call(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(advisor.llm, "dotenv_values", lambda *_args, **_kwargs: {})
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
