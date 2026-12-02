"""Encode passages and questions with pinned or configurable multilingual ONNX models."""

import os
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_REPOSITORY = "Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
MODEL_REVISION = "faf4aa4225822f3bc6376869cb1164e8e3feedd0"
DIMENSION = 384
TOKEN_LIMIT = 128
DEFAULT_CACHE = Path(__file__).resolve().parents[2] / ".venv" / "rag-model-cache"
_FILES = (
    "model_optimized.onnx",
    "config.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
)


@dataclass(frozen=True)
class EmbeddingProfile:
    """Declarative specification for a supported FastEmbed multilingual encoder."""

    name: str
    model_name: str
    dimension: int
    token_limit: int
    query_prefix: str = ""
    passage_prefix: str = ""
    repository: str | None = None
    revision: str | None = None

    def format_query(self, text: str) -> str:
        return f"{self.query_prefix}{text}" if self.query_prefix else text

    def format_passage(self, text: str) -> str:
        return f"{self.passage_prefix}{text}" if self.passage_prefix else text

    def model_schema(self) -> dict:
        schema: dict = {
            "schema_version": 1,
            "embedding_model": self.model_name,
            "embedding_revision": self.revision or self.name,
            "token_limit": self.token_limit,
        }
        if self.dimension != DIMENSION:
            schema["dense_dimensions"] = self.dimension
        return schema


EMBEDDING_PROFILES: dict[str, EmbeddingProfile] = {
    "minilm": EmbeddingProfile(
        name="minilm",
        model_name=MODEL_NAME,
        dimension=DIMENSION,
        token_limit=TOKEN_LIMIT,
        repository=MODEL_REPOSITORY,
        revision=MODEL_REVISION,
    ),
    "mpnet": EmbeddingProfile(
        name="mpnet",
        model_name="sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
        dimension=768,
        token_limit=512,
        repository="Xenova/paraphrase-multilingual-mpnet-base-v2",
    ),
    "e5-large": EmbeddingProfile(
        name="e5-large",
        model_name="intfloat/multilingual-e5-large",
        dimension=1024,
        token_limit=512,
        query_prefix="query: ",
        passage_prefix="passage: ",
        repository="Qdrant/multilingual-e5-large-onnx",
    ),
    "jina-v3": EmbeddingProfile(
        name="jina-v3",
        model_name="jinaai/jina-embeddings-v3",
        dimension=1024,
        token_limit=8192,
        repository="jinaai/jina-embeddings-v3",
    ),
}


def get_embedding_profile(name: str | None = None) -> EmbeddingProfile:
    """Resolve an embedding profile by explicit name or BUILDWISE_EMBEDDING_PROFILE."""
    key = (name or os.getenv("BUILDWISE_EMBEDDING_PROFILE", "minilm")).strip().casefold()
    if key not in EMBEDDING_PROFILES:
        valid = ", ".join(sorted(EMBEDDING_PROFILES))
        raise ValueError(f"지원하지 않는 임베딩 프로파일입니다: {key} (가능: {valid})")
    return EMBEDDING_PROFILES[key]


