"""문장 하나를 음성(WAV)으로 만듭니다. 공급자는 환경변수로 고릅니다.

    BUILDWISE_TTS_PROVIDER  none(기본, 브라우저 읽기) | openai | http(직접 띄운 공개 모델 서버)

공급자 응답을 끝까지 받은 것만 성공입니다. 길이가 모자라거나 전송이 끊긴 것(검출할 수 있는 절단)은
실패로 돌려주고 캐시에 넣지 않습니다. 공급자가 정상 종료로 보낸 음성이 실제로 문장 끝까지인지는 알 수 없습니다.
"""

import hashlib
import http.client
import io
import json
import os
import re
import threading
import time
import wave
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from dotenv import dotenv_values

from app.core.config import REPO_ROOT
from app.voice.usage import BudgetExceeded, MemoryLedger, UsageLedger

type ProviderName = Literal["none", "openai", "http"]

OPENAI_SPEECH_URL = "https://api.openai.com/v1/audio/speech"
#: 새 음성 모델(realtime.py)이 못 읽은 문장을 대신 읽는 모델. 2027-01-06 에 종료됩니다.
BACKUP_MODEL = "gpt-4o-mini-tts"
OPENAI_SAMPLE_RATE = 24_000
SAMPLE_RATES = frozenset({16_000, 22_050, 24_000, 44_100, 48_000})
MAX_AUDIO_BYTES = 3_000_000
#: 공급자 요청 하나의 전체 시간 상한(초). 조금씩 계속 오는 응답이 합성 자리를 오래 잡지 못하게 합니다.
TOTAL_DEADLINE_S = 25.0
#: 답을 아직 못 받은 세션도 읽을 수 있는 즉시 반응. 프론트 useVoiceConsultation.ts 의 ACKS 와 같아야 합니다.
# 답 전에도 읽을 수 있는 고정 문장. 프론트 useVoiceConsultation.ts FIXED_PHRASES 와 같아야 합니다.
# 즉시 반응 4개와, 답이 늦을 때 읽는 안내(voiceState.ts PROGRESS_SENTENCES 두 문장, LATE_TEXT),
# 확인 질문에 "아니요"라고 했을 때 다시 묻는 말(CONFIRM_RETRY_TEXT)입니다.
ACK_TEXTS = frozenset(
    {
        "네, 잠시만요.",
        "네, 확인할게요.",
        "네, 알겠어요.",
        "좋아요, 잠시만요.",
        "아직 답을 만들고 있어요.",
        "조금만 기다려 주세요.",
        "답이 많이 늦어지고 있어요. 답이 오면 화면에 글로 보여 드릴게요.",
        "그럼 모델 이름을 한 번 더 말씀해 주시거나, 아래 입력칸에 적어 주세요.",
        # 답을 기다리는 동안 '취소'나 새 질문을 들었을 때, '고마워'에 바로 하는 답.
        "네, 앞 답은 읽지 않을게요.",
        "네, 이어서 볼게요.",
        "천만에요. 더 궁금한 게 있으면 말씀해 주세요.",
    }
)
# 낭독보다 대화에 가깝게 읽게 합니다. 숫자는 프론트가 한글로 바꿔 보내고 영문 제품명은 원문대로 옵니다.
# PC 상담과 가구 상담이 같이 쓰므로 어느 가게인지는 적지 않습니다.
DEFAULT_INSTRUCTIONS = (
    "친한 동네 가게 직원이 옆에서 편하게 이야기해 주는 말투다. "
    "실제 대화처럼 조금 빠르고 가볍게, 힘을 빼고 말한다. "
    "낱말마다 힘주지 않고 물 흐르듯 이어 말하며 묻는 말은 끝을 자연스럽게 올린다. "
    "처음부터 끝까지 같은 사람, 같은 높이, 같은 빠르기를 지키고 "
    "문장이 바뀌어도 톤을 새로 잡지 않는다. "
    "영어 제품명과 숫자는 한국 매장에서 흔히 부르는 대로 읽는다."
)


