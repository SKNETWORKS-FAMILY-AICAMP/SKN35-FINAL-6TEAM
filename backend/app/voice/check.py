"""받아쓴 글 한 턴의 확인: 정규화 → 상품 연결 → (필요할 때만) LLM 교정 → 보낼 글 또는 확인 질문.

LLM 교정 방식
- off: 부르지 않습니다.
- gated: 규칙으로 풀지 못한 언급(확인이 필요한 것)이 있을 때만 부릅니다.
- always: 매번 먼저 부르고 그 결과를 정규화합니다.
교정 결과는 숫자를 바꾸지 못합니다(correction.acceptable). 그래서 번호 오인식은 LLM 이 아니라 확인 질문으로 막습니다.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.voice.linking import Family, Linked, Span, link
from app.voice.normalize import Normalized, normalize
from app.voice.profile import VoiceProfile

CorrectionMode = Literal["off", "gated", "always"]
LlmUse = Literal["off", "skipped", "used", "unchanged"]


@dataclass(frozen=True)
class Option:
    label: str
    text: str


@dataclass(frozen=True)
class Confirm:
    heard: str
    question: str
    options: list[Option]


@dataclass
class CheckResult:
    original: str
    normalized: str
    text: str
    linked: list[Linked]
    confirm: Confirm | None
    corrected: str | None = None
    llm: LlmUse = "off"
    catalog: str = "ok"
    version: str = ""
    timings_ms: dict[str, float] = field(default_factory=dict)


def _render(text: str, linked: list[Linked], override: tuple[int, str] | None = None) -> str:
    """연결한 언급은 카탈로그 표기로, 고른 후보는 그 표기로 바꾼 글."""
    pieces: list[str] = []
    cursor = 0
    for index, item in sorted(enumerate(linked), key=lambda pair: pair[1].span.start):
        span = item.span
        if span.start < cursor:
            continue
        if override and override[0] == index:
            replacement = override[1]
        elif item.status == "linked":
            replacement = item.families[0].display
            if _same(span.surface, replacement):
                continue
        else:
            continue
        pieces += [text[cursor : span.start], replacement]
        cursor = span.end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _same(a: str, b: str) -> bool:
    def squash(value: str) -> str:
        return "".join(value.split()).replace("-", "").upper()

    return squash(a) == squash(b)


def _question(span: Span, candidates: list[Family]) -> str:
    names = [c.display for c in candidates]
    if span.incomplete or not names:
        return "모델 번호를 정확히 듣지 못했어요. 한 번 더 말씀해 주시거나 글로 적어 주세요."
    if span.fuzzy_to or len(names) == 1:
        return f"{names[0]} 말씀이신가요?"
    return f"말씀하신 {span.surface} 제품은 찾지 못했어요. {', '.join(names)} 중에 어느 쪽인가요?"


def _confirm(text: str, linked: list[Linked]) -> Confirm | None:
    for index, item in enumerate(linked):
        if item.status != "confirm":
            continue
        options = [
            Option(c.display, _render(text, linked, (index, c.display))) for c in item.candidates
        ]
        return Confirm(item.span.surface, _question(item.span, item.candidates), options)
    return None


def _fuzzy_spans(normalized: Normalized) -> list[Span]:
    return [
        Span(hit.start, hit.end, hit.heard, None, "", "", fuzzy_to=hit.canonical)
        for hit in normalized.fuzzy
    ]


def _resolve(text: str, profile: VoiceProfile, index, lex) -> tuple[Normalized, list[Linked]]:
    normalized = normalize(text, lex)
    spans = profile.extract(normalized.text)
    taken = [(s.start, s.end) for s in spans]
    for span in _fuzzy_spans(normalized):
        if all(span.end <= s or span.start >= e for s, e in taken):
            spans.append(span)
    spans.sort(key=lambda s: s.start)
    return normalized, link(spans, index)


def check_transcript(
    text: str,
    profile: VoiceProfile,
    company_id: int,
    *,
    correct: Callable[[str], str | None] | None = None,
    mode: CorrectionMode = "gated",
) -> CheckResult:
    started = time.perf_counter()
    timings: dict[str, float] = {}

    def lap(name: str, since: float) -> float:
        now = time.perf_counter()
        timings[name] = round((now - since) * 1000, 2)
        return now

    original = " ".join(text.split())
    index = profile.catalog(company_id)
    lex = profile.lexicon(index)
    mark = lap("catalog", started)

    corrected: str | None = None
    llm: LlmUse = "off" if correct is None or mode == "off" else "skipped"
    base = original
    if correct is not None and mode == "always":
        corrected = correct(original)
        mark = lap("llm", mark)
        llm = "used" if corrected and corrected != original else "unchanged"
        base = corrected or original

    normalized, linked = _resolve(base, profile, index, lex)
    mark = lap("resolve", mark)

    if correct is not None and mode == "gated" and any(i.status == "confirm" for i in linked):
        corrected = correct(original)
        mark = lap("llm", mark)
        if corrected and corrected != original:
            llm = "used"
            retry_norm, retry_linked = _resolve(corrected, profile, index, lex)
            if sum(i.status == "confirm" for i in retry_linked) < sum(
                i.status == "confirm" for i in linked
            ):
                normalized, linked = retry_norm, retry_linked
        else:
            llm = "unchanged"
        mark = lap("resolve_after_llm", mark)

    confirm = _confirm(normalized.text, linked)
    final = _render(normalized.text, linked)
    timings["total"] = round((time.perf_counter() - started) * 1000, 2)
    return CheckResult(
        original=original,
        normalized=normalized.text,
        text=final,
        linked=linked,
        confirm=confirm,
        corrected=corrected,
        llm=llm,
        catalog=index.status,
        version=lex.version,
        timings_ms=timings,
    )
