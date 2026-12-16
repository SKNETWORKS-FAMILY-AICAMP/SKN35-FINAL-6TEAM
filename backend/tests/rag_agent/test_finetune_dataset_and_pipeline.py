"""Offline tests for v2 triplet datasets (zero leakage), ST fine-tuning helpers, and live benchmark logic."""

import json
import unicodedata
from hashlib import sha256
from pathlib import Path
from uuid import uuid5

import numpy as np
import pytest

from app.core.config import REPO_ROOT
from app.domains.hardware.pc_consultation.reviewed_documents import manufacturer_points
from app.domains.hardware.rag_sources import load_extended_hardware_points
from app.rag.dataset_builder import (
    TripletExample,
    exclude_reserved_passages,
    file_sha256,
    read_triplets,
    reserved_passage_keys,
    split_triplets_by_group,
    text_fingerprint,
    verify_zero_leakage,
)
from app.rag.embeddings import get_embedding_profile
from app.rag.evaluate import QUESTIONS
from app.rag.hard_negative_experiment import PROBES
from app.rag.live_model_benchmark import aggregate_scores, evaluate_suite, score_ranking
from app.rag.loader import load_corpus
from app.rag.points import POINT_NAMESPACE, Point, build_points
from app.rag.st_finetune import (
    STFinetuneConfig,
    build_triplet_records,
    evaluate_encoder_ir,
    load_v2_corpus_and_splits,
    resolve_prefixes,
)
from app.rag.training import read_questions


@pytest.mark.parametrize("filename", ["기존_질문별_기록.jsonl", "질문별_모델비교.jsonl"])
def test_allowlisted_question_keys_match_the_question(filename):
    path = REPO_ROOT / "docs" / "김경민" / "파인튜닝데이터" / filename
    with path.open(encoding="utf-8") as rows:
        for line_number, line in enumerate(rows, start=1):
            row = json.loads(line)
            normalized = " ".join(unicodedata.normalize("NFKC", row["question"]).split()).casefold()
            if row["question_key"] != sha256(normalized.encode("utf-8")).hexdigest():
                pytest.fail(f"{filename}:{line_number} 질문 원문과 SHA-256이 일치하지 않습니다")


def test_hardware_and_interior_v2_datasets_exist_and_have_zero_evaluation_leakage():
    hw_dir = REPO_ROOT / "data" / "rag" / "training" / "hardware_finetune_v2"
    int_dir = REPO_ROOT / "data" / "rag" / "training" / "interior_finetune_v2"

    hw_manifest = json.loads((hw_dir / "manifest.json").read_text(encoding="utf-8"))
    int_manifest = json.loads((int_dir / "manifest.json").read_text(encoding="utf-8"))
    assert hw_manifest["total_count"] >= 900
    assert int_manifest["total_count"] >= 180
    assert hw_manifest["total_count"] + int_manifest["total_count"] >= 1100
    assert hw_manifest["leakage_audit"]["zero_leakage"] is True
    assert int_manifest["leakage_audit"]["zero_leakage"] is True
    assert hw_manifest["leakage_audit"]["passage_isolation_enforced"] is True
    assert int_manifest["leakage_audit"]["passage_isolation_enforced"] is False
    assert int_manifest["shared_heldout_gold_passages"]
    for directory, manifest in [(hw_dir, hw_manifest), (int_dir, int_manifest)]:
        for split in ("train", "validation"):
            assert file_sha256(directory / manifest[f"{split}_file"]) == manifest[f"{split}_sha256"]

    # Independently re-verify hardware v2 against evaluation files and passage dictionary.
    hw_train, hw_val, hw_passages = load_v2_corpus_and_splits("hardware")
    assert len(hw_train) + len(hw_val) == hw_manifest["total_count"]
    # Source groups are strictly disjoint between train and validation.
    assert {r.source_group for r in hw_train}.isdisjoint({r.source_group for r in hw_val})

    eval_40 = read_questions(QUESTIONS, allow_empty_gold=True)
    eval_20 = read_questions(PROBES)
    heldout = [*eval_40, *(r for r in eval_20 if r.get("group") == "heldout_passage")]
    heldout_keys = reserved_passage_keys(heldout)
    audit = verify_zero_leakage(
        [*hw_train, *hw_val],
        valid_keys=set(hw_passages),
        reserved_questions=[r["question"] for r in [*eval_40, *eval_20]],
        reserved_passage_keys=heldout_keys,
        check_passage_isolation=True,
    )
    assert audit["zero_leakage"] is True
    hw_points = [
        *build_points(load_corpus()),
        *manufacturer_points(),
        *load_extended_hardware_points(),
    ]
    external_eligible = exclude_reserved_passages(hw_points, heldout)
    internal_eligible = exclude_reserved_passages(
        external_eligible.values(), [{"gold": sorted({key for row in hw_val for key in row.gold})}]
    )
    assert {
        key for row in hw_train + hw_val for key in (*row.gold, row.negative)
    } <= external_eligible.keys()
    assert {
        key for row in hw_train for key in (*row.gold, row.negative)
    } <= internal_eligible.keys()

    # Combined loader merges both domains cleanly.
    comb_train, comb_val, comb_passages = load_v2_corpus_and_splits("combined")
    assert (
        len(comb_train) + len(comb_val) == hw_manifest["total_count"] + int_manifest["total_count"]
    )
    assert len(comb_passages) > 3200
    fingerprints = {key: text_fingerprint(passage) for key, passage in comb_passages.items()}
    assert all(
        fingerprints[row.negative] not in {fingerprints[key] for key in row.gold}
        for row in comb_train + comb_val
    )


