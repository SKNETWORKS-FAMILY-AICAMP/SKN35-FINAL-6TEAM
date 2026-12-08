"""복제 기준 음성을 고릅니다(파드 안).

기준 음성 후보(해요체 6~9초) 가운데 화자 중심(학습 쪽 표본 300개 임베딩의 평균)에 가장 가까운 클립을 고른다.
소리가 찢어진 클립(최대 진폭 0.99 이상)은 뺀다. 상위 5개는 나중에 사람이 들어 볼 후보로 남긴다.

    python voice-tts/bakeoff/pick_reference.py --kss /workspace/data/kss --out /workspace/data/reference.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "voice-tts"))

from engines.audio import read_wav, resample  # noqa: E402
from eval.speaker import RATE, SpeakerEmbedder, cosine  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kss", type=Path, required=True, help="prep_kss.py 출력 폴더")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    rows = [
        json.loads(line)
        for line in (args.kss / "texts.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    embedder = SpeakerEmbedder()

    def load(row):
        samples, rate = read_wav(args.kss / "wav" / f"{row['id']:05d}.wav")
        return samples, resample(samples, rate, RATE)

    centroid = np.mean(
        [embedder.embed(load(r)[1]) for r in rows if "centroid" in r["groups"]], axis=0
    )
    ranked = []
    for row in rows:
        if "reference_candidates" not in row["groups"]:
            continue
        samples, samples_16k = load(row)
        peak = float(np.max(np.abs(samples)))
        if peak >= 0.99:
            continue
        ranked.append(
            {
                "id": row["id"],
                "score": round(cosine(embedder.embed(samples_16k), centroid), 4),
                "peak": peak,
            }
        )
    ranked.sort(key=lambda r: r["score"], reverse=True)
    best = next(r for r in rows if r["id"] == ranked[0]["id"])
    result = {
        "id": best["id"],
        "text": best["expanded"],
        "wav": str(args.kss / "wav" / f"{best['id']:05d}.wav"),
        "seconds": best["duration"],
        "rule": "해요체 6~9초 후보 가운데 학습 쪽 표본 300개 화자 중심에 가장 가까운 클립(최대 진폭 0.99 미만)",
        "top5": ranked[:5],
        "candidates": len(ranked),
    }
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"id": result["id"], "score": ranked[0]["score"], "candidates": len(ranked)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
