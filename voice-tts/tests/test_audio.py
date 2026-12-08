"""engines/audio.py 의 WAV 읽고 쓰기와 잘림 판정 값 시험."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engines.audio import ending, read_wav, resample, wav_bytes, write_wav  # noqa: E402

RATE = 24_000


def tone(seconds: float, fade_ms: int = 0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    wave = 0.5 * np.sin(2 * np.pi * 200 * t)
    if fade_ms:
        fade = int(RATE * fade_ms / 1000)
        wave[-fade:] *= np.linspace(1, 0, fade)
    return wave.astype(np.float32)


def test_wav_round_trip(tmp_path):
    samples = tone(0.5)
    path = tmp_path / "a.wav"
    write_wav(path, samples, RATE)
    back, rate = read_wav(path)
    assert rate == RATE
    assert len(back) == len(samples)
    assert np.max(np.abs(back - samples)) < 1e-3
    assert wav_bytes(samples, RATE)[:4] == b"RIFF"


def test_clipping_keeps_range(tmp_path):
    path = tmp_path / "loud.wav"
    write_wav(path, np.array([2.0, -2.0, 0.0], dtype=np.float32), RATE)
    back, _ = read_wav(path)
    assert back.max() <= 1.0
    assert back.min() >= -1.0


def test_ending_flags_abrupt_stop_but_not_faded_or_silent_tail():
    abrupt = ending(tone(1.0), RATE)
    faded = ending(
        np.concatenate([tone(1.0, fade_ms=200), np.zeros(int(0.3 * RATE), np.float32)]), RATE
    )
    assert abrupt["end_ratio"] > 0.10
    assert faded["end_ratio"] < 0.10
    assert faded["trailing_silence_ms"] >= 270
    assert abrupt["trailing_silence_ms"] == 0
    assert abrupt["seconds"] == pytest.approx(1.0)


def test_resample_same_rate_is_identity():
    samples = tone(0.1)
    assert np.array_equal(resample(samples, RATE, RATE), samples)


def test_resample_changes_length():
    pytest.importorskip("scipy")
    out = resample(tone(1.0), RATE, 16_000)
    assert abs(len(out) - 16_000) <= 1
