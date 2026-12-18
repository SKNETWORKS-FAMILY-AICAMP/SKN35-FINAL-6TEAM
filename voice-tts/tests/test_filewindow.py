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


def test_digest_mode_accepts_only_the_token_behind_the_hash(tmp_path):
    import hashlib

    store = filewindow.Store(tmp_path / "root")
    digest = hashlib.sha256(TOKEN.encode()).hexdigest()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), filewindow.make_handler(store, token_sha256=digest.upper())
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with _open(f"{base}/list") as response:
            assert json.loads(response.read()) == []
        for wrong in ("wrong" * 10, digest, ""):
            with pytest.raises(urllib.error.HTTPError) as caught:
                _open(f"{base}/list", token=wrong)
            assert caught.value.code == 401
    finally:
        server.shutdown()


def test_main_refuses_a_malformed_digest_or_a_short_token(monkeypatch, tmp_path):
    monkeypatch.setenv("FILE_TOKEN_SHA256", "abc")
    assert filewindow.main(["--root", str(tmp_path)]) == 2
    monkeypatch.delenv("FILE_TOKEN_SHA256")
    monkeypatch.setenv("FILE_TOKEN", "short")
    assert filewindow.main(["--root", str(tmp_path)]) == 2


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


def test_follow_pulls_each_pack_as_it_is_marked_then_closes(window, tmp_path):
    base, root = window
    pack = root / "pack"
    pack.mkdir()
    (pack / "wav-a.tar").write_bytes(b"a" * 3000)
    (pack / "wav-a.tar.sha256").write_text("marker")
    (pack / "wav-b.tar.part").write_bytes(b"half")  # 아직 묶는 중이라 받지 않는다
    seen_before_done = []

    def finish_on_pod(_seconds):
        seen_before_done.append(sorted(p.name for p in (tmp_path / "local").iterdir()))
        (pack / "wav-b.tar.part").rename(pack / "wav-b.tar")
        (pack / "results.tar").write_bytes(b"r" * 10)
        sums = [f"{transfer.sha256_of(pack / n)}  ./{n}" for n in ("wav-a.tar", "wav-b.tar", "results.tar")]
        (pack / "SHA256SUMS").write_text("\n".join(sums) + "\n")
        (root / "DONE").write_text("now")

    local = tmp_path / "local"
    code = transfer.follow(base, TOKEN, local, interval=0, close_when_done=True, sleep=finish_on_pod)
    assert code == 0
    assert seen_before_done == [["wav-a.tar"]]
    assert (local / "wav-a.tar").read_bytes() == b"a" * 3000
    assert (local / "wav-b.tar").read_bytes() == b"half"
    assert (local / "results.tar").exists() and (local / "SHA256SUMS").exists()
    assert not list(local.glob("*.part")) and not list(local.glob("*.sha256"))
    assert (root / "in" / "SHUTDOWN").exists()


def test_follow_does_not_close_when_a_pack_does_not_match(window, tmp_path):
    base, root = window
    pack = root / "pack"
    pack.mkdir()
    (pack / "results.tar").write_bytes(b"r" * 10)
    (pack / "SHA256SUMS").write_text("0" * 64 + "  ./results.tar\n")
    (root / "DONE").write_text("now")
    ticks = iter(range(0, 10_000, 1000))
    code = transfer.follow(
        base, TOKEN, tmp_path / "local", interval=0, max_hours=1, close_when_done=True,
        sleep=lambda _s: None, clock=lambda: next(ticks),
    )
    assert code == 3
    assert not (root / "in" / "SHUTDOWN").exists()


def test_follow_gives_up_when_the_window_is_gone(monkeypatch, tmp_path):
    monkeypatch.setattr(transfer, "RETRIES", 1)
    monkeypatch.setattr(transfer.time, "sleep", lambda _s: None)
    server = ThreadingHTTPServer(("127.0.0.1", 0), filewindow.make_handler(filewindow.Store(tmp_path / "r"), TOKEN))
    gone = f"http://127.0.0.1:{server.server_address[1]}"
    server.server_close()
    code = transfer.follow(gone, TOKEN, tmp_path / "local", interval=0, give_up_minutes=0, sleep=lambda _s: None)
    assert code == 2


def test_follow_waits_through_404_while_the_pod_starts(monkeypatch, tmp_path):
    calls = []

    def starting(base, token):
        calls.append(base)
        raise urllib.error.HTTPError(f"{base}/list", 404, "Not Found", {}, None)

    monkeypatch.setattr(transfer, "listing", starting)
    ticks = iter(range(0, 100_000, 600))
    code = transfer.follow(
        "http://pod", TOKEN, tmp_path / "local", interval=0, give_up_minutes=30,
        sleep=lambda _s: None, clock=lambda: next(ticks),
    )  # fmt: skip
    assert code == 2
    assert len(calls) > 1
