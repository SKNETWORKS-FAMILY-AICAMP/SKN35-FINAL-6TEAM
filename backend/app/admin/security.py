"""직원 로그인·세션·역할 검사.

- 비밀번호는 PBKDF2-SHA256(표준 라이브러리) 해시로만 저장한다.
- 세션은 HttpOnly 쿠키의 무작위 토큰, DB에는 토큰의 SHA-256만 저장한다.
- 권한은 화면에서 숨기기 + API에서 막기(403) 둘 다 한다(설계 5-4).
- 직원 계정은 팀 users 가 아니라 admin_staff 에 둔다("추가만" 방식).
  화면 호환을 위해 직원 번호는 user_id 라는 이름으로 내보낸다.
"""

import hashlib
import hmac
import os
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request

from app.admin import departments, store

COOKIE = "bw_admin_session"


def secure_cookie(request: Request) -> bool:
    """운영 환경은 설정으로 고정하고, 그 외에는 HTTPS 요청에서만 Secure를 붙인다."""
    configured = os.environ.get("ADMIN_COOKIE_SECURE")
    if configured is not None:
        return configured.strip().lower() in {"1", "true", "yes", "on"}
    return request.url.scheme == "https"


def session_cookie() -> str:
    return "bw_admin_interior_session" if store.current_storefront() == "interior" else COOKIE


SESSION_HOURS = 12
COMPANY_NAME = "빌드와이즈"  # 회사는 하나
_ITERATIONS = 240_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        scheme, iterations, salt, expected = encoded.split("$")
    except ValueError:
        return False
    if scheme != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations)
    )
    return hmac.compare_digest(digest.hex(), expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(connection, staff_id: int) -> str:
    token = secrets.token_urlsafe(32)
    # 다른 시각 칸과 같은 24자 형식. isoformat()은 32자라 MySQL VARCHAR(30)에 들어가지 않는다.
    expires = (datetime.now(UTC) + timedelta(hours=SESSION_HOURS)).strftime(
        "%Y-%m-%dT%H:%M:%S.000Z"
    )
    connection.execute(
        "INSERT INTO admin_sessions (token_hash, staff_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (_token_hash(token), staff_id, store.now(), expires),
    )
    return token


def drop_session(connection, token: str | None) -> None:
    if token:
        connection.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (_token_hash(token),))


def staff_for_token(connection, token: str | None) -> dict | None:
    if not token:
        return None
    found = store.row(
        connection.execute(
            """
            SELECT st.staff_id AS user_id, st.display_name, st.login_id, st.role, st.status,
                   st.department_code, d.name AS department_name, s.expires_at
            FROM admin_sessions s
            JOIN admin_staff st ON st.staff_id = s.staff_id
            LEFT JOIN admin_departments d ON d.code = st.department_code
            WHERE s.token_hash = ?
            """,
            (_token_hash(token),),
        )
    )
    if not found or found["status"] != "ACTIVE":
        return None
    found["company_name"] = COMPANY_NAME
    expires = datetime.fromisoformat(found.pop("expires_at"))
    if expires.tzinfo is None:  # MySQL에서 읽은 옛 값은 UTC naive일 수 있다.
        expires = expires.replace(tzinfo=UTC)
    if expires < datetime.now(UTC):
        drop_session(connection, token)
        return None
    return found


def get_db():
    connection = store.connect()
    try:
        departments.seed_departments(connection)
        yield connection
    finally:
        connection.close()


def _staff_token(request: Request) -> str:
    token = request.cookies.get(session_cookie())
    if not token:
        raise HTTPException(401, "로그인이 필요합니다.")
    return token


def current_staff(token: str = Depends(_staff_token), db=Depends(get_db)) -> dict:
    staff = staff_for_token(db, token)
    if staff is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    return staff


def require_admin(staff: dict = Depends(current_staff)) -> dict:
    if staff["role"] != "ADMIN":
        raise HTTPException(403, "관리자만 사용할 수 있습니다.")
    return staff
