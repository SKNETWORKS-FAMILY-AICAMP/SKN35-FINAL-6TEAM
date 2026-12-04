"""Subprocess ONNX worker bridging Python 3.14 host runtime with Python 3.12/3.13 ONNX Runtime."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from hashlib import file_digest
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryFile
from typing import IO, Any

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.rag.embeddings import DEFAULT_CACHE, create_embedder, get_embedding_profile
from app.rag.reranker import RERANKER_MODELS, CrossEncoderReranker, _default_text


def _runtime_info() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "onnxruntime": version("onnxruntime"),
        "fastembed": version("fastembed"),
    }


def _model_info(wrapper) -> dict[str, Any]:
    # FastEmbed 0.9.1 exposes the resolved graph and its session on the delegated model.
    model = wrapper._model.model
    description = model.model_description
    directory = Path(model._model_dir)
    session = model.model
    options = session.get_session_options()
    files = []
    for name in (description.model_file, *(description.additional_files or ())):
        path = directory / name
        with path.open("rb") as graph:
            files.append(
                {
                    "name": name,
                    "bytes": path.stat().st_size,
                    "sha256": file_digest(graph, "sha256").hexdigest(),
                }
            )
    return {
        "repository": description.sources.hf,
        "snapshot_revision": directory.name,
        "graph_files": files,
        "implementation": type(model).__name__,
        "providers": session.get_providers(),
        "intra_op_threads": options.intra_op_num_threads,
        "inter_op_threads": options.inter_op_num_threads,
        "token_limit": (model.tokenizer.truncation or {}).get("max_length"),
        "outputs": [{"name": output.name, "type": output.type} for output in session.get_outputs()],
    }


def _serve_worker(cache_dir: Path, *, local_files_only: bool) -> None:
    embedders: dict[str, Any] = {}
    rerankers: dict[str, Any] = {}

    def get_emb(profile_name: str):
        if profile_name not in embedders:
            embedders[profile_name] = create_embedder(
                profile_name, cache_dir=cache_dir, local_files_only=local_files_only
            )
        return embedders[profile_name]

    def get_rerank(model_key: str):
        if model_key not in rerankers:
            rerankers[model_key] = CrossEncoderReranker(
                model_key, cache_dir=cache_dir, local_files_only=local_files_only
            )
        return rerankers[model_key]

    for line in sys.stdin:
        if not line.strip():
            continue
        op, payload = json.loads(line)
        if op == "info":
            out: Any = _runtime_info()
        elif op == "embed_documents":
            emb = get_emb(payload["profile"])
            out = [list(vec) for vec in emb.embed_documents(payload["texts"])]
        elif op == "embed_query":
            emb = get_emb(payload["profile"])
            out = list(emb.embed_query(payload["text"]))
        elif op == "embed_queries":
            emb = get_emb(payload["profile"])
            out = [list(vec) for vec in emb.embed_queries(payload["texts"])]
        elif op == "rerank_scores":
            rr = get_rerank(payload["model"])
            out = rr.score(payload["query"], payload["documents"])
        elif op == "embedding_info":
            out = _model_info(get_emb(payload["profile"]))
        elif op == "reranker_info":
            out = _model_info(get_rerank(payload["model"]))
        else:
            raise ValueError(f"Unknown worker operation: {op}")
        print(json.dumps(out, ensure_ascii=False), flush=True)


def _prefetch(
    cache_dir: Path, profiles: Sequence[str], rerank_models: Sequence[str]
) -> dict[str, Any]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    loaded_profiles = []
    for name in profiles:
        emb = create_embedder(name, cache_dir=cache_dir, local_files_only=False)
        vec = emb.embed_query("모델 프리페치 확인")
        loaded_profiles.append({"profile": name, "model": emb.profile.model_name, "dim": len(vec)})

    loaded_rerankers = []
    for model_key in rerank_models:
        rr = CrossEncoderReranker(model_key, cache_dir=cache_dir, local_files_only=False)
        scores = rr.score("테스트 질문", ["테스트 문서"])
        loaded_rerankers.append(
            {"key": model_key, "model": rr.model_name, "test_score": round(scores[0], 4)}
        )
    return {
        "runtime": _runtime_info(),
        "cache_dir": str(cache_dir.resolve()),
        "embedders": loaded_profiles,
        "rerankers": loaded_rerankers,
    }


class WorkerEmbedderProxy:
    def __init__(self, client: OnnxWorkerClient, profile_name: str) -> None:
        self._client = client
        self.profile = get_embedding_profile(profile_name)
        self.dimension = self.profile.dimension
        self.token_limit = self.profile.token_limit

    def model_schema(self) -> dict[str, Any]:
        return self.profile.model_schema()

    def model_info(self) -> dict[str, Any]:
        return self._client.request("embedding_info", {"profile": self.profile.name})

    def embed_documents(self, texts: Iterable[str]) -> Iterator[tuple[float, ...]]:
        items = list(texts)
        if not items:
            return
        vectors = self._client.request(
            "embed_documents", {"profile": self.profile.name, "texts": items}
        )
        for vec in vectors:
            yield tuple(vec)

    def embed_query(self, text: str) -> tuple[float, ...]:
        vec = self._client.request("embed_query", {"profile": self.profile.name, "text": text})
        return tuple(vec)

    def embed_queries(self, texts: Iterable[str]) -> list[tuple[float, ...]]:
        items = list(texts)
        if not items:
            return []
        vectors = self._client.request(
            "embed_queries", {"profile": self.profile.name, "texts": items}
        )
        return [tuple(vec) for vec in vectors]


class WorkerRerankerProxy:
    def __init__(self, client: OnnxWorkerClient, model_key: str = "bge-m3-int8") -> None:
        self._client = client
        self.model_key = model_key
        self.model_name = RERANKER_MODELS.get(model_key, model_key)
        self.name = f"cross-encoder:{self.model_name}"

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        return [
            float(s)
            for s in self._client.request(
                "rerank_scores",
                {"model": self.model_key, "query": query, "documents": list(documents)},
            )
        ]

    def model_info(self) -> dict[str, Any]:
        return self._client.request("reranker_info", {"model": self.model_key})

    def rerank(
        self,
        query: str,
        candidates: Sequence[Any],
        *,
        limit: int | None = None,
        text_fn=None,
    ) -> list[Any]:
        if not candidates:
            return []
        extractor = text_fn or _default_text
        docs = [extractor(item) for item in candidates]
        scores = self.score(query, docs)
        ranked = sorted(
            enumerate(zip(candidates, scores, strict=True)),
            key=lambda pair: (-pair[1][1], pair[0]),
        )
        ordered = [item for _, (item, _) in ranked]
        return ordered if limit is None else ordered[: max(0, limit)]


class OnnxWorkerClient:
    def __init__(self, process: subprocess.Popen[str], stderr: IO[str]) -> None:
        self._process = process
        self._stderr = stderr

    def request(self, op: str, payload: Any = None) -> Any:
        assert self._process.stdin is not None and self._process.stdout is not None
        print(json.dumps([op, payload], ensure_ascii=False), file=self._process.stdin, flush=True)
        line = self._process.stdout.readline()
        if not line:
            self._stderr.seek(0)
            stderr_out = self._stderr.read()
            raise RuntimeError(f"ONNX worker terminated unexpectedly: {stderr_out.strip()}")
        return json.loads(line)

    def info(self) -> dict[str, str]:
        return self.request("info")

    def embedder(self, profile_name: str) -> WorkerEmbedderProxy:
        return WorkerEmbedderProxy(self, profile_name)

    def reranker(self, model_key: str = "bge-m3-int8") -> WorkerRerankerProxy:
        return WorkerRerankerProxy(self, model_key)


@contextmanager
def open_onnx_worker(
    encoder_python: Path,
    cache_dir: Path = DEFAULT_CACHE,
    *,
    local_files_only: bool = True,
) -> Iterator[OnnxWorkerClient]:
    """Start a persistent Python 3.12/3.13 ONNX worker subprocess."""
    cmd = [
        str(encoder_python),
        "-B",
        str(Path(__file__).resolve()),
        "serve",
        "--cache-dir",
        str(cache_dir),
    ]
    if local_files_only:
        cmd.append("--local-files-only")
    backend_dir = str(Path(__file__).resolve().parents[2])
    py_path = os.pathsep.join(filter(None, (backend_dir, os.environ.get("PYTHONPATH"))))
    # Runtime warnings must not fill a pipe and stall inference during a long run.
    with (
        TemporaryFile(mode="w+t", encoding="utf-8") as stderr,
        subprocess.Popen(
            cmd,
            env={**os.environ, "PYTHONPATH": py_path},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            encoding="utf-8",
        ) as proc,
    ):
        try:
            yield OnnxWorkerClient(proc, stderr)
        finally:
            if proc.stdin:
                proc.stdin.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve")
    serve.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    serve.add_argument("--local-files-only", action="store_true")

    prefetch = sub.add_parser("prefetch")
    prefetch.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    prefetch.add_argument("--profiles", nargs="+", default=["minilm", "e5-large"])
    prefetch.add_argument("--rerankers", nargs="+", default=["bge-m3-int8"])

    args = parser.parse_args(argv)
    if args.command == "serve":
        _serve_worker(args.cache_dir, local_files_only=args.local_files_only)
        return 0
    summary = _prefetch(args.cache_dir, args.profiles, args.rerankers)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
