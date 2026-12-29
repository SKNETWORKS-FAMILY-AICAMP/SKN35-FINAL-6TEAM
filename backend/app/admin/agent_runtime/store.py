"""실행기 저장소 계층. 업무 코드는 SQL을 한 가지(SQLite 표기)로 쓰고, 저장소가 DB에 맞게 바꾼다.

- ``SQLiteStore``: 독립 실행·시험용. 동작은 12-14판과 같다.
- ``MySQLStore``: 팀 MySQL 8.4(RDS)용 초안. 표는 ``dev_패치/sql/021·010``으로 먼저 만들고,
  이 클래스는 표를 만들지 않는다. 실제 MySQL에서는 아직 돌려 보지 않았다(확인 필요).

업무 코드가 쓰는 것: ``execute``·``executemany``·``begin``·``commit``·``rollback``·``json_text``·
``integrity_errors``·``close``. 그 밖의 DB 기능을 쓰면 두 구현을 같이 고쳐야 한다.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, Protocol

from .common import RuntimeErrorCode

# SQLite 표 이름 → 팀 MySQL 표 이름(dev_패치/sql 021·010). 칸 이름과 칸 순서는 같다.
MYSQL_TABLES = {
    "processed_events": "admin_agent_processed_events",
    "tasks": "admin_agent_tasks",
    "approvals": "admin_agent_approvals",
    "abuse_sessions": "admin_consult_pauses",
    "sanctions": "admin_customer_suspensions",
    "sanction_history": "admin_suspension_history",
    "sales": "admin_agent_sales_requests",
    "documents": "admin_agent_documents",
    "document_chunks": "admin_agent_document_chunks",
    "new_products": "admin_agent_new_products",
}

SQLITE_SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS processed_events (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, event_id TEXT NOT NULL,
  kind TEXT NOT NULL, payload_hash TEXT NOT NULL, result_json TEXT NOT NULL, processed_at TEXT NOT NULL,
  PRIMARY KEY(storefront, company_id, event_id));
CREATE TABLE IF NOT EXISTS tasks (
  task_id INTEGER PRIMARY KEY, storefront TEXT NOT NULL, company_id INTEGER NOT NULL,
  source_event_id TEXT NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL,
  status TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
  approval_id INTEGER PRIMARY KEY, storefront TEXT NOT NULL, company_id INTEGER NOT NULL,
  task_id INTEGER NOT NULL REFERENCES tasks(task_id), action TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING', decision_by TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS abuse_sessions (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, customer_ref TEXT NOT NULL,
  session_ref TEXT NOT NULL, event_id TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1, active INTEGER NOT NULL DEFAULT 1,
  cycle INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(storefront, company_id, session_ref));
CREATE TABLE IF NOT EXISTS sanctions (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, customer_ref TEXT NOT NULL,
  warnings INTEGER NOT NULL DEFAULT 0, temporary_count INTEGER NOT NULL DEFAULT 0,
  long_count INTEGER NOT NULL DEFAULT 0, current_level TEXT NOT NULL DEFAULT 'NONE',
  until_at TEXT, appeal TEXT, cycle INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(storefront, company_id, customer_ref));
CREATE TABLE IF NOT EXISTS sanction_history (
  history_id INTEGER PRIMARY KEY, storefront TEXT NOT NULL, company_id INTEGER NOT NULL,
  customer_ref TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL,
  detail_json TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sales (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, order_ref TEXT NOT NULL,
  customer_ref TEXT NOT NULL, product_ref TEXT NOT NULL,
  quantity INTEGER NOT NULL, amount INTEGER NOT NULL, occurred_at TEXT NOT NULL,
  PRIMARY KEY(storefront, company_id, order_ref, product_ref));
CREATE TABLE IF NOT EXISTS documents (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, doc_id TEXT NOT NULL,
  title TEXT NOT NULL, body TEXT NOT NULL, source_url TEXT, source_page TEXT,
  effective_at TEXT, reviewed INTEGER NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY(storefront, company_id, doc_id));
CREATE TABLE IF NOT EXISTS document_chunks (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, doc_id TEXT NOT NULL,
  chunk_index INTEGER NOT NULL, content TEXT NOT NULL,
  PRIMARY KEY(storefront, company_id, doc_id, chunk_index));
CREATE TABLE IF NOT EXISTS new_products (
  storefront TEXT NOT NULL, company_id INTEGER NOT NULL, product_ref TEXT NOT NULL,
  launched_at TEXT NOT NULL, target_quantity INTEGER, target_approval_id INTEGER,
  PRIMARY KEY(storefront, company_id, product_ref));
"""

