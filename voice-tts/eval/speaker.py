"""화자 임베딩(microsoft/wavlm-base-plus-sv)과 코사인 유사도. 파드 안에서 씁니다."""

from __future__ import annotations

import numpy as np

MODEL_ID = "microsoft/wavlm-base-plus-sv"
RATE = 16_000


class SpeakerEmbedder:
    def __init__(self, device: str = "cuda"):
        import torch
        from transformers import AutoFeatureExtractor, WavLMForXVector

        self.torch = torch
        self.device = device
        self.extractor = AutoFeatureExtractor.from_pretrained(MODEL_ID)
        self.model = WavLMForXVector.from_pretrained(MODEL_ID).to(device).eval()

    def embed(self, samples_16k: np.ndarray) -> np.ndarray:
        inputs = self.extractor(samples_16k, sampling_rate=RATE, return_tensors="pt")
        with self.torch.no_grad():
            vector = self.model(**{k: v.to(self.device) for k, v in inputs.items()}).embeddings[0]
        vector = self.torch.nn.functional.normalize(vector, dim=-1)
        return vector.float().cpu().numpy()


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
