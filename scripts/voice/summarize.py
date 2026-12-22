"""측정 JSON 줄을 n · 가운데값 · 최댓값 표로 줄입니다. 표본이 작으면 백분위 대신 최댓값을 봅니다.

python scripts/voice/summarize.py backend tmp/voice/backend.jsonl
python scripts/voice/summarize.py tts tmp/voice/tts.jsonl
python scripts/voice/summarize.py turns tmp/voice/turns-*.json     # 화면 턴 기록 내보내기(buildwise-voice-timing/1)

말 끝 판정 A와 B(?eot=b)를 견줄 때는 파일을 방식별로 나눠 두 번 돌립니다. 섞이면 마지막 줄에 알립니다.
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


# 실제 목소리 끝(측정 화면의 소리 크기 감지기)에서 재는 구간. 목소리가 끝나기 전에 판정하면 음수라 버리지 않습니다.
VOICE_INTERVALS = {
    "실제 말 끝 대기": ("voiceEnd", "endpoint"),
    "받아쓰기 끝 신호 지연": ("voiceEnd", "speechEnd"),
    "실제 말 끝부터 요청": ("voiceEnd", "requestSent"),
}
SLOW_ENDPOINT_MS = 2000

INTERVALS = {
    "말 끝 대기": ("speechEnd", "endpoint"),
    "서버 받아쓰기": ("speechEnd", "transcribed"),
    "첫 소리(즉시 반응 포함)": ("endpoint", "firstAudio"),
    "첫 내용 문장 소리": ("endpoint", "firstContentAudio"),
    "서버 응답": ("requestSent", "firstReply"),
    "답 도착 → 첫 내용 소리": ("firstReply", "firstContentAudio"),
}


def turns(paths: list[Path]) -> list[str]:
    docs = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    records = [turn for doc in docs for turn in doc["turns"]]
    modes = sorted({(doc.get("meta") or {}).get("eot", "a") for doc in docs})

    def between(start: str, end: str) -> list[float]:
        return [
            t["marks"][end] - t["marks"][start]
            for t in records
            if start in t["marks"] and end in t["marks"]
        ]

    out = [row(name, between(start, end)) for name, (start, end) in VOICE_INTERVALS.items()]
    for name, (start, end) in INTERVALS.items():
        out.append(row(name, [v for v in between(start, end) if v >= 0]))
    gaps = [g for t in records for g in t.get("sentenceGapsMs", [])]
    out.append(row("문장 사이 공백", gaps))
    flags = {
        k: sum(1 for t in records if t.get(k))
        for k in ("ack", "shortened", "progress", "late", "bargeIn")
    }
    out.append(
        f"\n턴 {len(records)}개 · 즉시 반응 {flags['ack']} · 줄여 읽음 {flags['shortened']} · "
        f"진행 안내 {flags['progress']} · 90초 넘김 {flags['late']} · 끼어들기 {flags['bargeIn']}"
    )
    measured = [t for t in records if "voiceEnd" in t["marks"]]
    slow = sum(
        1
        for t in measured
        if "endpoint" in t["marks"]
        and t["marks"]["endpoint"] - t["marks"]["voiceEnd"] > SLOW_ENDPOINT_MS
    )
    resumed = [t for t in records if "voiceAfterEndpoint" in t["marks"]]
    during_audio = sum(
        1
        for t in resumed
        if "firstAudio" in t["marks"]
        and t["marks"]["voiceAfterEndpoint"] >= t["marks"]["firstAudio"]
    )
    out.append(
        f"실제 말 끝을 잰 턴 {len(measured)}개 · 끊김 의심 {len(resumed)}"
        f"(상담원 소리가 난 뒤 {during_audio}) · 판정 늦음(2초 넘게) {slow}"
    )
    flushed = [t["flush"] for t in records if t.get("flush")]
    stall = sum(1 for f in flushed if f.get("trigger") == "stall")
    interim = sum(1 for f in flushed if f.get("interim"))
    mode_note = "와 ".join(m.upper() for m in modes) or "A"
    out.append(
        f"말 끝 판정 {mode_note} · 일찍 확정 {len(flushed)}(주변 소리 상한 {stall}, 잠정 글 {interim})"
    )
    if len(modes) > 1:
        out.append("A와 B 기록이 섞였습니다. 방식별로 나눠 다시 돌려 견주세요.")
    return out


def main() -> None:
    kind, *files = sys.argv[1:]
    paths = [Path(f) for f in files]
    lines = {"backend": backend, "tts": tts, "turns": turns}[kind](paths)
    print("| 구간 | n | 가운데값 | 최댓값 |\n|---|---|---|---|")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
