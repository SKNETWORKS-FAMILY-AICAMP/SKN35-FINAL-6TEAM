"""Read existing account and consultation data; never create or change test rows."""

import os

import pytest
from db_flow import ReadOnlyConnection
from mysql.connector import Error as MySQLError

from app.api.customers import STOREFRONTS
from app.db import accounts, customer_accounts
from app.db.connection import get_connection

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MYSQL_TESTS") != "1", reason="Blocked: existing DB reads require --with-db"
)


class AccountReadConnection(ReadOnlyConnection):
    def close(self):
        """The fixture owns the connection, including its final close."""


@pytest.fixture
def account_db(monkeypatch, flow):
    flow.begin(
        "existing DB",
        "account queries",
        inputs={"policy": "SELECT only"},
        mode="actual DB SELECT",
        exclusions="No signup, updates, credentials, or test rows",
    )
    try:
        raw = get_connection()
    except (MySQLError, OSError, ValueError) as error:
        pytest.skip(f"Blocked: DB connection unavailable ({type(error).__name__})")
    guarded = AccountReadConnection(raw)
    monkeypatch.setattr(customer_accounts, "get_connection", lambda: guarded)
    monkeypatch.setattr(customer_accounts, "get_pooled_connection", lambda: guarded)
    monkeypatch.setattr(accounts, "get_pooled_connection", lambda: guarded)
    try:
        yield guarded
    finally:
        raw.close()


@pytest.mark.parametrize(
    "storefront,schema", [("pc", "dev_database"), ("interior", "buildwise_interior")]
)
def test_existing_customer_pk_reaches_scoped_account_reader(account_db, flow, storefront, schema):
    scope = STOREFRONTS[storefront]
    with account_db.cursor(dictionary=True) as cursor:
        cursor.execute(
            f"SELECT a.account_id FROM {schema}.accounts a JOIN {schema}.companies c "
            "ON c.company_id=a.company_id WHERE a.company_id=%s "
            "AND CAST(a.role AS BINARY)='customer' AND CAST(c.domain_id AS BINARY)=%s "
            "AND LOWER(a.login_id)<>%s ORDER BY a.account_id LIMIT 1",
            (scope.company_id, scope.domain, accounts.GUEST_LOGIN),
        )
        row = cursor.fetchone()
    if row is None:
        pytest.skip(f"Blocked: {storefront} has no existing customer sample")
    actual = customer_accounts.find_by_id(scope, row["account_id"])
    flow.equal("customer PK", row["account_id"], actual.account_id if actual else None)


def test_existing_account_page_matches_company_scoped_select(account_db, flow):
    company = STOREFRONTS["pc"].company_id
    with account_db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT account_id,role FROM dev_database.accounts WHERE company_id=%s "
            "AND account_id>0 AND LOWER(login_id)<>%s ORDER BY account_id LIMIT 5",
            (company, accounts.GUEST_LOGIN),
        )
        expected = [(r["account_id"], r["role"]) for r in cursor.fetchall()]
    if not expected:
        pytest.skip("Blocked: no existing account page sample")
    actual = accounts.list_accounts(company, limit=5)
    flow.equal("account IDs and roles", expected, [(r["account_id"], r["role"]) for r in actual])


def test_existing_customer_consultations_match_owner_scoped_select(account_db, flow):
    company = STOREFRONTS["pc"].company_id
    with account_db.cursor(dictionary=True) as cursor:
        cursor.execute(
            "SELECT s.customer_id FROM dev_database.consultation_sessions s "
            "JOIN dev_database.accounts a ON a.company_id=s.company_id AND a.account_id=s.customer_id "
            "WHERE s.company_id=%s AND a.role='customer' AND LOWER(a.login_id)<>%s "
            "ORDER BY s.created_at DESC LIMIT 1",
            (company, accounts.GUEST_LOGIN),
        )
        sample = cursor.fetchone()
        if sample is None:
            pytest.skip("Blocked: no existing customer-owned consultation sample")
        owner = sample["customer_id"]
        cursor.execute(
            "SELECT session_id,status,created_at FROM dev_database.consultation_sessions "
            "WHERE company_id=%s AND customer_id=%s ORDER BY created_at DESC,session_id DESC LIMIT 5",
            (company, owner),
        )
        expected = cursor.fetchall()
    actual = accounts.list_customer_consultations(company, owner, include_test=True, limit=5)
    flow.equal("owned consultation rows", expected, actual)
