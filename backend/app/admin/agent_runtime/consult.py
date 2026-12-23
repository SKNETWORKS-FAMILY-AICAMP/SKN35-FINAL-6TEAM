"""상담 역할: 상담 일시정지 집계·이용 정지 후보·정정·클레임·재심 요청.

``AgentRuntime``이 이 클래스를 물려받는다. ``self.db``(저장소)·``self._task`` 등은 실행기 쪽에 있다.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import ClassVar

from .common import (
    ALLOWED_DOMAINS,
    KST,
    DomainEvent,
    RuntimeErrorCode,
    _aware,
    _json,
    _now,
    _positive_int,
    _required_text,
)


class ConsultRole:
    """상담 역할: 상담 일시정지 집계·이용 정지 후보·정정·클레임·재심 요청."""

    EVENTS: ClassVar[dict[str, str]] = {
        "consult.profanity_confirmed": "_profanity",
        "consult.paused": "_profanity",
        "consult.profanity_corrected": "_profanity_correction",
        "consult.completed": "_consult_completed",
        "consult.claim_requested": "_claim",
        "consult.appeal_requested": "_appeal",
    }

    def _sanction_state(self, storefront: str, company_id: int, customer: str):
        return self.db.execute(
            "SELECT * FROM sanctions WHERE storefront=? AND company_id=? AND customer_ref=?",
            (storefront, company_id, customer),
        ).fetchone()

    def _active_count(self, storefront: str, company_id: int, customer: str, cycle: int) -> int:
        return self.db.execute(
            "SELECT COUNT(*) FROM abuse_sessions WHERE storefront=? AND company_id=? "
            "AND customer_ref=? AND cycle=? AND active=1",
            (storefront, company_id, customer, cycle),
        ).fetchone()[0]

    def _log_sanction(
        self, storefront: str, company_id: int, customer: str, action: str, actor: str, detail: dict
    ) -> None:
        self.db.execute(
            "INSERT INTO sanction_history(storefront,company_id,customer_ref,action,actor,detail_json,at) "
            "VALUES (?,?,?,?,?,?,?)",
            (storefront, company_id, customer, action, actor, _json(detail), _now()),
        )

    def _profanity(self, event: DomainEvent) -> dict:
        """고객 도메인이 확정한 욕설 종료 상담 1건만 센다. 텍스트 재검출은 없다."""
        p = event.payload
        if (
            p.get("decision") != "confirmed"
            or p.get("session_status") not in {"COMPLETED", "PAUSED"}
            or p.get("termination_reason") != "PROFANITY"
        ):
            raise RuntimeErrorCode("욕설로 일시정지(종료)된 확정 상담만 집계합니다.")
        customer = _required_text(p, "customer_ref")
        session = _required_text(p, "session_ref")
        _required_text(p, "decision_version")
        revision = _positive_int({"revision": p.get("revision", 1)}, "revision")
        existing = self.db.execute(
            "SELECT 1 FROM abuse_sessions WHERE storefront=? AND company_id=? AND session_ref=?",
            (event.storefront, event.company_id, session),
        ).fetchone()
        if existing:
            return {
                "role": "consult",
                "kind": "abuse.count",
                "status": "ALREADY_COUNTED",
                "session_ref": session,
            }
        state = self._sanction_state(event.storefront, event.company_id, customer)
        cycle = state["cycle"] if state else 0
        self.db.execute(
            "INSERT INTO abuse_sessions(storefront,company_id,customer_ref,session_ref,event_id,"
            "revision,active,cycle) VALUES (?,?,?,?,?,?,1,?)",
            (
                event.storefront,
                event.company_id,
                customer,
                session,
                event.event_id,
                revision,
                cycle,
            ),
        )
        count = self._active_count(event.storefront, event.company_id, customer, cycle)
        temporary = state["temporary_count"] if state else 0
        current = state["current_level"] if state else "NONE"
        until = state["until_at"] if state else None
        pending = self._pending_for(
            event.storefront, event.company_id, customer, "TEMPORARY_SUSPENSION"
        )
        approval = "TEMPORARY_SUSPENSION" if count >= 3 and not pending else None
        # DB마다 다른 upsert 문법 대신 있으면 고치고 없으면 넣는다(같은 잠금 안이라 안전).
        if state:
            self.db.execute(
                "UPDATE sanctions SET warnings=? WHERE storefront=? AND company_id=? AND customer_ref=?",
                (count, event.storefront, event.company_id, customer),
            )
        else:
            self.db.execute(
                "INSERT INTO sanctions(storefront,company_id,customer_ref,warnings,temporary_count,"
                "long_count,current_level,until_at,cycle) VALUES (?,?,?,?,?,0,?,?,?)",
                (
                    event.storefront,
                    event.company_id,
                    customer,
                    count,
                    temporary,
                    current,
                    until,
                    cycle,
                ),
            )
        task = self._task(
            event,
            "consult",
            "abuse.count",
            {"customer_ref": customer, "terminated_consultations": count, "cycle": cycle},
            approval=approval,
        )
        return {
            **task,
            "warnings": count,
            "terminated_consultations": count,
            "temporary_count": temporary,
            "restriction": current,
            "until_at": until,
            "suspension_candidate": count >= 3,
            "next_session_warning": False,
        }

    def _profanity_correction(self, event: DomainEvent) -> dict:
        """고객 도메인의 판정 정정. 지난 주기(이미 정지로 이어진) 판정이 무너지면 관리자 재검토."""
        p = event.payload
        customer = _required_text(p, "customer_ref")
        session = _required_text(p, "session_ref")
        supersedes = _required_text(p, "supersedes_event_id")
        revision = _positive_int(p, "revision")
        decision = _required_text(p, "decision")
        if decision not in {"confirmed", "revoked"}:
            raise RuntimeErrorCode("정정 판정은 confirmed 또는 revoked여야 합니다.")
        previous = self.db.execute(
            "SELECT customer_ref,event_id,revision,active,cycle FROM abuse_sessions "
            "WHERE storefront=? AND company_id=? AND session_ref=?",
            (event.storefront, event.company_id, session),
        ).fetchone()
        if previous is None or previous["customer_ref"] != customer:
            raise RuntimeErrorCode("정정할 상담 판정이 없습니다.")
        if previous["event_id"] != supersedes or revision <= previous["revision"]:
            raise RuntimeErrorCode("판정 정정의 원본 또는 순서가 맞지 않습니다.")
        state = self._sanction_state(event.storefront, event.company_id, customer)
        if state is None:
            raise RuntimeErrorCode("제재 계산 기록이 없습니다.")
        self.db.execute(
            "UPDATE abuse_sessions SET event_id=?,revision=?,active=? "
            "WHERE storefront=? AND company_id=? AND session_ref=?",
            (
                event.event_id,
                revision,
                int(decision == "confirmed"),
                event.storefront,
                event.company_id,
                session,
            ),
        )
        session_cycle, current_cycle = previous["cycle"], state["cycle"]
        session_count = self._active_count(
            event.storefront, event.company_id, customer, session_cycle
        )
        approval_action = None
        review_required = False
        if session_cycle == current_cycle:
            self.db.execute(
                "UPDATE sanctions SET warnings=? WHERE storefront=? AND company_id=? AND customer_ref=?",
                (session_count, event.storefront, event.company_id, customer),
            )
            pending = self._pending_for(
                event.storefront, event.company_id, customer, "TEMPORARY_SUSPENSION"
            )
            if pending and session_count < 3:
                # 3건 아래로 내려가면 낡은 정지 후보는 승인할 수 없게 취소한다.
                self._cancel_approvals(pending)
                pending = []
            if session_count >= 3 and not pending:
                approval_action = "TEMPORARY_SUSPENSION"
        elif decision == "revoked" and session_count < 3:
            # 이미 승인된 정지의 근거가 3건 아래가 됐다. 자동으로 풀지 않고 관리자가 판단한다.
            review_required = True
            if not self._pending_for(event.storefront, event.company_id, customer, "APPEAL_REVIEW"):
                approval_action = "APPEAL_REVIEW"
        elif decision == "confirmed" and session_count >= 3:
            # 지난 주기 판정이 다시 확정돼 근거가 회복됐다. 남은 재검토는 낡았으므로 취소한다.
            self._cancel_approvals(
                self._pending_for(event.storefront, event.company_id, customer, "APPEAL_REVIEW")
            )
        count = self._active_count(event.storefront, event.company_id, customer, current_cycle)
        task = self._task(
            event,
            "consult",
            "abuse.corrected",
            {
                "customer_ref": customer,
                "session_ref": session,
                "decision": decision,
                "session_cycle": session_cycle,
                "cycle": current_cycle,
                "terminated_consultations": count,
                "review_required": review_required,
            },
            approval=approval_action,
        )
        return {
            **task,
            "warnings": count,
            "terminated_consultations": count,
            "temporary_count": state["temporary_count"],
            "restriction": state["current_level"],
            "suspension_candidate": count >= 3,
            "review_required": review_required,
        }

    def _consult_completed(self, event: DomainEvent) -> dict:
        p = event.payload
        session = _required_text(p, "session_ref")
        summary = str(p.get("summary") or "상담 종료; 요약은 검토 전입니다.")[:400]
        if self.llm and p.get("allow_ai") is True and p.get("redacted_transcript"):
            summary = str(
                self.llm(
                    "상담 내용을 사실만으로 400자 이내로 요약",
                    {"text": str(p["redacted_transcript"])[:4000]},
                )
            )[:400]
        routes = []
        if p.get("purchase_request"):
            routes.append("sales")
        if p.get("stock_request"):
            routes.append("stock")
        if p.get("document_request") or p.get("legal_issue"):
            routes.append("docs")
        task = self._task(
            event,
            "consult",
            "consult.summary",
            {"session_ref": session, "summary": summary, "routes": routes},
        )
        for role in routes:
            self._task(
                event,
                role,
                "handoff",
                {"session_ref": session, "source_event_id": event.event_id},
            )
        return {**task, "routes": routes, "summary": summary}

    def _claim(self, event: DomainEvent) -> dict:
        p = event.payload
        kind = _required_text(p, "claim_type")
        if kind not in {"refund", "return", "complaint", "appeal"}:
            raise RuntimeErrorCode("클레임 종류가 올바르지 않습니다.")
        ref = _required_text(p, "session_ref")
        return self._task(
            event,
            "consult",
            f"claim.{kind}",
            {"session_ref": ref, "customer_ref": p.get("customer_ref")},
            approval="CLAIM_DECISION" if kind in {"refund", "return"} else None,
        )

    def _appeal(self, event: DomainEvent) -> dict:
        customer = _required_text(event.payload, "customer_ref")
        text = _required_text(event.payload, "appeal_text")[:1000]
        updated = self.db.execute(
            "UPDATE sanctions SET appeal=? WHERE storefront=? AND company_id=? AND customer_ref=?",
            (text, event.storefront, event.company_id, customer),
        ).rowcount
        if not updated:
            raise RuntimeErrorCode("제재 기록을 찾지 못했습니다.")
        return self._task(
            event,
            "consult",
            "consult.appeal",
            {"customer_ref": customer},
            approval="APPEAL_REVIEW",
        )

    def restriction(
        self,
        storefront: str,
        company_id: int,
        customer_ref: str,
        *,
        at: str | None = None,
    ) -> dict:
        """고객 도메인이 상담 시작 전에 읽을 상태. 어드민은 원문을 전달하지 않는다."""
        state = self.customer_overview(storefront, company_id, customer_ref)["sanction"]
        if not state:
            return {"level": "NONE", "blocked": False, "warn_next_session": False}
        now = _aware(at, "at") if at else datetime.now(KST)
        until = datetime.fromisoformat(state["until_at"]) if state["until_at"] else None
        blocked = state["current_level"] == "TEMPORARY" and until is not None and until > now
        return {
            "level": state["current_level"] if blocked else "NONE",
            "blocked": blocked,
            "until_at": state["until_at"] if blocked else None,
            "warn_next_session": False,
        }

    def sanction_history(self, storefront: str, company_id: int, customer_ref: str) -> list[dict]:
        """정지 승인·반려·재검토·되돌림 이력. 관리자 화면의 고객 상세에서 읽는다."""
        if storefront not in ALLOWED_DOMAINS or company_id <= 0 or not customer_ref.strip():
            raise RuntimeErrorCode("조회 범위가 올바르지 않습니다.")
        rows = self.db.execute(
            "SELECT action,actor,detail_json,at FROM sanction_history "
            "WHERE storefront=? AND company_id=? AND customer_ref=? ORDER BY history_id",
            (storefront, company_id, customer_ref),
        ).fetchall()
        return [{**dict(row), "detail": json.loads(row["detail_json"])} for row in rows]

    def revert_sanction(
        self, storefront: str, company_id: int, customer_ref: str, *, seller_ref: str
    ) -> bool:
        """정지 해제. 행은 지우지 않고 이력을 남긴다.

        라우터에서 직접 부르지 말고 ``bots.revert_as``(관리자만)를 거친다.
        """
        if (
            storefront not in ALLOWED_DOMAINS
            or company_id <= 0
            or not customer_ref.strip()
            or not seller_ref.strip()
        ):
            raise RuntimeErrorCode("판매자 또는 회사 범위가 올바르지 않습니다.")
        self.db.begin(f"{storefront}:{company_id}")
        try:
            state = self._sanction_state(storefront, company_id, customer_ref)
            updated = self.db.execute(
                "UPDATE sanctions SET current_level='NONE',until_at=NULL,appeal=NULL "
                "WHERE storefront=? AND company_id=? AND customer_ref=?",
                (storefront, company_id, customer_ref),
            ).rowcount
            if updated:
                self._log_sanction(
                    storefront,
                    company_id,
                    customer_ref,
                    "REVERTED",
                    seller_ref.strip(),
                    {"before_level": state["current_level"], "before_until": state["until_at"]},
                )
            self.db.commit()
            return bool(updated)
        except Exception:
            self.db.rollback()
            raise

    def _suspension_until(self, duration_minutes: int | None) -> str:
        if (
            isinstance(duration_minutes, bool)
            or not isinstance(duration_minutes, int)
            or duration_minutes <= 0
        ):
            raise RuntimeErrorCode("관리자가 정지 시간을 분 단위로 지정해야 합니다.")
        if self.max_suspension_minutes and duration_minutes > self.max_suspension_minutes:
            raise RuntimeErrorCode(
                f"정지 시간은 운영 설정 상한 {self.max_suspension_minutes}분 이하여야 합니다."
            )
        try:
            until = datetime.now(KST) + timedelta(minutes=duration_minutes)
            return until.isoformat(timespec="seconds")
        except OverflowError as exc:
            raise RuntimeErrorCode("정지 시간이 날짜 범위를 넘습니다.") from exc
