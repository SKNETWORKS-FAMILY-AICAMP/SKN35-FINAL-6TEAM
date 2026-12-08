"""팀 QA 시트의 상담 답으로 잘림 시험 세트와 봉인 세트를 만듭니다.

답 글은 저장소 밖(--out-dir)에 두고, 저장소에는 고른 문장 번호와 파일 해시만 남깁니다(--manifest).

    backend/.venv/Scripts/python.exe voice-tts/eval/qa_sets.py \
        --csv <QA 시트 '모델 분류' 탭 CSV> --out-dir C:/dev/buildwise-voice-data/eval \
        --manifest voice-tts/eval/sets/qa_manifest.json

- 잘림 시험 세트(qa_sentences.jsonl): BUILDWISE 답 전부를 실서비스와 같은 길(spoken.ts 의 answer)로 나눈 문장
- 봉인 세트(sealed_40.jsonl): PC 상담 문장 40개. 영문 이름이나 숫자가 든 문장 28개와 나머지 12개를 한 답에서 하나씩만
  고른다. 체크포인트를 고를 때는 쓰지 않고 마지막에 한 번만 잰다
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = 20261208
SEALED = {"named": 28, "plain": 12}
MIN_LETTERS = 8
# 질문으로 상담 도메인을 가른다. '방열판', '방식', '방법' 이 가구로 잡히지 않게 '방' 하나로는 보지 않는다.
INTERIOR = re.compile(
    r"소파|침대|책상|테이블|조명|의자|옷장|가구|거실|인테리어|러그|수납|매트리스|식탁|방 (크기|스타일|인테리어)"
)
STAMP = re.compile(r"^AI 상담 직원\s*\d{2}:\d{2}:\d{2}\s*")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_answers(csv_path: Path) -> list[dict]:
    with csv_path.open(encoding="utf-8-sig", newline="") as src:
        rows = list(csv.reader(src))
    head = next(i for i, row in enumerate(rows) if len(row) > 1 and row[1].strip() == "대상 서비스")
    answers, service = [], ""
    for row in rows[head + 1 :]:
        if row[1].strip():  # 병합된 칸은 첫 행에만 값이 있다
            service = row[1].strip()
        if service != "BUILDWISE" or not row[5].strip():
            continue
        question = " ".join(row[4].split())
        answers.append(
            {
                "id": f"qa{int(row[0]):03d}",
                "text": STAMP.sub("", row[5].replace("\r\n", "\n").replace("\r", "\n")).strip(),
                "domain": "interior" if INTERIOR.search(question) else "hardware",
                "mode": "answer",
            }
        )
    return answers


def pick_sealed(sentences: list[dict], seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    seen, pool = set(), []
    for item in sentences:
        letters = re.sub(r"[\s\W]", "", item["korean"])
        if item["domain"] != "hardware" or len(letters) < MIN_LETTERS or item["server"] in seen:
            continue
        seen.add(item["server"])
        pool.append(item)
    rng.shuffle(pool)
    picked, used = {"named": [], "plain": []}, set()
    for item in pool:
        kind = "named" if re.search(r"[A-Za-z0-9]", item["written"]) else "plain"
        if item["source"] in used or len(picked[kind]) >= SEALED[kind]:
            continue
        picked[kind].append(item)
        used.add(item["source"])
    if any(len(picked[kind]) < count for kind, count in SEALED.items()):
        raise SystemExit(
            f"봉인 세트를 다 채우지 못했습니다: { {k: len(v) for k, v in picked.items()} }"
        )
    return sorted(picked["named"] + picked["plain"], key=lambda item: item["id"])


def write_jsonl(path: Path, items: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
        encoding="utf-8",
        newline="\n",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument(
        "--dictionary", type=Path, default=ROOT / "voice-tts/eval/sets/dictionary.json"
    )
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args(argv)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    answers = read_answers(args.csv)
    answers_path = args.out_dir / "qa_answers.jsonl"
    sentences_path = args.out_dir / "qa_sentences.jsonl"
    sealed_path = args.out_dir / "sealed_40.jsonl"
    write_jsonl(answers_path, answers)
    subprocess.run(
        [
            "node",
            str(ROOT / "voice-tts/eval/spoken.ts"),
            str(answers_path),
            str(args.dictionary),
            str(sentences_path),
        ],
        check=True,
        cwd=ROOT,
    )
    sentences = [
        json.loads(line) for line in sentences_path.read_text(encoding="utf-8").splitlines() if line
    ]
    sealed = pick_sealed(sentences)
    write_jsonl(sealed_path, sealed)

    manifest = {
        "source": "팀 QA 시트 '모델 분류' 탭의 BUILDWISE 답(CSV 내보내기). 글은 저장소 밖에 둔다",
        "csv_sha256": sha256(args.csv),
        "dictionary_sha256": sha256(args.dictionary),
        "answers": len(answers),
        "answers_by_domain": {
            d: sum(a["domain"] == d for a in answers) for d in ("hardware", "interior")
        },
        "sentences": len(sentences),
        "files": {path.name: sha256(path) for path in (answers_path, sentences_path, sealed_path)},
        "sealed": {
            "seed": SEED,
            "rule": "PC 상담 문장, 글자 8개 이상, 같은 서버용 글은 한 번만, 한 답에서 하나만. 영문이나 숫자가 든 문장 28개, 나머지 12개",
            "ids": [item["id"] for item in sealed],
        },
    }
    args.manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {k: manifest[k] for k in ("answers", "answers_by_domain", "sentences", "files")},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
