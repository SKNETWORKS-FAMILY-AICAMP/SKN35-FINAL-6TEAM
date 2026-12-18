"""파드와 노트북 사이에 파일을 주고받는 작은 창구입니다.

RunPod 프록시(https://{pod}-{port}.proxy.runpod.net)로 열고, 모든 요청에 Bearer 토큰을 요구합니다.
끊긴 전송은 이어서 받거나 올립니다. 표준 라이브러리만 씁니다(파드 이미지에 따로 깔 것이 없게).

    FILE_TOKEN_SHA256=<토큰의 sha256> python filewindow.py --root /workspace/out --port 8000

파드에는 토큰의 sha256 만 넘깁니다. 받은 토큰을 해시해 비교하므로 토큰 원문은 노트북 파일에만 있습니다.
FILE_TOKEN(원문)도 받지만, 파드를 만드는 요청 본문에 원문이 남으므로 podspec.py 는 해시만 넣습니다.

- GET  /health                 토큰 없이 "ok"
- GET  /list                   [{name, size, sha256}]
- GET  /files/<경로>            Range: bytes=a-b 를 받으면 206
- PUT  /files/<경로>?offset=N   본문을 N 바이트 자리에 씁니다. N 은 지금 파일 크기와 같아야 합니다

요청 본문과 파일 내용은 기록하지 않습니다. 기록은 방법, 경로, 상태 코드만 남깁니다.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

MAX_CHUNK = 64 * 1024 * 1024
READ_BLOCK = 1024 * 1024
RANGE_RE = re.compile(r"^bytes=(\d+)-(\d*)$")


class Store:
    """root 아래 파일만 다룹니다. 해시는 (크기, 수정 시각)이 같으면 다시 계산하지 않습니다."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._hashes: dict[str, tuple[int, int, str]] = {}
        self._lock = threading.Lock()

    def resolve(self, rel: str) -> Path | None:
        rel = unquote(rel).replace("\\", "/").strip("/")
        if not rel or any(part in ("", ".", "..") for part in rel.split("/")):
            return None
        path = (self.root / rel).resolve()
        if path != self.root and self.root not in path.parents:
            return None
        return path

    def sha256(self, path: Path) -> str:
        stat = path.stat()
        key = str(path)
        with self._lock:
            cached = self._hashes.get(key)
        if cached and cached[0] == stat.st_size and cached[1] == stat.st_mtime_ns:
            return cached[2]
        digest = hashlib.sha256()
        with path.open("rb") as src:
            while block := src.read(READ_BLOCK):
                digest.update(block)
        value = digest.hexdigest()
        with self._lock:
            self._hashes[key] = (stat.st_size, stat.st_mtime_ns, value)
        return value

    def listing(self) -> list[dict[str, object]]:
        rows = []
        for path in sorted(p for p in self.root.rglob("*") if p.is_file()):
            rows.append(
                {
                    "name": path.relative_to(self.root).as_posix(),
                    "size": path.stat().st_size,
                    "sha256": self.sha256(path),
                }
            )
        return rows


def make_handler(store: Store, token: str = "", *, token_sha256: str = ""):
    if token_sha256:
        digest = token_sha256.lower().encode()

        def accepts(header: str) -> bool:
            given = header[len("Bearer ") :] if header.startswith("Bearer ") else ""
            return hmac.compare_digest(hashlib.sha256(given.encode()).hexdigest().encode(), digest)

    else:
        expected = f"Bearer {token}".encode()

        def accepts(header: str) -> bool:
            return hmac.compare_digest(header.encode(), expected)

    class Handler(BaseHTTPRequestHandler):
        server_version = "filewindow"
        sys_version = ""

        def log_message(self, fmt: str, *args) -> None:
            status = args[1] if len(args) > 1 else ""
            sys.stderr.write(f"{self.command} {urlsplit(self.path).path} {status}\n")

        def _authorized(self) -> bool:
            if accepts(self.headers.get("Authorization", "")):
                return True
            self._send(HTTPStatus.UNAUTHORIZED, b"unauthorized\n")
            return False

        def _send(self, status: HTTPStatus, body: bytes, content_type: str = "text/plain") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, payload: object) -> None:
            self._send(HTTPStatus.OK, json.dumps(payload).encode(), "application/json")

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path == "/health":
                self._send(HTTPStatus.OK, b"ok\n")
                return
            if not self._authorized():
                return
            if url.path == "/list":
                self._json(store.listing())
                return
            if not url.path.startswith("/files/"):
                self._send(HTTPStatus.NOT_FOUND, b"not found\n")
                return
            path = store.resolve(url.path[len("/files/") :])
            if path is None or not path.is_file():
                self._send(HTTPStatus.NOT_FOUND, b"not found\n")
                return
            size = path.stat().st_size
            start, end = 0, size - 1
            status = HTTPStatus.OK
            wanted = self.headers.get("Range")
            if wanted:
                match = RANGE_RE.match(wanted.strip())
                if not match:
                    self._send(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"bad range\n")
                    return
                start = int(match.group(1))
                end = int(match.group(2)) if match.group(2) else size - 1
                end = min(end, size - 1)
                if start > end:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = HTTPStatus.PARTIAL_CONTENT
            length = end - start + 1 if size else 0
            self.send_response(status)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with path.open("rb") as src:
                src.seek(start)
                left = length
                while left > 0:
                    block = src.read(min(READ_BLOCK, left))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)

        def do_PUT(self) -> None:
            if not self._authorized():
                return
            url = urlsplit(self.path)
            if not url.path.startswith("/files/"):
                self._send(HTTPStatus.NOT_FOUND, b"not found\n")
                return
            path = store.resolve(url.path[len("/files/") :])
            if path is None:
                self._send(HTTPStatus.BAD_REQUEST, b"bad path\n")
                return
            try:
                offset = int(parse_qs(url.query).get("offset", ["0"])[0])
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send(HTTPStatus.BAD_REQUEST, b"offset and Content-Length are required\n")
                return
            if length < 0 or length > MAX_CHUNK:
                self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, b"chunk too large\n")
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            current = path.stat().st_size if path.exists() else 0
            if offset != current:
                self.send_response(HTTPStatus.CONFLICT)
                body = json.dumps({"size": current}).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            with path.open("ab") as dst:
                left = length
                while left > 0:
                    block = self.rfile.read(min(READ_BLOCK, left))
                    if not block:
                        break
                    dst.write(block)
                    left -= len(block)
            if left:
                # 본문이 덜 왔으면 쓴 만큼만 남깁니다. 보낸 쪽은 /list 의 크기에서 이어 올립니다.
                self._send(HTTPStatus.BAD_REQUEST, b"body ended early\n")
                return
            self._json({"size": path.stat().st_size})

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args(argv)
    token = os.environ.get("FILE_TOKEN", "")
    token_sha256 = os.environ.get("FILE_TOKEN_SHA256", "").strip().lower()
    if token_sha256 and not re.fullmatch(r"[0-9a-f]{64}", token_sha256):
        print("FILE_TOKEN_SHA256 은 sha256 16진수 64자여야 합니다.", file=sys.stderr)
        return 2
    if not token_sha256 and len(token) < 32:
        print("FILE_TOKEN_SHA256 이 없고 FILE_TOKEN 도 없거나 32자보다 짧습니다.", file=sys.stderr)
        return 2
    store = Store(args.root)
    if token_sha256:
        handler = make_handler(store, token_sha256=token_sha256)
    else:
        handler = make_handler(store, token)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.daemon_threads = True
    print(f"filewindow on {args.host}:{args.port} root={store.root}", file=sys.stderr, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
