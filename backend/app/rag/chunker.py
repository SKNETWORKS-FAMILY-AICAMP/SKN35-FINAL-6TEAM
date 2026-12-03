"""Structure-aware text chunking with section headings, token budgets, and overlap."""

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_WORD = re.compile(r"[A-Za-z0-9]+(?:[._+-][A-Za-z0-9]+)*|[가-힣]+|[^\s\w]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。？！])\s+|\n+")


@dataclass(frozen=True)
class ChunkConfig:
    """Chunking limits tuned by default for 128-token multilingual encoders."""

    max_tokens: int = 110
    overlap_tokens: int = 20
    min_chunk_chars: int = 12
    prepend_heading: bool = True

    def __post_init__(self) -> None:
        if self.max_tokens < 16:
            raise ValueError("max_tokens는 16 이상이어야 합니다.")
        if not 0 <= self.overlap_tokens < self.max_tokens:
            raise ValueError("overlap_tokens는 0 이상 max_tokens 미만이어야 합니다.")
        if self.min_chunk_chars < 1:
            raise ValueError("min_chunk_chars는 1 이상이어야 합니다.")


@dataclass(frozen=True)
class TextChunk:
    index: int
    section: str
    text: str
    token_estimate: int
    content_hash: str


def estimate_tokens(text: str) -> int:
    """Conservative subword estimate for mixed Korean/English technical prose."""
    if not text or not text.strip():
        return 0
    total = 2.0  # special tokens ([CLS]/[SEP]) headroom
    for token in _WORD.findall(text):
        first = token[0]
        if "가" <= first <= "힣":
            # Multilingual SentencePiece typically splits Korean around ~0.8-1.0 tokens/char.
            total += max(1.0, len(token) * 0.9)
        elif token.isascii() and token.isalnum():
            total += max(1.0, len(token) / 4.0)
        else:
            total += max(1.0, len(token) / 2.5)
    return round(total)


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split_markdown_sections(text: str) -> list[tuple[str, str]]:
    """Split text into (heading_breadcrumb, body) blocks preserving Markdown hierarchy."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    stack: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        if body:
            heading = " > ".join(label for _, label in stack)
            sections.append((heading, body))
        buffer.clear()

    for line in lines:
        match = _HEADING.match(line.strip())
        if match:
            flush()
            level = len(match.group(1))
            label = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, label))
        else:
            buffer.append(line)
    flush()
    return sections


def _split_units(body: str, budget: int, overlap: int, count: Callable[[str], int]) -> list[str]:
    """Break a section body into paragraphs, sentences, or word windows within budget."""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", body) if part.strip()]
    units: list[str] = []
    # Leave room for overlap when splitting a single oversized sentence into word windows.
    word_budget = max(4, budget - overlap)
    for paragraph in paragraphs:
        normalized = re.sub(r"[ \t]+", " ", paragraph).strip()
        if count(normalized) <= budget:
            units.append(normalized)
            continue
        sentences = [part.strip() for part in _SENTENCE_SPLIT.split(normalized) if part.strip()]
        for sentence in sentences:
            if count(sentence) <= budget:
                units.append(sentence)
                continue
            words = sentence.split()
            if not words:
                continue
            window: list[str] = []
            for word in words:
                candidate = " ".join([*window, word]) if window else word
                if window and count(candidate) > word_budget:
                    units.append(" ".join(window))
                    window = [word]
                elif not window and count(word) > word_budget:
                    # Hard-split extraordinarily long single tokens (e.g. URLs/tables).
                    step = max(8, word_budget)
                    for start in range(0, len(word), step):
                        units.append(word[start : start + step])
                else:
                    window.append(word)
            if window:
                units.append(" ".join(window))
    return units


def _overlap_tail(units: list[str], overlap_budget: int, count: Callable[[str], int]) -> list[str]:
    if overlap_budget <= 0 or not units:
        return []
    kept: list[str] = []
    for unit in reversed(units):
        candidate = " ".join([unit, *kept]) if kept else unit
        if kept and count(candidate) > overlap_budget:
            break
        if not kept and count(unit) > overlap_budget:
            # Take trailing words of the last unit if it alone exceeds overlap budget.
            words = unit.split()
            tail: list[str] = []
            for word in reversed(words):
                trial = " ".join([word, *tail]) if tail else word
                if tail and count(trial) > overlap_budget:
                    break
                tail.insert(0, word)
            return [" ".join(tail)] if tail else []
        kept.insert(0, unit)
    return kept


def chunk_document(
    text: str,
    *,
    title: str = "",
    config: ChunkConfig | None = None,
    token_counter: Callable[[str], int] | None = None,
) -> list[TextChunk]:
    """Split a document into overlapping chunks while preserving section context."""
    cleaned = text.strip()
    if not cleaned:
        return []
    cfg = config or ChunkConfig()
    count = token_counter or estimate_tokens
    sections = _split_markdown_sections(cleaned) or [("", cleaned)]
    results: list[TextChunk] = []

    for section, body in sections:
        header = section or title.strip()
        prefix = f"[{header}]\n" if cfg.prepend_heading and header else ""
        prefix_tokens = count(prefix) if prefix else 0
        body_budget = max(12, cfg.max_tokens - prefix_tokens)
        effective_overlap = min(cfg.overlap_tokens, max(0, body_budget // 2))
        units = _split_units(body, body_budget, effective_overlap, count)
        if not units:
            continue

        current: list[str] = []
        for unit in units:
            joined = " ".join([*current, unit]) if current else unit
            if current and count(f"{prefix}{joined}") > cfg.max_tokens:
                chunk_text = f"{prefix}{' '.join(current)}".strip()
                if len(chunk_text) >= cfg.min_chunk_chars or not results:
                    results.append(
                        TextChunk(
                            index=len(results),
                            section=section,
                            text=chunk_text,
                            token_estimate=count(chunk_text),
                            content_hash=content_sha256(chunk_text),
                        )
                    )
                overlap = _overlap_tail(current, effective_overlap, count)
                # Avoid stalling if overlap + unit immediately exceeds budget.
                if overlap and count(f"{prefix}{' '.join([*overlap, unit])}") <= cfg.max_tokens:
                    current = [*overlap, unit]
                else:
                    current = [unit]
            else:
                current.append(unit)

        if current:
            chunk_text = f"{prefix}{' '.join(current)}".strip()
            if len(chunk_text) >= cfg.min_chunk_chars or not results:
                results.append(
                    TextChunk(
                        index=len(results),
                        section=section,
                        text=chunk_text,
                        token_estimate=count(chunk_text),
                        content_hash=content_sha256(chunk_text),
                    )
                )
    return results
