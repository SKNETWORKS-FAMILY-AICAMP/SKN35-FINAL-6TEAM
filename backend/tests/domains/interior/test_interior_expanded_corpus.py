"""Verify expanded interior consultation cards and 3,322 IKEA catalog references."""

import json
from contextlib import nullcontext

import pytest

from app.domains.interior.consultation import __main__ as cli
from app.domains.interior.consultation.catalog_sources import (
    load_interior_catalog_points,
    search_catalog_references,
)
from app.domains.interior.consultation.retrieval import (
    DEFAULT_CARDS,
    DEFAULT_EXPANDED,
    DEFAULT_SUPPLEMENT,
    index_cards,
    open_retriever,
)
from app.domains.interior.consultation.service import consult
from app.rag.chunker import estimate_tokens
from tests.domains.interior.test_consultation import FixtureEmbedder


def test_expanded_interior_cards_integrity_and_token_limits():
    rows = [
        json.loads(line)
        for line in DEFAULT_EXPANDED.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    assert len(rows) == 15
    ids = [row["id"] for row in rows]
    assert len(set(ids)) == 15
    for row in rows:
        assert row["category"] == "침실 상담"
        assert row["topics"]
        assert all(src["url"].startswith("https://") for src in row["sources"])
        assert estimate_tokens(f"{row['title']}\n{row['text']}") <= 128


@pytest.mark.parametrize(
    ("question", "expected_card"),
    [
        ("통로가 좁은데 여닫이 옷장 대신 슬라이딩 도어 옷장이 나을까요?", "interior-13"),
        ("키 큰 서랍장 전도 방지 벽 고정을 꼭 해야 하나요?", "interior-15"),
        ("작은방에 벙커침대 아래 책상을 두려면 천장고는 뭘 확인하나요?", "interior-12"),
        ("외벽에 침대를 붙이면 결로가 생길 수 있나요?", "interior-20"),
        ("전월세 방이라 무타공 공간 분리 대안을 비교해 주세요.", "interior-21"),
        ("책상과 침대 배치할 때 콘센트 위치도 체크해야 하나요?", "interior-23"),
    ],
)
def test_expanded_topics_are_retrieved_and_cited_in_consultation(tmp_path, question, expected_card):
    index_path = tmp_path / "interior-expanded"
    count = index_cards(
        DEFAULT_CARDS,
        index_path,
        FixtureEmbedder(),
        additional_cards=(DEFAULT_SUPPLEMENT, DEFAULT_EXPANDED),
    )
    assert count == 27

    with open_retriever(index_path, tmp_path / "empty-cache") as retriever:
        reply = consult(question, retriever=retriever)
        assert reply.status != "out_of_scope"
        assert expected_card in {card.key for card in reply.sources}
        assert all(
            source["url"].startswith("https://")
            for card in reply.sources
            for source in card.sources
        )


def test_interior_catalog_sources_loads_3322_items_and_searches_sku_and_series():
    points = load_interior_catalog_points()
    assert len(points) == 3322
    assert len({p.id for p in points}) == 3322
    assert all(p.payload["verification_status"] == "catalog_reference" for p in points)
    assert all(p.payload["source_url"].startswith("https://www.ikea.com/gb/en/p/") for p in points)

    sku_hits = search_catalog_references("00104291", limit=1)
    assert sku_hits[0]["chunk_key"] == "INTCAT:IKEA:00104291"
    assert "LACK" in sku_hits[0]["chunk_text"]
    assert "참고가" in sku_hits[0]["chunk_text"]

    series_hits = search_catalog_references("BILLY bookcase", limit=3)
    assert series_hits
    assert all("BILLY" in hit["target"] for hit in series_hits)


def test_interior_cli_expanded_index_and_catalog_search(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "open_encoder", lambda *a, **kw: nullcontext((FixtureEmbedder(), {})))
    idx = tmp_path / "cli-expanded"
    assert cli.main(["index", "--expanded", "--index-path", str(idx)]) == 0
    assert "27건" in capsys.readouterr().out

    assert cli.main(["catalog-search", "00104291", "--limit", "1"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert len(hits) == 1 and hits[0]["chunk_key"] == "INTCAT:IKEA:00104291"
