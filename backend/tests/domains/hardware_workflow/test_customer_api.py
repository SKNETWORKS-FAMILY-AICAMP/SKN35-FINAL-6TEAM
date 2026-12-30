"""Customer authentication and consultation ownership through the public API."""

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mysql.connector import IntegrityError, OperationalError

from app.api import customer_auth, pc_sessions
from app.db import customer_accounts
from app.db.accounts import CustomerIdentity
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID
from app.domains.interior.admin_inventory import INTERIOR_COMPANY_ID
from app.main import create_app

PREFIX = "/api/customers"
PC_SESSION = f"{PREFIX}/pc/session"
INTERIOR_SESSION = f"{PREFIX}/interior/session"
PC_SIGNUP = f"{PREFIX}/pc/signup"
INTERIOR_SIGNUP = f"{PREFIX}/interior/signup"
CONSULTATIONS = "/api/pc-consult/sessions"
PC_COOKIE = "bw_customer_pc"
INTERIOR_COOKIE = "bw_customer_interior"
WRITE = {"X-Buildwise-Customer-Request": "1"}
REQUIRED = {"X-Buildwise-Customer-Session": "required"}
GUEST = {"X-Buildwise-Customer-Session": "guest"}
LOGIN = {"login_id": "fixture-customer", "password": "fictional-customer-password"}
INTERIOR_LOGIN = {**LOGIN, "password": "fictional-interior-password"}
PC_COMPANY = {"company_id": SHOP_COMPANY_ID, "company_name": "PC 테스트 판매사"}
INTERIOR_COMPANY = {"company_id": INTERIOR_COMPANY_ID, "company_name": "인테리어 테스트 판매사"}


@pytest.fixture
def customer_database(monkeypatch):
    rows = {"hardware": {}, "interior": {}}

    def connect(schema, domain, company):
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        domain_rows = rows[domain]

        def execute(sql, params):
            assert f"{schema}.accounts" in sql and f"{schema}.companies" in sql
            if sql.startswith("INSERT"):
                login_id, password_hash, company_id, requested_domain = params
                assert (company_id, requested_domain) == (company["company_id"], domain)
                assert "'customer'" in sql
                assert password_hash.startswith("scrypt-v1$")
                if login_id in domain_rows:
                    raise IntegrityError(errno=1062)
                account_id = len(domain_rows) + 1
                domain_rows[login_id] = (account_id, password_hash, "customer")
                cursor.lastrowid = account_id
                cursor.rowcount = 1
                return

            company_id, identifier, reserved_login, requested_domain = params
            assert (company_id, requested_domain) == (company["company_id"], domain)
            assert "a.company_id=%s" in sql and "c.company_id=a.company_id" in sql
            assert "CAST(a.role AS BINARY)='customer'" in sql
            assert reserved_login == "system:pc-guest"
            if "a.account_id=%s" in sql:
                login_id = next(
                    (login for login, row in domain_rows.items() if row[0] == identifier), ""
                )
            else:
                assert "a.login_id=%s" in sql
                login_id = identifier
            account_id, password_hash, role = domain_rows.get(login_id, (None, "", None))
            cursor.fetchone.return_value = (
                (account_id, login_id, company["company_name"], password_hash)
                if role == "customer" and login_id != reserved_login
                else None
            )

        cursor.execute.side_effect = execute
        return connection

    monkeypatch.setattr(
        customer_accounts,
        "get_pooled_connection",
        lambda: connect("dev_database", "hardware", PC_COMPANY),
    )
    monkeypatch.setattr(
        customer_accounts,
        "get_connection",
        lambda: connect("buildwise_interior", "interior", INTERIOR_COMPANY),
    )
    return rows


