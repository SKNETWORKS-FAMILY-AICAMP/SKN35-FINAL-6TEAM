"""상담 도메인의 읽기 사전(음성 상태 API 가 화면에 내려 주는 값)을 JSON 으로 씁니다.

평가 문장을 만들 때 쓴 사전을 그대로 남겨 두려고 씁니다. 백엔드 사전이 바뀌어도 평가 세트는 이 판으로 고정됩니다.

    backend/.venv/Scripts/python.exe voice-tts/eval/export_dictionary.py voice-tts/eval/sets/dictionary.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.voice.profile import voice_profile  # noqa: E402

DOMAINS = ("hardware", "interior")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        raise SystemExit("사용: export_dictionary.py <출력 JSON>")
    out = {
        domain: [entry.model_dump() for entry in voice_profile(domain).reading()]
        for domain in DOMAINS
    }
    Path(args[0]).write_text(
        json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps({domain: len(entries) for domain, entries in out.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
