"""실행·단계 기록. 트랜잭션은 호출자가 store.transaction 으로 연다.

조치와 그 기록을 한 트랜잭션에 넣어, 기록이 실패하면 조치도 되돌린다.
모델 내부 사고 과정은 저장하지 않는다(짧은 결정 사유만).
"""

from pathlib import Path

from app.admin import store
from app.admin.work import COMPANY_ID, RULE_VERSION

SCHEMA = Path(__file__).with_name("sql") / "work_schema.sql"
STATUSES = {"RUNNING", "WAITING_APPROVAL", "ESCALATED", "COMPLETED", "REJECTED", "FAILED"}


def init_schema(db) -> None:
    if store.is_mysql_backend(db):
        # MySQL DDL은 버전 migration으로만 적용한다.
        store.init_schema(db)
        return
    db.executescript(SCHEMA.read_text(encoding="utf-8"))
    _widen_inbound_status(db)


def _widen_inbound_status(db) -> None:
    """1차에 만들어진 admin_inbound 는 CHECK 가 옛 상태라 CONFIRMED·LINKED 를 막는다.

    SQLite 는 CHECK 를 고칠 수 없어 표를 새로 만들어 옮긴다 (2026-12-30).
    """
    found = db.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'admin_inbound'"
    ).fetchone()
    if not found or "CONFIRMED" in (found[0] or ""):
        return
    body = SCHEMA.read_text(encoding="utf-8")
    at = body.index("CREATE TABLE IF NOT EXISTS admin_inbound (")
    create = body[at : body.index(");", at) + 2].replace(
        "admin_inbound (", "admin_inbound_new (", 1
    )
    cols = [row[1] for row in db.execute("PRAGMA table_info(admin_inbound)").fetchall()]
    names = ", ".join(cols)
    db.execute("PRAGMA foreign_keys = OFF")
    db.executescript(
        f"{create}\n"
        f"INSERT INTO admin_inbound_new ({names}) SELECT {names} FROM admin_inbound;\n"
        "DROP TABLE admin_inbound;\n"
        "ALTER TABLE admin_inbound_new RENAME TO admin_inbound;"
    )
    db.execute("PRAGMA foreign_keys = ON")
    db.commit()


def open_run(db, procedure: str, entry: str, source_ref: str) -> tuple[int, bool]:
    """(run_id, 새로 만들었는지). 같은 (절차, 출처)는 실행 하나."""
    when = store.now()
    inserted = db.execute(
        """INSERT INTO admin_work_runs (company_id, procedure, entry, source_ref, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, 'RUNNING', ?, ?) ON CONFLICT (procedure, source_ref) DO NOTHING""",
        (COMPANY_ID, procedure, entry, source_ref, when, when),
    ).rowcount
    run_id = db.execute(
        "SELECT run_id FROM admin_work_runs WHERE procedure = ? AND source_ref = ?",
        (procedure, source_ref),
    ).fetchone()[0]
    return run_id, inserted == 1


def add_step(
    db,
    run_id: int,
    role: str,
    kind: str,
    status: str,
    *,
    input=None,
    output=None,
    check: list[str] | None = None,
    reason: str = "",
    attempt: int = 1,
    approval_required: bool = False,
    approved_by: int | None = None,
) -> int:
    # MySQL은 넣는 표를 바로 다시 읽지 못해(오류 1093) 한 번 감싼 표에서 다음 순번을 읽는다
    return db.execute(
        """INSERT INTO admin_work_steps (run_id, seq, role, kind, status, attempt, input, output, check_result,
                                         reason, rule_version, approval_required, approved_by, created_at)
           VALUES (?, (SELECT n FROM (SELECT COALESCE(MAX(seq), 0) + 1 AS n
                              FROM admin_work_steps WHERE run_id = ?) AS last),
                   ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            run_id,
            run_id,
            role,
            kind,
            status,
            attempt,
            None if input is None else store.dumps(input),
            None if output is None else store.dumps(output),
            None if check is None else store.dumps(check),
            reason,
            RULE_VERSION,
            int(approval_required),
            approved_by,
            store.now(),
        ),
    ).lastrowid


def set_status(db, run_id: int, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"알 수 없는 실행 상태: {status}")
    db.execute(
        "UPDATE admin_work_runs SET status = ?, updated_at = ? WHERE run_id = ?",
        (status, store.now(), run_id),
    )


def status_of(db, run_id: int) -> str | None:
    found = db.execute("SELECT status FROM admin_work_runs WHERE run_id = ?", (run_id,)).fetchone()
    return found[0] if found else None


def steps(db, run_id: int) -> list[dict]:
    return store.rows(
        db.execute("SELECT * FROM admin_work_steps WHERE run_id = ? ORDER BY seq", (run_id,))
    )
