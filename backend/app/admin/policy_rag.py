"""Company-scoped public/private policy RAG with automatic chunking and permission guards."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.rag.chunker import ChunkConfig
from app.rag.ingestion import (
    SourceDocument,
    document_to_points,
    load_documents,
    read_points_jsonl,
    write_points_jsonl,
)
from app.rag.points import Point
from app.rag.reranker import LexicalProximityReranker, Reranker
from app.rag.search import search as lexical_hybrid_search

PolicyVisibility = Literal["public", "private"]
PolicyAccessRole = Literal["customer", "admin"]


def _require_company_id(company_id: Any) -> int:
    if type(company_id) is not int or not 1 <= company_id < 2**63:
        raise ValueError("company_id는 유효한 양의 정수여야 합니다.")
    return company_id


def _require_domain(domain: Any) -> str:
    if not isinstance(domain, str) or not domain.strip():
        raise ValueError("domain을 지정해 주세요.")
    return domain.strip().casefold()


class PolicyEntry(BaseModel):
    """Single company policy document to be chunked and indexed under tenant scope."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    doc_id: str = Field(min_length=1, max_length=160)
    company_id: int = Field(ge=1, le=2**63 - 1)
    domain: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=240)
    text: str = Field(min_length=1, max_length=200_000)
    version: int = Field(default=1, ge=1, le=2**31 - 1)
    visibility: PolicyVisibility = "public"
    source_url: str = Field(default="", max_length=2048)
    publisher: str = Field(default="", max_length=160)
    topics: list[str] = Field(default_factory=list)

    @field_validator("domain")
    @classmethod
    def normalize_domain(cls, value: str) -> str:
        return value.strip().casefold()


@dataclass(frozen=True)
class PolicyCitation:
    chunk_key: str
    doc_id: str
    title: str
    version: int
    section: str
    text: str
    source_url: str
    visibility: PolicyVisibility
    company_id: int
    domain: str
    score: float

    def format_source(self, number: int) -> str:
        section_suffix = f" · {self.section}" if self.section else ""
        label = f"[{number}] {self.title} (v{self.version}{section_suffix})"
        return f"{label} — {self.source_url}" if self.source_url else label


