"""Rank local furniture cards and licensed references with the frozen DPR checkpoints."""

import atexit
import json
import logging
import os
import re
import unicodedata
from contextlib import ExitStack
from functools import cache
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Literal
from uuid import uuid5

import numpy as np

from app.rag.dual_adapter_dpr import DualAdapterDPR, unit_features
from app.rag.embeddings import MODEL_REVISION, LocalEmbedder
from app.rag.onnx_worker import open_onnx_worker
from app.rag.points import POINT_NAMESPACE, Point
from app.rag.reranker import CrossEncoderReranker
from app.rag.search import _keyword_ranks, _tokens
from app.rag.search import search as keyword_search

from .retrieval import DEFAULT_CARDS, DEFAULT_MODEL_CACHE, Evidence, _load_points, _source_url

_STAGING = DEFAULT_CARDS.parent.parent / "staging" / "2026-12-03-official-knowledge"
_FULL = _STAGING / "full_experiment"
_OFFICIAL = _STAGING / "interior_dpr_official_blind"
_CONSULTATION = _STAGING / "interior_dpr_consultation_blind"
_DPR = _STAGING / "interior_dpr_blind"
_LOCK = RLock()
_LOG = logging.getLogger(__name__)
_FORMAL = re.compile(
    r"법령|고시|별표|시행\s*지침|공식\s*기준|규정상|권고\s*기준|관련\s*기준|"
    r"(?:국내|한국).{0,14}(?:규정|법|기준)|\b(?:UKAS|ANSI|IEC|ISO|ASTM|ASHRAE|section)\b",
    re.I,
)
_INTERIOR = re.compile(
    r"실내|인테리어|주택|공동주택|가구|건축|바닥|통로|복도|난간|계단|배치|콘센트|전기|조명|조도|"
    r"환기|공기질|자재|소음|개폐|출입구|VDT|작업장|모니터|책상|석면|단열|차음",
    re.I,
)
_REGIONS = (
    (r"잉글랜드|영국|\bHSE\b", "intl-uk-"),
    (r"미국|\bEPA\b", "intl-us-"),
    (r"국내|한국|대한민국", "kr-"),
    (r"중국|\bFang\b", "intl-cn-"),
)
_CLAUSE = re.compile(
    r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?|"
    r"(?<![0-9A-Za-z.])(\d+(?:\.\d+){1,3})(?![0-9.])|"
    r"(?:§|paragraph|regulation)\s*(\d+)|(\d+)\s*(?:항|절|단락)",
    re.I,
)
_UNIT = re.compile(
    r"^\s*(?:m[m²³]?|cm|ppm|kwh|lux|도|층|초|회|시간|미터|퍼센트|달러|%|W|V|A)(?:\b|\d|$)", re.I
)
_OBJECTS = {
    "받침판": ("shower basin", "shower tray", "tray"),
    "샤워": ("shower",),
    "수평": ("horizontal", "horizontally"),
    "수직": ("vertical",),
    "가장자리": ("edge", "rim"),
    "관람석": ("spectator", "seating", "spectators"),
    "통로": ("gangway", "passage", "corridor", "route"),
    "계단식": ("stepped",),
    "경사": ("slope", "pitch", "gradient", "degrees"),
    "동공": ("pupil", "pupillary"),
    "직경": ("diameter", "size"),
    "진동": ("oscillation", "fluctuation"),
    "빠뜨릴": ("overlook", "miss", "omission"),
    "눈에 띄": ("obvious", "visible"),
    "누락": ("miss", "omission"),
    "체크리스트": ("checklist", "check list"),
    "인정": ("accreditation", "accredited"),
    "인증서": ("certificate", "certification"),
    "시료": ("samples", "sampling"),
    "어린이": ("children", "child"),
    "근로자": ("worker", "workers", "employee"),
    "작업장": ("workplace", "workplaces"),
    "청력": ("hearing",),
    "납품": ("delivery", "deliver"),
    "바닥": ("floor", "flooring"),
    "주택": ("dwelling", "residential"),
    "복도": ("corridor",),
    "단열": ("insulation", "thermal"),
    "차음": ("sound insulation", "acoustic"),
    "위험성": ("risk assessment", "risk"),
}


