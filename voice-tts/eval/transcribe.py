"""합성음과 KSS 원음을 받아쓰고, 잘림 판정 값과 화자 유사도를 붙입니다(파드 안).

    python voice-tts/eval/transcribe.py --synth /workspace/out/synth --kss /workspace/data/kss \
        --reference /workspace/data/reference.json --out /workspace/out/asr

- 받아쓰기: openai/whisper-large-v3, 한국어, 탐욕 디코딩(빔 1), fp16. 설정은 SCORING.md 와 같다
- 합성음 폴더마다 asr.jsonl 하나, KSS 평가용 원음은 kss-original/asr.jsonl
- 화자 유사도: 기준 음성과(sim_ref), KSS 평가용 문장은 같은 문장의 원음과(sim_orig)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "voice-tts"))

from engines.audio import ending, read_wav, resample  # noqa: E402
from eval.speaker import RATE, SpeakerEmbedder, cosine  # noqa: E402

ASR_MODEL = "openai/whisper-large-v3"
GENERATE = {"language": "korean", "task": "transcribe", "num_beams": 1, "do_sample": False}


def load_asr():
    import torch
    from transformers import pipeline

    return pipeline(
        "automatic-speech-recognition",
        model=ASR_MODEL,
        torch_dtype=torch.float16,
        device="cuda:0",
    )


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def process(
    entries: list[dict], asr, embedder, ref_vec, kss_vecs, out_path: Path, batch: int
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as out:
        for start in range(0, len(entries), batch):
            chunk = entries[start : start + batch]
            audio = []
            for entry in chunk:
                samples, rate = read_wav(entry["file"])
                entry.update(ending(samples, rate))
                audio.append(resample(samples, rate, RATE))
            texts = asr(
                [{"raw": a, "sampling_rate": RATE} for a in audio],
                batch_size=batch,
                chunk_length_s=30,
                generate_kwargs=GENERATE,
            )
            for entry, samples_16k, text in zip(chunk, audio, texts, strict=True):
                vector = embedder.embed(samples_16k)
                record = {k: v for k, v in entry.items() if k != "file"}
                record["hyp"] = text["text"].strip()
                record["sim_ref"] = round(cosine(vector, ref_vec), 4)
                if entry["item"].startswith("kss") and entry["item"] in kss_vecs:
                    record["sim_orig"] = round(cosine(vector, kss_vecs[entry["item"]]), 4)
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--synth", type=Path, required=True)
    parser.add_argument("--kss", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--splits", type=Path, default=ROOT / "voice-tts/data/kss_splits.json")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", help="쉼표로 고른 합성 폴더만(없으면 전부)")
    parser.add_argument("--batch", type=int, default=16)
    args = parser.parse_args(argv)

    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    asr = load_asr()
    embedder = SpeakerEmbedder()
    ref_samples, ref_rate = read_wav(Path(reference["wav"]))
    ref_vec = embedder.embed(resample(ref_samples, ref_rate, RATE))

    heldout = set(json.loads(args.splits.read_text(encoding="utf-8"))["heldout"])
    originals = []
    for row in read_jsonl(args.kss / "texts.jsonl"):
        if row["id"] in heldout:
            originals.append(
                {
                    "item": f"kss{row['id']:05d}",
                    "set": "kss",
                    "seed": 1,
                    "label": "kss-original",
                    "text": row["expanded"],
                    "file": args.kss / "wav" / f"{row['id']:05d}.wav",
                }
            )
    kss_vecs = {}
    for entry in originals:
        samples, rate = read_wav(entry["file"])
        kss_vecs[entry["item"]] = embedder.embed(resample(samples, rate, RATE))
    original_out = args.out / "kss-original" / "asr.jsonl"
    if not original_out.exists():
        process(originals, asr, embedder, ref_vec, {}, original_out, args.batch)

    wanted = set(args.labels.split(",")) if args.labels else None
    for meta_path in sorted(args.synth.glob("*/meta.jsonl")):
        label = meta_path.parent.name
        if wanted and label not in wanted:
            continue
        entries = []
        for row in read_jsonl(meta_path):
            if row.get("path"):
                entries.append({**row, "file": args.synth / row["path"]})
        process(
            entries, asr, embedder, ref_vec, kss_vecs, args.out / label / "asr.jsonl", args.batch
        )
        print(json.dumps({"label": label, "transcribed": len(entries)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
