"""서버 받아쓰기(누르고 말하기) 경로와 읽기 사용량 메모리 원장. 외부 네트워크 없이 가짜 공급자만 씁니다."""

import threading
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.voice.profile import voice_profile
from app.voice.speech import ACK_TEXTS, SpeechService, SpeechSettings, load_settings
from app.voice.transcription import (
    MAX_AUDIO_BYTES,
    OpenAITranscriber,
    TranscriptionError,
    TranscriptionMeter,
    TranscriptionService,
    TranscriptionSettings,
    _multipart,
    load_transcription_settings,
)
from app.voice.usage import KST, BudgetExceeded, MemoryLedger

AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 2_000  # webm 머리 4바이트 + 빈 바이트(가짜)


class FakeTranscriber:
    def __init__(self, text="RTX 5070 으로 견적 보여 줘", error=None, gate=None):
        self.text = text
        self.error = error
        self.gate = gate
        self.calls: list[tuple[int, str, str]] = []

    def transcribe(self, audio, content_type, hint):
        self.calls.append((len(audio), content_type, hint))
        if self.gate is not None:
            self.gate.wait(5)
        if self.error is not None:
            raise self.error
        return self.text


def _client(service: TranscriptionService | None):
    app = create_app()
    app.state.speech = SpeechService(SpeechSettings(), None, None)
    if service is not None:
        app.state.transcription = service
    client = TestClient(app)
    session_id = client.post("/api/pc-consult/sessions").json()["session_id"]
    return client, f"/api/pc-consult/sessions/{session_id}", app


def _service(provider, *, daily_bytes=10_000_000) -> TranscriptionService:
    return TranscriptionService(
        TranscriptionSettings(provider="openai", daily_bytes=daily_bytes), provider
    )


def test_status_reports_transcription_only_when_enabled():
    client, base, _ = _client(TranscriptionService(TranscriptionSettings(), None))
    assert client.get(base + "/speech").json()["transcription"] is False
    client, base, _ = _client(_service(FakeTranscriber()))
    assert client.get(base + "/speech").json()["transcription"] is True


@pytest.mark.parametrize("domain", ["hardware", "interior"])
def test_silence_that_returns_the_hint_becomes_empty_text(domain):
    # 말없이 버튼을 눌렀다 떼면 모델이 힌트를 그대로 돌려줍니다(2026-12-27 무음과 잡음 18건 모두).
    hint = voice_profile(domain).transcription_hint()
    for heard in (hint, hint.rstrip("."), hint.split(".")[0]):
        service = _service(FakeTranscriber(text=heard))
        assert service.transcribe("a", AUDIO, "audio/webm", hint) == ""
    for spoken in ("RTX 5070 Ti 주세요", "칼락스 선반이요", "PC 부품 상담 받고 싶어요"):
        service = _service(FakeTranscriber(text=spoken))
        assert service.transcribe("a", AUDIO, "audio/webm", hint) == spoken


def test_transcribes_audio_once_without_keeping_it():
    provider = FakeTranscriber()
    client, base, app = _client(_service(provider))
    response = client.post(
        base + "/transcription", content=AUDIO, headers={"Content-Type": "audio/webm;codecs=opus"}
    )
    assert response.status_code == 200
    assert response.json() == {"text": "RTX 5070 으로 견적 보여 줘"}
    size, content_type, hint = provider.calls[0]
    assert (size, content_type) == (len(AUDIO), "audio/webm")
    assert "RTX" in hint  # 도메인 용어 힌트(하드웨어 프로필)가 같이 갑니다
    # 받은 소리는 세션에도 앱 상태에도 남지 않습니다.
    session = next(iter(app.state.pc_sessions._items.values()))
    kept = [*vars(session).values(), *vars(app.state.transcription).values()]
    assert not any(isinstance(value, bytes | bytearray) for value in kept)
    assert not any(message.content for message in session.messages)  # 상담 기록에도 안 남깁니다


def test_requires_the_session_cookie():
    client, base, _ = _client(_service(FakeTranscriber()))
    client.cookies.clear()
    response = client.post(
        base + "/transcription", content=AUDIO, headers={"Content-Type": "audio/webm"}
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("headers", "body", "status"),
    [
        ({"Content-Type": "text/plain"}, AUDIO, 415),
        ({"Content-Type": "audio/webm"}, b"", 422),
        ({"Content-Type": "audio/webm"}, b"\x00" * (MAX_AUDIO_BYTES + 1), 413),
    ],
)
def test_rejects_bad_audio_before_calling_the_provider(headers, body, status):
    provider = FakeTranscriber()
    client, base, _ = _client(_service(provider))
    assert client.post(base + "/transcription", content=body, headers=headers).status_code == status
    assert provider.calls == []


def test_disabled_or_failing_provider_maps_to_503_and_502():
    client, base, _ = _client(TranscriptionService(TranscriptionSettings(), None))
    headers = {"Content-Type": "audio/webm"}
    assert client.post(base + "/transcription", content=AUDIO, headers=headers).status_code == 503
    failing = FakeTranscriber(error=TranscriptionError(502, "받아쓰기 요청이 실패했습니다."))
    client, base, _ = _client(_service(failing))
    response = client.post(base + "/transcription", content=AUDIO, headers=headers)
    assert response.status_code == 502
    assert "받아쓰기" in response.json()["detail"]


def test_session_rate_and_daily_bytes_limits():
    meter = TranscriptionMeter(daily_bytes=5_000, per_minute=2, clock=lambda: 100.0)
    meter.charge("a", 1_000)
    meter.charge("a", 1_000)
    with pytest.raises(BudgetExceeded):
        meter.charge("a", 1_000)  # 1분에 2번까지
    with pytest.raises(BudgetExceeded):
        meter.charge("b", 3_500)  # 하루 바이트 상한
    meter.charge("b", 3_000)


