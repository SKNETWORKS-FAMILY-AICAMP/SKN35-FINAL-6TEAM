"""Pinned BGE-M3 dense encoder with furniture-trained final-block parameters."""

import hashlib
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np

MODEL_REVISION = "25b9af8e87a38eb120cfe87125383677b9cd309e"
TOKENIZER_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
FILES = {
    "model_int8.onnx": (
        "onnx-community/bge-m3-ONNX",
        MODEL_REVISION,
        "onnx/model_int8.onnx",
        "2237f770aad5c71bbc1fc2d361a57f9a37400574cc9eff32626f0cdb49234730",
    ),
    "tokenizer.json": (
        "BAAI/bge-m3",
        TOKENIZER_REVISION,
        "onnx/tokenizer.json",
        "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
    ),
}
V1_CHECKPOINT = (
    Path(__file__).resolve().parents[5] / "data/rag/models/interior_bge_m3/layer_norm.npz"
)
CHECKPOINT = V1_CHECKPOINT
CANDIDATE_CHECKPOINT = V1_CHECKPOINT.parents[1] / "interior_bge_conditions/retriever.npz"
LAYER = "encoder.layer.23.output.LayerNorm."
DIMENSION = 1024
TOKEN_LIMIT = 8192


@lru_cache(maxsize=8)
def _file_digest(path, size, mtime_ns, ctime_ns):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(path):
    stat = path.stat()
    return _file_digest(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def model_schema(checkpoint=CHECKPOINT):
    return {
        "schema_version": 1,
        "embedding_model": "BAAI/bge-m3",
        "embedding_revision": MODEL_REVISION,
        "tokenizer_revision": TOKENIZER_REVISION,
        "checkpoint_sha256": digest(checkpoint),
        "dense_dimensions": DIMENSION,
        "token_limit": TOKEN_LIMIT,
    }


def model_files(cache, fetch_model=False):
    paths = []
    for filename, (repo, revision, filename_in_repo, sha) in FILES.items():
        path = Path(cache) / "bge-m3-int8" / filename
        if not path.exists():
            from huggingface_hub import hf_hub_download
            from huggingface_hub.errors import LocalEntryNotFoundError

            try:
                path = Path(
                    hf_hub_download(
                        repo,
                        filename_in_repo,
                        revision=revision,
                        cache_dir=cache,
                        local_files_only=not fetch_model,
                    )
                )
            except LocalEntryNotFoundError as exc:
                raise FileNotFoundError(
                    f"가구 BGE-M3 파일이 없습니다. index --fetch-model: {filename}"
                ) from exc
        if digest(path) != sha:
            raise ValueError(f"BGE-M3 파일 체크섬 불일치: {filename}")
        paths.append(path)
    return paths


class BgeEncoder:
    def __init__(self, cache, weights, *, fetch_model=False):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model, tokenizer = model_files(cache, fetch_model)
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        # ORT borrows the initializer buffers for the entire session.
        self._weights = {}
        if weights is not None:
            for key in ("weight", "bias"):
                array = np.ascontiguousarray(weights[key], dtype=np.float32)
                if array.shape != (DIMENSION,) or not np.isfinite(array).all():
                    raise ValueError(f"잘못된 BGE-M3 LayerNorm 값: {key}")
                value = ort.OrtValue.ortvalue_from_numpy(array)
                self._weights[key] = array, value
                options.add_initializer(LAYER + key, value)
            if "projection" in weights:
                array = np.ascontiguousarray(weights["projection"])
                if array.dtype != np.int8 or array.shape != (4096, DIMENSION):
                    raise ValueError("BGE-M3 출력 투영 가중치가 올바르지 않습니다.")
                value = ort.OrtValue.ortvalue_from_numpy(array)
                self._weights["projection"] = array, value
                options.add_initializer("onnx::MatMul_3147_quantized", value)
        self.session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])

    @classmethod
    def trained(cls, cache, *, checkpoint=CHECKPOINT, fetch_model=False):
        raw = checkpoint.read_bytes()
        with np.load(BytesIO(raw), allow_pickle=False) as checkpoint:
            encoder = cls(cache, checkpoint, fetch_model=fetch_model)
        encoder.checkpoint_sha256 = hashlib.sha256(raw).hexdigest()
        return encoder

    def cls_features(self, text):
        ids = self.tokenizer.encode(text).ids
        if len(ids) > TOKEN_LIMIT:
            ids = [*ids[: TOKEN_LIMIT - 1], ids[-1]]
        tokens = np.array([ids], dtype=np.int64)
        (output,) = self.session.run(
            ["last_hidden_state"],
            {
                "input_ids": tokens,
                "attention_mask": np.ones_like(tokens),
            },
        )
        return output[0, 0].copy()

    def embed_query(self, text):
        vector = self.cls_features(text)
        return (vector / np.linalg.norm(vector)).tolist()

    def embed_documents(self, texts):
        return map(self.embed_query, texts)

    def token_report(self, chunks):
        truncated = []
        for key, chunk in chunks.items():
            count = len(self.tokenizer.encode(chunk["chunk_text"]).ids)
            if count > TOKEN_LIMIT:
                truncated.append({"chunk_key": key, "tokens": count})
        return {"truncated_count": len(truncated), "truncated": truncated}
