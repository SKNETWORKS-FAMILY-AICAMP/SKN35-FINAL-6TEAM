"""어드민 실시간 이벤트 (설계 8장).

예전 Mock 앱 규칙을 그대로 쓴다: 순번(seq)은 빈틈없이 1씩 늘고,
구독자는 받은 번호 다음부터만 받는다. 회사가 빌드와이즈 하나라 순번도 하나다(admin_events).
"""

import asyncio
import json

from app.admin import store

# 센터장 브리핑 글. 부서 소식이 아니라서 최근 소식(recent)에는 넣지 않는다
BRIEFING_TYPE = "center.briefing"

EVENT_TYPES = {
    BRIEFING_TYPE,
    "consultation.started",
    "consultation.ended",
    "handoff.created",
    "ticket.created",
    "ticket.classified",
    "ticket.updated",
    "abuse.flagged",
    "abuse.dismissed",
    "quote.paid",
    "customer.blocked",
    "customer.unblocked",
    "document.indexed",
    "policy.updated",
    "staff.updated",
}


def append(
    connection,
    type_: str,
    message: str,
    *,
    actor: str,
    department: str | None = None,
    ref_kind: str | None = None,
    ref_id: int | None = None,
    occurred_at: str | None = None,
) -> dict:
    """호출자가 연 트랜잭션 안에서 다음 순번을 잡는다. occurred_at 은 과거 기록 시드용."""
    if type_ not in EVENT_TYPES:
        raise ValueError(f"알 수 없는 이벤트 유형: {type_}")
    seq = connection.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM admin_events").fetchone()[0]
    occurred = occurred_at or store.now()
    connection.execute(
        """
        INSERT INTO admin_events (seq, type, actor, department_code, ref_kind, ref_id, message, occurred_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (seq, type_, actor, department, ref_kind, ref_id, message, occurred),
    )
    return {
        "event_id": seq,
        "seq": seq,
        "type": type_,
        "actor": actor,
        "department": department,
        "ref_kind": ref_kind,
        "ref_id": ref_id,
        "message": message,
        "occurred_at": occurred,
    }


_COLUMNS = "seq AS event_id, seq, type, actor, department_code AS department, ref_kind, ref_id, message, occurred_at"


def after(connection, seq: int, limit: int = 200) -> list[dict]:
    return store.rows(
        connection.execute(
            f"SELECT {_COLUMNS} FROM admin_events WHERE seq > ? ORDER BY seq LIMIT ?", (seq, limit)
        )
    )


def recent(connection, limit: int = 30) -> list[dict]:
    found = store.rows(
        connection.execute(
            f"SELECT {_COLUMNS} FROM admin_events WHERE type != ? ORDER BY seq DESC LIMIT ?",
            (BRIEFING_TYPE, limit),
        )
    )
    return list(reversed(found))


def last_seq(connection) -> int:
    return connection.execute("SELECT COALESCE(MAX(seq), 0) FROM admin_events").fetchone()[0]


async def stream(start_after: int, is_disconnected, poll_seconds: float = 1.0):
    """SSE 본문. 새 연결은 짧게 열고 닫아 SQLite 잠금을 오래 잡지 않는다."""
    last = start_after
    yield "retry: 3000\n\n"
    idle = 0
    while not await is_disconnected():
        connection = store.connect()
        try:
            batch = after(connection, last)
        finally:
            connection.close()
        for event in batch:
            last = event["seq"]
            data = json.dumps(event, ensure_ascii=False)
            yield f"id: {last}\nevent: {event['type']}\ndata: {data}\n\n"
        idle = 0 if batch else idle + 1
        if idle and idle % 15 == 0:
            yield ": keep-alive\n\n"
        await asyncio.sleep(poll_seconds)
