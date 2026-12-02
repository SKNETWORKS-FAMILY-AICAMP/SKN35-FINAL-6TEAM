"""Domain-neutral document parsing, automatic chunking, and Qdrant/JSONL ingestion."""

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.rag.chunker import ChunkConfig, chunk_document, content_sha256
from app.rag.points import POINT_NAMESPACE, Point

_SUPPORTED_SUFFIXES = {".md", ".txt", ".json", ".jsonl"}
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)
_MD_H1 = re.compile(r"^#\s+(.+?)\s*#*$")


def _clean_tags(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))


def _validate_https(url: str) -> str:
    value = url.strip()
    if not value:
        return ""
    if any(ch.isspace() or not ch.isprintable() for ch in value) or "\\" in value:
        raise ValueError("source_url에는 공백이나 제어 문자를 포함할 수 없습니다.")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("source_url은 인증 정보 없는 공개 HTTPS URL이어야 합니다.")
    return value


class SourceDocument(BaseModel):
    """Validated input document prior to automatic chunking and indexing."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    doc_id: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=240)
    text: str = Field(min_length=1, max_length=200_000)
    source_url: str = Field(default="", max_length=2048)
    publisher: str = Field(default="", max_length=160)
    document_type: str = Field(default="document", min_length=1, max_length=80)
    target: str = Field(default="", max_length=240)
    domain: str = Field(default="", max_length=64)
    company_id: int | None = Field(default=None, ge=1, le=2**63 - 1)
    visibility: Literal["public", "private"] = "public"
    version: int = Field(default=1, ge=1, le=2**31 - 1)
    verification_status: str = Field(default="verified", min_length=1, max_length=64)
    brands: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_url")
    @classmethod
    def check_source_url(cls, value: str) -> str:
        return _validate_https(value)

    @field_validator("brands", "categories", "topics")
    @classmethod
    def check_tag_lists(cls, value: list[str]) -> list[str]:
        return _clean_tags(value)


@dataclass(frozen=True)
class IngestionResult:
    points: tuple[Point, ...]
    report: dict[str, Any]


def _parse_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    match = _FRONTMATTER.match(normalized)
    if not match:
        return {}, normalized
    header_block, body = match.groups()
    fields: dict[str, Any] = {}
    for line in header_block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key in {"brands", "categories", "topics"}:
            if value.startswith("[") and value.endswith("]"):
                items = [part.strip().strip('"').strip("'") for part in value[1:-1].split(",")]
            else:
                items = [part.strip() for part in value.split(",")]
            fields[key] = _clean_tags(items)
        elif key in {"company_id", "version"} and value:
            fields[key] = int(value)
        elif value:
            fields[key] = value
    return fields, body


def _first_heading(body: str) -> str:
    for line in body.splitlines():
        match = _MD_H1.match(line.strip())
        if match:
            return match.group(1).strip()
    return ""


def _coerce_row(
    raw: Mapping[str, Any], *, fallback_id: str, defaults: Mapping[str, Any]
) -> SourceDocument:
    merged: dict[str, Any] = {**defaults}
    aliases = {
        "id": "doc_id",
        "chunk_key": "doc_id",
        "url": "source_url",
        "content": "text",
        "body": "text",
        "chunk_text": "text",
        "status": "verification_status",
    }
    extra_meta: dict[str, Any] = dict(merged.pop("metadata", {}) or {})
    known_fields = set(SourceDocument.model_fields)
    for key, value in raw.items():
        if value is None:
            continue
        canonical = aliases.get(key, key)
        if canonical == "metadata" and isinstance(value, Mapping):
            extra_meta.update(value)
        elif canonical == "topic" and isinstance(value, str):
            existing = list(merged.get("topics") or [])
            if value.strip():
                existing.append(value.strip())
            merged["topics"] = _clean_tags(existing)
        elif canonical in {"brands", "categories", "topics"} and isinstance(value, str):
            merged[canonical] = _clean_tags([part for part in value.split(",")])
        elif canonical in known_fields:
            merged[canonical] = value
        else:
            extra_meta[key] = value

    merged.setdefault("doc_id", fallback_id)
    merged.setdefault("title", merged["doc_id"])
    merged["metadata"] = extra_meta
    return SourceDocument.model_validate(merged)


def _load_file(path: Path, *, root: Path, defaults: Mapping[str, Any]) -> list[SourceDocument]:
    suffix = path.suffix.lower()
    rel = path.relative_to(root).as_posix() if path != root else path.name
    stem_id = re.sub(r"[^a-zA-Z0-9._:-]+", "-", rel.rsplit(".", 1)[0]).strip("-") or path.stem

    if suffix in {".md", ".txt"}:
        raw = path.read_text(encoding="utf-8-sig")
        front, body = _parse_frontmatter(raw) if suffix == ".md" else ({}, raw)
        title = front.get("title") or _first_heading(body) or path.stem
        record = {
            **front,
            "doc_id": front.get("doc_id") or stem_id,
            "title": title,
            "text": body.strip(),
            "metadata": {"source_file": rel, **(front.get("metadata") or {})},
        }
        return [_coerce_row(record, fallback_id=stem_id, defaults=defaults)]

    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = payload if isinstance(payload, list) else [payload]
        docs = []
        for idx, row in enumerate(rows, start=1):
            if not isinstance(row, Mapping):
                raise ValueError(f"{path}: JSON 항목 {idx}은 객체여야 합니다.")
            docs.append(_coerce_row(row, fallback_id=f"{stem_id}-{idx:03d}", defaults=defaults))
        return docs

    if suffix == ".jsonl":
        docs = []
        for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, Mapping):
                raise ValueError(f"{path}:{line_no}: JSONL 행은 객체여야 합니다.")
            docs.append(_coerce_row(row, fallback_id=f"{stem_id}-{line_no:03d}", defaults=defaults))
        return docs

    raise ValueError(f"지원하지 않는 문서 형식입니다: {path.suffix}")


def load_documents(
    source_path: Path, *, defaults: Mapping[str, Any] | None = None
) -> list[SourceDocument]:
    """Load documents from a single file or recursively from a directory."""
    path = Path(source_path)
    base_defaults = dict(defaults or {})
    if path.is_file():
        return _load_file(path, root=path.parent, defaults=base_defaults)
    if not path.is_dir():
        raise FileNotFoundError(f"적재 대상 경로가 없습니다: {path}")

    files = sorted(
        candidate
        for candidate in path.rglob("*")
        if candidate.is_file() and candidate.suffix.lower() in _SUPPORTED_SUFFIXES
    )
    if not files:
        raise ValueError(f"적재할 문서(.md, .txt, .json, .jsonl)가 없습니다: {path}")
    documents: list[SourceDocument] = []
    for file_path in files:
        documents.extend(_load_file(file_path, root=path, defaults=base_defaults))
    return documents


def document_to_points(
    document: SourceDocument,
    *,
    config: ChunkConfig | None = None,
    token_counter: Callable[[str], int] | None = None,
) -> list[Point]:
    """Chunk one validated document into stable UUID5 retrieval points."""
    chunks = chunk_document(
        document.text, title=document.title, config=config, token_counter=token_counter
    )
    if not chunks:
        return []
    publisher = document.publisher or (
        urlsplit(document.source_url).hostname if document.source_url else "internal"
    )
    scope_parts: list[str] = []
    if document.domain:
        scope_parts.append(document.domain)
    if document.company_id is not None:
        scope_parts.append(f"c{document.company_id}")
    scope_prefix = f"{':'.join(scope_parts)}:" if scope_parts else ""
    source_key = f"{scope_prefix}{document.doc_id}:v{document.version}"
    doc_hash = content_sha256(document.text)
    points: list[Point] = []
    for chunk in chunks:
        chunk_key = f"{source_key}:c{chunk.index:03d}"
        topics = _clean_tags([*document.topics, *([chunk.section] if chunk.section else [])])
        payload: dict[str, Any] = {
            "chunk_key": chunk_key,
            "source_key": source_key,
            "doc_id": document.doc_id,
            "chunk_text": chunk.text,
            "source_title": document.title,
            "source_url": document.source_url,
            "canonical_source_url": document.source_url,
            "publisher": publisher,
            "document_type": document.document_type,
            "target": document.target or document.title,
            "brands": list(document.brands),
            "categories": list(document.categories),
            "topics": topics,
            "verification_status": document.verification_status,
            "domain": document.domain,
            "company_id": document.company_id,
            "visibility": document.visibility,
            "version": document.version,
            "section": chunk.section,
            "chunk_index": chunk.index,
            "chunk_count": len(chunks),
            "token_estimate": chunk.token_estimate,
            "content_hash": chunk.content_hash,
            "document_hash": doc_hash,
            "metadata": dict(document.metadata),
            "links": {"parts": [], "compatibilities": []},
        }
        points.append(Point(uuid5(POINT_NAMESPACE, chunk_key), payload, None))
    return points


def write_points_jsonl(points: Iterable[Point], path: Path) -> int:
    """Atomically write point payloads as UTF-8 JSONL."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = [point.payload for point in points]
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, delete=False, suffix=".tmp"
    ) as tmp:
        for payload in rows:
            tmp.write(json.dumps(payload, ensure_ascii=False) + "\n")
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_name = tmp.name
    os.replace(tmp_name, target)
    return len(rows)