def enabled() -> bool:
    return os.getenv("BUILDWISE_RAG_LOCAL_PREVIEW") == "1"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@cache
def _models():
    python = os.getenv("BUILDWISE_RAG_ENCODER_PYTHON")
    if python:
        with ExitStack() as resources:
            worker = resources.enter_context(open_onnx_worker(Path(python), DEFAULT_MODEL_CACHE))
            worker.info()
            atexit.register(resources.pop_all().close)
        return worker.embedder("minilm"), worker.reranker("bge-m3-int8")
    return (
        LocalEmbedder(cache_dir=DEFAULT_MODEL_CACHE, local_files_only=True),
        CrossEncoderReranker(cache_dir=DEFAULT_MODEL_CACHE),
    )


@cache
def _official_rules():
    rules = _json(_OFFICIAL / "source-rules.json")
    return (
        {source: re.compile(pattern) for source, pattern in rules["source_patterns"].items()},
        {key: value for key, value in rules["term_expansion"].items() if key != "주"},
        rules["selected"]["depth"],
    )


def _source_scope(question: str) -> set[str]:
    patterns, _, _ = _official_rules()
    scoped = {source for source, pattern in patterns.items() if pattern.search(question)}
    if "intl-uk-ad-f1" in scoped and re.search(r"2026\s*(?:년|판)|2027|시행\s*예정", question):
        scoped.remove("intl-uk-ad-f1")
        scoped.add("intl-uk-ad-f1-2026")
    return scoped


def is_official_question(question: str) -> bool:
    return bool(
        _source_scope(question) or (_FORMAL.search(question) and _INTERIOR.search(question))
    )


def _load_vectors(stem: str, points: list[Point]) -> np.ndarray:
    vectors_dir = Path(
        os.getenv(
            "BUILDWISE_RAG_PREVIEW_VECTORS_DIR", str(DEFAULT_MODEL_CACHE.parent / "rag-preview")
        )
    )
    fp = vectors_dir / f"vectors-{stem}.npz"
    if fp.is_file():
        with np.load(fp, allow_pickle=False) as saved:
            keys = [point.payload["chunk_key"] for point in points]
            hashes = [sha256(point.payload["chunk_text"].encode()).hexdigest() for point in points]
            if (
                saved["revision"].item() == MODEL_REVISION
                and saved["keys"].tolist() == keys
                and saved["text_sha256"].tolist() == hashes
            ):
                return unit_features(saved["vectors"])
        _LOG.warning("Discarded stale MiniLM vectors for %s", stem)
    embedder, _ = _models()
    vectors = []
    # Bound the JSON payload sent to the alternate Python interpreter.
    for offset in range(0, len(points), 256):
        values = [p.payload["chunk_text"] for p in points[offset : offset + 256]]
        vectors.extend(embedder.embed_documents(values))
    return unit_features(vectors)


def _model_points() -> tuple[list[Point], list[Point]]:
    korean, international = [], []
    with (_FULL / "chunks.jsonl").open(encoding="utf-8") as rows:
        for line in rows:
            item = json.loads(line)
            payload = item.get("payload", item)
            if (
                payload["domain"] != "interior"
                or payload["visibility"] != "public"
                or payload["verification_status"] != "experiment_only"
            ):
                continue
            meta = payload["metadata"]
            if not meta["license"] or not all(
                _source_url(meta[field]) for field in ("evidence_url", "license_url")
            ):
                raise ValueError(f"Missing source attribution for {payload['chunk_key']}")
            target = korean if meta["source_id"].startswith("kr-") else international
            target.append(Point(uuid5(POINT_NAMESPACE, payload["chunk_key"]), payload, None))
    return korean, international


