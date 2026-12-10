"""어드민 로컬 저장소(SQLite).

2026-11-23 결정: 로컬 MySQL 접속이 막혀 어드민 테이블은 SQLite 파일에 둔다.
2026-11-24 "추가만" 방식: 한 파일 안에 ① 팀 ERD 와 똑같은 모양의 팀 테이블 사본(시연용)과
② 어드민 전용 admin_ 테이블을 둔다. 팀 dev_database(TiDB)는 읽기만 하고 쓰지 않는다.
"""

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values

from app.core.config import REPO_ROOT

SQL_DIR = Path(__file__).with_name("sql")
ADMIN_SCHEMA = SQL_DIR / "admin_schema.sql"
TEAM_MIRROR = SQL_DIR / "team_mirror_sqlite.sql"
DEFAULT_PATH = REPO_ROOT / "backend" / ".admin_data" / "admin.sqlite3"


# 요청마다 정해지는 데이터 모드. demo = 시연 더미 DB, team = 팀 TiDB 를 읽어 채운 별도 DB(team_mode.py).
_mode: ContextVar[str] = ContextVar("admin_data_mode", default="demo")


_storefront: ContextVar[str] = ContextVar("admin_storefront", default="pc")


def set_storefront(value: str) -> None:
    _storefront.set("interior" if value == "interior" else "pc")


def current_storefront() -> str:
    return _storefront.get()


def set_mode(mode: str) -> None:
    _mode.set("team" if mode == "team" else "demo")


def current_mode() -> str:
    return _mode.get()


def database_path() -> Path:
    settings = {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}
    demo = Path(settings.get("ADMIN_SQLITE_PATH") or DEFAULT_PATH)
    if _storefront.get() == "interior":
        return demo.with_name(
            "admin_interior_team.sqlite3"
            if _mode.get() == "team"
            else "admin_interior_demo.sqlite3"
        )
    if _mode.get() == "team":
        return Path(settings.get("ADMIN_TEAM_SQLITE_PATH") or demo.with_name("admin_team.sqlite3"))
    return demo


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path) if path is not None else database_path()
    if str(target) != ":memory:":
        target.parent.mkdir(parents=True, exist_ok=True)
    # 요청 하나가 연결 하나를 쓰지만, FastAPI가 의존성과 엔드포인트를 서로 다른 스레드에서 돌리므로 스레드 검사를 끈다(동시 사용은 없음).
    connection = sqlite3.connect(
        str(target), timeout=10, isolation_level=None, check_same_thread=False
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    if str(target) != ":memory:":
        connection.execute("PRAGMA journal_mode = WAL")
    return connection


def init_schema(connection: sqlite3.Connection, *, team_mirror: bool = True) -> None:
    """로컬 시연 DB: 팀 테이블 사본(team_mirror) + 어드민 전용 테이블."""
    if team_mirror:
        connection.executescript(TEAM_MIRROR.read_text(encoding="utf-8"))
    connection.executescript(ADMIN_SCHEMA.read_text(encoding="utf-8"))


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE 로 쓰기 잠금을 먼저 잡는다(순번 충돌 방지)."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def rows(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(row) for row in cursor.fetchall()]


def row(cursor: sqlite3.Cursor) -> dict | None:
    found = cursor.fetchone()
    return dict(found) if found else None


def loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except ValueError:
        return default


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
