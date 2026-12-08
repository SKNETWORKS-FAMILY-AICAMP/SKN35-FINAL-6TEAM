"""학습 목록 만들기: 앞뒤 무음 맞추기, 클립 잇기, 평가용 섞임 막기, ref_audio 달기."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location(
    "build_manifest", ROOT / "train" / "build_manifest.py"
)
bm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bm)

from engines.audio import read_wav, write_wav  # noqa: E402

RATE = 16_000


def clip(lead: float, voiced: float, tail: float) -> np.ndarray:
    t = np.arange(int(voiced * RATE)) / RATE
    tone = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    return np.concatenate(
        [np.zeros(int(lead * RATE), np.float32), tone, np.zeros(int(tail * RATE), np.float32)]
    )


def test_trim_keeps_short_lead_and_exact_tail():
    out = bm.trim(clip(0.5, 1.0, 0.8), RATE, lead_ms=100, tail_ms=250)
    span = bm.voiced_span(out, RATE)
    assert span[0] <= int(0.1 * RATE)
    assert len(out) - span[1] == int(0.25 * RATE)
    padded = bm.trim(clip(0.0, 1.0, 0.05), RATE, lead_ms=100, tail_ms=250)
    assert len(padded) - bm.voiced_span(padded, RATE)[1] == int(0.25 * RATE)
    with pytest.raises(ValueError):
        bm.trim(np.zeros(RATE, np.float32), RATE, lead_ms=100, tail_ms=250)


def make_kss(tmp_path: Path, ids: list[int]) -> Path:
    kss = tmp_path / "kss"
    for i in ids:
        write_wav(kss / "wav" / f"{i:05d}.wav", clip(0.3, 3.0 + i % 3, 0.6), RATE)
    rows = [{"id": i, "expanded": f"문장 {i} 이에요.", "duration": 4.0, "groups": []} for i in ids]
    (kss / "texts.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    return kss


def make_splits(tmp_path: Path, single: list[int], concat: list[list[int]], heldout: list[int]):
    splits = {
        "seed": 20261208,
        "heldout": heldout,
        "train_30m": {"single": single, "concat": concat},
    }
    path = tmp_path / "splits.json"
    path.write_text(json.dumps(splits), encoding="utf-8")
    return path


def test_manifest_from_singles_and_joined_groups(tmp_path: Path):
    kss = make_kss(tmp_path, list(range(1, 13)))
    splits = make_splits(tmp_path, list(range(1, 10)), [[10, 11, 12]], [99])
    out = tmp_path / "train"
    assert (
        bm.main(
            ["--kss", str(kss), "--splits", str(splits), "--target", "train_30m", "--out", str(out)]
        )
        == 0
    )
    rows = [json.loads(line) for line in (out / "train.jsonl").read_text("utf-8").splitlines()]
    assert len(rows) == 10
    joined = rows[-1]
    assert joined["audio"] == "wav/c00010-00011-00012.wav"
    assert joined["text"] == "문장 10 이에요. 문장 11 이에요. 문장 12 이에요."
    audio, rate = read_wav(out / joined["audio"])
    assert rate == RATE
    assert abs(len(audio) / rate - joined["duration"]) < 1e-3
    # 소리 12초 + 클립마다 앞 100ms + 가운데 두 클립 끝 60ms 와 잇는 쉼 250ms + 마지막 끝 250ms
    expected = 12.0 + 3 * 0.1 + 2 * (0.06 + 0.25) + 0.25
    assert abs(joined["duration"] - expected) < 0.02
    for row in rows:
        if "ref_audio" in row:
            assert row["ref_audio"] != row["audio"] and row["ref_audio"].startswith("wav/s")
            assert 3.0 <= row["ref_duration"] <= 9.0
    stats = json.loads((out / "stats.json").read_text("utf-8"))
    assert (stats["samples"], stats["single"], stats["concat"]) == (10, 9, 1)
    assert 0 < stats["with_ref"] < 10


def test_manifest_refuses_heldout_and_missing_clips(tmp_path: Path):
    kss = make_kss(tmp_path, [1, 2, 3])
    leaked = make_splits(tmp_path, [1, 2], [], [2])
    with pytest.raises(SystemExit, match="평가용"):
        bm.main(
            [
                "--kss",
                str(kss),
                "--splits",
                str(leaked),
                "--target",
                "train_30m",
                "--out",
                str(tmp_path / "a"),
            ]
        )
    missing = make_splits(tmp_path, [1, 4], [], [99])
    with pytest.raises(SystemExit, match="prep_kss"):
        bm.main(
            [
                "--kss",
                str(kss),
                "--splits",
                str(missing),
                "--target",
                "train_30m",
                "--out",
                str(tmp_path / "b"),
            ]
        )


def test_lora_only_for_voxcpm2():
    from engines import load_engine

    with pytest.raises(ValueError, match="VoxCPM2"):
        load_engine("fake", reference_wav=Path("x.wav"), reference_text="", lora=Path("step_1"))
