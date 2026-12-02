"""Domain-neutral triplet dataset validation, hard-negative mining, and leakage auditing."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlsplit

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.rag.points import Point
from app.rag.reranker import LexicalProximityReranker
from app.rag.search import _normalize, search


def text_fingerprint(text: str) -> str:
    """Whitespace-insensitive normalized key for duplicate passage checks."""
    return "".join(_normalize(text).split())


def _question_fingerprints(question: str) -> set[str]:
    turns = question.splitlines()
    variants = [question, *turns[:1], *(turn for turn in turns[1:] if len(turn.strip()) >= 24)]
    return {text_fingerprint(text).rstrip(".?!") for text in variants if text.strip()}


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TripletExample(BaseModel):
    """Supervised contrastive retrieval example with an explicit hard negative."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=4, max_length=2000)
    gold: list[str] = Field(min_length=1)
    negative: str = Field(min_length=1, max_length=200)
    negative_reason: str = Field(min_length=4, max_length=500)
    domain: str = Field(min_length=1, max_length=64)
    query_style: str = Field(min_length=1, max_length=64)
    source_group: str = Field(min_length=1, max_length=200)
    is_synthetic_query: bool = True

    @model_validator(mode="after")
    def validate_keys(self) -> Self:
        if len(set(self.gold)) != len(self.gold) or any(not k.strip() for k in self.gold):
            raise ValueError(f"{self.id}: gold 키 목록에 중복이나 빈 값이 있습니다.")
        if self.negative in self.gold:
            raise ValueError(f"{self.id}: negative가 gold에 포함되어 있습니다.")
        return self


def exclude_reserved_passages(
    points: Iterable[Point],
    reserved_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Point]:
    """Exclude any point sharing key, source, canonical URL, or text with evaluation sets."""
    by_key = {point.payload["chunk_key"]: point for point in points}
    blocked_keys = reserved_passage_keys(reserved_rows)

    blocked_sources: set[str] = set()
    blocked_urls: set[str] = set()
    blocked_texts: set[str] = set()
    for key in blocked_keys:
        if key in by_key:
            payload = by_key[key].payload
            if payload.get("source_key"):
                blocked_sources.add(str(payload["source_key"]))
            blocked_urls.update(passage_source_urls(payload))
            blocked_texts.add(text_fingerprint(payload["chunk_text"]))

    eligible: dict[str, Point] = {}
    for key, point in by_key.items():
        payload = point.payload
        if (
            key in blocked_keys
            or str(payload.get("source_key") or "") in blocked_sources
            or passage_source_urls(payload) & blocked_urls
            or text_fingerprint(payload["chunk_text"]) in blocked_texts
        ):
            continue
        eligible[key] = point
    return eligible


def reserved_passage_keys(rows: Sequence[Mapping[str, Any]]) -> set[str]:
    return {
        str(key)
        for row in rows
        for key in (
            *(row.get("gold") or ()),
            *(row.get("conditional_evidence") or ()),
            row.get("foil"),
            row.get("negative"),
        )
        if key
    }


def passage_source_urls(payload: Mapping[str, Any]) -> set[str]:
    urls = set()
    for field in ("source_url", "canonical_source_url"):
        if url := payload.get(field):
            parsed = urlsplit(url)
            urls.add(parsed._replace(path=parsed.path.rstrip("/"), fragment="").geturl())
    return urls


def verify_zero_leakage(
    examples: Sequence[TripletExample],
    *,
    valid_keys: set[str],
    reserved_questions: Sequence[str],
    reserved_passage_keys: set[str] | frozenset[str] = frozenset(),
    check_passage_isolation: bool = True,
) -> dict[str, Any]:
    """Verify uniqueness, corpus membership, and zero overlap with held-out evaluations."""
    if not examples:
        raise ValueError("검증할 학습 데이터가 비어 있습니다.")

    reserved_q_prints = set().union(*map(_question_fingerprints, reserved_questions))

    seen_ids: set[str] = set()
    seen_q: set[str] = set()
    for ex in examples:
        if ex.id in seen_ids:
            raise ValueError(f"중복된 예제 ID입니다: {ex.id}")
        seen_ids.add(ex.id)

        q_print = text_fingerprint(ex.question)
        if q_print.rstrip(".?!") in seen_q:
            raise ValueError(f"중복된 학습 질문입니다: {ex.id}")
        if _question_fingerprints(ex.question) & reserved_q_prints:
            raise ValueError(f"평가 질문과 겹치는 학습 질문이 감지되었습니다: {ex.id}")
        seen_q.add(q_print.rstrip(".?!"))

        referenced = {*ex.gold, ex.negative}
        if missing := referenced - valid_keys:
            raise ValueError(f"{ex.id}: 코퍼스에 없는 청크 키 참조: {sorted(missing)}")
        if check_passage_isolation and (leaked := referenced & set(reserved_passage_keys)):
            raise ValueError(f"{ex.id}: 평가 격리 문단 누수 감지: {sorted(leaked)}")

    return {
        "total_examples": len(examples),
        "unique_questions": len(seen_q),
        "unique_gold_passages": len({k for ex in examples for k in ex.gold}),
        "unique_negatives": len({ex.negative for ex in examples}),
        "reserved_questions_checked": len(reserved_questions),
        "reserved_passages_checked": len(reserved_passage_keys),
        "passage_isolation_enforced": check_passage_isolation,
        "zero_leakage": True,
    }


