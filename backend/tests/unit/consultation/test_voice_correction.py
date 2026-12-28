"""받아쓴 글 교정 경로. 외부 네트워크 없이 가짜 교정기만 씁니다."""

import threading

from fastapi.testclient import TestClient

from app.main import create_app
from app.voice.correction import (
    CorrectionFailed,
    CorrectionService,
    CorrectionSettings,
    acceptable,
    load_correction_settings,
)
from app.voice.speech import SpeechService, SpeechSettings


class FakeCorrector:
    def __init__(self, reply=None, error=None, gate=None):
        self.reply = reply
        self.error = error
        self.gate = gate
        self.calls: list[tuple[str, str]] = []

    def correct(self, text, terms):
        self.calls.append((text, terms))
        if self.gate is not None:
            self.gate.wait(5)
        if self.error is not None:
            raise self.error
        return self.reply(text) if callable(self.reply) else self.reply


def _service(provider, **settings) -> CorrectionService:
    return CorrectionService(CorrectionSettings(provider="openai", **settings), provider)


def _client(service: CorrectionService):
    app = create_app()
    app.state.speech = SpeechService(SpeechSettings(), None, None)
    app.state.correction = service
    client = TestClient(app)
    session_id = client.post("/api/pc-consult/sessions").json()["session_id"]
    return client, f"/api/pc-consult/sessions/{session_id}"


def test_route_returns_the_corrected_text():
    fake = FakeCorrector(reply="고성능 게이밍 피씨 맞춰 줘")
    client, base = _client(_service(fake))
    response = client.post(
        base + "/transcript-correction", json={"text": "보성능 게이밍 피씨 맞춰 줘"}
    )
    assert response.status_code == 200
    assert response.json() == {"text": "고성능 게이밍 피씨 맞춰 줘", "corrected": True}
    # 하드웨어 용어가 함께 갑니다.
    assert "라이젠" in fake.calls[0][1]


def test_disabled_returns_the_text_unchanged_and_status_says_so():
    client, base = _client(CorrectionService(CorrectionSettings(), None))
    response = client.post(base + "/transcript-correction", json={"text": " 보성능  피씨 "})
    assert response.json() == {"text": "보성능 피씨", "corrected": False}
    assert client.get(base + "/speech").json()["correction"] is False


def test_status_reports_correction_when_enabled():
    client, base = _client(_service(FakeCorrector(reply="x")))
    assert client.get(base + "/speech").json()["correction"] is True


def test_unknown_session_is_404():
    client, _ = _client(_service(FakeCorrector(reply="x")))
    response = client.post(
        "/api/pc-consult/sessions/none/transcript-correction", json={"text": "안녕"}
    )
    assert response.status_code == 404


def test_blank_and_too_long_text_are_rejected():
    client, base = _client(_service(FakeCorrector(reply="x")))
    assert client.post(base + "/transcript-correction", json={"text": "  "}).status_code == 422
    assert (
        client.post(base + "/transcript-correction", json={"text": "가" * 501}).status_code == 422
    )


def test_changed_numbers_fall_back_to_the_original():
    service = _service(FakeCorrector(reply="RTX 3070 Ti 들어간 걸로"))
    result = service.correct("s", "알티엑스 오공칠공 티아이 들어간 걸로", "")
    assert (result.text, result.corrected) == ("알티엑스 오공칠공 티아이 들어간 걸로", False)
    service = _service(FakeCorrector(reply="예산 300만 원으로 바꿔 줘"))
    assert service.correct("s", "예산 200만 원으로 바꿔 줘", "").corrected is False


def test_large_length_change_falls_back_to_the_original():
    service = _service(FakeCorrector(reply="고성능 게이밍 피씨를 추천해 드리면 이렇습니다 첫째로"))
    assert service.correct("s", "보성능 피씨", "").corrected is False


def test_provider_failure_falls_back_to_the_original():
    service = _service(FakeCorrector(error=CorrectionFailed("timeout")))
    result = service.correct("s", "보성능 피씨", "")
    assert (result.text, result.corrected) == ("보성능 피씨", False)


def test_rate_limit_falls_back_to_the_original():
    fake = FakeCorrector(reply=lambda text: text.replace("보", "고"))
    service = _service(fake)
    results = [service.correct("s", "보성능 피씨", "").corrected for _ in range(21)]
    assert results[:20] == [True] * 20
    assert results[20] is False
    assert len(fake.calls) == 20


def test_short_requests_still_cost_the_instructions_sent_with_them():
    fake = FakeCorrector(reply=lambda text: text)
    service = _service(fake, daily_chars=6_000)
    assert service.meter.session_bytes == 600
    for _ in range(5):
        assert service.correct("s", "가", "").text == "가"
    assert len(fake.calls) == 3  # 한 글자라도 200자로 셉니다.


def test_busy_slots_fall_back_without_waiting_long():
    gate = threading.Event()
    fake = FakeCorrector(reply="고성능", gate=gate)
    service = CorrectionService(
        CorrectionSettings(provider="openai"), fake, concurrency=1, slot_wait=0.05
    )
    worker = threading.Thread(target=service.correct, args=("s", "보성능", ""))
    worker.start()
    try:
        assert service.correct("s", "보성능", "").corrected is False
    finally:
        gate.set()
        worker.join(5)


def test_acceptable_rules():
    assert acceptable("보성능 게이밍 피씨", "고성능 게이밍 피씨")
    assert acceptable("라데옹 7800 XT", "라데온 7800 XT")
    assert not acceptable("라데옹 7800 XT", "라데온 7900 XT")
    assert not acceptable("보성능", "")
    assert not acceptable("보성능", "고성능\n추천")


def test_spoken_numbers_count_as_numbers():
    # 실제로 있었던 교정 결과(2026-12-01 평가): 한글로 읽은 모델 번호를 지우거나 바꿨습니다.
    assert not acceptable("알티엑스 오공팔공 티아이 나왔어요", "알티엑스 오팔공 티아이 나왔어요")
    assert not acceptable("이백만 원으로 오공칠공 티아이", "이백만 원으로 알티엑스 티아이")
    assert not acceptable("예산 백오십만 원", "예산 150만 원")
    assert acceptable("알티엑스 오공칠공 보성능", "알티엑스 오공칠공 고성능")


def test_settings_default_off_and_read_env(monkeypatch):
    monkeypatch.delenv("BUILDWISE_STT_CORRECTION", raising=False)
    monkeypatch.setattr("app.voice.correction.dotenv_values", lambda *_, **__: {})
    assert load_correction_settings().provider == "none"
    monkeypatch.setenv("BUILDWISE_STT_CORRECTION", "openai")
    monkeypatch.setenv("BUILDWISE_STT_CORRECTION_MODEL", "gpt-4.1-mini")
    settings = load_correction_settings()
    assert (settings.provider, settings.model) == ("openai", "gpt-4.1-mini")
