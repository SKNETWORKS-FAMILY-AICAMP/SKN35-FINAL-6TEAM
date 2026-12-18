"""노트북에서 파드의 파일 창구(pod/filewindow.py)로 파일을 받고 올립니다.

끊기면 받은 만큼에서 이어 갑니다. 끝나면 sha256 을 창구의 목록과 맞춰 봅니다.
토큰은 저장소 밖 파일에서 읽고 화면에 찍지 않습니다.

    python voice-tts/tools/transfer.py list --url https://<pod>-8000.proxy.runpod.net --token-file <파일>
    python voice-tts/tools/transfer.py get  --url ... --token-file ... --remote runs/a.tar --local D:/x/a.tar
    python voice-tts/tools/transfer.py put  --url ... --token-file ... --local wav.tar --remote in/wav.tar
    python voice-tts/tools/transfer.py close --url ... --token-file ...
    python voice-tts/tools/transfer.py follow --url ... --token-file ... --local-dir D:/x/run --close-when-done

close 는 결과를 다 받은 뒤에 씁니다. in/SHUTDOWN 을 올리면 파드 감시가 20초 안에 파드를 지웁니다(podspec.py).
지워졌는지는 팀 키로 파드 목록을 다시 봐서 확인합니다.

follow 는 파드가 pack/ 에 묶어 두는 대로 받아 둡니다. 작업 세션과 따로 돌게 띄웁니다.
<묶음>.sha256 표시가 생긴 묶음만 받고, DONE 이 생기면 pack/ 의 나머지와 SHA256SUMS 를 받아 맞춰 봅니다.
다 맞으면 --close-when-done 일 때 종료를 요청하고 끝납니다. 목록을 오래 못 받으면(파드가 지워졌거나 끊김) 멈춥니다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

CHUNK = 8 * 1024 * 1024
RETRIES = 8
TIMEOUT = 90
# RunPod 프록시는 파이썬 기본 User-Agent(Python-urllib)를 403 으로 막습니다(2026-12-08 확인).
USER_AGENT = "buildwise-voice-transfer/1"


def _request(url: str, token: str, *, method: str = "GET", data: bytes | None = None, headers=None):
    request = urllib.request.Request(url, method=method, data=data)
    request.add_header("User-Agent", USER_AGENT)
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def _retry(action, what: str):
    delay = 2.0
    for attempt in range(1, RETRIES + 1):
        try:
            return action()
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 401, 403, 404, 409, 413, 416):
                raise
            error = f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            error = type(exc).__name__
        print(f"{what}: {error}, {attempt}/{RETRIES} 다시 시도", file=sys.stderr)
        time.sleep(delay)
        delay = min(delay * 2, 30.0)
    raise SystemExit(f"{what}: {RETRIES}번 실패")


def listing(base: str, token: str) -> dict[str, dict]:
    def action():
        with _request(f"{base}/list", token) as response:
            return json.load(response)

    return {row["name"]: row for row in _retry(action, "목록")}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as src:
        while block := src.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def get(base: str, token: str, remote: str, local: Path) -> None:
    row = listing(base, token).get(remote)
    if row is None:
        raise SystemExit(f"창구에 {remote} 가 없습니다.")
    size = int(row["size"])
    local.parent.mkdir(parents=True, exist_ok=True)
    part = local.with_name(local.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    url = f"{base}/files/{quote(remote)}"
    with part.open("ab") as dst:
        while have < size:
            end = min(have + CHUNK, size) - 1

            def action(start=have, stop=end):
                with _request(url, token, headers={"Range": f"bytes={start}-{stop}"}) as response:
                    return response.read()

            block = _retry(action, f"받기 {have}/{size}")
            dst.write(block)
            dst.flush()
            have += len(block)
            print(f"받음 {have}/{size}", file=sys.stderr)
    actual = sha256_of(part)
    if actual != row["sha256"]:
        raise SystemExit(f"sha256 불일치: {remote}. {part} 를 지우고 다시 받으세요.")
    part.replace(local)
    print(json.dumps({"remote": remote, "local": str(local), "size": size, "sha256": actual}))


def put(base: str, token: str, local: Path, remote: str) -> None:
    size = local.stat().st_size
    url = f"{base}/files/{quote(remote)}"
    row = listing(base, token).get(remote)
    sent = int(row["size"]) if row else 0
    if sent > size:
        raise SystemExit(f"창구의 {remote} 가 보낼 파일보다 큽니다. 다른 이름으로 올리세요.")
    with local.open("rb") as src:
        while sent < size:
            src.seek(sent)
            block = src.read(CHUNK)

            def action(offset=sent, body=block):
                with _request(
                    f"{url}?offset={offset}",
                    token,
                    method="PUT",
                    data=body,
                    headers={"Content-Type": "application/octet-stream"},
                ) as response:
                    return int(json.load(response)["size"])

            try:
                sent = _retry(action, f"올리기 {sent}/{size}")
            except urllib.error.HTTPError as exc:
                if exc.code != 409:
                    raise
                sent = int(json.load(exc)["size"])
            print(f"올림 {sent}/{size}", file=sys.stderr)
    row = listing(base, token).get(remote)
    expected = sha256_of(local)
    if not row or row["sha256"] != expected:
        raise SystemExit(f"sha256 불일치: {remote}")
    print(json.dumps({"local": str(local), "remote": remote, "size": size, "sha256": expected}))


def close(base: str, token: str) -> None:
    """파드 감시에 지금 지우라고 알립니다. 이미 알렸으면(409) 그대로 둡니다."""
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def action():
        with _request(
            f"{base}/files/in/SHUTDOWN?offset=0",
            token,
            method="PUT",
            data=stamp.encode(),
            headers={"Content-Type": "application/octet-stream"},
        ):
            return "requested"

    try:
        state = _retry(action, "종료 요청")
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise
        state = "already requested"
    print(json.dumps({"shutdown": state, "at": stamp}))


def _pack_targets(rows: dict[str, dict], done: bool) -> list[str]:
    """받을 묶음. 표시(<이름>.sha256)가 생긴 묶음만 받고, DONE 뒤에는 pack/ 의 나머지도 받는다."""
    names = set()
    for name in rows:
        if not name.startswith("pack/") or name.endswith(".part"):
            continue
        if name.endswith(".sha256"):
            target = name[: -len(".sha256")]
            if target in rows:
                names.add(target)
        elif done:
            names.add(name)
    return sorted(names)


def _sums_mismatch(local_dir: Path) -> list[str]:
    """SHA256SUMS 에 적힌 묶음 가운데 노트북 파일과 맞지 않는 이름."""
    bad = []
    for line in (local_dir / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split(maxsplit=1)
        name = name.strip().lstrip("*").removeprefix("./")
        path = local_dir / name
        if not path.exists() or sha256_of(path) != digest:
            bad.append(name)
    return bad


def follow(
    base: str,
    token: str,
    local_dir: Path,
    *,
    interval: float = 120.0,
    max_hours: float = 8.0,
    give_up_minutes: float = 45.0,
    close_when_done: bool = False,
    sleep=time.sleep,
    clock=time.monotonic,
) -> int:
    """0 다 받음, 2 목록을 오래 못 받음, 3 시간 초과."""
    local_dir.mkdir(parents=True, exist_ok=True)
    started = last_ok = clock()
    verified: dict[str, str] = {}

    def log(event: str, **extra) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        print(json.dumps({"t": stamp, "event": event, **extra}, ensure_ascii=False), flush=True)

    while clock() - started < max_hours * 3600:
        try:
            rows = listing(base, token)
        except (SystemExit, urllib.error.HTTPError) as exc:
            # 파드가 막 켜져 창구가 아직 없거나 지워진 뒤에는 프록시가 404 를 돌려준다. 끊김과 같게 보고 기다린다.
            log("list-failed", error=str(exc))
            if clock() - last_ok >= give_up_minutes * 60:
                log("gave-up")
                return 2
            sleep(interval)
            continue
        last_ok = clock()
        done = "DONE" in rows
        for name in _pack_targets(rows, done):
            sha = rows[name]["sha256"]
            if verified.get(name) == sha:
                continue
            local = local_dir / name.removeprefix("pack/")
            if not (local.exists() and sha256_of(local) == sha):
                try:
                    get(base, token, name, local)
                except (SystemExit, urllib.error.HTTPError) as exc:
                    log("get-failed", name=name, error=str(exc))
                    part = local.with_name(local.name + ".part")
                    if "불일치" in str(exc) and part.exists():
                        part.unlink()
                    continue
                log("got", name=name, size=rows[name]["size"])
            verified[name] = sha
        if done and "pack/SHA256SUMS" in verified:
            bad = _sums_mismatch(local_dir)
            if not bad:
                log("complete", files=len(verified))
                if close_when_done:
                    close(base, token)
                return 0
            log("sums-mismatch", names=bad)
        sleep(interval)
    log("timeout")
    return 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["list", "get", "put", "close", "follow"])
    parser.add_argument("--url", required=True, help="https://<pod>-<port>.proxy.runpod.net")
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--remote")
    parser.add_argument("--local", type=Path)
    parser.add_argument("--local-dir", type=Path, help="follow 가 묶음을 받아 둘 폴더")
    parser.add_argument("--interval", type=float, default=120.0, help="follow 가 목록을 다시 보는 간격(초)")
    parser.add_argument("--max-hours", type=float, default=8.0)
    parser.add_argument("--give-up-minutes", type=float, default=45.0)
    parser.add_argument("--close-when-done", action="store_true")
    args = parser.parse_args(argv)
    token = args.token_file.read_text(encoding="utf-8").strip()
    base = args.url.rstrip("/")
    if args.action == "follow":
        if not args.local_dir:
            parser.error("follow 는 --local-dir 이 필요합니다.")
        return follow(
            base,
            token,
            args.local_dir,
            interval=args.interval,
            max_hours=args.max_hours,
            give_up_minutes=args.give_up_minutes,
            close_when_done=args.close_when_done,
        )
    if args.action == "close":
        close(base, token)
    elif args.action == "list":
        print(json.dumps(list(listing(base, token).values()), ensure_ascii=False, indent=1))
    elif args.action == "get":
        if not (args.remote and args.local):
            parser.error("get 은 --remote 와 --local 이 필요합니다.")
        get(base, token, args.remote, args.local)
    else:
        if not (args.remote and args.local):
            parser.error("put 은 --local 과 --remote 가 필요합니다.")
        put(base, token, args.local, args.remote)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
