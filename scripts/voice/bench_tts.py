"""OpenAI 음성 합성: 첫 소리 조각(100ms 분량)까지와 문장 전체를 받기까지의 시간을 같은 문장으로 잽니다.

실행: python scripts/voice/bench_tts.py --env .env --out tmp/voice/tts.jsonl [--models gpt-4o-mini-tts,tts-1]
키는 .env 에서 읽고 출력하지 않습니다. 비용: 문장 10개 × 모델 수, 문장당 약 0.001달러.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request

SENTENCES = [
    "네, 잠시만요.",
    "예산 백오십만 원이면 게임용으로 충분히 맞출 수 있어요.",
    "그래픽카드는 알티엑스 오공칠공을 먼저 추천드려요.",
    "씨피유는 라이젠 파이브 구육공공 엑스로 골랐어요.",
    "메모리는 디디알 파이브 육천 십육 기가 두 개예요.",
    "파워는 팔십 플러스 골드 팔백오십 와트라서 여유가 있어요.",
    "지금 합계는 백사십팔만 칠천 원이에요.",
    "케이스 크기와 그래픽카드 길이도 확인했어요.",
    "혹시 큐에이치디 모니터를 쓰고 계신가요?",
    "다른 부품도 바꿔 보고 싶으시면 말씀해 주세요.",
]
FIRST_AUDIO_BYTES = 4800  # 100 ms of 24 kHz 16-bit mono PCM


def key_from(env_path):
    with open(env_path, encoding="utf-8") as env:
        for line in env:
            m = re.match(r"^OPENAI_API_KEY=(.*)$", line.strip())
            if m:
                return m.group(1).strip().strip('"')
    raise SystemExit("OPENAI_API_KEY 가 .env 에 없습니다.")


def speak(key, model, text):
    body = {"model": model, "input": text, "voice": "coral", "response_format": "pcm"}
    if model.startswith("gpt-4o"):
        body["instructions"] = "밝고 차분한 매장 상담원처럼 또박또박 말한다."
    req = urllib.request.Request(
        "https://api.openai.com/v1/audio/speech",
        data=json.dumps(body, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    req.add_unredirected_header("Authorization", f"Bearer {key}")
    start = time.perf_counter()
    got = 0
    first = None
    with urllib.request.urlopen(req, timeout=30) as res:
        headers_at = time.perf_counter()
        while True:
            chunk = res.read1(16384)
            if not chunk:
                break
            got += len(chunk)
            if first is None and got >= FIRST_AUDIO_BYTES:
                first = time.perf_counter()
    end = time.perf_counter()

    def ms(at):
        return round((at - start) * 1000, 1) if at else None

    return {
        "model": model,
        "chars": len(text),
        "headers_ms": ms(headers_at),
        "first_100ms_audio_ms": ms(first),
        "whole_ms": ms(end),
        "audio_s": round(got / 48000, 2),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--env", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--models", default="gpt-4o-mini-tts,tts-1")
    a = p.parse_args()
    key = key_from(a.env)
    with open(a.out, "a", encoding="utf-8") as out:
        for model in a.models.split(","):
            for text in SENTENCES:
                try:
                    row = speak(key, model, text)
                except Exception as exc:  # record and continue
                    row = {"model": model, "chars": len(text), "error": type(exc).__name__}
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(row)


if __name__ == "__main__":
    main()
