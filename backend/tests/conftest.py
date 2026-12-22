"""Consultation tests opt into a model transport explicitly; never use a developer's key."""

import pytest


@pytest.fixture(autouse=True)
def offline_consultation(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
    monkeypatch.setenv("BUILDWISE_INTERIOR_GENERATOR", "")
    monkeypatch.setenv("BUILDWISE_RUNPOD_ENDPOINT_ID", "")
    monkeypatch.setenv("BUILDWISE_RUNPOD_INFERENCE_KEY", "")
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", "")
    monkeypatch.setenv("BUILDWISE_PC_INTENT", "off")
    monkeypatch.setenv("BUILDWISE_PC_EXPECTED_RUN", "")
    monkeypatch.setenv("BUILDWISE_RAG_ENCODER_PYTHON", "")
