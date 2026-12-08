"""시험용 엔진. 글자 수에 비례한 길이의 사인파를 냅니다(GPU 없이 흐름만 확인할 때)."""

from __future__ import annotations

import numpy as np


class FakeEngine:
    sample_rate = 24_000

    def __init__(self):
        self.settings = {"model": "fake"}

    def synthesize(self, text: str, seed: int | None = None) -> tuple[np.ndarray, int]:
        seconds = 0.3 + 0.2 * len(text.replace(" ", ""))
        t = np.arange(int(seconds * self.sample_rate)) / self.sample_rate
        tone = 0.2 * np.sin(2 * np.pi * (220 + (seed or 0) * 10) * t)
        fade = np.minimum(1.0, (len(t) - np.arange(len(t))) / (0.05 * self.sample_rate))
        return (tone * fade).astype(np.float32), self.sample_rate
