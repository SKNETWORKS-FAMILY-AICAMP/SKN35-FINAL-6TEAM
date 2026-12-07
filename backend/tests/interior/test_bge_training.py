"""Verify learned weights affect both sides of retrieval and incompatible indexes cannot serve."""

from contextlib import closing

import numpy as np
import pytest
from qdrant_client import QdrantClient

from app.domains.interior.consultation import bge
from app.domains.interior.consultation.evaluate_bge import unseen
from app.domains.interior.consultation.retrieval import (
    COLLECTION,
    DEFAULT_CARDS,
    index_cards,
    open_retriever,
)
from app.domains.interior.consultation.train_bge import loss_and_gradient
from app.rag.qdrant_store import QdrantStore


def test_shared_layernorm_gradient_includes_query_and_document_towers():
    rng = np.random.default_rng(51)
    queries = rng.normal(size=(2, 5))
    documents = rng.normal(size=(3, 5))
    weights = {"weight": rng.random(5) + 1, "bias": rng.random(5)}
    target = np.array([[0.5, 0.5, 0], [0, 0, 1]])
    eligible = np.array([[True, True, True], [True, False, True]])

    def loss():
        return loss_and_gradient(queries, documents, weights, target, eligible)

    _, gradients = loss()
    epsilon = 1e-5
    for name, parameter in weights.items():
        for i in range(len(parameter)):
            old = parameter[i]
            parameter[i] = old + epsilon
            high = loss()[0]
            parameter[i] = old - epsilon
            low = loss()[0]
            parameter[i] = old
            assert gradients[name][i] == pytest.approx((high - low) / (2 * epsilon), abs=1e-7)


def test_different_trained_checkpoint_at_same_dimension_requires_reindex(tmp_path):
    schema = {**bge.model_schema(), "checkpoint_sha256": "another-checkpoint"}
    with closing(QdrantClient(path=str(tmp_path))) as client:
        QdrantStore(client, COLLECTION, model_schema=schema).upsert([], [])
    with pytest.raises(ValueError, match="Incompatible model"), open_retriever(tmp_path):
        pytest.fail("서로 다른 가중치로 만든 색인을 열었습니다.")


def test_frozen_holdout_excludes_known_training_questions():
    assert len(unseen()) == 22


def test_untrained_encoder_cannot_label_a_new_index_as_trained(tmp_path):
    with pytest.raises(ValueError, match="문서 인코더와 색인"):
        index_cards(DEFAULT_CARDS, tmp_path / "index", object())
    assert not (tmp_path / "index").exists()


def test_last_block_adapter_gradient_matches_finite_differences():
    from app.domains.interior.consultation.train_bge_conditions import backward, forward

    rng = np.random.default_rng(9)
    residual = rng.normal(size=(3, 5))
    activations = rng.normal(size=(3, 7))
    params = {
        "down": rng.normal(size=(7, 2)),
        "up": rng.normal(size=(2, 5)),
        "weight": rng.random(5) + 1,
        "bias": rng.random(5),
    }
    upstream = rng.normal(size=residual.shape)
    vectors, saved = forward(residual, activations, params)
    grads = backward(activations, params, vectors, saved, upstream)
    for key, values in params.items():
        for index in np.ndindex(values.shape):
            original = values[index]
            values[index] = original + 1e-5
            high = (forward(residual, activations, params)[0] * upstream).sum()
            values[index] = original - 1e-5
            low = (forward(residual, activations, params)[0] * upstream).sum()
            values[index] = original
            assert grads[key][index] == pytest.approx((high - low) / 2e-5, abs=1e-7)


def test_new_cases_are_sealed_and_do_not_reuse_known_scenarios():
    from app.domains.interior.consultation.evaluate_bge_conditions import audited_tests

    suites = audited_tests()
    assert len(suites["test"]) == 32
    assert len({r["pair_id"] for r in suites["test"] if r["pair_id"]}) == 12
    assert len(suites["transfer"]) == 8


def test_candidate_is_opt_in_and_uses_a_separate_index(monkeypatch):
    from app.domains.interior.consultation.retrieval import consultation_profile, index_fingerprint

    monkeypatch.delenv("BUILDWISE_INTERIOR_BGE_CANDIDATE", raising=False)
    _, released, original_index = consultation_profile()
    fingerprint = index_fingerprint()
    assert released == bge.V1_CHECKPOINT
    monkeypatch.setenv("BUILDWISE_INTERIOR_BGE_CANDIDATE", "1")
    _, experimental, separate_index = consultation_profile()
    assert experimental == bge.CANDIDATE_CHECKPOINT
    assert original_index != separate_index and index_fingerprint() != fingerprint
