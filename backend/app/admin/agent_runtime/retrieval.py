"""검수된 문단만 쓰는 키워드 근거 검색. 법적 결론이나 외부 발송은 하지 않는다.

벡터 임베딩 검색(RAG 색인)이 아니다. 실제 색인은 D8 사람 검수(0/277) 뒤 별도 단계다.
실행기(``AgentRuntime.search_evidence``, 회사 문서)와 ``ReviewedRetriever``(외부 자료)는
같은 낱말 규칙(``query_terms``·``match_score``)과 건수 상한을 쓴다. 시행일은 다르다:
회사 내부 문서는 시행일이 없어도 쓰고(미래 시행일만 뺌), 외부 자료는 시행일이 꼭 있어야 한다.
외부 자료의 세 검수 표시는 사람 검수 대장에서 채운 값이어야 하며 호출자 입력으로 만들면 안 된다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

MAX_RESULTS = 20
# 질의 낱말 끝의 흔한 조사. 긴 것부터 떼고, 남은 글자가 2자 이상일 때만 뗀다.
_PARTICLES = tuple(
    sorted(
        [
            "에서는",
            "으로는",
            "에게서",
            "까지",
            "부터",
            "에서",
            "으로",
            "에게",
            "한테",
            "처럼",
            "보다",
            "하고",
            "이랑",
            "은",
            "는",
            "이",
            "가",
            "을",
            "를",
            "에",
            "의",
            "로",
            "와",
            "과",
            "도",
            "만",
            "랑",
            "요",
        ],
        key=len,
        reverse=True,
    )
)


def query_terms(text: str) -> set[str]:
    terms = set()
    for word in re.findall(r"[가-힣A-Za-z0-9]{2,}", text.casefold()):
        for particle in _PARTICLES:
            if word.endswith(particle) and len(word) - len(particle) >= 2:
                word = word[: -len(particle)]
                break
        terms.add(word)
    return terms


def match_score(terms: set[str], text: str) -> int:
    """본문에 들어 있는 질의 낱말 수. 본문 쪽 조사는 부분 일치로 흡수된다."""
    folded = text.casefold()
    return sum(term in folded for term in terms)


def parse_effective(value: str | None) -> date | None:
    """시행일 문자열(YYYY-MM-DD 또는 ISO 시각)을 날짜로. 형식이 틀리면 None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip()).date()
    except ValueError:
        return None


def check_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_RESULTS:
        raise ValueError(f"limit은 1~{MAX_RESULTS} 사이 정수여야 합니다.")
    return limit


@dataclass(frozen=True)
class EvidenceChunk:
    doc_id: str
    chunk_id: str
    storefront: str
    company_id: int
    text: str
    title: str
    source_url: str
    effective_at: str
    rights_reviewed: bool
    content_reviewed: bool
    current_reviewed: bool


class ReviewedRetriever:
    def __init__(self, chunks: list[EvidenceChunk]):
        self.chunks = chunks

    def search(
        self,
        query: str,
        *,
        storefront: str,
        company_id: int,
        limit: int = 5,
        as_of: date | None = None,
    ) -> list[dict[str, str | int]]:
        check_limit(limit)
        terms = query_terms(query)
        if not terms:
            return []
        today = as_of or date.today()
        matches = []
        for chunk in self.chunks:
            if (
                chunk.storefront != storefront
                or chunk.company_id != company_id
                or not all(
                    (
                        chunk.rights_reviewed,
                        chunk.content_reviewed,
                        chunk.current_reviewed,
                    )
                )
                or not chunk.source_url
            ):
                continue
            effective = parse_effective(chunk.effective_at)
            if effective is None or effective > today:
                continue  # 시행일이 없거나, 틀렸거나, 아직 시행 전이면 근거로 쓰지 않는다.
            score = match_score(terms, chunk.title + " " + chunk.text)
            if score:
                matches.append((score, chunk))
        matches.sort(key=lambda item: (-item[0], item[1].doc_id, item[1].chunk_id))
        return [
            {
                "doc_id": chunk.doc_id,
                "chunk_id": chunk.chunk_id,
                "title": chunk.title,
                "text": chunk.text,
                "source_url": chunk.source_url,
                "effective_at": chunk.effective_at,
                "score": score,
            }
            for score, chunk in matches[:limit]
        ]


def evidence_draft(hits: list[dict[str, str | int]]) -> dict:
    """검색 결과만 제시한다. 답변 생성은 별도 검수 단계에서 연결한다."""
    if not hits:
        return {
            "status": "NO_REVIEWED_EVIDENCE",
            "citations": [],
            "draft": "근거 확인 필요",
        }
    return {
        "status": "REVIEW_REQUIRED",
        "citations": [
            {key: hit[key] for key in ("doc_id", "chunk_id", "source_url", "effective_at")}
            for hit in hits
        ],
        "draft": "검수된 근거 후보를 확인한 뒤 담당자가 답변을 작성하세요.",
    }
