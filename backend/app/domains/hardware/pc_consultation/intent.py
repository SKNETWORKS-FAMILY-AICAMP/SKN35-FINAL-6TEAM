"""선택적으로 로컬 PC 모델에서 추가 검색어와 확인 질문만 받는다."""

import json
import logging
from http.client import HTTPConnection, HTTPException
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.consultation import llm

QUESTIONS = {
    "budget": "본체에 사용할 예산은 얼마인가요?",
    "usage": "주로 어떤 게임이나 프로그램을 사용하시나요?",
    "scope": "말씀하신 예산은 본체만인가요, 모니터도 포함하나요?",
    "target": "어떤 부품이나 제품에 대해 알아보실까요?",
    "reference": "어떤 후보를 말씀하시는지 제품명이나 순서를 알려 주세요.",
}


class Hint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal[
        "build",
        "upgrade",
        "recommend",
        "compare",
        "spec",
        "compatibility",
        "change",
        "what_if",
        "unclear",
    ]
    ask: Literal["budget", "usage", "scope", "target", "reference"] | None
    query: str = Field(max_length=256)


def predict(question, history):
    if (
        not question
        or len(question) > 2000
        or llm.settings().get("BUILDWISE_PC_INTENT") != "local-qlora"
    ):
        return None
    turns = [question]
    for message in reversed(history[-4:]):
        role = "assistant" if len(turns) % 2 else "user"
        text = message.get("content", message.get("text"))
        if message.get("role") != role or not isinstance(text, str) or not text.strip():
            break
        turns.insert(0, text[:750])
    if len(turns) % 2 == 0:
        turns.pop(0)
    conn = HTTPConnection("127.0.0.1", 18762, timeout=10)
    try:
        conn.request(
            "POST",
            "/generate",
            json.dumps({"turns": turns}).encode(),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("의도 모델 응답 오류")
        body = response.read(8193)
        if len(body) > 8192:
            raise ValueError("의도 모델 응답 크기 초과")
        text = json.loads(body)["text"]
        if not text:
            return None
        return Hint.model_validate_json(text)
    except OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError:
        logging.getLogger(__name__).warning("PC 의도 예측을 사용할 수 없어 기존 검색을 사용합니다.")
        return None
    finally:
        conn.close()
