"""업무 보조 에이전트가 참고하는 정책 RAG.

근거 세 묶음을 같은 검색(app.rag.search: 키워드 순위 + 벡터 순위 RRF 결합)으로 찾는다.
1. 공개 법령·제조사 보증 문서: data/rag/admin/public_policy.json (admin_collector.py 수집)
2. 고객 상담 쪽이 이미 검토한 제조사 규격 문서: data/rag/consultation/*.json
3. 빌드와이즈가 문서·정책 메뉴에 올린 문서 (admin_documents → 문단)
기업 문서는 그 기업 직원·에이전트만 찾을 수 있다.
"""

import json
import logging
import re
from dataclasses import dataclass
from functools import cache
from uuid import uuid5

from app.admin import store
from app.core.config import REPO_ROOT
from app.rag.points import POINT_NAMESPACE, Point
from app.rag.search import search

log = logging.getLogger(__name__)
PUBLIC = REPO_ROOT / "data" / "rag" / "admin" / "public_policy.json"
CONSULTATION = REPO_ROOT / "data" / "rag" / "consultation"
MAX_CHUNK = 600


@dataclass(frozen=True)
class Evidence:
    chunk_key: str
    title: str
    url: str | None
    publisher: str
    text: str
    score: float
    scope: str

    def as_dict(self) -> dict:
        return {
            "chunk_key": self.chunk_key,
            "title": self.title,
            "url": self.url,
            "publisher": self.publisher,
            "quote": self.text[:220],
            "score": round(self.score, 4),
            "scope": self.scope,
        }


def _payload(key, title, text, publisher, topic, url, scope) -> dict:
    return {
        "chunk_key": key,
        "chunk_text": text,
        "target": title,
        "source_title": title,
        "topics": [topic] if topic else [],
        "brands": [],
        "categories": [],
        "verification_status": "reviewed",
        "publisher": publisher,
        "url": url,
        "scope": scope,
    }


@cache
def _embedder():
    """첫 사용 때만 모델을 받는다. 실패하면 키워드 검색만 쓴다."""
    try:
        from app.rag.embeddings import LocalEmbedder

        return LocalEmbedder()
    except Exception as error:  # 네트워크·디스크 문제는 검색 품질만 낮추고 서비스는 유지
        log.warning("임베딩 모델을 불러오지 못해 키워드 검색만 사용합니다: %s", error)
        return None


def _vectors(texts: list[str]):
    embedder = _embedder()
    if embedder is None:
        return [None] * len(texts)
    return list(embedder.embed_documents(texts))


def _rows_public() -> list[dict]:
    rows = []
    if PUBLIC.exists():
        for row in json.loads(PUBLIC.read_text(encoding="utf-8")):
            rows.append({**row, "scope": "public"})
    for path in sorted(CONSULTATION.glob("*.json")):
        for row in json.loads(path.read_text(encoding="utf-8-sig")):
            # 같은 폴더에 문서가 아닌 설정 파일(예: game_profiles.json)이 생겨도 건너뛴다.
            if (
                not isinstance(row, dict)
                or not {"chunk_key", "title", "url", "text", "publisher"} <= row.keys()
            ):
                continue
            rows.append(
                {
                    "chunk_key": f"consultation:{row['chunk_key']}",
                    "title": row["title"],
                    "url": row["url"],
                    "text": row["text"],
                    "publisher": row["publisher"],
                    "topic": row.get("topic") or "제조사 규격",
                    "scope": "public",
                }
            )
    return rows


@cache
def public_points() -> tuple[Point, ...]:
    rows = _rows_public()
    vectors = _vectors([f"{r['title']}\n{r['text']}" for r in rows])
    return tuple(
        Point(
            uuid5(POINT_NAMESPACE, f"admin:{r['chunk_key']}"),
            _payload(
                r["chunk_key"],
                r["title"],
                r["text"],
                r["publisher"],
                r.get("topic"),
                r["url"],
                "public",
            ),
            vector,
        )
        for r, vector in zip(rows, vectors, strict=True)
    )


