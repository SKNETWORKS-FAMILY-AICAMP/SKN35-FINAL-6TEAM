"""Load and search the furniture domain's own source-checked consultation cards."""

import hashlib
import json
import logging
import os
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit
from uuid import uuid5

from qdrant_client import QdrantClient

from app.rag.embeddings import LocalEmbedder
from app.rag.points import POINT_NAMESPACE, Point, build_payload
from app.rag.qdrant_store import QdrantStore
from app.rag.reranker import Reranker, create_reranker
from app.rag.search import search as keyword_search

from .encoder import EncoderProcess, open_encoder

_BACKEND = Path(__file__).resolve().parents[4]
DEFAULT_CARDS = _BACKEND.parent / "data" / "rag" / "interior" / "consultation_cards.jsonl"
DEFAULT_SUPPLEMENT = DEFAULT_CARDS.with_name("consultation_supplement.jsonl")
DEFAULT_EXPANDED = DEFAULT_CARDS.with_name("consultation_expanded_cards.jsonl")
DEFAULT_INDEX = _BACKEND / ".cache" / "qdrant-interior"
DEFAULT_MODEL_CACHE = _BACKEND / ".cache" / "rag-model-cache"
COLLECTION = "buildwise_interior_consultation"
_CONSULTATION = "침실 상담"
_LAYOUT_REFERENCE = "배치 테스트 참고"
_SOURCE_CHECKED = "source_checked"
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Evidence:
    key: str
    title: str
    text: str
    sources: tuple[dict[str, str], ...]
    topics: tuple[str, ...]
    manufacturer_names: tuple[str, ...] = ()

    @classmethod
    def from_payload(cls, payload: dict) -> Self:
        return cls(
            key=payload["chunk_key"],
            title=payload["target"],
            text=payload["chunk_text"].removeprefix(f"{payload['target']}\n"),
            sources=tuple(payload["metadata"]["sources"]),
            topics=tuple(payload["topics"]),
            manufacturer_names=tuple(payload["metadata"].get("manufacturer_names", ())),
        )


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
    manufacturer_names = card.get("manufacturer_names", [])
    if not isinstance(manufacturer_names, list) or not all(
        isinstance(name, str) and name.strip() for name in manufacturer_names
    ):
        raise ValueError("제조사 이름과 별칭에는 비어 있지 않은 문자열 목록이 필요합니다.")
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
                **({"manufacturer_names": manufacturer_names} if manufacturer_names else {}),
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


def _load_points(cards_path: Path, *additional_cards: Path) -> list[Point]:
    points = {}
    for path in (cards_path, *additional_cards):
        previous_count = len(points)
        with path.open(encoding="utf-8-sig") as cards:
            for line_number, line in enumerate(cards, start=1):
                if not line.strip():
                    continue
                try:
                    point = _card_point(json.loads(line))
                    key = point.payload["chunk_key"]
                    if key in points:
                        raise ValueError(f"중복 카드 ID입니다: {key}")
                except ValueError as error:
                    raise ValueError(f"{path}:{line_number}: {error}") from error
                points[key] = point
        if len(points) == previous_count:
            raise ValueError(f"적재할 가구 상담 카드가 없습니다: {path}")
    return list(points.values())


def index_fingerprint() -> str:
    """Identify the default production cards and their embedding model."""
    model = json.dumps(LocalEmbedder.profile.model_schema(), sort_keys=True).encode()
    digest = hashlib.sha256(model)
    for cards in (DEFAULT_CARDS, DEFAULT_SUPPLEMENT):
        digest.update(hashlib.sha256(cards.read_bytes()).digest())
    return digest.hexdigest()


def index_cards(
    cards_path: Path,
    index_path: Path,
    embedder: LocalEmbedder | EncoderProcess,
    *,
    additional_cards: Sequence[Path] = (),
) -> int:
    """Upsert authored cards by stable ID and return the collection size."""
    points = _load_points(cards_path, *additional_cards)
    texts = {point.payload["chunk_key"]: point.payload for point in points}
    report = embedder.token_report(texts)
    if report["truncated_count"]:
        keys = ", ".join(row["chunk_key"] for row in report["truncated"])
        raise ValueError(f"임베딩 입력 한도를 넘은 카드를 줄여 주세요: {keys}")
    vectors = embedder.embed_documents(point.payload["chunk_text"] for point in points)
    with closing(QdrantClient(path=str(index_path))) as client:
        return QdrantStore(client, COLLECTION).upsert(points, vectors)


