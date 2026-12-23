"""Tests for structure-aware chunking, multi-format ingestion, and scoped filtering."""

import json
from contextlib import closing
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from app.rag import __main__ as cli
from app.rag.chunker import ChunkConfig, chunk_document, estimate_tokens
from app.rag.embeddings import DIMENSION
from app.rag.ingestion import (
    SourceDocument,
    document_to_points,
    ingest_documents,
    load_documents,
    read_points_jsonl,
)
from app.rag.qdrant_store import QdrantStore
from app.rag.search import search


def test_chunk_document_preserves_markdown_headings_and_stays_within_budget():
    markdown = """# 판매 정책 가이드

## 배송 안내
기본 배송비는 5만 원 이상 무료이며 5만 원 미만은 3,000원입니다. 제주 및 도서 산간 지역은 4,000원이 추가됩니다.
평일 오후 2시 이전 결제 완료 시 당일 출고됩니다. 택배사 사정에 따라 영업일 기준 1~2일 소요됩니다.

### 당일 출고 예외
조립 PC는 조립 및 번인 테스트 일정 때문에 결제 후 영업일 기준 2~3일 내 출고됩니다.
예약 판매 부품이 포함된 주문은 입고일 이후 순차 출고됩니다.

## 반품 안내
단순 변심 반품은 수령 후 7일 이내 미개봉 상태에서만 가능합니다. 초기 불량은 14일 이내 무상 교환됩니다.
"""
    cfg = ChunkConfig(max_tokens=70, overlap_tokens=15)
    chunks = chunk_document(markdown, config=cfg)

    assert len(chunks) >= 3
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert any("배송 안내" in c.section for c in chunks)
    assert any("배송 안내 > 당일 출고 예외" in c.section for c in chunks)
    assert any("반품 안내" in c.section for c in chunks)
    assert all(c.token_estimate <= cfg.max_tokens for c in chunks)
    assert all(len(c.content_hash) == 64 for c in chunks)


def test_chunk_document_accepts_custom_token_counter_and_validates_config():
    text = " ".join(f"word{i}" for i in range(45))
    chunks = chunk_document(
        text,
        title="테스트 문서",
        config=ChunkConfig(max_tokens=16, overlap_tokens=3, prepend_heading=False),
        token_counter=lambda s: len(s.split()),
    )
    assert len(chunks) >= 3
    assert all(len(c.text.split()) <= 16 for c in chunks)
    # Overlap carries trailing words into the next chunk.
    first_tail = set(chunks[0].text.split()[-3:])
    second_head = set(chunks[1].text.split()[:3])
    assert first_tail & second_head

    with pytest.raises(ValueError, match="max_tokens"):
        ChunkConfig(max_tokens=8)
    with pytest.raises(ValueError, match="overlap_tokens"):
        ChunkConfig(max_tokens=32, overlap_tokens=32)