def test_leakage_verifier_catches_question_and_passage_leaks():
    ex = TripletExample(
        id="t1",
        question="테스트 질문입니다",
        gold=["doc-a"],
        negative="doc-b",
        negative_reason="오답 사유입니다",
        domain="hardware",
        query_style="test",
        source_group="g1",
    )
    with pytest.raises(ValueError, match="겹치는 학습 질문"):
        verify_zero_leakage(
            [ex],
            valid_keys={"doc-a", "doc-b"},
            reserved_questions=["테스트 질문입니다"],
        )
    with pytest.raises(ValueError, match="겹치는 학습 질문"):
        verify_zero_leakage(
            [ex],
            valid_keys={"doc-a", "doc-b"},
            reserved_questions=["테스트 질문입니다?\n후속 조건을 설명하는 문장입니다."],
        )
    with pytest.raises(ValueError, match="격리 문단 누수"):
        verify_zero_leakage(
            [ex],
            valid_keys={"doc-a", "doc-b"},
            reserved_questions=[],
            reserved_passage_keys={"doc-a"},
            check_passage_isolation=True,
        )


def test_st_finetune_helpers_prefixes_triplets_and_ir_metrics():
    assert resolve_prefixes("intfloat/multilingual-e5-large") == ("query: ", "passage: ")
    assert resolve_prefixes("BAAI/bge-m3") == ("", "")
    cfg = STFinetuneConfig(epochs=2, batch_size=8, max_seq_length=128)
    assert cfg.temperature == 0.05

    passages = {
        "p1": "RTX 5070 FE 1440p Ultra 평균 89 FPS",
        "p2": "RTX 5070 FE 4K RT Ultra 평균 17 FPS",
        "p3": "NZXT H5 Flow 최대 GPU 길이 410mm",
    }
    examples = [
        TripletExample(
            id="q1",
            question="1440p 울트라 평균 프레임",
            gold=["p1"],
            negative="p2",
            negative_reason="해상도가 4K인 문단",
            domain="hardware",
            query_style="contrast",
            source_group="g1",
        ),
        TripletExample(
            id="q2",
            question="최대 GPU 길이 410mm",
            gold=["p3"],
            negative="p1",
            negative_reason="케이스 규격이 아님",
            domain="hardware",
            query_style="spec",
            source_group="g2",
        ),
    ]
    train_s, val_s = split_triplets_by_group(examples, val_ratio=0.45, seed=1)
    assert len(train_s) == 1 and len(val_s) == 1

    triples = build_triplet_records(
        examples, passages, query_prefix="query: ", passage_prefix="passage: "
    )
    assert len(triples) == 2
    assert triples[0]["anchor"].startswith("query: ")
    assert triples[0]["positive"].startswith("passage: ")

    # Orthogonal vectors give perfect Recall@1, MRR@10, nDCG@10, and Win Rate = 1.0
    def encode_p(texts):
        mat = []
        for t in texts:
            if "89 FPS" in t:
                mat.append([1.0, 0.0, 0.0])
            elif "17 FPS" in t:
                mat.append([0.2, 0.9, 0.0])
            else:
                mat.append([0.0, 0.0, 1.0])
        return np.array(mat)

    def encode_q(texts):
        return np.array([[1.0, 0.0, 0.0] if "1440p" in t else [0.0, 0.0, 1.0] for t in texts])

    ir = evaluate_encoder_ir(
        encode_q, encode_p, examples, passages, query_prefix="query: ", passage_prefix="passage: "
    )
    assert ir["recall_at_1"] == 1.0
    assert ir["mrr_at_10"] == 1.0
    assert ir["ndcg_at_10"] == 1.0
    assert ir["hard_negative_win_rate"] == 1.0


