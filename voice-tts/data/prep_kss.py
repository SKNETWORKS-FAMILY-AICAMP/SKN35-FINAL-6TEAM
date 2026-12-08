"""KSS parquet 를 받아 고른 행의 WAV 와 글을 씁니다(파드 안).

    python voice-tts/data/prep_kss.py --out /workspace/data/kss --groups heldout,reference_candidates,centroid

- 받는 판은 kss_splits.json 에 적힌 revision 으로 고정한다
- parquet 를 파일 이름 순서로 읽고, 행 순서 해시가 kss_splits.json 의 text_order_sha256 과 다르면 멈춘다
- 오디오는 parquet 에 든 바이트를 soundfile 로 풀어 원래 표본율의 16비트 모노 WAV 로 쓴다. 학습용 자르기와 잇기는 여기서 하지 않는다
- centroid: 화자 중심을 잴 학습 쪽 표본 300개(train_3h 단일 클립에서 시드로 고름)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "voice-tts"))

from engines.audio import write_wav  # noqa: E402

REPO_ID = "Bingsu/KSS_Dataset"
CENTROID_SAMPLE = 300


def selected_ids(splits: dict, groups: list[str], seed: int) -> dict[int, list[str]]:
    chosen: dict[int, list[str]] = {}

    def add(ids, name):
        for i in ids:
            chosen.setdefault(int(i), []).append(name)

    for group in groups:
        if group == "centroid":
            pool = sorted(splits["train_3h"]["single"])
            add(random.Random(seed).sample(pool, min(CENTROID_SAMPLE, len(pool))), group)
        elif group in ("train_30m", "train_3h"):
            entry = splits[group]
            add(entry["single"], group)
            add([i for g in entry["concat"] for i in g], group)
        else:
            add(splits[group], group)
    return chosen


def iter_rows(files: list[Path]):
    import pyarrow.parquet as pq

    row_id = 0
    for path in files:
        table = pq.ParquetFile(path)
        for batch in table.iter_batches(
            batch_size=256, columns=["audio", "expanded_script", "duration"]
        ):
            for record in batch.to_pylist():
                yield row_id, record
                row_id += 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--splits", type=Path, default=ROOT / "voice-tts/data/kss_splits.json")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--groups", default="heldout,reference_candidates,centroid")
    parser.add_argument("--parquet-dir", type=Path, help="이미 받은 parquet 폴더(없으면 받는다)")
    args = parser.parse_args(argv)

    splits = json.loads(args.splits.read_text(encoding="utf-8"))
    if args.parquet_dir is None:
        from huggingface_hub import snapshot_download

        args.parquet_dir = Path(
            snapshot_download(
                REPO_ID,
                repo_type="dataset",
                revision=splits["revision"],
                allow_patterns=["*.parquet"],
            )
        )
    files = sorted(args.parquet_dir.rglob("*.parquet"))
    if not files:
        raise SystemExit(f"parquet 가 없습니다: {args.parquet_dir}")

    import soundfile

    chosen = selected_ids(splits, args.groups.split(","), splits["seed"])
    wav_dir = args.out / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)
    texts, digest, rows = [], hashlib.sha256(), 0
    for row_id, record in iter_rows(files):
        digest.update(("\n" if row_id else "").encode() + record["expanded_script"].encode("utf-8"))
        rows += 1
        if row_id not in chosen:
            continue
        data = (record["audio"] or {}).get("bytes")
        if not data:
            raise SystemExit(f"{row_id} 행에 오디오 바이트가 없습니다")
        samples, rate = soundfile.read(io.BytesIO(data), dtype="float32", always_2d=True)
        write_wav(wav_dir / f"{row_id:05d}.wav", samples.mean(axis=1), rate)
        texts.append(
            {
                "id": row_id,
                "expanded": record["expanded_script"],
                "duration": round(float(record["duration"]), 3),
                "groups": chosen[row_id],
            }
        )
    if digest.hexdigest() != splits["text_order_sha256"] or rows != splits["counts"]["rows"]:
        raise SystemExit("행 순서나 개수가 분리 목록과 다릅니다. 행 번호를 믿을 수 없어 멈춥니다.")
    (args.out / "texts.jsonl").write_text(
        "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in texts), encoding="utf-8"
    )
    print(
        json.dumps({"rows": rows, "written": len(texts), "files": len(files)}, ensure_ascii=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