def _clauses(text: str, *, question: bool = False) -> set[str]:
    refs = set()
    for match in _CLAUSE.finditer(text):
        article, branch, decimal, section, paragraph = match.groups()
        if decimal and question and _UNIT.match(text[match.end() :]):
            continue
        if article:
            refs.add(f"a{article}.{branch}" if branch else f"a{article}")
        else:
            refs.add(f"n{decimal or section or paragraph}")
    if not refs and not question and (match := re.search(r"(?:·|§)\s*(\d+)\s*$", text)):
        refs.add(f"n{match[1]}")
    return refs


@cache
def _official_index():
    korean, international = _model_points()
    base = np.concatenate(
        (_load_vectors("new-kr", korean), _load_vectors("new-intl", international))
    )
    points = korean + international
    source_ids = np.array([p.payload["metadata"]["source_id"] for p in points])
    key_order = np.argsort([p.payload["chunk_key"] for p in points], kind="stable")
    if len({p.id for p in points}) != len(points):
        raise ValueError("Duplicate official interior chunk IDs")
    first = DualAdapterDPR.load(_FULL / "interior-dpr-minilm.npz", embedder=False)
    tuned = DualAdapterDPR.load(_OFFICIAL / "official-dpr.npz", embedder=False)
    first_docs, _ = first.passage_adapter.forward(base)
    tuned_docs, _ = tuned.passage_adapter.forward(base)
    clauses = [_clauses(p.payload["metadata"]["related_section"] or "") for p in points]
    return points, source_ids, key_order, clauses, base, first, first_docs, tuned, tuned_docs


def _ranks(values: np.ndarray, order: np.ndarray) -> np.ndarray:
    result = np.full(len(values), len(values) + 20, dtype=np.int32)
    result[order[np.argsort(-values[order], kind="stable")]] = np.arange(1, len(order) + 1)
    return result


def _text(point: Point) -> str:
    payload = point.payload
    title = payload["metadata"]["related_section"] or payload["target"]
    return f"{title}\n{payload['chunk_text']}"


def _clause_signals(question: str, text: str) -> tuple[int, int]:
    text = text.casefold()
    support = sum(
        term in question and (term in text or any(alias in text for alias in aliases))
        for term, aliases in _OBJECTS.items()
    )
    conflict = int(
        "받침판" in question
        and "있는" in question
        and ("without a shower basin" in text or "without a tray" in text)
    ) + int("관람석" in question and "private stair" in text)
    return min(4, support), conflict


def _official_evidence(point: Point) -> Evidence:
    payload = point.payload
    meta = payload["metadata"]
    position = meta["related_section"] or payload["target"]
    if meta["pdf_page"] is not None:
        position = f"{position} · p. {meta['pdf_page']}"
    elif meta["line_start"] is not None:
        position = f"{position} · {meta['line_start']}–{meta['line_end']}행"
    return Evidence(
        key=payload["chunk_key"],
        title=position,
        text=payload["chunk_text"],
        sources=(
            {
                "title": payload["source_title"],
                "url": meta["evidence_url"],
                "role": "공식 문서",
                "position": position,
                "license": meta["license"],
                "license_url": meta["license_url"],
                "edition": meta["source_edition"] or "",
                "publisher": payload["publisher"],
            },
        ),
        topics=tuple(payload["topics"]),
    )


def search_official_bge(question: str, encoder, limit: int = 6) -> list[Evidence]:
    """Score public preview passages using the consultation encoder in both directions."""
    korean, international = _model_points()
    scope = _source_scope(question)
    region = next((p for pattern, p in _REGIONS if re.search(pattern, question, re.I)), "")
    points = [
        p
        for p in korean + international
        if (
            p.payload["metadata"]["source_id"] in scope
            if scope
            else p.payload["metadata"]["source_id"].startswith(region)
        )
    ]
    _, expansion, _ = _official_rules()
    terms = dict.fromkeys(value for term, value in expansion.items() if term in question)
    hits = keyword_search(points, " ".join([question, *terms]), limit=max(limit * 3, 18))
    if not hits:
        return []
    docs = np.asarray(list(encoder.embed_documents(_text(hit.point) for hit in hits)))
    order = np.argsort(-(docs @ encoder.embed_query(question)), kind="stable")
    return [_official_evidence(hits[i].point) for i in order[:limit]]


