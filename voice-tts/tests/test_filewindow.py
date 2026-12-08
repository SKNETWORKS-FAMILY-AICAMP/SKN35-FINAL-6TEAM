"""파일 창구와 전송 도구를 같은 프로세스 안에서 맞춰 봅니다(네트워크 밖으로 나가지 않음)."""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pod"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import filewindow
import transfer

TOKEN = "t" * 40


@pytest.fixture
def window(tmp_path):
    store = filewindow.Store(tmp_path / "root")
    server = ThreadingHTTPServer(("127.0.0.1", 0), filewindow.make_handler(store, TOKEN))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", store.root
    server.shutdown()


def _open(url, token=TOKEN, **kwargs):
    request = urllib.request.Request(url, **kwargs)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    return urllib.request.urlopen(request, timeout=10)


def test_health_needs_no_token_but_list_does(window):
    base, _ = window
    with urllib.request.urlopen(f"{base}/health", timeout=10) as response:
        assert response.read() == b"ok\n"
    with pytest.raises(urllib.error.HTTPError) as caught:
        _open(f"{base}/list", token="wrong" * 10)
    assert caught.value.code == 401


def test_path_outside_root_is_rejected(window):
    base, _ = window
    for bad in ("/files/..%2Fsecret", "/files/a/../../b", "/files/%2E%2E/x"):
        with pytest.raises(urllib.error.HTTPError) as caught:
            _open(f"{base}{bad}?offset=0", method="PUT", data=b"x")
        assert caught.value.code in (400, 404)


def test_put_then_get_round_trip_with_resume(window, tmp_path, monkeypatch):
    base, root = window
    monkeypatch.setattr(transfer, "CHUNK", 1000)
    source = tmp_path / "source.bin"
    source.write_bytes(bytes(range(256)) * 37)  # 9,472 바이트, 조각 10개

    # 앞부분만 올라간 상태에서 이어 올립니다.
    (root / "in").mkdir()
    (root / "in" / "data.bin").write_bytes(source.read_bytes()[:2500])
    transfer.put(base, TOKEN, source, "in/data.bin")
    assert (root / "in" / "data.bin").read_bytes() == source.read_bytes()

    # 받다가 끊긴 .part 에서 이어 받습니다.
    target = tmp_path / "out" / "data.bin"
    target.parent.mkdir()
    (target.parent / "data.bin.part").write_bytes(source.read_bytes()[:3000])
    transfer.get(base, TOKEN, "in/data.bin", target)
    assert target.read_bytes() == source.read_bytes()
    assert not (target.parent / "data.bin.part").exists()


def test_put_with_wrong_offset_reports_current_size(window):
    base, root = window
    (root / "a.bin").write_bytes(b"12345")
    with pytest.raises(urllib.error.HTTPError) as caught:
        _open(f"{base}/files/a.bin?offset=0", method="PUT", data=b"zz")
    assert caught.value.code == 409
    assert json.load(caught.value) == {"size": 5}


def test_range_request_returns_partial_content(window):
    base, root = window
    (root / "r.bin").write_bytes(b"abcdefghij")
    with _open(f"{base}/files/r.bin", headers={"Range": "bytes=2-5"}) as response:
        assert response.status == 206
        assert response.headers["Content-Range"] == "bytes 2-5/10"
        assert response.read() == b"cdef"


def test_listing_hash_matches_file(window, tmp_path):
    base, root = window
    (root / "x.txt").write_bytes(b"hello")
    rows = transfer.listing(base, TOKEN)
    assert rows["x.txt"]["size"] == 5
    assert rows["x.txt"]["sha256"] == transfer.sha256_of(root / "x.txt")


def test_close_asks_the_pod_to_shut_down_once(window):
    base, root = window
    transfer.close(base, TOKEN)
    assert (root / "in" / "SHUTDOWN").exists()
    transfer.close(base, TOKEN)  # 두 번째는 409 를 받아도 멈추지 않는다
