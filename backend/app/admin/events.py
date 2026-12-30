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
    # 고객 관리 에이전트의 재검수 (2026-12-30): 제한 검토로 올리지 않은 경우에도 남긴다
    "abuse.reviewed",
    "quote.paid",
    "customer.blocked",
    "customer.unblocked",
    "document.indexed",
    "policy.updated",
    "staff.updated",
    # 재고 관리 작업도 작업 로그에 남긴다 (2026-12-30 사용자 지시)
    "stock.registered",
    "stock.updated",
    "stock.paused",
    "stock.received",
    "stock.rejected",
    "stock.dropped",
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


def _first_day(days: int) -> str:
    """오늘(KST)을 포함해 days 일 전의 날짜. 기록은 KST 문자열로 들어 있다."""
    from datetime import datetime, timedelta, timezone

    kst = datetime.now(timezone(timedelta(hours=9)))
    return (kst - timedelta(days=days - 1)).strftime("%Y-%m-%d")


def in_days(connection, days: int, type_: str = "", limit: int = 500) -> list[dict]:
    """최근 며칠치 작업 로그 (2026-12-30 사용자 요청: 실행 기록 → 작업 로그).

    days 가 0 이면 기간을 가리지 않는다. 날짜는 KST 하루 경계로 자른다.
    PC 하드웨어와 인테리어는 DB 자체가 달라, 지금 보고 있는 쪽 기록만 나온다.
    """
    where, args = [], []
    if days > 0:
        first = _first_day(days)
        where.append("occurred_at >= ?")
        args.append(first)
    if type_:
        where.append("type = ?")
        args.append(type_)
    sql = f"SELECT {_COLUMNS} FROM admin_events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    args.append(limit)
    return store.rows(connection.execute(sql + " ORDER BY seq DESC LIMIT ?", tuple(args)))


def between(connection, since: str, until: str, type_: str = "", limit: int = 500) -> list[dict]:
    """고른 두 날짜 사이의 작업 로그 (2026-12-30 사용자 요청: 기간 직접 설정).

    since·until 은 'YYYY-MM-DD' 이고 양끝을 모두 넣는다. 기록은 KST 문자열이라
    글자 비교로 자른다. 한쪽을 비우면 그쪽은 가리지 않는다.
    """
    where = ["1 = 1"]
    args: list = []
    if since:
        where.append("occurred_at >= ?")
        args.append(since)
    if until:
        where.append("occurred_at < ?")
        args.append(_next_day(until))
    if type_:
        where.append("type = ?")
        args.append(type_)
    args.append(max(1, min(limit, 2000)))
    rows = connection.execute(
        f"""SELECT seq, type, actor, department_code, ref_kind, ref_id, message, occurred_at
              FROM admin_events WHERE {" AND ".join(where)}
             ORDER BY seq DESC LIMIT ?""",
        tuple(args),
    ).fetchall()
    return [dict(r) for r in rows]


def _next_day(day: str) -> str:
    """'YYYY-MM-DD' 의 다음 날. 끝 날짜를 하루 통째로 넣으려고 쓴다."""
    from datetime import date, timedelta

    try:
        y, m, d = (int(x) for x in day.split("-"))
        return (date(y, m, d) + timedelta(days=1)).isoformat()
    except ValueError, TypeError:
        return day


def day_counts(connection, days: int = 30) -> list[dict]:
    """날짜별 건수. 화면의 날짜 고르개에 쓴다."""
    first = _first_day(days)
    return store.rows(
        connection.execute(
            """SELECT SUBSTR(occurred_at, 1, 10) AS day, COUNT(*) AS count
                 FROM admin_events WHERE occurred_at >= ?
                GROUP BY day ORDER BY day DESC""",
            (first,),
        )
    )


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
