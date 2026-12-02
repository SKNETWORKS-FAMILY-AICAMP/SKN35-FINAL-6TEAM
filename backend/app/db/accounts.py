"""Tenant-scoped shop accounts and ownership of recorded consultations."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime

from app.db.connection import get_pooled_connection

GUEST_LOGIN = "system:pc-guest"
_DISABLED_PASSWORD = "!"


class AccountUnavailable(LookupError):
    """The requested account cannot be used for this operation."""


@dataclass(frozen=True, slots=True)
class CustomerIdentity:
    """A customer identity set by server-side authentication."""

    company_id: int
    account_id: int


def reserved_login(login_id: str) -> bool:
    return login_id.casefold() == GUEST_LOGIN


def guest_account_id(cursor, company_id: int) -> int:
    """Create the company sentinel once or read the existing disabled account."""
    cursor.execute(
        "INSERT INTO accounts (company_id, login_id, role, password_hash) "
        "VALUES (%s, %s, 'customer', %s) ON DUPLICATE KEY UPDATE account_id=account_id",
        (company_id, GUEST_LOGIN, _DISABLED_PASSWORD),
    )
    cursor.execute(
        "SELECT account_id FROM accounts WHERE company_id=%s AND login_id=%s "
        "AND role='customer' AND password_hash=%s",
        (company_id, GUEST_LOGIN, _DISABLED_PASSWORD),
    )
    row = cursor.fetchone()
    if row is None:
        raise AccountUnavailable("이 기업의 게스트 계정을 확인할 수 없습니다.")
    return row["account_id"]


def require_customer(cursor, company_id: int, account_id: int) -> int:
    """Verify a real customer without exposing credentials or other tenant accounts."""
    if type(account_id) is not int or account_id <= 0:
        raise AccountUnavailable("이 기업의 고객 계정을 확인할 수 없습니다.")
    cursor.execute(
        "SELECT account_id FROM accounts WHERE company_id=%s AND account_id=%s "
        "AND role='customer' AND LOWER(login_id)<>%s",
        (company_id, account_id, GUEST_LOGIN),
    )
    row = cursor.fetchone()
    if row is None:
        raise AccountUnavailable("이 기업의 고객 계정을 확인할 수 없습니다.")
    return row["account_id"]


def validate_customer_identity(identity: CustomerIdentity) -> int:
    with (
        closing(get_pooled_connection()) as connection,
        connection.cursor(dictionary=True) as cursor,
    ):
        return require_customer(cursor, identity.company_id, identity.account_id)


def list_accounts(
    company_id: int, *, staff_only: bool = False, after: int = 0, limit: int = 50
) -> list[dict]:
    """Read a page for an authorized company administrator, excluding the sentinel."""
    if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("계정 조회 범위가 올바르지 않습니다.")
    staff_filter = " AND role IN ('staff', 'admin')" if staff_only else ""
    with (
        closing(get_pooled_connection()) as connection,
        connection.cursor(dictionary=True) as cursor,
    ):
        cursor.execute(
            "SELECT account_id, login_id, role, created_at FROM accounts "
            "WHERE company_id=%s AND account_id>%s AND LOWER(login_id)<>%s"
            f"{staff_filter} ORDER BY account_id LIMIT %s",
            (company_id, after, GUEST_LOGIN, limit),
        )
        return cursor.fetchall()


def list_customer_consultations(
    company_id: int,
    account_id: int,
    *,
    before: tuple[datetime, str] | None = None,
    limit: int = 50,
    include_test: bool = False,
) -> list[dict]:
    """Read recorded consultations linked to an identified customer."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("상담 조회 범위가 올바르지 않습니다.")
    conditions = ["company_id=%s", "customer_id=%s"]
    params = [company_id, account_id]
    if not include_test:
        conditions.append("JSON_UNQUOTE(JSON_EXTRACT(requirements, '$._source.kind'))='live'")
    if before is not None:
        created_at, session_id = before
        conditions.append("(created_at<%s OR (created_at=%s AND session_id<%s))")
        params.extend((created_at, created_at, session_id))
    with (
        closing(get_pooled_connection()) as connection,
        connection.cursor(dictionary=True) as cursor,
    ):
        require_customer(cursor, company_id, account_id)
        cursor.execute(
            "SELECT session_id, status, created_at FROM consultation_sessions WHERE "
            + " AND ".join(conditions)
            + " ORDER BY created_at DESC, session_id DESC LIMIT %s",
            (*params, limit),
        )
        return cursor.fetchall()