def test_one_session_cannot_spend_the_whole_day():
    meter = TranscriptionMeter(
        daily_bytes=10_000, per_minute=100, session_bytes=3_000, clock=lambda: 100.0
    )
    meter.charge("a", 2_000)
    with pytest.raises(BudgetExceeded):
        meter.charge("a", 1_500)  # 세션 몫
    meter.charge("a", 1_000)
    meter.charge("b", 3_000)
    meter.charge("c", 3_000)
    with pytest.raises(BudgetExceeded):
        meter.charge("d", 1_500)  # 서버 하루 한도(9,000 + 1,500)


def test_service_gives_each_session_a_tenth_of_the_day():
    service = _service(FakeTranscriber(), daily_bytes=60_000_000)
    assert service.meter.session_bytes == 6_000_000
    small = _service(FakeTranscriber(), daily_bytes=1_000_000)
    assert small.meter.session_bytes == MAX_AUDIO_BYTES


def test_rate_limit_returns_429_with_retry_after():
    service = _service(FakeTranscriber())
    service.meter = TranscriptionMeter(daily_bytes=10_000_000, per_minute=1)
    client, base, _ = _client(service)
    headers = {"Content-Type": "audio/webm"}
    assert client.post(base + "/transcription", content=AUDIO, headers=headers).status_code == 200
    limited = client.post(base + "/transcription", content=AUDIO, headers=headers)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


def test_congestion_returns_503_without_spending_budget():
    gate = threading.Event()
    provider = FakeTranscriber(gate=gate)
    service = TranscriptionService(
        TranscriptionSettings(provider="openai"), provider, concurrency=1, slot_wait=0.05
    )
    worker = threading.Thread(target=service.transcribe, args=("a", AUDIO, "audio/webm", ""))
    worker.start()
    try:
        while not provider.calls:
            pass
        with pytest.raises(TranscriptionError) as error:
            service.transcribe("b", AUDIO, "audio/webm", "")
        assert error.value.status == 503
        assert service.meter._days.get(datetime.now(KST).date().isoformat()) == len(AUDIO)
    finally:
        gate.set()
        worker.join()


def test_multipart_carries_model_language_and_file():
    body, content_type = _multipart({"model": "m", "language": "ko"}, b"abc", "audio/ogg")
    boundary = content_type.split("boundary=")[1]
    assert body.startswith(f"--{boundary}\r\n".encode())
    assert b'name="language"\r\n\r\nko' in body
    assert b'filename="speech.ogg"\r\nContent-Type: audio/ogg\r\n\r\nabc\r\n' in body
    assert body.endswith(f"--{boundary}--\r\n".encode())


def test_missing_key_or_default_settings_turn_transcription_off(monkeypatch):
    monkeypatch.delenv("BUILDWISE_STT_PROVIDER", raising=False)
    assert load_transcription_settings().provider in {"none", "openai"}
    with pytest.raises(TranscriptionError):
        OpenAITranscriber(TranscriptionSettings(provider="openai", openai_key=""))
    service = TranscriptionService.from_settings(TranscriptionSettings(provider="openai"))
    assert service.enabled is False


# --- 읽기 사용량 메모리 원장 ---------------------------------------------------------------------


def test_memory_ledger_is_the_default_and_keeps_daily_and_total_limits(monkeypatch):
    monkeypatch.delenv("BUILDWISE_TTS_USAGE_DB", raising=False)
    monkeypatch.setenv("BUILDWISE_TTS_USAGE_DB", "")
    assert load_settings().usage_db is None
    day = [datetime(2026, 12, 1, 23, 0, tzinfo=KST)]
    ledger = MemoryLedger(daily_chars=100, total_chars=150, now=lambda: day[0])
    ledger.reserve(90)
    with pytest.raises(BudgetExceeded):
        ledger.reserve(20)
    day[0] += timedelta(hours=2)
    ledger.reserve(50)
    assert ledger.used() == (50, 140)
    with pytest.raises(BudgetExceeded):
        ledger.reserve(20)  # 누적 150 넘음


def test_service_uses_memory_ledger_without_a_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    service = SpeechService.from_settings(
        SpeechSettings(provider="openai", openai_key="test", usage_db=None)
    )
    assert isinstance(service.ledger, MemoryLedger)
    assert list(tmp_path.iterdir()) == []


def test_waiting_phrases_are_fixed_texts_for_sessions_without_answers():
    # 진행 안내는 두 문장을 따로 읽습니다. 첫 문장 사이에 답이 오면 둘째 문장은 읽지 않습니다.
    assert "아직 답을 만들고 있어요." in ACK_TEXTS
    assert "조금만 기다려 주세요." in ACK_TEXTS
    assert "답이 많이 늦어지고 있어요. 답이 오면 화면에 글로 보여 드릴게요." in ACK_TEXTS
    assert "그럼 모델 이름을 한 번 더 말씀해 주시거나, 아래 입력칸에 적어 주세요." in ACK_TEXTS
    # 답을 기다리는 동안 취소, 새 질문, 인사에 화면이 바로 하는 말(프론트 voiceState.ts 와 같은 글).
    assert "네, 앞 답은 읽지 않을게요." in ACK_TEXTS
    assert "네, 이어서 볼게요." in ACK_TEXTS
    assert "천만에요. 더 궁금한 게 있으면 말씀해 주세요." in ACK_TEXTS
