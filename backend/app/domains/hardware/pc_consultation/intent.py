"""로컬 PC 모델의 의도와 구조화 응답을 검증한다."""

import json
import logging
from http.client import HTTPConnection, HTTPException
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.consultation import llm, runpod

QUESTIONS = {
    "budget": "본체에 사용할 예산은 얼마인가요?",
    "usage": "주로 어떤 게임이나 프로그램을 사용하시나요?",
    "scope": "말씀하신 예산은 본체만인가요, 모니터도 포함하나요?",
    "target": "어떤 부품이나 제품에 대해 알아보실까요?",
    "reference": "어떤 후보를 말씀하시는지 제품명이나 순서를 알려 주세요.",
}


LOCAL = "local-qlora"
REPLY_V12 = "v12/pc-v12"


class InvalidReply(llm.ModelError):
    """정상적으로 연결된 모델이 반환한 상담 본문을 사용할 수 없다."""


Amount = Annotated[int, Field(gt=0, le=1_000_000_000)]
Terms = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=160)]], Field(min_length=1, max_length=24)
]
Identity = Annotated[str, Field(pattern=r"^v[1-5]/[a-zA-Z0-9][a-zA-Z0-9_-]{0,55}$")]
Ask = Literal["budget", "usage", "scope", "target", "reference"]
Intent = Literal[
    "build",
    "upgrade",
    "recommend",
    "compare",
    "spec",
    "compatibility",
    "change",
    "what_if",
    "unclear",
    "price",
    "stock",
    "support",
    "recall",
    "accept",
]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Intent
    ask: Ask | None = None
    budget_krw: Amount | None = None
    gpu_krw: Amount | None = None
    trial_budget_krw: Amount | None = None
    trial_gpu_krw: Amount | None = None
    scope: Literal["tower", "with_monitor"] | None = None
    resolution: Literal["FHD", "QHD", "4K"] | None = None
    hz: Amount | None = None
    fps: Amount | None = None
    uses: Terms | None = None
    items: Terms | None = None
    keep: Terms | None = None
    prefer: Terms | None = None
    exclude: Terms | None = None

    @model_validator(mode="after")
    def check_fields(self):
        for name in self.model_fields_set:
            value = getattr(self, name)
            if value is None or (
                isinstance(value, list)
                and (len(set(value)) != len(value) or not all(t.strip() for t in value))
            ):
                raise ValueError("빈 값 또는 중복 조건")
        if self.intent != "what_if" and (self.trial_budget_krw or self.trial_gpu_krw):
            raise ValueError("가정 금액의 용도가 맞지 않습니다.")
        if set(self.prefer or ()).intersection(self.exclude or ()):
            raise ValueError("선호 조건과 제외 조건이 겹칩니다.")
        return self


class Hint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Intent
    ask: Ask | None
    query: str = Field(max_length=512)
    plan: Plan | None = None
    model: Identity | None = None


class Generation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: Identity | Literal["v12/pc-v12"]
    text: str = Field(min_length=1, max_length=32768)


def _unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("로컬 모델 응답에 중복된 항목이 있습니다.")
    return obj


def _parse_object(text):
    obj = json.loads(text, object_pairs_hook=_unique_fields)
    if not isinstance(obj, dict):
        raise ValueError("로컬 모델 응답은 JSON 객체여야 합니다.")
    return obj


def _worker(data, *, timeout, limit):
    if (remote := runpod.infer("pc", data, limit=limit)) is not None:
        return _worker_text(remote)
    conn = HTTPConnection("127.0.0.1", 18762, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/generate",
            json.dumps(data, ensure_ascii=False).encode(),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("로컬 모델 응답 오류")
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError("로컬 모델 응답 크기 초과")
        return _worker_text(body)
    finally:
        conn.close()


def _worker_text(body):
    result = _parse_object(body)["text"]
    if not isinstance(result, str):
        raise ValueError("로컬 모델 응답 형식 오류")
    return result


def _check_model(name, settings):
    expected = settings.get("BUILDWISE_PC_EXPECTED_RUN")
    if expected and name != expected:
        raise ValueError("선택한 PC 모델 버전과 다릅니다.")


def generate(request):
    # Only send the schema and inference inputs. No provider credentials.
    settings = llm.settings()
    output = request["text"]["format"]
    data = {
        "task": "structured",
        "instructions": request["instructions"],
        "schema": output["schema"],
        "input": request["input"],
    }
    reply_run = (
        settings.get("BUILDWISE_PC_REPLY_RUN")
        if output.get("name") == "consultation_reply"
        else None
    )
    if reply_run:
        if reply_run != REPLY_V12 or settings.get("BUILDWISE_PC_EXPECTED_RUN") != "v5/pc-v5":
            raise llm.ModelError("PC 의도 모델과 답변 모델 설정을 확인해 주세요.")
        data["reply_run"] = reply_run
    try:
        raw = _parse_object(_worker(data, timeout=120, limit=131072))
        if (reply_run or raw.get("model") == REPLY_V12) and raw.get("model") != reply_run:
            raise ValueError("실제 답변 모델이 요청한 버전과 다릅니다.")
        try:
            reply = Generation.model_validate(raw)
            if not reply_run:
                _check_model(reply.model, settings)
            _parse_object(reply.text)
        except (ValueError, RecursionError) as error:
            if reply_run:
                raise InvalidReply("상담 답변 형식을 확인할 수 없습니다.") from error
            raise
        if reply_run:
            logging.getLogger(__name__).info("PC 상담 본문 수신 model=%s", reply.model)
        return reply
    except OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError:
        raise llm.ModelError("로컬 PC 모델의 연결, 버전 또는 생성 결과를 확인해 주세요.") from None


def provider(settings):
    override = (settings.get("BUILDWISE_PC_PROVIDER") or "").strip()
    return override or settings.get("BUILDWISE_CONSULTATION_PROVIDER")


def v12_enabled():
    settings = llm.settings()
    return (
        provider(settings) == LOCAL
        and settings.get("BUILDWISE_PC_EXPECTED_RUN") == "v5/pc-v5"
        and settings.get("BUILDWISE_PC_REPLY_RUN") == REPLY_V12
    )


def enabled(settings=None):
    if settings is None:
        settings = llm.settings()
    return LOCAL in (provider(settings), settings.get("BUILDWISE_PC_INTENT"))


def predict(question, history, *, selecting=False):
    settings = llm.settings()
    required = provider(settings) == LOCAL
    if not question or len(question) > 2000 or not enabled(settings):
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
    try:
        request = {"turns": turns}
        if selecting:
            request["selecting"] = True
        text = _worker(request, timeout=10, limit=8192)
        if not text and not required and not settings.get("BUILDWISE_PC_EXPECTED_RUN"):
            return None
        hint = Hint.model_validate(_parse_object(text))
        _check_model(hint.model, settings)
        if hint.plan and (hint.plan.intent != hint.intent or hint.plan.ask != hint.ask):
            raise ValueError("의도가 일치하지 않습니다.")
        if (required or settings.get("BUILDWISE_PC_EXPECTED_RUN")) and (
            not hint.plan or not hint.model
        ):
            raise ValueError("의도 모델 응답 형식 오류")
        return hint
    except OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError:
        if required or settings.get("BUILDWISE_PC_EXPECTED_RUN"):
            raise llm.ModelError("로컬 PC 의도 모델을 확인해 주세요.") from None
        logging.getLogger(__name__).warning("PC 의도 예측을 사용할 수 없어 기존 검색을 사용합니다.")
        return None
