"""Read and create customer accounts within a trusted storefront."""

from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal

from mysql.connector import Error as MySQLError
from mysql.connector import errorcode
from mysql.connector.abstracts import MySQLCursorAbstract

from app.db.accounts import GUEST_LOGIN
from app.db.connection import get_connection, get_pooled_connection


class DuplicateLogin(Exception):
    """The requested login ID is already registered with this company."""


class StorefrontUnavailable(Exception):
    """The storefront's company cannot be found in its domain."""


@dataclass(frozen=True, slots=True)
class Storefront:
    company_id: int
    domain: str


@dataclass(frozen=True, slots=True)
class CustomerAccount:
    account_id: int
    login_id: str
    company_name: str
    password_hash: str = field(repr=False)


def _database(storefront: Storefront):
    if storefront.domain == "hardware":
        return "dev_database", get_pooled_connection()
    if storefront.domain == "interior":
        return "buildwise_interior", get_connection()
    raise StorefrontUnavailable


def _find_account(
    cursor: MySQLCursorAbstract,
    schema: str,
    storefront: Storefront,
    column: Literal["account_id", "login_id"],
    identifier: int | str,
) -> CustomerAccount | None:
    cursor.execute(
        "SELECT a.account_id,a.login_id,c.name,a.password_hash "
        f"FROM {schema}.accounts a JOIN {schema}.companies c ON c.company_id=a.company_id "
        f"WHERE a.company_id=%s AND a.{column}=%s AND CAST(a.role AS BINARY)='customer' "
        "AND LOWER(a.login_id)<>%s AND CAST(c.domain_id AS BINARY)=%s",
        (storefront.company_id, identifier, GUEST_LOGIN, storefront.domain),
    )
    row = cursor.fetchone()
    return CustomerAccount(*row) if row is not None else None


def find_by_login(storefront: Storefront, login_id: str) -> CustomerAccount | None:
    schema, connection = _database(storefront)
    with closing(connection), connection.cursor() as cursor:
        return _find_account(cursor, schema, storefront, "login_id", login_id)


def find_by_id(storefront: Storefront, account_id: int) -> CustomerAccount | None:
    schema, connection = _database(storefront)
    with closing(connection), connection.cursor() as cursor:
        return _find_account(cursor, schema, storefront, "account_id", account_id)


def create_account(storefront: Storefront, login_id: str, password_hash: str) -> CustomerAccount:
    schema, connection = _database(storefront)
    with closing(connection), connection.cursor() as cursor:
        connection.start_transaction()
        try:
            cursor.execute(
                f"INSERT INTO {schema}.accounts (company_id, login_id, role, password_hash) "
                f"SELECT company_id,%s,'customer',%s FROM {schema}.companies "
                "WHERE company_id=%s AND CAST(domain_id AS BINARY)=%s",
                (login_id, password_hash, storefront.company_id, storefront.domain),
            )
            if cursor.rowcount != 1 or not cursor.lastrowid:
                raise StorefrontUnavailable
            account = _find_account(cursor, schema, storefront, "account_id", cursor.lastrowid)
            if account is None:
                raise StorefrontUnavailable
            connection.commit()
        except MySQLError as error:
            connection.rollback()
            if error.errno == errorcode.ER_DUP_ENTRY:
                raise DuplicateLogin from error
            raise
        except OSError, StorefrontUnavailable:
            connection.rollback()
            raise
        return account