# 12-10 독립 실행기가 만든 SQLite 파일도 버리지 않고 이어서 읽는다.
_SQLITE_LATE_COLUMNS = (
    ("abuse_sessions", "revision", "INTEGER NOT NULL DEFAULT 1"),
    ("abuse_sessions", "active", "INTEGER NOT NULL DEFAULT 1"),
    ("abuse_sessions", "cycle", "INTEGER NOT NULL DEFAULT 0"),
    ("sanctions", "cycle", "INTEGER NOT NULL DEFAULT 0"),
)


class Store(Protocol):
    integrity_errors: tuple[type[BaseException], ...]

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Any: ...
    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> Any: ...
    def begin(self, lock_key: str) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def json_text(self, column: str, path: str) -> str: ...
    def close(self) -> None: ...


class SQLiteStore:
    """로컬 파일 또는 메모리 SQLite. ``begin``은 쓰기 잠금을 먼저 잡는다(BEGIN IMMEDIATE)."""

    integrity_errors: tuple[type[BaseException], ...] = (sqlite3.IntegrityError,)

    def __init__(self, path: str | Path = ":memory:"):
        self.conn = sqlite3.connect(str(path), isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SQLITE_SCHEMA)
        for table, column, ddl in _SQLITE_LATE_COLUMNS:
            columns = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")

    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> sqlite3.Cursor:
        return self.conn.executemany(sql, [tuple(row) for row in rows])

    def begin(self, lock_key: str) -> None:
        self.conn.execute("BEGIN IMMEDIATE")

    def commit(self) -> None:
        self.conn.execute("COMMIT")

    def rollback(self) -> None:
        self.conn.execute("ROLLBACK")

    def json_text(self, column: str, path: str) -> str:
        return f"json_extract({column},'{path}')"

    def close(self) -> None:
        self.conn.close()


# ── MySQL ────────────────────────────────────────────────────────────────────────

_TABLE_RE = re.compile(r"\b(" + "|".join(sorted(MYSQL_TABLES, key=len, reverse=True)) + r")\b")


def to_mysql(sql: str) -> str:
    """SQLite 표기 SQL을 MySQL(pymysql 형식)로 바꾼다.

    작은따옴표 안 글자(예: ``role='sales'``)는 건드리지 않는다. ``?`` → ``%s``,
    ``%`` → ``%%``, 표 이름 → 팀 MySQL 표 이름.
    """
    parts = re.split(r"('(?:[^']|'')*')", sql)
    out = []
    for index, part in enumerate(parts):
        part = part.replace("%", "%%")
        if index % 2 == 0:  # 따옴표 밖
            part = _TABLE_RE.sub(lambda m: MYSQL_TABLES[m.group(1)], part).replace("?", "%s")
        out.append(part)
    return "".join(out)


class _Row(dict):
    """이름(row["칸"])과 순서(row[0]) 둘 다로 읽히는 행. sqlite3.Row와 같은 쓰임."""

    def __init__(self, names: Sequence[str], values: Sequence[Any]):
        super().__init__(zip(names, values, strict=True))
        self._values = tuple(values)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)

    def __iter__(self) -> Iterator[Any]:  # type: ignore[override] - sqlite3.Row처럼 값 순회
        return iter(self._values)