def test_load_and_ingest_multi_format_directory_with_jsonl_roundtrip(tmp_path: Path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "guide.md").write_text(
        "---\n"
        "doc_id: guide-01\n"
        "title: 테스트 설치 가이드\n"
        "source_url: https://docs.example/install\n"
        "topics: 설치, 점검\n"
        "---\n\n"
        "## 기본 설치\n전원을 끄고 부품을 장착한 뒤 케이블 체결 상태를 확인합니다.\n",
        encoding="utf-8",
    )
    (docs_dir / "faq.json").write_text(
        json.dumps(
            {
                "id": "faq-01",
                "title": "자주 묻는 질문",
                "text": "보증 기간은 출고일 기준 1년입니다.",
                "url": "https://docs.example/faq",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (docs_dir / "notes.txt").write_text(
        "택배 수거 점검은 고객센터 접수 후 영업일 2일 이내 방문합니다.",
        encoding="utf-8",
    )
    (docs_dir / "rows.jsonl").write_text(
        json.dumps(
            {
                "id": "row-01",
                "title": "행 문서",
                "text": "메모리 슬롯은 A2와 B2를 우선 장착합니다.",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = load_documents(docs_dir, defaults={"domain": "hardware", "company_id": 77})
    assert {d.doc_id for d in loaded} == {"guide-01", "faq-01", "notes", "row-01"}
    assert all(d.company_id == 77 and d.domain == "hardware" for d in loaded)

    out_jsonl = tmp_path / "out" / "chunks.jsonl"
    result = ingest_documents(loaded, output_jsonl=out_jsonl)
    assert result.report["documents"] == 4
    assert result.report["chunks"] == result.report["written_jsonl_rows"] >= 4
    assert result.report["over_budget_count"] == 0

    reloaded = read_points_jsonl(out_jsonl)
    assert [p.id for p in reloaded] == [p.id for p in result.points]
    assert [p.payload["chunk_key"] for p in reloaded] == [
        p.payload["chunk_key"] for p in result.points
    ]


def test_scoped_filters_work_in_both_keyword_search_and_qdrant():
    doc_a = SourceDocument(
        doc_id="a-ship",
        title="판매사 A 배송 정책 (시험용)",
        text="판매사 A의 기본 배송비는 무료입니다.",
        domain="hardware",
        company_id=101,
        visibility="public",
    )
    doc_a_priv = SourceDocument(
        doc_id="a-priv",
        title="판매사 A 내부 배송 지침 (시험용)",
        text="판매사 A 내부 배송비 예외 승인 코드는 INTERNAL-99입니다.",
        domain="hardware",
        company_id=101,
        visibility="private",
    )
    doc_b = SourceDocument(
        doc_id="b-ship",
        title="판매사 B 배송 정책 (시험용)",
        text="판매사 B의 기본 배송비는 5,000원입니다.",
        domain="hardware",
        company_id=202,
        visibility="public",
    )
    points = [
        *document_to_points(doc_a),
        *document_to_points(doc_a_priv),
        *document_to_points(doc_b),
    ]

    # Offline keyword search enforces company_id + visibility
    hits = search(
        points,
        "배송비",
        filters={"company_id": 101, "domain": "hardware", "visibility": "public"},
        limit=5,
    )
    assert [h.point.payload["doc_id"] for h in hits] == ["a-ship"]

    # Qdrant hybrid search enforces the same filters identically
    class StubEmbedder:
        def embed_documents(self, texts):
            for idx, _ in enumerate(texts):
                vec = [0.0] * DIMENSION
                vec[idx % DIMENSION] = 1.0
                yield tuple(vec)

        def embed_query(self, _text):
            vec = [0.0] * DIMENSION
            vec[0] = 1.0
            return tuple(vec)

    stub = StubEmbedder()
    with closing(QdrantClient(":memory:")) as client:
        store = QdrantStore(client, collection="scoped_ingest_test")
        res = ingest_documents([doc_a, doc_a_priv, doc_b], store=store, embedder=stub)
        assert res.report["collection_points"] == 3
        q_hits = store.search(
            "배송비",
            stub.embed_query("배송비"),
            mode="hybrid",
            filters={"company_id": 101, "domain": "hardware", "visibility": "public"},
            limit=5,
        )
        assert [h.payload["doc_id"] for h in q_hits] == ["a-ship"]


def test_rag_cli_ingest_command_writes_normalized_jsonl(tmp_path: Path, capsys):
    src = tmp_path / "policy.md"
    src.write_text(
        "# 보증 안내\n무상 보증 기간은 1년이며 방문 점검을 지원합니다.\n", encoding="utf-8"
    )
    out = tmp_path / "ingested.jsonl"

    exit_code = cli.main(
        [
            "ingest",
            str(src),
            "--output",
            str(out),
            "--domain",
            "hardware",
            "--company-id",
            "55",
            "--visibility",
            "public",
        ]
    )
    assert exit_code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["documents"] == 1
    assert report["chunks"] >= 1
    assert out.is_file()
    restored = read_points_jsonl(out)
    assert restored[0].payload["company_id"] == 55
    assert restored[0].payload["domain"] == "hardware"
    assert estimate_tokens(restored[0].payload["chunk_text"]) <= 110