class SpeechError(Exception):
    """status 502 는 공급자 실패·잘린 음성, 503 은 꺼짐·혼잡입니다."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class SpeechSettings:
    provider: ProviderName = "none"
    model: str = "gpt-realtime-2.1-mini"
    voice: str = "sage"
    instructions: str = DEFAULT_INSTRUCTIONS
    url: str = ""
    token: str = ""
    openai_key: str = ""
    daily_chars: int = 30_000
    total_chars: int = 250_000
    # 비우면 메모리 원장. 파일 원장(SQLite)은 BUILDWISE_TTS_USAGE_DB 를 줄 때만 씁니다.
    usage_db: Path | None = None

    @property
    def version(self) -> str:
        """캐시 키에 넣는 설정 판. 목소리나 말투를 바꾸면 예전 음성을 다시 쓰지 않습니다."""
        raw = "|".join((self.provider, self.model, self.voice, self.instructions, self.url))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def load_settings() -> SpeechSettings:
    raw = {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}
    defaults = SpeechSettings()

    def text(name: str, default: str) -> str:
        value = raw.get(name)
        return value.strip() if value and value.strip() else default

    def number(name: str, default: int) -> int:
        try:
            return max(0, int(text(name, str(default))))
        except ValueError:
            return default

    provider = text("BUILDWISE_TTS_PROVIDER", "none").lower()
    return SpeechSettings(
        provider=provider if provider in ("openai", "http") else "none",  # type: ignore[arg-type]
        model=text("BUILDWISE_TTS_MODEL", defaults.model),
        voice=text("BUILDWISE_TTS_VOICE", defaults.voice),
        instructions=text("BUILDWISE_TTS_INSTRUCTIONS", defaults.instructions),
        url=text("BUILDWISE_TTS_URL", ""),
        token=text("BUILDWISE_TTS_TOKEN", ""),
        openai_key=text("OPENAI_API_KEY", ""),
        daily_chars=number("BUILDWISE_TTS_DAILY_CHARS", defaults.daily_chars),
        total_chars=number("BUILDWISE_TTS_TOTAL_CHARS", defaults.total_chars),
        usage_db=Path(path) if (path := text("BUILDWISE_TTS_USAGE_DB", "")) else None,
    )


# --- WAV ---------------------------------------------------------------------------------------


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(pcm)
    return buffer.getvalue()


def check_wav(data: bytes) -> bytes:
    """16비트 모노 PCM WAV 이고 헤더가 말한 길이만큼 소리가 다 왔는지 봅니다."""
    try:
        with wave.open(io.BytesIO(data), "rb") as audio:
            frames = audio.getnframes()
            if (
                audio.getnchannels() != 1
                or audio.getsampwidth() != 2
                or audio.getcomptype() != "NONE"
                or audio.getframerate() not in SAMPLE_RATES
                or frames <= 0
                or len(audio.readframes(frames)) != frames * 2
            ):
                raise ValueError
    except wave.Error, EOFError, ValueError:
        raise SpeechError(502, "음성 합성 서버가 올바른 음성을 보내지 않았습니다.") from None
    return data


# --- 공급자 ------------------------------------------------------------------------------------


class Provider(Protocol):
    def synthesize(self, text: str) -> bytes:
        """완성된 WAV 를 돌려주거나 SpeechError 를 냅니다."""
        ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 리다이렉트를 따라가지 않습니다. 3xx 는 HTTPError 로 끝납니다.


_opener = build_opener(_NoRedirect)


def _fetch(request: Request, timeout: float) -> tuple[bytes, str]:
    """본문을 끝까지 읽습니다. 길이가 모자라거나 끊기거나 전체 시간 상한을 넘으면 SpeechError(502)."""
    started = time.monotonic()
    try:
        with _opener.open(request, timeout=timeout) as response:
            if response.status != 200:
                raise SpeechError(502, "음성 합성 요청이 실패했습니다.")
            declared = response.headers.get("Content-Length")
            chunks: list[bytes] = []
            size = 0
            while chunk := response.read1(65_536):
                if time.monotonic() - started > TOTAL_DEADLINE_S:
                    raise SpeechError(502, "음성 합성이 너무 오래 걸립니다.")
                size += len(chunk)
                if size > MAX_AUDIO_BYTES:
                    raise SpeechError(502, "음성이 너무 깁니다. 문장을 줄여 주세요.")
                chunks.append(chunk)
            if declared is not None and declared.isdigit() and int(declared) != size:
                raise SpeechError(502, "음성 합성이 중간에 끊겼습니다.")
            return b"".join(chunks), response.headers.get_content_type()
    except SpeechError:
        raise
    except HTTPError as exc:
        raise SpeechError(502, f"음성 합성 요청이 실패했습니다(HTTP {exc.code}).") from None
    except http.client.IncompleteRead:
        raise SpeechError(502, "음성 합성이 중간에 끊겼습니다.") from None
    except http.client.HTTPException, URLError, OSError, ValueError:
        raise SpeechError(502, "음성 합성 서버에 연결하지 못했습니다.") from None


_RIEUL = 8  # 받침 ㄹ
_TENSE = str.maketrans("게거겁건것", "께꺼껍껀껏")
# 띄어쓰기를 틀리게 적은 답("할거예요", "드릴 게요")까지 봅니다. "만들거든요", "물건가격"은 예사소리라 넣지 않습니다.
# "더 길게요"처럼 형용사 뒤는 예사소리인데, "옮길게요"와 글자가 같고 드물어 나누지 않습니다.
_TENSE_ENDING = re.compile(
    r"(?<=[가-힣])(?: ?게(?=요)| ?거(?=예요|에요|야(?![가-힣]))| ?겁(?=니[다까])"
    r"| 거(?=[고라니면지죠]| 같)| 건(?=[데가지])| 것)"
)


def sound_spelling(text: str) -> str:
    """'-ㄹ' 뒤 말끝을 소리 나는 대로 적습니다("할게요" 는 [할께요]). 적힌 대로 읽으면 또박또박해서 어색합니다."""

    def tense(match: re.Match[str]) -> str:
        final = (ord(text[match.start() - 1]) - 0xAC00) % 28
        return match.group().translate(_TENSE) if final == _RIEUL else match.group()

    return _TENSE_ENDING.sub(tense, text)


class OpenAIProvider:
    def __init__(self, settings: SpeechSettings):
        if not settings.openai_key:
            raise SpeechError(503, "서버에 OPENAI_API_KEY 가 없어 음성 합성을 끕니다.")
        self.settings = settings

    def synthesize(self, text: str) -> bytes:
        payload = {
            "model": self.settings.model,
            # 화면 글자, 캐시 열쇠, 글자 한도는 받은 글 그대로 씁니다.
            "input": sound_spelling(text),
            "voice": self.settings.voice,
            "instructions": self.settings.instructions,
            "response_format": "pcm",
        }
        request = Request(
            OPENAI_SPEECH_URL,
            method="POST",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        # 리다이렉트에 키가 실리지 않게 합니다.
        request.add_unredirected_header("Authorization", f"Bearer {self.settings.openai_key}")
        pcm, _ = _fetch(request, timeout=10)
        if not pcm or len(pcm) % 2:
            raise SpeechError(502, "음성 합성이 중간에 끊겼습니다.")
        return pcm_to_wav(pcm, OPENAI_SAMPLE_RATE)


def _allowed_url(url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return True
    return parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}


class HttpProvider:
    """직접 띄운 공개 모델 서버. POST {URL}/speech {text, voice} → audio/wav 전체 본문."""

    def __init__(self, settings: SpeechSettings):
        if not _allowed_url(settings.url):
            raise SpeechError(503, "BUILDWISE_TTS_URL 은 https 주소여야 합니다(로컬 시험만 http).")
        if not settings.token and urlsplit(settings.url).scheme == "https":
            raise SpeechError(503, "BUILDWISE_TTS_TOKEN 이 없어 음성 합성 서버를 쓰지 않습니다.")
        self.settings = settings

    def synthesize(self, text: str) -> bytes:
        request = Request(
            self.settings.url.rstrip("/") + "/speech",
            method="POST",
            data=json.dumps(
                {"text": text, "voice": self.settings.voice}, ensure_ascii=False
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "audio/wav"},
        )
        if self.settings.token:
            request.add_unredirected_header("Authorization", f"Bearer {self.settings.token}")
        data, content_type = _fetch(request, timeout=10)
        if content_type not in {"audio/wav", "audio/x-wav", "audio/wave"}:
            raise SpeechError(502, "음성 합성 서버가 WAV 가 아닌 응답을 보냈습니다.")
        return check_wav(data)


def make_provider(settings: SpeechSettings) -> Provider | None:
    if settings.provider == "openai":
        if settings.model.startswith("gpt-realtime"):
            from app.voice.realtime import RealtimeProvider

            return RealtimeProvider(settings, OpenAIProvider(replace(settings, model=BACKUP_MODEL)))
        return OpenAIProvider(settings)
    if settings.provider == "http":
        return HttpProvider(settings)
    return None


# --- 캐시와 합성 창구 ---------------------------------------------------------------------------


class SpeechCache:
    """완성된 음성만 담습니다. 같은 글을 동시에 요청하면 진행 중인 합성 하나를 같이 기다립니다.

    fixed 에 든 열쇠는 한 번 만들면 밀어내지 않습니다. 개인 한도를 세지 않는 고정 문장이 밀려나면
    다시 합성할 때마다 모두가 같이 쓰는 하루 한도가 줄어듭니다.
    """

    def __init__(
        self,
        *,
        max_items: int = 32,
        max_bytes: int = 8_000_000,
        fixed: frozenset[str] = frozenset(),
    ):
        self.max_items = max_items
        self.max_bytes = max_bytes
        self.fixed = fixed
        self._fixed_items: dict[str, bytes] = {}
        self._items: OrderedDict[str, bytes] = OrderedDict()
        self._size = 0
        self._pending: dict[str, Future[bytes]] = {}
        self._lock = threading.Lock()

    def _find(self, key: str) -> bytes | None:
        if key in self.fixed:
            return self._fixed_items.get(key)
        data = self._items.get(key)
        if data is not None:
            self._items.move_to_end(key)
        return data

    def peek(self, key: str) -> bytes | None:
        with self._lock:
            return self._find(key)

    def get_or_create(self, key: str, create: Callable[[], bytes]) -> bytes:
        with self._lock:
            data = self._find(key)
            if data is not None:
                return data
            future = self._pending.get(key)
            owner = future is None
            if owner:
                future = self._pending[key] = Future()
        assert future is not None
        if not owner:
            return future.result()
        try:
            data = create()
        except BaseException as exc:
            future.set_exception(exc)
            raise
        else:
            future.set_result(data)
            self._store(key, data)
            return data
        finally:
            with self._lock:
                self._pending.pop(key, None)

    def _store(self, key: str, data: bytes) -> None:
        if len(data) > self.max_bytes:
            return
        with self._lock:
            if key in self.fixed:
                self._fixed_items[key] = data
                return
            self._items[key] = data
            self._size += len(data)
            while len(self._items) > self.max_items or self._size > self.max_bytes:
                _, old = self._items.popitem(last=False)
                self._size -= len(old)


class SpeechService:
    def __init__(
        self,
        settings: SpeechSettings,
        provider: Provider | None,
        ledger: UsageLedger | MemoryLedger | None,
        *,
        cache: SpeechCache | None = None,
        concurrency: int = 4,
        slot_wait: float = 2.0,
    ):
        self.settings = settings
        self.provider = provider
        self.ledger = ledger
        self.cache = cache or SpeechCache(fixed=frozenset(self.key(text) for text in ACK_TEXTS))
        self._slots = threading.BoundedSemaphore(concurrency)
        self._slot_wait = slot_wait
        self._warming = threading.Lock()

    @classmethod
    def from_settings(cls, settings: SpeechSettings) -> SpeechService:
        try:
            provider = make_provider(settings)
        except SpeechError:
            provider = None  # 설정이 모자라면 꺼 둡니다. 상담은 브라우저 읽기로 계속됩니다.
        limits = {"daily_chars": settings.daily_chars, "total_chars": settings.total_chars}
        ledger: UsageLedger | MemoryLedger | None = None
        if provider is not None:
            ledger = (
                UsageLedger(settings.usage_db, **limits)
                if settings.usage_db is not None
                else MemoryLedger(**limits)
            )
        return cls(settings, provider, ledger)

    @property
    def enabled(self) -> bool:
        return self.provider is not None

    def warm(self) -> None:
        """읽을 준비를 뒤에서 합니다. 준비가 필요한 공급자(realtime.py)만 하고, 고정 문장은 앱에서 한 번만 만듭니다."""
        prepare = getattr(self.provider, "prepare", None)
        if prepare is None:
            return
        prepare()
        if self._warming.acquire(blocking=False):  # 풀지 않습니다. 다시 하지 않으려는 표시입니다.
            threading.Thread(target=self._make_fixed, daemon=True).start()

    def _make_fixed(self) -> None:
        for text in sorted(ACK_TEXTS, key=len):
            try:
                self.synthesize(text)
            except SpeechError, BudgetExceeded:
                continue  # 부를 때 다시 만듭니다.

    def key(self, text: str) -> str:
        return self.settings.version + ":" + hashlib.sha256(text.encode("utf-8")).hexdigest()

    def cached(self, text: str) -> bytes | None:
        return self.cache.peek(self.key(text))

    def synthesize(self, text: str) -> bytes:
        """캐시에 없을 때만 합성 자리를 잡고, 원장에 글자를 예약한 뒤 공급자를 부릅니다.

        자리를 못 잡은 혼잡(503)은 예산을 쓰지 않습니다. 예약한 뒤의 실패는 환급하지 않습니다.
        """
        provider = self.provider
        if provider is None or self.ledger is None:
            raise SpeechError(503, "서버 음성 합성이 꺼져 있습니다.")
        ledger = self.ledger

        def create() -> bytes:
            if not self._slots.acquire(timeout=self._slot_wait):
                raise SpeechError(503, "음성 합성 요청이 몰렸습니다. 브라우저 음성으로 읽습니다.")
            try:
                # 여러 번 만들어 고르는 공급자는 만든 만큼 셉니다.
                ledger.reserve(getattr(provider, "billed_chars", len)(text))
                return provider.synthesize(text)
            finally:
                self._slots.release()

        return self.cache.get_or_create(self.key(text), create)
