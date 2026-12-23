"""우체부(poller)가 모은 팀 사건을 실행기로 넘기는 처리기. 저장소는 Protocol로 갈아 끼운다.

팀 poller는 ``admin_intake_events`` 저장과 커서 갱신을 한 트랜잭션으로 끝낸다. 이 처리기는
그 뒤에서 아직 처리하지 않은 행을 읽어 ``IntakeBridge.ingest``로 보내고, 결과를
``admin_agent_intake_progress``(새 표)에 남긴다. 실행기는 ``event_id``로 멱등이라 같은 행을
다시 보내도 두 번 세지 않는다. 그래서 처리 표시 전에 서버가 죽어도 재시도가 안전하다.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from .engine import RuntimeErrorCode
from .integration import IntakeBridge


@dataclass(frozen=True)
class IntakeRow:
    storefront: str
    company_id: int
    session_id: str
    seq: int
    payload: dict[str, Any]


@dataclass(frozen=True)
class Route:
    kind: str  # IntakeBridge가 아는 팀 사건 이름(consult_paused 등)
    source_id: str  # 팀 원본 번호


class IntakeStore(Protocol):
    """MySQL 구현은 admin_intake_events LEFT JOIN admin_agent_intake_progress로 만든다."""

    def pending(self, limit: int, max_attempts: int) -> list[IntakeRow]: ...

    def mark(self, row: IntakeRow, status: str, error_code: str | None) -> None: ...


class IntakeProcessor:
    def __init__(
        self,
        store: IntakeStore,
        bridge: IntakeBridge,
        route: Callable[[IntakeRow], Route | None],
        *,
        max_attempts: int = 3,
    ):
        if max_attempts < 1:
            raise RuntimeErrorCode("max_attempts는 1 이상이어야 합니다.")
        self.store = store
        self.bridge = bridge
        self.route = route
        self.max_attempts = max_attempts

    def run_once(self, limit: int = 50) -> dict[str, int]:
        """한 묶음 처리. 업무 오류는 FAILED로 남기고 다음 행으로 간다.

        형식이 깨진 행도 FAILED로 남겨 뒤 행을 막지 않는다. DB 연결 끊김처럼 그 밖의 예외는
        그대로 올려 다음 주기에 다시 시도하게 한다.
        """
        counts = {"DONE": 0, "SKIPPED": 0, "FAILED": 0}
        for row in self.store.pending(limit, self.max_attempts):
            target = self.route(row)
            if target is None:
                self.store.mark(row, "SKIPPED", None)
                counts["SKIPPED"] += 1
                continue
            try:
                self.bridge.ingest(
                    storefront=row.storefront,
                    company_id=row.company_id,
                    kind=target.kind,
                    source_id=target.source_id,
                )
            except RuntimeErrorCode as exc:
                self.store.mark(row, "FAILED", str(exc)[:200])
                counts["FAILED"] += 1
                continue
            except (TypeError, ValueError, KeyError, AttributeError) as exc:
                # 원본 형식이 깨진 행. 표시하지 않으면 같은 행이 대기열 맨 앞을 계속 막는다.
                self.store.mark(row, "FAILED", f"형식 오류: {type(exc).__name__}"[:200])
                counts["FAILED"] += 1
                continue
            self.store.mark(row, "DONE", None)
            counts["DONE"] += 1
        return counts


class MySQLIntakeStore:
    """팀 RDS용 IntakeStore 초안. DB-API 연결(mysql.connector)을 받는다.

    아직 실제 MySQL에서 돌려 보지 않았다(새 표 적용 승인 전). 일회용 MySQL 8.4에서
    021/010 migration 적용 뒤 검증한다. 표 이름에 스키마를 붙여 기본 스키마에 기대지 않는다.
    """

    def __init__(self, connection: Any, database: str):
        if database not in {"dev_database", "buildwise_interior"}:
            raise RuntimeErrorCode("지원하지 않는 DB 이름입니다.")
        self.connection = connection
        self.database = database

    def pending(self, limit: int, max_attempts: int) -> list[IntakeRow]:
        db = self.database
        cursor = self.connection.cursor()
        try:
            cursor.execute(
                f"""SELECT e.storefront, e.company_id, e.session_id, e.seq, e.payload
                    FROM {db}.admin_intake_events e
                    LEFT JOIN {db}.admin_agent_intake_progress p
                      ON p.storefront=e.storefront AND p.company_id=e.company_id
                     AND p.session_id=e.session_id AND p.seq=e.seq
                    WHERE p.status IS NULL OR (p.status='FAILED' AND p.attempts < %s)
                    ORDER BY e.created_at, e.seq LIMIT %s""",
                (max_attempts, limit),
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()
        out = []
        for storefront, company_id, session_id, seq, payload in rows:
            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
            out.append(IntakeRow(storefront, int(company_id), session_id, int(seq), data))
        return out

    def mark(self, row: IntakeRow, status: str, error_code: str | None) -> None:
        db = self.database
        cursor = self.connection.cursor()
        try:
            cursor.execute(
                f"""INSERT INTO {db}.admin_agent_intake_progress
                      (storefront, company_id, session_id, seq, status, attempts, error_code, updated_at)
                    VALUES (%s,%s,%s,%s,%s,1,%s,%s)
                    ON DUPLICATE KEY UPDATE status=VALUES(status), attempts=attempts+1,
                      error_code=VALUES(error_code), updated_at=VALUES(updated_at)""",
                (
                    row.storefront,
                    row.company_id,
                    row.session_id,
                    row.seq,
                    status,
                    error_code,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )
            self.connection.commit()
        finally:
            cursor.close()