class _Cursor:
    def __init__(self, cursor: Any):
        self._cursor = cursor
        self.lastrowid = cursor.lastrowid
        self.rowcount = cursor.rowcount
        self._names = [d[0] for d in cursor.description] if cursor.description else []

    def fetchone(self) -> _Row | None:
        row = self._cursor.fetchone()
        return None if row is None else _Row(self._names, row)

    def fetchall(self) -> list[_Row]:
        return [_Row(self._names, row) for row in self._cursor.fetchall()]

    def __iter__(self) -> Iterator[_Row]:
        return iter(self.fetchall())


class MySQLStore:
    """팀 MySQL 8.4용 저장소(초안, 실제 DB 검증 전).

    ``connect``는 DB-API 연결을 돌려주는 함수다. pymysql이면 기본 커서(튜플)와
    ``autocommit=True``, ``client_flag=pymysql.constants.CLIENT.FOUND_ROWS``로 연다.
    FOUND_ROWS가 없으면 UPDATE 결과 수가 "바뀐 행"만 세어 정지 해제 결과가 달라진다.
    비밀번호는 팀 ``.env``·배포 환경변수에서 읽고 여기 적지 않는다.

    ``begin(lock_key)``는 회사별 이름 잠금(GET_LOCK)을 잡아 SQLite의 BEGIN IMMEDIATE처럼
    같은 회사의 처리를 한 번에 하나씩 하게 한다. 여러 서버가 떠도 같은 DB면 지켜진다.
    """

    LOCK_SECONDS = 10

    def __init__(
        self,
        connect: Callable[[], Any],
        *,
        integrity_errors: tuple[type[BaseException], ...] | None = None,
        check_tables: bool = True,
    ):
        self.conn = connect()
        found = integrity_errors or tuple(
            error for error in (getattr(self.conn, "IntegrityError", None),) if error
        )
        if not found:
            raise RuntimeErrorCode("MySQL 중복 오류 종류를 알 수 없습니다(integrity_errors 지정).")
        self.integrity_errors = found
        self._lock: str | None = None
        if check_tables:
            self._check_tables()

    def _raw(self, sql: str, params: Sequence[Any] = ()) -> Any:
        cursor = self.conn.cursor()
        cursor.execute(sql, tuple(params))
        return cursor

    def _check_tables(self) -> None:
        rows = self._raw(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE()"
        ).fetchall()
        have = {row[0] for row in rows}
        missing = sorted(set(MYSQL_TABLES.values()) - have)
        if missing:
            raise RuntimeErrorCode(
                "실행기 표가 없습니다. migration 021(PC)·010(가구)을 먼저 적용하세요: "
                + ", ".join(missing)
            )

    def execute(self, sql: str, params: Sequence[Any] = ()) -> _Cursor:
        return _Cursor(self._raw(to_mysql(sql), params))

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        cursor = self.conn.cursor()
        cursor.executemany(to_mysql(sql), [tuple(row) for row in rows])

    def begin(self, lock_key: str) -> None:
        name = f"admin_agent:{lock_key}"[:64]
        got = self._raw("SELECT GET_LOCK(%s, %s)", (name, self.LOCK_SECONDS)).fetchone()
        if not got or got[0] != 1:
            raise RuntimeErrorCode(
                "같은 회사의 다른 처리가 끝나지 않았습니다. 잠시 뒤 다시 시도하세요."
            )
        self._lock = name
        try:
            self._raw("START TRANSACTION")
        except Exception:
            self._release()
            raise

    def _release(self) -> None:
        if self._lock:
            name, self._lock = self._lock, None
            self._raw("SELECT RELEASE_LOCK(%s)", (name,))

    def commit(self) -> None:
        try:
            self._raw("COMMIT")
        finally:
            self._release()

    def rollback(self) -> None:
        try:
            self._raw("ROLLBACK")
        finally:
            self._release()

    def json_text(self, column: str, path: str) -> str:
        # JSON_EXTRACT만 쓰면 '"c1"'처럼 따옴표가 붙어 비교가 틀린다.
        return f"JSON_UNQUOTE(JSON_EXTRACT({column},'{path}'))"

    def close(self) -> None:
        self.conn.close()