@pytest.fixture
def client(monkeypatch, customer_database):
    monkeypatch.setenv("BUILDWISE_RECORDER", "off")
    # This fixture owns an in-memory account database; isolate the new mandatory session write too.
    from app.recorder.writer import Writer

    def record_session(operation, company_id, session_id, payload):
        if operation == "close":
            return
        assert operation == "session" and company_id == PC_COMPANY["company_id"] and session_id
        assert any(
            row[0] == payload["customer_id"] for row in customer_database["hardware"].values()
        )

    monkeypatch.setattr(Writer, "write_customer_record", record_session)

    def validate_pc_customer(identity):
        assert isinstance(identity, CustomerIdentity)
        assert identity.company_id == SHOP_COMPANY_ID
        assert any(
            account_id == identity.account_id and role == "customer"
            for account_id, _, role in customer_database["hardware"].values()
        )
        return identity.account_id

    monkeypatch.setattr(pc_sessions, "validate_customer_identity", validate_pc_customer)
    with TestClient(create_app(), base_url="https://testserver") as client:
        yield client


def test_same_login_id_is_distinct_per_storefront(client, customer_database):
    pc = client.post(
        PC_SIGNUP, json=LOGIN, headers={**WRITE, "X-Company-Id": str(INTERIOR_COMPANY_ID)}
    )
    assert pc.status_code == 201, pc.text
    assert pc.json() == {**PC_COMPANY, "login_id": LOGIN["login_id"]}
    assert client.post(PC_SIGNUP, json=LOGIN, headers=WRITE).status_code == 409
    assert client.get(INTERIOR_SESSION).status_code == 401
    assert client.post(INTERIOR_SESSION, json=LOGIN, headers=WRITE).status_code == 401

    interior = client.post(INTERIOR_SIGNUP, json=INTERIOR_LOGIN, headers=WRITE)
    assert interior.status_code == 201, interior.text
    assert interior.json() == {**INTERIOR_COMPANY, "login_id": LOGIN["login_id"]}
    assert client.get(PC_SESSION).json() == pc.json()
    assert client.get(INTERIOR_SESSION).json() == interior.json()
    for response, cookie_name in ((pc, PC_COOKIE), (interior, INTERIOR_COOKIE)):
        assert response.cookies[cookie_name]
        cookie = response.headers["set-cookie"].lower()
        assert all(flag in cookie for flag in ("httponly", "secure", "samesite=strict"))
        assert response.headers["cache-control"] == "no-store"

    assert len(customer_database["hardware"]) == len(customer_database["interior"]) == 1
    pc_row = customer_database["hardware"][LOGIN["login_id"]]
    interior_row = customer_database["interior"][LOGIN["login_id"]]
    assert pc_row[1] != interior_row[1]
    assert pc_row[2] == interior_row[2] == "customer"

    assert client.delete(PC_SESSION, headers=WRITE).status_code == 204
    assert client.get(PC_SESSION).status_code == 401
    for cookie_name, cookie_token in (
        (PC_COOKIE, interior.cookies[INTERIOR_COOKIE]),
        (PC_COOKIE, pc.cookies[PC_COOKIE]),
    ):
        assert (
            client.get(PC_SESSION, headers={"Cookie": f"{cookie_name}={cookie_token}"}).status_code
            == 401
        )
    assert client.get(INTERIOR_SESSION).json() == interior.json()
    assert client.post(PC_SESSION, json=INTERIOR_LOGIN, headers=WRITE).status_code == 401
    assert client.post(PC_SESSION, json=LOGIN, headers=WRITE).json() == pc.json()


def test_customer_write_marker_and_validation_do_not_expose_credentials(client, customer_database):
    assert client.post(PC_SIGNUP, json=LOGIN).status_code == 403
    assert client.post(PC_SESSION, json=LOGIN).status_code == 403
    assert client.delete(PC_SESSION).status_code == 403
    password = "secret-fixture-value" * 100
    for path in (PC_SIGNUP, PC_SESSION):
        invalid = client.post(path, json={**LOGIN, "password": password}, headers=WRITE)
        assert invalid.status_code == 422
        assert "secret-fixture-value" not in invalid.text
        assert invalid.headers["cache-control"] == "no-store"
    invalid = client.post(PC_SIGNUP, json={"password": LOGIN["password"]}, headers=WRITE)
    assert invalid.status_code == 422
    assert LOGIN["password"] not in invalid.text
    assert not any(customer_database.values())


