"""합성음 왕복: 평가 문장을 읽기 모델로 소리로 만들고, 서버 받아쓰기 모델로 다시 받아씁니다.

사람이 쓴 받아쓰기 변형 말고, 실제 받아쓰기 모델이 만든 오류로 정규화·연결을 재려고 씁니다.
합성음이라 사람 목소리보다 쉬운 조건입니다. 소리는 메모리에서만 쓰고 저장하지 않습니다.
목소리 두 개 × 용어 힌트 있음·없음으로 받아씁니다. 힌트는 누르고 말하기가 실제로 보내는 글(transcription_hint)입니다.

실행(저장소 루트, .env 의 OPENAI_API_KEY, 비용 있음. 문장 80개면 합성 160번·받아쓰기 320번):
  PYTHONPATH=backend uv run --directory backend --frozen python ../scripts/voice/synth_stt.py \
      --set ../data/voice_eval/hardware_test.jsonl --set ../data/voice_eval/interior_test.jsonl \
      --out ../../voice-eval-runs/synth_stt.jsonl
결과는 줄마다 {id, voice, hint, source, text, tts_ms, stt_ms} 입니다. eval_transcripts.py --extra 로 넘깁니다.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import dotenv_values

from app.voice.profile import voice_profile
from app.voice.speech import OpenAIProvider, SpeechSettings
from app.voice.transcription import OpenAITranscriber, TranscriptionSettings

VOICES = ("marin", "coral")


def _key() -> str:
    key = os.environ.get("OPENAI_API_KEY") or dotenv_values(
        Path(__file__).resolve().parents[2] / ".env"
    ).get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("OPENAI_API_KEY 가 없습니다.")
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", action="append", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--voices", default=",".join(VOICES), help="쉼표로 구분한 읽기 목소리")
    parser.add_argument(
        "--label", default="synthetic", help="결과의 source 앞부분(보류 세트는 holdout)"
    )
    args = parser.parse_args()

    key = _key()
    voices = tuple(v.strip() for v in args.voices.split(",") if v.strip())
    transcriber = OpenAITranscriber(TranscriptionSettings(provider="openai", openai_key=key))
    jobs = []
    for path in args.set:
        domain = "interior" if "interior" in path.name else "hardware"
        hint = voice_profile(domain).transcription_hint()
        for line in path.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            for voice in voices:
                jobs.append((item["id"], item["said"], voice, hint))

    providers = {
        voice: OpenAIProvider(SpeechSettings(provider="openai", voice=voice, openai_key=key))
        for voice in voices
    }

    def run(job: tuple[str, str, str, str]) -> list[dict]:
        item_id, said, voice, hint = job
        started = time.perf_counter()
        try:
            audio = providers[voice].synthesize(said)
        except Exception as exc:
            return [{"id": item_id, "voice": voice, "error": f"tts: {type(exc).__name__}"}]
        tts_ms = round((time.perf_counter() - started) * 1000)
        rows = []
        for with_hint in (True, False):
            began = time.perf_counter()
            try:
                text = transcriber.transcribe(audio, "audio/wav", hint if with_hint else "")
                error = None
            except Exception as exc:
                text, error = "", f"stt: {type(exc).__name__}"
            rows.append(
                {
                    "id": item_id,
                    "voice": voice,
                    "hint": with_hint,
                    "source": f"{args.label}-hint" if with_hint else f"{args.label}-nohint",
                    "text": text,
                    "tts_ms": tts_ms,
                    "stt_ms": round((time.perf_counter() - began) * 1000),
                    "error": error,
                }
            )
        return rows

    args.out.parent.mkdir(parents=True, exist_ok=True)
    count = errors = 0
    with (
        ThreadPoolExecutor(max_workers=args.workers) as pool,
        args.out.open("w", encoding="utf-8") as out,
    ):
        for rows in pool.map(run, jobs):
            for row in rows:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                count += 1
                errors += bool(row.get("error"))
    print(f"rows={count} errors={errors} -> {args.out}")


if __name__ == "__main__":
    main()