def split_document(text: str, limit: int = MAX_CHUNK) -> list[str]:
    """제목(#)·빈 줄 단위로 나누고 너무 길면 문장 단위로 자른다."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n|\n(?=#)", text) if b.strip()]
    chunks, current = [], ""
    for block in blocks:
        # 소제목(##)·질문(Q.)이 시작되면 앞 문단을 끊는다 — 한 문단이 한 주제를 갖게 해 검색 근거를 좁힌다.
        if current and re.match(r"##|Q\.", block) and current.count("\n") >= 1:
            chunks.append(current)
            current = ""
        sentences = re.split(r"(?<=[.!?다요])\s+", block) if len(block) > limit else [block]
        for sentence in sentences:
            if current and len(current) + len(sentence) + 1 > limit:
                chunks.append(current)
                current = sentence
            else:
                current = f"{current}\n{sentence}".strip()
    if current:
        chunks.append(current)
    return chunks


_company_cache: dict[str, tuple[Point, ...]] = {}


def company_points(connection) -> tuple[Point, ...]:
    """내부 문서가 바뀌면(updated_at) 문단을 다시 만든다."""
    docs = store.rows(
        connection.execute(
            """SELECT doc_id, title, kind, content, version, updated_at FROM admin_documents
               WHERE status = 'INDEXED' ORDER BY doc_id"""
        )
    )
    key = "|".join(f"{d['doc_id']}:{d['version']}:{d['updated_at']}" for d in docs)
    if key in _company_cache:
        return _company_cache[key]
    rows = []
    for doc in docs:
        for n, chunk in enumerate(split_document(doc["content"]), 1):
            rows.append(
                {
                    "chunk_key": f"doc{doc['doc_id']}:v{doc['version']}:{n}",
                    "title": f"{doc['title']} (v{doc['version']})",
                    "text": chunk,
                    "topic": doc["kind"],
                }
            )
    vectors = _vectors([f"{r['title']}\n{r['text']}" for r in rows])
    points = tuple(
        Point(
            uuid5(POINT_NAMESPACE, f"admin:{r['chunk_key']}"),
            _payload(
                r["chunk_key"],
                r["title"],
                r["text"],
                "빌드와이즈 내부 문서",
                r["topic"],
                None,
                "company",
            ),
            vector,
        )
        for r, vector in zip(rows, vectors, strict=True)
    )
    _company_cache.clear()
    _company_cache[key] = points
    return points


def retrieve(connection, query: str, limit: int = 4) -> list[Evidence]:
    points = list(public_points()) + list(company_points(connection))
    usable = [p for p in points if p.vector is not None]
    embedder = _embedder() if usable else None
    query_vector = embedder.embed_query(query) if embedder is not None else None
    if query_vector is None:
        points = [Point(p.id, p.payload, None) for p in points]
    hits = search(points, query, query_vector=query_vector, limit=limit)
    return [
        Evidence(
            h.point.payload["chunk_key"],
            h.point.payload["source_title"],
            h.point.payload["url"],
            h.point.payload["publisher"],
            h.point.payload["chunk_text"],
            h.score,
            h.point.payload["scope"],
        )
        for h in hits
    ]


def index_document(connection, doc_id: int) -> int:
    """문서를 문단으로 나눠 검색 대상으로 올린다. 문단 수를 돌려준다."""
    doc = store.row(connection.execute("SELECT * FROM admin_documents WHERE doc_id = ?", (doc_id,)))
    if doc is None:
        raise ValueError("문서를 찾을 수 없습니다.")
    chunks = split_document(doc["content"])
    status = "INDEXED" if chunks else "FAILED"
    connection.execute(
        "UPDATE admin_documents SET status = ?, chunk_count = ?, updated_at = ? WHERE doc_id = ?",
        (status, len(chunks), store.now(), doc_id),
    )
    if chunks:
        company_points(connection)
    return len(chunks)
