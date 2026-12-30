"""새 음성 모델(Realtime) 공급자. 외부 네트워크 없이 이 컴퓨터에 띄운 가짜 서버로만 봅니다."""

import base64
import contextlib
import io
import json
import threading
import time
import wave
from dataclasses import replace

import numpy as np
import pytest
from websockets.sync.server import serve

from app.voice import realtime
from app.voice.realtime import Melody, RealtimeProvider, names_in, to_read
from app.voice.speech import (
    ACK_TEXTS,
    OpenAIProvider,
    SpeechError,
    SpeechService,
    SpeechSettings,
    make_provider,
    pcm_to_wav,
)
from app.voice.transcription import TranscriptionError
from app.voice.usage import BudgetExceeded, MemoryLedger

LONG = "사무용이면 칠십만 원대로도 충분해요. 문서 작업은 답답하지 않으실 거예요."
SHORT = "네, 확인할게요."


def _tone(hz: float, seconds: float = 0.3) -> bytes:
    at = np.arange(int(24_000 * seconds)) / 24_000
    return (np.sin(2 * np.pi * hz * at) * 9000).astype("<i2").tobytes()


def pitch_hz(wav: bytes) -> float:
    return Melody.of(wav).middle()


class FakeRealtime:
    """요청이 올 때마다 steps 를 하나씩 따릅니다. 다 쓰면 마지막 것을 되풀이합니다."""

    def __init__(self, *steps: dict):
        self.steps = list(steps) or [{}]
        self.asked: list[dict] = []
        self.paths: list[str] = []
        self.keys: list[str] = []
        self._lock = threading.Lock()
        self.server = serve(self._talk, "127.0.0.1", 0)
        self.url = f"ws://127.0.0.1:{self.server.socket.getsockname()[1]}/v1/realtime"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        with contextlib.suppress(OSError):  # Windows 는 기다리던 소켓을 닫으면 오류를 냅니다.
            self.server.serve_forever()

    def _talk(self, line):
        self.paths.append(line.request.path)
        self.keys.append(line.request.headers["Authorization"])
        line.send(json.dumps({"type": "session.created"}))
        for message in line:
            body = json.loads(message)["response"]
            with self._lock:
                self.asked.append(body)
                step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
            time.sleep(step.get("wait", 0))
            if step.get("cut"):
                line.close()
                return
            if step.get("refuse"):
                line.send(json.dumps({"type": "error", "error": {"message": "no"}}))
                continue
            sound = base64.b64encode(step.get("sound") or _tone(step.get("hz", 210))).decode()
            said = step.get("said") or body["instructions"].rsplit("글: ", 1)[1]
            for event in (
                {"type": "response.output_audio.delta", "delta": sound},
                {"type": "response.output_audio_transcript.done", "transcript": said},
                {"type": "response.done", "response": {"status": step.get("status", "completed")}},
            ):
                line.send(json.dumps(event))


@pytest.fixture
def fake(monkeypatch):
    running = []

    def start(*steps: dict) -> FakeRealtime:
        server = FakeRealtime(*steps)
        running.append(server)
        monkeypatch.setattr(realtime, "REALTIME_URL", server.url)
        # 느린 컴퓨터에서도 만든 것을 모두 보고 고르게 합니다.
        monkeypatch.setattr(realtime, "TAKE_WAIT_S", 5)
        monkeypatch.setattr(realtime, "ANSWER_WITHIN_S", 10)
        return server

    yield start
    for server in running:
        server.server.shutdown()


class Backup:
    def __init__(self):
        self.calls: list[str] = []

    def synthesize(self, text: str) -> bytes:
        self.calls.append(text)
        return pcm_to_wav(_tone(120), 24_000)


def _provider(voice="marin", backup=None, listen=lambda _wav: LONG) -> RealtimeProvider:
    """marin 은 평소 높이를 재지 않은 목소리라 한 번만 만듭니다."""
    settings = SpeechSettings(
        provider="openai", model="gpt-realtime-2.1-mini", voice=voice, openai_key="sk-test"
    )
    return RealtimeProvider(settings, backup, listen)


