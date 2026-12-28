"""Exercise the consultation CLI's corpus selection and index compatibility."""

import json
from contextlib import closing, nullcontext

import pytest
from qdrant_client import QdrantClient

from app.api import interior_consult as api
from app.domains.interior.consultation import __main__ as cli
from app.domains.interior.consultation import retrieval
from app.domains.interior.consultation.retrieval import COLLECTION, DEFAULT_CARDS, open_retriever
from app.rag.qdrant_store import QdrantStore
from tests.domains.interior.test_consultation import FixtureEmbedder


def test_production_index_fingerprint_tracks_cards_and_model(tmp_path, monkeypatch):
    cards = tmp_path / "cards.jsonl"
    supplement = tmp_path / "supplement.jsonl"
    cards.write_text("운영 카드", encoding="utf-8")
    supplement.write_text("보조 카드", encoding="utf-8")
    monkeypatch.setattr(retrieval, "DEFAULT_CARDS", cards)
    monkeypatch.setattr(retrieval, "DEFAULT_SUPPLEMENT", supplement)
    expanded = tmp_path / "expanded.jsonl"
    expanded.write_text("확장 상담", encoding="utf-8")
    monkeypatch.setattr(retrieval, "DEFAULT_EXPANDED", expanded)
    original = retrieval.index_fingerprint()
    assert retrieval.index_fingerprint() == original

    supplement.write_text("변경한 보조 카드", encoding="utf-8")
    updated = retrieval.index_fingerprint()
    assert updated != original
    expanded.write_text("변경된 확장 상담", encoding="utf-8")
    assert retrieval.index_fingerprint() != updated
    updated = retrieval.index_fingerprint()
    schema = retrieval.bge.model_schema()
    monkeypatch.setattr(
        retrieval.bge, "model_schema", lambda *_: {**schema, "checkpoint_sha256": "updated"}
    )
    assert retrieval.index_fingerprint() != updated


def test_default_and_custom_cli_inputs_are_distinct_and_duplicates_preserve_index(
    tmp_path, monkeypatch, capsys
):
    seed, supplement = tmp_path / "seed.jsonl", tmp_path / "supplement.jsonl"
    first, second, third = DEFAULT_CARDS.read_text(encoding="utf-8").splitlines()[:3]
    seed.write_text(first, encoding="utf-8")
    supplement.write_text(second, encoding="utf-8")
    monkeypatch.setattr(cli, "DEFAULT_CARDS", seed)
    monkeypatch.setattr(cli, "DEFAULT_SUPPLEMENT", supplement)
    monkeypatch.setattr(cli, "open_encoder", lambda *a, **kw: nullcontext((FixtureEmbedder(), {})))
    combined = tmp_path / "default-index"
    custom = tmp_path / "custom-index"
    assert cli.main(["index", "--index-path", str(combined)]) == 0
    assert cli.main(["index", "--index-path", str(custom), "--cards", str(supplement)]) == 0

    # A new card before a duplicate must never be partially committed.
    supplement.write_text(f"{third}\n{first}", encoding="utf-8")
    assert cli.main(["index", "--index-path", str(combined)]) == 1
    error = capsys.readouterr().err
    assert f"{supplement}:2" in error and f"중복 카드 ID입니다: {json.loads(first)['id']}" in error
    for path, cards in ((combined, [first, second]), (custom, [second])):
        with closing(QdrantClient(path=str(path))) as client:
            points = QdrantStore(
                client, COLLECTION, model_schema=retrieval.bge.model_schema()
            ).evidence_points(None)
            assert {p.payload["chunk_key"] for p in points} == {
                json.loads(row)["id"] for row in cards
            }


def test_consult_rejects_model_mismatch_at_startup(tmp_path):
    path = tmp_path / "different-model"
    with closing(QdrantClient(path=str(path))) as client:
        store = QdrantStore(client, COLLECTION, model_schema={"embedding_revision": "fixture"})
        store.upsert([], [])
    with pytest.raises(ValueError, match="Incompatible model"), open_retriever(path):
        pytest.fail("consultation started with an incompatible model")


def test_explicit_unavailable_encoder_does_not_fall_back(tmp_path):
    path = tmp_path / "valid-index"
    with closing(QdrantClient(path=str(path))) as client:
        QdrantStore(client, COLLECTION, model_schema=retrieval.bge.model_schema()).upsert([], [])
    missing = tmp_path / "unavailable-python"
    with (
        pytest.raises(FileNotFoundError, match=missing.name),
        open_retriever(path, encoder_python=missing),
    ):
        pytest.fail("an explicitly requested encoder must be available")


def test_cli_default_index_serves_physical_purchase_checks_with_scoped_sources(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "open_encoder", lambda *a, **kw: nullcontext((FixtureEmbedder(), {})))
    index = tmp_path / "default-index"
    assert cli.main(["index", "--index-path", str(index)]) == 0
    assert "12건" in capsys.readouterr().out

    cases = (
        ("소파가 좁은 현관을 통과할까요?", "01101dc3", "포장별 치수"),
        ("소파를 사려는데 엘리베이터에 들어갈까요?", "01101dc3", "유효 폭"),
        ("PAX 236cm 슬라이딩 도어는 천장고가 얼마여야 해요?", "08196551", "240cm"),
        ("스모스타드 로프트침대의 매트리스 두께는요?", "30454037/", "20cm"),
        ("IKEA 304.540.37 모델의 하부 높이는요?", "30454037/", "142cm"),
        ("가구 배송비는 얼마인가요?", None, None),
        ("스모스타드 로프트침대 설치비가 얼마인가요?", None, None),
        ("팍스 옷장 말고 플랏사 옷장 설치에 필요한 천장 높이는?", None, "자료가 부족해요"),
        ("투핑 로프트침대 천장 높이를 알려주세요.", None, "자료가 부족해요"),
        ("스모스타드 수납장 높이와 비트발 로프트침대의 설치 조건은요?", None, None),
        ("스모스타드 로프트침대의 다른 SKU 304.540.38 설치 조건은요?", None, "자료가 부족해요"),
    )
    turns = []
    monkeypatch.setattr(cli.llm, "enabled", lambda: True)
    monkeypatch.setattr(
        api,
        "lookup_policy",
        lambda q, **_: (
            {"status": {"shipping_fee": "unpublished"}, "passages": []}
            if "설치비" in q or "배송비" in q
            else None
        ),
    )

    def generate(schema, instructions, inputs, *, verbosity):
        assert verbosity == "low"
        turns.append(inputs)
        return schema(
            text=f"생성한 답변 {len(turns)}", citations=[doc["id"] for doc in inputs["documents"]]
        )

    monkeypatch.setattr(cli.llm, "generate", generate)
    command = [
        "consult",
        "--index-path",
        str(index),
        "--model-cache",
        str(tmp_path / "empty-cache"),
    ]
    for question, _, _ in cases:
        command.extend(("-q", question))
    assert cli.main(command) == 0
    replies = capsys.readouterr().out.split("상담> ")[1:]
    assert len(replies) == len(cases)
    for i, (reply, (question, source, fact), turn) in enumerate(
        zip(replies, cases, turns, strict=True)
    ):
        assert reply.splitlines()[0] == f"생성한 답변 {i + 1}"
        assert turn["question"] == question
        for candidate in {"01101dc3", "08196551", "30454037/"}:
            assert (candidate in reply) == (candidate == source)
        if source:
            assert any(fact in doc["fact"] for doc in turn["documents"])
        elif fact:
            assert not turn["documents"]
