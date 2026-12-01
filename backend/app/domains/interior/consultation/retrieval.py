"""Load and search the furniture domain's own source-checked consultation cards."""

import json
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid5

from qdrant_client import QdrantClient

from app.rag.embeddings import LocalEmbedder
from app.rag.points import POINT_NAMESPACE, Point, build_payload
from app.rag.qdrant_store import QdrantStore
from app.rag.search import search as keyword_search

_BACKEND = Path(__file__).resolve().parents[4]
DEFAULT_CARDS = _BACKEND.parent / "data" / "rag" / "interior" / "consultation_cards.jsonl"
DEFAULT_INDEX = _BACKEND / ".cache" / "qdrant-interior"
DEFAULT_MODEL_CACHE = _BACKEND / ".cache" / "rag-model-cache"
COLLECTION = "buildwise_interior_consultation"
_CONSULTATION = "침실 상담"
_LAYOUT_REFERENCE = "배치 테스트 참고"
_SOURCE_CHECKED = "source_checked"


@dataclass(frozen=True)
class Evidence:
    key: str
    title: str
    text: str
    sources: tuple[dict[str, str], ...]
    topics: tuple[str, ...]


def _text_fields(value: object, fields: tuple[str, ...]) -> bool:
    return isinstance(value, dict) and all(
        isinstance(value.get(field), str) and value[field].strip() for field in fields
    )


def _source_url(url: str) -> bool:
    if any(character.isspace() for character in url):
        return False
    parsed = urlsplit(url)
    return parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None


def _card_point(card: dict) -> Point:
    if not _text_fields(card, ("id", "title", "category", "text")):
        raise ValueError("카드에 id, title, category, text가 필요합니다.")
    category = card["category"]
    if category not in {_CONSULTATION, _LAYOUT_REFERENCE}:
        raise ValueError(f"알 수 없는 가구 상담 카드 분류입니다: {category}")
    topics = card.get("topics")
    if (
        not isinstance(topics, list)
        or not topics
        or any(not isinstance(topic, str) or not topic.strip() for topic in topics)
    ):
        raise ValueError("카드 주제를 하나 이상 입력해 주세요.")
    sources = card.get("sources")
    if (
        not isinstance(sources, list)
        or not sources
        or any(
            not _text_fields(source, ("title", "url", "role")) or not _source_url(source["url"])
            for source in sources
        )
    ):
        raise ValueError("출처마다 제목, HTTPS URL, 역할이 필요합니다.")

    key = card["id"]
    title = card["title"].strip()
    source = sources[0]
    payload = build_payload(
        {
            "chunk_key": key,
            "source_key": key,
            "chunk_text": f"{title}\n{card['text'].strip()}",
            "document_type": "interior_consultation_card",
            "대상": title,
            "주제": topics[0],
            "검증 상태": _SOURCE_CHECKED,
            "metadata": {
                "category": category,
                "locale": "ko-KR",
                "content_origin": "buildwise_authored",
                "sources": sources,
            },
        },
        {
            "source_key": key,
            "문서명": source["title"],
            "정규 URL": source["url"],
            "발행처": urlsplit(source["url"]).hostname,
        },
    )
    payload["topics"] = topics
    return Point(uuid5(POINT_NAMESPACE, key), payload, None)


def _load_points(cards_path: Path) -> list[Point]:
    points = {}
    with cards_path.open(encoding="utf-8-sig") as cards:
        for line_number, line in enumerate(cards, start=1):
            if not line.strip():
                continue
            try:
                point = _card_point(json.loads(line))
                key = point.payload["chunk_key"]
                if key in points:
                    raise ValueError(f"중복 카드 ID입니다: {key}")
            except ValueError as error:
                raise ValueError(f"{cards_path}:{line_number}: {error}") from error
            points[key] = point
    if not points:
        raise ValueError(f"적재할 가구 상담 카드가 없습니다: {cards_path}")
    return list(points.values())


def index_cards(cards_path: Path, index_path: Path, embedder: LocalEmbedder) -> int:
    """Upsert authored cards by stable ID and return the collection size."""
    points = _load_points(cards_path)
    texts = {point.payload["chunk_key"]: point.payload for point in points}
    report = embedder.token_report(texts)
    if report["truncated_count"]:
        keys = ", ".join(row["chunk_key"] for row in report["truncated"])
        raise ValueError(f"임베딩 입력 한도를 넘은 카드를 줄여 주세요: {keys}")
    vectors = embedder.embed_documents(point.payload["chunk_text"] for point in points)
    with closing(QdrantClient(path=str(index_path))) as client:
        return QdrantStore(client, COLLECTION).upsert(points, vectors)


class ConsultationRetriever:
    def __init__(self, store: QdrantStore, embedder: LocalEmbedder | None):
        self._store = store
        self._embedder = embedder
        self.mode = "hybrid" if embedder is not None else "keyword"

    def search(self, query: str, *, topics: Sequence[str] = (), limit: int = 3) -> list[Evidence]:
        """Search reviewed customer-facing cards, optionally narrowing to any named topic."""
        if not query.strip():
            return []
        filters: dict[str, str | Sequence[str]] = {
            "category": _CONSULTATION,
            "verification_status": _SOURCE_CHECKED,
        }
        if topics:
            filters["topic"] = topics
        if self._embedder is None:
            points = self._store.evidence_points(filters)
            payloads = [hit.point.payload for hit in keyword_search(points, query, limit=limit)]
        else:
            hits = self._store.search(
                query, self._embedder.embed_query(query), filters=filters, limit=limit
            )
            payloads = [hit.payload for hit in hits]
        return [
            Evidence(
                key=payload["chunk_key"],
                title=payload["target"],
                text=payload["chunk_text"].removeprefix(f"{payload['target']}\n"),
                sources=tuple(payload["metadata"]["sources"]),
                topics=tuple(payload["topics"]),
            )
            for payload in payloads
        ]


@contextmanager
def open_retriever(
    index_path: Path = DEFAULT_INDEX, model_cache: Path = DEFAULT_MODEL_CACHE
) -> Iterator[ConsultationRetriever]:
    """Use the local model when available and the same Qdrant records as a keyword fallback."""
    if not index_path.is_dir():
        raise FileNotFoundError(
            f"가구 상담 색인이 없습니다. 먼저 index를 실행해 주세요: {index_path}"
        )
    with closing(QdrantClient(path=str(index_path))) as client:
        if not client.collection_exists(COLLECTION):
            raise FileNotFoundError(f"가구 상담 컬렉션이 없습니다: {COLLECTION}")
        try:
            embedder = LocalEmbedder(cache_dir=model_cache, local_files_only=True)
        except (
            ImportError,
            FileNotFoundError,
        ):
            embedder = None
        yield ConsultationRetriever(QdrantStore(client, COLLECTION), embedder)