class ConsultationRetriever:
    def __init__(
        self,
        store: QdrantStore,
        embedder: LocalEmbedder | EncoderProcess | None,
        *,
        reranker: Reranker | None = None,
        local_preview: bool = False,
    ):
        self._store = store
        self._embedder = embedder
        self._reranker = (
            reranker
            if reranker is not None
            else create_reranker(os.getenv("BUILDWISE_RERANKER", "lexical"))
        )
        self.mode = "hybrid" if embedder is not None else "keyword"
        self._local_preview = local_preview
        self._preview_order: dict[str, dict[str, int]] = {}

    def search_official(self, question: str) -> list[Evidence] | None:
        if not self._local_preview:
            return None
        from .dpr_preview import is_official_question, search_preview

        try:
            if is_official_question(question):
                return search_preview(question, lane="official")
        except (OSError, ImportError, RuntimeError, ValueError, KeyError) as error:
            _LOG.warning("Local official reference preview unavailable (%s)", type(error).__name__)
        return None

    def rank_consultation(self, question: str, evidence: list[Evidence]) -> list[Evidence]:
        if not self._local_preview:
            return evidence

        # Preserve exact topic eligibility and the order of specialized supplemental cards.
        evaluated_cards = {f"interior-{i:02}" for i in range(1, 8)}
        slots = [i for i, card in enumerate(evidence) if card.key in evaluated_cards]
        if len(slots) < 2:
            return evidence
        from .dpr_preview import search_preview

        try:
            if question not in self._preview_order:
                order = search_preview(question, lane="consultation", limit=len(evaluated_cards))
                self._preview_order[question] = {card.key: i for i, card in enumerate(order)}
        except (OSError, ImportError, RuntimeError, ValueError, KeyError) as error:
            _LOG.warning("Local consultation DPR preview unavailable (%s)", type(error).__name__)
            return evidence
        ranks = self._preview_order[question]
        sorted_cards = sorted(
            (evidence[i] for i in slots), key=lambda card: ranks.get(card.key, len(ranks))
        )
        for slot, card in zip(slots, sorted_cards, strict=True):
            evidence[slot] = card
        return evidence

    def product_cards(self, topic: str) -> list[Evidence]:
        """Read manufacturer-scoped evidence for an exact installation topic."""
        points = self._store.evidence_points(
            {"category": _CONSULTATION, "verification_status": _SOURCE_CHECKED, "topic": topic}
        )
        return [
            Evidence.from_payload(point.payload)
            for point in points
            if point.payload["metadata"].get("manufacturer_names")
        ]

    def search(self, query: str, *, topics: Sequence[str] = (), limit: int = 3) -> list[Evidence]:
        """Search reviewed customer-facing cards, optionally narrowing to any named topic."""
        if not query.strip() or limit <= 0:
            return []
        filters: dict[str, str | Sequence[str]] = {
            "category": _CONSULTATION,
            "verification_status": _SOURCE_CHECKED,
        }
        if topics:
            filters["topic"] = topics
        fetch_limit = max(limit * 4, 12) if self._reranker is not None else limit
        if self._embedder is None:
            points = self._store.evidence_points(filters)
            payloads = [
                hit.point.payload for hit in keyword_search(points, query, limit=fetch_limit)
            ]
        else:
            hits = self._store.search(
                query, self._embedder.embed_query(query), filters=filters, limit=fetch_limit
            )
            payloads = [hit.payload for hit in hits]
        if self._reranker is not None and len(payloads) > 1:
            payloads = self._reranker.rerank(
                query, payloads, limit=fetch_limit if self._local_preview else limit
            )
        evidence = [Evidence.from_payload(payload) for payload in payloads]
        if self._local_preview and len(evidence) > 1:
            question = query.removeprefix(f"{topics[0]} ") if len(topics) == 1 else query
            evidence = self.rank_consultation(question, evidence)
        return evidence[:limit]


@contextmanager
def open_retriever(
    index_path: Path = DEFAULT_INDEX,
    model_cache: Path = DEFAULT_MODEL_CACHE,
    *,
    encoder_python: Path | None = None,
) -> Iterator[ConsultationRetriever]:
    """Use the local model when available and the same Qdrant records as a keyword fallback."""
    if not index_path.is_dir():
        raise FileNotFoundError(
            f"가구 상담 색인이 없습니다. 먼저 index를 실행해 주세요: {index_path}"
        )
    with closing(QdrantClient(path=str(index_path))) as client, ExitStack() as resources:
        if not client.collection_exists(COLLECTION):
            raise FileNotFoundError(f"가구 상담 컬렉션이 없습니다: {COLLECTION}")
        store = QdrantStore(client, COLLECTION)
        store._check_collection()
        try:
            embedder, _ = resources.enter_context(open_encoder(model_cache, encoder_python))
        except (
            ImportError,
            FileNotFoundError,
        ):
            if encoder_python is not None:
                raise
            embedder = None
        yield ConsultationRetriever(
            store,
            embedder,
            local_preview=index_path == DEFAULT_INDEX
            and os.getenv("BUILDWISE_RAG_LOCAL_PREVIEW") == "1",
        )
