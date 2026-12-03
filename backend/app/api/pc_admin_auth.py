"""Authenticate the active hardware shop's inventory administrators."""

import hashlib
import re
import secrets
from collections import OrderedDict
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from threading import BoundedSemaphore, Lock
from time import monotonic

from app.db.accounts import reserved_login
from app.db.connection import get_pooled_connection as get_connection
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID

MAX_LOGIN_ID_LENGTH = 191
MAX_PASSWORD_CHARS = 256
SESSION_TTL = 2 * 60 * 60
LOGIN_WINDOW = 5 * 60

_HASH_FORMAT = re.compile(r"scrypt-v1\$([0-9a-f]{32})\$([0-9a-f]{64})")
_HASH_SLOTS = BoundedSemaphore(4)
_DUMMY_HASH = bytes(16), bytes(32)


class AdminRequired(Exception):
    """The authenticated account lacks the administrator role."""


class AdminCredentialsChanged(Exception):
    """The account's login ID or password changed after authentication."""


class LoginRateLimited(Exception):
    """The login rate or concurrent verification budget has been reached."""


@dataclass(frozen=True, slots=True)
class AdminIdentity:
    account_id: int
    company_id: int
    _credential_fingerprint: bytes = field(repr=False)


def valid_login_id(login_id: str) -> bool:
    return (
        1 <= len(login_id) <= MAX_LOGIN_ID_LENGTH
        and login_id == login_id.strip()
        and login_id.isprintable()
        and not reserved_login(login_id)
    )


def _derive_password(password: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(password, salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=48 * 2**20)


def _bounded_derive_password(password: bytes, salt: bytes) -> bytes:
    if not _HASH_SLOTS.acquire(blocking=False):
        raise LoginRateLimited
    try:
        return _derive_password(password, salt)
    finally:
        _HASH_SLOTS.release()


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= MAX_PASSWORD_CHARS:
        raise ValueError(f"비밀번호는 12~{MAX_PASSWORD_CHARS}자로 입력해 주세요.")
    salt = secrets.token_bytes(16)
    digest = _bounded_derive_password(password.encode(), salt)
    return f"scrypt-v1${salt.hex()}${digest.hex()}"


def _verify_password(password: bytes, encoded: str) -> bool:
    match = _HASH_FORMAT.fullmatch(encoded)
    salt, expected = (bytes.fromhex(match[1]), bytes.fromhex(match[2])) if match else _DUMMY_HASH
    actual = _bounded_derive_password(password, salt)
    return secrets.compare_digest(actual, expected) and match is not None


def verify_password(password: bytes, encoded: str) -> bool:
    """Verify an account password, including dummy work when no hash is available."""
    return _verify_password(password, encoded)


def credential_fingerprint(login_id: str, password_hash: str) -> bytes:
    return hashlib.sha256(login_id.encode() + b"\0" + password_hash.encode("ascii")).digest()


_credential_fingerprint = credential_fingerprint


def require_current_credentials(identity: AdminIdentity, login_id: str, password_hash: str) -> None:
    current = credential_fingerprint(login_id, password_hash)
    if not secrets.compare_digest(identity._credential_fingerprint, current):
        raise AdminCredentialsChanged


def authenticate_account(
    login_id: str,
    password: str,
    *,
    company_id: int,
    find_account: Callable[[str], tuple[int, str, str] | None],
) -> AdminIdentity | None:
    """Verify credentials supplied by a tenant-scoped account lookup."""
    if not valid_login_id(login_id) or not 1 <= len(password) <= MAX_PASSWORD_CHARS:
        return None
    try:
        encoded_password = password.encode()
    except UnicodeEncodeError:
        return None

    row = find_account(login_id)
    verified = _verify_password(encoded_password, row[2] if row else "")
    if row is None or not verified:
        return None
    if row[1] != "admin":
        raise AdminRequired
    return AdminIdentity(
        account_id=row[0],
        company_id=company_id,
        _credential_fingerprint=credential_fingerprint(login_id, row[2]),
    )


def _find_account(login_id: str) -> tuple[int, str, str] | None:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.account_id,a.role,a.password_hash FROM accounts a "
            "JOIN companies c ON c.company_id=a.company_id "
            "WHERE a.company_id=%s AND a.login_id=%s AND CAST(c.domain_id AS BINARY)='hardware'",
            (SHOP_COMPANY_ID, login_id),
        )
        return cursor.fetchone()


def authenticate(login_id: str, password: str) -> AdminIdentity | None:
    return authenticate_account(
        login_id, password, company_id=SHOP_COMPANY_ID, find_account=_find_account
    )


def read_admin(identity: AdminIdentity) -> str | None:
    """Return the shop name while the account still has the role and credentials."""
    if identity.company_id != SHOP_COMPANY_ID:
        return None
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.name,a.login_id,a.password_hash FROM accounts a "
            "JOIN companies c ON c.company_id=a.company_id "
            "WHERE a.company_id=%s AND a.account_id=%s AND CAST(a.role AS BINARY)='admin' "
            "AND CAST(c.domain_id AS BINARY)='hardware'",
            (identity.company_id, identity.account_id),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    company_name, login_id, password_hash = row
    require_current_credentials(identity, login_id, password_hash)
    return company_name


class AuthSessions[Identity]:
    """Process-local, fixed-expiry sessions and throttling for the single-worker API."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._sessions: OrderedDict[str, tuple[float, Identity]] = OrderedDict()
        self._attempts: OrderedDict[tuple[str, str], tuple[float, int]] = OrderedDict()

    def check_attempt(self, client_id: str, login_id: str) -> None:
        keys_and_limits = (
            (("client", client_id), 12),
            (("login", login_id.casefold() if valid_login_id(login_id) else ""), 8),
        )
        with self._lock:
            now = monotonic()
            while self._attempts and next(iter(self._attempts.values()))[0] <= now:
                self._attempts.popitem(last=False)
            pending = {}
            for key, limit in keys_and_limits:
                expires_at, count = self._attempts.get(key, (now + LOGIN_WINDOW, 0))
                if count >= limit:
                    raise LoginRateLimited
                pending[key] = (expires_at, count + 1)
            if len(self._attempts) + sum(key not in self._attempts for key in pending) > 4096:
                raise LoginRateLimited
            self._attempts.update(pending)

    def create(self, identity: Identity) -> str:
        with self._lock:
            now = monotonic()
            while self._sessions and next(iter(self._sessions.values()))[0] <= now:
                self._sessions.popitem(last=False)
            if len(self._sessions) >= 256:
                self._sessions.popitem(last=False)
            token = secrets.token_urlsafe(32)
            self._sessions[token] = (now + SESSION_TTL, identity)
            return token

    def get(self, token: str | None) -> Identity | None:
        if not token:
            return None
        with self._lock:
            entry = self._sessions.get(token)
            if entry is None:
                return None
            expires_at, identity = entry
            if expires_at <= monotonic():
                del self._sessions[token]
                return None
            return identity

    def revoke(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(token, None)


class AdminSessions(AuthSessions[AdminIdentity]):
    """Session store for an administrator storefront."""
