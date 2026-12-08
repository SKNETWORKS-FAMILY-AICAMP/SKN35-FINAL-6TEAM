"""운영 설정 그대로 OpenAI marin 으로 평가 문장을 합성합니다(노트북). 결과 꼴은 bakeoff/run.py 와 같습니다.

    PYTHONUTF8=1 backend/.venv/Scripts/python.exe voice-tts/eval/marin.py --out <합성 폴더> \
        --kss-texts C:/dev/buildwise-voice-data/kss_meta.jsonl --qa <qa_trunc.jsonl>

- 백엔드 speech.py 의 설정 읽기(load_settings), 공급자(make_provider), check_wav 를 그대로 쓴다.
  공급자만 openai 로 고르고 모델, 목소리, 지시문은 백엔드 설정을 따른다. 키는 .env 에서 읽고 찍지 않는다
- 도메인 개발용은 같은 글을 세 번 보낸다(시드 자리에 반복 번호를 적는다)
- 보낼 글자 수가 --max-chars 를 넘으면 시작하지 않는다(백엔드의 하루 기본 한도는 30,000자)
- 다섯 번 내리 실패하면 멈춘다. 이미 만든 WAV 는 건너뛰어서 다시 돌리면 이어 간다
- 끝나면 <합성 폴더>/marin.tar 와 marin.tar.sha256 을 쓴다. 파드의 in/ 으로 올리면 받아쓰기에 같이 들어간다
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import io
import json
import sys
import tarfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "voice-tts"))

from app.voice.speech import check_wav, load_settings, make_provider  # noqa: E402
from bakeoff.run import build_items  # noqa: E402

LABEL = "marin"
STOP_AFTER_FAILURES = 5


def wav_path(root: Path, item: dict) -> Path:
    return root / LABEL / "wav" / item["set"] / f"{item['item']}__s{item['seed']}.wav"


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data), "rb") as src:
        return round(src.getnframes() / src.getframerate(), 3)


def pack(root: Path) -> str:
    tar_path = root / f"{LABEL}.tar"
    with tarfile.open(tar_path, "w") as tar:
        for path in sorted((root / LABEL).rglob("*")):
            if path.is_file():
                tar.add(path, arcname=path.relative_to(root).as_posix())
    digest = hashlib.sha256(tar_path.read_bytes()).hexdigest()
    tar_path.with_name(tar_path.name + ".sha256").write_bytes((digest + "\n").encode())
    return digest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out", type=Path, required=True, help="합성 폴더(그 안에 marin/ 을 만든다)"
    )
    parser.add_argument(
        "--kss-texts", type=Path, required=True, help="{id, expanded} 줄이 든 JSONL"
    )
    parser.add_argument("--splits", type=Path, default=ROOT / "voice-tts/data/kss_splits.json")
    parser.add_argument("--dev", type=Path, default=ROOT / "voice-tts/eval/sets/domain_dev.jsonl")
    parser.add_argument("--qa", type=Path)
    parser.add_argument("--sets", default="kss,dev,qa")
    parser.add_argument(
        "--dev-seeds", type=lambda s: [int(x) for x in s.split(",")], default=[1, 2, 3]
    )
    parser.add_argument(
        "--workers", type=int, default=2, help="동시 요청 수(실서비스는 첫 두 문장을 동시에 받는다)"
    )
    parser.add_argument("--max-chars", type=int, default=25_000)
    args = parser.parse_args(argv)

    settings = dataclasses.replace(load_settings(), provider="openai")
    provider = make_provider(settings)
    items = build_items(
        set(args.sets.split(",")),
        splits=args.splits,
        kss_texts=args.kss_texts,
        dev=args.dev,
        qa=args.qa,
        dev_seeds=args.dev_seeds,
    )
    todo = [item for item in items if not wav_path(args.out, item).exists()]
    chars = sum(len(item["text"]) for item in todo)
    if chars > args.max_chars:
        raise SystemExit(f"보낼 글자 수 {chars} 가 상한 {args.max_chars} 를 넘습니다")

    out = args.out / LABEL
    out.mkdir(parents=True, exist_ok=True)
    info = {
        "engine": "openai",
        "label": LABEL,
        "model": settings.model,
        "voice": settings.voice,
        "instructions_sha256": hashlib.sha256(settings.instructions.encode("utf-8")).hexdigest(),
        "settings_version": settings.version,
        "workers": args.workers,
        "items": len(items),
        "chars_sent": chars,
    }
    (out / "settings.json").write_bytes(
        json.dumps(info, ensure_ascii=False, indent=1).encode("utf-8")
    )

    def synthesize(item: dict):
        begin = time.perf_counter()
        try:
            data, error = check_wav(provider.synthesize(item["text"])), None
        except Exception as exc:  # SpeechError 와 그 밖의 실패. 메시지에 키는 들어가지 않는다
            data, error = None, f"{type(exc).__name__}: {exc}"[:300]
        return item, data, round((time.perf_counter() - begin) * 1000), error

    done = failed = in_row = 0
    with (
        (out / "meta.jsonl").open("a", encoding="utf-8", newline="\n") as meta,
        ThreadPoolExecutor(max_workers=args.workers) as pool,
    ):
        for start in range(0, len(todo), args.workers):
            for item, data, synth_ms, error in pool.map(
                synthesize, todo[start : start + args.workers]
            ):
                record = {
                    **item,
                    "label": LABEL,
                    "synth_ms": synth_ms,
                    "native_rate": 24_000,
                    "error": error,
                }
                if data is not None:
                    path = wav_path(args.out, item)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                    record["path"] = path.relative_to(args.out).as_posix()
                    record["seconds"] = wav_seconds(data)
                    done, in_row = done + 1, 0
                else:
                    failed, in_row = failed + 1, in_row + 1
                meta.write(json.dumps(record, ensure_ascii=False) + "\n")
                meta.flush()
            if in_row >= STOP_AFTER_FAILURES:
                print(f"{STOP_AFTER_FAILURES}번 내리 실패해서 멈춥니다", file=sys.stderr)
                break
    digest = pack(args.out)
    print(
        json.dumps(
            {"synthesized": done, "failed": failed, "items": len(items), "tar_sha256": digest}
        )
    )
    return 0 if in_row < STOP_AFTER_FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
