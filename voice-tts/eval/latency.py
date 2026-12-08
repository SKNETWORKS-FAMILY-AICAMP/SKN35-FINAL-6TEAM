"""모델 서버까지 실제 경로로 지연을 잽니다(노트북). 프록시를 오간 시간과 서버의 합성, 대기 시간을 가릅니다.

    PYTHONUTF8=1 backend/.venv/Scripts/python.exe voice-tts/eval/latency.py \
        --url https://<파드>-8000.proxy.runpod.net --token-file <파일> \
        --texts <qa_trunc.jsonl> --field server --limit 100 --concurrency 2 --out <폴더>

- 요청 꼴은 백엔드 HttpProvider 와 같다(POST /speech, JSON, Bearer). 받은 음성은 백엔드 check_wav 로 본다
- RunPod 프록시는 파이썬 기본 User-Agent 를 막아서 User-Agent 를 따로 넣는다.
  --backend-check 를 주면 백엔드 HttpProvider 를 그대로(User-Agent 없이) 한 번 보내 결과를 적는다
- 실서비스처럼 문장 두 개를 동시에 보낸다(--concurrency). 처음 두 번은 데우기라 세지 않는다
- 결과: <폴더>/latency.jsonl(문장마다 시간과 길이. 글은 적지 않는다)와 summary.json. 음성은 저장하지 않는다
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.voice.speech import HttpProvider, SpeechSettings, check_wav  # noqa: E402

USER_AGENT = "buildwise-voice-latency/1"
FRONTEND_LIMIT_MS = 4_000  # 화면이 문장 하나를 기다리는 시간(serverSpeech.ts)


def percentile(values: list[float], q: float) -> float | None:
    """가장 가까운 순위 방식. 값이 없으면 None."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def summarize(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["status"] == 200]
    total = [r["total_ms"] for r in ok]
    synth = [r["synth_ms"] for r in ok if r.get("synth_ms") is not None]
    queue = [r["queue_ms"] for r in ok if r.get("queue_ms") is not None]
    travel = [
        r["total_ms"] - r["synth_ms"] - r["queue_ms"]
        for r in ok
        if r.get("synth_ms") is not None and r.get("queue_ms") is not None
    ]

    def stats(values: list[float]) -> dict:
        return {
            "p50": percentile(values, 0.5),
            "p90": percentile(values, 0.9),
            "max": max(values) if values else None,
        }

    return {
        "requests": len(rows),
        "ok": len(ok),
        "failed": len(rows) - len(ok),
        "total_ms": stats(total),
        "server_synth_ms": stats(synth),
        "server_queue_ms": stats(queue),
        "travel_ms": stats(travel),
        "within_4s": round(sum(1 for v in total if v <= FRONTEND_LIMIT_MS) / len(rows), 3)
        if rows
        else None,
        "audio_seconds_p50": percentile([r["audio_s"] for r in ok if r.get("audio_s")], 0.5),
        "chars_p50": percentile([r["chars"] for r in rows], 0.5),
    }


def send(url: str, token: str, text: str) -> dict:
    body = json.dumps({"text": text, "voice": "default"}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url.rstrip("/") + "/speech", data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "audio/wav")
    request.add_header("User-Agent", USER_AGENT)
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    begin = time.perf_counter()
    row: dict = {"chars": len(text)}
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
            row["status"] = response.status
            headers = response.headers
    except urllib.error.HTTPError as exc:
        row["status"] = exc.code
        row["total_ms"] = round((time.perf_counter() - begin) * 1000)
        return row
    except Exception as exc:  # 끊김, 시간 초과
        row["status"] = 0
        row["error"] = type(exc).__name__
        row["total_ms"] = round((time.perf_counter() - begin) * 1000)
        return row
    row["total_ms"] = round((time.perf_counter() - begin) * 1000)
    try:
        check_wav(data)
    except Exception:
        row["status"] = -1  # 200 이지만 백엔드가 받지 않을 음성
    for name, key, cast in (
        ("X-Synth-Ms", "synth_ms", int),
        ("X-Queue-Ms", "queue_ms", int),
        ("X-Audio-Seconds", "audio_s", float),
    ):
        value = headers.get(name)
        row[key] = cast(value) if value is not None else None
    row["bytes"] = len(data)
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--texts", type=Path, required=True, help="JSONL")
    parser.add_argument("--field", default="server")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--label", default="server")
    parser.add_argument("--backend-check", action="store_true")
    args = parser.parse_args(argv)

    token = args.token_file.read_text(encoding="utf-8").strip()
    rows = [
        json.loads(line) for line in args.texts.read_text(encoding="utf-8").splitlines() if line
    ]
    items = [(r.get("id"), r[args.field]) for r in rows if r.get(args.field)][: args.limit]
    args.out.mkdir(parents=True, exist_ok=True)

    result: dict = {"label": args.label, "concurrency": args.concurrency}
    if args.backend_check:
        provider = HttpProvider(SpeechSettings(provider="http", url=args.url, token=token))
        try:
            check_wav(provider.synthesize(items[0][1]))
            result["backend_http_provider"] = "ok"
        except Exception as exc:
            result["backend_http_provider"] = f"{type(exc).__name__}: {exc}"[:200]

    for _, text in items[:2]:  # 데우기
        send(args.url, token, text)

    measured: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for start in range(0, len(items), args.concurrency):
            batch = items[start : start + args.concurrency]
            for (item_id, _), row in zip(
                batch, pool.map(lambda pair: send(args.url, token, pair[1]), batch), strict=True
            ):
                measured.append({"id": item_id, "batch": start // args.concurrency, **row})

    with (args.out / "latency.jsonl").open("w", encoding="utf-8", newline="\n") as out:
        for row in measured:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    result.update(summarize(measured))
    (args.out / "summary.json").write_bytes(
        json.dumps(result, ensure_ascii=False, indent=1).encode("utf-8")
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