def test_reads_the_text_as_it_is_and_keeps_the_line(fake):
    server = fake()
    provider = _provider()
    audio = provider.synthesize("나머지는 제가 맞춰 드릴게요. 편하게 말씀해 주세요.")
    provider.synthesize(LONG)

    with wave.open(io.BytesIO(audio)) as out:
        assert (out.getframerate(), out.getnframes()) == (24_000, 7200)
    assert server.paths == ["/v1/realtime?model=gpt-realtime-2.1-mini"]
    assert server.keys == ["Bearer sk-test"]
    first = server.asked[0]
    assert first["instructions"].endswith("글: 나머지는 제가 맞춰 드릴께요. 편하게 말씀해 주세요.")
    assert first["audio"]["output"]["voice"] == "marin"
    assert (first["conversation"], first["input"]) == ("none", [])


def test_different_words_are_read_again_on_the_same_line(fake):
    server = fake({"said": "사무용이면 팔십만 원대예요.", "hz": 300}, {"hz": 210})
    assert pitch_hz(_provider().synthesize(LONG)) == pytest.approx(210, abs=3)
    assert (len(server.asked), len(server.paths)) == (2, 1)


@pytest.mark.parametrize(
    "said",
    [
        "사무용이면 칠십만 원대로도 충분해요 문서 작업은 답답하지 않으실 꺼예요",
        "사무용이면 칠십만 원대로도 충분해요! 문서 작업은, 답답하지 않으실 거예요.",
    ],
)
def test_marks_and_tense_endings_are_not_different_words(fake, said):
    server = fake({"said": said})
    _provider().synthesize(LONG)
    assert len(server.asked) == 1


@pytest.mark.parametrize(
    "step", [{"said": "다른 말"}, {"cut": True}, {"refuse": True}, {"status": "failed"}]
)
def test_two_failures_go_to_the_backup_voice(fake, step):
    server = fake(step)
    backup = Backup()
    assert pitch_hz(_provider(backup=backup).synthesize(LONG)) == pytest.approx(120, abs=3)
    assert (backup.calls, len(server.asked)) == ([LONG], 2)

    with pytest.raises(SpeechError) as caught:
        _provider().synthesize(LONG)
    assert caught.value.status == 502


def test_a_lost_line_is_opened_again(fake):
    server = fake({}, {"cut": True}, {})
    provider = _provider()
    provider.synthesize(LONG)
    provider.synthesize(LONG)
    assert (len(server.asked), len(server.paths)) == (3, 2)


def test_an_old_line_is_not_used(fake, monkeypatch):
    server = fake()
    monkeypatch.setattr(realtime, "MAX_AGE_S", 0)
    provider = _provider()
    provider.synthesize(LONG)
    provider.synthesize(LONG)
    assert len(server.paths) == 2


def test_lines_are_opened_before_reading(fake):
    server = fake()
    provider = _provider()
    provider.prepare()
    _until(lambda: len(provider._idle) == realtime.READY_LINES)
    provider.synthesize(LONG)
    provider.prepare()
    _until(lambda: not provider._filling.locked())
    assert len(server.paths) == realtime.READY_LINES


def test_old_lines_are_replaced_before_reading(fake, monkeypatch):
    server = fake()
    provider = _provider()
    provider.synthesize(LONG)
    old = provider._idle[0]
    monkeypatch.setattr(realtime, "READY_LINES", 1)
    monkeypatch.setattr(realtime, "MAX_AGE_S", time.monotonic() - old[1])
    provider.prepare()
    _until(lambda: not provider._filling.locked())
    assert (len(server.paths), len(provider._idle)) == (2, 1)
    assert provider._idle[0] is not old


def test_preparing_without_a_server_is_quiet(monkeypatch):
    monkeypatch.setattr(realtime, "REALTIME_URL", "ws://127.0.0.1:9/v1/realtime")
    monkeypatch.setattr(realtime, "OPEN_TIMEOUT_S", 0.3)
    provider = _provider()
    provider.prepare()
    _until(lambda: not provider._filling.locked())
    assert provider._idle == []