@pytest.mark.parametrize("changed", ["role", "password"])
def test_customer_account_change_revokes_session(client, customer_database, changed):
    signup = client.post(PC_SIGNUP, json=LOGIN, headers=WRITE)
    assert signup.status_code == 201, signup.text
    owned = client.post(CONSULTATIONS, headers=REQUIRED)
    assert owned.status_code == 201, owned.text
    owned_path = f"{CONSULTATIONS}/{owned.json()['session_id']}/messages"
    assert client.get(owned_path).status_code == 200
    account_id, password_hash, role = customer_database["hardware"][LOGIN["login_id"]]
    if changed == "password":
        password_hash = "!"
    else:
        role = "staff"
    customer_database["hardware"][LOGIN["login_id"]] = (account_id, password_hash, role)

    assert client.get(owned_path).status_code == 404
    assert client.get(PC_SESSION).status_code == 401
    assert client.post(PC_SESSION, json=LOGIN, headers=WRITE).status_code == 401


def test_database_error_returns_503_before_creating_customer_session(client, monkeypatch):
    def unavailable():
        raise OperationalError(msg="fixture database connection detail", errno=2003)

    monkeypatch.setattr(customer_accounts, "get_pooled_connection", unavailable)
    for path in (PC_SIGNUP, PC_SESSION):
        response = client.post(path, json=LOGIN, headers=WRITE)
        assert response.status_code == 503
        assert "fixture database connection detail" not in response.text
        assert PC_COOKIE not in response.cookies


def test_customer_login_attempts_are_bounded_per_storefront(client, monkeypatch):
    authenticate = MagicMock(return_value=None)
    monkeypatch.setattr(customer_auth, "authenticate", authenticate)
    for _ in range(8):
        assert client.post(PC_SESSION, json=LOGIN, headers=WRITE).status_code == 401
    response = client.post(PC_SESSION, json=LOGIN, headers=WRITE)
    assert response.status_code == 429
    assert PC_COOKIE not in response.cookies
    assert authenticate.call_count == 8
    assert client.post(INTERIOR_SESSION, json=LOGIN, headers=WRITE).status_code == 401


def test_purchase_endpoints_use_customer_identity_and_require_a_confirmed_quote(
    client, monkeypatch
):
    from app.recorder import purchases

    lookup = MagicMock(return_value=None)
    history = MagicMock(return_value=[])
    monkeypatch.setattr(purchases, "existing", lookup)
    monkeypatch.setattr(purchases, "history", history)
    route = "/api/pc-consult/purchases"
    assert client.get(route).status_code == 401
    guest = client.post(CONSULTATIONS, headers=GUEST).json()["session_id"]
    body = {"quote_id": "fixture-unconfirmed"}
    assert client.post(f"{CONSULTATIONS}/{guest}/purchases", json=body).status_code == 401
    lookup.assert_not_called()
    assert client.post(PC_SIGNUP, json=LOGIN, headers=WRITE).status_code == 201
    session = client.post(CONSULTATIONS, headers=REQUIRED).json()["session_id"]
    assert client.post(f"{CONSULTATIONS}/{session}/purchases", json=body).status_code == 409
    listing = client.get(route, params={"limit": 10, "offset": 20})
    assert listing.json() == [] and listing.headers["Cache-Control"] == "no-store"
    history.assert_called_once_with(PC_COMPANY["company_id"], 1, limit=10, offset=20)


