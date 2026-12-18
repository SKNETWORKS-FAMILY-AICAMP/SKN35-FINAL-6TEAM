"""학습 목록 만들기: 앞뒤 무음 맞추기, 클립 잇기, 평가용 섞임 막기, ref_audio 달기."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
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


def test_manifest_from_singles_and_joined_groups(tmp_path: Path, monkeypatch):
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
    assert joined["audio"] == str((out / "wav" / "c00010-00011-00012.wav").resolve())
    assert joined["text"] == "문장 10 이에요. 문장 11 이에요. 문장 12 이에요."
    audio, rate = read_wav(Path(joined["audio"]))
    assert rate == RATE
    assert abs(len(audio) / rate - joined["duration"]) < 1e-3
    # 소리 12초 + 클립마다 앞 100ms + 가운데 두 클립 끝 60ms 와 잇는 쉼 250ms + 마지막 끝 250ms
    expected = 12.0 + 3 * 0.1 + 2 * (0.06 + 0.25) + 0.25
    assert abs(joined["duration"] - expected) < 0.02
    for row in rows:
        if "ref_audio" in row:
            assert row["ref_audio"] != row["audio"] and Path(row["ref_audio"]).name.startswith("s")
            assert 3.0 <= row["ref_duration"] <= 9.0
    # 학습기는 다른 폴더에서 돈다. 어느 작업 폴더에서 열어도 경로가 맞아야 한다
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    for row in rows:
        for key in ("audio", "ref_audio"):
            if key in row:
                assert Path(row[key]).is_absolute() and Path(row[key]).is_file()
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


def fake_voxcpm(monkeypatch, loaded: list, skipped: list) -> dict:
    """voxcpm 없이 엔진이 넘기는 값만 본다."""
    calls: dict = {}

    class LoRAConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class Model:
        tts_model = types.SimpleNamespace(sample_rate=48_000)

        def load_lora(self, path):
            calls["reload"] = path
            return loaded, skipped

    class VoxCPM:
        @staticmethod
        def from_pretrained(model_id, optimize=True, **load):
            calls["load"] = load
            return Model()

    root = types.ModuleType("voxcpm")
    root.VoxCPM = VoxCPM
    sub = types.ModuleType("voxcpm.model.voxcpm")
    sub.LoRAConfig = LoRAConfig
    monkeypatch.setitem(sys.modules, "voxcpm", root)
    monkeypatch.setitem(sys.modules, "voxcpm.model", types.ModuleType("voxcpm.model"))
    monkeypatch.setitem(sys.modules, "voxcpm.model.voxcpm", sub)
    return calls


def lora_checkpoint(tmp_path: Path, r: int = 32, alpha: int = 32) -> Path:
    folder = tmp_path / "step_0000029"
    folder.mkdir()
    config = {"enable_lm": True, "enable_dit": True, "enable_proj": False, "r": r, "alpha": alpha}
    (folder / "lora_config.json").write_text(
        json.dumps({"base_model": "/hf/VoxCPM2", "lora_config": config}), encoding="utf-8"
    )
    return folder


def test_eval_engine_rebuilds_the_trained_lora_frame(tmp_path: Path, monkeypatch):
    from engines.voxcpm2 import VoxCPM2Engine

    calls = fake_voxcpm(monkeypatch, ["lm.q_proj.lora_A", "lm.q_proj.lora_B"], [])
    folder = lora_checkpoint(tmp_path, r=16, alpha=16)
    engine = VoxCPM2Engine(reference_wav=tmp_path / "ref.wav", lora=folder)
    assert calls["load"]["lora_config"].kwargs["r"] == 16
    assert calls["load"]["lora_config"].kwargs["alpha"] == 16
    assert calls["load"]["lora_weights_path"] == str(folder)
    assert calls["reload"] == str(folder)
    assert engine.settings["lora_tensors"] == {"loaded": 2, "skipped": 0}
    assert (engine.settings["lora_r"], engine.settings["lora_alpha"]) == (16, 16)


def test_eval_engine_refuses_a_partly_loaded_lora(tmp_path: Path, monkeypatch):
    from engines.voxcpm2 import VoxCPM2Engine

    fake_voxcpm(monkeypatch, ["lm.q_proj.lora_A"], ["dit.q_proj.lora_A"])
    with pytest.raises(RuntimeError, match="건너뜀 1"):
        VoxCPM2Engine(reference_wav=tmp_path / "ref.wav", lora=lora_checkpoint(tmp_path))
    fake_voxcpm(monkeypatch, [], [])
    with pytest.raises(RuntimeError, match="실음 0"):
        VoxCPM2Engine(reference_wav=tmp_path / "ref.wav", lora=tmp_path / "step_0000029")


def test_lora_config_without_rank_is_refused(tmp_path: Path):
    from engines.voxcpm2 import read_lora_config

    with pytest.raises(ValueError):
        read_lora_config(lora_checkpoint(tmp_path, r=0))
