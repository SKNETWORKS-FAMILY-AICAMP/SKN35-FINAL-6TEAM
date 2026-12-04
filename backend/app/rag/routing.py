"""Route indexed consultations using exact identifiers and hybrid passage retrieval."""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import cached_property

from app.rag.points import Point
from app.rag.qdrant_store import QdrantStore
from app.rag.search import _normalize, search

_CODE = re.compile(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*")
# Only neutral lookup wording can suppress semantic retrieval. Any remaining intent
# (including a symptom, comparison, exclusion or generation) uses hybrid search.
_LOOKUP = re.compile(
    r"(?:(?:의|을|를|에\s*대한|모델명?|품번|제품|부품|검증|목록|자료|문서|정보|"
    r"조회|검색|확인|(?:보여|해|알려)\s*(?:줘요?|주세요)|"
    r"부탁(?:합니다|해요)?|주세요)|[\s?!.:,‘’“”`'\"])*"
)


def _literal(value: str) -> re.Pattern:
    # Keep code punctuation inside identifiers but allow Korean particles or a final period.
    return re.compile(
        r"(?<![a-z0-9])(?<![a-z0-9][._+\-])" + re.escape(value) + r"(?![a-z0-9]|[._+\-][a-z0-9])"
    )


def _alias_order(value: str) -> tuple[int, str]:
    return -len(value), value


class IdentifierIndex:
    """Reuse normalized fields and alias ordering for a fixed set of eligible points."""

    def __init__(self, points: Iterable[Point]):
        self._points = tuple(points)

    @cached_property
    def _aliases(self):
        aliases = set()
        for point in self._points:
            meta = point.payload["metadata"]
            aliases.update(meta.get("part_numbers", []))
            aliases.update([meta.get("model", ""), point.payload["target"]])
        candidates = {_normalize(alias) for alias in aliases if alias}
        for alias in tuple(candidates):
            candidates.update(
                token
                for token in _CODE.findall(alias)
                if len(token) >= 4 and token[0].isalpha() and any(c.isdigit() for c in token)
            )
        # Catalog model names may contain spaces. Keep the longest matching name intact.
        return dict.fromkeys(sorted(candidates, key=_alias_order)).keys()

    @cached_property
    def _documents(self):
        documents = []
        for point in self._points:
            payload = point.payload
            meta = payload["metadata"]
            fields = (
                payload["chunk_text"],
                payload["source_title"],
                payload["target"],
                meta.get("model", ""),
                *meta.get("part_numbers", []),
            )
            documents.append((point, tuple(map(_normalize, fields))))
        return documents

    def _identifiers(self, query: str) -> tuple[list[str], bool]:
        # Keep unfamiliar part numbers so a typo does not retrieve a nearby SKU.
        unknown = {
            token
            for token in _CODE.findall(query)
            if (len(token) >= 6 or (token[0].isalpha() and len(token) >= 3))
            and any(c.isalpha() for c in token)
            and any(c.isdigit() for c in token)
        } - self._aliases
        candidates = (
            sorted((*self._aliases, *unknown), key=_alias_order) if unknown else self._aliases
        )
        remainder = query
        identifiers = []
        for candidate in candidates:
            if candidate in remainder:
                remainder, count = _literal(candidate).subn(" ", remainder)
                if count:
                    identifiers.append(candidate)
        return identifiers, bool(identifiers and _LOOKUP.fullmatch(remainder))

    def find(self, query: str, *, limit: int) -> tuple[list[str], bool, list[dict]]:
        """Match exact product identifiers in the snapshot's documents or metadata."""
        identifiers, lookup = self._identifiers(_normalize(query))
        if not identifiers:
            return identifiers, lookup, []

        patterns = [(value, _literal(value)) for value in identifiers]
        eligible = [
            point
            for point, fields in self._documents
            if all(
                any(value in field and pattern.search(field) for field in fields)
                for value, pattern in patterns
            )
        ]
        # Some identifiers appear only in structured metadata. Retain those after BM25 hits.
        ranked = search(eligible, query, limit=limit)
        seen = {hit.point.id for hit in ranked}
        ordered = [hit.point for hit in ranked] + sorted(
            (point for point in eligible if point.id not in seen),
            key=lambda point: point.payload["chunk_key"],
        )
        return identifiers, lookup, [point.payload for point in ordered[:limit]]


def identifier_evidence(
    query: str, points: list[Point], *, limit: int
) -> tuple[list[str], bool, list[dict]]:
    """Match literal product identifiers in the supplied eligible documents or their metadata."""
    return IdentifierIndex(points).find(query, limit=limit)


def routed_search(
    store: QdrantStore,
    query: str,
    embed_query: Callable[[str], Iterable[float]],
    *,
    filters: Mapping[str, str | Sequence[str]] | None = None,
    limit: int = 5,
) -> dict:
    """Keep product-specific evidence distinct from the general guidance in hybrid hits."""
    if not _normalize(query) or limit < 0:
        raise ValueError("검색어를 입력하고 결과 수를 0 이상으로 지정하세요.")
    identifiers, lookup, exact = identifier_evidence(
        query, store.evidence_points(filters), limit=limit
    )
    if lookup:
        return {"mode": "exact", "identifiers": identifiers, "results": exact}
    hits = store.search(query, embed_query(query), filters=filters, limit=limit) if limit else []
    return {
        "mode": "hybrid",
        "identifiers": identifiers,
        "identifier_evidence": exact,
        "results": [dict(hit.payload, score=hit.score) for hit in hits],
    }