def test_live_benchmark_evaluate_suite_with_stub_e5_and_bge_reranker():
    def make_point(key: str, text: str) -> Point:
        return Point(
            uuid5(POINT_NAMESPACE, key),
            {
                "chunk_key": key,
                "source_key": key,
                "chunk_text": text,
                "source_title": key,
                "source_url": f"https://example.org/{key}",
                "canonical_source_url": f"https://example.org/{key}",
                "publisher": "example.org",
                "document_type": "test",
                "target": key,
                "brands": [],
                "categories": [],
                "topics": ["테스트"],
                "verification_status": "verified",
                "metadata": {},
                "links": {"parts": [], "compatibilities": []},
            },
            None,
        )

    points = [
        make_point("doc-gold", "CB16GS4800 노트북용 DDR5 SO-DIMM 메모리입니다."),
        make_point("doc-foil", "CB16GU4800 데스크톱용 DDR5 UDIMM 메모리입니다."),
    ]
    questions = [{"question": "CB16GS4800 노트북 메모리", "gold": ["doc-gold"], "foil": "doc-foil"}]

    e5_profile = get_embedding_profile("e5-large")

    class StubE5:
        profile = e5_profile
        dimension = 1024

        def model_schema(self):
            return e5_profile.model_schema()

        def embed_documents(self, texts):
            for text in texts:
                vec = [0.0] * 1024
                vec[0 if "노트북" in text else 1] = 1.0
                yield tuple(vec)

        def embed_query(self, text):
            vec = [0.0] * 1024
            vec[0] = 1.0
            return tuple(vec)

    class StubCrossReranker:
        def rerank(self, query, candidates, *, limit=None):
            ordered = sorted(
                candidates,
                key=lambda c: 0 if "노트북" in c["chunk_text"] else 1,
            )
            return ordered[:limit] if limit is not None else ordered

    suite_out = evaluate_suite(
        points,
        questions,
        embedders={"e5_large": StubE5()},
        cross_reranker=StubCrossReranker(),
    )
    assert set(suite_out) == {
        "bm25",
        "bm25_lexical_rerank",
        "e5_large_hybrid",
        "e5_large_hybrid_bge_reranker_v2_m3_int8",
    }
    assert suite_out["e5_large_hybrid_bge_reranker_v2_m3_int8"]["hit_at_1"] == 1
    assert suite_out["e5_large_hybrid_bge_reranker_v2_m3_int8"]["foil_win_rate"] == 1.0

    single = score_ranking(["doc-foil", "doc-gold"], ["doc-gold"], "doc-foil")
    agg = aggregate_scores([single], 0.02)
    assert agg["hit_at_1"] == 0 and agg["hit_at_3"] == 1 and agg["foil_wins"] == 0
    assert (
        len(
            read_triplets(
                Path(REPO_ROOT / "data/rag/training/interior_finetune_v2/validation.jsonl")
            )
        )
        >= 20
    )
