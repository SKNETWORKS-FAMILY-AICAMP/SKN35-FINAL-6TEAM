"""Account rules without a network, database, or application server."""

import pytest
from pydantic import ValidationError

from app.api import customer_auth
from app.api import pc_admin_auth as auth
from app.contracts.customer import CustomerSignupIn
from app.db.customer_accounts import CustomerAccount, Storefront


@pytest.mark.parametrize("login_id", ["", " x", "x ", "a\n", "x" * 192, "SYSTEM:PC-GUEST"])
def test_login_id_rejects_invalid_input(login_id):
    assert not auth.valid_login_id(login_id)


@pytest.mark.parametrize("login_id", ["a", "x" * 191, "test-customer"])
def test_login_id_accepts_valid_boundaries(login_id):
    assert auth.valid_login_id(login_id)


@pytest.mark.parametrize("length", [11, 257])
def test_signup_rejects_password_outside_boundaries(length):
    with pytest.raises(ValidationError):
        CustomerSignupIn(login_id="fixture-user", password="x" * length)


@pytest.mark.parametrize("length", [12, 256])
def test_signup_accepts_password_boundaries(length):
    value = CustomerSignupIn(login_id="fixture-user", password="x" * length)
    assert len(value.password) == length


@pytest.mark.parametrize("elapsed,valid", [(auth.SESSION_TTL - 1, True), (auth.SESSION_TTL, False)])
def test_session_expiry_boundary(monkeypatch, elapsed, valid):
    now = 1000
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    sessions = auth.AuthSessions()
    token = sessions.create(42)
    now += elapsed
    assert (sessions.get(token) is not None) == valid


def test_revoking_one_session_preserves_the_other():
    sessions = auth.AuthSessions()
    first, second = sessions.create(1), sessions.create(2)
    sessions.revoke(first)
    assert sessions.get(first) is None
    assert sessions.get(second) == 2


@pytest.mark.parametrize("changed", ["login_id", "password_hash", "removed"])
def test_customer_account_change_invalidates_session(monkeypatch, changed):
    storefront = Storefront(1, "hardware")
    account = CustomerAccount(42, "fixture-user", "Fixture shop", "fixture-hash")
    session = customer_auth._session(storefront, account)
    values = dict(
        account_id=42,
        login_id="fixture-user",
        company_name="Fixture shop",
        password_hash="fixture-hash",
    )
    if changed != "removed":
        values[changed] = "changed-fixture"
    current = None if changed == "removed" else CustomerAccount(**values)
    monkeypatch.setattr(customer_auth.customer_accounts, "find_by_id", lambda *_: current)
    assert customer_auth.read_current(session) is None


def test_customer_session_revalidation_preserves_unchanged_identity(monkeypatch):
    storefront = Storefront(1, "hardware")
    account = CustomerAccount(42, "fixture-user", "Fixture shop", "fixture-hash")
    session = customer_auth._session(storefront, account)
    monkeypatch.setattr(customer_auth.customer_accounts, "find_by_id", lambda *_: account)
    current = customer_auth.read_current(session)
    assert current is not None
    assert current.identity == session.identity


def test_password_verification_rejects_malformed_hash(monkeypatch):
    derive = []
    monkeypatch.setattr(
        auth, "_bounded_derive_password", lambda *args: derive.append(True) or bytes(32)
    )
    assert not auth.verify_password(b"fictional-password", "not-a-password-hash")
    assert len(derive) == 1
