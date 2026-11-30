"""측정 JSON 줄을 n · 가운데값 · 최댓값 표로 줄입니다. 표본이 작으면 백분위 대신 최댓값을 봅니다.

python scripts/voice/summarize.py backend tmp/voice/backend.jsonl
python scripts/voice/summarize.py tts tmp/voice/tts.jsonl
python scripts/voice/summarize.py turns tmp/voice/turns-*.json     # 화면 턴 기록 내보내기(buildwise-voice-timing/1)
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path


def row(name: str, values: list[float]) -> str:
    if not values:
        return f"| {name} | 0 | - | - |"
    return f"| {name} | {len(values)} | {statistics.median(values) / 1000:.2f}초 | {max(values) / 1000:.2f}초 |"


def backend(paths: list[Path]) -> list[str]:
    rows = [
        json.loads(line)
        for path in paths
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    chat = [r for r in rows if r["kind"].startswith("chat")]

    def spans(schema: str) -> list[float]:
        return [s["ms"] for r in chat for s in r["spans"] if s.get("schema") == schema]

    early = sum(
        1 for r in chat if not any(s.get("schema") == "consultation_reply" for s in r["spans"])
    )
    return [
        row("상담 답 한 턴(서버 전체)", [r["http_ms"] for r in chat]),
        row("1번 호출 Preference", spans("Preference")),
        row("2번 호출 consultation_reply", spans("consultation_reply")),
        row(
            "근거 검색", [s["ms"] for r in rows for s in r["spans"] if s["span"] == "rag.retrieve"]
        ),
        row("부품 DB 읽기", [s["ms"] for r in rows for s in r["spans"] if s["span"] == "db.read"]),
        f"\n1번 호출에서 끝난 턴(되묻기 등): {early}/{len(chat)}",
    ]


def tts(paths: list[Path]) -> list[str]:
    rows = [
        json.loads(line)
        for path in paths
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    out = []
    for model in sorted({r["model"] for r in rows}):
        ok = [r for r in rows if r["model"] == model and "error" not in r]
        out.append(
            row(
                f"{model} 첫 소리 조각",
                [r["first_100ms_audio_ms"] for r in ok if r["first_100ms_audio_ms"]],
            )
        )
        out.append(row(f"{model} 문장 전체", [r["whole_ms"] for r in ok]))
    return out


INTERVALS = {
    "말 끝 대기": ("speechEnd", "endpoint"),
    "서버 받아쓰기": ("speechEnd", "transcribed"),
    "첫 소리(즉시 반응 포함)": ("endpoint", "firstAudio"),
    "첫 내용 문장 소리": ("endpoint", "firstContentAudio"),
    "서버 응답": ("requestSent", "firstReply"),
    "답 도착 → 첫 내용 소리": ("firstReply", "firstContentAudio"),
}


def turns(paths: list[Path]) -> list[str]:
    records = [
        turn for path in paths for turn in json.loads(path.read_text(encoding="utf-8"))["turns"]
    ]
    out = []
    for name, (start, end) in INTERVALS.items():
        values = [
            t["marks"][end] - t["marks"][start]
            for t in records
            if start in t["marks"] and end in t["marks"]
        ]
        out.append(row(name, [v for v in values if v >= 0]))
    gaps = [g for t in records for g in t.get("sentenceGapsMs", [])]
    out.append(row("문장 사이 공백", gaps))
    flags = {
        k: sum(1 for t in records if t.get(k))
        for k in ("ack", "shortened", "progress", "late", "bargeIn")
    }
    out.append(
        f"\n턴 {len(records)}개 · 즉시 반응 {flags['ack']} · 줄여 읽음 {flags['shortened']} · "
        f"20초 안내 {flags['progress']} · 90초 넘김 {flags['late']} · 끼어들기 {flags['bargeIn']}"
    )
    return out


def main() -> None:
    kind, *files = sys.argv[1:]
    paths = [Path(f) for f in files]
    lines = {"backend": backend, "tts": tts, "turns": turns}[kind](paths)
    print("| 구간 | n | 가운데값 | 최댓값 |\n|---|---|---|---|")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