def test_no_server_goes_to_the_backup_voice(monkeypatch):
    monkeypatch.setattr(realtime, "REALTIME_URL", "ws://127.0.0.1:9/v1/realtime")
    monkeypatch.setattr(realtime, "OPEN_TIMEOUT_S", 0.5)
    backup = Backup()
    _provider(backup=backup).synthesize(LONG)
    assert backup.calls == [LONG]


def test_the_sound_closest_to_the_usual_pitch_is_used(fake):
    fake({"hz": 290}, {"hz": 180}, {"hz": 214}, {"hz": 255})
    assert pitch_hz(_provider("sage").synthesize(SHORT)) == pytest.approx(214, abs=3)


def test_one_failed_take_does_not_spoil_the_others(fake):
    fake({"said": "다른 말"}, {"said": "다른 말"}, {"said": "다른 말"}, {"hz": 214})
    backup = Backup()
    assert pitch_hz(_provider("sage", backup).synthesize(SHORT)) == pytest.approx(214, abs=3)
    assert backup.calls == []


def test_heard_numbers_come_before_the_pitch(fake):
    fake({"hz": 212}, {"hz": 240}, {"hz": 180})

    def listen(wav: bytes) -> str:
        return LONG if pitch_hz(wav) > 230 else LONG.replace("칠십만", "팔십만")

    chosen = _provider("sage", listen=listen).synthesize(LONG)
    assert pitch_hz(chosen) == pytest.approx(240, abs=3)


def test_the_closest_pitch_is_used_when_nothing_can_be_checked(fake):
    fake({"hz": 240}, {"hz": 180}, {"hz": 212})

    def listen(_wav: bytes) -> str:
        raise TranscriptionError(502, "안 됨")

    chosen = _provider("sage", listen=listen).synthesize(LONG)
    assert pitch_hz(chosen) == pytest.approx(212, abs=3)


def test_a_sound_with_one_leaping_word_is_put_off(fake):
    leaping = _tone(170, 0.4) + _tone(380, 0.2) + _tone(210, 1.2)
    fake({"sound": leaping}, {"hz": 240})
    assert pitch_hz(_provider("sage").synthesize(LONG)) == pytest.approx(240, abs=4)
    # 모두 치솟았으면 그 가운데 하나를 씁니다.
    fake({"sound": leaping})
    assert pitch_hz(_provider("sage").synthesize(LONG)) == pytest.approx(210, abs=3)


def test_text_without_names_is_not_transcribed(fake):
    fake()
    heard = []
    _provider("sage", listen=lambda wav: heard.append(wav) or "").synthesize(SHORT)
    assert heard == []


def test_a_good_sound_does_not_wait_for_slow_takes(fake):
    fake({"hz": 210}, {"wait": 2})
    begin = time.monotonic()
    _provider("sage").synthesize(LONG)
    assert time.monotonic() - begin < 1.8


def test_an_unchecked_sound_is_used_when_time_is_up(fake, monkeypatch):
    fake()
    monkeypatch.setattr(realtime, "ANSWER_WITHIN_S", 0.3)
    begin = time.monotonic()
    audio = _provider("sage", listen=lambda _wav: time.sleep(2) or LONG).synthesize(LONG)
    assert time.monotonic() - begin < 1.8
    assert pitch_hz(audio) == pytest.approx(210, abs=3)


def test_the_daily_limit_counts_every_take():
    sage, other = _provider("sage"), _provider("marin")
    fixed = max(ACK_TEXTS, key=len)
    assert sage.billed_chars(SHORT) == len(SHORT) * 4
    assert sage.billed_chars(fixed) == len(fixed) * 4
    assert sage.billed_chars(LONG) == len(LONG) * 3
    assert other.billed_chars(SHORT) == len(SHORT)

    ledger = MemoryLedger(daily_chars=1000, total_chars=1000)
    sage.synthesize = lambda _text: pcm_to_wav(_tone(210), 24_000)
    SpeechService(sage.settings, sage, ledger).synthesize(LONG)
    ledger.reserve(1000 - len(LONG) * 3)
    with pytest.raises(BudgetExceeded):
        ledger.reserve(1)