def mine_hard_negative(
    question: str,
    gold_keys: Sequence[str],
    candidates: Sequence[Point],
    *,
    reranker: LexicalProximityReranker | None = None,
) -> Point:
    """Pick the most confusable non-gold passage from candidates via BM25 + proximity."""
    gold_set = set(gold_keys)
    gold_text = {
        text_fingerprint(point.payload["chunk_text"])
        for point in candidates
        if point.payload["chunk_key"] in gold_set
    }
    non_gold = [
        point
        for point in candidates
        if point.payload["chunk_key"] not in gold_set
        and text_fingerprint(point.payload["chunk_text"]) not in gold_text
    ]
    if not non_gold:
        raise ValueError("하드 네거티브 후보 풀이 비어 있습니다.")

    hits = search(non_gold, question, limit=min(12, len(non_gold)))
    if hits:
        payloads = [hit.point.payload for hit in hits]
        if reranker is not None and len(payloads) > 1:
            payloads = reranker.rerank(question, payloads, limit=1)
        chosen_key = payloads[0]["chunk_key"]
        return next(point for point in non_gold if point.payload["chunk_key"] == chosen_key)
    return non_gold[0]


def split_triplets_by_group(
    examples: Sequence[TripletExample],
    *,
    val_ratio: float = 0.15,
    seed: int = 20261202,
) -> tuple[list[TripletExample], list[TripletExample]]:
    """Group-isolated deterministic split so sibling queries never cross train/val."""
    if not 0.0 < val_ratio < 0.5:
        raise ValueError("val_ratio는 0 초과 0.5 미만이어야 합니다.")
    sizes = Counter(ex.source_group for ex in examples)
    groups = sorted(sizes)
    if len(groups) < 2:
        raise ValueError("학습/검증 그룹 분할에는 최소 2개 이상의 source_group이 필요합니다.")

    rng = np.random.default_rng(seed)
    target = max(1, round(len(examples) * val_ratio))
    val_groups = set()
    remaining = target
    for group in rng.permutation(groups).tolist():
        if sizes[group] <= min(remaining, max(1, target // 2)):
            val_groups.add(group)
            remaining -= sizes[group]
        if remaining == 0:
            break
    if not val_groups:
        val_groups.add(min(groups, key=sizes.__getitem__))

    train_rows = [ex for ex in examples if ex.source_group not in val_groups]
    val_rows = [ex for ex in examples if ex.source_group in val_groups]
    if not train_rows or not val_rows:
        raise ValueError("그룹 분할 결과 빈 분할이 발생했습니다.")
    return train_rows, val_rows


def write_triplet_dataset(
    output_dir: Path,
    train_rows: Sequence[TripletExample],
    val_rows: Sequence[TripletExample],
    *,
    audit: Mapping[str, Any],
    extra_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Write train.jsonl, validation.jsonl, and manifest.json with SHA-256 checksums."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    train_path = out / "train.jsonl"
    val_path = out / "validation.jsonl"

    for target, rows in ((train_path, train_rows), (val_path, val_rows)):
        text = "\n".join(json.dumps(row.model_dump(), ensure_ascii=False) for row in rows) + "\n"
        target.write_text(text, encoding="utf-8")

    style_counts = dict(Counter(row.query_style for row in [*train_rows, *val_rows]))
    manifest = {
        "schema_version": 1,
        "train_file": train_path.name,
        "train_count": len(train_rows),
        "train_sha256": file_sha256(train_path),
        "validation_file": val_path.name,
        "validation_count": len(val_rows),
        "validation_sha256": file_sha256(val_path),
        "total_count": len(train_rows) + len(val_rows),
        "counts_by_query_style": style_counts,
        "leakage_audit": dict(audit),
        **(dict(extra_metadata) if extra_metadata else {}),
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def read_triplets(path: Path) -> list[TripletExample]:
    """Load validated TripletExample rows from a UTF-8 JSONL file."""
    rows: list[TripletExample] = []
    for line_no, line in enumerate(
        Path(path).read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        if not line.strip():
            continue
        data = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError(f"{path}:{line_no}: JSON 객체가 필요합니다.")
        rows.append(TripletExample.model_validate(data))
    if not rows:
        raise ValueError(f"비어 있는 트리플렛 파일입니다: {path}")
    return rows
