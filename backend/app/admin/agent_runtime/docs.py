"""서류 역할: 회사 문서 등록(관리자 승인 뒤 검색)·근거 검색·법령 확인·초안·규칙 검토.

``AgentRuntime``이 이 클래스를 물려받는다. ``self.db``(저장소)·``self._task`` 등은 실행기 쪽에 있다.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import ClassVar

from .common import (
    ALLOWED_DOMAINS,
    KST,
    DomainEvent,
    RuntimeErrorCode,
    _positive_int,
    _required_text,
    _utc,
)
from .retrieval import check_limit, match_score, parse_effective, query_terms


class DocsRole:
    """서류 역할: 회사 문서 등록(관리자 승인 뒤 검색)·근거 검색·법령 확인·초안·규칙 검토."""

    EVENTS: ClassVar[dict[str, str]] = {
        "docs.register": "_register_document",
        "docs.request": "_draft",
        "docs.legal_check": "_legal_check",
        "docs.rule_review": "_rule_review",
    }

    def _register_document(self, event: DomainEvent) -> dict:
        """문서 등록. 보낸 쪽의 'reviewed' 표시는 믿지 않고 관리자 승인 뒤에만 검색에 쓴다."""
        p = event.payload
        doc_id = _required_text(p, "doc_id")
        title = _required_text(p, "title")
        body = _required_text(p, "body")
        effective_at = p.get("effective_at")
        if effective_at is not None and parse_effective(effective_at) is None:
            raise RuntimeErrorCode("effective_at은 YYYY-MM-DD 형식이어야 합니다.")
        self.db.execute(
            "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                event.storefront,
                event.company_id,
                doc_id,
                title,
                body,
                p.get("source_url"),
                p.get("source_page"),
                effective_at,
                0,
                _utc(event.occurred_at),
            ),
        )
        paragraphs = [text.strip() for text in re.split(r"\n\s*\n", body) if text.strip()]
        chunks: list[str] = []
        current = ""
        for paragraph in paragraphs:
            if len(current) + len(paragraph) + 1 > 600 and current:
                chunks.append(current)
                current = ""
            while len(paragraph) > 600:
                chunks.append(paragraph[:600])
                paragraph = paragraph[600:]
            current = (current + "\n" + paragraph).strip()
        if current:
            chunks.append(current)
        self.db.executemany(
            "INSERT INTO document_chunks VALUES (?,?,?,?,?)",
            [
                (event.storefront, event.company_id, doc_id, index, chunk)
                for index, chunk in enumerate(chunks)
            ],
        )
        return self._task(
            event,
            "docs",
            "docs.register",
            {"doc_id": doc_id, "reviewed": False},
            approval="DOCUMENT_REVIEW",
        )

    def search_evidence(
        self,
        storefront: str,
        company_id: int,
        query: str,
        *,
        limit: int = 5,
        as_of: str | None = None,
    ) -> list[dict]:
        """관리자가 승인한 회사 문서만 키워드로 찾는다. 법적 판단은 하지 않는다.

        시행일(effective_at)이 기준일(as_of, 기본 오늘)보다 늦은 문서는 뺀다.
        시행일이 비어 있는 내부 문서는 쓰되, 결과에 그대로 None으로 보인다.
        """
        if storefront not in ALLOWED_DOMAINS or company_id <= 0:
            raise RuntimeErrorCode("검색 범위가 올바르지 않습니다.")
        try:
            check_limit(limit)
        except ValueError as exc:
            raise RuntimeErrorCode(str(exc)) from exc
        today = parse_effective(as_of) if as_of else datetime.now(KST).date()
        if today is None:
            raise RuntimeErrorCode("as_of는 YYYY-MM-DD 형식이어야 합니다.")
        terms = query_terms(query)
        if not terms:
            return []
        rows = self.db.execute(
            """SELECT d.doc_id,d.title,c.chunk_index,c.content,d.source_url,d.source_page,d.effective_at
               FROM documents d JOIN document_chunks c
               ON c.storefront=d.storefront AND c.company_id=d.company_id AND c.doc_id=d.doc_id
               WHERE d.storefront=? AND d.company_id=? AND d.reviewed=1""",
            (storefront, company_id),
        ).fetchall()
        ranked = []
        for row in rows:
            effective = parse_effective(row["effective_at"])
            if effective is not None and effective > today:
                continue
            body = row["content"]
            score = match_score(terms, row["title"] + " " + body)
            if score:
                folded = body.casefold()
                matched = [folded.find(term) for term in terms if term in folded]
                start = max(0, min(matched) - 80) if matched else 0
                ranked.append(
                    (
                        score,
                        {
                            "doc_id": row["doc_id"],
                            "chunk_index": row["chunk_index"],
                            "title": row["title"],
                            "excerpt": body[start : start + 300],
                            "source_url": row["source_url"],
                            "source_page": row["source_page"],
                            "effective_at": row["effective_at"],
                        },
                    )
                )
        ranked.sort(key=lambda x: (-x[0], x[1]["doc_id"], x[1]["chunk_index"]))
        return [item for _, item in ranked[:limit]]

    def _legal_check(self, event: DomainEvent) -> dict:
        query = _required_text(event.payload, "query")
        sources = self.search_evidence(event.storefront, event.company_id, query)
        if not sources:
            return self._task(
                event,
                "docs",
                "docs.legal_check",
                {"query": query, "sources": [], "message": "근거 없음 — 전문가 확인"},
                approval="LEGAL_REVIEW",
            )
        return self._task(
            event,
            "docs",
            "docs.legal_check",
            {
                "query": query,
                "sources": sources,
                "message": "근거 후보를 확인해 주세요. 법적 결론이 아닙니다.",
            },
            approval="LEGAL_REVIEW",
        )

    def _draft(self, event: DomainEvent) -> dict:
        p = event.payload
        kind = _required_text(p, "document_type")
        allowed = {
            "expense_approval",
            "expense_statement",
            "sales_ledger",
            "purchase_order",
            "transaction_statement",
            "supply_contract",
            "service_contract",
            "consignment_contract",
        }
        if kind not in allowed:
            raise RuntimeErrorCode("해당 서류는 내부 초안 범위가 아닙니다.")
        fields = p.get("fields")
        if not isinstance(fields, dict):
            raise RuntimeErrorCode("fields가 필요합니다.")
        required = {"company_name", "document_date", "counterparty"}
        missing = sorted(x for x in required if not fields.get(x))
        return self._task(
            event,
            "docs",
            "docs.draft",
            {
                "document_type": kind,
                "fields": fields,
                "missing": missing,
                "draft_only": True,
            },
            approval="DOCUMENT_FINALIZE",
        )

    def _rule_review(self, event: DomainEvent) -> dict:
        p = event.payload
        claim_type = _required_text(p, "claim_type")
        count = _positive_int(p, "count_last_7_days")
        threshold = _positive_int(p, "threshold")
        if count < threshold:
            return self._task(
                event,
                "docs",
                "docs.rule_no_change",
                {"claim_type": claim_type, "count": count},
            )
        sources = self.search_evidence(event.storefront, event.company_id, claim_type)
        return self._task(
            event,
            "docs",
            "docs.rule_proposal",
            {
                "claim_type": claim_type,
                "count": count,
                "evidence": sources,
                "draft_only": True,
            },
            approval="RULE_CHANGE",
        )
