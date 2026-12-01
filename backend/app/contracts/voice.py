"""음성 읽기(TTS) 경로의 주고받는 모양."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_SPEECH_CHARS = 500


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

    text: str = Field(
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

    text: str = Field(min_length=1, max_length=MAX_SPEECH_CHARS, description="받아쓴 글")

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