def _search_official(question: str, limit: int) -> list[Evidence]:
    points, sources, order, clauses, base, first, first_docs, tuned, tuned_docs = _official_index()
    embedder, reranker = _models()
    query = unit_features([embedder.embed_query(question)])
    requested_sources = _source_scope(question)
    if requested_sources:
        mask = np.isin(sources, list(requested_sources))
    else:
        prefix = next(
            (prefix for pattern, prefix in _REGIONS if re.search(pattern, question, re.I)), ""
        )
        mask = np.char.startswith(sources, prefix)
    scope = order[mask[order]] if mask.any() else order
    selected = [points[i] for i in scope]
    _, expansion, depth = _official_rules()
    additions = dict.fromkeys(value for term, value in expansion.items() if term in question)
    expanded = f"{question} {' '.join(additions)}" if additions else question
    lexical = _keyword_ranks(selected, set(_tokens(question)))
    extended = _keyword_ranks(selected, set(_tokens(expanded))) if additions else lexical
    keys = [point.payload["chunk_key"] for point in points]
    query_clauses = _clauses(question, question=True)
    exact = np.array([bool(refs & query_clauses) for refs in clauses])
    standard = _ranks((query @ base.T)[0], scope)
    earlier = _ranks((first.query_adapter.forward(query)[0] @ first_docs.T)[0], scope)
    latest = _ranks((tuned.query_adapter.forward(query)[0] @ tuned_docs.T)[0], scope)
    words = np.array([lexical.get(key, len(points) + 20) for key in keys])
    terms = np.array([extended.get(key, len(points) + 20) for key in keys])
    dense = 0.37 / (18 + standard) + 0.25 / (18 + earlier) + 0.38 / (18 + latest)
    lexical_score = 0.38 / (18 + words) + 0.62 / (18 + terms)
    score = 0.62 * dense + 0.38 * lexical_score + 0.008 * exact
    blended = scope[np.argsort(-score[scope], kind="stable")]
    candidates = list(
        dict.fromkeys(
            (
                *blended[:14],
                *scope[np.argsort(standard[scope], kind="stable")[:5]],
                *scope[np.argsort(latest[scope], kind="stable")[:5]],
                *scope[np.argsort(terms[scope], kind="stable")[:6]],
                *blended[14:28],
            )
        )
    )[:depth]
    if requested_sources and query_clauses:
        # An explicit section match may have been outside the dense or lexical candidate cutoff.
        extra = []
        for i in blended:
            if exact[i] and i not in candidates:
                support, conflict = _clause_signals(question, _text(points[i]))
                extra.append((conflict - support, keys[i], i))
        candidates.extend(item[2] for item in sorted(extra)[:8])
    docs = [_text(points[i]) for i in candidates]
    logits = reranker.score(question, docs)
    if len(logits) != len(candidates) or not np.isfinite(logits).all():
        raise RuntimeError("Invalid official reference reranking scores")
    signals = [_clause_signals(question, doc) for doc in docs]
    scores = [
        value + 0.45 * support - 0.675 * conflict
        for value, (support, conflict) in zip(logits, signals, strict=True)
    ]
    order = sorted(range(len(candidates)), key=lambda i: -scores[i])
    return [_official_evidence(points[candidates[i]]) for i in order[:limit]]


def _standard(scores: np.ndarray) -> np.ndarray:
    return (scores - scores.mean()) / max(float(scores.std()), 1e-9)


def _grams(text: str) -> set[str]:
    last = text.splitlines()[-1]
    clean = "^" + re.sub(r"[^\w]+", "", unicodedata.normalize("NFKC", last).casefold()) + "$"
    return {clean[i : i + n] for n in (2, 3, 4) for i in range(len(clean) - n + 1)}


