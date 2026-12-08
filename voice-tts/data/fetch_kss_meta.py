"""KSS 의 글과 길이만 Hugging Face 행 조회 API 로 받습니다(오디오는 받지 않음).

받은 글은 KSS 데이터의 일부라 저장소 밖에 둡니다. 저장소에는 행 번호만 남깁니다.

    python voice-tts/data/fetch_kss_meta.py --out C:/dev/buildwise-voice-data/kss_meta.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DATASET = "Bingsu/KSS_Dataset"
REVISION = "48fdfd7ab1dbc1a62e4e8a8b9f4c360259d51d3c"  # 2026-12-08 에 받은 판
ROWS_API = "https://datasets-server.huggingface.co/rows"
INFO_API = f"https://huggingface.co/api/datasets/{DATASET}"
PAGE = 100
USER_AGENT = "buildwise-voice-tts/1"


def _get_json(url: str) -> dict:
    delay = 2.0
    for attempt in range(1, 7):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"{type(exc).__name__}, {attempt}/6 다시 시도", file=sys.stderr)
            time.sleep(delay)
            delay = min(delay * 2, 30)
    raise SystemExit(f"받기 실패: {url}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    current = _get_json(INFO_API).get("sha")
    if current != REVISION:
        raise SystemExit(f"데이터 판이 바뀌었습니다: {current}. 행 번호가 달라질 수 있어 멈춥니다.")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    offset, total = 0, None
    while total is None or offset < total:
        page = _get_json(
            f"{ROWS_API}?dataset={DATASET}&config=default&split=train&offset={offset}&length={PAGE}"
        )
        total = page["num_rows_total"]
        for item in page["rows"]:
            row = item["row"]
            rows.append(
                {
                    "id": item["row_idx"],
                    "expanded": row["expanded_script"],
                    "original": row["original_script"],
                    "duration": round(float(row["duration"]), 3),
                }
            )
        offset += PAGE
        print(f"{min(offset, total)}/{total}", file=sys.stderr)
        time.sleep(0.2)

    rows.sort(key=lambda r: r["id"])
    if [r["id"] for r in rows] != list(range(total)):
        raise SystemExit("행 번호가 빠지거나 겹쳤습니다.")
    with args.out.open("w", encoding="utf-8", newline="\n") as dst:
        for row in rows:
            dst.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"rows": total, "revision": REVISION, "out": str(args.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