class PolicyRAGIndex:
    """Tenant-isolated policy retrieval index enforcing company_id and visibility permissions."""

    def __init__(
        self,
        *,
        chunk_config: ChunkConfig | None = None,
        token_counter: Callable[[str], int] | None = None,
        store: Any = None,
        embedder: Any = None,
        reranker: Reranker | None = None,
        use_reranker: bool = True,
    ) -> None:
        self._chunk_config = chunk_config or ChunkConfig()
        self._token_counter = token_counter
        self._store = store
        self._embedder = embedder
        self._reranker = (
            reranker
            if reranker is not None
            else (LexicalProximityReranker() if use_reranker else None)
        )
        # Active chunks keyed by (domain, company_id, doc_id) -> (version, tuple[Point, ...])
        self._docs: dict[tuple[str, int, str], tuple[int, tuple[Point, ...]]] = {}

    @property
    def point_count(self) -> int:
        return sum(len(points) for _, points in self._docs.values())

    def _all_points(self) -> list[Point]:
        return [point for _, points in self._docs.values() for point in points]

    def upsert_policy(self, entry: PolicyEntry) -> dict[str, Any]:
        """Chunk and index one company policy; newer versions supersede active older chunks."""
        scope_key = (entry.domain, entry.company_id, entry.doc_id)
        existing = self._docs.get(scope_key)
        if existing is not None:
            current_version, current_points = existing
            if entry.version < current_version:
                raise ValueError(
                    f"이미 더 높은 버전(v{current_version})이 등록되어 있습니다: {entry.doc_id}"
                )
            if entry.version == current_version:
                existing_hash = current_points[0].payload.get("document_hash")
                candidate_doc = self._to_source_document(entry)
                candidate_points = tuple(
                    document_to_points(
                        candidate_doc,
                        config=self._chunk_config,
                        token_counter=self._token_counter,
                    )
                )
                if (
                    candidate_points
                    and candidate_points[0].payload.get("document_hash") == existing_hash
                ):
                    return {
                        "doc_id": entry.doc_id,
                        "company_id": entry.company_id,
                        "domain": entry.domain,
                        "version": entry.version,
                        "visibility": entry.visibility,
                        "chunks": len(current_points),
                        "status": "unchanged",
                    }
                raise ValueError(
                    f"같은 버전(v{entry.version})의 본문은 변경할 수 없습니다. 버전을 올려 주세요."
                )

        source_doc = self._to_source_document(entry)
        points = tuple(
            document_to_points(
                source_doc,
                config=self._chunk_config,
                token_counter=self._token_counter,
            )
        )
        if not points:
            raise ValueError(f"정책 문서에서 색인할 청크를 생성하지 못했습니다: {entry.doc_id}")

        previous_ids = [str(p.id) for p in existing[1]] if existing is not None else []
        if self._store is not None:
            if self._embedder is None:
                raise ValueError("Qdrant 정책 색인에는 embedder가 필요합니다.")
            if previous_ids:
                self._store.client.delete(
                    collection_name=self._store.collection,
                    points_selector=previous_ids,
                    wait=True,
                )
            vectors = self._embedder.embed_documents(p.payload["chunk_text"] for p in points)
            self._store.upsert(points, vectors)

        self._docs[scope_key] = (entry.version, points)
        return {
            "doc_id": entry.doc_id,
            "company_id": entry.company_id,
            "domain": entry.domain,
            "version": entry.version,
            "visibility": entry.visibility,
            "chunks": len(points),
            "status": "updated" if existing is not None else "indexed",
        }

    def ingest_path(
        self,
        path: Path,
        *,
        company_id: int,
        domain: str,
        visibility: PolicyVisibility | None = None,
        version: int | None = None,
    ) -> list[dict[str, Any]]:
        """Load policy files (.md/.txt/.json/.jsonl) and index them under the given tenant."""
        cid = _require_company_id(company_id)
        dom = _require_domain(domain)
        defaults: dict[str, Any] = {
            "company_id": cid,
            "domain": dom,
            "document_type": "company_policy",
        }
        if visibility is not None:
            defaults["visibility"] = visibility
        if version is not None:
            defaults["version"] = version

        documents = load_documents(path, defaults=defaults)
        reports: list[dict[str, Any]] = []
        for doc in documents:
            entry = PolicyEntry(
                doc_id=doc.doc_id,
                company_id=cid,
                domain=dom,
                title=doc.title,
                text=doc.text,
                version=version if version is not None else doc.version,
                visibility=visibility if visibility is not None else doc.visibility,
                source_url=doc.source_url,
                publisher=doc.publisher,
                topics=list(doc.topics),
            )
            reports.append(self.upsert_policy(entry))
        return reports

    def save_jsonl(self, path: Path) -> int:
        """Persist all active chunked policy points to UTF-8 JSONL."""
        return write_points_jsonl(self._all_points(), path)

    def load_jsonl(self, path: Path) -> int:
        """Restore previously persisted active policy chunks from UTF-8 JSONL."""
        points = read_points_jsonl(path)
        grouped: dict[tuple[str, int, str], list[Point]] = {}
        for point in points:
            payload = point.payload
            cid = _require_company_id(payload.get("company_id"))
            dom = _require_domain(payload.get("domain"))
            doc_id = str(payload.get("doc_id") or payload["source_key"])
            grouped.setdefault((dom, cid, doc_id), []).append(point)

        loaded = 0
        for key, group in grouped.items():
            versions = {int(p.payload.get("version", 1)) for p in group}
            latest = max(versions)
            active = tuple(p for p in group if int(p.payload.get("version", 1)) == latest)
            self._docs[key] = (latest, active)
            loaded += len(active)
        return loaded

    def search(
        self,
        query: str,
        *,
        company_id: int,
        domain: str,
        role: PolicyAccessRole = "customer",
        include_private: bool = False,
        limit: int = 3,
    ) -> list[PolicyCitation]:
        """Search only within one company+domain and enforce public/private visibility rules."""
        cid = _require_company_id(company_id)
        dom = _require_domain(domain)
        if not query or not query.strip() or limit <= 0:
            return []
        if role not in {"customer", "admin"}:
            raise ValueError("지원하지 않는 조회 권한입니다.")
        if role == "customer" and include_private:
            raise PermissionError("고객 역할은 비공개 기업 문서를 조회할 수 없습니다.")

        allowed_visibilities: Sequence[str] = (
            ("public", "private") if (role == "admin" and include_private) else ("public",)
        )
        filters: dict[str, Any] = {
            "company_id": cid,
            "domain": dom,
            "visibility": list(allowed_visibilities),
        }

        fetch_limit = max(limit * 3, 10) if self._reranker is not None else limit
        if self._store is not None and self._embedder is not None:
            raw_hits = self._store.search(
                query,
                self._embedder.embed_query(query),
                mode="hybrid",
                filters=filters,
                limit=fetch_limit,
            )
            scored = [(hit.payload, float(hit.score)) for hit in raw_hits]
        else:
            hits = lexical_hybrid_search(
                self._all_points(), query, filters=filters, limit=fetch_limit
            )
            scored = [(hit.point.payload, float(hit.score)) for hit in hits]

        if self._reranker is not None and len(scored) > 1:
            ordered = self._reranker.rerank(query, [payload for payload, _ in scored], limit=limit)
            score_by_key = {payload["chunk_key"]: score for payload, score in scored}
            scored = [(payload, score_by_key[payload["chunk_key"]]) for payload in ordered]
        else:
            scored = scored[:limit]

        citations: list[PolicyCitation] = []
        allowed_set = set(allowed_visibilities)
        for payload, score in scored:
            # Defense-in-depth scope verification before returning any citation.
            if (
                payload.get("company_id") != cid
                or payload.get("domain") != dom
                or payload.get("visibility") not in allowed_set
            ):
                continue
            citations.append(
                PolicyCitation(
                    chunk_key=payload["chunk_key"],
                    doc_id=payload["doc_id"],
                    title=payload["source_title"],
                    version=int(payload["version"]),
                    section=payload.get("section") or "",
                    text=payload["chunk_text"],
                    source_url=payload.get("source_url") or "",
                    visibility=payload["visibility"],
                    company_id=cid,
                    domain=dom,
                    score=score,
                )
            )
        return citations

    @staticmethod
    def _to_source_document(entry: PolicyEntry) -> SourceDocument:
        return SourceDocument(
            doc_id=entry.doc_id,
            title=entry.title,
            text=entry.text,
            source_url=entry.source_url,
            publisher=entry.publisher or f"company-{entry.company_id}",
            document_type="company_policy",
            target=entry.title,
            domain=entry.domain,
            company_id=entry.company_id,
            visibility=entry.visibility,
            version=entry.version,
            verification_status="verified",
            topics=list(entry.topics),
        )