def read_points_jsonl(path: Path) -> list[Point]:
    """Reload previously ingested point payloads from UTF-8 JSONL."""
    points: list[Point] = []
    with Path(path).open("r", encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict) or not payload.get("chunk_key"):
                raise ValueError(f"{path}:{line_no}: chunk_key가 있는 JSON 객체가 필요합니다.")
            points.append(Point(uuid5(POINT_NAMESPACE, payload["chunk_key"]), payload, None))
    return points


def ingest_documents(
    documents: Sequence[SourceDocument],
    *,
    config: ChunkConfig | None = None,
    token_counter: Callable[[str], int] | None = None,
    output_jsonl: Path | None = None,
    store: Any = None,
    embedder: Any = None,
) -> IngestionResult:
    """Chunk, deduplicate, optionally archive to JSONL, and optionally upsert into Qdrant."""
    cfg = config or ChunkConfig()
    seen: dict[str, Point] = {}
    duplicate_keys = 0
    for document in documents:
        for point in document_to_points(document, config=cfg, token_counter=token_counter):
            key = point.payload["chunk_key"]
            if key in seen:
                duplicate_keys += 1
            seen[key] = point

    points = tuple(seen.values())
    token_counts = [p.payload["token_estimate"] for p in points]
    over_limit = [
        p.payload["chunk_key"] for p in points if p.payload["token_estimate"] > cfg.max_tokens
    ]

    written = 0
    if output_jsonl is not None:
        written = write_points_jsonl(points, output_jsonl)

    upserted = None
    if store is not None:
        if embedder is None:
            raise ValueError("Qdrant에 색인하려면 embedder가 필요합니다.")
        vectors = embedder.embed_documents(p.payload["chunk_text"] for p in points)
        upserted = store.upsert(points, vectors)

    report = {
        "documents": len(documents),
        "chunks": len(points),
        "duplicate_keys_overwritten": duplicate_keys,
        "max_tokens_budget": cfg.max_tokens,
        "overlap_tokens": cfg.overlap_tokens,
        "min_token_estimate": min(token_counts, default=0),
        "max_token_estimate": max(token_counts, default=0),
        "over_budget_count": len(over_limit),
        "output_jsonl": str(output_jsonl.resolve()) if output_jsonl is not None else None,
        "written_jsonl_rows": written,
        "collection_points": upserted,
    }
    return IngestionResult(points=points, report=report)
