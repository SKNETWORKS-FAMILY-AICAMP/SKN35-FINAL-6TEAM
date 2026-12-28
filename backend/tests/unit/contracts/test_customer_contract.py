"""Customer wire contract invariants; no application or external service calls."""

import json
import os
from pathlib import Path

import pytest

from app.contracts.customer import CustomerLoginIn, CustomerSessionOut, CustomerSignupIn


def _saved():
    root = Path(os.environ.get("TEST_PROJECT_PATH", Path(__file__).resolve().parents[4]))
    return json.loads((root / "contracts/pc-consult.openapi.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("operation", ["get", "post", "delete"])
def test_saved_customer_session_declares_supported_operation(operation):
    assert operation in _saved()["paths"]["/api/customers/{storefront}/session"]


def test_saved_customer_signup_declares_created_response():
    responses = _saved()["paths"]["/api/customers/{storefront}/signup"]["post"]["responses"]
    assert "201" in responses


@pytest.mark.parametrize("model", [CustomerLoginIn, CustomerSignupIn])
def test_customer_password_is_write_only_in_saved_and_current_schema(model):
    generated = model.model_json_schema()
    stored = _saved()["components"]["schemas"][model.__name__]
    for schema in (generated, stored):
        assert schema["properties"]["password"]["writeOnly"] is True


def test_customer_session_response_contains_only_public_identity_fields():
    expected = {"company_id", "company_name", "login_id"}
    assert set(CustomerSessionOut.model_json_schema()["properties"]) == expected
    assert set(_saved()["components"]["schemas"]["CustomerSessionOut"]["properties"]) == expected


@pytest.mark.parametrize(
    "method,path",
    [
        pytest.param("post", "/api/interior-consult/messages", id="interior-message"),
        pytest.param("get", "/api/interior-consult/products", id="interior-products"),
        pytest.param("get", "/api/interior-consult/purchases", id="interior-purchases-read"),
        pytest.param("post", "/api/interior-consult/purchases", id="interior-purchase"),
        pytest.param("post", "/api/interior-consult/quotes/confirm", id="interior-quote-confirm"),
        pytest.param(
            "get", "/api/interior-consult/sessions/{session_id}/messages", id="interior-history"
        ),
        pytest.param("get", "/api/interior-consult/voice/speech", id="interior-voice-status"),
        pytest.param("post", "/api/interior-consult/voice/speech", id="interior-voice-speech"),
        pytest.param(
            "post", "/api/interior-consult/voice/transcription", id="interior-voice-transcription"
        ),
        pytest.param(
            "post", "/api/interior-consult/voice/transcript-correction", id="interior-voice-fix"
        ),
        pytest.param(
            "post", "/api/interior-consult/voice/transcript-check", id="interior-voice-check"
        ),
        pytest.param("get", "/api/pc-consult/purchases", id="pc-purchases-read"),
        pytest.param("post", "/api/pc-consult/sessions/{session_id}/purchases", id="pc-purchase"),
    ],
)
def test_saved_consultation_operation_declares_success(method: str, path: str) -> None:
    operation = _saved()["paths"][path][method]
    assert "200" in operation["responses"]


@pytest.mark.parametrize(
    "model,minimum", [(CustomerLoginIn, 1), (CustomerSignupIn, 12)], ids=["login", "signup"]
)
@pytest.mark.parametrize("bound", ["minLength", "maxLength"])
def test_password_length_contract(model, minimum, bound):
    """로그인과 가입 시 허용하는 길이를 저장 명세와 현재 모델에서 각각 확인한다."""
    expected = minimum if bound == "minLength" else 256
    saved = _saved()["components"]["schemas"][model.__name__]
    for schema in (saved, model.model_json_schema()):
        assert schema["properties"]["password"][bound] == expected
