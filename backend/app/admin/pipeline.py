"""상담 → 어드민 처리 흐름 (설계 6장 약속 #2·#3·#5·#6).

"추가만" 방식(2026-11-24): 팀 테이블은 팀 ERD 칼럼 그대로 쓰고, 어드민 정보는 admin_ 테이블에 둔다.

상담 시작   : 팀 consultations 저장(시연용) + admin_consultation_status(IN_PROGRESS) + consultation.started
메시지 저장 : 팀 messages 저장(시연용), 손님 메시지마다 욕설 검사 → admin_abuse_flags + abuse.flagged
상담 종료   : 상담·클레임 요약 → admin_handoffs + handoff.created (전달 데스크)
              상담·클레임 분류 → admin_tickets(부서 배정) + ticket.created / ticket.classified
결제        : 팀 quotes·quote_items 저장(시연용, 팀 칼럼 그대로) + quote.paid
팀 테이블 쓰기는 로컬 시연 DB 에서만 한다. 실제 팀 DB 에서는 팀 코드가 만든 행을 읽기만 한다.
에이전트 호출(OpenAI)은 트랜잭션 밖에서 하고, 저장만 짧은 트랜잭션으로 묶는다.
"""

from datetime import UTC, datetime, timedelta

from app.admin import abuse, agents, events, store
from app.admin.departments import department_name


def _set_consultation_status(
    connection, consultation_id: int, status: str, ended_at: str | None, when: str
) -> None:
    connection.execute(
        """INSERT INTO admin_consultation_status (consultation_id, status, ended_at, updated_at) VALUES (?, ?, ?, ?)
           ON CONFLICT (consultation_id) DO UPDATE SET status = excluded.status, ended_at = excluded.ended_at,
                                                       updated_at = excluded.updated_at""",
        (consultation_id, status, ended_at, when),
    )


