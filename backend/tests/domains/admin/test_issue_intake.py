import os
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from mysql.connector import OperationalError

from app.admin import service, store
from app.admin.intake import issues, poller, purchases
from app.admin.security import current_staff, get_db
from app.admin.server import build
from app.db.connection import get_connection

STAFF = {"role": "ADMIN", "user_id": 1, "display_name": "시험 관리자"}


@pytest.fixture(params=["pc", "interior"])
def intake(request, tmp_path, monkeypatch):
    domain = request.param
    monkeypatch.setattr(store, "current_storefront", lambda: domain)
    monkeypatch.setattr(store, "current_mode", lambda: "team")
    company = store.current_company_id()
    snapshot = poller.interior_snapshot if domain == "interior" else poller.pc_snapshot
    source = poller.interior if domain == "interior" else poller.pc
    records = [
        dict(
            issue_id=1,
            session_id="s",
            kind="system_failure",
            status="received",
            reason="시험 상담 실패",
            created_at=store.now(),
        )
    ]
    monkeypatch.setattr(snapshot, "sync", lambda *_: {})
    # 이 시험은 이슈 수집만 본다. 구매 수집은 팀 부품 DB 를 직접 열기 때문에
    # .env 가 없는 CI 에서 터진다. 구매 수집은 test_purchase_intake.py 가 본다.
    monkeypatch.setattr(purchases, "sync", lambda *_: {})
    monkeypatch.setattr(source, "sessions", lambda _: [])
    monkeypatch.setattr(source, "issues", lambda _: records)
    with closing(store.connect(tmp_path / "team.sqlite3")) as db:
        store.init_schema(db)
        db.execute("INSERT INTO users VALUES (21,'시험 고객',?)", (store.now(),))
        db.execute(
            "INSERT INTO consultations(consultation_id,user_id,purpose,requirements,created_at) VALUES (7,21,'시험','{}',?)",
            (store.now(),),
        )
        db.execute(
            "CREATE TABLE admin_team_session_map(company_id INT,session_id TEXT,consultation_id INT)"
        )
        db.execute("INSERT INTO admin_team_session_map VALUES (?,'s',7)", (company,))
        db.execute(
            """INSERT INTO admin_staff(login_id,password_hash,display_name,role,created_at)
               VALUES ('test-admin','!','시험 관리자','ADMIN',?)""",
            (store.now(),),
        )

        def collect():
            poller.poll(db, domain, company, lambda value: value)
            return service.tickets(db, STAFF)

        yield db, records, collect


def test_repeated_intake_preserves_resolution_and_new_issue_gets_new_ticket(intake, monkeypatch):
    db, records, collect = intake
    (ticket,) = collect()
    assert (ticket["type"], ticket["status"]) == ("ERROR", "NEW")
    ticket_id = ticket["ticket_id"]
    assert collect() == [ticket]
    changes = []

    def sync(connection, key, previous, status):
        changes.append((key, previous, status))
        records[0]["status"] = issues.SOURCE_STATUS[status]

    monkeypatch.setattr(issues, "sync_status", sync)
    service.update_ticket(db, STAFF, ticket_id, {"status": "CLASSIFIED"})
    service.update_ticket(db, STAFF, ticket_id, {"status": "IN_PROGRESS", "assignee_id": 1})
    saved = service.update_ticket(db, STAFF, ticket_id, {"status": "DONE", "memo": "시험 완료"})
    assert changes == [
        (ticket_id, "NEW", "CLASSIFIED"),
        (ticket_id, "CLASSIFIED", "IN_PROGRESS"),
        (ticket_id, "IN_PROGRESS", "DONE"),
    ]
    assert records[0]["status"] == "done"
    assert saved["ticket"]["closed_at"] and saved["ticket"]["assignee_id"] == 1
    assert saved["logs"][-1]["memo"].endswith("시험 완료")
    db.execute("UPDATE admin_tickets SET type='INQUIRY' WHERE ticket_id=?", (ticket_id,))
    assert collect() == [saved["ticket"]]
    records.append({**records[0], "issue_id": 2, "status": "received"})
    new, old = collect()
    assert new["ticket_id"] != ticket_id and new["status"] == "NEW"
    assert old == saved["ticket"]
    assert collect() == [new, old]
    assert service.ticket_detail(db, STAFF, ticket_id) == saved


