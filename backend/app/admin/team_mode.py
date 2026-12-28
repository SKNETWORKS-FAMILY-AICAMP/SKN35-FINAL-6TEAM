"""팀 연동 모드: 팀 TiDB(dev_database)를 읽어서 어드민 전용 로컬 DB에 채운다 (읽기 복사).

- 시연(demo) 입장은 더미 DB, 팀 관리자 로그인(team) 입장은 이 모드의 별도 DB(admin_team.sqlite3)를 쓴다.
- 수집은 읽기 전용이다. 연결된 티켓의 상태 변경은 별도 인증된 처리 요청에서만 원본에 반영한다.
- 팀 관리자 로그인 쿠키(bw_pc_admin, 경로 /api/pc-admin)로 본인 확인을 하므로 이 API 도 같은 경로 아래에 둔다.
- 팀 TiDB 에 고객·견적이 아직 없으면 화면이 비어 보이는 것이 정상이다(부품만 채워짐).
"""

import json
import secrets
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request, Response
from mysql.connector import Error as MySQLError

from app.admin import departments, security, service, store
from app.admin.intake import poller
from app.admin.team_tables import TEAM_COLUMNS
from app.admin.work import audit
from app.api import interior_admin, pc_admin_auth
from app.api.pc_admin import COOKIE as TEAM_COOKIE
from app.api.pc_admin import PREFIX as TEAM_PREFIX
from app.db.connection import get_connection

MODE_COOKIE = "bw_admin_mode"
STAFF_LOGIN = "team-pc-admin"
SYNC_ORDER = ("users", "consultations", "messages", "parts", "quotes", "quote_items")

router = APIRouter()


def _plain(value):
    """TiDB 값을 SQLite 에 넣을 수 있는 값으로 바꾼다."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bytes | bytearray):
        return bytes(value).decode("utf-8", "replace")
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False)
    return value


def sync_from_tidb(connection) -> dict[str, int]:
    """TiDB 팀 표 → 로컬 팀 표 사본. 같은 번호는 갱신(upsert)하고, 로컬 어드민 기록은 건드리지 않는다."""
    source = get_connection()
    counts: dict[str, int] = {}
    try:
        cursor = source.cursor()
        for table in SYNC_ORDER:
            columns = TEAM_COLUMNS[table]
            cursor.execute(f"SELECT {', '.join(columns)} FROM {table}")
            fetched = [tuple(_plain(v) for v in row) for row in cursor.fetchall()]
            marks = ", ".join("?" for _ in columns)
            updates = ", ".join(f"{c} = excluded.{c}" for c in columns[1:])
            with store.transaction(connection):
                connection.executemany(
                    f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({marks}) "
                    f"ON CONFLICT ({columns[0]}) DO UPDATE SET {updates}",
                    fetched,
                )
            counts[table] = len(fetched)
    finally:
        source.close()
    return counts


def _ensure_team_staff(connection, display_name: str) -> int:
    found = store.row(
        connection.execute("SELECT staff_id FROM admin_staff WHERE login_id = ?", (STAFF_LOGIN,))
    )
    if found:
        connection.execute(
            "UPDATE admin_staff SET display_name = ? WHERE staff_id = ?",
            (display_name, found["staff_id"]),
        )
        return found["staff_id"]
    # 팀 로그인으로만 들어오는 계정이라 직접 로그인할 수 없는 값을 둔다.
    cursor = connection.execute(
        """INSERT INTO admin_staff (login_id, password_hash, display_name, role, status, created_at)
           VALUES (?, ?, ?, 'ADMIN', 'ACTIVE', ?)""",
        (STAFF_LOGIN, "!" + secrets.token_hex(8), display_name, store.now()),
    )
    return cursor.lastrowid


@router.post("/api/pc-admin/company-admin-session")
def team_session(request: Request, response: Response):
    store.set_storefront("pc")
    return _team_session(request, response, "pc")


@router.post("/api/interior-admin/company-admin-session")
def interior_team_session(request: Request, response: Response):
    store.set_storefront("interior")
    return _team_session(request, response, "interior")


def _team_session(request: Request, response: Response, domain: str):
    """팀 관리자 로그인 상태를 확인하고, 팀 TiDB 기준 어드민 세션을 만든다."""
    interior = domain == "interior"
    token = request.cookies.get(interior_admin.COOKIE if interior else TEAM_COOKIE)
    sessions = (
        request.app.state.interior_admin_sessions
        if interior
        else request.app.state.pc_admin_sessions
    )
    identity = sessions.get(token)
    if identity is None:
        raise HTTPException(401, "팀 관리자 로그인이 필요합니다.")
    store.set_mode("team")
    if identity.company_id != store.current_company_id():
        # 판매점별 저장소와 이슈 상태 변경은 같은 기업만 허용한다.
        raise HTTPException(403, "이 어드민은 빌드와이즈 판매점 전용입니다.")
    try:
        current = (
            interior_admin._read_admin(identity) if interior else pc_admin_auth.read_admin(identity)
        )
        company_name = current.company_name if interior and current is not None else current
    except (MySQLError, OSError, ValueError) as error:
        raise HTTPException(503, "팀 DB에 연결할 수 없습니다.") from error
    if company_name is None:
        raise HTTPException(403, "관리자 권한이 없습니다.")
    connection = store.connect()
    try:
        store.init_schema(connection)
        audit.init_schema(connection)
        departments.seed_departments(connection)
        try:
            counts = poller.poll(connection, domain, identity.company_id, _plain)
        except (MySQLError, OSError, ValueError) as error:
            raise HTTPException(503, "팀 DB를 읽지 못했습니다.") from error
        # 수집기는 고객 말을 옮기기만 해서 욕설 기록이 쌓이지 않았다 (QA 2026-12-28,
        # 이슈 #171). 옮긴 직후에 훑어 둔다. 이미 본 말은 건너뛰므로 두 번째부터 빠르다.
        # 훑기가 실패해도 로그인은 되어야 한다.
        with suppress(Exception):  # 기록은 로그인을 막을 일이 아니다
            service.scan_all_abuse(connection)
        staff_id = _ensure_team_staff(connection, f"{company_name} 관리자")
        session = security.create_session(connection, staff_id)
        staff = security.staff_for_token(connection, session)
    finally:
        connection.close()
    response.set_cookie(
        security.session_cookie(),
        session,
        httponly=True,
        secure=security.secure_cookie(request),
        samesite="lax",
        max_age=security.SESSION_HOURS * 3600,
        path="/",
    )
    response.set_cookie(
        MODE_COOKIE, "team", samesite="lax", path="/", secure=security.secure_cookie(request)
    )
    return {**staff, "team_counts": counts}


def mode_for_request(path: str, cookies: dict[str, str]) -> str:
    """요청 하나가 쓸 데이터 모드. bw_admin_mode는 인증 권한이 아닌 데이터 모드 선택에만 쓴다."""
    if path in (
        f"{TEAM_PREFIX}/company-admin-session",
        "/api/interior-admin/company-admin-session",
    ):
        return "team"
    if path in ("/api/auth/demo", "/api/auth/login", "/api/auth/signup/staff"):
        return "demo"
    return "team" if cookies.get(MODE_COOKIE) == "team" else "demo"
