from datetime import datetime
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from app.api import pc_admin_auth, pc_sessions
from app.db import accounts
from app.main import create_app


@pytest.fixture
def database(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    monkeypatch.setattr(accounts, "get_pooled_connection", lambda: connection)
    return connection, cursor


def test_guest_account_uses_existing_disabled_record_without_overwriting_it(database):
    _, cursor = database
    cursor.fetchone.return_value = {"account_id": 81}

    assert accounts.guest_account_id(cursor, 7) == 81

    (insert, insert_params), (select, select_params) = [
        call.args for call in cursor.execute.call_args_list
    ]
    assert "ON DUPLICATE KEY UPDATE account_id=account_id" in insert
    assert "company_id=%s AND login_id=%s" in select and "password_hash=%s" in select
    assert insert_params == select_params == (7, accounts.GUEST_LOGIN, "!")
    cursor.fetchone.return_value = None
    with pytest.raises(accounts.AccountUnavailable):
        accounts.guest_account_id(cursor, 7)


def test_account_pages_are_scoped_and_hide_the_system_account(database):
    connection, cursor = database
    cursor.fetchall.return_value = [
        {"account_id": 22, "login_id": "fixture-staff", "role": "staff"}
    ]
    result = accounts.list_accounts(7, staff_only=True, after=20, limit=10)

    statement, params = cursor.execute.call_args.args
    assert "company_id=%s" in statement and "LOWER(login_id)<>%s" in statement
    assert "role IN ('staff', 'admin')" in statement
    assert "password_hash" not in statement
    assert params == (7, 20, accounts.GUEST_LOGIN, 10)
    assert result == cursor.fetchall.return_value

    accounts.list_accounts(7)
    statement, params = cursor.execute.call_args.args
    assert "role IN" not in statement and accounts.GUEST_LOGIN in params
    assert connection.close.call_count == 2
    assert not pc_admin_auth.valid_login_id(accounts.GUEST_LOGIN.upper())


def test_customer_history_filters_company_account_and_trial_records(database):
    _, cursor = database
    cursor.fetchone.return_value = {"account_id": 22}
    when = datetime(2026, 12, 1)
    accounts.list_customer_consultations(7, 22, before=(when, "fixture-session"), limit=12)

    (owner, owner_params), (history, history_params) = [
        call.args for call in cursor.execute.call_args_list
    ]
    assert "role='customer'" in owner and "LOWER(login_id)<>%s" in owner
    assert owner_params == (7, 22, accounts.GUEST_LOGIN)
    assert "company_id=%s AND customer_id=%s" in history and "'live'" in history
    assert history_params == (7, 22, when, when, "fixture-session", 12)

    cursor.reset_mock()
    cursor.fetchone.return_value = None
    with pytest.raises(accounts.AccountUnavailable):
        accounts.list_customer_consultations(7, 22)
    cursor.execute.assert_called_once()


def test_public_session_uses_only_an_identity_from_server_authentication(monkeypatch):
    monkeypatch.setenv("BUILDWISE_RECORDER", "off")
    from app.recorder.writer import Writer

    recorded = Mock()
    monkeypatch.setattr(Writer, "write_customer_record", recorded)
    check = Mock(side_effect=lambda identity: identity.account_id)
    monkeypatch.setattr(pc_sessions, "validate_customer_identity", check)
    app = create_app()
    authenticated = None

    @app.middleware("http")
    async def authenticate_fixture(request: Request, call_next):
        if authenticated is not None:
            request.state.pc_customer = authenticated
        return await call_next(request)

    with TestClient(app) as client:
        response = client.post("/api/pc-consult/sessions", headers={"X-Customer-Id": "22"})
        sid = response.json()["session_id"]
        assert (
            app.state.pc_sessions.read(sid, response.cookies[pc_sessions.COOKIE]).log.customer_id
            is None
        )
        check.assert_not_called()

        authenticated = accounts.CustomerIdentity(1, 22)
        response = client.post("/api/pc-consult/sessions")
        sid = response.json()["session_id"]
        assert (
            app.state.pc_sessions.read(sid, response.cookies[pc_sessions.COOKIE]).log.customer_id
            == 22
        )
        check.assert_called_once_with(accounts.CustomerIdentity(1, 22))
        recorded.assert_called_once_with("session", 1, sid, {"traffic": "test", "customer_id": 22})

    with pytest.raises(HTTPException) as invalid:
        pc_sessions.GuestSessions(1).create(customer=accounts.CustomerIdentity(2, 22))
    assert invalid.value.status_code == 403