def _snapshot(cache_dir: Path, local_files_only: bool) -> Path:
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    # A commit-pinned, complete local snapshot needs no network request. The Hub
    # can return a partially populated snapshot when another download was interrupted.
    options = dict(
        repo_id=MODEL_REPOSITORY,
        revision=MODEL_REVISION,
        cache_dir=cache_dir,
        allow_patterns=list(_FILES),
    )
    try:
        cached = Path(snapshot_download(**options, local_files_only=True))
        if all((cached / name).is_file() for name in _FILES):
            return cached
    except LocalEntryNotFoundError:
        pass
    if local_files_only:
        raise FileNotFoundError(f"Model snapshot {MODEL_REVISION} is missing from {cache_dir}")
    snapshot = Path(snapshot_download(**options))
    missing = [name for name in _FILES if not (snapshot / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Incomplete snapshot {MODEL_REVISION}: {', '.join(missing)}")
    return snapshot


class LocalEmbedder:
    """CPU FastEmbed encoder. Only the first uncached use downloads model files."""

    dimension = DIMENSION
    token_limit = TOKEN_LIMIT
    profile = EMBEDDING_PROFILES["minilm"]

    def __init__(self, cache_dir: Path | None = None, *, local_files_only: bool = False):
        from fastembed import TextEmbedding

        location = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE
        self._snapshot = _snapshot(location, local_files_only)
        self._model = TextEmbedding(
            model_name=MODEL_NAME,
            specific_model_path=str(self._snapshot),
            cache_dir=str(location),
            local_files_only=True,
            providers=["CPUExecutionProvider"],
            threads=4,
            lazy_load=True,
        )

    def model_schema(self) -> dict:
        return self.profile.model_schema()

    def embed_documents(self, texts: Iterable[str]) -> Iterator[tuple[float, ...]]:
        """Batch only the caller's passage texts, preserving input order."""
        for vector in self._model.passage_embed(texts, batch_size=16):
            yield tuple(vector.tolist())

    def embed_query(self, text: str) -> tuple[float, ...]:
        """Encode a single query in the passage vector space."""
        vector = next(iter(self._model.query_embed(text)))
        return tuple(vector.tolist())

    def embed_queries(self, texts: Iterable[str]) -> Iterator[tuple[float, ...]]:
        """Batch-encode multiple queries in a single ONNX pass."""
        for vector in self._model.query_embed(texts):
            yield tuple(vector.tolist())

    def token_report(self, chunks: Mapping[str, dict]) -> dict:
        """Measure input lengths including special tokens, before the model truncates."""
        from fastembed.common.preprocessor_utils import load_tokenizer

        # Use FastEmbed's preprocessing, including its registered special tokens.
        # A separate tokenizer lets the inference instance keep its original limits.
        tokenizer, _ = load_tokenizer(self._snapshot)
        if not tokenizer.truncation or tokenizer.truncation["max_length"] != TOKEN_LIMIT:
            raise ValueError(f"Unexpected tokenizer limit for {MODEL_REVISION}")
        tokenizer.no_truncation()
        tokenizer.no_padding()
        texts = [chunk["chunk_text"] for chunk in chunks.values()]
        lengths = [len(encoding.ids) for encoding in tokenizer.encode_batch(texts)]
        truncated = [
            {"chunk_key": key, "tokens": count, "tokens_dropped": count - TOKEN_LIMIT}
            for key, count in zip(chunks, lengths, strict=True)
            if count > TOKEN_LIMIT
        ]
        return {
            "chunks": len(chunks),
            "token_limit": TOKEN_LIMIT,
            "min_tokens": min(lengths, default=0),
            "max_tokens": max(lengths, default=0),
            "truncated_count": len(truncated),
            "truncated": truncated,
        }


class ProfileEmbedder:
    """Configurable multilingual FastEmbed encoder supporting 512~8192 token models."""

    def __init__(
        self,
        profile: EmbeddingProfile,
        *,
        cache_dir: Path | None = None,
        local_files_only: bool = False,
    ):
        from fastembed import TextEmbedding

        self.profile = profile
        self.dimension = profile.dimension
        self.token_limit = profile.token_limit
        location = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE
        self._model = TextEmbedding(
            model_name=profile.model_name,
            cache_dir=str(location),
            local_files_only=local_files_only,
            providers=["CPUExecutionProvider"],
            threads=4,
            lazy_load=True,
        )

    def model_schema(self) -> dict:
        return self.profile.model_schema()

    def embed_documents(self, texts: Iterable[str]) -> Iterator[tuple[float, ...]]:
        formatted = (self.profile.format_passage(text) for text in texts)
        for vector in self._model.passage_embed(formatted, batch_size=16):
            yield tuple(vector.tolist())

    def embed_query(self, text: str) -> tuple[float, ...]:
        vector = next(iter(self._model.query_embed(self.profile.format_query(text))))
        return tuple(vector.tolist())

    def embed_queries(self, texts: Iterable[str]) -> Iterator[tuple[float, ...]]:
        formatted = (self.profile.format_query(text) for text in texts)
        for vector in self._model.query_embed(formatted):
            yield tuple(vector.tolist())


def create_embedder(
    profile: str | EmbeddingProfile | None = None,
    *,
    cache_dir: Path | None = None,
    local_files_only: bool = False,
) -> LocalEmbedder | ProfileEmbedder:
    """Build either the pinned MiniLM embedder or an upgraded multilingual profile embedder."""
    resolved = profile if isinstance(profile, EmbeddingProfile) else get_embedding_profile(profile)
    if resolved.name == "minilm":
        return LocalEmbedder(cache_dir=cache_dir, local_files_only=local_files_only)
    return ProfileEmbedder(resolved, cache_dir=cache_dir, local_files_only=local_files_only)
