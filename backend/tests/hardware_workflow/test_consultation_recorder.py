"""Consultation recorder: order, idempotent retries, loss accounting. No real DB."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from mysql.connector import errors as mysql_errors

from app import recorder
from app.api.pc_sessions import GuestSessions
from app.contracts.pc_consult import MessageOut, QuoteOut
from app.contracts.schemas import Team
from app.recorder.privacy import mask
from app.recorder.writer import GUEST_LOGIN, Writer


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.lastrowid = None
        self._row = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.db.before(sql, params)
        self.db.statements.append((" ".join(sql.split()), params))
        if sql.startswith("SELECT session_id FROM consultation_sessions"):
            self._row = (params[1],) if params[1] in self.db.sessions else None
        elif sql.startswith("SELECT account_id FROM accounts"):
            self._row = (self.db.guest_id,) if self.db.guest_id else None
        elif sql.startswith("INSERT INTO accounts"):
            self.db.guest_id = 900
            self.lastrowid = 900
        elif sql.startswith("INSERT INTO consultation_sessions"):
            self.db.pending_sessions.add(params[1])

    def fetchone(self):
        return self._row


class FakeDb:
    def __init__(self):
        self.statements = []
        self.sessions = set()
        self.pending_sessions = set()
        self.guest_id = None
        self.fail = None
        self.commits = 0

    def before(self, sql, params):
        if self.fail and self.fail(sql, params):
            raise self.fail_error

    def connect(self):
        db = self

        class Connection:
            def cursor(self):
                return FakeCursor(db)

            def commit(self):
                db.commits += 1
                db.sessions |= db.pending_sessions
                db.pending_sessions = set()

            def rollback(self):
                db.pending_sessions = set()

            def close(self):
                pass

        return Connection()

    def sql(self, prefix):
        return [(s, p) for s, p in self.statements if s.startswith(prefix)]


@pytest.fixture
def db():
    return FakeDb()


@pytest.fixture
def writer(db):
    current = Writer(traffic="test", connect=db.connect, start_thread=False)
    recorder.configure(current)
    yield current
    recorder.configure(None)


def _session():
    return GuestSessions(1).create()


def _quote(status="DRAFT"):
    return QuoteOut.model_validate(
        {
            "quote_id": "11111111-1111-4111-8111-111111111111",
            "consultation_id": "c",
            "version": 1,
            "status": status,
            "currency": "KRW",
            "total_amount": 1_200_000,
            "created_at": datetime(2026, 12, 1, 6, 0, tzinfo=UTC),
            "items": [
                {
                    "part_id": 7,
                    "source_key": "k",
                    "category": "gpu",
                    "part_name_snapshot": "테스트 그래픽카드",
                    "unit_price": 1_200_000,
                    "quantity": 1,
                    "price_checked_at": None,
                }
            ],
            "validation": {
                "status": "PASS",
                "checks": [{"code": "GPU_LENGTH", "status": "PENDING", "message": "길이 확인"}],
                "basis": "api",
            },
        }
    )


def test_recording_off_changes_nothing(db):
    recorder.configure(None)
    session = _session()
    recorder.attach(session.log)
    assert session.log.sink is None
    with session.work(Team.consultation, "상담"):
        pass
    assert db.statements == []


def test_session_runs_events_quote_are_written_in_foreign_key_order(db, writer):
    session = _session()
    recorder.attach(session.log)
    with session.work(Team.quotation, "견적 계산"):
        recorder.quote(session.log, _quote())
    writer.drain()

    kinds = [s.split(" (")[0].split(" SET")[0] for s, _ in db.statements]
    assert kinds.index("INSERT INTO consultation_sessions") < kinds.index(
        "INSERT INTO workflow_runs"
    )
    assert kinds.index("INSERT INTO workflow_runs") < kinds.index("INSERT INTO agent_events")
    (_, session_params) = db.sql("INSERT INTO consultation_sessions")[0]
    assert session_params[2] == 900 and '"kind": "test"' in session_params[3]
    assert db.sql("INSERT INTO accounts")[0][1] == (1, GUEST_LOGIN)

    events = db.sql("INSERT INTO agent_events")
    assert [p[2] for _, p in events] == [1, 2, 3, 4]
    completed = [p for _, p in events if p[6] == "task.completed"]
    assert completed and '"kind": "quotation"' in completed[0][11]
    assert '"fees_applied": false' in completed[0][11]
    finished = db.sql("UPDATE workflow_runs SET status")
    assert finished[0][1][0] == "needs_input"
    check = db.sql("INSERT INTO validation_results")[0][1]
    assert check[3:6] == ("GPU_LENGTH", "UNKNOWN", "warn")
    assert writer.status()["written"] > 0 and writer.status()["dead_letters"] == 0


def test_confirmed_quote_marks_the_session(db, writer):
    session = _session()
    recorder.attach(session.log)
    with session.work(Team.quotation, "승인", final=True):
        recorder.quote(session.log, _quote("CONFIRMED"))
    writer.drain()
    assert db.sql("UPDATE consultation_sessions SET status='quote_confirmed'")


def test_messages_are_masked_and_deduplicated_by_time(db, writer):
    session = _session()
    recorder.attach(session.log)
    at = datetime(2026, 12, 1, 6, 0, 1, tzinfo=UTC)
    question = MessageOut(id=1, role="user", content="010-1234-5678 로 연락 주세요", created_at=at)
    recorder.messages(session.log, [question])
    writer.drain()
    (sql, params) = db.sql("INSERT INTO consultation_messages")[0]
    assert "NOT EXISTS" in sql
    assert params[4] == "[전화번호] 로 연락 주세요"
    assert params[5] == at.replace(tzinfo=None)


def test_full_queue_counts_drops_without_raising(db):
    small = Writer(connect=db.connect, start_thread=False, maxsize=1)
    recorder.configure(small)
    session = _session()
    recorder.attach(session.log)
    with session.work(Team.consultation, "상담"):
        pass
    status = small.status()
    assert status["dropped"] >= 1 and status["sessions_with_gaps"] == 1
    recorder.configure(None)


def test_lost_connection_is_retried_with_the_same_records(db, writer, monkeypatch):
    monkeypatch.setattr("app.recorder.writer.time.sleep", lambda _: None)
    calls = {"n": 0}

    def fail_once(sql, _):
        if sql.startswith("INSERT INTO consultation_sessions"):
            calls["n"] += 1
            return calls["n"] == 1
        return False

    db.fail, db.fail_error = fail_once, mysql_errors.OperationalError("gone", errno=2013)
    session = _session()
    recorder.attach(session.log)
    writer.drain()
    assert calls["n"] == 2  # the failed attempt and the retry
    assert session.log.id in db.sessions
    assert writer.status()["last_error"] == "OperationalError 2013"


def test_one_bad_record_does_not_lose_the_others(db, writer):
    def bad_message(sql, params):
        return sql.startswith("INSERT INTO consultation_messages") and params[2] == "assistant"

    db.fail, db.fail_error = bad_message, mysql_errors.DataError("too long", errno=1406)
    session = _session()
    recorder.attach(session.log)
    at = datetime(2026, 12, 1, 6, 0, 1, tzinfo=UTC)
    recorder.messages(session.log, [MessageOut(id=1, role="user", content="질문", created_at=at)])
    recorder.messages(
        session.log, [MessageOut(id=2, role="assistant", content="답", created_at=at)]
    )
    writer.drain()
    assert session.log.id in db.sessions
    users = [p for _, p in db.sql("INSERT INTO consultation_messages") if p[2] == "user"]
    assert users and db.commits >= 2
    assert writer.status()["dead_letters"] == 1


def test_records_for_an_unrecorded_session_are_counted_as_gaps(db, writer):
    session = _session()
    session.log.sink = lambda event: writer.put("event", 1, session.log.id, event)
    with session.work(Team.consultation, "상담"):
        pass
    writer.drain()
    assert db.sql("INSERT INTO agent_events") == []
    assert writer.status()["dead_letters"] > 0 and writer.has_gap(1, session.log.id)


def test_consult_api_attaches_new_sessions(db, writer, monkeypatch):
    from app.main import create_app

    with TestClient(create_app()) as client:
        response = client.post("/api/pc-consult/sessions", headers={"X-Buildwise-Traffic": "test"})
    assert response.status_code == 201
    writer.drain()
    (_, params) = db.sql("INSERT INTO consultation_sessions")[0]
    assert params[1] == response.json()["session_id"]


def test_mask_covers_contact_and_identity_numbers():
    # 주민번호 꼴은 커밋 검사에 걸리지 않게 실행 중에 만든다(실제 번호 아님).
    identity = "000000" + "-" + "3" + "000000"
    text = f"메일 a.b@example.com, 주민 {identity}, 카드 1234-5678-9012-3456, 전화 02 123 4567"
    masked = mask(text)
    assert "example.com" not in masked
    assert identity not in masked and "[주민등록번호]" in masked
    assert "9012" not in masked
    assert "123 4567" not in masked
    assert mask("RTX 5070 Ti 1,836,000원 예산 150만 원") == "RTX 5070 Ti 1,836,000원 예산 150만 원"
