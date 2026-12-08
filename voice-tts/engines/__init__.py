"""평가와 모델 서버가 같이 쓰는 합성 엔진.

엔진은 synthesize(text, seed) 로 (float32 1차원 배열, 표본율) 을 돌려줍니다. 무거운 라이브러리는 엔진을 만들 때만 불러옵니다.
"""

from __future__ import annotations

from pathlib import Path

ENGINES = ("voxcpm2", "voxcpm2-ultimate", "qwen-1.7b", "qwen-0.6b", "fake")


def load_engine(
    name: str,
    *,
    reference_wav: Path,
    reference_text: str,
    style: str | None = None,
    lora: Path | None = None,
):
    if lora is not None and not name.startswith("voxcpm2"):
        raise ValueError(f"LoRA 는 VoxCPM2 엔진만 받습니다: {name}")
    if name == "voxcpm2":  # 기준 음성만 주는 복제(말투 지시를 붙일 수 있음)
        from .voxcpm2 import VoxCPM2Engine

        return VoxCPM2Engine(reference_wav=reference_wav, style=style, lora=lora)
    if name == "voxcpm2-ultimate":  # 기준 음성과 그 대본을 같이 주는 이어 말하기 복제
        from .voxcpm2 import VoxCPM2Engine

        return VoxCPM2Engine(reference_wav=reference_wav, reference_text=reference_text, lora=lora)
    if name in ("qwen-1.7b", "qwen-0.6b"):
        from .qwen3 import Qwen3Engine

        size = name.split("-", 1)[1].upper()
        return Qwen3Engine(
            model_id=f"Qwen/Qwen3-TTS-12Hz-{size}-Base",
            reference_wav=reference_wav,
            reference_text=reference_text,
        )
    if name == "fake":
        from .fake import FakeEngine

        return FakeEngine()
    raise ValueError(f"모르는 엔진: {name}")