def test_ticket_update_rolls_back_on_bad_scope_conflict_or_outage(intake, monkeypatch):
    db, records, collect = intake
    records[0].update(kind="claim", status="working")
    (ticket,) = collect()
    assert (ticket["type"], ticket["status"]) == ("CLAIM", "IN_PROGRESS")
    key = ticket["ticket_id"]
    app = build()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_staff] = lambda: STAFF
    client = TestClient(app)

    def patch(status):
        return client.patch(f"/api/admin/tickets/{key}", json={"status": status, "memo": "시험"})

    def unavailable():
        raise OperationalError("시험 장애")

    # 앞의 검사가 하나라도 빠져도 실제 팀 DB로 나가지 않게 처음부터 연결을 막는다
    monkeypatch.setattr(issues, "get_pooled_connection", unavailable)
    assert patch("NEW").status_code == 409
    db.execute("UPDATE admin_intake_issues SET company_id=company_id+1")
    assert patch("DONE").status_code == 409
    db.execute("UPDATE admin_intake_issues SET company_id=company_id-1")
    assert patch("DONE").status_code == 503
    assert service.ticket_detail(db, STAFF, key)["logs"] == []
    assert db.execute("SELECT COUNT(*) FROM admin_events").fetchone()[0] == 1
    assert collect() == [ticket]


@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS") != "1", reason="MySQL 임시 이슈 테이블 검사")
def test_original_status_is_scoped_and_retryable(intake, monkeypatch):
    db, _, collect = intake
    (ticket,) = collect()
    key = ticket["ticket_id"]
    schema = "buildwise_interior" if store.current_storefront() == "interior" else "dev_database"
    company = store.current_company_id()
    with closing(get_connection()) as conn, conn.cursor() as cur:
        cur.execute(
            f"CREATE TEMPORARY TABLE {schema}.issues (company_id BIGINT, session_id TEXT,"
            "issue_id INT,status TEXT,assignee_id INT)"
        )
        cur.execute(
            f"INSERT INTO {schema}.issues VALUES (%s,'s',1,'received',11),"
            "(%s,'s',1,'received',12),(%s,'other',1,'received',13)",
            (company, company + 1, company),
        )
        source = SimpleNamespace(cursor=conn.cursor, commit=conn.commit, close=lambda: None)
        monkeypatch.setattr(issues, "get_pooled_connection", lambda: source)
        service.update_ticket(db, STAFF, key, {"status": "CLASSIFIED"})
        # 원본이 먼저 반영된 후 로컬 커밋만 실패한 경우 같은 요청으로 복구할 수 있다.
        issues.sync_status(db, key, "CLASSIFIED", "IN_PROGRESS")
        with pytest.raises(issues.IssueConflict):
            service.update_ticket(db, STAFF, key, {"status": "DONE"})
        service.update_ticket(db, STAFF, key, {"status": "IN_PROGRESS"})
        done = service.update_ticket(db, STAFF, key, {"status": "DONE"})
        # 이전 버전에서 관리자만 완료한 상황을 재현한다.
        cur.execute(
            f"UPDATE {schema}.issues SET status='received' WHERE company_id=%s AND session_id='s'",
            (company,),
        )
        assert service.update_ticket(db, STAFF, key, {"status": "DONE"}) == done
        assert service.update_ticket(db, STAFF, key, {"status": "DONE"}) == done
        cur.execute(f"SELECT status,assignee_id FROM {schema}.issues ORDER BY assignee_id")
        assert cur.fetchall() == [("done", 11), ("received", 12), ("received", 13)]
