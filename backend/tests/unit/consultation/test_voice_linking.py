"""상품 연결: 카탈로그에 정확히 하나일 때만 확정하고, 없으면 묻습니다. 숫자는 비슷하다고 고치지 않습니다."""

import threading

from fastapi.testclient import TestClient

from app.domains.hardware.pc_consultation import voice_lexicon
from app.main import create_app
from app.voice.check import check_transcript
from app.voice.correction import CorrectionService, CorrectionSettings
from app.voice.linking import CatalogIndex
from app.voice.profile import VoiceProfile, voice_profile
from app.voice.speech import SpeechService, SpeechSettings
from app.voice.usage import SessionMeter

GPUS = (
    "GeForce RTX 5070",
    "GeForce RTX 5070 Ti",
    "GeForce RTX 5060 Ti",
    "GeForce RTX 5080",
    "GeForce RTX 5090",
    "GeForce RTX 3060 12GB",
    "GeForce RTX 3060 8GB",
    "Radeon RX 7600",
    "Radeon RX 9070 XT",
    "Arc B580",
)
CPUS = ("Ryzen 7 9800X3D", "Ryzen 7 9700X", "Ryzen 9 9900X", "Ryzen 5 7600", "Core i7-14700KF")


def _index(company_id: int = 1) -> CatalogIndex:
    families = [voice_lexicon.gpu_family(n) for n in GPUS]
    families += [voice_lexicon.cpu_family(n) for n in CPUS]
    return CatalogIndex(families, company_id=company_id)


def _profile(index: CatalogIndex | None = None) -> VoiceProfile:
    base = voice_profile("hardware")
    fixed = index or _index()
    return VoiceProfile(
        domain=base.domain,
        version=base.version,
        catalog=lambda company_id: fixed,
        lexicon=base.lexicon,
        extract=base.extract,
        reading=base.reading,
        transcription_hint=base.transcription_hint,
        correction_terms=base.correction_terms,
    )


def check(text: str, **kwargs):
    return check_transcript(text, _profile(), 1, mode="off", **kwargs)


def test_unique_family_is_linked_and_written_in_catalog_spelling():
    result = check("오천칠십 그래픽카드 가격 얼마예요")
    assert result.confirm is None
    assert [m.status for m in result.linked] == ["linked"]
    assert result.text == "RTX 5070 그래픽카드 가격 얼마예요"


def test_suffix_decides_the_family():
    result = check("오공칠공이랑 오공칠공 티아이 차이")
    assert [m.families[0].name for m in result.linked] == [
        "GeForce RTX 5070",
        "GeForce RTX 5070 Ti",
    ]


def test_memory_variants_are_shown_not_chosen():
    result = check("삼공육공 중고도 괜찮아요")
    assert result.confirm is None
    assert result.linked[0].status == "variants"
    assert {f.display for f in result.linked[0].families} == {"RTX 3060 12GB", "RTX 3060 8GB"}
    assert result.text == "3060 중고도 괜찮아요"


def test_bare_number_shared_by_cpu_and_gpu_is_not_guessed():
    result = check("칠육공공으로 할게요")
    assert result.linked[0].status == "variants"
    prefixed = check("라이젠 오 칠육공공으로 할게요")
    assert prefixed.linked[0].status == "linked"
    assert prefixed.linked[0].families[0].name == "Ryzen 5 7600"


def test_unknown_model_asks_before_sending_with_near_candidates():
    result = check("알티엑스 오공팔공 티아이 나왔어요")
    assert result.confirm is not None
    labels = [o.label for o in result.confirm.options]
    assert labels[0] == "RTX 5080"
    assert "RTX 5070 Ti" in labels
    assert result.confirm.options[0].text == "RTX 5080 나왔어요"


def test_dropped_digit_is_offered_never_silently_fixed():
    result = check("RTX 507 티아이 가격")
    assert result.confirm is not None
    assert [o.label for o in result.confirm.options] == ["RTX 5070 Ti"]
    assert "5070" not in result.text


def test_garbled_number_after_prefix_asks_again():
    result = check("알티엑스 오곡칠공 티아이로 할게요")
    assert result.confirm is not None
    assert result.confirm.options == []
    assert "다시" in result.confirm.question or "한 번 더" in result.confirm.question


def test_wrong_tier_offers_the_same_number():
    result = check("라이젠 칠 구구공공 엑스")
    assert result.confirm is not None
    assert result.confirm.options[0].label == "Ryzen 9 9900X"


def test_money_and_counts_are_not_products():
    for text in ("오천 원 차이면 좋은 걸로", "2024년에 산 거예요", "1440p 모니터", "모니터 2대"):
        result = check(text)
        assert result.linked == [] and result.confirm is None, text


def test_other_company_has_no_catalog_and_nothing_is_linked():
    profile = voice_profile("hardware")
    result = check_transcript("알티엑스 오공칠공", profile, 999, mode="off")
    assert result.catalog == "no_catalog"
    assert result.linked[0].status == "unknown"
    assert result.confirm is None
    assert result.text == "RTX 5070"


