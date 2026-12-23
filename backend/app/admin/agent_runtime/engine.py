"""5역할 업무 처리. 고객 도메인 판정을 신뢰하되 어드민에서 다시 분류하지 않는다.

이 모듈은 팀 DB와 HTTP 경로를 변경하지 않는다. 기존 인증된 어드민 서비스에서
DomainEvent를 구성한 뒤 AgentRuntime.process()를 호출하는 것이 병합 경계다.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .center import CenterRole
from .common import (  # noqa: F401 - 예전 import 경로(engine)를 그대로 쓰게 다시 내보낸다
    ALLOWED_DOMAINS,
    KST,
    ROLES,
    DomainEvent,
    RuntimeErrorCode,
    _aware,
    _json,
    _now,
    _positive_int,
    _required_text,
    _utc,
)
from .consult import ConsultRole
from .docs import DocsRole
from .sales import SalesRole
from .stock import StockRole, TeamStockReader
from .store import SQLiteStore, Store


class AgentRuntime(ConsultRole, SalesRole, StockRole, DocsRole, CenterRole):
    """실행 기록·중복 방지·승인함을 보존하는 실행기. 역할별 처리는 물려받은 클래스에 있다.

    저장소는 기본 SQLite(시험·독립 실행)이고, 팀 서버에서는 ``store=MySQLStore(...)``를 넘긴다.
    LLM 호출은 외부에서 승인된 callable을 주입했을 때만 사용한다.
    """

    def __init__(
        self,
        path: str | Path = ":memory:",
        *,
        llm: Callable[[str, dict], str] | None = None,
        max_suspension_minutes: int | None = None,
        store: Store | None = None,
        stock_reader: TeamStockReader | None = None,
    ):
        # 2026-12-14 사용자 결정: 정지 기간은 관리자가 정한다. 코드는 상한을 못 박지 않고,
        # 운영에서 상한이 필요하면 이 설정값으로만 건다(기본 없음).
        if max_suspension_minutes is not None and (
            isinstance(max_suspension_minutes, bool)
            or not isinstance(max_suspension_minutes, int)
            or max_suspension_minutes <= 0
        ):
            raise RuntimeErrorCode("정지 기간 상한은 양의 정수(분)여야 합니다.")
        self.max_suspension_minutes = max_suspension_minutes
        self.db: Store = store if store is not None else SQLiteStore(path)
        self.llm = llm
        # 재고는 팀 표를 읽기만 한다(2026-12-18). 팀 서버에서는 MySQLTeamStock을 넘긴다.
        self.stock_reader = stock_reader
        # 12-11 결정으로 장기·영구 정지는 없어졌다. 옛 파일에 그런 기록이 있으면 조용히
        # 풀거나 유지하지 않고 멈춘다. 처리 방법은 사용자 결정 대기(2026-12-14 ⑤).
        legacy = self.db.execute(
            "SELECT COUNT(*) FROM sanctions WHERE current_level NOT IN ('NONE','TEMPORARY')"
        ).fetchone()[0]
        legacy += self.db.execute(
            "SELECT COUNT(*) FROM approvals WHERE status='PENDING' "
            "AND action IN ('LONG_60_DAYS','PERMANENT')"
        ).fetchone()[0]
        if legacy:
            self.db.close()
            raise RuntimeErrorCode(
                "12-11 이전 장기·영구 정지 기록이 있습니다. 관리자 확인 전에는 열지 않습니다."
            )

    def _handler(self, kind: str):
        for role in (ConsultRole, SalesRole, StockRole, DocsRole, CenterRole):
            name = role.EVENTS.get(kind)
            if name:
                return getattr(self, name)
        return None

    def close(self) -> None:
        self.db.close()

    def process(self, event: DomainEvent) -> dict[str, Any]:
        """한 이벤트의 모든 쓰기를 원자적으로 처리하고 재전달 결과를 그대로 돌린다."""
        payload_hash = hashlib.sha256(
            _json(
                {
                    "kind": event.kind,
                    "occurred_at": _utc(event.occurred_at),
                    "payload": event.payload,
                }
            ).encode("utf-8")
        ).hexdigest()
        self.db.begin(f"{event.storefront}:{event.company_id}")
        try:
            old = self.db.execute(
                "SELECT result_json,kind,payload_hash FROM processed_events WHERE storefront=? AND company_id=? AND event_id=?",
                (event.storefront, event.company_id, event.event_id),
            ).fetchone()
            if old:
                if old["kind"] != event.kind or old["payload_hash"] != payload_hash:
                    raise RuntimeErrorCode("같은 event_id에 다른 내용이 들어왔습니다.")
                result = json.loads(old["result_json"])
                self.db.commit()
                return {**result, "duplicate": True}
            handler = self._handler(event.kind)
            if handler is None:
                raise RuntimeErrorCode(f"지원하지 않는 이벤트: {event.kind}")
            try:
                result = handler(event)
            except self.db.integrity_errors as exc:
                # DB 중복 오류를 그대로 내보내지 않고 업무 오류로 바꾼다(롤백은 아래에서).
                raise RuntimeErrorCode("이미 처리된 원본과 번호가 겹칩니다.") from exc
            result.setdefault("storefront", event.storefront)
            result.setdefault("company_id", event.company_id)
            result["duplicate"] = False
            self.db.execute(
                "INSERT INTO processed_events VALUES (?,?,?,?,?,?,?)",
                (
                    event.storefront,
                    event.company_id,
                    event.event_id,
                    event.kind,
                    payload_hash,
                    _json(result),
                    _now(),
                ),
            )
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise

    def _task(
        self,
        event: DomainEvent,
        role: str,
        kind: str,
        payload: dict,
        *,
        approval: str | None = None,
    ) -> dict:
        if role not in ROLES:
            raise RuntimeErrorCode("역할이 올바르지 않습니다.")
        status = "WAITING_APPROVAL" if approval else "DONE"
        row = self.db.execute(
            "INSERT INTO tasks(storefront,company_id,source_event_id,role,kind,status,payload_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                event.storefront,
                event.company_id,
                event.event_id,
                role,
                kind,
                status,
                _json(payload),
                _now(),
            ),
        )
        answer = {
            "task_id": row.lastrowid,
            "role": role,
            "kind": kind,
            "status": status,
        }
        if approval:
            a = self.db.execute(
                "INSERT INTO approvals(storefront,company_id,task_id,action,status) VALUES (?,?,?,?,'PENDING')",
                (event.storefront, event.company_id, row.lastrowid, approval),
            )
            answer["approval_id"] = a.lastrowid
        return answer

    # ── 비속어 제재 (2026-12-11 최종안 + 2026-12-14 사용자 결정) ──────────────────
    # 고객 도메인이 "욕설로 상담 일시정지(상담 중 욕설 3회 이상)"라고 확정한 상담만 센다. 3건이면 관리자에게 정지 후보를
    # 보이고, 관리자가 기간을 정해 승인할 때만 일시 정지한다. 정지가 승인되면 횟수는
    # 0부터 다시 센다(cycle 번호를 올려 지난 주기 상담을 분리). 자동·장기·영구 정지는 없다.

    def _pending_for(self, storefront: str, company_id: int, customer: str, action: str):
        return self.db.execute(
            "SELECT a.approval_id,a.task_id FROM approvals a JOIN tasks t ON t.task_id=a.task_id "
            "WHERE a.storefront=? AND a.company_id=? AND a.status='PENDING' AND a.action=? "
            f"AND {self.db.json_text('t.payload_json', '$.customer_ref')}=?",
            (storefront, company_id, action, customer),
        ).fetchall()

    def _cancel_approvals(self, rows) -> None:
        for row in rows:
            self.db.execute(
                "UPDATE approvals SET status='CANCELLED',decided_at=? WHERE approval_id=?",
                (_now(), row["approval_id"]),
            )
            self.db.execute(
                "UPDATE tasks SET status='CANCELLED' WHERE task_id=?", (row["task_id"],)
            )

    def decide(
        self,
        storefront: str,
        company_id: int,
        approval_id: int,
        *,
        approve: bool,
        seller_ref: str,
        duration_minutes: int | None = None,
    ) -> dict:
        """판매자 승인 기록. 외부 발송·고객 제재 실행은 호출부의 승인된 어댑터가 담당.

        역할 검사를 하지 않는다. 라우터에서는 ``bots.decide_as``(관리자만)로만 부른다.
        """
        if storefront not in ALLOWED_DOMAINS or company_id <= 0 or not seller_ref.strip():
            raise RuntimeErrorCode("판매자 또는 회사 범위가 올바르지 않습니다.")
        seller = seller_ref.strip()
        self.db.begin(f"{storefront}:{company_id}")
        try:
            row = self.db.execute(
                "SELECT * FROM approvals WHERE approval_id=? AND storefront=? AND company_id=?",
                (approval_id, storefront, company_id),
            ).fetchone()
            if not row or row["status"] != "PENDING":
                raise RuntimeErrorCode("승인 대기가 아니거나 찾을 수 없습니다.")
            if row["action"] in {"LONG_60_DAYS", "PERMANENT"}:
                raise RuntimeErrorCode("폐기된 장기·영구 정지 요청입니다.")
            payload = json.loads(
                self.db.execute(
                    "SELECT payload_json FROM tasks WHERE task_id=?", (row["task_id"],)
                ).fetchone()[0]
            )
            until = None
            if row["action"] == "TEMPORARY_SUSPENSION" and approve:
                # 묵은 후보(다른 주기·3건 미만)는 승인하지 못하게 다시 확인한다.
                state = self._sanction_state(storefront, company_id, payload["customer_ref"])
                if (
                    state is None
                    or payload.get("cycle", 0) != state["cycle"]
                    or self._active_count(
                        storefront, company_id, payload["customer_ref"], state["cycle"]
                    )
                    < 3
                ):
                    raise RuntimeErrorCode("정지 후보의 근거가 바뀌었습니다. 다시 확인해 주세요.")
                until = self._suspension_until(duration_minutes)
            if row["action"] == "APPEAL_REVIEW" and approve:
                # 재검토는 그것이 생긴 정지(같은 주기)에만 효력이 있다. 새 주기 정지는 풀지 않는다.
                state = self._sanction_state(storefront, company_id, payload["customer_ref"])
                if state is None or payload.get("cycle") != state["cycle"]:
                    raise RuntimeErrorCode(
                        "재검토 대상 정지가 이미 바뀌었습니다. 다시 확인해 주세요."
                    )
            status = "APPROVED" if approve else "REJECTED"
            self.db.execute(
                "UPDATE approvals SET status=?,decision_by=?,decided_at=? WHERE approval_id=?",
                (status, seller, _now(), approval_id),
            )
            self.db.execute("UPDATE tasks SET status=? WHERE task_id=?", (status, row["task_id"]))
            if row["action"] == "NEW_PRODUCT_TARGET" and approve:
                self.db.execute(
                    "UPDATE new_products SET target_quantity=? WHERE storefront=? AND company_id=? "
                    "AND product_ref=? AND target_approval_id=?",
                    (
                        payload["proposed_target"],
                        storefront,
                        company_id,
                        payload["product_ref"],
                        approval_id,
                    ),
                )
            if row["action"] == "TEMPORARY_SUSPENSION" and approve:
                # 사용자 결정(12-14): 정지를 승인하면 욕설 종료 횟수는 0부터 다시 센다.
                self.db.execute(
                    "UPDATE sanctions SET temporary_count=temporary_count+1,current_level='TEMPORARY',"
                    "until_at=?,cycle=cycle+1,warnings=0 "
                    "WHERE storefront=? AND company_id=? AND customer_ref=?",
                    (until, storefront, company_id, payload["customer_ref"]),
                )
                # 새 주기가 시작되면 지난 정지에 대한 재검토 대기는 낡았다.
                self._cancel_approvals(
                    self._pending_for(
                        storefront, company_id, payload["customer_ref"], "APPEAL_REVIEW"
                    )
                )
            if row["action"] == "DOCUMENT_REVIEW" and approve:
                self.db.execute(
                    "UPDATE documents SET reviewed=1 WHERE storefront=? AND company_id=? AND doc_id=?",
                    (storefront, company_id, payload["doc_id"]),
                )
            if row["action"] == "APPEAL_REVIEW" and approve:
                self.db.execute(
                    "UPDATE sanctions SET current_level='NONE',until_at=NULL,appeal=NULL "
                    "WHERE storefront=? AND company_id=? AND customer_ref=?",
                    (storefront, company_id, payload["customer_ref"]),
                )
            if row["action"] in {"TEMPORARY_SUSPENSION", "APPEAL_REVIEW"}:
                self._log_sanction(
                    storefront,
                    company_id,
                    payload["customer_ref"],
                    f"{row['action']}_{status}",
                    seller,
                    {
                        "approval_id": approval_id,
                        "duration_minutes": duration_minutes if until else None,
                        "until_at": until,
                    },
                )
            self.db.commit()
            return {"approval_id": approval_id, "status": status, "action": row["action"]}
        except Exception:
            self.db.rollback()
            raise
