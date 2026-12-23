"""Tests for multilingual embedding profiles, variable-dim Qdrant, and 2-stage reranking."""

import json
from contextlib import closing
from uuid import uuid5

import pytest
from qdrant_client import QdrantClient

from app.rag import __main__ as cli
from app.rag.embeddings import (
    DIMENSION,
    EMBEDDING_PROFILES,
    get_embedding_profile,
)
from app.rag.points import POINT_NAMESPACE, Point
from app.rag.qdrant_store import QdrantStore
from app.rag.reranker import (
    RERANKER_MODELS,
    CrossEncoderReranker,
    LexicalProximityReranker,
    create_reranker,
)


def test_embedding_profiles_prefix_formatting_and_env_resolution(monkeypatch):
    assert set(EMBEDDING_PROFILES) == {"minilm", "mpnet", "e5-large", "jina-v3"}

    e5 = get_embedding_profile("e5-large")
    assert e5.dimension == 1024 and e5.token_limit == 512
    assert e5.format_query("배송비 얼마예요?") == "query: 배송비 얼마예요?"
    assert e5.format_passage("기본 배송비는 무료입니다.") == "passage: 기본 배송비는 무료입니다."
    assert e5.model_schema()["dense_dimensions"] == 1024

    minilm = get_embedding_profile("minilm")
    assert minilm.dimension == DIMENSION == 384
    assert "dense_dimensions" not in minilm.model_schema()

    monkeypatch.setenv("BUILDWISE_EMBEDDING_PROFILE", "jina-v3")
    assert get_embedding_profile().token_limit == 8192

    with pytest.raises(ValueError, match="임베딩 프로파일"):
        get_embedding_profile("unknown-model")


def test_qdrant_store_supports_1024_dim_profiles_and_rejects_mismatched_dimensions():
    e5 = get_embedding_profile("e5-large")
    point = Point(
        uuid5(POINT_NAMESPACE, "e5-test:1"),
        {
            "chunk_key": "e5-test:1",
            "source_key": "e5-test",
            "chunk_text": "다국어 1024차원 임베딩 테스트 문서입니다.",
            "source_title": "테스트 문서",
            "source_url": "https://example.org/e5",
            "canonical_source_url": "https://example.org/e5",
            "publisher": "example.org",
            "document_type": "test",
            "target": "테스트",
            "brands": [],
            "categories": [],
            "topics": ["테스트"],
            "verification_status": "verified",
            "metadata": {},
            "links": {"parts": [], "compatibilities": []},
        },
        None,
    )
    vec_1024 = [1.0] + [0.0] * 1023
    vec_384 = [1.0] + [0.0] * 383

    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, collection="e5_collection", model_schema=e5.model_schema())
        assert store.dense_dimensions == 1024
        assert store.upsert([point], [vec_1024]) == 1

        hits = store.search("1024차원 임베딩", vec_1024, mode="hybrid", limit=1)
        assert [h.payload["chunk_key"] for h in hits] == ["e5-test:1"]

        with pytest.raises(ValueError, match="1024 dimensions"):
            store.search("테스트", vec_384, mode="vector", limit=1)

        # Opening the same 1024-dim collection with the legacy 384-dim schema fails cleanly.
        legacy = QdrantStore(client, collection="e5_collection")
        with pytest.raises(ValueError, match="Incompatible model"):
            legacy.search("테스트", vec_384, mode="vector", limit=1)


def test_lexical_proximity_reranker_promotes_exact_code_and_phrase_coverage():
    reranker = LexicalProximityReranker()
    candidates = [
        {
            "chunk_key": "generic",
            "target": "메모리 일반 안내",
            "source_title": "메모리 가이드",
            "topics": ["메모리"],
            "chunk_text": "DDR5 메모리는 데스크톱과 노트북 규격이 다릅니다.",
        },
        {
            "chunk_key": "exact-match",
            "target": "Crucial CB16GS4800",
            "source_title": "Crucial DDR5 SO-DIMM 규격",
            "topics": ["노트북 메모리"],
            "chunk_text": "CB16GS4800은 노트북용 262핀 DDR5-4800 16GB SO-DIMM 메모리입니다.",
        },
    ]
    ranked = reranker.rerank("CB16GS4800 노트북 메모리 규격이 어떻게 되나요?", candidates, limit=2)
    assert [row["chunk_key"] for row in ranked] == ["exact-match", "generic"]


def test_reranker_factory_and_cross_encoder_wrapper(monkeypatch):
    assert create_reranker("off") is None
    assert isinstance(create_reranker("lexical"), LexicalProximityReranker)
    # In Python 3.14 without onnxruntime, auto falls back gracefully to lexical reranker.
    auto = create_reranker("auto")
    assert auto is not None

    with pytest.raises(ValueError, match="리랭커 모드"):
        create_reranker("invalid-mode")

    # Exercise CrossEncoderReranker ordering via stubbed FastEmbed model.
    class StubCrossEncoder:
        def rerank(self, query, documents):
            return [0.95 if "정답" in doc else 0.12 for doc in documents]

    ce = CrossEncoderReranker.__new__(CrossEncoderReranker)
    ce.name = f"cross-encoder:{RERANKER_MODELS['bge-m3-int8']}"
    ce.model_name = RERANKER_MODELS["bge-m3-int8"]
    ce._model = StubCrossEncoder()

    reordered = ce.rerank(
        "질문",
        [
            {"chunk_key": "a", "chunk_text": "오답 문단"},
            {"chunk_key": "b", "chunk_text": "정답 문단"},
        ],
        limit=1,
    )
    assert [row["chunk_key"] for row in reordered] == ["b"]


def test_rag_cli_search_supports_lexical_reranker(capsys):
    exit_code = cli.main(
        ["search", "CB16GS4800 노트북 메모리", "--rerank", "lexical", "--limit", "1"]
    )
    assert exit_code == 0
    response = json.loads(capsys.readouterr().out)
    assert response["reranker"] == "lexical-proximity"
    assert response["results"][0]["chunk_key"] == "BW20261119:CHK-HW19-014"
