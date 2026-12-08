"""VoxCPM2(openbmb/VoxCPM2, Apache-2.0) 복제 합성."""

from __future__ import annotations

from pathlib import Path

import numpy as np

MODEL_ID = "openbmb/VoxCPM2"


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

        if lora is not None:
            raise NotImplementedError("LoRA 는 학습 단계에서 붙인다")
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
        }
        self.model = VoxCPM.from_pretrained(MODEL_ID, load_denoiser=False, optimize=optimize)
        self.sample_rate = int(self.model.tts_model.sample_rate)
        if optimize:  # torch.compile 이 이 파드에서 안 되면 끄고 다시 올린다
            try:
                self.synthesize("안녕하세요.", seed=0)
            except Exception as exc:
                self.settings["optimize"] = False
                self.settings["optimize_error"] = f"{type(exc).__name__}: {exc}"[:300]
                self.model = VoxCPM.from_pretrained(MODEL_ID, load_denoiser=False, optimize=False)

    def synthesize(self, text: str, seed: int | None = None) -> tuple[np.ndarray, int]:
        kwargs = {
            "text": f"({self.style}){text}" if self.style else text,
            "reference_wav_path": self.reference_wav,
            "cfg_value": self.cfg_value,
            "inference_timesteps": self.steps,
            "normalize": False,
            "denoise": False,
            "seed": seed,
        }
        if self.reference_text:
            kwargs["prompt_wav_path"] = self.reference_wav
            kwargs["prompt_text"] = self.reference_text
        wav = self.model.generate(**kwargs)
        return np.asarray(wav, dtype=np.float32).reshape(-1), self.sample_rate
