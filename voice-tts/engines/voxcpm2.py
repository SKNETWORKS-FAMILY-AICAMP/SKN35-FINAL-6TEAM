"""VoxCPM2(openbmb/VoxCPM2, Apache-2.0) 복제 합성.

voxcpm 2.0.3 의 generate() 는 seed 인자를 받지 않는다. 시드는 합성 직전에 torch, numpy, random 에 직접 건다.
optimize=True 면 from_pretrained 안에서 torch.compile 데우기까지 한다(A40 에서 약 90초).
"""

from __future__ import annotations

import os
import random
from pathlib import Path

import numpy as np

# VOXCPM2_PATH 에 스냅숏 폴더를 주면 그 판을 쓴다(학습과 평가가 같은 바탕 모델을 보게 할 때)
MODEL_ID = os.environ.get("VOXCPM2_PATH") or "openbmb/VoxCPM2"


def seed_everything(seed: int) -> None:
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


class VoxCPM2Engine:
    def __init__(
        self,
        *,
        reference_wav: Path,
        reference_text: str | None = None,
        style: str | None = None,
        lora: Path | None = None,
        cfg_value: float = 2.0,
        steps: int = 10,
        optimize: bool = True,
    ):
        from voxcpm import VoxCPM

        self.reference_wav = str(reference_wav)
        self.reference_text = reference_text
        self.style = style
        self.cfg_value = cfg_value
        self.steps = steps
        self.settings = {
            "model": MODEL_ID,
            "mode": "ultimate" if reference_text else "reference",
            "style": style,
            "cfg_value": cfg_value,
            "inference_timesteps": steps,
            "optimize": optimize,
            "normalize": False,
            "denoise": False,
            "retry_badcase": "패키지 기본값",
            "lora": str(lora) if lora is not None else None,
        }
        load = {"load_denoiser": False}
        if lora is not None:  # step_* 폴더(lora_weights.safetensors 와 lora_config.json)
            load["lora_weights_path"] = str(lora)
        try:
            self.model = VoxCPM.from_pretrained(MODEL_ID, optimize=optimize, **load)
        except Exception as exc:  # torch.compile 이 이 파드에서 안 되면 끄고 다시 올린다
            if not optimize:
                raise
            self.settings["optimize"] = False
            self.settings["optimize_error"] = f"{type(exc).__name__}: {exc}"[:300]
            self.model = VoxCPM.from_pretrained(MODEL_ID, optimize=False, **load)
        self.sample_rate = int(self.model.tts_model.sample_rate)

    def synthesize(self, text: str, seed: int | None = None) -> tuple[np.ndarray, int]:
        if seed is not None:
            seed_everything(seed)
        kwargs = {
            "text": f"({self.style}){text}" if self.style else text,
            "reference_wav_path": self.reference_wav,
            "cfg_value": self.cfg_value,
            "inference_timesteps": self.steps,
            "normalize": False,
            "denoise": False,
        }
        if self.reference_text:
            kwargs["prompt_wav_path"] = self.reference_wav
            kwargs["prompt_text"] = self.reference_text
        wav = self.model.generate(**kwargs)
        return np.asarray(wav, dtype=np.float32).reshape(-1), self.sample_rate
