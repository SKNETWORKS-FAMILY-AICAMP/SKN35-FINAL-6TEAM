"""가구 상담의 음성 경로: 로그인, 고객마다 세는 한도, 가구 사전. 외부 네트워크와 DB 없이 가짜만 씁니다."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from mysql.connector import OperationalError

from app.api import interior_consult, interior_voice
from app.api.voice import SCREEN_SPEECH_CHARS
from app.db.accounts import CustomerIdentity
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID
from app.main import create_app
from app.voice.check import check_transcript
from app.voice.correction import CorrectionService, CorrectionSettings
from app.voice.normalize import normalize
from app.voice.profile import voice_profile
from app.voice.profiles import interior
from app.voice.speech import ACK_TEXTS, SpeechService, SpeechSettings, check_wav, pcm_to_wav
from app.voice.transcription import Heard, TranscriptionService, TranscriptionSettings
from app.voice.usage import MemoryLedger, SessionMeter

BASE = "/api/interior-consult/voice"
WRITE = {"X-Buildwise-Customer-Request": "1"}
AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 2_000  # webm 머리 4바이트 + 빈 바이트(가짜)
POSTS = {
    "/speech": {"json": {"text": "안녕하세요"}},
    "/transcription": {"content": AUDIO, "headers": {"Content-Type": "audio/webm"}},
    "/transcript-correction": {"json": {"text": "말름 침대"}},
    "/transcript-check": {"json": {"text": "말름 침대"}},
}
INDEX = interior.build_index([f"{name} 상품" for name, _ in interior.SERIES], INTERIOR_COMPANY_ID)
LEX = interior.lexicon(INDEX)


class FakeVoice:
    """합성, 받아쓰기, 교정을 대신하고 받은 것을 적어 둡니다."""

    def __init__(self):
        self.spoken: list[str] = []
        self.hints: list[str] = []
        self.terms: list[str] = []

    def synthesize(self, text):
        self.spoken.append(text)
        return pcm_to_wav(b"\x01\x00" * 2_400, 24_000)

    def transcribe(self, audio, content_type, hint):
        self.hints.append(hint)
        return Heard("말름 침대 보여 주세요")

    def correct(self, text, terms):
        self.terms.append(terms)
        return text

    @property
    def calls(self) -> int:
        return len(self.spoken) + len(self.hints) + len(self.terms)


def _speech(fake: FakeVoice, *, daily=100_000) -> SpeechService:
    ledger = MemoryLedger(daily_chars=daily, total_chars=100_000)
    return SpeechService(SpeechSettings(provider="openai"), fake, ledger)


@pytest.fixture
def shop(monkeypatch):
    """음성을 켠 가구 매장. 처음에는 로그인하지 않은 상태입니다."""
    fake = FakeVoice()
    app = create_app()
    app.state.speech = _speech(fake)
    app.state.transcription = TranscriptionService(TranscriptionSettings(provider="openai"), fake)
    app.state.correction = CorrectionService(CorrectionSettings(provider="openai"), fake)
    answers = {"chars": 0, "asked": 0}
    companies: list[int] = []

    def answer_chars(customer, since):
        answers["asked"] += 1
        return answers["chars"]

    def sign_in(account_id=21, company_id=INTERIOR_COMPANY_ID):
        session = SimpleNamespace(identity=CustomerIdentity(company_id, account_id))

        def read(request, storefront, *, revalidate=False):
            assert storefront == "interior" and revalidate
            return session

        monkeypatch.setattr(interior_consult, "session_from_cookie", read)

    monkeypatch.setattr(interior_voice, "_answer_chars", answer_chars)
    monkeypatch.setattr(interior, "catalog", lambda company: companies.append(company) or INDEX)
    voice_profile.cache_clear()
    yield SimpleNamespace(
        app=app,
        client=TestClient(app, base_url="https://testserver"),
        fake=fake,
        answers=answers,
        companies=companies,
        sign_in=sign_in,
    )
    voice_profile.cache_clear()


def _post(client, path, *, marked=True, **body):
    headers = {**body.pop("headers", {}), **(WRITE if marked else {})}
    return client.post(BASE + path, headers=headers, **body)


def _read(client, text):
    return _post(client, "/speech", json={"text": text})


# --- 로그인 -------------------------------------------------------------------------------------


def test_every_route_needs_a_login(shop):
    responses = [shop.client.get(BASE + "/speech")]
    responses += [_post(shop.client, path, **body) for path, body in POSTS.items()]
    assert [r.status_code for r in responses] == [401] * 5
    assert {r.headers["cache-control"] for r in responses} == {"no-store"}
    assert shop.fake.calls == 0


def test_posts_need_the_header_of_the_furniture_screen(shop):
    shop.sign_in()
    responses = [_post(shop.client, path, marked=False, **body) for path, body in POSTS.items()]
    assert [r.status_code for r in responses] == [403] * 4
    assert shop.fake.calls == 0


# --- 읽기와 한도 --------------------------------------------------------------------------------


def test_status_returns_the_furniture_dictionary(shop):
    shop.sign_in()
    response = shop.client.get(BASE + "/speech")
    data = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert (data["enabled"], data["transcription"], data["correction"]) == (True, True, True)
    spoken = {entry["text"]: entry["spoken"] for entry in data["dictionary"]}
    assert (spoken["KALLAX"], spoken["m"]) == ("칼락스", "미터")
    assert "RTX" not in spoken


def test_voice_turned_off_is_503_so_the_browser_reads(shop):
    shop.sign_in()
    shop.app.state.speech = SpeechService(SpeechSettings(), None, None)
    shop.app.state.transcription = TranscriptionService(TranscriptionSettings(), None)
    assert shop.client.get(BASE + "/speech").json()["enabled"] is False
    assert _read(shop.client, "안녕하세요").status_code == 503
    assert _post(shop.client, "/transcription", **POSTS["/transcription"]).status_code == 503


def test_reads_a_sentence_once_and_reuses_the_sound(shop):
    shop.sign_in()
    fixed = sorted(ACK_TEXTS)[0]
    first = _read(shop.client, "칼락스 선반을 추천해요.")
    assert first.status_code == 200
    assert first.headers["content-type"] == "audio/wav"
    check_wav(first.content)
    assert _read(shop.client, "칼락스 선반을 추천해요.").content == first.content
    assert _read(shop.client, fixed).status_code == 200
    assert shop.fake.spoken == ["칼락스 선반을 추천해요.", fixed]


def _use_up_the_base(client):
    for letter in "가나다":
        assert _read(client, letter * 500).status_code == 200


def test_record_is_asked_only_when_the_known_answers_run_out(shop):
    shop.sign_in()
    shop.answers["chars"] = 200
    _use_up_the_base(shop.client)
    assert shop.answers["asked"] == 0
    assert _read(shop.client, "라" * 500).status_code == 200  # 답 200자를 세면 600자가 더 생깁니다.
    assert _read(shop.client, "마" * 100).status_code == 200
    assert shop.answers["asked"] == 1
    # 다 쓴 뒤에도 고정 문장과 저장해 둔 문장은 기록을 묻지 않고 읽습니다.
    assert _read(shop.client, sorted(ACK_TEXTS)[0]).status_code == 200
    assert _read(shop.client, "라" * 500).status_code == 200
    assert shop.answers["asked"] == 1
    assert _read(shop.client, "바").status_code == 429
    assert shop.answers["asked"] == 2


def test_budget_follows_the_customer(shop):
    shop.sign_in(account_id=21)
    shop.answers["chars"] = 10
    left = 10 * 3 + SCREEN_SPEECH_CHARS
    for letter in "가나다라마바사":
        size = min(left, 500)
        if size:
            assert _read(shop.client, letter * size).status_code == 200
        left -= size
    over = _read(shop.client, "끝")
    assert over.status_code == 429
    assert int(over.headers["retry-after"]) > 0
    # 답을 더 받으면 그만큼 더 읽고, 다른 고객의 한도에는 번지지 않습니다.
    shop.answers["chars"] = 11
    assert _read(shop.client, "끝").status_code == 200
    shop.answers["chars"] = 0
    shop.sign_in(account_id=22)
    assert _read(shop.client, "다음").status_code == 200
    counted = [key.rsplit(":", 1)[0] for key in shop.app.state.interior_speech_meter._used]
    assert counted == [f"interior:{INTERIOR_COMPANY_ID}:{account}" for account in (21, 22)]


def test_one_customer_reads_at_most_a_third_of_the_day(shop):
    settings = SpeechSettings(provider="openai", daily_chars=1_500)
    ledger = MemoryLedger(daily_chars=1_500, total_chars=100_000)
    shop.app.state.speech = SpeechService(settings, shop.fake, ledger)
    shop.answers["chars"] = 100_000
    shop.sign_in(account_id=21)
    assert _read(shop.client, "가" * 500).status_code == 200
    over = _read(shop.client, "나")
    assert (over.status_code, over.headers["retry-after"]) == (429, "3600")
    assert _read(shop.client, sorted(ACK_TEXTS)[0]).status_code == 200
    shop.sign_in(account_id=22)
    assert _read(shop.client, "나").status_code == 200


def test_limit_and_answers_use_the_same_korean_day(shop, monkeypatch):
    # 한국 시각 12-28 00:10. 전날 답으로 다시 읽지 못하게 0시부터 셉니다(DB 시각은 UTC).
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 27, 15, 10, tzinfo=UTC).astimezone(tz)

    since = []
    monkeypatch.setattr(interior_voice, "datetime", Clock)
    monkeypatch.setattr(interior_voice, "_answer_chars", lambda _, start: since.append(start) or 0)
    shop.sign_in()
    _use_up_the_base(shop.client)
    assert _read(shop.client, "라").status_code == 429
    assert since == [datetime(2026, 12, 27, 15, 0)]
    assert [*shop.app.state.interior_speech_meter._used] == [
        f"interior:{INTERIOR_COMPANY_ID}:21:2026-12-28"
    ]


def test_broken_characters_are_replaced_instead_of_failing(shop):
    # 짝이 없는 대리 문자는 UTF-8 로 바꾸지 못합니다. 잘린 이모지에서 나올 수 있습니다.
    shop.sign_in()
    body = json.dumps({"text": "\ud83d 침대"})
    for path in ("/speech", "/transcript-correction", "/transcript-check"):
        headers = {"Content-Type": "application/json"}
        assert _post(shop.client, path, content=body, headers=headers).status_code == 200
    assert shop.fake.spoken == ["? 침대"]


def test_daily_limit_is_shared_with_the_pc_consultation(shop):
    shop.sign_in()
    shop.app.state.speech = _speech(shop.fake, daily=12)
    session_id = shop.client.post("/api/pc-consult/sessions").json()["session_id"]
    pc = f"/api/pc-consult/sessions/{session_id}/speech"
    assert shop.client.post(pc, json={"text": "가나다라마바사아"}).status_code == 200
    assert _read(shop.client, "자차카타파하").status_code == 429
    assert _read(shop.client, "자차카타").status_code == 200


def test_unreachable_record_is_503_and_nothing_is_synthesized(shop, monkeypatch):
    shop.sign_in()

    def down(customer, since):
        raise OperationalError("연결 실패")

    monkeypatch.setattr(interior_voice, "_answer_chars", down)
    _use_up_the_base(shop.client)
    made = len(shop.fake.spoken)
    response = _read(shop.client, "처음 읽는 문장입니다.")
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert len(shop.fake.spoken) == made


def test_answers_are_counted_for_one_customer_since_a_moment(monkeypatch):
    cursor = MagicMock()
    cursor.__enter__.return_value = cursor
    cursor.fetchone.return_value = (120,)
    connection = MagicMock()
    connection.cursor.return_value = cursor
    monkeypatch.setattr(interior_voice, "get_pooled_connection", lambda: connection)
    since = datetime(2026, 12, 27, 15, 0)
    assert interior_voice._answer_chars(CustomerIdentity(7, 21), since) == 120
    query, values = cursor.execute.call_args.args
    assert query.startswith("SELECT ") and values == (7, 21, since)
    for part in ("s.customer_id=%s", "m.role='assistant'", "m.created_at>=%s"):
        assert part in query
    connection.close.assert_called_once()


# --- 받아쓰기와 확인 ----------------------------------------------------------------------------


def test_transcription_and_correction_use_furniture_words(shop):
    shop.sign_in()
    heard = _post(shop.client, "/transcription", **POSTS["/transcription"])
    assert heard.json() == {"text": "말름 침대 보여 주세요"}
    assert "칼락스" in shop.fake.hints[0] and "RTX" not in shop.fake.hints[0]
    fixed = _post(shop.client, "/transcript-correction", json={"text": "말름 침대"})
    assert fixed.json() == {"text": "말름 침대", "corrected": False}
    assert "말름(MALM)" in shop.fake.terms[0]


def test_check_reads_the_catalog_of_the_signed_in_shop(shop):
    shop.sign_in(company_id=INTERIOR_COMPANY_ID)
    plain = _post(shop.client, "/transcript-check", json={"text": "말름 침대랑 가로 삼 미터 방"})
    assert plain.json()["text"] == "MALM 침대랑 가로 3m 방"
    assert plain.json()["confirm"] is None
    assert set(shop.companies) == {INTERIOR_COMPANY_ID}

    asked = _post(shop.client, "/transcript-check", json={"text": "팩스 옷장 있어요"}).json()
    assert asked["confirm"]["question"] == "PAX 말씀이신가요?"
    assert asked["confirm"]["options"] == [{"label": "PAX", "text": "PAX 옷장 있어요"}]


def test_checks_are_limited_per_customer(shop):
    shop.app.state.interior_check_meter = SessionMeter(per_minute=2)
    shop.sign_in(account_id=21)
    body = {"json": {"text": "침대 보여 주세요"}}
    codes = [_post(shop.client, "/transcript-check", **body).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    shop.sign_in(account_id=22)
    assert _post(shop.client, "/transcript-check", **body).status_code == 200


# --- 가구 사전 ----------------------------------------------------------------------------------


def _check(text):
    result = check_transcript(text, interior.profile(), INTERIOR_COMPANY_ID)
    return result.text, result.confirm.question if result.confirm else None


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(interior, "catalog", lambda company: INDEX)


@pytest.mark.parametrize(
    "plain",
    [
        "빌리고 싶어요",
        "빌리면 얼마예요",
        "빌리는 게 나을까요",
        "빌려 주는 서비스도 있어요",
        "빌라에 살아요",
        "박스 하나 빼 주세요",
        "견적서 팩스로 보내 주세요",
        "다크 그레이로 할게요",
        "베스트 상품이 뭐예요",
        "문이 밀리는 옷장이요",
        "질리는 색은 싫어요",
        "말씀은 알겠는데요",
        "마크 떼 주세요",
        "침대 사이공간이 얼마나 돼요",
        "의자 두 개 필요해요",
        "방이 세 평이에요",
    ],
)
def test_everyday_words_are_neither_changed_nor_asked(catalog, plain):
    assert _check(plain) == (plain, None)


@pytest.mark.parametrize(
    ("heard", "series"),
    [
        ("팩스 옷장 있어요", "PAX"),
        ("박스 옷장 보여 주세요", "PAX"),
        ("빌려 책장 얼마예요", "BILLY"),
        ("마름 침대 보여 주세요", "MALM"),
        ("베스트 TV장 있어요", "BESTÅ"),
    ],
)
def test_misheard_series_names_are_asked(catalog, heard, series):
    assert _check(heard) == (heard, f"{series} 말씀이신가요?")


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("빌리 책장이랑 칼락스 선반이요", "BILLY 책장이랑 KALLAX 선반이요"),
        ("방은 가로 삼 미터 세로 사 미터예요", "방은 가로 3m 세로 4m예요"),
        ("가로 3m 20 세로 4m 50이에요", "가로 3.2m 세로 4.5m이에요"),
        ("가로 삼 미터 이십 세로 사 미터 오십", "가로 3.2m 세로 4.5m"),
        ("삼 점 오 미터 곱하기 사 미터", "3.5m 곱하기 4m"),
        ("천장은 이 미터 사십이요", "천장은 2.4m이요"),
        ("책상 폭 백 이십 센티요", "책상 폭 120cm요"),
        ("통로는 육백 밀리 남겨 주세요", "통로는 600mm 남겨 주세요"),
        ("예산은 백 이십만 원이에요", "예산은 120만 원이에요"),
        ("벽에서 3m 20개", "벽에서 3m 20개"),
    ],
)
def test_spoken_names_sizes_and_budgets_become_what_the_screen_reads(heard, expected):
    assert normalize(heard, LEX).text == expected
    assert normalize(expected, LEX).text == expected
