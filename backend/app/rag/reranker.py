"""Two-stage retrieval rerankers: ONNX Cross-Encoder and offline lexical-proximity fallback."""

import os
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, Protocol

from app.rag.embeddings import DEFAULT_CACHE

RERANKER_MODELS: dict[str, str] = {
    "bge-m3-int8": "BAAI/bge-reranker-v2-m3-int8",
    "bge-m3": "BAAI/bge-reranker-v2-m3",
    "jina-v2-multilingual": "jinaai/jina-reranker-v2-base-multilingual",
}
_MODEL_LOAD_ERRORS = (ImportError, OSError, RuntimeError, ValueError)

_ALNUM_CODE = re.compile(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*")
_KO_WORD = re.compile(r"[가-힣]{2,}")
_KO_STOPWORDS = frozenset(
    {
        "어떻게",
        "얼마나",
        "얼마예요",
        "얼마인가요",
        "무엇인가요",
        "알려주세요",
        "알려줘요",
        "알려줘",
        "보여주세요",
        "보여줘요",
        "궁금해요",
        "궁금합니다",
        "있나요",
        "있을까요",
        "되나요",
        "될까요",
        "할까요",
        "하나요",
        "인가요",
        "인지요",
        "어떤",
        "어느",
        "어디",
        "무슨",
        "제가",
        "저는",
        "지금",
        "같이",
        "함께",
        "사용",
        "경우",
        "가능",
        "가능한가요",
        "필요한가요",
        "관련",
        "대한",
        "기준",
        "정도",
        "추천",
        "해주세요",
        "부탁합니다",
    }
)


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip().casefold()


def _default_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, Mapping):
        parts = [
            str(item.get("target") or ""),
            str(item.get("source_title") or ""),
            str(item.get("section") or ""),
            str(item.get("chunk_text") or item.get("text") or ""),
        ]
        return "\n".join(part for part in parts if part.strip())
    raise TypeError("리랭커 후보 항목은 문자열 또는 dict 매핑이어야 합니다.")


class Reranker(Protocol):
    name: str

    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...

    def rerank(
        self,
        query: str,
        candidates: Sequence[Any],
        *,
        limit: int | None = None,
        text_fn: Callable[[Any], str] | None = None,
    ) -> list[Any]: ...


@dataclass(frozen=True)
class RerankedItem:
    item: Any
    score: float
    stage1_rank: int


