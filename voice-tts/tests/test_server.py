"""모델 음성 서버: 토큰, 잘못된 요청, WAV 꼴, 긴 글 나누기, 동시 요청, 대기열, 백엔드 HttpProvider 로 받기."""

from __future__ import annotations

import importlib.util
import io
import json
import secrets
import sys
import threading
import urllib.error
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "backend"))
spec = importlib.util.spec_from_file_location("speech_server", ROOT / "server" / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

from engines.fake import FakeEngine  # noqa: E402

TOKEN = secrets.token_hex(12)  # 시험마다 새로 만든다


class SlowEngine(FakeEngine):
    """release 가 열릴 때까지 합성을 붙잡는다(대기열 시험)."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()
        self.entered = threading.Event()
        self.warm = False

    def synthesize(self, text, seed=None):
        if self.warm:
            self.entered.set()
            self.release.wait(5)
        return super().synthesize(text, seed)


def start(synth: app.Synthesizer, max_text: int = 200):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(synth, TOKEN, max_text=max_text))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


@pytest.fixture
def server():
    synth = app.Synthesizer(FakeEngine, max_chars=20, gap_ms=100, max_queue=4, max_wait=5)
    synth.load()
    httpd, url = start(synth)
    yield url
    httpd.shutdown()
    httpd.server_close()


def post(url: str, body: bytes, token: str | None = TOKEN) -> tuple[int, dict, bytes]:
    request = urllib.request.Request(url + "/speech", data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def speech(text: str, voice: str = "marin") -> bytes:
    return json.dumps({"text": text, "voice": voice}, ensure_ascii=False).encode("utf-8")


def test_split_text_keeps_every_character_and_respects_limit():
    text = "그래픽카드는 RTX 오공칠공 Ti예요. 예산 안에서 고르면, 메모리는 삼십이 기가가 좋아요. 다른 조건도 있으세요?"
    chunks = app.split_text(text, 20)
    assert all(len(c) <= 20 for c in chunks)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")
    assert app.split_text("  짧은   글  ", 20) == ["짧은 글"]
    assert app.split_text("   ", 20) == []
    assert app.split_text("가" * 45, 20) == ["가" * 20, "가" * 20, "가" * 5]


def test_health_needs_no_token(server):
    with urllib.request.urlopen(server + "/health", timeout=5) as response:
        assert json.loads(response.read()) == {"ok": True, "ready": True}


def test_requires_token(server):
    assert post(server, speech("안녕하세요."), token=None)[0] == 401
    assert post(server, speech("안녕하세요."), token=TOKEN[::-1])[0] == 401


def test_rejects_bad_requests(server):
    assert post(server, speech("   "))[0] == 400
    assert post(server, json.dumps({"text": 3}).encode())[0] == 400
    assert post(server, b"{not json")[0] == 400
    assert post(server, b"\xff\xfe")[0] == 400
    assert post(server, speech("가" * 201))[0] == 400
    assert post(server, speech("안녕하세요.", voice="v" * 65))[0] == 400
    assert post(server, speech("가" * 9000))[0] == 413


def test_returns_24k_mono_wav_and_joins_chunks(server):
    text = "예산 안에서 고르면, 메모리는 삼십이 기가가 좋아요."
    status, headers, body = post(server, speech(text))
    assert status == 200
    assert headers["Content-Type"] == "audio/wav"
    assert int(headers["Content-Length"]) == len(body) < app.MAX_AUDIO_BYTES
    with wave.open(io.BytesIO(body), "rb") as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, 24_000)
        frames = audio.getnframes()
    chunks = app.split_text(text, 20)
    assert len(chunks) == 2
    expected = sum(int((0.3 + 0.2 * len(c.replace(" ", ""))) * 24_000) for c in chunks) + 2_400
    assert frames == expected
    assert float(headers["X-Audio-Seconds"]) == round(frames / 24_000, 3)


def test_two_requests_at_once(server):
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(lambda t: post(server, speech(t))[0], ["첫 문장이에요.", "둘째 문장이에요."])
        )
    assert results == [200, 200]


def test_not_ready_and_full_queue_return_503():
    idle = app.Synthesizer(FakeEngine)
    httpd, url = start(idle)
    try:
        assert post(url, speech("안녕하세요."))[0] == 503
    finally:
        httpd.shutdown()
        httpd.server_close()

    engine = SlowEngine()
    synth = app.Synthesizer(lambda: engine, max_queue=1, max_wait=5)
    synth.load()
    engine.warm = True
    httpd, url = start(synth)
    try:
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(post, url, speech("첫 문장이에요."))
            assert engine.entered.wait(5)
            assert post(url, speech("둘째 문장이에요."))[0] == 503
            engine.release.set()
            assert first.result()[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_backend_http_provider_accepts_the_server(server):
    from app.voice.speech import HttpProvider, SpeechSettings, check_wav

    provider = HttpProvider(SpeechSettings(provider="http", url=server, token=TOKEN))
    data = provider.synthesize("안녕하세요, 무엇을 도와드릴까요?")
    assert check_wav(data) == data


def load_latency():
    spec = importlib.util.spec_from_file_location("latency", ROOT / "eval" / "latency.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_percentile_nearest_rank():
    latency = load_latency()
    assert latency.percentile([], 0.5) is None
    assert latency.percentile([5, 1, 3, 2, 4], 0.5) == 3
    assert latency.percentile(list(range(1, 11)), 0.9) == 9
    assert latency.percentile([7], 0.9) == 7


def test_latency_tool_against_local_server(tmp_path: Path, server):
    latency = load_latency()
    texts = tmp_path / "texts.jsonl"
    texts.write_text(
        "".join(
            json.dumps(
                {"id": f"q{i}", "server": "안녕하세요, 무엇을 도와드릴까요?"}, ensure_ascii=False
            )
            + "\n"
            for i in range(6)
        ),
        encoding="utf-8",
    )
    token_file = tmp_path / "token"
    token_file.write_text(TOKEN, encoding="utf-8")
    out = tmp_path / "out"
    args = ["--url", server, "--token-file", str(token_file), "--texts", str(texts)]
    args += ["--limit", "6", "--concurrency", "2", "--out", str(out), "--backend-check"]
    code = latency.main(args)
    assert code == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert (summary["ok"], summary["failed"], summary["within_4s"]) == (6, 0, 1.0)
    assert summary["backend_http_provider"] == "ok"
    rows = [json.loads(line) for line in (out / "latency.jsonl").read_text("utf-8").splitlines()]
    assert len(rows) == 6
    assert all(r["synth_ms"] is not None and r["queue_ms"] is not None for r in rows)
    assert not any("server" in r or "text" in r for r in rows)  # 글은 적지 않는다