def test_consultation_uses_pc_cookie_and_requires_owner_for_existing_session(client):
    assert client.post(CONSULTATIONS, headers=REQUIRED).status_code == 401
    guest = client.post(CONSULTATIONS)
    assert guest.status_code == 201, guest.text
    assert client.get(f"{CONSULTATIONS}/{guest.json()['session_id']}/messages").json() == []
    interior = client.post(INTERIOR_SIGNUP, json=INTERIOR_LOGIN, headers=WRITE)
    assert interior.status_code == 201, interior.text
    assert client.post(CONSULTATIONS, headers=REQUIRED).status_code == 401

    pc = client.post(PC_SIGNUP, json=LOGIN, headers=WRITE)
    assert pc.status_code == 201, pc.text
    owned = client.post(CONSULTATIONS, headers=REQUIRED)
    assert owned.status_code == 201, owned.text
    owned_path = f"{CONSULTATIONS}/{owned.json()['session_id']}/messages"
    assert client.get(owned_path).json() == []
    consult_token = owned.cookies[pc_sessions.COOKIE]
    denied = client.get(owned_path, headers={"Cookie": f"{pc_sessions.COOKIE}={consult_token}"})
    assert denied.status_code == 404

    guest = client.post(CONSULTATIONS, headers=GUEST)
    assert guest.status_code == 201, guest.text
    guest_path = f"{CONSULTATIONS}/{guest.json()['session_id']}/messages"
    default = client.post(CONSULTATIONS)
    assert default.status_code == 201, default.text
    default_path = f"{CONSULTATIONS}/{default.json()['session_id']}/messages"
    assert client.get(default_path).json() == []
    assert client.delete(PC_SESSION, headers=WRITE).status_code == 204
    assert client.get(owned_path).status_code == 404
    assert client.get(default_path).status_code == 404
    assert client.get(guest_path).json() == []

    other = client.post(PC_SIGNUP, json={**LOGIN, "login_id": "fixture-other"}, headers=WRITE)
    assert other.status_code == 201, other.text
    assert client.get(owned_path).status_code == 404
    assert client.post(PC_SESSION, json=LOGIN, headers=WRITE).status_code == 200
    assert client.get(owned_path).json() == []


def test_my_page_reads_only_the_signed_in_customer(client, monkeypatch):
    for path in ("profile", "consultations", f"consultations/{uuid4()}/messages"):
        assert client.get(f"{PREFIX}/pc/{path}").status_code == 401
    joined = datetime(2026, 11, 2, 3, 0, tzinfo=UTC)
    listing = MagicMock(return_value=[("session-1", "completed", joined, "가" * 60)])
    transcript = MagicMock(return_value=None)
    monkeypatch.setattr(customer_accounts, "joined_at", lambda store, account: joined)
    monkeypatch.setattr(customer_accounts, "consultations", listing)
    monkeypatch.setattr(customer_accounts, "consultation_messages", transcript)
    assert client.post(PC_SIGNUP, json=LOGIN, headers=WRITE).status_code == 201

    profile = client.get(f"{PREFIX}/pc/profile")
    assert profile.json() == {
        "login_id": LOGIN["login_id"],
        "company_name": PC_COMPANY["company_name"],
        "joined_at": "2026-11-02T03:00:00Z",
    }
    assert profile.headers["Cache-Control"] == "no-store"
    [row] = client.get(f"{PREFIX}/pc/consultations").json()
    assert row["first_message"] == "가" * 40 and row["status"] == "completed"
    assert listing.call_args.args[1] == 1
    other = str(uuid4())
    assert client.get(f"{PREFIX}/pc/consultations/{other}/messages").status_code == 404
    assert transcript.call_args.args[1:] == (1, other)
    assert client.get(f"{PREFIX}/interior/profile").status_code == 401


