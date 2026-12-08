"""WAV 읽고 쓰기, 표본율 바꾸기, 잘림 판정에 쓰는 소리 값. 표준 라이브러리와 numpy 만 씁니다."""

from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np

SERVE_RATE = 24_000  # 서비스가 받는 표본율(백엔드 HttpProvider 와 같음)
FRAME_MS = 30


def to_pcm16(samples: np.ndarray) -> bytes:
    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    return (clipped * 32767.0).round().astype("<i2").tobytes()


def wav_bytes(samples: np.ndarray, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(to_pcm16(samples))
    return buffer.getvalue()


def write_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(wav_bytes(samples, rate))


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    """16비트 PCM WAV 를 float32 모노로 읽습니다(여러 채널이면 평균)."""
    with wave.open(str(path), "rb") as src:
        if src.getsampwidth() != 2:
            raise ValueError(f"16비트 PCM 만 읽습니다: {path}")
        channels, rate = src.getnchannels(), src.getframerate()
        data = (
            np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(np.float32)
            / 32768.0
        )
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def resample(samples: np.ndarray, source: int, target: int) -> np.ndarray:
    if source == target:
        return np.asarray(samples, dtype=np.float32)
    from math import gcd

    try:
        from scipy.signal import resample_poly
    except ImportError:  # 파드에는 torchaudio 가 있다
        import torch
        import torchaudio.functional as F

        tensor = torch.from_numpy(np.asarray(samples, dtype=np.float32))
        return F.resample(tensor, source, target).numpy()
    step = gcd(source, target)
    return resample_poly(samples, target // step, source // step).astype(np.float32)


def frame_rms(samples: np.ndarray, rate: int, frame_ms: int = FRAME_MS) -> np.ndarray:
    size = max(1, rate * frame_ms // 1000)
    usable = len(samples) // size * size
    if usable == 0:
        return np.zeros(1, dtype=np.float32)
    frames = np.asarray(samples[:usable], dtype=np.float32).reshape(-1, size)
    return np.sqrt((frames**2).mean(axis=1))


def ending(samples: np.ndarray, rate: int) -> dict:
    """잘림 판정용 값: 길이, 끝 30ms 에너지 비, 끝 무음 길이."""
    rms = frame_rms(samples, rate)
    loud = float(np.percentile(rms, 95)) if rms.size else 0.0
    size = max(1, rate * FRAME_MS // 1000)
    tail = np.asarray(samples[-size:], dtype=np.float32)
    tail_rms = float(np.sqrt((tail**2).mean())) if tail.size else 0.0
    quiet = rms < max(loud * 0.05, 1e-4)
    trailing = 0
    for value in quiet[::-1]:
        if not value:
            break
        trailing += 1
    return {
        "seconds": round(len(samples) / rate, 3),
        "end_ratio": round(tail_rms / loud, 4) if loud > 0 else 0.0,
        "trailing_silence_ms": trailing * FRAME_MS,
    }
