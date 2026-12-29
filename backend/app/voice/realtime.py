"""OpenAI 새 음성 모델(Realtime API)로 문장을 읽습니다.

- 이 모델은 글과 다르게 말할 수 있습니다. 모델이 같이 돌려준 글이 보낸 글과 다르면 그 소리를 쓰지 않습니다.
- 그 글이 맞아도 이름과 숫자를 흐리게 읽을 때가 있고, 만들 때마다 목소리 높이도 달라집니다. 같은 글을 여러 번
  만들어 받아써 보고, 이름과 숫자가 들리는 것 가운데 평소 높이에 가장 가까운 것을 씁니다. 읽다가 한 낱말만
  크게 치솟은 소리는 뒤로 미룹니다.
- 연결을 여는 데 1초쯤 걸려서 미리 열어 두고 다시 씁니다. 연결 하나는 한 번에 한 문장만 읽습니다.
- 모두 실패하면 이전 모델의 같은 목소리로 읽습니다.
"""

import base64
import io
import json
import re
import threading
import time
import wave
from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from functools import cache
from math import isnan
from statistics import median

import numpy as np
from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, connect

from app.voice.linking import CatalogIndex
from app.voice.normalize import Lexicon, normalize
from app.voice.profile import voice_profile
from app.voice.speech import (
    ACK_TEXTS,
    MAX_AUDIO_BYTES,
    OPENAI_SAMPLE_RATE,
    Provider,
    SpeechError,
    SpeechSettings,
    pcm_to_wav,
    sound_spelling,
)
from app.voice.transcription import (
    OpenAITranscriber,
    TranscriptionError,
    load_transcription_settings,
)

REALTIME_URL = "wss://api.openai.com/v1/realtime"
#: OpenAI 는 연결 하나를 60분까지 씁니다. 그 전에 새로 엽니다.
MAX_AGE_S = 50 * 60
OPEN_TIMEOUT_S = 5.0
#: 문장 하나를 다 받을 때까지. 화면은 6초(긴 글은 더 길게) 기다립니다.
READ_TIMEOUT_S = 12.0
#: 미리 열어 두는 연결. 답은 첫 문장과 나머지로 나뉘어 오고 하나를 세 번씩 만듭니다.
READY_LINES = 6
#: 글 넷을 한꺼번에(SpeechService 의 자리 수) 네 번씩 만들고 받아써 봅니다.
WORKERS = 32
#: 한 글을 만들어 보는 횟수. 이보다 짧은 글과 고정 문장은 높이가 더 튀어서 한 번 더 만듭니다.
SHORT_CHARS = 30
SHORT_TAKES = 4
TAKES = 3
#: 하나를 다 살핀 뒤 나머지를 더 기다리는 시간. 한 번이 유난히 늦어도 그것 때문에 늦게 읽지 않습니다.
TAKE_WAIT_S = 0.8
#: 이만큼 지나면 받아써 보지 못한 소리라도 씁니다. 화면은 6초가 지나면 브라우저 목소리로 읽습니다.
ANSWER_WITHIN_S = 3.0
#: 이름과 숫자가 다 들리고 평소 높이에서 이만큼 안이면 나머지를 기다리지 않습니다.
CLOSE_SEMITONES = 1.0
#: 긴 문장을 읽을 때의 목소리 높이(기본 주파수 가운데값, docs/voice/RESULTS.md 20절). 여기 없는 목소리는 고르지 않습니다.
USUAL_PITCH_HZ = {"sage": 210.0}
#: 읽다가 목소리가 이만큼 넘게 치솟은 소리는 뒤로 미룹니다(반음, docs/voice/RESULTS.md 22절).
LEAP_SEMITONES = 13.0

READ_ALOUD = (
    "\n\n아래 글을 손님에게 그대로 소리 내어 읽는다. "
    "글에 없는 말을 더하거나 빼거나 바꾸지 않고, 글에 대답하지 않는다.\n글: "
)


#: 한 자리씩 읽는 모델 번호. 붙여 적으면 뭉개져서 "구공육공"이 906으로 들립니다.
_MODEL_NUMBER = re.compile(r"(?<![가-힣])[공일이삼사오육칠팔구]{4,5}")