@pytest.mark.parametrize(
    ("written", "sent"),
    [
        ("알엑스 구공육공 엑스티예요.", "알엑스 구공 육공 엑스티예요."),
        ("알티엑스 오공칠공이 좋아요.", "알티엑스 오공 칠공이 좋아요."),
        ("코어 아이파이브 일사사공공 에프", "코어 아이파이브 일사 사공공 에프"),
        ("비 육오공이 맞을 거예요.", "비 육오공이 맞을 꺼예요."),
        ("이육오 케이, 사이사이, 이사일은", "이육오 케이, 사이사이, 이사일은"),
        ("백팔만 구천 원이에요.", "백팔만 구천 원이에요."),
    ],
)
def test_model_numbers_are_sent_in_pairs(written, sent):
    assert to_read(written) == sent


@pytest.mark.parametrize(
    ("sent", "heard"),
    [
        ("알티엑스 오공칠공 티아이는 백팔만 구천 원이에요.", "RTX 5070Ti는 108만 9천 원이에요."),
        ("칠천 원이에요.", "7,000원이에요."),
        ("팔백오십 와트 파워예요.", "850W 파워에요."),
        ("네, 알겠어요.", "네 알겠어요"),
    ],
)
def test_nothing_is_lost_however_it_is_written(sent, heard):
    assert not names_in(sent) - names_in(heard)


def test_a_wrong_number_or_name_is_lost():
    lost = names_in("알티엑스 오공칠공 티아이예요.") - names_in("ITX 5080 Ti예요.")
    assert lost == {"rtx": 1, "5070": 1}


def test_pitch_of_a_tone_and_of_silence():
    assert pitch_hz(pcm_to_wav(_tone(210), 24_000)) == pytest.approx(210, abs=3)
    assert pitch_hz(pcm_to_wav(b"\x00\x00" * 2400, 24_000)) == 0


@pytest.mark.parametrize(
    ("sound", "semitones"),
    [
        (_tone(210, 2.0), 0),
        (_tone(170, 0.8) + _tone(380, 0.2) + _tone(210, 1.0), 13.9),
        # 묻는 말의 끝이 올라가는 것과, 쉬었다가 높게 시작하는 것은 세지 않습니다.
        (_tone(170, 1.0) + _tone(380, 0.3), 0),
        (_tone(170, 1.0) + b"\x00\x00" * 7200 + _tone(380, 1.0), 0),
        (b"\x00\x00" * 24_000, 0),
    ],
)
def test_leap_is_the_steepest_rise_inside_a_phrase(sound, semitones):
    assert Melody.of(pcm_to_wav(sound, 24_000)).leap() == pytest.approx(semitones, abs=0.6)


def test_the_model_name_picks_the_provider():
    settings = SpeechSettings(provider="openai", openai_key="sk-test")
    assert (settings.model, settings.voice) == ("gpt-4o-mini-tts", "marin")
    assert type(make_provider(settings)) is OpenAIProvider
    provider = make_provider(replace(settings, model="gpt-realtime-2.1-mini", voice="sage"))
    assert isinstance(provider, RealtimeProvider)
    assert (provider._backup.settings.model, provider._backup.settings.voice) == (
        "gpt-4o-mini-tts",
        "sage",
    )
    with pytest.raises(SpeechError):
        make_provider(SpeechSettings(provider="openai"))


def _until(ready) -> None:
    limit = time.monotonic() + 5
    while not ready() and time.monotonic() < limit:
        time.sleep(0.01)
    assert ready()


def test_fixed_phrases_are_made_ahead_once():
    settings = SpeechSettings(provider="openai")
    picky, prepared = Backup(), []
    picky.prepare = lambda: prepared.append(1)
    service = SpeechService(settings, picky, MemoryLedger(daily_chars=9999, total_chars=9999))
    service.warm()
    service.warm()
    _until(lambda: all(service.cached(text) for text in ACK_TEXTS))
    assert sorted(picky.calls) == sorted(ACK_TEXTS)
    assert len(prepared) == 2

    plain = Backup()
    SpeechService(settings, plain, MemoryLedger(daily_chars=9999, total_chars=9999)).warm()
    time.sleep(0.05)
    assert plain.calls == []
