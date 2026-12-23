import numpy as np
import pytest

from app.rag.dataset_builder import TripletExample
from app.rag.st_finetune import _training_batches, build_triplet_records, evaluate_encoder_ir


def test_batches_keep_alternative_positives_out_of_in_batch_negatives():
    records = [
        {"id": "a1", "anchor": "첫 번째 질문", "positive": "사양 A", "negative": "사양 B"},
        {"id": "a2", "anchor": "첫 번째 질문", "positive": "사양 C", "negative": "사양 B"},
        {"id": "b", "anchor": "두 번째 질문", "positive": "사양 D", "negative": "사양 Ｃ"},
        {"id": "c", "anchor": "세 번째 질문", "positive": "사양 E", "negative": "사양 F"},
    ]
    first = _training_batches(records, 2, np.random.default_rng(17))
    assert first == _training_batches(records, 2, np.random.default_rng(17))
    assert sorted(row["id"] for batch in first for row in batch) == ["a1", "a2", "b", "c"]
    assert all(len(batch) <= 2 for batch in first)
    assert all(len({row["id"] for row in batch} & {"a1", "a2", "b"}) <= 1 for batch in first)


def test_triplet_text_conflicts_and_multi_gold_recall():
    item = TripletExample(
        id="fixture",
        question="어떤 자료가 맞나요?",
        gold=["a", "b"],
        negative="c",
        negative_reason="다른 모델의 사양을 설명합니다.",
        domain="hardware",
        query_style="contrast",
        source_group="fixture",
    )
    with pytest.raises(ValueError, match="정답과 오답 문단의 본문이 같습니다"):
        build_triplet_records([item], {"a": "사양 a", "b": "사양 b", "c": "사양Ａ"})

    passages = {"a": "첫째", "b": "둘째", "c": "셋째"}
    metrics = evaluate_encoder_ir(
        lambda _: [[1, 0, 0]],
        lambda _: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        [item],
        passages,
    )
    assert metrics["recall_at_1"] == 0.5
    assert metrics["recall_at_3"] == 1.0
    assert metrics["hard_negative_win_rate"] == 1.0
