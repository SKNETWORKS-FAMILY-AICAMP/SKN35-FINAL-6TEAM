"""두 도메인의 기록을 주기적으로 읽는다. 원격 쓰기·AI 호출은 없다."""

import asyncio
import logging
import os
from threading import Lock

from app.admin import departments, store
from app.admin import events as admin_events
from app.admin.intake import interior_snapshot, issues, pc_snapshot, purchases
from app.admin.intake.sources import interior, pc
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID

_lock = Lock()
log = logging.getLogger(__name__)


def poll(connection, domain, company_id, plain):
    with _lock:
        if not store.is_mysql_backend(connection):
            connection.executescript((store.SQL_DIR / "intake.sql").read_text(encoding="utf-8"))
        source = interior if domain == "interior" else pc
        reader = interior_snapshot if domain == "interior" else pc_snapshot
        counts = reader.sync(connection, company_id, plain)
        # 상담을 먼저 맞춘 뒤에 구매 확정을 가져온다(구매는 상담에 딸려 있다).
        counts |= purchases.sync(connection, domain, company_id, plain)
        departments.seed_departments(connection)
        cursor_sql = (
            "SELECT company_id,last_seen FROM admin_intake_cursor WHERE company_id=? AND storefront=?"
            if store.is_mysql_backend(connection)
            else "SELECT company_id,last_seen FROM admin_intake_cursor WHERE storefront=?"
        )
        cursor_params = (company_id, domain) if store.is_mysql_backend(connection) else (domain,)
        row = connection.execute(cursor_sql, cursor_params).fetchone()
        if row and row[0] != company_id:
            raise ValueError("수신 위치의 회사가 일치하지 않습니다.")
        positions = store.loads(row[1], {}) if row else {}
        for session in source.sessions(company_id):
            session_id = session["session_id"]
            after = int(positions.get(session_id, 0))
            # 이미 처리한 이벤트는 조회·저장하지 않는다. 실패 시 다음 실행이 이어 받는다.
            while after < int(session.get("recorded_events", 0)):
                batch = source.events(company_id, session_id, after)
                if not batch:
                    break
                with store.transaction(connection):
                    for event in batch:
                        seq = int(event["seq"])
                        payload = store.dumps({key: plain(value) for key, value in event.items()})
                        connection.execute(
                            "INSERT INTO admin_intake_events VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                            (domain, company_id, session_id, seq, payload, store.now()),
                        )
                        after = max(after, seq)
                    positions[session_id] = after
                    _save(connection, domain, company_id, positions)
        for issue in source.issues(company_id):
            mapped = connection.execute(
                "SELECT consultation_id FROM admin_team_session_map WHERE company_id=? AND session_id=?",
                (company_id, issue["session_id"]),
            ).fetchone()
            if not mapped:
                continue
            found = connection.execute(
                """SELECT t.ticket_id,t.type FROM admin_intake_issues x
                   JOIN admin_tickets t ON t.ticket_id=x.ticket_id
                   WHERE x.storefront=? AND x.company_id=? AND x.issue_id=?""",
                (domain, company_id, issue["issue_id"]),
            ).fetchone()
            if found:
                if issue["kind"] == "system_failure" and found["type"] == "INQUIRY":
                    with store.transaction(connection):
                        corrected = connection.execute(
                            """UPDATE admin_tickets SET type='ERROR' WHERE ticket_id=?
                               AND type='INQUIRY' AND classified_by='team-recorder'""",
                            (found["ticket_id"],),
                        )
                        if corrected.rowcount:
                            admin_events.append(
                                connection,
                                "ticket.classified",
                                "상담 장애를 고장·오류로 정정",
                                actor="우체부",
                                ref_kind="ticket",
                                ref_id=found["ticket_id"],
                            )
                continue  # 판매자가 바꾼 처리 상태를 원본 재조회로 덮어쓰지 않는다.
            consult_id = mapped[0]
            owner = connection.execute(
                "SELECT user_id FROM consultations WHERE consultation_id=?", (consult_id,)
            ).fetchone()
            if owner is None:
                # 팀 원본에서 상담이 사라졌다. 이 이슈 하나만 건너뛰고 나머지는 계속 받는다.
                log.warning("상담 원본이 없어 이슈를 건너뜀(%s #%s)", domain, issue["issue_id"])
                continue
            user_id = owner[0]
            kind = {"claim": "CLAIM", "error": "ERROR", "system_failure": "ERROR"}.get(
                issue["kind"], "INQUIRY"
            )
            when = plain(issue["created_at"])
            with store.transaction(connection):
                ticket = connection.execute(
                    "INSERT INTO admin_tickets(consultation_id,user_id,type,status,department_code,title,evidence,classified_by,created_at) VALUES(?,?,?,?,'CONSULT',?,'[]','team-recorder',?)",
                    (
                        consult_id,
                        user_id,
                        kind,
                        issues.TICKET_STATUS[issue["status"]],
                        str(issue["reason"] or issue["kind"])[:200],
                        when,
                    ),
                ).lastrowid
                connection.execute(
                    "INSERT INTO admin_intake_issues VALUES(?,?,?,?)",
                    (domain, company_id, issue["issue_id"], ticket),
                )
                admin_events.append(
                    connection,
                    "ticket.created",
                    "팀 상담 이슈 접수",
                    actor="우체부",
                    department="CONSULT",
                    ref_kind="ticket",
                    ref_id=ticket,
                    occurred_at=when,
                )
        with store.transaction(connection):
            _save(connection, domain, company_id, positions)
        return counts


def _save(connection, domain, company_id, positions):
    if store.is_mysql_backend(connection):
        connection.execute(
            "INSERT INTO admin_intake_cursor (company_id,storefront,last_seen,created_at) VALUES(?,?,?,?) "
            "ON CONFLICT(company_id,storefront) DO UPDATE SET last_seen=excluded.last_seen",
            (company_id, domain, store.dumps(positions), store.now()),
        )
    else:
        connection.execute(
            "INSERT INTO admin_intake_cursor VALUES(?,?,?,?) ON CONFLICT(storefront) DO UPDATE SET last_seen=excluded.last_seen",
            (domain, company_id, store.dumps(positions), store.now()),
        )


def _tick():
    from app.admin.team_mode import _plain

    failed = False
    for domain, company_id in (("pc", SHOP_COMPANY_ID), ("interior", INTERIOR_COMPANY_ID)):
        store.set_storefront(domain)
        store.set_mode("team")
        if not store.is_mysql_backend() and not store.database_path().exists():
            continue
        connection = store.connect()
        try:
            poll(connection, domain, company_id, _plain)
        except Exception as error:
            failed = True
            log.warning("어드민 우체부 갱신 실패(%s): %s", domain, type(error).__name__)
        finally:
            connection.close()
    return failed


async def run():
    if os.environ.get("ADMIN_INTAKE_POLL", "1").strip() == "0":
        log.info("어드민 우체부 자동 수집을 설정으로 끕니다.")
        return
    delay = 30
    while True:
        failed = await asyncio.to_thread(_tick)
        delay = min(delay * 2, 300) if failed else 30
        await asyncio.sleep(delay)
