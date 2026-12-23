from unittest.mock import MagicMock

import pytest
from mysql.connector import IntegrityError

from app.api import pc_admin_auth as auth
from app.db import provision_pc_admin as bootstrap


def test_password_hash_round_trip_and_dummy_work(monkeypatch):
    password = "test-only admin password"
    stored_hash = auth.hash_password(password)
    assert stored_hash != auth.hash_password(password)
    assert auth._verify_password(password.encode(), stored_hash)
    assert not auth._verify_password(b"incorrect", stored_hash)

    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = None
    derive = MagicMock(return_value=bytes(32))
    monkeypatch.setattr(auth, "get_connection", lambda: connection)
    monkeypatch.setattr(auth, "_derive_password", derive)

    assert auth.authenticate("test-admin", password) is None
    derive.assert_called_once()
    assert cursor.execute.call_args.args[1] == (auth.SHOP_COMPANY_ID, "test-admin")


def test_login_and_live_administrator_scope(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    monkeypatch.setattr(auth, "get_connection", lambda: connection)
    monkeypatch.setattr(auth, "_verify_password", lambda candidate, stored: candidate == b"test")

    cursor.fetchone.return_value = (12, "staff", "fixture-hash")
    assert auth.authenticate("test-admin", "incorrect") is None
    with pytest.raises(auth.AdminRequired):
        auth.authenticate("test-admin", "test")

    cursor.fetchone.return_value = (12, "admin", "fixture-hash")
    identity = auth.authenticate("test-admin", "test")
    assert identity is not None
    assert (identity.account_id, identity.company_id) == (12, auth.SHOP_COMPANY_ID)
    assert "fingerprint" not in repr(identity)
    cursor.fetchone.return_value = ("Test shop", "test-admin", "fixture-hash")
    assert auth.read_admin(identity) == "Test shop"
    query, params = cursor.execute.call_args.args
    assert "CAST(a.role AS BINARY)='admin'" in query
    assert params == (identity.company_id, identity.account_id)
    for login_id, password_hash in (("new-admin", "fixture-hash"), ("test-admin", "new-hash")):
        cursor.fetchone.return_value = ("Test shop", login_id, password_hash)
        with pytest.raises(auth.AdminCredentialsChanged):
            auth.read_admin(identity)
    cursor.execute.reset_mock()
    assert auth.read_admin(auth.AdminIdentity(12, 2, bytes(32))) is None
    cursor.execute.assert_not_called()
    cursor.fetchone.return_value = None
    assert auth.read_admin(identity) is None


def test_login_limits_and_expiring_revocable_sessions(monkeypatch):
    now = 1000
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    sessions = auth.AdminSessions()
    for number in range(8):
        sessions.check_attempt(f"client-{number}", "test-admin")
    with pytest.raises(auth.LoginRateLimited):
        sessions.check_attempt("other-client", "TEST-ADMIN")
    for number in range(12):
        sessions.check_attempt("same-client", f"test-admin-{number}")
    with pytest.raises(auth.LoginRateLimited):
        sessions.check_attempt("same-client", "other-admin")
    now += auth.LOGIN_WINDOW
    sessions.check_attempt("same-client", "test-admin")

    identity = auth.AdminIdentity(12, auth.SHOP_COMPANY_ID, bytes(32))
    token = sessions.create(identity)
    revoked_token = sessions.create(identity)
    assert token != revoked_token
    sessions.revoke(revoked_token)
    assert sessions.get(revoked_token) is None
    assert sessions.get(token) == identity
    now += auth.SESSION_TTL
    assert sessions.get(token) is None


def test_provision_uses_scoped_transaction_and_preserves_duplicate(monkeypatch):
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ("hardware", "Test shop")
    monkeypatch.setattr(bootstrap, "get_connection", lambda: connection)
    monkeypatch.setattr(bootstrap, "hash_password", lambda password: "fixture-hash")
    login_id = "test-admin"

    bootstrap.provision_admin("Test shop", login_id, "test-only fixture password")
    connection.start_transaction.assert_called_once()
    connection.commit.assert_called_once()
    company_query, company_args = cursor.execute.call_args_list[0].args
    account_query, account_args = cursor.execute.call_args_list[-1].args
    assert "UPDATE company_id=company_id" in company_query
    assert company_args == (auth.SHOP_COMPANY_ID, "Test shop")
    assert "VALUES (%s,%s,'admin',%s)" in account_query
    assert account_args == (auth.SHOP_COMPANY_ID, login_id, "fixture-hash")

    connection.commit.reset_mock()
    cursor.execute.side_effect = [None, None, IntegrityError(errno=1062)]
    with pytest.raises(IntegrityError):
        bootstrap.provision_admin("Test shop", login_id, "test-only fixture password")
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
