"""Share the pinned furniture encoder between consultation, training and evaluation."""

import json
import os
import platform
import subprocess
import sys
from contextlib import contextmanager
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

from app.rag.embeddings import LocalEmbedder


def encoder_info(encoder):
    return {
        "python": platform.python_version(),
        "onnxruntime": version("onnxruntime"),
        "fastembed": version("fastembed"),
        "provider": "CPUExecutionProvider",
        "checkpoint_sha256": getattr(encoder, "checkpoint_sha256", None),
    }


@lru_cache(maxsize=1)
def _trained_bge(cache, checkpoint, checkpoint_sha, fetch_model):
    from app.domains.interior.consultation.bge import BgeEncoder

    return BgeEncoder.trained(cache, checkpoint=checkpoint, fetch_model=fetch_model)


def _load(cache, model, fetch_model):
    if model == "minilm":
        return LocalEmbedder(cache_dir=cache, local_files_only=not fetch_model)
    from app.domains.interior.consultation import bge

    if model == "bge-base":
        return bge.BgeEncoder(cache, None, fetch_model=fetch_model)
    if model not in {"bge-trained", "bge-conditions", "bge-v1"}:
        raise ValueError(f"알 수 없는 가구 인코더: {model}")
    checkpoint = bge.CANDIDATE_CHECKPOINT if model == "bge-conditions" else bge.V1_CHECKPOINT
    return _trained_bge(cache, checkpoint, bge.digest(checkpoint), fetch_model)


def worker(cache, *, fetch_model=False, model="minilm"):
    encoder = _load(cache, model, fetch_model)
    operations = {
        "info": lambda _: encoder_info(encoder),
        "embed_documents": lambda texts: list(encoder.embed_documents(texts)),
        "embed_query": encoder.embed_query,
        "token_report": encoder.token_report,
    }
    for line in sys.stdin:
        operation, value = json.loads(line)
        print(json.dumps(operations[operation](value), ensure_ascii=False), flush=True)


class EncoderProcess:
    """Reuse the pinned encoder in an existing Python with ONNX Runtime installed."""

    def __init__(self, process):
        self.process = process

    def request(self, operation, value=None):
        print(
            json.dumps([operation, value], ensure_ascii=False), file=self.process.stdin, flush=True
        )
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Encoder worker closed output before returning an embedding.")
        return json.loads(line)

    def embed_documents(self, texts):
        return iter(self.request("embed_documents", list(texts)))

    def embed_query(self, text):
        return self.request("embed_query", text)

    def token_report(self, chunks):
        return self.request("token_report", chunks)


@contextmanager
def open_encoder(cache, python, *, fetch_model=False, model="bge-trained"):
    if python is None:
        encoder = _load(cache, model, fetch_model)
        yield encoder, encoder_info(encoder)
        return
    # Running the file avoids importing application packages that require the host Python.
    command = [str(python), "-B", str(Path(__file__).resolve()), str(cache), model]
    if fetch_model:
        command.append("--fetch-model")
    # The alternate interpreter only needs the encoder dependencies and this source tree.
    backend = str(Path(__file__).resolve().parents[4])
    python_path = os.pathsep.join(filter(None, (backend, os.environ.get("PYTHONPATH"))))
    try:
        process = subprocess.Popen(
            command,
            env={**os.environ, "PYTHONPATH": python_path},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
    except FileNotFoundError as error:
        # Windows can omit the executable path from the launch error.
        if error.filename is None:
            error.filename = command[0]
        raise
    with process:
        try:
            encoder = EncoderProcess(process)
            info = encoder.request("info")
            encoder.checkpoint_sha256 = info["checkpoint_sha256"]
            yield encoder, info
        finally:
            process.stdin.close()


if __name__ == "__main__":
    model = next((arg for arg in sys.argv[2:] if not arg.startswith("--")), "minilm")
    worker(Path(sys.argv[1]), fetch_model="--fetch-model" in sys.argv[2:], model=model)
