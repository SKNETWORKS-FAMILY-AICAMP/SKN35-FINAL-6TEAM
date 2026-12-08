"""BUILDWISE 모델 음성 서버. 백엔드 HttpProvider 가 부르는 POST /speech 하나를 받습니다.

    SPEECH_TOKEN=<토큰> python voice-tts/server/app.py --engine voxcpm2 \
        --reference /workspace/data/reference.json --port 8000

- POST /speech  {"text": "...", "voice": "..."}, Authorization: Bearer <토큰>
  돌려주는 것: audio/wav 전체 본문(24kHz 16비트 모노). voice 는 받기만 하고 쓰지 않습니다(목소리 하나)
- GET /health  토큰 없이 {"ok": true, "ready": ...}. 모델을 올리고 데우는 동안 ready 는 false 이고 /speech 는 503
- 요청 글과 음성은 저장하지 않습니다. 기록에는 상태, 글자 수, 조각 수, 걸린 시간만 남깁니다
- GPU 하나라 한 번에 하나씩 합성합니다. 기다리는 요청이 --max-queue 개를 넘거나 --max-wait 초를 넘게
  기다리면 503 으로 돌려보내서 백엔드가 다른 길로 읽게 합니다
- 긴 글은 문장 끝, 쉼표, 띄어쓰기 순서로 --max-chars 안팎으로 나눠 차례로 합성하고 --gap-ms 쉼을 넣어 잇습니다
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "voice-tts"))

from engines import ENGINES, load_engine  # noqa: E402
from engines.audio import SERVE_RATE, resample, wav_bytes  # noqa: E402

MAX_AUDIO_BYTES = 3_000_000  # 백엔드 speech.py 와 같은 상한(24kHz 16비트로 약 62초)
MAX_BODY_BYTES = 16_384
DRAIN_LIMIT_BYTES = 1_000_000  # 이보다 큰 본문은 읽지 않고 연결을 끊는다
WARMUP = ["안녕하세요, 무엇을 도와드릴까요?", "총 견적은 백팔만 구천 원이에요."]

SENTENCE_END = re.compile(r"(?<=[.!?。…])\s+")
SOFT_BREAK = re.compile(r"(?<=[,，、;])\s*")


def split_text(text: str, max_chars: int) -> list[str]:
    """글을 max_chars 안팎의 조각으로 나눕니다. 문장 끝, 쉼표, 띄어쓰기 순서로 자르고 짧은 조각은 합칩니다."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return [text] if text else []
    pieces: list[str] = []
    for sentence in SENTENCE_END.split(text):
        if len(sentence) <= max_chars:
            pieces.append(sentence)
            continue
        for part in SOFT_BREAK.split(sentence):
            part = part.strip()
            while len(part) > max_chars:
                cut = part.rfind(" ", 0, max_chars + 1)
                if cut <= 0:  # 띄어쓰기 없이 긴 낱말은 그대로 자른다
                    cut = max_chars
                pieces.append(part[:cut].strip())
                part = part[cut:].strip()
            if part:
                pieces.append(part)
    merged: list[str] = []
    for piece in pieces:
        if merged and len(merged[-1]) + 1 + len(piece) <= max_chars:
            merged[-1] = f"{merged[-1]} {piece}"
        else:
            merged.append(piece)
    return merged


class Busy(Exception):
    """기다리는 요청이 많거나 너무 오래 기다렸다."""


class TooLong(Exception):
    """음성이 백엔드 상한보다 크다."""


class Synthesizer:
    def __init__(
        self,
        factory: Callable[[], object],
        *,
        seed: int = 1,
        max_chars: int = 80,
        gap_ms: int = 180,
        max_queue: int = 4,
        max_wait: float = 20.0,
    ):
        self.factory = factory
        self.seed = seed
        self.max_chars = max_chars
        self.gap = np.zeros(int(SERVE_RATE * gap_ms / 1000), dtype=np.float32)
        self.max_queue = max_queue
        self.max_wait = max_wait
        self.engine = None
        self.error: str | None = None
        self._lock = threading.Lock()
        self._waiting = 0
        self._count = threading.Lock()

    @property
    def ready(self) -> bool:
        return self.engine is not None

    def load(self) -> None:
        try:
            engine = self.factory()
            for text in WARMUP:
                engine.synthesize(text, seed=self.seed)
            self.engine = engine
        except Exception as exc:  # 올리지 못하면 /speech 는 계속 503
            self.error = f"{type(exc).__name__}: {exc}"[:300]
            sys.stderr.write(json.dumps({"event": "load_failed", "error": self.error}) + "\n")

    def speak(self, text: str) -> tuple[bytes, dict]:
        with self._count:
            if self._waiting >= self.max_queue:
                raise Busy
            self._waiting += 1
        try:
            queued = time.perf_counter()
            if not self._lock.acquire(timeout=self.max_wait):
                raise Busy
            try:
                started = time.perf_counter()
                chunks = split_text(text, self.max_chars)
                parts: list[np.ndarray] = []
                for index, chunk in enumerate(chunks):
                    samples, rate = self.engine.synthesize(chunk, seed=self.seed)
                    if index:
                        parts.append(self.gap)
                    parts.append(resample(np.asarray(samples, dtype=np.float32), rate, SERVE_RATE))
                audio = np.concatenate(parts)
                synth_ms = (time.perf_counter() - started) * 1000
            finally:
                self._lock.release()
        finally:
            with self._count:
                self._waiting -= 1
        data = wav_bytes(audio, SERVE_RATE)
        if len(data) > MAX_AUDIO_BYTES:
            raise TooLong
        info = {
            "chunks": len(chunks),
            "queue_ms": round((started - queued) * 1000),
            "synth_ms": round(synth_ms),
            "audio_s": round(len(audio) / SERVE_RATE, 3),
        }
        return data, info