def _spaced(match: re.Match[str]) -> str:
    digits = match[0]
    # "육오공이 맞아요"의 '이'는 숫자가 아닙니다. 네 자리 모델 번호는 0을 품고 2로 끝나지 않습니다.
    if "공" not in digits or (len(digits) == 4 and digits.endswith("이")):
        return digits
    return f"{digits[:2]} {digits[2:]}"


def to_read(text: str) -> str:
    """모델에 보낼 글. 소리 나는 대로 적고, 모델 번호는 둘씩 띄웁니다("구공육공" → "구공 육공")."""
    return _MODEL_NUMBER.sub(_spaced, sound_spelling(text))


def _plain(text: str) -> str:
    return re.sub(r"[\W_]", "", sound_spelling(text)).lower()


@cache
def _lexicon() -> Lexicon:
    # 보낸 글과 들린 글을 같은 방법으로 바꿔 견주기만 하므로 어느 상담이든 이 사전 하나로 봅니다.
    return voice_profile("hardware").lexicon(CatalogIndex.unavailable())


def names_in(text: str) -> Counter[str]:
    """글에 든 영문 이름과 숫자. 말로 적은 것도 표준 표기로 바꿔 셉니다("오공칠공" → "5070")."""
    text = re.sub(r"(?<=\d)[,.](?=\d)", "", text)
    text = re.sub(r"(?<=\d)천(?!\d)", "000", text)
    return Counter(re.findall(r"[a-z]+|\d+", normalize(text, _lexicon()).text.lower()))


@dataclass(frozen=True)
class Melody:
    """0.02초마다 잰 목소리 높이."""

    #: 기본 주파수. 목소리가 아닌 자리는 nan
    hz: np.ndarray
    #: 평균보다 큰 소리가 난 자리
    loud: np.ndarray

    @classmethod
    def of(cls, wav: bytes) -> Melody:
        with wave.open(io.BytesIO(wav), "rb") as audio:
            rate = audio.getframerate()
            data = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(float)
        size, step = rate * 4 // 100, rate // 50
        shortest, longest = rate // 400, rate // 90
        level = np.sqrt((data**2).mean()) if len(data) else 0.0
        starts = range(0, len(data) - size, step)
        hz, loud = np.full(len(starts), np.nan), np.zeros(len(starts), dtype=bool)
        for at, start in enumerate(starts):
            part = data[start : start + size]
            power = np.sqrt((part**2).mean())
            if power <= 0.35 * level:
                continue
            spectrum = np.abs(np.fft.rfft(part - part.mean(), 2 * size)) ** 2
            same = np.fft.irfft(spectrum)[: longest + 1]
            lag = shortest + int(np.argmax(same[shortest:]))
            if same[lag] > 0.5 * same[0] > 0:
                hz[at], loud[at] = rate / lag, power >= level
        return cls(hz, loud)

    def middle(self) -> float:
        """소리가 큰 구간의 가운데값(Hz). 목소리를 못 찾으면 0."""
        return float(np.median(self.hz[self.loud])) if self.loud.any() else 0.0

    def leap(self) -> float:
        """쉬지 않고 읽는 동안 0.4초 안에 가장 많이 오른 정도(반음).

        쉬었다가 높게 시작하는 것과 묻는 말의 끝(마지막 0.5초)이 오르는 것은 자연스러워 세지 않습니다.
        """
        tone, smooth = (12 * np.log2(self.hz)).tolist(), {}
        for at, value in enumerate(tone):
            # 한두 자리는 잘못 재기도 해서 앞뒤 두 자리와 함께 가운데값을 봅니다.
            near = [each for each in tone[max(0, at - 2) : at + 3] if not isnan(each)]
            if not isnan(value) and len(near) >= 3:
                smooth[at] = median(near)
        end, highest = max(smooth, default=0) - 25, 0.0
        for start, low in smooth.items():
            before = start
            for at in range(start + 1, min(start + 20, end) + 1):
                if at in smooth:
                    if at - before > 7:
                        break
                    highest, before = max(highest, smooth[at] - low), at
        return highest


