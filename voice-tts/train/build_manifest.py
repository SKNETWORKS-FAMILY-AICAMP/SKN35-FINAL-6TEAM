"""KSS 학습 묶음으로 VoxCPM2 미세조정 목록(JSONL)을 만듭니다(파드 안).

    python voice-tts/train/build_manifest.py --kss /workspace/data/kss --target train_30m \
        --out /workspace/data/train_30m

- 입력: prep_kss.py 가 --groups 에 같은 학습 묶음(train_30m 이나 train_3h)을 넣어 쓴 wav/<행>.wav 와 texts.jsonl
- 클립 앞 무음은 최대 100ms, 끝 무음은 250ms 로 맞춘다. 끝을 바짝 자르면 모델이 끝말 자르기를 배운다
- 이을 묶음(concat)은 가운데 클립 끝을 60ms 남기고 250ms 무음을 넣어 한 파일로 잇는다. 글은 띄어 잇는다
- 표본의 약 40% 에 같은 묶음의 다른 단일 클립(3~9초)을 ref_audio 로 단다(공식 안내 30~50%)
- 결과: <out>/wav/*.wav, <out>/train.jsonl({audio, text, duration, ref_audio?, ref_duration?}), <out>/stats.json
- 소리 경로는 절대 경로로 적는다. 학습기는 datasets 의 Audio 로 경로를 그대로 열어서, 상대 경로는 작업 폴더 기준이 된다
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "voice-tts"))

from engines.audio import frame_rms, read_wav, write_wav  # noqa: E402

LEAD_MS = 100
TAIL_MS = 250
JOIN_MS = 250
MID_TAIL_MS = 60  # 이을 때 가운데 클립 끝의 잦아드는 소리는 남긴다
REF_SHARE = 0.4
FRAME = 10


def voiced_span(samples: np.ndarray, rate: int) -> tuple[int, int] | None:
    """소리가 있는 첫 표본과 마지막 표본 다음 자리. 기준은 잘림 판정과 같은 p95 의 5%."""
    rms = frame_rms(samples, rate, FRAME)
    loud = float(np.percentile(rms, 95)) if rms.size else 0.0
    voiced = np.flatnonzero(rms >= max(loud * 0.05, 1e-4))
    if voiced.size == 0:
        return None
    size = rate * FRAME // 1000
    return int(voiced[0]) * size, min(len(samples), (int(voiced[-1]) + 1) * size)


def trim(samples: np.ndarray, rate: int, *, lead_ms: int, tail_ms: int) -> np.ndarray:
    """앞 무음은 lead_ms 까지만 남기고, 끝 무음은 정확히 tail_ms 가 되게 자르거나 채운다."""
    span = voiced_span(samples, rate)
    if span is None:
        raise ValueError("소리가 없는 클립")
    start = max(0, span[0] - rate * lead_ms // 1000)
    voiced = np.asarray(samples[start : span[1]], dtype=np.float32)
    tail = np.asarray(samples[span[1] : span[1] + rate * tail_ms // 1000], dtype=np.float32)
    pad = np.zeros(rate * tail_ms // 1000 - len(tail), dtype=np.float32)
    return np.concatenate([voiced, tail, pad])


def join(clips: list[np.ndarray], rate: int) -> np.ndarray:
    gap = np.zeros(rate * JOIN_MS // 1000, dtype=np.float32)
    parts: list[np.ndarray] = []
    for index, clip in enumerate(clips):
        if index:
            parts.append(gap)
        parts.append(clip)
    return np.concatenate(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kss", type=Path, required=True, help="prep_kss.py 의 --out")
    parser.add_argument("--splits", type=Path, default=ROOT / "voice-tts/data/kss_splits.json")
    parser.add_argument("--target", choices=["train_30m", "train_3h"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    splits = json.loads(args.splits.read_text(encoding="utf-8"))
    entry = splits[args.target]
    heldout = set(splits["heldout"])
    texts = {
        row["id"]: row["expanded"]
        for row in map(json.loads, (args.kss / "texts.jsonl").read_text("utf-8").splitlines())
    }
    members = list(entry["single"]) + [i for group in entry["concat"] for i in group]
    if heldout & set(members):
        raise SystemExit("평가용 클립이 학습 묶음에 섞였습니다")
    missing = [i for i in members if i not in texts]
    if missing:
        raise SystemExit(f"prep_kss 가 쓰지 않은 클립 {len(missing)}개(예: {missing[:3]})")

    wav_dir = args.out / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)
    samples: list[dict] = []
    singles: list[dict] = []
    for row_id in entry["single"]:
        audio, rate = read_wav(args.kss / "wav" / f"{row_id:05d}.wav")
        clip = trim(audio, rate, lead_ms=LEAD_MS, tail_ms=TAIL_MS)
        name = f"s{row_id:05d}.wav"
        write_wav(wav_dir / name, clip, rate)
        samples.append(
            {
                "audio": str((wav_dir / name).resolve()),
                "text": texts[row_id],
                "duration": len(clip) / rate,
            }
        )
        singles.append(samples[-1])
    for group in entry["concat"]:
        clips, rate = [], None
        for position, row_id in enumerate(group):
            audio, rate = read_wav(args.kss / "wav" / f"{row_id:05d}.wav")
            last = position == len(group) - 1
            clips.append(
                trim(audio, rate, lead_ms=LEAD_MS, tail_ms=TAIL_MS if last else MID_TAIL_MS)
            )
        clip = join(clips, rate)
        name = "c" + "-".join(f"{i:05d}" for i in group) + ".wav"
        write_wav(wav_dir / name, clip, rate)
        text = " ".join(texts[i] for i in group)
        samples.append(
            {"audio": str((wav_dir / name).resolve()), "text": text, "duration": len(clip) / rate}
        )

    rng = random.Random(splits["seed"])
    refs = [s for s in singles if 3.0 <= s["duration"] <= 9.0]
    for sample in samples:
        if refs and rng.random() < REF_SHARE:
            ref = rng.choice([r for r in refs if r is not sample] or refs)
            sample["ref_audio"], sample["ref_duration"] = ref["audio"], ref["duration"]
    for sample in samples:
        sample["duration"] = round(sample["duration"], 3)
        if "ref_duration" in sample:
            sample["ref_duration"] = round(sample["ref_duration"], 3)

    lost = [
        path
        for s in samples
        for path in (s["audio"], s.get("ref_audio"))
        if path and not (Path(path).is_absolute() and Path(path).is_file())
    ]
    if lost:
        raise SystemExit(f"목록의 소리 파일 {len(lost)}개를 찾지 못했습니다(예: {lost[:2]})")
    manifest = "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in samples).encode("utf-8")
    (args.out / "train.jsonl").write_bytes(manifest)
    stats = {
        "target": args.target,
        "samples": len(samples),
        "single": len(entry["single"]),
        "concat": len(entry["concat"]),
        "with_ref": sum(1 for s in samples if "ref_audio" in s),
        "seconds": round(sum(s["duration"] for s in samples), 1),
        "max_seconds": max(s["duration"] for s in samples),
        "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
    }
    (args.out / "stats.json").write_bytes(json.dumps(stats, indent=1).encode("utf-8"))
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
