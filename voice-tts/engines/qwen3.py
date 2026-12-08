"""Qwen3-TTS 12Hz Base(Apache-2.0) 복제 합성. 기준 음성과 대본으로 만든 복제 프롬프트를 한 번 만들어 다시 씁니다."""

from __future__ import annotations

from pathlib import Path

import numpy as np


class Qwen3Engine:
    def __init__(self, *, model_id: str, reference_wav: Path, reference_text: str):
        import torch
        from qwen_tts import Qwen3TTSModel

        self.torch = torch
        self.settings = {
            "model": model_id,
            "mode": "icl",
            "language": "Korean",
            "dtype": "bfloat16",
            "attn": "sdpa",
            "generation": "패키지 기본값(do_sample, temperature 0.9, top_k 50)",
        }
        self.model = Qwen3TTSModel.from_pretrained(
            model_id, device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
        )
        self.prompt = self.model.create_voice_clone_prompt(
            ref_audio=str(reference_wav), ref_text=reference_text, x_vector_only_mode=False
        )

    def synthesize(self, text: str, seed: int | None = None) -> tuple[np.ndarray, int]:
        if seed is not None:
            self.torch.manual_seed(seed)
            self.torch.cuda.manual_seed_all(seed)
        wavs, rate = self.model.generate_voice_clone(
            text=text, language="Korean", voice_clone_prompt=self.prompt
        )
        return np.asarray(wavs[0], dtype=np.float32).reshape(-1), int(rate)
