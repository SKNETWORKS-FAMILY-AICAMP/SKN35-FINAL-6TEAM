"""work 패키지 시험이 함께 쓰는 fixture·도우미."""

import itertools

import pytest

from app.admin import store
from app.admin.work import audit

_REF = itertools.count(1)
NOW = "2026-11-30T00:00:00.000Z"


@pytest.fixture()
def db(tmp_path):
    connection = store.connect(tmp_path / "work.sqlite3")
    store.init_schema(connection)
    audit.init_schema(connection)
    yield connection
    connection.close()


@pytest.fixture()
def admin(db):
    staff_id = db.execute(
        """INSERT INTO admin_staff (login_id, password_hash, display_name, role, created_at)
           VALUES ('work_admin', 'x', '시험 관리자', 'ADMIN', ?)""",
        (NOW,),
    ).lastrowid
    return {"user_id": staff_id, "role": "ADMIN", "display_name": "시험 관리자"}


def add_quote(db, lines, total=None):
    """lines = [(part_id, 수량, 단가)]"""
    db.execute(
        "INSERT OR IGNORE INTO users (user_id, display_name, created_at) VALUES (1, '시험 손님', ?)",
        (NOW,),
    )
    for part_id, _, price in lines:
        db.execute(
            """INSERT OR IGNORE INTO parts (part_id, category, brand, name, specs, current_price)
               VALUES (?, 'ram', '시험', ?, '{}', ?)""",
            (part_id, f"시험 부품 {part_id}", price),
        )
    amount = sum(q * p for _, q, p in lines) if total is None else total
    quote_id = db.execute(
        """INSERT INTO quotes (user_id, consultation_type, payment_reference, paid_at, total_amount,
                               performance_goal_snapshot, created_at)
           VALUES (1, 'NEW_BUILD', ?, ?, ?, '{}', ?)""",
        (f"test-{next(_REF)}", NOW, amount, NOW),
    ).lastrowid
    db.executemany(
        """INSERT INTO quote_items (quote_id, part_id, part_name_snapshot, quantity, unit_price,
                                    configuration, selection_basis) VALUES (?, ?, ?, ?, ?, '{}', '{}')""",
        [(quote_id, part_id, f"시험 부품 {part_id}", q, p) for part_id, q, p in lines],
    )
    return quote_id


def build_quote_check(db, total=None):
    from app.admin.work import forms, tools

    run_id, _ = audit.open_run(db, "S1", "EVENT", f"quote:t{next(_REF)}")
    quote_id = add_quote(db, [(101, 2, 50000)], total=total)
    snapshot = tools.run_tool(db, run_id, "read_quote", {"quote_id": quote_id})
    request = {"quote_id": quote_id}
    return run_id, request, forms.build("QUOTE_CHECK", request, {"read_quote": snapshot})


def requests_of(db, run_id):
    return store.rows(
        db.execute(
            "SELECT * FROM admin_team_requests WHERE run_id = ? ORDER BY request_id", (run_id,)
        )
    )


def run_status(db, run_id):
    return audit.status_of(db, run_id)


def outputs_of(db, run_id):
    found = store.rows(
        db.execute("SELECT * FROM admin_outputs WHERE run_id = ? ORDER BY output_id", (run_id,))
    )
    return [{**row, "lines": store.loads(row["lines"], [])} for row in found]