def start_consultation(
    connection, user_id: int, purpose: str, requirements: dict, *, started_at: str | None = None
) -> int:
    when = started_at or store.now()
    with store.transaction(connection):
        consultation_id = connection.execute(
            "INSERT INTO consultations (user_id, purpose, requirements, created_at) VALUES (?, ?, ?, ?)",
            (user_id, purpose, store.dumps(requirements), when),
        ).lastrowid
        _set_consultation_status(connection, consultation_id, "IN_PROGRESS", None, when)
        name = connection.execute(
            "SELECT display_name FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
        events.append(
            connection,
            "consultation.started",
            f"{name} 손님 상담 시작 — {purpose}",
            actor="상담 에이전트",
            department="CONSULT",
            ref_kind="consultation",
            ref_id=consultation_id,
            occurred_at=started_at,
        )
    return consultation_id


def _consultation(connection, consultation_id: int) -> dict:
    found = store.row(
        connection.execute(
            """SELECT c.consultation_id, c.user_id, c.purpose, c.requirements, c.created_at,
                  COALESCE(s.status, 'COMPLETED') AS status, s.ended_at
           FROM consultations c LEFT JOIN admin_consultation_status s ON s.consultation_id = c.consultation_id
           WHERE c.consultation_id = ?""",
            (consultation_id,),
        )
    )
    if found is None:
        raise ValueError("상담을 찾을 수 없습니다.")
    return found


def add_message(
    connection, consultation_id: int, role: str, content: str, *, created_at: str | None = None
) -> dict:
    """메시지 저장. 손님 메시지는 욕설 검사 결과를 함께 돌려준다."""
    consultation = _consultation(connection, consultation_id)
    detection = abuse.detect(content) if role == "user" else None
    when = created_at or store.now()
    with store.transaction(connection):
        message_id = connection.execute(
            "INSERT INTO messages (consultation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (consultation_id, role, content, when),
        ).lastrowid
        if detection and detection.flagged:
            flag = connection.execute(
                """INSERT INTO admin_abuse_flags (user_id, consultation_id, message_id, kind, matched_text, score, created_at)
                   VALUES (?, ?, ?, 'PROFANITY', ?, ?, ?)""",
                (
                    consultation["user_id"],
                    consultation_id,
                    message_id,
                    detection.masked,
                    detection.score,
                    when,
                ),
            ).lastrowid
            level = "욕설 감지" if detection.confidence == "HIGH" else "욕설 의심(검토 필요)"
            events.append(
                connection,
                "abuse.flagged",
                f"{level}: {detection.masked[:40]}",
                actor="상담 에이전트",
                department="CONSULT",
                ref_kind="abuse_flag",
                ref_id=flag,
                occurred_at=created_at,
            )
    return {"message_id": message_id, "abuse": detection.__dict__ if detection else None}


def record_quote(
    connection,
    user_id: int,
    kind: str,
    items: list[dict],
    reference: str,
    *,
    paid_at: str | None = None,
    goal: dict | None = None,
) -> int:
    """결제 견적 저장 — 팀 db/paid_quotes.py 와 같은 칼럼만 쓴다."""
    total = sum(item["unit_price"] * item.get("quantity", 1) for item in items)
    when = paid_at or store.now()
    with store.transaction(connection):
        quote_id = connection.execute(
            """INSERT INTO quotes (user_id, consultation_type, payment_reference, paid_at, currency, total_amount,
                                   performance_goal_snapshot, created_at)
               VALUES (?, ?, ?, ?, 'KRW', ?, ?, ?)""",
            (user_id, kind, reference, when, total, store.dumps(goal or {}), when),
        ).lastrowid
        connection.executemany(
            """INSERT INTO quote_items (quote_id, part_id, part_name_snapshot, quantity, unit_price,
                                        configuration, selection_basis)
               VALUES (?, ?, ?, ?, ?, '{}', '{}')""",
            [
                (quote_id, i["part_id"], i["name"], i.get("quantity", 1), i["unit_price"])
                for i in items
            ],
        )
        events.append(
            connection,
            "quote.paid",
            f"결제 견적 {total:,}원 ({len(items)}개 부품)",
            actor="상담 에이전트",
            department="SALES",
            ref_kind="quote",
            ref_id=quote_id,
            occurred_at=paid_at,
        )
    return quote_id


def quote_for(connection, consultation: dict, until: str) -> dict | None:
    """팀 quotes 에는 상담 ID 가 없다. 같은 손님이 상담 종료 전 30일 안에 결제한 가장 최근 견적을 함께 넘긴다
    (이번 상담에서 결제했거나, 며칠 전 산 부품의 AS 문의인 경우)."""
    since = datetime.fromisoformat(consultation["created_at"].replace("Z", "+00:00")) - timedelta(
        days=30
    )
    return store.row(
        connection.execute(
            """SELECT quote_id, payment_reference, total_amount, consultation_type FROM quotes
           WHERE user_id = ? AND paid_at >= ? AND paid_at <= ? ORDER BY paid_at DESC LIMIT 1""",
            (
                consultation["user_id"],
                since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                until,
            ),
        )
    )


def finish_consultation(connection, consultation_id: int, *, ended_at: str | None = None) -> dict:
    """상담을 끝내고 전달·분류 에이전트를 돌린다. 만든 handoff·ticket 번호를 돌려준다."""
    consultation = _consultation(connection, consultation_id)
    consultation["requirements"] = store.loads(consultation["requirements"], {})
    messages = store.rows(
        connection.execute(
            "SELECT role, content FROM messages WHERE consultation_id = ? ORDER BY message_id",
            (consultation_id,),
        )
    )
    when = ended_at or store.now()
    quote = quote_for(connection, consultation, when)
    if quote:
        quote["total_amount"] = int(quote["total_amount"])
        quote.pop("quote_id")

    handoff, made_by = agents.handoff_agent(consultation, messages, quote)
    handoff_core = {
        k: handoff[k]
        for k in ("summary", "customer_request", "check_points", "sentiment", "needs_human")
    }

    with store.transaction(connection):
        handoff_id = connection.execute(
            """INSERT INTO admin_handoffs (consultation_id, user_id, summary, customer_request, result_snapshot,
                                           check_points, created_by_agent, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                consultation_id,
                consultation["user_id"],
                handoff["summary"],
                handoff["customer_request"],
                store.dumps(
                    {
                        "quote": quote,
                        "sentiment": handoff["sentiment"],
                        "needs_human": handoff["needs_human"],
                    }
                ),
                store.dumps(handoff["check_points"]),
                made_by,
                when,
            ),
        ).lastrowid
        status = "HANDED_OFF" if handoff["needs_human"] else "COMPLETED"
        _set_consultation_status(connection, consultation_id, status, when, when)
        events.append(
            connection,
            "consultation.ended",
            f"상담 종료 — {consultation['purpose']}",
            actor="상담 에이전트",
            department="CONSULT",
            ref_kind="consultation",
            ref_id=consultation_id,
            occurred_at=ended_at,
        )
        events.append(
            connection,
            "handoff.created",
            f"전달 요약 작성: {handoff['customer_request'][:40]}",
            actor="상담·클레임 요약",
            department="CONSULT",
            ref_kind="handoff",
            ref_id=handoff_id,
            occurred_at=ended_at,
        )
        ticket_id = connection.execute(
            """INSERT INTO admin_tickets (handoff_id, consultation_id, user_id, type, status, title, evidence, created_at)
               VALUES (?, ?, ?, 'INQUIRY', 'NEW', ?, '[]', ?)""",
            (
                handoff_id,
                consultation_id,
                consultation["user_id"],
                handoff["customer_request"][:40],
                when,
            ),
        ).lastrowid
        connection.execute(
            """INSERT INTO admin_ticket_logs (ticket_id, actor_type, actor_name, action, memo, created_at)
               VALUES (?, 'AGENT', '상담·클레임 요약', 'CREATED', ?, ?)""",
            (ticket_id, handoff["summary"][:200], when),
        )
        events.append(
            connection,
            "ticket.created",
            f"새 이슈 #{ticket_id} 접수",
            actor="상담·클레임 요약",
            department="CONSULT",
            ref_kind="ticket",
            ref_id=ticket_id,
            occurred_at=ended_at,
        )

    triage, cited, triaged_by = agents.triage_agent(connection, handoff_core)
    with store.transaction(connection):
        connection.execute(
            """UPDATE admin_tickets SET type = ?, status = 'CLASSIFIED', priority = ?, department_code = ?, title = ?,
                      suggestion = ?, evidence = ?, classified_by = ? WHERE ticket_id = ?""",
            (
                triage["type"],
                triage["priority"],
                triage["department"],
                triage["title"],
                triage["suggestion"],
                store.dumps(cited),
                triaged_by,
                ticket_id,
            ),
        )
        team = department_name(connection, triage["department"])
        connection.execute(
            """INSERT INTO admin_ticket_logs (ticket_id, actor_type, actor_name, action, memo, created_at)
               VALUES (?, 'AGENT', '상담·클레임 분류', 'CLASSIFIED', ?, ?)""",
            (ticket_id, f"{triage['type']} · {team} · {triage['priority']}", when),
        )
        events.append(
            connection,
            "ticket.classified",
            f"#{ticket_id} {triage['type']} → {team} ({triage['priority']})",
            actor="상담·클레임 분류",
            department=triage["department"],
            ref_kind="ticket",
            ref_id=ticket_id,
            occurred_at=ended_at,
        )
    return {
        "handoff_id": handoff_id,
        "ticket_id": ticket_id,
        "handoff_by": made_by,
        "triage_by": triaged_by,
        "triage": triage,
    }