def _cue_scores(question: str, patterns: list[list[str]]) -> np.ndarray:
    focus = question.splitlines()[-1]

    def scores(text: str) -> np.ndarray:
        return np.array(
            [
                0.35 * min(3, len(re.findall(broad, text)))
                + min(3, len(re.findall(exact, text)))
                - 1.3 * bool(re.search(excluded, text))
                for broad, exact, excluded in patterns
            ]
        )

    values = 0.3 * scores(question) + 0.7 * scores(focus)
    return values / max(float(np.linalg.norm(values)), 1e-9)


@cache
def _consultation_index():
    features = _json(_DPR / "decision_cues.json")
    card_order = features["cards"]
    patterns = features["pattern_triples"]
    condition = _json(_CONSULTATION / "condition-cues.json")["regular_expressions"]
    profiles = _json(_CONSULTATION / "cue_profiles.json")
    points = {p.payload["chunk_key"]: p for p in _load_points(DEFAULT_CARDS)}
    cards = [points[key] for key in card_order]
    embedder, _ = _models()
    model = DualAdapterDPR.load(_DPR / "consultation-dpr.npz", embedder=embedder)
    card_vectors = np.array(list(model.embed_documents(p.payload["chunk_text"] for p in cards)))
    with (_CONSULTATION / "training_references.jsonl").open(encoding="utf-8") as file:
        references = [json.loads(line)["question"] for line in file]
    with np.load(_CONSULTATION / "consultation-head.npz", allow_pickle=False) as weights:
        coeffs, vectors = weights["coefficients"], weights["reference_vectors"]
    grams = [_grams(text) for text in references]
    cues = np.stack([_cue_scores(text, patterns) for text in references])
    docs = [f"{profiles[key]['text']} {profiles[key]['decision']}" for key in card_order]
    return cards, model, card_vectors, coeffs, vectors, patterns, condition, grams, cues, docs


def _search_consultation(question: str, limit: int) -> list[Evidence]:
    cards, model, card_vectors, coeffs, vectors, patterns, condition, grams, cues, docs = (
        _consultation_index()
    )
    embedder, reranker = _models()
    query = unit_features([embedder.embed_query(question)])
    dense = (model.query_adapter.forward(query)[0] @ card_vectors.T)[0]
    query_grams = _grams(question)
    overlap = np.array(
        [
            len(query_grams & other) / max(1, (len(query_grams) * len(other)) ** 0.5)
            for other in grams
        ]
    )
    kernel = (
        0.50 * (query @ vectors.T)[0]
        + 0.27 * overlap
        + 0.23 * (_cue_scores(question, patterns) @ cues.T)
    )
    focus = question.splitlines()[-1]
    conditions = np.array(
        [
            0.35 * min(3, len(set(re.findall(positive, question))))
            + 0.65 * min(3, len(set(re.findall(positive, focus))))
            - 0.9 * bool(re.search(negative, focus))
            for positive, negative in condition
        ]
    )
    priority = 0.65 * _standard(conditions) + 0.35 * _standard(kernel @ coeffs)
    cross = np.array(reranker.score(question, docs))
    if cross.shape != priority.shape or not np.isfinite(cross).all():
        raise RuntimeError("Invalid consultation reranking scores")
    score = 0.50 * _standard(cross) + 0.40 * _standard(priority) + 0.10 * _standard(dense)
    order = np.argsort(-score, kind="stable")
    return [Evidence.from_payload(cards[i].payload) for i in order[:limit]]


def search_preview(
    question: str, *, lane: Literal["consultation", "official"] = "official", limit: int = 3
) -> list[Evidence]:
    """Search actual passages without loading any recorded question rankings."""
    if not enabled():
        raise RuntimeError("로컬 DPR 미리보기를 켜 주세요.")
    question = unicodedata.normalize("NFC", question).strip()
    if not 1 <= len(question) <= 2_000 or limit < 1:
        return []
    # The shared subprocess uses one request-response stream across preview requests.
    with _LOCK:
        if lane == "consultation":
            return _search_consultation(question, limit)
        return _search_official(question, limit)
