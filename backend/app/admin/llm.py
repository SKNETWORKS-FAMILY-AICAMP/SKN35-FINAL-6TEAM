"""어드민 에이전트용 OpenAI 호출. 2026-12-03 사용자 결정("같이 끄기"): 기본은 로컬 규칙(과금 없음).

고객 상담(advisor.py)과 같은 Responses API·JSON 스키마 방식을 쓴다.
- BUILDWISE_ADMIN_AGENT_PROVIDER = local(기본) | openai  ← openai 로 적을 때만 OpenAI 호출(과금)
- BUILDWISE_ADMIN_AGENT_MODEL    = gpt-5-mini(기본)
키는 .env 의 OPENAI_API_KEY 만 읽고, 로그·DB에 남기지 않는다.
"""

import contextvars
import json
import os
from contextlib import contextmanager
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import dotenv_values

from app.core.config import REPO_ROOT

DEFAULT_MODEL = "gpt-5-mini"


class AgentModelError(RuntimeError):
    pass


def settings() -> dict:
    return {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}


# 시연 패널에서 'AI 끄기'로 돌릴 때: 이 실행(스레드)만 로컬 규칙으로 처리한다.
_force_local = contextvars.ContextVar("admin_force_local", default=False)


@contextmanager
def local_only(enabled: bool = True):
    token = _force_local.set(enabled)
    try:
        yield
    finally:
        _force_local.reset(token)


def provider() -> str:
    if _force_local.get():
        return "local"
    config = settings()
    chosen = (config.get("BUILDWISE_ADMIN_AGENT_PROVIDER") or "local").strip().lower()
    if chosen == "openai" and not (config.get("OPENAI_API_KEY") or "").strip():
        return "local"
    return "local" if chosen != "openai" else "openai"


def model_name() -> str:
    return (settings().get("BUILDWISE_ADMIN_AGENT_MODEL") or DEFAULT_MODEL).strip()


def structured(
    name: str, instructions: str, payload: dict, schema: dict, *, max_tokens: int = 1400
) -> tuple[dict, str]:
    """JSON 스키마로 강제한 답을 돌려준다. (결과, '모델 이름')."""
    key = (settings().get("OPENAI_API_KEY") or "").strip()
    if not key:
        raise AgentModelError("OPENAI_API_KEY 가 없습니다.")
    model = model_name()
    body = {
        "model": model,
        "store": False,
        "reasoning": {"effort": "low"},
        "max_output_tokens": max_tokens,
        "instructions": instructions,
        "input": json.dumps(payload, ensure_ascii=False, default=str),
        "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        method="POST",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    request.add_unredirected_header("Authorization", f"Bearer {key}")
    try:
        with urlopen(request, timeout=60) as response:
            raw = response.read(512_001)
    except HTTPError as error:
        raise AgentModelError(f"OpenAI 요청 실패(HTTP {error.code})") from None
    except (HTTPException, URLError, OSError) as error:
        raise AgentModelError(f"OpenAI 연결 실패: {type(error).__name__}") from None
    if len(raw) > 512_000:
        raise AgentModelError("OpenAI 응답이 너무 큽니다.")
    try:
        data = json.loads(raw)
        if data.get("status") != "completed":
            raise ValueError(data.get("status"))
        texts = [
            part["text"]
            for item in data["output"]
            if item.get("type") == "message"
            for part in item["content"]
            if part.get("type") == "output_text"
        ]
        return json.loads("".join(texts)), f"openai:{data.get('model', model)}"
    except (KeyError, TypeError, ValueError) as error:
        raise AgentModelError(f"OpenAI 응답 형식 오류: {error}") from None
