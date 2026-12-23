"""센터 역할: 보고·대화·브리핑·고객 개요.

``AgentRuntime``이 이 클래스를 물려받는다. ``self.db``(저장소)·``self._task`` 등은 실행기 쪽에 있다.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from .common import (
    ALLOWED_DOMAINS,
    KST,
    ROLES,
    DomainEvent,
    RuntimeErrorCode,
    _required_text,
)


class CenterRole:
    """센터 역할: 보고·대화·브리핑·고객 개요."""

    EVENTS: ClassVar[dict[str, str]] = {
        "center.report": "_center_report",
        "center.chat": "_center_chat",
    }

    def _center_report(self, event: DomainEvent) -> dict:
        report = self.briefing(event.storefront, event.company_id)
        task = self._task(event, "center", "center.report", report)
        return {**task, "briefing": report}

    def _center_chat(self, event: DomainEvent) -> dict:
        question = _required_text(event.payload, "question")
        snapshot = self.briefing(event.storefront, event.company_id)
        evidence = self.search_evidence(event.storefront, event.company_id, question)
        answer = snapshot["text"]
        by = "rules"
        if self.llm and event.payload.get("allow_ai") is True:
            answer = str(self.llm(question, {"briefing": snapshot, "evidence": evidence}))[:2000]
            by = "llm"
        task = self._task(
            event,
            "center",
            "center.chat",
            {"question": question, "answer": answer, "evidence": evidence, "by": by},
        )
        return {**task, "answer": answer, "evidence": evidence, "by": by}

    def briefing(self, storefront: str, company_id: int) -> dict:
        if storefront not in ALLOWED_DOMAINS or company_id <= 0:
            raise RuntimeErrorCode("조회 범위가 올바르지 않습니다.")
        rows = self.db.execute(
            "SELECT role,status,COUNT(*) AS count FROM tasks WHERE storefront=? AND company_id=? GROUP BY role,status",
            (storefront, company_id),
        ).fetchall()
        by_role: dict[str, dict[str, int]] = {role: {} for role in ROLES}
        for row in rows:
            by_role[row["role"]][row["status"]] = row["count"]
        pending = self.db.execute(
            "SELECT COUNT(*) FROM approvals WHERE storefront=? AND company_id=? AND status='PENDING'",
            (storefront, company_id),
        ).fetchone()[0]
        return {
            "storefront": storefront,
            "company_id": company_id,
            "by_role": by_role,
            "pending_approvals": pending,
            "text": f"승인 대기 {pending}건. 역할별 실행 기록을 확인해 주세요.",
        }

    def customer_overview(self, storefront: str, company_id: int, customer_ref: str) -> dict:
        """판매·고객관리 조회. 회사와 도메인을 벗어난 행은 읽지 않는다."""
        if storefront not in ALLOWED_DOMAINS or company_id <= 0 or not customer_ref:
            raise RuntimeErrorCode("조회 범위가 올바르지 않습니다.")
        sales = self.db.execute(
            "SELECT order_ref,product_ref,quantity,amount,occurred_at FROM sales WHERE storefront=? AND company_id=? AND customer_ref=? ORDER BY occurred_at DESC",
            (storefront, company_id, customer_ref),
        ).fetchall()
        sanction = self.db.execute(
            "SELECT warnings,temporary_count,current_level,until_at,cycle FROM sanctions "
            "WHERE storefront=? AND company_id=? AND customer_ref=?",
            (storefront, company_id, customer_ref),
        ).fetchone()
        return {
            "customer_ref": customer_ref,
            "sales": [dict(row) for row in sales],
            "sanction": dict(sanction) if sanction else None,
        }

    def scheduled_briefing(self, storefront: str, company_id: int, *, at: str) -> dict | None:
        """09:00 전날 상담, 17:00 오늘 업무 브리핑을 날짜별 한 번 생성한다."""
        moment = datetime.fromisoformat(at).astimezone(KST)
        if (moment.hour, moment.minute) not in {(9, 0), (17, 0)}:
            return None
        kind = "morning" if moment.hour == 9 else "evening"
        event = DomainEvent(
            f"briefing:{moment.date().isoformat()}:{kind}",
            storefront,
            company_id,
            "center.report",
            moment.isoformat(),
            {"briefing_kind": kind},
        )
        return self.process(event)
