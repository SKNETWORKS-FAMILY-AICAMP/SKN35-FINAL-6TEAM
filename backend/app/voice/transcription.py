"""누르고 말하기(서버 받아쓰기). 브라우저 받아쓰기(Web Speech)가 없거나 막힐 때 쓰는 대체 경로입니다.

받은 소리는 메모리에서 공급자로 한 번 보내고 버립니다. 파일·로그에 남기지 않습니다.
기본은 꺼짐(BUILDWISE_STT_PROVIDER=none)이고, openai 로 켜면 캠프 키로 gpt-4o-mini-transcribe 를 씁니다.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request

from dotenv import dotenv_values

from app.core.config import REPO_ROOT
from app.voice.speech import _opener
from app.voice.usage import KST, BudgetExceeded

OPENAI_TRANSCRIBE_URL = "https://api.openai.com/v1/audio/transcriptions"
# 프론트 serverTranscription.ts MAX_RECORDING_MS(30초)와 같은 눈높이. Opus 30초는 보통 0.2MB 안쪽입니다.
MAX_AUDIO_BYTES = 2_000_000
PROVIDER_TIMEOUT_S = 20
# 브라우저 MediaRecorder 가 내는 형식. 공급자는 파일 이름 확장자로 형식을 봅니다.
AUDIO_TYPES = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}

ProviderName = Literal["none", "openai"]


class TranscriptionError(Exception):
    """status 502 는 공급자 실패, 503 은 꺼짐·혼잡입니다."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class TranscriptionSettings:
    provider: ProviderName = "none"
    model: str = "gpt-4o-mini-transcribe"
    openai_key: str = ""
    # 하루 받을 소리 바이트 상한. Opus 24kbps 기준 60MB 는 약 5시간입니다.
    daily_bytes: int = 60_000_000


def load_transcription_settings() -> TranscriptionSettings:
    raw = {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}
    defaults = TranscriptionSettings()

    def text(name: str, default: str) -> str:
        value = raw.get(name)
        return value.strip() if value and value.strip() else default

    try:
        daily = max(0, int(text("BUILDWISE_STT_DAILY_BYTES", str(defaults.daily_bytes))))
    except ValueError:
        daily = defaults.daily_bytes
    provider = text("BUILDWISE_STT_PROVIDER", "none").lower()
    return TranscriptionSettings(
        provider="openai" if provider == "openai" else "none",
        model=text("BUILDWISE_STT_MODEL", defaults.model),
        openai_key=text("OPENAI_API_KEY", ""),
        daily_bytes=daily,
    )


class Transcriber(Protocol):
    def transcribe(self, audio: bytes, content_type: str, hint: str) -> str:
        """소리 하나를 글로 바꿉니다. 실패하면 TranscriptionError."""
        ...


def _multipart(fields: dict[str, str], audio: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----buildwise{secrets.token_hex(12)}"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    extension = AUDIO_TYPES[content_type]
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="speech.{extension}"\r\nContent-Type: {content_type}\r\n\r\n'
        ).encode()
        + audio
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class OpenAITranscriber:
    def __init__(self, settings: TranscriptionSettings):
        if not settings.openai_key:
            raise TranscriptionError(503, "서버에 OPENAI_API_KEY 가 없어 받아쓰기를 끕니다.")
        self.settings = settings

    def transcribe(self, audio: bytes, content_type: str, hint: str) -> str:
        fields = {"model": self.settings.model, "language": "ko", "response_format": "json"}
        if hint:
            fields["prompt"] = hint
        body, multipart_type = _multipart(fields, audio, content_type)
        request = Request(
            OPENAI_TRANSCRIBE_URL,
            method="POST",
            data=body,
            headers={"Content-Type": multipart_type},
        )
        # 리다이렉트에 키가 실리지 않게 합니다.
        request.add_unredirected_header("Authorization", f"Bearer {self.settings.openai_key}")
        try:
            with _opener.open(request, timeout=PROVIDER_TIMEOUT_S) as response:
                raw = response.read(200_001)
        except HTTPError as exc:
            raise TranscriptionError(
                502, f"받아쓰기 요청이 실패했습니다(HTTP {exc.code})."
            ) from None
        except http.client.HTTPException, URLError, OSError, ValueError:
            raise TranscriptionError(502, "받아쓰기 서버에 연결하지 못했습니다.") from None
        try:
            text = json.loads(raw)["text"]
        except KeyError, TypeError, ValueError:
            raise TranscriptionError(502, "받아쓰기 응답을 읽지 못했습니다.") from None
        if not isinstance(text, str):
            raise TranscriptionError(502, "받아쓰기 응답을 읽지 못했습니다.")
        return " ".join(text.split())[:500]


