"""Signed-in customer, consultation completion, voice and purchase contracts."""

import json
from pathlib import Path

import pytest

from app.contracts.customer import ConsultationMessageOut, ConsultationOut, CustomerProfileOut
from app.contracts.interior_consult import FurnitureSelection

ROOT = Path(__file__).resolve().parents[4] / "contracts"
CUSTOMER = "/api/customers/{storefront}"
PC = "/api/pc-consult/sessions/{session_id}"
INTERIOR = "/api/interior-consult/sessions/{session_id}"


@pytest.fixture(scope="module")
def specs():
    return [
        json.loads((ROOT / f"{name}.openapi.json").read_text(encoding="utf8"))
        for name in ("pc-consult", "admin")
    ]


@pytest.mark.parametrize(
    "path,method,code",
    [
        pytest.param(CUSTOMER + "/profile", "get", "200", id="profile"),
        pytest.param(CUSTOMER + "/consultations", "get", "200", id="history"),
        pytest.param(
            CUSTOMER + "/consultations/{session_id}/messages", "get", "200", id="messages"
        ),
        pytest.param(PC + "/complete", "post", "204", id="pc-complete"),
        pytest.param(INTERIOR + "/complete", "post", "204", id="interior-complete"),
        pytest.param(PC + "/speech", "get", "200", id="speech-status"),
        pytest.param(PC + "/speech", "post", "200", id="speech"),
        pytest.param(PC + "/transcription", "post", "200", id="transcription"),
        pytest.param(PC + "/transcript-check", "post", "200", id="check"),
        pytest.param(PC + "/transcript-correction", "post", "200", id="correction"),
    ],
)
def test_consultation_route(specs, path, method, code):
    for spec in specs:
        responses = spec["paths"][path][method]["responses"]
        assert code in responses
        if path.startswith(CUSTOMER):
            assert "401" in responses
        if code == "204":
            assert not responses[code].get("content")


@pytest.mark.parametrize(
    "model,fields",
    [
        (CustomerProfileOut, "login_id company_name joined_at"),
        (ConsultationOut, "session_id status created_at first_message"),
        (ConsultationMessageOut, "role content created_at"),
    ],
    ids=["profile", "history", "messages"],
)
def test_public_fields(specs, model, fields):
    current = model.model_json_schema()
    assert set(current["properties"]) == set(fields.split())
    for spec in specs:
        saved = spec["components"]["schemas"][model.__name__]
        assert saved["properties"] == current["properties"]
        assert set(saved["required"]) == set(current["required"])


def test_purchase_quantity_schema(specs):
    for schema in [
        FurnitureSelection.model_json_schema(),
        *[s["components"]["schemas"]["FurnitureSelection"] for s in specs],
    ]:
        prop = schema["properties"]["quantity"]
        assert "quantity" not in schema["required"]
        assert (prop["type"], prop["minimum"], prop["maximum"], prop["default"]) == (
            "integer",
            1,
            4,
            1,
        )