def make_handler(synth: Synthesizer, token: str, *, max_text: int = 400):
    expected = f"Bearer {token}".encode()

    class Handler(BaseHTTPRequestHandler):
        server_version = "buildwise-speech/0"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):  # 기본 접근 기록은 끄고 아래 _log 만 남긴다
            pass

        def _log(self, status: int, info: dict) -> None:
            row = {
                "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "status": status,
                **info,
            }
            sys.stderr.write(json.dumps(row) + "\n")

        def _send(self, status: int, body: bytes, content_type: str, headers=None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status: int, message: str, info: dict | None = None) -> None:
            body = json.dumps({"error": message}, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")
            self._log(status, info or {})

        def do_GET(self) -> None:
            if urlsplit(self.path).path == "/health":
                body = json.dumps({"ok": True, "ready": synth.ready}).encode()
                self._send(200, body, "application/json")
                return
            self._error(404, "없는 주소입니다.")

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or int(length) > DRAIN_LIMIT_BYTES:
                self.close_connection = True  # 본문을 읽지 않았으니 이 연결은 다시 쓰지 않는다
                self._error(413, "요청이 너무 크거나 길이가 없습니다.")
                return
            raw = self.rfile.read(int(length))  # 거절할 요청도 본문을 비워야 연결이 깨끗하게 닫힌다
            if urlsplit(self.path).path != "/speech":
                self._error(404, "없는 주소입니다.")
                return
            if len(raw) > MAX_BODY_BYTES:
                self._error(413, "요청이 너무 큽니다.")
                return
            given = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(given, expected):
                self._error(401, "토큰이 맞지 않습니다.")
                return
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:  # UnicodeDecodeError 와 JSONDecodeError 둘 다(파드는 Python 3.11)
                self._error(400, "JSON 본문이 아닙니다.")
                return
            text = payload.get("text") if isinstance(payload, dict) else None
            voice = payload.get("voice", "") if isinstance(payload, dict) else None
            if not isinstance(text, str) or not text.strip() or len(text) > max_text:
                self._error(400, f"text 는 1~{max_text}자 글이어야 합니다.")
                return
            if not isinstance(voice, str) or len(voice) > 64:
                self._error(400, "voice 는 64자 안의 글이어야 합니다.")
                return
            info = {"chars": len(text)}
            if not synth.ready:
                self._error(503, "모델을 올리는 중입니다.", info)
                return
            try:
                data, timing = synth.speak(text)
            except Busy:
                self._error(503, "합성 대기열이 찼습니다.", info)
                return
            except TooLong:
                self._error(422, "음성이 너무 깁니다. 문장을 줄여 주세요.", info)
                return
            except Exception as exc:  # 글은 기록하지 않고 오류 종류만 남긴다
                self._error(500, "합성에 실패했습니다.", {**info, "error": type(exc).__name__})
                return
            headers = {
                "X-Synth-Ms": str(timing["synth_ms"]),
                "X-Queue-Ms": str(timing["queue_ms"]),
                "X-Audio-Seconds": str(timing["audio_s"]),
            }
            self._send(200, data, "audio/wav", headers)
            self._log(200, {**info, **timing})

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", choices=ENGINES, required=True)
    parser.add_argument("--reference", type=Path, help="reference.json(fake 엔진은 없어도 된다)")
    parser.add_argument("--style", help="VoxCPM2 말투 지시(서버 기본값. 백엔드는 글만 보낸다)")
    parser.add_argument("--lora", type=Path)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--token-env", default="SPEECH_TOKEN", help="토큰을 담은 환경변수 이름")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-chars", type=int, default=80)
    parser.add_argument("--max-text", type=int, default=400)
    parser.add_argument("--gap-ms", type=int, default=180)
    parser.add_argument("--max-queue", type=int, default=4)
    parser.add_argument("--max-wait", type=float, default=20.0)
    args = parser.parse_args(argv)

    token = os.environ.get(args.token_env, "").strip()
    if len(token) < 16:
        print(f"{args.token_env} 에 16자 이상 토큰이 있어야 합니다.", file=sys.stderr)
        return 2
    reference = {"wav": "", "text": ""}
    if args.reference:
        reference = json.loads(args.reference.read_text(encoding="utf-8"))

    def factory():
        return load_engine(
            args.engine,
            reference_wav=Path(reference["wav"]),
            reference_text=reference["text"],
            style=args.style,
            lora=args.lora,
        )

    synth = Synthesizer(
        factory,
        seed=args.seed,
        max_chars=args.max_chars,
        gap_ms=args.gap_ms,
        max_queue=args.max_queue,
        max_wait=args.max_wait,
    )
    threading.Thread(target=synth.load, daemon=True).start()
    server = ThreadingHTTPServer(
        (args.host, args.port), make_handler(synth, token, max_text=args.max_text)
    )
    server.daemon_threads = True
    print(f"listening {args.host}:{args.port} engine={args.engine}", file=sys.stderr, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
