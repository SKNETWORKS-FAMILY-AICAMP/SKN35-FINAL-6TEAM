"""Unit checks for the consultation's external API call path."""

import json
from io import BytesIO
from unittest.mock import Mock

from pydantic import BaseModel

from app.consultation import llm


class ProbeResult(BaseModel):
    ready: bool


def test_configured_openai_reaches_responses_endpoint(monkeypatch):
    monkeypatch.setattr(
        llm,
        "settings",
        lambda: {
            "BUILDWISE_CONSULTATION_PROVIDER": "openai",
            "OPENAI_API_KEY": "unit-test-placeholder",
        },
    )
    response = {
        "status": "completed",
        "output": [
            {
                "role": "assistant",
                "content": [{"type": "output_text", "text": '{"ready": true}'}],
            }
        ],
    }
    transport = Mock(return_value=BytesIO(json.dumps(response).encode()))
    monkeypatch.setattr(llm, "urlopen", transport)

    reply = llm.generate(ProbeResult, "테스트 호출 확인", {"probe": True})

    transport.assert_called_once()
    (request,) = transport.call_args.args
    assert request.get_method() == "POST"
    assert request.full_url == "https://api.openai.com/v1/responses"
    assert reply.ready is True
