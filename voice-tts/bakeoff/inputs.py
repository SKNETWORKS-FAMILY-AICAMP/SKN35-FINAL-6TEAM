"""파드로 올릴 잘림 시험 문장(봉인 40개를 뺀 것)을 만듭니다(노트북).

    python voice-tts/bakeoff/inputs.py --qa-dir C:/dev/buildwise-voice-data/eval --out <폴더>

- qa_sentences.jsonl 과 sealed_40.jsonl 의 해시가 sets/qa_manifest.json 과 같은지 먼저 본다
- 파드에는 번호와 서버 음성용 글만 보낸다. 원문과 전부 한글 글은 노트북에만 둔다
- 올린 뒤 끝났음을 알리는 <이름>.sha256 도 같이 쓴다(파드는 이 값이 맞을 때만 읽는다)
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "voice-tts/eval/sets/qa_manifest.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def trunc_rows(sentences: list[dict], sealed: list[dict]) -> list[dict]:
    sealed_ids = {row["id"] for row in sealed}
    return [
        {"id": row["id"], "server": row["server"]}
        for row in sentences
        if row["id"] not in sealed_ids
    ]


def write_with_hash(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    path.with_name(path.name + ".sha256").write_bytes((digest + "\n").encode())
    return digest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--qa-dir", type=Path, required=True, help="qa_sets.py 가 쓴 폴더")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    expected = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    for name in ("qa_sentences.jsonl", "sealed_40.jsonl"):
        if sha256(args.qa_dir / name) != expected[name]:
            raise SystemExit(f"{name} 의 해시가 qa_manifest.json 과 다릅니다")
    rows = trunc_rows(
        read_jsonl(args.qa_dir / "qa_sentences.jsonl"), read_jsonl(args.qa_dir / "sealed_40.jsonl")
    )
    digest = write_with_hash(args.out / "qa_trunc.jsonl", rows)
    print(json.dumps({"rows": len(rows), "sha256": digest}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
