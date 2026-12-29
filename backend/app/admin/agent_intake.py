"""어드민 기록 → 5역할 에이전트 우체부 (설계 08 2장 "코드 우체부 → 업무 전달함").

어드민 서버가 이미 읽어 둔 상담·결제 기록(store 연결)을 서버 자격으로 다시 읽어
agent_runtime.IntakeBridge 로 넘긴다. 요청 본문은 믿지 않는다.

- 결제된 견적 → purchase_requested(sale.recorded): 판매 집계만, 재고는 바꾸지 않는다(12-18 결정).
- 끝난 상담(COMPLETED·HANDED_OFF) → consult_completed(consult.summary).
- 욕설로 멈춘 상담은 고객 도메인이 사건을 만들어야 하므로 여기서 만들지 않는다(12-14 결정).
- 같은 사건 번호는 실행기가 한 번만 처리한다. 읽기는 최근 MAX_ROWS 건, THROTTLE 초에 한 번.
- AI 호출 없음. 팀 표에 쓰지 않는다.
"""

import time
from typing import Any

from app.admin import store
from app.admin.agent_runtime import AgentRuntime, RuntimeErrorCode
from app.admin.agent_runtime.integration import IntakeBridge, SourceFact

MAX_ROWS = 200
THROTTLE_SECONDS = 60
_last_run: dict[tuple[str, str, int], float] = {}


class AdminRecordSource:
    """미리 읽은 어드민 기록을 TrustedSource 로 내어 준다(서버가 읽은 값만 담는다)."""

    def __init__(self) -> None:
        self.facts: dict[tuple[str, str], SourceFact] = {}

    def add(self, fact: SourceFact) -> None:
        self.facts[(fact.kind, fact.source_id)] = fact

    def get_fact(
        self, storefront: str, company_id: int, kind: str, source_id: str
    ) -> SourceFact | None:
        fact = self.facts.get((kind, source_id))
        if fact is None or fact.storefront != storefront or fact.company_id != company_id:
            return None
        return fact


def _rows(db, sql: str, params: tuple = ()) -> list[dict]:
    try:
        return store.rows(db.execute(sql, params))
    except Exception:  # 이 도메인에 표가 없으면(가구 등) 건너뛴다
        return []


def _read(db, storefront: str, company_id: int) -> AdminRecordSource:
    source = AdminRecordSource()
    quotes = _rows(
        db,
        "SELECT quote_id, user_id, paid_at, created_at FROM quotes "
        "WHERE paid_at IS NOT NULL ORDER BY quote_id DESC LIMIT ?",
        (MAX_ROWS,),
    )
    for quote in quotes:
        lines = _rows(
            db,
            "SELECT part_id, quantity, unit_price FROM quote_items WHERE quote_id = ?",
            (quote["quote_id"],),
        )
        items = [
            {
                "product_ref": str(line["part_id"]),
                "quantity": int(line["quantity"]),
                "amount": round(float(line["unit_price"] or 0) * int(line["quantity"])),
            }
            for line in lines
            if line["part_id"] is not None and int(line["quantity"] or 0) > 0
        ]
        if not items:
            continue
        source_id = f"quote-{quote['quote_id']}"
        source.add(
            SourceFact(
                source_id=source_id,
                storefront=storefront,
                company_id=company_id,
                event_id=f"admin-{source_id}",
                occurred_at=str(quote["paid_at"] or quote["created_at"]),
                kind="purchase_requested",
                status="REQUESTED",
                payload={"customer_ref": f"user-{quote['user_id']}", "items": items},
            )
        )
    consults = _rows(
        db,
        "SELECT s.consultation_id, s.ended_at, s.updated_at, h.summary "
        "FROM admin_consultation_status s "
        "LEFT JOIN admin_handoffs h ON h.consultation_id = s.consultation_id "
        "WHERE s.status IN ('COMPLETED', 'HANDED_OFF') "
        "ORDER BY s.consultation_id DESC LIMIT ?",
        (MAX_ROWS,),
    )
    for consult in consults:
        source_id = f"consult-{consult['consultation_id']}"
        payload: dict[str, Any] = {}
        if consult.get("summary"):
            payload["summary"] = str(consult["summary"])[:400]
        source.add(
            SourceFact(
                source_id=source_id,
                storefront=storefront,
                company_id=company_id,
                event_id=f"admin-{source_id}",
                occurred_at=str(consult["ended_at"] or consult["updated_at"]),
                kind="consult_completed",
                status="COMPLETED",
                payload=payload,
            )
        )
    return source


def sync(db, runtime: AgentRuntime, storefront: str, company_id: int) -> dict[str, int]:
    """어드민 기록을 실행기로 보낸다. 같은 범위는 THROTTLE 초에 한 번만 읽는다."""
    key = (store.current_mode(), storefront, company_id)
    now = time.monotonic()
    if now - _last_run.get(key, -THROTTLE_SECONDS) < THROTTLE_SECONDS:
        return {"sent": 0, "skipped": 0, "throttled": 1}
    _last_run[key] = now
    source = _read(db, storefront, company_id)
    bridge = IntakeBridge(source, runtime)
    sent = skipped = 0
    for fact in source.facts.values():
        try:
            bridge.ingest(
                storefront=storefront,
                company_id=company_id,
                kind=fact.kind,
                source_id=fact.source_id,
            )
            sent += 1
        except RuntimeErrorCode:
            skipped += 1  # 형식이 맞지 않는 기록은 넘기지 않는다(근거 부족)
    return {"sent": sent, "skipped": skipped, "throttled": 0}
