"""Writer thread for the consultation recorder.

Ordering: request threads enqueue inside the session's event lock, so the queue order equals the
in-memory seq order. One writer thread keeps that order per session and writes each session's
records in one transaction that holds the session row (`FOR UPDATE`).

The queue and its loss counters are process-local. Graceful shutdown drains the queue up to a
deadline. An interrupted process can lose queued records.
"""

from __future__ import annotations

import json
import logging
import queue
import re
from contextlib import closing, suppress
from datetime import UTC, datetime
from threading import Event, Lock, Thread
from typing import Any

import mysql.connector
from mysql.connector import errors as mysql_errors

from app.db.accounts import guest_account_id, require_customer
from app.db.connection import connection_settings, get_pooled_connection
from app.db.reference_quotes import store_reference_quote
from app.recorder.privacy import mask, mask_tree

log = logging.getLogger("buildwise.recorder")

_TERMINAL = {
    "run.completed": "completed",
    "run.failed": "failed",
    "run.needs_input": "needs_input",
    "run.needs_revision": "needs_revision",
    "run.superseded": "superseded",
}
_RETRY = (
    mysql_errors.OperationalError,
    mysql_errors.InterfaceError,
    mysql_errors.ReadTimeoutError,
    mysql_errors.WriteTimeoutError,
)
_ASCII_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def _connect_writer():
    # The worker owns this connection; a stopped DB must not hold it forever.
    return mysql.connector.connect(**connection_settings(), read_timeout=5, write_timeout=5)


def _naive_utc(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False, default=str)


def _text(value: Any) -> str | None:
    """Enum members go to the driver as plain strings."""
    return None if value is None else str(getattr(value, "value", value))


def open_system_failure(cursor, company_id, session_id, reason, *, interior=False):
    """호출자가 해당 상담 행을 잠근 상태에서 미완료 오류를 한 건만 유지한다."""
    table = "buildwise_interior.issues" if interior else "issues"
    cursor.execute(
        f"INSERT INTO {table} (company_id, session_id, kind, status, reason)"
        " SELECT %s, %s, 'system_failure', 'received', %s FROM DUAL WHERE NOT EXISTS ("
        f" SELECT 1 FROM {table} WHERE company_id=%s AND session_id=%s"
        " AND kind='system_failure' AND status<>'done')",
        (company_id, session_id, reason, company_id, session_id),
    )


