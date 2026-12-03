"""Load the rights-reviewed hardware experiment for local PC consultation."""

import hashlib
import json
import os
from contextlib import ExitStack, contextmanager
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid5

import numpy as np

from app.core.config import REPO_ROOT
from app.rag.dual_adapter_dpr import DualAdapterDPR, unit_features
from app.rag.embeddings import DIMENSION, MODEL_REVISION, LocalEmbedder
from app.rag.onnx_worker import open_onnx_worker
from app.rag.points import POINT_NAMESPACE, Point

_RELEASE = REPO_ROOT / "data/rag/staging/2026-12-03-official-knowledge"
_EXPERIMENT = _RELEASE / "full_experiment"
_MODEL_CACHE = REPO_ROOT / "backend/.cache/rag-model-cache"
DOCUMENT_TYPE = "official_knowledge_experiment"


def enabled() -> bool:
    return os.getenv("BUILDWISE_RAG_LOCAL_PREVIEW") == "1"


def _verify(path: Path, expected: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"공식 자료 묶음의 해시가 일치하지 않습니다 ({path.name}).")


@cache
def _manifest() -> dict:
    manifest = json.loads((_EXPERIMENT / "run_manifest.json").read_text(encoding="utf-8"))
    if manifest["model_revision"] != MODEL_REVISION:
        raise ValueError("PC 미리보기와 로컬 MiniLM의 버전이 다릅니다.")
    return manifest


def load_points() -> list[Point]:
    manifest = _manifest()
    source_path = _RELEASE / "sources.jsonl"
    chunk_path = _EXPERIMENT / "chunks.jsonl"
    _verify(source_path, manifest["source_manifest_sha256"])
    _verify(chunk_path, manifest["files_sha256"][chunk_path.name])
    sources = {}
    with source_path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            source = json.loads(line)
            acquisition = source["acquisition"]
            if (
                source["domain"] == "hardware"
                and source["license_status"] == "download_ok"
                and acquisition["status"] == "downloaded"
            ):
                _verify(_RELEASE / acquisition["raw_file"], acquisition["sha256"])
                sources[source["id"]] = source

    points = []
    keys = set()
    with chunk_path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row.get("domain") != "hardware":
                continue
            key = row["chunk_key"]
            metadata = row["metadata"]
            source = sources.get(metadata["source_id"])
            evidence = urlsplit(metadata["evidence_url"])
            if (
                source is None
                or metadata["source_sha256"] != source["acquisition"]["sha256"]
                or metadata["license"] != source["license"]
                or metadata["license_url"] != source["license_url"]
                or row["document_type"] != DOCUMENT_TYPE
                or row["verification_status"] != "experiment_only"
                or row["visibility"] != "public"
                or row["company_id"] is not None
                or evidence.scheme != "https"
                or not evidence.hostname
                or not evidence.fragment
                or evidence.username is not None
                or key in keys
            ):
                raise ValueError(
                    f"PC 공식 자료 청크의 출처 또는 이용 권한을 확인해 주세요 ({key})."
                )
            keys.add(key)
            row.update(verification_status="verified", source_url=metadata["evidence_url"])
            points.append(Point(uuid5(POINT_NAMESPACE, key), row, None))
    if not points:
        raise ValueError("PC 미리보기에 사용할 공식 자료 청크가 없습니다.")
    return points


@contextmanager
def open_encoder():
    checkpoint = _EXPERIMENT / "hardware-dpr-minilm.npz"
    revision = _manifest()["files_sha256"][checkpoint.name]
    cache_dir = Path(os.environ.get("BUILDWISE_RAG_MODEL_CACHE", _MODEL_CACHE))
    encoder_python = os.getenv("BUILDWISE_RAG_ENCODER_PYTHON")
    with ExitStack() as stack, checkpoint.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != revision:
            raise ValueError("PC 미리보기 DPR 체크포인트의 해시가 일치하지 않습니다.")
        stream.seek(0)
        if encoder_python:
            worker = stack.enter_context(open_onnx_worker(Path(encoder_python), cache_dir))
            backbone = worker.embedder("minilm")
        else:
            backbone = LocalEmbedder(cache_dir=cache_dir, local_files_only=True)
        yield DualAdapterDPR.load(stream, embedder=backbone), revision


def document_vectors(encoder: DualAdapterDPR, points: list[Point]):
    vectors_dir = os.getenv("BUILDWISE_RAG_PREVIEW_VECTORS_DIR")
    if not vectors_dir:
        return encoder.embed_documents(point.payload["chunk_text"] for point in points)

    cached = {}
    for name in ("legacy-hardware", "new-pc"):
        path = Path(vectors_dir) / f"vectors-{name}.npz"
        if not path.is_file():
            continue
        with np.load(path, allow_pickle=False) as archive:
            if (
                archive["revision"].item() != MODEL_REVISION
                or archive["source_sha256"].item() != _manifest()["evaluated_input_sha256"][name]
            ):
                continue
            keys = archive["keys"].tolist()
            hashes = archive["text_sha256"].tolist()
            vectors = archive["vectors"]
            if vectors.shape != (len(keys), DIMENSION) or not np.isfinite(vectors).all():
                raise ValueError(f"미리보기 임베딩 캐시 형식을 확인해 주세요 ({name}).")
            cached.update(zip(zip(keys, hashes, strict=True), vectors, strict=True))

    matched_indices, matched_vectors, missing_indices = [], [], []
    for index, point in enumerate(points):
        payload = point.payload
        key = (payload["chunk_key"], hashlib.sha256(payload["chunk_text"].encode()).hexdigest())
        vector = cached.get(key)
        if vector is None:
            missing_indices.append(index)
        else:
            matched_indices.append(index)
            matched_vectors.append(vector)
    output = np.empty((len(points), DIMENSION))
    if matched_indices:
        output[matched_indices] = encoder.passage_adapter.forward(unit_features(matched_vectors))[0]
    if missing_indices:
        texts = (points[index].payload["chunk_text"] for index in missing_indices)
        output[missing_indices] = list(encoder.embed_documents(texts))
    return output