class CrossEncoderReranker:
    """Multilingual ONNX Cross-Encoder reranker backed by FastEmbed TextCrossEncoder."""

    def __init__(
        self,
        model: str = "bge-m3-int8",
        *,
        cache_dir: Path | None = None,
        local_files_only: bool = True,
    ) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        resolved = RERANKER_MODELS.get(model, model)
        self.name = f"cross-encoder:{resolved}"
        self.model_name = resolved
        location = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE
        self._model = TextCrossEncoder(
            model_name=resolved,
            cache_dir=str(location),
            local_files_only=local_files_only,
            providers=["CPUExecutionProvider"],
            threads=4,
            lazy_load=True,
        )

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        return [float(value) for value in self._model.rerank(query, list(documents))]

    def rerank(
        self,
        query: str,
        candidates: Sequence[Any],
        *,
        limit: int | None = None,
        text_fn: Callable[[Any], str] | None = None,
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


class LexicalProximityReranker:
    """Fast, domain-neutral offline 2nd-stage reranker combining coverage, codes, and proximity."""

    name = "lexical-proximity"

    @staticmethod
    def _extract_terms(text: str) -> tuple[list[str], set[str], list[str]]:
        lowered = _norm(text)
        codes = [
            tok
            for tok in _ALNUM_CODE.findall(lowered)
            if len(tok) >= 2 and (any(c.isdigit() for c in tok) or len(tok) >= 3)
        ]
        ko_words = [
            word
            for word in _KO_WORD.findall(lowered)
            if word not in _KO_STOPWORDS and len(word) >= 2
        ]
        # Keep stemmed 2-char prefixes for Korean words >= 3 chars to tolerate particle variations.
        ko_stems = {word[:2] for word in ko_words if len(word) >= 3} | set(ko_words)
        ordered_tokens = re.findall(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*|[가-힣]{2,}", lowered)
        ordered_filtered = [tok for tok in ordered_tokens if tok not in _KO_STOPWORDS]
        return list(dict.fromkeys(codes)), ko_stems, ordered_filtered

    def _score_one(
        self,
        query_codes: list[str],
        query_ko: set[str],
        query_bigrams: list[tuple[str, str]],
        item: Any,
        stage1_rank: int,
        text_fn: Callable[[Any], str] | None,
    ) -> float:
        if isinstance(item, Mapping):
            body = _norm(str(item.get("chunk_text") or item.get("text") or ""))
            header = _norm(
                " ".join(
                    str(item.get(field) or "") for field in ("target", "source_title", "section")
                )
            )
            topics = _norm(" ".join(str(t) for t in (item.get("topics") or ())))
            full = f"{header} {topics} {body}".strip()
        else:
            full = _norm((text_fn or _default_text)(item))
            body = full
            header = ""

        # Stage-1 retrieval prior preserves strong BM25 / hybrid rank ordering.
        score = 1.6 / (4.0 + stage1_rank)

        if query_codes:
            exact_hits = sum(
                1
                for code in query_codes
                if re.search(
                    r"(?<![a-z0-9])" + re.escape(code) + r"(?![a-z0-9])",
                    full,
                )
            )
            header_hits = sum(
                1
                for code in query_codes
                if header
                and re.search(
                    r"(?<![a-z0-9])" + re.escape(code) + r"(?![a-z0-9])",
                    header,
                )
            )
            score += 0.45 * (exact_hits / len(query_codes))
            score += 0.15 * (header_hits / len(query_codes))

        if query_ko:
            ko_hits = sum(1 for term in query_ko if term in full)
            header_ko = sum(1 for term in query_ko if header and term in header)
            score += 0.35 * (ko_hits / len(query_ko))
            score += 0.10 * (header_ko / len(query_ko))

        if query_bigrams:
            phrase_hits = sum(
                1
                for left, right in query_bigrams
                if f"{left} {right}" in full or f"{left}{right}" in full
            )
            score += 0.18 * (phrase_hits / len(query_bigrams))

        # Slight preference for richer explanatory passages over ultra-terse fragments when tied.
        if len(body) >= 60:
            score += 0.03
        return score

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        codes, ko_terms, ordered = self._extract_terms(query)
        bigrams = list(pairwise(ordered))
        return [
            self._score_one(codes, ko_terms, bigrams, doc, rank, None)
            for rank, doc in enumerate(documents, start=1)
        ]

    def rerank(
        self,
        query: str,
        candidates: Sequence[Any],
        *,
        limit: int | None = None,
        text_fn: Callable[[Any], str] | None = None,
    ) -> list[Any]:
        if not candidates:
            return []
        codes, ko_terms, ordered = self._extract_terms(query)
        bigrams = list(pairwise(ordered))
        scored = [
            RerankedItem(
                item=item,
                score=self._score_one(codes, ko_terms, bigrams, item, rank, text_fn),
                stage1_rank=rank,
            )
            for rank, item in enumerate(candidates, start=1)
        ]
        scored.sort(key=lambda row: (-row.score, row.stage1_rank))
        ordered_items = [row.item for row in scored]
        return ordered_items if limit is None else ordered_items[: max(0, limit)]


def create_reranker(
    mode: str | None = None,
    *,
    model: str = "bge-m3-int8",
    cache_dir: Path | None = None,
    local_files_only: bool = True,
) -> Reranker | None:
    """Create a 2nd-stage reranker according to explicit mode or BUILDWISE_RERANKER."""
    resolved = (mode or os.getenv("BUILDWISE_RERANKER", "lexical")).strip().casefold()
    if resolved in {"off", "none", "disabled"}:
        return None
    if resolved == "lexical":
        return LexicalProximityReranker()
    if resolved == "cross-encoder":
        return CrossEncoderReranker(
            model=model, cache_dir=cache_dir, local_files_only=local_files_only
        )
    if resolved == "auto":
        try:
            return CrossEncoderReranker(
                model=model, cache_dir=cache_dir, local_files_only=local_files_only
            )
        except _MODEL_LOAD_ERRORS:
            return LexicalProximityReranker()
    raise ValueError(
        f"지원하지 않는 리랭커 모드입니다: {resolved} (가능: off, lexical, cross-encoder, auto)"
    )
