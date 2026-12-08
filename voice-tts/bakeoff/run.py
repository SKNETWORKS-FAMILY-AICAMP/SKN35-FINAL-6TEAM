"""엔진 하나로 평가 문장을 합성합니다(파드 안). 결과는 24kHz 16비트 WAV 와 meta.jsonl 입니다.

    python voice-tts/bakeoff/run.py --engine qwen-1.7b --label qwen-1.7b --out /workspace/out/synth \
        --reference /workspace/data/reference.json --kss-texts /workspace/data/kss/texts.jsonl \
        --splits voice-tts/data/kss_splits.json --dev voice-tts/eval/sets/domain_dev.jsonl \
        --qa /workspace/out/in/qa_trunc.jsonl

- kss: 평가용 200클립의 expanded_script(시드 1)
- dev: 도메인 개발용 30문장의 서버 음성용 글과 전부 한글 글(시드 1, 2, 3)
- qa: 잘림 시험 문장의 서버 음성용 글(시드 1). 봉인 문장은 넣지 않는다
- 합성 시간은 처음 다섯 번(데우기)을 빼고 문장마다 잰다. 이미 있는 WAV 는 건너뛰어서 다시 돌려도 이어 간다
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "voice-tts"))

from engines import ENGINES, load_engine  # noqa: E402
from engines.audio import SERVE_RATE, resample, write_wav  # noqa: E402

WARMUP = [
    "안녕하세요, 무엇을 도와드릴까요?",
    "예산을 알려 주시면 맞춰 볼게요.",
    "그래픽카드는 RTX 오공칠공 Ti예요.",
    "총 견적은 백팔만 구천 원이에요.",
    "다른 조건도 있으세요?",
]


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def build_items(
    sets: set[str],
    *,
    splits: Path,
    kss_texts: Path | None,
    dev: Path,
    qa: Path | None,
    dev_seeds: list[int],
) -> list[dict]:
    """합성할 문장 목록. 시드 1 판을 먼저 두고 흔들림을 재는 나머지 시드를 뒤에 둔다(시간 상한에 걸려도 본 판이 남게)."""
    items: list[dict] = []
    if "kss" in sets and kss_texts is not None:
        heldout = set(json.loads(splits.read_text(encoding="utf-8"))["heldout"])
        for row in read_jsonl(kss_texts):
            if row["id"] in heldout:
                items.append(
                    {
                        "item": f"kss{row['id']:05d}",
                        "set": "kss",
                        "text": row["expanded"],
                        "seed": 1,
                    }
                )
    if "dev" in sets:
        for row in read_jsonl(dev):
            for form in ("server", "korean"):
                for seed in dev_seeds:
                    items.append(
                        {
                            "item": f"{row['id']}.{form}",
                            "set": "dev",
                            "text": row[form],
                            "seed": seed,
                        }
                    )
    if "qa" in sets and qa is not None and qa.exists():
        for row in read_jsonl(qa):
            items.append({"item": row["id"], "set": "qa", "text": row["server"], "seed": 1})
    first = min(dev_seeds) if dev_seeds else 1
    return sorted(items, key=lambda item: item["seed"] != first)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", choices=ENGINES, required=True)
    parser.add_argument("--label", required=True, help="결과 폴더 이름(말투 지시 판은 따로)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--reference", type=Path, required=True, help="pick_reference.py 가 쓴 JSON"
    )
    parser.add_argument("--kss-texts", type=Path)
    parser.add_argument("--splits", type=Path, default=ROOT / "voice-tts/data/kss_splits.json")
    parser.add_argument("--dev", type=Path, default=ROOT / "voice-tts/eval/sets/domain_dev.jsonl")
    parser.add_argument("--qa", type=Path)
    parser.add_argument("--sets", default="kss,dev,qa")
    parser.add_argument(
        "--dev-seeds", type=lambda s: [int(x) for x in s.split(",")], default=[1, 2, 3]
    )
    parser.add_argument("--style")
    parser.add_argument("--lora", type=Path, help="VoxCPM2 LoRA 체크포인트 폴더(step_*)")
    parser.add_argument("--max-minutes", type=float, default=40)
    args = parser.parse_args(argv)

    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    out = args.out / args.label
    out.mkdir(parents=True, exist_ok=True)
    items = build_items(
        set(args.sets.split(",")),
        splits=args.splits,
        kss_texts=args.kss_texts,
        dev=args.dev,
        qa=args.qa,
        dev_seeds=args.dev_seeds,
    )

    started = time.perf_counter()
    engine = load_engine(
        args.engine,
        reference_wav=Path(reference["wav"]),
        reference_text=reference["text"],
        style=args.style,
        lora=args.lora,
    )
    load_seconds = time.perf_counter() - started
    for text in WARMUP:
        engine.synthesize(text, seed=0)
    settings = {
        "engine": args.engine,
        "label": args.label,
        "reference_id": reference["id"],
        "load_seconds": round(load_seconds, 1),
        "items": len(items),
        **engine.settings,
    }
    (out / "settings.json").write_text(
        json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    deadline = started + args.max_minutes * 60
    done = 0
    with (out / "meta.jsonl").open("a", encoding="utf-8") as meta:
        for item in items:
            path = out / "wav" / item["set"] / f"{item['item']}__s{item['seed']}.wav"
            if path.exists():
                continue
            if time.perf_counter() > deadline:
                print(f"시간 상한으로 멈춤: {done}개 합성", file=sys.stderr)
                break
            begin = time.perf_counter()
            error = None
            try:
                samples, rate = engine.synthesize(item["text"], seed=item["seed"])
                samples = resample(samples, rate, SERVE_RATE)
            except Exception as exc:  # 한 문장이 실패해도 나머지는 잰다
                error, samples, rate = f"{type(exc).__name__}: {exc}"[:300], None, 0
            synth_ms = round((time.perf_counter() - begin) * 1000)
            record = {
                **item,
                "label": args.label,
                "synth_ms": synth_ms,
                "native_rate": rate,
                "error": error,
            }
            if samples is not None:
                write_wav(path, samples, SERVE_RATE)
                record["path"] = path.relative_to(args.out).as_posix()
                record["seconds"] = round(len(samples) / SERVE_RATE, 3)
            meta.write(json.dumps(record, ensure_ascii=False) + "\n")
            meta.flush()
            done += 1
    print(
        json.dumps(
            {"label": args.label, "synthesized": done, "items": len(items)}, ensure_ascii=False
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
