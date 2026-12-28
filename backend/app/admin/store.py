"""어드민 로컬 저장소(SQLite).

2026-11-23 결정: 로컬 MySQL 접속이 막혀 어드민 테이블은 SQLite 파일에 둔다.
2026-11-24 "추가만" 방식: 한 파일 안에 ① 팀 ERD 와 똑같은 모양의 팀 테이블 사본(시연용)과
② 어드민 전용 admin_ 테이블을 둔다. 팀 dev_database(TiDB)는 읽기만 하고 쓰지 않는다.
"""

import json
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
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

_TEAM_TABLES = {
    "users": "admin_team_users",
    "consultations": "admin_team_consultations",
    "messages": "admin_team_messages",
    "parts": "admin_team_parts",
    "quotes": "admin_team_quotes",
    "quote_items": "admin_team_quote_items",
}


class _MySQLRow(dict):
    """mysql.connector row that also supports SQLite's integer indexing."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)

    def __iter__(self):
        # `status, at = row`처럼 풀 때 sqlite3.Row와 같이 칸 이름이 아니라 값을 준다
        return iter(self.values())


_STORED_UTC = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d{1,6})?")


class _MySQLCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def __getattr__(self, name):
        return getattr(self._cursor, name)

    @staticmethod
    def _value(value):
        # MySQL은 SUM과 금액 칸을 Decimal로 준다. SQLite처럼 보통 숫자로 바꿔야 계산과 JSON 저장이 된다.
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        if isinstance(value, datetime):
            # MySQL 세션은 UTC이며 DATETIME은 오프셋 없이 반환된다.
            if value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        # _params는 "...Z" 시각을 UTC naive datetime으로 바꿔 넘기므로, VARCHAR 칸에는
        # "2026-12-10 05:00:00.123000"처럼 저장된다. 읽을 때 SQLite와 같은 "...Z" 형식으로 되돌린다.
        if isinstance(value, str) and _STORED_UTC.fullmatch(value):
            return (
                value[:10] + "T" + value[11:19] + "." + (value[20:23] or "000").ljust(3, "0") + "Z"
            )
        return value

    @classmethod
    def _row(cls, row):
        if row is None:
            return None
        return _MySQLRow({key: cls._value(value) for key, value in row.items()})

    def __iter__(self):
        # `for row in db.execute(...)`도 SQLite처럼 되게 한다
        return iter(self.fetchall())

    def fetchone(self):
        row = self._cursor.fetchone()
        return self._row(row)

    def fetchall(self):
        return [self._row(row) for row in self._cursor.fetchall()]

    def fetchmany(self, size=None):
        rows = self._cursor.fetchmany(size) if size is not None else self._cursor.fetchmany()
        return [self._row(row) for row in rows]


class _MySQLStoreConnection:
    is_mysql = True

    def __init__(self, connection):
        self._connection = connection

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def _sql(self, sql: str) -> str:
        if re.match(r"\s*(?:PRAGMA|CREATE\s+TABLE|ALTER\s+TABLE)", sql, re.I):
            raise RuntimeError(
                "MySQL 어드민 저장소에서는 자동 DDL/SQLite PRAGMA를 실행하지 않습니다."
            )
        # 팀 표 이름은 FROM/JOIN/INTO/UPDATE 바로 뒤에서만 어드민 읽기 전용 VIEW 이름으로 바꾼다.
        # (열 이름·문자열·별칭 속 같은 단어는 건드리지 않는다.)
        for source, target in _TEAM_TABLES.items():
            sql = re.sub(
                rf"\b(FROM|JOIN|INTO|UPDATE)(\s+){source}\b", rf"\1\2{target}", sql, flags=re.I
            )
        sql = re.sub(r"\b(procedure|lines)\b", r"`\1`", sql, flags=re.I)
        sql = re.sub(r"('[^']*')\s*\|\|\s*([\w.]+)", r"CONCAT(\1, \2)", sql)
        conflict = re.search(
            r"\s+ON\s+CONFLICT(?:\s*\(([^)]*)\))?\s+DO\s+(NOTHING|UPDATE\s+SET\s+(.+))\s*$",
            sql,
            re.I | re.S,
        )
        if conflict:
            columns, action, updates = conflict.groups()
            sql = sql[: conflict.start()]
            if action.upper() == "NOTHING":
                key = (columns or "").split(",", 1)[0].strip().strip('`"')
                if not key:
                    insert = re.search(
                        r"INSERT\s+(?:IGNORE\s+)?INTO\s+\w+\s*\(([^)]*)\)", sql, re.I
                    )
                    key = insert.group(1).split(",", 1)[0].strip().strip('`"') if insert else "1"
                if key != "1":
                    sql += f" ON DUPLICATE KEY UPDATE `{key}`=`{key}`"
                else:
                    sql = re.sub(r"^\s*INSERT\s+INTO\b", "INSERT IGNORE INTO", sql, flags=re.I)
            else:
                updates = re.sub(r"\bexcluded\.(\w+)\b", r"VALUES(`\1`)", updates, flags=re.I)
                sql += " ON DUPLICATE KEY UPDATE " + updates
        sql = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT IGNORE INTO", sql, flags=re.I)
        return sql.replace("?", "%s")

    @staticmethod
    def _params(params):
        if params is None:
            return ()
        values = params if isinstance(params, (tuple, list)) else (params,)
        normalized = []
        for value in values:
            if isinstance(value, str) and re.fullmatch(
                r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", value
            ):
                value = (
                    datetime.fromisoformat(value[:-1] + "+00:00")
                    .astimezone(UTC)
                    .replace(tzinfo=None)
                )
            normalized.append(value)
        return tuple(normalized)

    def execute(self, sql: str, parameters=()):
        cursor = self._connection.cursor(dictionary=True)
        cursor.execute(self._sql(sql), self._params(parameters))
        return _MySQLCursor(cursor)

    def executemany(self, sql: str, seq_of_parameters):
        cursor = self._connection.cursor(dictionary=True)
        cursor.executemany(self._sql(sql), [self._params(row) for row in seq_of_parameters])
        return _MySQLCursor(cursor)

    def executescript(self, _script: str):
        raise RuntimeError("MySQL 어드민 저장소에서 자동 schema 실행을 차단했습니다.")

    def close(self):
        self._connection.close()

    def begin(self):
        self._connection.start_transaction()


def admin_db_backend() -> str:
    settings = {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}
    backend = str(settings.get("ADMIN_DB_BACKEND") or "sqlite").strip().lower()
    if backend not in {"sqlite", "mysql"}:
        raise ValueError("ADMIN_DB_BACKEND는 sqlite 또는 mysql이어야 합니다.")
    return backend


def is_mysql_backend(connection=None) -> bool:
    if connection is not None:
        return bool(getattr(connection, "is_mysql", False))
    return _mode.get() == "team" and admin_db_backend() == "mysql"


def current_company_id() -> int:
    return 2026113001 if _storefront.get() == "interior" else 1


def _mysql_settings() -> dict:
    settings = {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}
    if _storefront.get() == "pc":
        from app.db.connection import connection_settings

        config = connection_settings()
        config["autocommit"] = True
    else:
        prefix = "INTERIOR_MYSQL_"
        password = settings.get(prefix + "PASSWORD")
        if not password:
            raise ValueError("가구 어드민 DB의 INTERIOR_MYSQL_PASSWORD 설정이 없습니다.")
        database = settings.get(prefix + "DATABASE") or "buildwise_interior"
        if database != "buildwise_interior":
            raise ValueError("가구 어드민 DB는 buildwise_interior만 허용합니다.")
        try:
            port = int(settings.get(prefix + "PORT") or "3306")
        except ValueError:
            raise ValueError("INTERIOR_MYSQL_PORT에는 숫자 포트를 입력해 주세요.") from None
        if not 1 <= port <= 65535:
            raise ValueError("INTERIOR_MYSQL_PORT는 1~65535 범위여야 합니다.")
        config = {
            "host": settings.get(prefix + "HOST") or "127.0.0.1",
            "port": port,
            "user": settings.get(prefix + "USER") or "root",
            "password": password,
            "database": database,
            "charset": "utf8mb4",
            "connection_timeout": 5,
            "autocommit": True,
            "time_zone": "+00:00",
        }
    config["connection_timeout"] = 5
    config["time_zone"] = "+00:00"
    return config


def _verify_mysql_schema(connection) -> None:
    migration = (
        REPO_ROOT
        / "backend"
        / "app"
        / "db"
        / "sql"
        / "interior"
        / "migrations"
        / "009_admin_schema.sql"
        if _storefront.get() == "interior"
        else REPO_ROOT / "backend" / "app" / "db" / "sql" / "migrations" / "020_admin_schema.sql"
    )
    expected = set(
        re.findall(
            r"CREATE (?:TABLE IF NOT EXISTS|OR REPLACE SQL SECURITY INVOKER VIEW) (?:\w+\.)?(\w+)",
            migration.read_text(encoding="utf-8"),
        )
    )
    cursor = connection.cursor()
    cursor.execute(
        "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"
    )
    actual = {row[0] for row in cursor.fetchall()}
    missing = sorted(expected - actual)
    if missing:
        raise ValueError(
            f"어드민 DB 스키마가 준비되지 않았습니다. 누락 표 {len(missing)}개: {', '.join(missing[:6])}"
        )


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
    if path is None and is_mysql_backend():
        from mysql.connector import connect as mysql_connect

        connection = _MySQLStoreConnection(mysql_connect(**_mysql_settings()))
        try:
            _verify_mysql_schema(connection._connection)
        except BaseException:
            connection.close()
            raise
        return connection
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
    if is_mysql_backend(connection):
        _verify_mysql_schema(connection._connection)
        return
    if team_mirror:
        connection.executescript(TEAM_MIRROR.read_text(encoding="utf-8"))
        _add_missing_mirror_columns(connection)
        _widen_purchase_mirror(connection)
    connection.executescript(ADMIN_SCHEMA.read_text(encoding="utf-8"))
    _add_missing_admin_columns(connection)


# 사본 표에 나중에 생긴 칸. CREATE TABLE IF NOT EXISTS 는 이미 있는 표를 고치지 않으므로,
# 먼저 만들어진 DB 에는 손으로 더해 주어야 한다 (2026-12-27 team_status 를 더하며 겪음).
_LATER_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "consultations": [("team_status", "VARCHAR(30) NOT NULL DEFAULT 'active'")],
}

# 어드민 표에 나중에 생긴 칸. 위와 같은 까닭이다.
_LATER_ADMIN_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "admin_user_blocks": [("blocked_until", "VARCHAR(30)")],
}


def _add_missing_admin_columns(connection: sqlite3.Connection) -> None:
    """먼저 만들어진 어드민 표에 빠진 칸을 더한다 (2026-12-28 blocked_until)."""
    for table, columns in _LATER_ADMIN_COLUMNS.items():
        found = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if not found:
            continue
        for name, kind in columns:
            if name not in found:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _add_missing_mirror_columns(connection: sqlite3.Connection) -> None:
    """먼저 만들어진 사본 DB 에 빠진 칸을 더한다. 자료는 그대로 둔다."""
    for table, columns in _LATER_COLUMNS.items():
        found = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if not found:  # 표가 아직 없으면 바로 위 executescript 가 만든다
            continue
        for name, kind in columns:
            if name not in found:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _widen_purchase_mirror(connection: sqlite3.Connection) -> None:
    """먼저 만들어진 사본 DB의 견적 두 표를 구매 확정을 담을 수 있는 모양으로 바꾼다 (2026-12-23).

    CREATE TABLE IF NOT EXISTS 는 이미 있는 표를 고치지 않으므로, 옛 모양이면 행을 옮겨 담는다.
    바뀌는 것: 가구 구매('FURNITURE') 허용, quote_items.part_id 의 외래키 제거.
    """
    saved = {
        name: sql
        for name, sql in connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name IN ('quotes','quote_items')"
        ).fetchall()
    }
    if "FURNITURE" in saved.get("quotes", "FURNITURE") and "REFERENCES parts" not in saved.get(
        "quote_items", ""
    ):
        return
    wanted = TEAM_MIRROR.read_text(encoding="utf-8")
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        with transaction(connection):
            for name in ("quotes", "quote_items"):
                start = wanted.index(f"CREATE TABLE IF NOT EXISTS {name} (")
                body = wanted[start : wanted.index(");", start) + 2]
                columns = [
                    line.split()[0]
                    for line in body.splitlines()[1:-1]
                    if line.strip() and not line.strip().startswith("--")
                ]
                names = ", ".join(columns)
                connection.execute(f"ALTER TABLE {name} RENAME TO {name}_old_shape")
                connection.execute(body.replace("IF NOT EXISTS ", "").rstrip(";"))
                connection.execute(
                    f"INSERT INTO {name} ({names}) SELECT {names} FROM {name}_old_shape"
                )
                connection.execute(f"DROP TABLE {name}_old_shape")
        connection.executescript(wanted)  # 옮겨 담은 뒤 색인을 다시 만든다
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE 로 쓰기 잠금을 먼저 잡는다(순번 충돌 방지)."""
    if is_mysql_backend(connection):
        connection.begin()
    else:
        connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        if is_mysql_backend(connection):
            connection.rollback()
        else:
            connection.execute("ROLLBACK")
        raise
    if is_mysql_backend(connection):
        connection.commit()
    else:
        connection.execute("COMMIT")


def rows(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(row) for row in cursor.fetchall()]


def row(cursor: sqlite3.Cursor) -> dict | None:
    found = cursor.fetchone()
    return dict(found) if found else None


def loads(value: str | None, default):
    if not value:
        return default
    if isinstance(value, dict | list):
        return value
    try:
        return json.loads(value)
    except ValueError:
        return default


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
