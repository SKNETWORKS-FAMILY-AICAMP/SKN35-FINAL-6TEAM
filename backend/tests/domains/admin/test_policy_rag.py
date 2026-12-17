"""Verify company-scoped PolicyRAGIndex chunking, visibility guards, and versioning."""

from contextlib import closing
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from app.admin.policy_rag import PolicyEntry, PolicyRAGIndex
from app.core.config import REPO_ROOT
from app.rag.chunker import ChunkConfig
from app.rag.embeddings import DIMENSION
from app.rag.qdrant_store import QdrantStore

FIXTURES = REPO_ROOT / "data" / "fixtures" / "company_policies"


def test_policy_rag_chunks_markdown_and_enforces_visibility_permissions():
    index = PolicyRAGIndex(chunk_config=ChunkConfig(max_tokens=75, overlap_tokens=15))
    pub_report = index.ingest_path(
        FIXTURES / "seller_a_full_policy.md", company_id=101, domain="hardware"
    )
    priv_report = index.ingest_path(
        FIXTURES / "seller_a_internal_ops.md", company_id=101, domain="hardware"
    )
    assert pub_report[0]["chunks"] >= 4
    assert pub_report[0]["visibility"] == "public"
    assert priv_report[0]["visibility"] == "private"

    # Customer can search any topic (e.g. A/S, warranty, shipping) in public policy.
    warranty_hits = index.search(
        "무상 A/S 보증 기간은 어떻게 되나요?", company_id=101, domain="hardware"
    )
    assert warranty_hits
    assert any("1년" in h.text for h in warranty_hits)
    assert all(h.visibility == "public" and h.company_id == 101 for h in warranty_hits)
    assert "v1" in warranty_hits[0].format_source(1)

    # Customer NEVER receives private internal escalation docs.
    customer_internal = index.search("팀장 승인 코드 예외 환불", company_id=101, domain="hardware")
    assert all(h.visibility == "public" for h in customer_internal)
    assert not any("팀장 승인 코드" in h.text for h in customer_internal)

    # Customer explicitly requesting private docs is rejected.
    with pytest.raises(PermissionError, match="비공개"):
        index.search(
            "팀장 승인 코드",
            company_id=101,
            domain="hardware",
            role="customer",
            include_private=True,
        )

    # Admin with include_private=True can retrieve internal policy with clear visibility tag.
    admin_hits = index.search(
        "팀장 승인 코드 예외 환불",
        company_id=101,
        domain="hardware",
        role="admin",
        include_private=True,
    )
    assert admin_hits
    assert any(h.visibility == "private" and "팀장 승인 코드" in h.text for h in admin_hits)


def test_policy_rag_isolates_companies_and_domains_strictly():
    index = PolicyRAGIndex()
    index.upsert_policy(
        PolicyEntry(
            doc_id="shipping",
            company_id=101,
            domain="hardware",
            title="판매사 A 배송 정책 (시험용)",
            text="판매사 A의 기본 배송비는 무료이며 제주 추가비는 4,000원입니다.",
            version=1,
            source_url="https://seller-a.example/shipping",
        )
    )
    index.upsert_policy(
        PolicyEntry(
            doc_id="shipping",
            company_id=202,
            domain="hardware",
            title="판매사 B 배송 정책 (시험용)",
            text="판매사 B의 기본 배송비는 5,000원입니다.",
            version=1,
            source_url="https://seller-b.example/shipping",
        )
    )
    index.upsert_policy(
        PolicyEntry(
            doc_id="shipping",
            company_id=101,
            domain="interior",
            title="인테리어 C 배송 정책 (시험용)",
            text="인테리어 C의 화물 배송비는 9,000원입니다.",
            version=1,
            source_url="https://interior-c.example/shipping",
        )
    )

    hw_a = index.search("기본 배송비", company_id=101, domain="hardware")
    hw_b = index.search("기본 배송비", company_id=202, domain="hardware")
    int_a = index.search("기본 배송비", company_id=101, domain="interior")
    other = index.search("기본 배송비", company_id=999, domain="hardware")

    assert [h.title for h in hw_a] == ["판매사 A 배송 정책 (시험용)"]
    assert [h.title for h in hw_b] == ["판매사 B 배송 정책 (시험용)"]
    assert [h.title for h in int_a] == ["인테리어 C 배송 정책 (시험용)"]
    assert other == []
    assert all(h.company_id == 101 and h.domain == "interior" for h in int_a)
    assert not index.search("기본 배송비", company_id=202, domain="interior")
    for domain, product in [("hardware", "PC"), ("interior", "가구")]:
        index.upsert_policy(
            PolicyEntry(
                doc_id="returns",
                company_id=101,
                domain=domain,
                title=f"{product} 반품",
                text=f"{product} 반품 기간은 7일입니다. 초기 불량은 예외로 교환합니다.",
                version=1,
                source_url=f"https://example.test/{domain}/returns",
            )
        )
    hits = index.search("가구 반품 초기 불량", company_id=101, domain="interior")
    assert any("초기 불량은 예외" in h.text for h in hits)
    assert all(h.domain == "interior" and "PC 반품" not in h.text for h in hits)

    with pytest.raises(ValueError, match="company_id"):
        index.search("배송비", company_id=0, domain="hardware")
    with pytest.raises(ValueError, match="company_id"):
        index.search("배송비", company_id=True, domain="hardware")  # type: ignore[arg-type]


def test_policy_rag_version_updates_supersede_old_chunks_and_roundtrip_jsonl(tmp_path: Path):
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
        store = QdrantStore(client, collection="policy_version_test")
        index = PolicyRAGIndex(store=store, embedder=stub)

        v1 = PolicyEntry(
            doc_id="return-policy",
            company_id=101,
            domain="hardware",
            title="반품 정책 (시험용)",
            text="단순 변심 반품 배송비는 왕복 6,000원입니다.",
            version=1,
        )
        assert index.upsert_policy(v1)["status"] == "indexed"
        # Exact replay is idempotent.
        assert index.upsert_policy(v1)["status"] == "unchanged"
        # Mutating content at same version is rejected.
        with pytest.raises(ValueError, match="같은 버전"):
            index.upsert_policy(v1.model_copy(update={"text": "왕복 8,000원입니다."}))

        v2 = v1.model_copy(
            update={"version": 2, "text": "단순 변심 반품 배송비는 왕복 4,000원입니다."}
        )
        assert index.upsert_policy(v2)["status"] == "updated"

        # Downgrade is rejected.
        with pytest.raises(ValueError, match="더 높은 버전"):
            index.upsert_policy(v1)

        hits = index.search("반품 배송비", company_id=101, domain="hardware", limit=5)
        assert len(hits) == 1
        assert hits[0].version == 2
        assert "4,000원" in hits[0].text
        assert client.count("policy_version_test", exact=True).count == 1

        archive = tmp_path / "policies.jsonl"
        assert index.save_jsonl(archive) == 1

    restored = PolicyRAGIndex()
    assert restored.load_jsonl(archive) == 1
    re_hits = restored.search("반품 배송비", company_id=101, domain="hardware")
    assert len(re_hits) == 1 and re_hits[0].version == 2
