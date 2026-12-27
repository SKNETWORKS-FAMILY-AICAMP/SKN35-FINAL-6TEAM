"""음성 읽기(TTS) 경로의 주고받는 모양."""

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

MAX_SPEECH_CHARS = 500


def _readable(value: object) -> object:
    """짝이 없는 대리 문자(잘린 이모지)는 물음표로 바꿉니다. UTF-8 로 바꾸지 못해 오류 응답도 만들지 못합니다."""
    return value.encode("utf-8", "replace").decode() if isinstance(value, str) else value


VoiceText = Annotated[str, BeforeValidator(_readable)]


class ReadingEntry(BaseModel):
    """화면 글 `text` 를 읽을 때 `spoken` 으로 바꿉니다. prefix 면 바로 뒤 숫자를 한 자리씩 읽습니다.

    unit 이면 이름이 아니라 수 바로 뒤에 오는 단위입니다("7,000MB/s" → "칠천 메가바이트 퍼 세컨드").
    도메인이 프론트 공통 단위 표에 더하는 값입니다.
    """

    text: str
    spoken: str
    prefix: bool = False
    unit: bool = False


class SpeechStatusOut(BaseModel):
    enabled: bool = Field(
        description="서버 음성 합성을 쓸 수 있는지. 아니면 브라우저 음성으로 읽습니다."
    )
    dictionary: list[ReadingEntry] = Field(description="이 매장 상품 이름을 읽는 법")
    transcription: bool = Field(
        default=False,
        description="서버 받아쓰기(누르고 말하기)를 쓸 수 있는지. 아니면 브라우저 받아쓰기만 씁니다.",
    )
    correction: bool = Field(
        default=False,
        description="받아쓴 글 교정을 쓸 수 있는지. 꺼져 있어도 교정 경로는 원문을 그대로 돌려줍니다.",
    )


class SpeechIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: VoiceText = Field(
        min_length=1, max_length=MAX_SPEECH_CHARS, description="읽기용으로 바꾼 문장 하나"
    )

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("읽을 글이 비어 있습니다.")
        return value


class TranscriptionOut(BaseModel):
    text: str = Field(description="받아쓴 글. 알아듣지 못했으면 빈 글입니다.")


class TranscriptCorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: VoiceText = Field(min_length=1, max_length=MAX_SPEECH_CHARS, description="받아쓴 글")

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("고칠 글이 비어 있습니다.")
        return value


class TranscriptCorrectionOut(BaseModel):
    text: str = Field(description="고친 글. 고치지 않았으면 받은 글 그대로입니다.")
    corrected: bool = Field(description="받은 글과 다르게 고쳤는지")


class TranscriptMentionOut(BaseModel):
    heard: str = Field(description="정규화한 글에서 찾은 상품 언급")
    status: Literal["linked", "variants", "confirm", "unknown"] = Field(
        description="linked 하나로 연결, variants 같은 번호의 변형 여럿, confirm 보내기 전 확인 필요, unknown 카탈로그에 없음"
    )
    kind: str | None = Field(default=None, description="gpu, cpu 같은 상품 종류")
    product: str | None = Field(default=None, description="연결한 상품군의 표기(linked 일 때)")
    candidates: list[str] = Field(default_factory=list, description="변형 또는 확인 후보 표기")


class TranscriptOptionOut(BaseModel):
    label: str = Field(description="버튼에 보일 상품 표기")
    text: str = Field(description="이 후보를 고르면 보낼 글 전체")


class TranscriptConfirmOut(BaseModel):
    heard: str = Field(description="확인이 필요한 언급")
    question: str = Field(description="고객에게 읽어 줄 짧은 질문")
    options: list[TranscriptOptionOut] = Field(
        description="고를 수 있는 후보. 비어 있으면 다시 말하거나 글로 고칩니다"
    )


class TranscriptTraceOut(BaseModel):
    original: str = Field(description="받은 글")
    corrected: str | None = Field(default=None, description="LLM 교정 결과(부른 경우)")
    normalized: str = Field(description="표준 표기로 바꾼 글")
    llm: Literal["off", "skipped", "used", "unchanged"] = Field(description="LLM 교정을 불렀는지")
    catalog: str = Field(description="카탈로그 색인 상태(ok, unavailable, no_catalog)")
    dictionary_version: str
    timings_ms: dict[str, float] = Field(description="단계별 서버 시간(ms)")


class TranscriptCheckOut(BaseModel):
    text: str = Field(description="확인이 필요 없을 때 상담으로 보낼 글")
    confirm: TranscriptConfirmOut | None = Field(
        default=None, description="있으면 보내지 말고 고객에게 먼저 확인합니다"
    )
    mentions: list[TranscriptMentionOut]
    trace: TranscriptTraceOut