@dataclass
class _Sound:
    wav: bytes
    #: 평소 높이에서 벗어난 정도(반음)
    off: float
    #: 읽다가 한 낱말만 크게 치솟았는지
    sharp: bool
    #: 받아썼을 때 들리지 않은 이름과 숫자. 아직 모르면 None
    lost: int | None = None

    @property
    def good(self) -> bool:
        return self.lost == 0 and not self.sharp and self.off <= CLOSE_SEMITONES

    @property
    def rank(self) -> tuple[int, bool, float]:
        return (1 if self.lost is None else self.lost, self.sharp, self.off)


class _LineLost(SpeechError):
    """연결이 끊기거나 답이 오지 않았습니다. 다시 할 때는 새 연결을 엽니다."""


class RealtimeProvider:
    def __init__(
        self,
        settings: SpeechSettings,
        backup: Provider | None = None,
        listen: Callable[[bytes], str] | None = None,
    ):
        if not settings.openai_key:
            raise SpeechError(503, "서버에 OPENAI_API_KEY 가 없어 음성 합성을 끕니다.")
        self.settings = settings
        self._backup = backup
        ears = OpenAITranscriber(
            replace(load_transcription_settings(), openai_key=settings.openai_key)
        )
        self._listen = listen or (lambda wav: ears.transcribe(wav, "audio/wav", "").text)
        self._usual = USUAL_PITCH_HZ.get(settings.voice)
        self._idle: list[tuple[ClientConnection, float]] = []
        self._lock = threading.Lock()
        self._filling = threading.Lock()
        self._workers = ThreadPoolExecutor(WORKERS, thread_name_prefix="voice-take")

    def _takes(self, text: str) -> int:
        if not self._usual:
            return 1
        return SHORT_TAKES if len(text) < SHORT_CHARS or text in ACK_TEXTS else TAKES

    def billed_chars(self, text: str) -> int:
        """하루 한도에서 뺄 글자. 여러 번 만든 만큼 셉니다."""
        return len(text) * self._takes(text)

    def prepare(self) -> None:
        """열어 둔 연결이 모자라면 뒤에서 채웁니다. 여는 데 걸리는 1초가 다음 문장에 붙지 않습니다."""
        if self._filling.acquire(blocking=False):
            self._workers.submit(self._fill)

    def _fill(self) -> None:
        try:
            with self._lock:
                lines, self._idle = self._idle, []
                for line in lines:
                    if time.monotonic() - line[1] < MAX_AGE_S:
                        self._idle.append(line)
                short = READY_LINES - len(self._idle)
            for line in lines:
                if time.monotonic() - line[1] >= MAX_AGE_S:
                    line[0].close()
            for _ in range(short):
                line = self._open()
                with self._lock:
                    self._idle.append(line)
        except WebSocketException, OSError:
            pass  # 읽을 때 다시 엽니다.
        finally:
            self._filling.release()

    def synthesize(self, text: str) -> bytes:
        try:
            takes = self._takes(text)
            return self._read(text) if takes == 1 else self._best(text, takes)
        except SpeechError:
            if self._backup is None:
                raise
            return self._backup.synthesize(text)

    def _best(self, text: str, takes: int) -> bytes:
        wanted = names_in(text)
        until = time.monotonic() + ANSWER_WITHIN_S
        sounds: list[_Sound] = []
        # 값이 None 이면 만드는 일, 소리면 그 소리를 받아써 보는 일입니다.
        jobs: dict[Future, _Sound | None] = {
            self._workers.submit(self._read, text): None for _ in range(takes)
        }
        while jobs and not any(sound.good for sound in sounds):
            left = max(0.0, until - time.monotonic()) if sounds else None
            done, _ = wait(jobs, timeout=left, return_when=FIRST_COMPLETED)
            if not done:
                break
            for job in done:
                sound = jobs.pop(job)
                if sound is not None:
                    sound.lost = job.result()
                elif job.exception() is not None:
                    continue
                else:
                    sound = self._measured(job.result())
                    sounds.append(sound)
                    if wanted:
                        jobs[self._workers.submit(self._missing, sound.wav, wanted)] = sound
                        continue
                    sound.lost = 0
                until = min(until, time.monotonic() + TAKE_WAIT_S)
        for job in jobs:
            job.cancel()
        if not sounds:
            raise SpeechError(502, "음성 합성에 실패했습니다.")
        return min(sounds, key=lambda sound: sound.rank).wav

    def _measured(self, wav: bytes) -> _Sound:
        melody = Melody.of(wav)
        pitch, off = melody.middle(), float("inf")
        if pitch and self._usual:
            off = abs(12 * float(np.log2(pitch / self._usual)))
        return _Sound(wav, off, melody.leap() > LEAP_SEMITONES)

    def _missing(self, wav: bytes, wanted: Counter[str]) -> int | None:
        try:
            return (wanted - names_in(self._listen(wav))).total()
        except TranscriptionError:
            return None

    def _read(self, text: str) -> bytes:
        """글을 그대로 읽은 소리. 끊겼거나 다르게 읽었으면 한 번 더 합니다."""
        try:
            return self._once(text)
        except _LineLost:
            return self._once(text, fresh=True)
        except SpeechError:
            return self._once(text)

    def _once(self, text: str, *, fresh: bool = False) -> bytes:
        line: tuple[ClientConnection, float] | None = None
        try:
            line = self._open() if fresh else self._take()
            pcm, said = self._ask(line[0], text)
        except (WebSocketException, OSError, EOFError, ValueError, KeyError, TypeError) as exc:
            if line is not None:
                line[0].close()
            raise _LineLost(502, "음성 합성 서버와 연결이 끊겼습니다.") from exc
        with self._lock:
            self._idle.append(line)
        if not pcm or len(pcm) % 2:
            raise SpeechError(502, "음성 합성이 중간에 끊겼습니다.")
        if _plain(said) != _plain(text):
            raise SpeechError(502, "글과 다르게 읽은 음성이라 쓰지 않습니다.")
        return pcm_to_wav(pcm, OPENAI_SAMPLE_RATE)

    def _take(self) -> tuple[ClientConnection, float]:
        while True:
            with self._lock:
                line = self._idle.pop() if self._idle else None
            if line is None:
                return self._open()
            if time.monotonic() - line[1] < MAX_AGE_S:
                return line
            self._workers.submit(line[0].close)

    def _open(self) -> tuple[ClientConnection, float]:
        socket = connect(
            f"{REALTIME_URL}?model={self.settings.model}",
            additional_headers={"Authorization": f"Bearer {self.settings.openai_key}"},
            open_timeout=OPEN_TIMEOUT_S,
            close_timeout=1,
            max_size=MAX_AUDIO_BYTES,
            legacy=True,
        )
        return socket, time.monotonic()

    def _ask(self, socket: ClientConnection, text: str) -> tuple[bytes, str]:
        response = {
            # 대화에 쌓지 않습니다. 앞에서 읽은 글과 섞이지 않고, 연결을 여러 상담이 돌려 씁니다.
            "conversation": "none",
            "input": [],
            "output_modalities": ["audio"],
            "instructions": self.settings.instructions + READ_ALOUD + to_read(text),
            "audio": {
                "output": {
                    "voice": self.settings.voice,
                    "format": {"type": "audio/pcm", "rate": OPENAI_SAMPLE_RATE},
                }
            },
            "reasoning": {"effort": "minimal"},
        }
        until = time.monotonic() + READ_TIMEOUT_S
        socket.send(
            json.dumps({"type": "response.create", "response": response}, ensure_ascii=False)
        )
        pcm, said = bytearray(), ""
        while True:
            left = until - time.monotonic()
            if left <= 0:
                raise TimeoutError
            event = json.loads(socket.recv(timeout=left))
            kind = event["type"]
            if kind == "response.output_audio.delta":
                pcm += base64.b64decode(event["delta"])
                if len(pcm) > MAX_AUDIO_BYTES:
                    raise ValueError("음성이 너무 깁니다")
            elif kind == "response.output_audio_transcript.done":
                said = event["transcript"]
            elif kind == "error":
                raise ValueError("요청이 거절됐습니다")
            elif kind == "response.done":
                if event["response"].get("status") != "completed":
                    raise ValueError("읽기를 끝내지 못했습니다")
                return bytes(pcm), said