class TranscriptionMeter:
    """세션마다 요청 빈도를, 서버 전체로 하루 받은 소리 바이트를 셉니다. 메모리에서만 셉니다.

    session_bytes 를 주면 한 세션이 하루에 쓸 수 있는 몫도 셉니다. 한 세션이 그날 한도를 다 쓰지 못하게.
    """

    def __init__(
        self,
        *,
        daily_bytes: int,
        per_minute: int = 12,
        session_bytes: int | None = None,
        max_sessions: int = 512,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(KST),
    ):
        self.daily_bytes = daily_bytes
        self.per_minute = per_minute
        self.session_bytes = session_bytes
        self.max_sessions = max_sessions
        self._clock = clock
        self._now = now
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._days: dict[str, int] = {}
        self._spent: OrderedDict[str, tuple[str, int]] = OrderedDict()
        self._lock = threading.Lock()

    def charge(self, session: str, size: int) -> None:
        now = self._clock()
        day = self._now().astimezone(KST).date().isoformat()
        with self._lock:
            hits = self._hits.setdefault(session, deque())
            self._hits.move_to_end(session)
            while len(self._hits) > self.max_sessions:
                self._hits.popitem(last=False)
            spent_day, spent = self._spent.get(session, (day, 0))
            if spent_day != day:
                spent = 0
            while hits and now - hits[0] >= 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                raise BudgetExceeded(
                    "받아쓰기 요청이 너무 잦습니다. 잠시 뒤 다시 말씀해 주세요.",
                    max(1, int(60 - (now - hits[0])) + 1),
                )
            if self.session_bytes is not None and spent + size > self.session_bytes:
                raise BudgetExceeded(
                    "이 상담의 오늘 받아쓰기 한도에 도달했습니다. 글로 입력해 주세요.", 3600
                )
            if self._days.get(day, 0) + size > self.daily_bytes:
                raise BudgetExceeded("오늘 받아쓰기 한도에 도달했습니다. 글로 입력해 주세요.", 3600)
            hits.append(now)
            self._days[day] = self._days.get(day, 0) + size
            self._spent[session] = (day, spent + size)
            self._spent.move_to_end(session)
            while len(self._spent) > self.max_sessions:
                self._spent.popitem(last=False)


def _is_hint(text: str, hint: str) -> bool:
    """말소리가 없으면 모델이 힌트를 그대로 돌려줍니다. 손님 말이 아니므로 첫 문장으로 알아보고 버립니다."""
    opening = re.sub(r"\W+", "", hint.split(".")[0])
    return bool(opening) and re.sub(r"\W+", "", text).startswith(opening)


class TranscriptionService:
    def __init__(
        self,
        settings: TranscriptionSettings,
        provider: Transcriber | None,
        *,
        concurrency: int = 2,
        slot_wait: float = 2.0,
    ):
        self.settings = settings
        self.provider = provider
        # 한 세션은 그날 한도의 10분의 1까지(기본 6MB, 짧은 말 수십 번). 가장 긴 녹음 하나는 늘 받습니다.
        self.meter = TranscriptionMeter(
            daily_bytes=settings.daily_bytes,
            session_bytes=max(MAX_AUDIO_BYTES, settings.daily_bytes // 10),
        )
        self._slots = threading.BoundedSemaphore(concurrency)
        self._slot_wait = slot_wait

    @classmethod
    def from_settings(cls, settings: TranscriptionSettings) -> TranscriptionService:
        provider: Transcriber | None = None
        if settings.provider == "openai":
            try:
                provider = OpenAITranscriber(settings)
            except TranscriptionError:
                provider = (
                    None  # 키가 없으면 꺼 둡니다. 상담은 글 입력과 브라우저 받아쓰기로 계속됩니다.
                )
        return cls(settings, provider)

    @property
    def enabled(self) -> bool:
        return self.provider is not None

    def transcribe(self, session: str, audio: bytes, content_type: str, hint: str) -> str:
        if self.provider is None:
            raise TranscriptionError(503, "서버 받아쓰기가 꺼져 있습니다.")
        if not self._slots.acquire(timeout=self._slot_wait):
            raise TranscriptionError(503, "받아쓰기 요청이 몰렸습니다. 잠시 뒤 다시 말씀해 주세요.")
        try:
            # 자리를 잡은 뒤에 셉니다. 혼잡(503)은 예산을 쓰지 않습니다.
            self.meter.charge(session, len(audio))
            text = self.provider.transcribe(audio, content_type, hint)
            return "" if _is_hint(text, hint) else text
        finally:
            self._slots.release()
