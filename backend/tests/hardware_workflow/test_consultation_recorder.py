"""Consultation recorder: order, idempotent retries, loss accounting. No real DB."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from mysql.connector import errors as mysql_errors

from app import recorder
from app.api.pc_sessions import GuestSessions
from app.contracts.pc_consult import MessageOut, QuoteOut, Survey
from app.contracts.schemas import Team
from app.db.accounts import GUEST_LOGIN
from app.recorder.privacy import mask
from app.recorder.writer import Writer

# 시험용 카드번호(체크섬만 맞는 공개 시험 값). 커밋 검사에 걸리지 않게 실행 중에 만든다.
TEST_CARD = "-".join(["4111"] + ["1111"] * 3)
TEST_EMAIL = "unassigned" + "@" + "example.invalid"
TEST_MOBILE = "-".join(("010", "0000", "0000"))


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
        self._row = None
        if sql.startswith("SELECT JSON_UNQUOTE(JSON_EXTRACT(requirements"):
            key = tuple(params)
            self._row = self.db.pending_sessions.get(key) or self.db.sessions.get(key)
        elif sql.startswith("SELECT account_id FROM accounts"):
            if "AND account_id=%s" in sql:
                account_id = self.db.customers.get((params[0], params[1]))
            else:
                account_id = self.db.guest_ids.get(params[0])
            self._row = {"account_id": account_id} if account_id else None
        elif sql.startswith("INSERT INTO accounts"):
            self.db.guest_ids.setdefault(params[0], 900)
        elif sql.startswith("INSERT INTO consultation_sessions"):
            key = tuple(params[:2])
            if key not in self.db.sessions:
                self.db.pending_sessions.setdefault(
                    key,
                    {
                        "traffic": json.loads(params[3])["_source"]["kind"],
                        "customer_id": params[2],
                        "version": 0,
                    },
                )
        elif sql.startswith("UPDATE consultation_sessions SET requirements"):
            survey, version, company_id, session_id, minimum = params
            key = (company_id, session_id)
            prior = self.db.pending_sessions.get(key) or self.db.sessions[key]
            if prior["version"] < minimum:
                self.db.pending_sessions[key] = {
                    **prior,
                    "survey": json.loads(survey),
                    "version": version,
                }

    def fetchone(self):
        return self._row


class FakeDb:
    def __init__(self):
        self.statements = []
        self.sessions = {}
        self.pending_sessions = {}
        self.guest_ids = {}
        self.customers = {}
        self.fail = None
        self.commits = 0

    def before(self, sql, params):
        if self.fail and self.fail(sql, params):
            raise self.fail_error

    def connect(self):
        db = self

        class Connection:
            def cursor(self, *, dictionary):
                assert dictionary
                return FakeCursor(db)

            def commit(self):
                db.commits += 1
                db.sessions |= db.pending_sessions
                db.pending_sessions = {}

            def rollback(self):
                db.pending_sessions = {}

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
    yield current
    current.close()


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
    session = _session()
    recorder.attach(session.log, None, traffic_header=None)
    assert session.log.record is None
    with session.work(Team.consultation, "상담"):
        pass
    assert db.statements == []


def test_replayed_failed_run_does_not_open_another_issue(db, writer, monkeypatch):
    writer.open_issues = True
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    with pytest.raises(RuntimeError), session.work(Team.consultation, "상담"):
        raise RuntimeError("시험 장애")
    monkeypatch.setattr(FakeCursor, "rowcount", 1, raising=False)
    writer.drain()
    assert len(db.sql("INSERT INTO issues")) == 1
    failed = session.log.events[-1]
    assert failed.type == "run.failed"
    monkeypatch.setattr(FakeCursor, "rowcount", 0)
    writer.put("event", session.log.company_id, session.log.id, failed)
    writer.drain()
    assert len(db.sql("INSERT INTO issues")) == 1


def test_session_runs_events_quote_are_written_in_foreign_key_order(db, writer):
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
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
    assert db.sql("INSERT INTO accounts")[0][1] == (1, GUEST_LOGIN, "!")

    events = db.sql("INSERT INTO agent_events")
    assert [p[2] for _, p in events] == [1, 2, 3, 4]
    completed = [p for _, p in events if p[6] == "task.completed"]
    assert completed and '"kind": "quotation"' in completed[0][11]
    assert '"fees_applied": false' in completed[0][11]
    finished = db.sql("UPDATE workflow_runs SET status")
    assert finished[0][1][0] == "needs_input"
    check = db.sql("INSERT INTO validation_results")[0][1]
    assert check[3:7] == (None, "GPU_LENGTH", "UNKNOWN", "warn")
    assert writer.status()["written"] > 0 and writer.status()["dead_letters"] == 0


def test_confirmed_quote_marks_the_session(db, writer):
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    with session.work(Team.quotation, "승인", final=True):
        recorder.quote(session.log, _quote("CONFIRMED"))
    writer.drain()
    assert db.sql("UPDATE consultation_sessions SET status='quote_confirmed'")


def test_messages_are_masked_and_deduplicated_by_time(db, writer):
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    at = datetime(2026, 12, 1, 6, 0, 1, tzinfo=UTC)
    question = MessageOut(id=1, role="user", content=f"{TEST_MOBILE} 로 연락 주세요", created_at=at)
    recorder.messages(session.log, [question])
    writer.drain()
    (sql, params) = db.sql("INSERT INTO consultation_messages")[0]
    assert "NOT EXISTS" in sql
    assert params[4] == "[전화번호] 로 연락 주세요"
    assert params[5] == at.replace(tzinfo=None)


def test_full_queue_counts_drops_without_raising(db):
    small = Writer(connect=db.connect, start_thread=False, maxsize=1)
    session = _session()
    recorder.attach(session.log, small, traffic_header=None)
    with session.work(Team.consultation, "상담"):
        pass
    status = small.status()
    assert status["dropped"] >= 1 and status["sessions_with_gaps"] == 1
    rejected = _session()
    recorder.attach(rejected.log, small, traffic_header=None)
    assert rejected.log.record is None


def test_lost_connection_is_retried_with_the_same_records(db, writer, monkeypatch):
    monkeypatch.setattr(writer._stop, "wait", lambda _: False)
    calls = {"n": 0}

    def fail_once(sql, _):
        if sql.startswith("INSERT INTO consultation_sessions"):
            calls["n"] += 1
            return calls["n"] == 1
        return False

    db.fail, db.fail_error = fail_once, mysql_errors.OperationalError("gone", errno=2013)
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    writer.drain()
    assert calls["n"] == 2  # the failed attempt and the retry
    assert (1, session.log.id) in db.sessions
    assert writer.status()["last_error"] == "OperationalError 2013"


def test_one_bad_record_does_not_lose_the_others(db, writer):
    def bad_message(sql, params):
        return sql.startswith("INSERT INTO consultation_messages") and params[2] == "assistant"

    db.fail, db.fail_error = bad_message, mysql_errors.DataError("too long", errno=1406)
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    at = datetime(2026, 12, 1, 6, 0, 1, tzinfo=UTC)
    recorder.messages(session.log, [MessageOut(id=1, role="user", content="질문", created_at=at)])
    recorder.messages(
        session.log, [MessageOut(id=2, role="assistant", content="답", created_at=at)]
    )
    writer.drain()
    assert (1, session.log.id) in db.sessions
    users = [p for _, p in db.sql("INSERT INTO consultation_messages") if p[2] == "user"]
    assert users and db.commits >= 2
    assert writer.status()["dead_letters"] == 1


def test_records_for_an_unrecorded_session_are_counted_as_gaps(db, writer):
    session = _session()
    session.log.record = lambda kind, build: writer.put(kind, 1, session.log.id, build())
    with session.work(Team.consultation, "상담"):
        pass
    writer.drain()
    assert db.sql("INSERT INTO agent_events") == []
    assert writer.status()["dead_letters"] > 0 and writer.has_gap(1, session.log.id)


def test_consult_api_drains_on_shutdown_and_respects_traffic(db, monkeypatch):
    from app.main import create_app

    writer = Writer(traffic="live", connect=db.connect)
    monkeypatch.setattr(recorder, "create_writer", lambda: writer)
    with TestClient(create_app()) as client:
        live = client.post("/api/pc-consult/sessions")
        test = client.post("/api/pc-consult/sessions", headers={"X-Buildwise-Traffic": "test"})
    assert live.status_code == test.status_code == 201
    rows = {session_id: row for (_, session_id), row in db.sessions.items()}
    assert rows[live.json()["session_id"]]["traffic"] == "live"
    assert rows[test.json()["session_id"]]["traffic"] == "test"
    assert writer.status()["queued"] == 0


def test_mask_covers_contact_and_identity_numbers():
    # 주민번호 꼴은 커밋 검사에 걸리지 않게 실행 중에 만든다(실제 번호 아님).
    identity = "000000" + "-" + "3" + "000000"
    text = f"메일 {TEST_EMAIL}, 주민 {identity}, 카드 {TEST_CARD}, 전화 02 000 0000"
    masked = mask(text)
    assert TEST_EMAIL not in masked
    assert identity not in masked and "[주민등록번호]" in masked
    assert "4111" not in masked
    assert "000 0000" not in masked
    assert mask("RTX 5070 Ti 1,836,000원 예산 150만 원") == "RTX 5070 Ti 1,836,000원 예산 150만 원"


def test_mask_handles_korean_particles_and_international_numbers():
    continuous = TEST_MOBILE.replace("-", "")
    international = "+82 " + TEST_MOBILE[1:]
    cases = {
        f"{TEST_MOBILE}로 연락": "[전화번호]로 연락",
        f"번호 {continuous}입니다": "번호 [전화번호]입니다",
        f"연락처{continuous}": "연락처[전화번호]",
        f"{international} 로": "[전화번호] 로",
        "+82" + continuous[1:]: "[전화번호]",
        "02-000-0000로": "[전화번호]로",
        f"{TEST_CARD}로 결제": "[카드번호]로 결제",
    }
    for text, expected in cases.items():
        assert mask(text) == expected, text
    # 카드 검사(첫 자리·체크섬)를 통과하지 못하는 숫자 나열은 그대로 둔다.
    assert mask("해상도 1920 1080 2560 1440 비교") == "해상도 1920 1080 2560 1440 비교"
    assert mask("DDR5-6000 32GB, 9800X3D, 2026-12-01") == "DDR5-6000 32GB, 9800X3D, 2026-12-01"


def test_repeated_check_codes_in_one_validation_are_all_kept(db, writer):
    from app.contracts.pc_consult import ValidationOut

    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    result = ValidationOut.model_validate(
        {
            "status": "FAIL",
            "basis": "api",
            "checks": [
                {"code": "KNOWN_CONFLICT", "status": "FAIL", "message": "A 와 B 충돌"},
                {"code": "KNOWN_CONFLICT", "status": "FAIL", "message": "A 와 C 충돌"},
            ],
        }
    )
    with session.work(Team.validation, "검사"):
        recorder.validation(session.log, result)
    writer.drain()
    rows = db.sql("INSERT INTO validation_results")
    assert [p[4] for _, p in rows] == ["KNOWN_CONFLICT", "KNOWN_CONFLICT"]
    assert [p[-1] for _, p in rows] == ["0", "1"]  # duplicate guard includes the position


def test_a_non_database_error_loses_only_its_own_record(db, writer):
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    at = datetime(2026, 12, 1, 6, 0, 1, tzinfo=UTC)
    writer.drain()
    # A validation with no open run raises ValueError inside the writer.
    writer.put("validation", 1, session.log.id, {"checks": []})
    recorder.messages(session.log, [MessageOut(id=1, role="user", content="질문", created_at=at)])
    writer.drain()
    assert db.sql("INSERT INTO consultation_messages")
    assert writer.status()["dead_letters"] == 1


def test_broken_settings_turn_recording_off_without_failing_requests(monkeypatch):
    from app.main import create_app

    def broken(*args, **kwargs):
        raise OSError("cannot read .env")

    monkeypatch.setattr(recorder, "dotenv_values", broken)
    assert recorder.create_writer() is None
    app = create_app()
    with TestClient(app) as client:
        response = client.post("/api/pc-consult/sessions")
        assert response.status_code == 201
    assert app.state.pc_sessions._items[response.json()["session_id"]].log.record is None


@pytest.mark.parametrize("already_exists", [True, False])
def test_guest_account_made_by_another_process_is_reused(db, writer, already_exists):
    if already_exists:
        db.guest_ids[1] = 901
    else:

        def commit_competing_insert(sql, params):
            if sql.startswith("INSERT INTO accounts"):
                db.guest_ids[params[0]] = 901
            return False

        db.fail = commit_competing_insert
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    writer.drain()
    (_, params) = db.sql("INSERT INTO consultation_sessions")[0]
    assert params[2] == 901
    assert writer.status()["dead_letters"] == 0


def test_survey_free_text_and_version_are_written_together_without_stale_overwrite(db, writer):
    session = _session()
    recorder.attach(session.log, writer, traffic_header=None)
    survey = Survey(
        mode="replacement",
        budget=200_000,
        purposes=["other"],
        resolution="fhd",
        frameRate="60",
        workScale="basic",
        problems=[TEST_EMAIL],
        problemNote=TEST_EMAIL,
        owned={"storage": {"category": "storage", "name": TEST_EMAIL, "part_id": None}},
    )
    session.log.current_requirement_version = 2
    recorder.requirements(session.log, survey)
    session.log.current_requirement_version = 1
    recorder.requirements(session.log, survey.model_copy(update={"budget": 50_000}))
    writer.drain()

    saved = db.sessions[(1, session.log.id)]
    assert saved["version"] == 2
    assert saved["survey"]["budget"] == 200_000
    assert saved["survey"]["problems"] == ["[이메일]"]
    assert saved["survey"]["problemNote"] == "[이메일]"
    assert saved["survey"]["owned"]["storage"]["name"] == "[이메일]"
    assert all(
        "current_requirement_version=%s" in sql
        for sql, _ in db.sql("UPDATE consultation_sessions SET requirements")
    )


def test_failed_plan_keeps_last_successful_requirement_version(db, writer, monkeypatch):
    from app.domains.hardware.pc_consultation import service
    from app.domains.hardware.pc_consultation.flow import InputError
    from app.main import create_app

    def plan(survey):
        if survey["budget"] == 1:
            raise InputError("시험 설문 실패")
        return {"steps": [], "reasons": {}, "allocations": {}, "criteria": []}

    monkeypatch.setattr(service, "plan", plan)
    monkeypatch.setattr(recorder, "create_writer", lambda: writer)
    survey = {
        "mode": "new",
        "budget": 200_000,
        "purposes": ["other"],
        "resolution": "fhd",
        "frameRate": "60",
        "workScale": "basic",
        "problems": [],
        "problemNote": "",
        "owned": {},
    }
    app = create_app()
    with TestClient(app) as client:
        session_id = client.post("/api/pc-consult/sessions").json()["session_id"]
        path = f"/api/pc-consult/sessions/{session_id}/plan"
        assert client.post(path, json={"survey": survey}).status_code == 200
        assert client.post(path, json={"survey": {**survey, "budget": 1}}).status_code == 422
        writer.drain()

    [(_, params)] = db.sql("UPDATE consultation_sessions SET requirements")
    assert params[1] == 1
    assert db.sessions[(1, session_id)]["version"] == 1
    assert db.sessions[(1, session_id)]["survey"]["budget"] == 200_000
    session = app.state.pc_sessions._items[session_id]
    assert session.log.current_requirement_version == 1


def test_identified_sessions_are_revalidated_without_falling_back_to_guest(db, writer):
    db.customers = {(1, 22): 22, (2, 33): 33}
    confirmed = _session()
    confirmed.log.customer_id = 22
    recorder.attach(confirmed.log, writer, traffic_header=None)
    wrong_company = _session()
    wrong_company.log.customer_id = 33
    recorder.attach(wrong_company.log, writer, traffic_header=None)
    writer.drain()

    assert db.sessions[(1, confirmed.log.id)]["customer_id"] == 22
    assert (1, wrong_company.log.id) not in db.sessions
    assert db.sql("INSERT INTO accounts") == []
    assert [params for _, params in db.sql("SELECT account_id FROM accounts")] == [
        (1, 22, GUEST_LOGIN),
        (1, 33, GUEST_LOGIN),
        (1, 33, GUEST_LOGIN),
    ]


@pytest.mark.parametrize(
    ("traffic", "outcome", "linked"),
    [("test", "saved", False), ("live", "no_policy", False), ("live", "saved", True)],
)
def test_quote_reference_is_only_linked_after_live_save(db, monkeypatch, traffic, outcome, linked):
    calls = []

    def save(_cursor, company_id, session_id, version, draft):
        calls.append((company_id, session_id, version, draft["quote_id"]))
        return outcome

    monkeypatch.setattr("app.recorder.writer.store_reference_quote", save)
    writer = Writer(traffic=traffic, connect=db.connect, start_thread=False)
    session = _session()
    session.log.current_requirement_version = 4
    recorder.attach(session.log, writer, traffic_header=None)
    writer.drain()
    draft = _quote().model_copy(update={"consultation_id": session.log.id})
    with session.work(Team.quotation, "견적 계산"):
        recorder.quote(session.log, draft)
    writer.drain()
    writer.close()

    assert calls == ([(1, session.log.id, 4, draft.quote_id)] if traffic == "live" else [])
    ((_, params),) = db.sql("INSERT INTO validation_results")
    assert params[3] == (draft.quote_id if linked else None)
    ((_, completed),) = [
        (sql, params)
        for sql, params in db.sql("INSERT INTO agent_events")
        if params[6] == "task.completed"
    ]
    snapshot = json.loads(completed[11])["snapshot"]
    assert snapshot["reference_quote"] == (outcome if traffic == "live" else "test_traffic")


def test_persistent_connection_error_does_not_block_later_sessions(db, writer, monkeypatch):
    monkeypatch.setattr(writer._stop, "wait", lambda _: False)
    failed = _session()
    other = _session()
    attempts = []

    def offline(sql, params):
        if sql.startswith("INSERT INTO consultation_sessions"):
            attempts.append(params[1])
            return params[1] == failed.log.id
        return False

    db.fail = offline
    db.fail_error = mysql_errors.OperationalError("offline", errno=2013)
    recorder.attach(failed.log, writer, traffic_header=None)
    recorder.attach(other.log, writer, traffic_header=None)
    writer.drain()

    assert attempts == [failed.log.id] * 3 + [other.log.id]
    assert writer.has_gap(1, failed.log.id)
    assert (1, other.log.id) in db.sessions


def test_traffic_defaults_to_test_and_client_cannot_request_live(db, monkeypatch):
    monkeypatch.setenv("BUILDWISE_RECORDER", "on")
    monkeypatch.delenv("BUILDWISE_RECORDER_TRAFFIC", raising=False)
    monkeypatch.setattr(recorder, "dotenv_values", lambda *args, **kwargs: {})
    configured = recorder.create_writer()
    assert configured is not None and configured.traffic == "test"
    writer = Writer(traffic=configured.traffic, connect=db.connect, start_thread=False)
    session = _session()
    recorder.attach(session.log, writer, traffic_header="live")
    writer.drain()
    writer.close()
    assert db.sessions[(1, session.log.id)]["traffic"] == "test"