class Writer:
    def __init__(
        self,
        *,
        traffic: str = "test",
        open_issues: bool = False,
        connect=_connect_writer,
        maxsize: int = 5000,
        start_thread: bool = True,
    ):
        self.traffic = traffic
        self.open_issues = open_issues
        self._connect = connect
        self._queue: queue.Queue = queue.Queue(maxsize)
        self._start_thread = start_thread
        self._thread: Thread | None = None
        self._thread_lock = Lock()
        self._stats_lock = Lock()
        self._closing = Event()
        self._stop = Event()
        self._connection = None
        # Per session: open run and a quote waiting for its task.completed event.
        self._state: dict[tuple[int, str], dict[str, Any]] = {}
        self._stats = {"written": 0, "dropped": 0, "dead_letters": 0, "failures": 0}
        self._gaps: set[tuple[int, str]] = set()
        self._last_ok_at: datetime | None = None
        self._last_error: str | None = None

    # ── request side ────────────────────────────────────────────────

    def put(self, kind: str, company_id: int, session_id: str, payload: Any) -> bool:
        with self._thread_lock:
            if not self._closing.is_set():
                self._ensure_thread()
                try:
                    self._queue.put_nowait((kind, company_id, session_id, payload))
                    return True
                except queue.Full:
                    pass
        with self._stats_lock:
            self._stats["dropped"] += 1
            self._gaps.add((company_id, session_id))
        return False

    def count_failure(self) -> None:
        with self._stats_lock:
            self._stats["failures"] += 1

    def status(self) -> dict[str, Any]:
        with self._stats_lock:
            return {
                "enabled": True,
                "traffic": self.traffic,
                "queued": self._queue.qsize(),
                **self._stats,
                "sessions_with_gaps": len(self._gaps),
                "last_ok_at": self._last_ok_at,
                "last_error": self._last_error,
            }

    def has_gap(self, company_id: int, session_id: str) -> bool:
        with self._stats_lock:
            return (company_id, session_id) in self._gaps

    # ── writer thread ───────────────────────────────────────────────

    def _ensure_thread(self) -> None:
        if not self._start_thread or self._thread is not None:
            return
        thread = Thread(target=self._loop, name="consultation-recorder", daemon=True)
        thread.start()
        self._thread = thread

    def _loop(self) -> None:
        try:
            while not self._stop.is_set():
                if self._closing.is_set() and self._queue.empty():
                    return
                try:
                    first = self._queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                batch = [first]
                while len(batch) < 200:
                    try:
                        batch.append(self._queue.get_nowait())
                    except queue.Empty:
                        break
                try:
                    self._write_batch(batch)
                finally:
                    for _ in batch:
                        self._queue.task_done()
        finally:
            self._drop_connection()

    def drain(self) -> None:
        """Write queued records synchronously when the worker is disabled in tests."""
        if self._start_thread:
            raise RuntimeError("recording worker already handles the queue")
        batch = []
        while True:
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if batch:
            try:
                self._write_batch(batch)
            finally:
                for _ in batch:
                    self._queue.task_done()

    def close(self, timeout: float = 3.0) -> None:
        with self._thread_lock:
            self._closing.set()
            thread = self._thread
        if thread is None:
            self._drop_connection()
            return
        thread.join(timeout)
        if thread.is_alive():
            self._stop.set()
            log.warning("Consultation recorder stopped waiting for its remaining records")

    # ── batches ─────────────────────────────────────────────────────

    def _write_batch(self, batch: list[tuple]) -> None:
        groups: dict[tuple[int, str], list[tuple[str, Any]]] = {}
        for kind, company_id, session_id, payload in batch:
            groups.setdefault((company_id, session_id), []).append((kind, payload))
        for key, ops in groups.items():
            self._write_group(key, ops)

    def _connection_ready(self):
        if self._connection is None:
            self._connection = self._connect()
        return self._connection

    def _drop_connection(self) -> None:
        with suppress(Exception):
            if self._connection is not None:
                self._connection.close()
        self._connection = None

    def _write_group(self, key: tuple[int, str], ops: list[tuple[str, Any]]) -> None:
        for attempt in range(3):
            if self._stop.is_set():
                break
            try:
                self._transaction(key, ops)
                return
            except _RETRY as error:
                self._note_error(error)
                self._drop_connection()
                if attempt < 2:
                    self._stop.wait(2**attempt)
            except Exception as error:
                self._note_error(error)
                self._rollback()
                self._isolate(key, ops)
                return
        self._dead_letter(key, len(ops))

    def _isolate(self, key, ops) -> None:
        """A data error in one record must not lose the others. Retry one at a time."""
        for op in ops:
            if self._stop.is_set():
                self._dead_letter(key, 1)
                continue
            try:
                self._transaction(key, [op])
            except _RETRY as error:
                self._note_error(error)
                self._drop_connection()
                self._dead_letter(key, 1)
            except Exception as error:
                self._note_error(error)
                self._rollback()
                log.warning("recorder dropped %s for session %s", op[0], key[1])
                self._dead_letter(key, 1)

    def _rollback(self) -> None:
        with suppress(Exception):
            if self._connection is not None:
                self._connection.rollback()

    def _note_error(self, error: Exception) -> None:
        with self._stats_lock:
            errno = getattr(error, "errno", None)
            self._last_error = f"{type(error).__name__}{f' {errno}' if errno else ''}"

    def _dead_letter(self, key, count: int) -> None:
        with self._stats_lock:
            self._stats["dead_letters"] += count
            self._gaps.add(key)

    def _transaction(self, key: tuple[int, str], ops: list[tuple[str, Any]]) -> None:
        company_id, session_id = key
        connection = self._connection_ready()
        state = dict(self._state.get(key, {}))
        with connection.cursor(dictionary=True) as cursor:
            if ops[0][0] != "session":
                cursor.execute(
                    "SELECT JSON_UNQUOTE(JSON_EXTRACT(requirements, '$._source.kind')) AS traffic"
                    " FROM consultation_sessions"
                    " WHERE company_id=%s AND session_id=%s FOR UPDATE",
                    (company_id, session_id),
                )
                session = cursor.fetchone()
                if session is None:
                    connection.rollback()
                    self._dead_letter(key, len(ops))
                    return
                state["traffic"] = session["traffic"]
            for kind, payload in ops:
                getattr(self, f"_op_{kind}")(cursor, company_id, session_id, payload, state)
        connection.commit()
        state.pop("traffic", None)
        if state:
            self._state[key] = state
        else:
            self._state.pop(key, None)
        with self._stats_lock:
            self._stats["written"] += len(ops)
            self._last_ok_at = datetime.now(UTC)

    # ── operations ──────────────────────────────────────────────────

    @classmethod
    def write_customer_record(cls, operation, company_id, session_id, payload):
        handlers = {
            "session": cls._op_session,
            "messages": cls._op_messages,
            "requirements": cls._op_requirements,
            "close": cls._op_close,
        }
        with (
            closing(get_pooled_connection()) as connection,
            connection.cursor(dictionary=True) as cursor,
        ):
            handlers[operation](cursor, company_id, session_id, payload, {})
            connection.commit()

    @staticmethod
    def _op_session(cursor, company_id, session_id, payload, state) -> None:
        traffic = payload["traffic"]
        customer_id = payload["customer_id"]
        if customer_id is None:
            customer_id = guest_account_id(cursor, company_id)
        else:
            customer_id = require_customer(cursor, company_id, customer_id)
        source = {"kind": traffic, "recorder": 1, "review": "pending"}
        cursor.execute(
            "INSERT INTO consultation_sessions"
            " (company_id, session_id, customer_id, status, requirements)"
            " VALUES (%s, %s, %s, 'active', CAST(%s AS JSON))"
            " ON DUPLICATE KEY UPDATE session_id=session_id",
            (
                company_id,
                session_id,
                customer_id,
                _json({"_source": source}),
            ),
        )
        state["traffic"] = traffic

    @staticmethod
    def _op_requirements(cursor, company_id, session_id, payload, state) -> None:
        survey = mask_tree(payload["survey"])
        version = payload["version"]
        cursor.execute(
            "UPDATE consultation_sessions SET requirements=JSON_SET("
            "COALESCE(requirements, JSON_OBJECT()), '$.survey', CAST(%s AS JSON)),"
            " current_requirement_version=%s, status='active'"
            " WHERE company_id=%s AND session_id=%s AND current_requirement_version < %s",
            (_json(survey), version, company_id, session_id, version),
        )

    @staticmethod
    def _op_close(cursor, company_id, session_id, payload, state) -> None:
        # 견적이 확정된 상담은 운영 조회가 확정으로 읽으므로 덮어쓰지 않습니다.
        cursor.execute(
            "UPDATE consultation_sessions SET status='completed'"
            " WHERE company_id=%s AND session_id=%s AND status='active'",
            (company_id, session_id),
        )

    def _op_event(self, cursor, company_id, session_id, event, state) -> None:
        occurred_at = _naive_utc(event.occurred_at)
        event_type, team = _text(event.type), _text(event.team)
        message = mask(event.message)[:500]
        error = event.error.model_dump(mode="json") if event.error else None
        if error is not None:
            error["message"] = mask(error["message"])
        if event.run_id:
            cursor.execute(
                "INSERT INTO workflow_runs"
                " (company_id, session_id, run_id, requirement_version, status, started_at)"
                " VALUES (%s, %s, %s, %s, 'running', %s)"
                " ON DUPLICATE KEY UPDATE run_id=run_id",
                (company_id, session_id, event.run_id, event.requirement_version, occurred_at),
            )
            if event_type == "run.started":
                state["run"] = event.run_id
        artifact = event.artifact.model_dump(mode="json") if event.artifact else None
        pending = state.get("quote")
        if (
            pending
            and pending["run_id"] == event.run_id
            and event_type == "task.completed"
            and team == "quotation"
        ):
            artifact = {
                "kind": "quotation",
                "id": pending["snapshot"]["quote_id"],
                "snapshot": pending["snapshot"],
            }
        cursor.execute(
            "INSERT INTO agent_events (company_id, session_id, seq, run_id, requirement_version,"
            " team, type, status, occurred_at, message, error, artifact, metrics)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,"
            " CAST(%s AS JSON), CAST(%s AS JSON), CAST(%s AS JSON))"
            " ON DUPLICATE KEY UPDATE seq=seq",
            (
                company_id,
                session_id,
                event.seq,
                event.run_id,
                event.requirement_version,
                team,
                event_type,
                _text(event.status),
                occurred_at,
                message,
                _json(error),
                _json(artifact),
                _json(event.metrics),
            ),
        )
        cursor.execute(
            "UPDATE consultation_sessions SET last_event_seq=GREATEST(last_event_seq, %s)"
            " WHERE company_id=%s AND session_id=%s",
            (event.seq, company_id, session_id),
        )
        final_status = _TERMINAL.get(event_type)
        if not (final_status and event.run_id):
            return
        cursor.execute(
            "UPDATE workflow_runs SET status=%s, finished_at=GREATEST(started_at, %s)"
            " WHERE company_id=%s AND session_id=%s AND run_id=%s AND finished_at IS NULL",
            (final_status, occurred_at, company_id, session_id, event.run_id),
        )
        # 완료된 실행의 이벤트를 재전송해도 새 장애로 접수하지 않는다.
        if (
            self.open_issues
            and event_type == "run.failed"
            and event.error
            and event.error.retryable
            and cursor.rowcount == 1
        ):
            open_system_failure(cursor, company_id, session_id, message)
        if pending and pending["run_id"] == event.run_id:
            if event_type == "run.completed" and pending["snapshot"]["status"] == "CONFIRMED":
                cursor.execute(
                    "UPDATE consultation_sessions SET status='quote_confirmed'"
                    " WHERE company_id=%s AND session_id=%s",
                    (company_id, session_id),
                )
            state.pop("quote", None)
        if state.get("run") == event.run_id:
            state.pop("run", None)

    @staticmethod
    def _op_messages(cursor, company_id, session_id, rows, state) -> None:
        for row in rows:
            created_at = _naive_utc(row["created_at"])
            cursor.execute(
                "INSERT INTO consultation_messages"
                " (company_id, session_id, role, channel, content, created_at)"
                " SELECT %s, %s, %s, %s, %s, %s FROM DUAL WHERE NOT EXISTS ("
                " SELECT 1 FROM consultation_messages WHERE company_id=%s AND session_id=%s"
                " AND role=%s AND created_at=%s)",
                (
                    company_id,
                    session_id,
                    row["role"],
                    row["channel"],
                    mask(row["content"]),
                    created_at,
                    company_id,
                    session_id,
                    row["role"],
                    created_at,
                ),
            )

    def _write_checks(
        self,
        cursor,
        company_id,
        session_id,
        run_id,
        validation,
        quote_id=None,
        *,
        reference_quote_id=None,
    ) -> None:
        for index, check in enumerate(validation.get("checks", [])):
            code = check.get("code") or ""
            check_type = code if _ASCII_CODE.match(code) else f"CHECK_{index + 1}"
            status = check.get("status", "UNKNOWN")
            verdict = status if status in {"PASS", "FAIL", "CONDITIONAL", "UNKNOWN"} else "UNKNOWN"
            severity = {"FAIL": "block", "PASS": "info"}.get(status, "warn")
            inputs = {
                "index": index,
                "original_status": status,
                "source": mask_tree(check.get("source")),
                "quote_id": quote_id,
                "workflow_status": validation.get("workflow_status"),
            }
            cursor.execute(
                "INSERT INTO validation_results (company_id, session_id, run_id, quote_id, scope,"
                " check_type, verdict, severity, targets, inputs, evidence, reason)"
                " SELECT %s, %s, %s, %s, 'configuration', %s, %s, %s, CAST('[]' AS JSON),"
                " CAST(%s AS JSON), CAST(%s AS JSON), %s FROM DUAL WHERE NOT EXISTS ("
                " SELECT 1 FROM validation_results WHERE company_id=%s AND session_id=%s"
                " AND run_id=%s AND check_type=%s"
                " AND JSON_UNQUOTE(JSON_EXTRACT(inputs, '$.index'))=%s)",
                (
                    company_id,
                    session_id,
                    run_id,
                    reference_quote_id,
                    check_type,
                    verdict,
                    severity,
                    _json(inputs),
                    _json(mask_tree(check.get("sources", [])[:10])),
                    mask(check.get("message") or "")[:2000],
                    company_id,
                    session_id,
                    run_id,
                    check_type,
                    str(index),
                ),
            )

    def _op_validation(self, cursor, company_id, session_id, validation, state) -> None:
        run_id = state.get("run")
        if not run_id:
            raise ValueError("validation outside a run")
        self._write_checks(cursor, company_id, session_id, run_id, validation)

    def _op_quote(self, cursor, company_id, session_id, payload, state) -> None:
        run_id = state.get("run")
        if not run_id:
            raise ValueError("quote outside a run")
        draft = payload["draft"]
        reference_status = "test_traffic"
        if state["traffic"] == "live":
            reference_status = store_reference_quote(
                cursor, company_id, session_id, payload["requirement_version"], draft
            )
        quote_id = draft["quote_id"]
        validation = draft.get("validation", {})
        snapshot = {
            "quote_id": quote_id,
            "version": draft["version"],
            "status": draft["status"],
            "currency": draft["currency"],
            "total_amount": draft["total_amount"],
            "created_at": draft["created_at"],
            "items": [
                {
                    key: item.get(key)
                    for key in (
                        "part_id",
                        "source_key",
                        "category",
                        "part_name_snapshot",
                        "unit_price",
                        "quantity",
                        "price_checked_at",
                        "price_basis",
                        "price_status",
                    )
                }
                for item in draft.get("items", [])
            ],
            "validation": {
                "status": validation.get("status"),
                "workflow_status": validation.get("workflow_status"),
                "workflow_reason": mask_tree(validation.get("workflow_reason")),
            },
            "fees_applied": False,
            "reference_quote": reference_status,
        }
        state["quote"] = {"run_id": run_id, "snapshot": snapshot}
        self._write_checks(
            cursor,
            company_id,
            session_id,
            run_id,
            validation,
            quote_id,
            reference_quote_id=quote_id if reference_status == "saved" else None,
        )