def test_past_messages_are_looked_up_only_inside_the_account(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = None
    monkeypatch.setattr(customer_accounts, "get_connection", lambda: connection)
    store = customer_accounts.Storefront(company_id=7, domain="interior")
    assert customer_accounts.consultation_messages(store, 3, "session-x") is None
    cursor.execute.assert_called_once()
    sql, params = cursor.execute.call_args.args
    assert "company_id=%s AND customer_id=%s" in sql and params == (7, 3, "session-x")


def test_completed_pc_consultation_is_read_only(client, monkeypatch):
    from app.recorder.writer import Writer

    assert client.post(PC_SIGNUP, json=LOGIN, headers=WRITE).status_code == 201
    session = client.post(CONSULTATIONS, headers=REQUIRED).json()["session_id"]
    written = MagicMock()
    monkeypatch.setattr(Writer, "write_customer_record", written)
    path = f"{CONSULTATIONS}/{session}"
    for _ in range(2):
        assert client.post(f"{path}/complete").status_code == 204
    written.assert_called_once()
    assert written.call_args.args[:3] == ("close", PC_COMPANY["company_id"], session)
    assert client.get(f"{path}/messages").json() == []
    assert client.post(f"{path}/messages", json={"text": "한 번 더"}).status_code == 409


def test_closing_a_record_leaves_a_confirmed_quote_alone():
    from app.recorder.writer import Writer

    cursor = MagicMock()
    Writer._op_close(cursor, 1, "session-1", {}, {})
    sql, params = cursor.execute.call_args.args
    assert "SET status='completed'" in sql and "status='active'" in sql
    assert params == (1, "session-1")


def test_blocked_pc_customer_cannot_talk_approve_or_buy(client, monkeypatch):
    from app.consultation import safety
    from app.recorder import purchases

    monkeypatch.setattr(purchases, "existing", MagicMock(return_value=None))
    looked_up = []
    blocked = {"now": True}

    def read(storefront, account_id):
        looked_up.append((storefront, account_id))
        return blocked["now"]

    monkeypatch.setattr(safety, "_read_block", read)
    assert client.post(PC_SIGNUP, json=LOGIN, headers=WRITE).status_code == 201
    session = client.post(CONSULTATIONS, headers=REQUIRED).json()["session_id"]
    path = f"{CONSULTATIONS}/{session}"
    for route, body in (
        ("messages", {"text": "침대 말고 PC 견적 내줘"}),
        ("quotes/1/confirm", {"quote_id": "fixture-quote", "accept_conditions": True}),
        ("purchases", {"quote_id": "fixture-quote"}),
    ):
        refused = client.post(f"{path}/{route}", json=body)
        assert refused.status_code == 403, (route, refused.text)
        assert refused.json()["detail"] == safety.BLOCKED_DETAIL
    assert looked_up == [("pc", 1)] * 3

    # 어드민이 차단을 풀면 같은 요청이 원래 검사로 이어진다.
    blocked["now"] = False
    assert client.post(f"{path}/purchases", json={"quote_id": "fixture-quote"}).status_code == 409


def test_pc_guest_is_not_looked_up_in_the_block_list(client, monkeypatch):
    from app.consultation import safety

    def read(*_):
        raise AssertionError("손님은 차단 목록을 읽지 않습니다.")

    monkeypatch.setattr(safety, "_read_block", read)
    guest = client.post(CONSULTATIONS, headers=GUEST).json()["session_id"]
    reply = client.post(f"{CONSULTATIONS}/{guest}/messages", json={"text": "씨발 뭐야"})
    assert reply.status_code == 200, reply.text
    assert reply.json()["text"] == safety.PROFANITY_NOTICE


def test_pc_single_part_change_is_answered_with_the_replacement_guide(client, monkeypatch):
    from app.domains.hardware.pc_consultation import advisor, intent

    for module, name in ((intent, "predict"), (advisor, "advise")):
        monkeypatch.setattr(module, name, lambda *_a, **_k: pytest.fail("모델을 부르면 안 됩니다."))
    guest = client.post(CONSULTATIONS, headers=GUEST).json()["session_id"]
    path = f"{CONSULTATIONS}/{guest}/messages"
    reply = client.post(path, json={"text": "파워서플라이만 바꿔 주세요"})
    assert reply.status_code == 200, reply.text
    assert "기존 PC 부품 교체" in reply.json()["text"]
    # 말과 안내가 대화 기록에 그대로 남는다.
    history = client.get(path).json()
    assert [row["role"] for row in history] == ["user", "assistant"]
    assert history[0]["content"] == "파워서플라이만 바꿔 주세요"