def test_gated_llm_runs_only_when_rules_leave_a_question():
    calls = []

    def fake(text):
        calls.append(text)
        return None

    check_transcript("알티엑스 오공칠공 견적", _profile(), 1, correct=fake, mode="gated")
    assert calls == []
    result = check_transcript("알티엑스 오곡칠공 견적", _profile(), 1, correct=fake, mode="gated")
    assert calls == ["알티엑스 오곡칠공 견적"]
    assert result.llm == "unchanged"


def test_sound_alike_words_are_fixed_without_the_llm():
    def never(text):
        raise AssertionError("상품 확인이 필요 없는 말에는 LLM 을 부르지 않습니다.")

    result = check_transcript(
        "플로드 코드 돌릴 보성능 컴퓨터도 돼요?", _profile(), 1, correct=never, mode="gated"
    )
    assert result.text == "클로드 코드 돌릴 고성능 컴퓨터도 돼요?"
    assert (result.llm, result.confirm) == ("skipped", None)


def test_route_returns_question_and_options(monkeypatch):
    monkeypatch.setattr(voice_lexicon, "catalog", lambda company_id: _index(company_id))
    voice_profile.cache_clear()
    try:
        app = create_app()
        app.state.speech = SpeechService(SpeechSettings(), None, None)
        app.state.correction = CorrectionService(CorrectionSettings(), None)
        client = TestClient(app)
        session_id = client.post("/api/pc-consult/sessions").json()["session_id"]
        base = f"/api/pc-consult/sessions/{session_id}"
        ok = client.post(f"{base}/transcript-check", json={"text": "알티엑스 오공칠공 티아이로요"})
        assert ok.status_code == 200
        body = ok.json()
        assert body["text"] == "RTX 5070 Ti로요"
        assert body["confirm"] is None
        assert body["mentions"][0] == {
            "heard": "RTX 5070 Ti",
            "status": "linked",
            "kind": "gpu",
            "product": "RTX 5070 Ti",
            "candidates": [],
        }
        assert body["trace"]["llm"] == "off"
        ask = client.post(f"{base}/transcript-check", json={"text": "RTX 5080 Ti 있어요"}).json()
        assert ask["confirm"]["options"][0] == {"label": "RTX 5080", "text": "RTX 5080 있어요"}
        assert (
            client.post(
                "/api/pc-consult/sessions/nope/transcript-check", json={"text": "a"}
            ).status_code
            == 404
        )
    finally:
        voice_profile.cache_clear()


def _app():
    app = create_app()
    app.state.speech = SpeechService(SpeechSettings(), None, None)
    app.state.correction = CorrectionService(CorrectionSettings(), None)
    return app


def _session(client: TestClient) -> str:
    return client.post("/api/pc-consult/sessions").json()["session_id"]


def test_check_route_is_rate_limited_per_session(monkeypatch):
    monkeypatch.setattr(voice_lexicon, "catalog", lambda company_id: _index(company_id))
    voice_profile.cache_clear()
    try:
        app = _app()
        app.state.check_meter = SessionMeter(per_minute=2)
        first, second = TestClient(app), TestClient(app)
        url = "/api/pc-consult/sessions/{}/transcript-check"
        mine, other = url.format(_session(first)), url.format(_session(second))
        for _ in range(2):
            assert first.post(mine, json={"text": "RTX 5070 Ti"}).status_code == 200
        limited = first.post(mine, json={"text": "RTX 5070 Ti"})
        assert limited.status_code == 429
        assert int(limited.headers["retry-after"]) > 0
        assert second.post(other, json={"text": "RTX 5070 Ti"}).status_code == 200
    finally:
        voice_profile.cache_clear()


def test_status_starts_one_catalog_warmup_at_a_time(monkeypatch):
    from app.api import voice as voice_api

    gate = threading.Event()

    def slow(company_id):
        gate.wait(5)
        return _index(company_id)

    started: list[threading.Thread] = []
    real = voice_api.Thread

    def counting(*args, **kwargs):
        thread = real(*args, **kwargs)
        started.append(thread)
        return thread

    monkeypatch.setattr(voice_lexicon, "catalog", slow)
    monkeypatch.setattr(voice_api, "Thread", counting)
    # 앞 시험이 띄운 미리 읽기가 아직 돌고 있어도 이 시험의 잠금과 섞이지 않게 새 잠금을 씁니다.
    monkeypatch.setattr(voice_api, "_warming", threading.Lock())
    voice_profile.cache_clear()
    try:
        client = TestClient(_app())
        url = f"/api/pc-consult/sessions/{_session(client)}/speech"
        for _ in range(3):
            assert client.get(url).status_code == 200
        assert len(started) == 1
        gate.set()
        started[0].join(5)
        assert client.get(url).status_code == 200
        assert len(started) == 2
        started[1].join(5)
    finally:
        gate.set()
        voice_profile.cache_clear()


def test_interior_voice_profile_terms():
    profile = voice_profile("interior")
    assert profile.domain == "interior"
    assert "칼락스" in profile.transcription_hint()
    assert "칼락스(KALLAX)" in profile.correction_terms()
