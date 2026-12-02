"""Authenticate customers and revalidate their storefront sessions."""

from dataclasses import dataclass, field
from secrets import compare_digest

from app.api import pc_admin_auth as auth
from app.db import customer_accounts
from app.db.accounts import CustomerIdentity
from app.db.customer_accounts import DuplicateLogin as DuplicateLogin
from app.db.customer_accounts import Storefront as Storefront
from app.db.customer_accounts import StorefrontUnavailable as StorefrontUnavailable


class InvalidCredentials(Exception):
    """The submitted login ID or password cannot be registered."""


@dataclass(frozen=True, slots=True)
class CustomerSession:
    storefront: Storefront
    identity: CustomerIdentity
    login_id: str
    company_name: str
    _credential_fingerprint: bytes = field(repr=False)


class CustomerSessions(auth.AuthSessions[CustomerSession]):
    """Session store for a customer storefront."""


def _session(storefront: Storefront, account: customer_accounts.CustomerAccount) -> CustomerSession:
    return CustomerSession(
        storefront=storefront,
        identity=CustomerIdentity(storefront.company_id, account.account_id),
        login_id=account.login_id,
        company_name=account.company_name,
        _credential_fingerprint=auth.credential_fingerprint(
            account.login_id, account.password_hash
        ),
    )


def register(storefront: Storefront, login_id: str, password: str) -> CustomerSession:
    if not auth.valid_login_id(login_id):
        raise InvalidCredentials("아이디는 양끝 공백 없이 입력해 주세요.")
    if not 12 <= len(password) <= auth.MAX_PASSWORD_CHARS:
        raise InvalidCredentials(f"비밀번호는 12~{auth.MAX_PASSWORD_CHARS}자로 입력해 주세요.")
    try:
        password_hash = auth.hash_password(password)
    except UnicodeEncodeError:
        raise InvalidCredentials("비밀번호에 저장할 수 없는 문자가 있습니다.") from None
    account = customer_accounts.create_account(storefront, login_id, password_hash)
    return _session(storefront, account)


def authenticate(storefront: Storefront, login_id: str, password: str) -> CustomerSession | None:
    if not auth.valid_login_id(login_id) or not 1 <= len(password) <= auth.MAX_PASSWORD_CHARS:
        return None
    try:
        encoded_password = password.encode()
    except UnicodeEncodeError:
        return None
    account = customer_accounts.find_by_login(storefront, login_id)
    verified = auth.verify_password(encoded_password, account.password_hash if account else "")
    if account is None or not verified:
        return None
    return _session(storefront, account)


def read_current(session: CustomerSession) -> CustomerSession | None:
    if session.storefront.company_id != session.identity.company_id:
        return None
    account = customer_accounts.find_by_id(session.storefront, session.identity.account_id)
    if account is None:
        return None
    current = _session(session.storefront, account)
    if not compare_digest(session._credential_fingerprint, current._credential_fingerprint):
        return None
    return current
