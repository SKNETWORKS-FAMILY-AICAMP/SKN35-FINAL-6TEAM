import sqlite3

import pytest
from admin_work_fixtures import add_quote, outputs_of, run_status

from app.admin.work import approval, audit, outputs, s1, stock


def seed_one(db, on_hand, qty=2, safety=3, total=None):
    quote_id = add_quote(db, [(101, qty, 50000)], total=total)
    stock.register(db, 101, safety_stock=safety, order_qty=5, initial=on_hand)
    return quote_id


def test_shortage_goes_to_approval_and_deducts_once(db, tmp_path):
    quote_id = seed_one(db, on_hand=4)
    run_id = s1.run(db, quote_id, out_dir=tmp_path)
    assert s1.run(db, quote_id, out_dir=tmp_path) == run_id
    assert stock.on_hand(db, 101) == 2
    assert run_status(db, run_id) == "WAITING_APPROVAL"
    [draft] = outputs_of(db, run_id)
    assert draft["status"] == "DRAFT" and draft["lines"][0]["quantity"] == 5
    assert draft["lines"][0]["unit_price"] is None


def test_enough_stock_completes_without_order(db, tmp_path):
    run_id = s1.run(db, seed_one(db, on_hand=20), out_dir=tmp_path)
    assert run_status(db, run_id) == "COMPLETED" and outputs_of(db, run_id) == []


@pytest.mark.parametrize("on_hand, total", [(1, None), (10, 1)])  # 재고 모자람 / 합계 불일치
def test_problem_quote_escalates_without_deduction(db, tmp_path, on_hand, total):
    run_id = s1.run(db, seed_one(db, on_hand=on_hand, total=total), out_dir=tmp_path)
    assert run_status(db, run_id) == "ESCALATED" and stock.on_hand(db, 101) == on_hand


def test_unregistered_part_escalates(db, tmp_path):
    run_id = s1.run(db, add_quote(db, [(777, 1, 1000)]), out_dir=tmp_path)
    assert run_status(db, run_id) == "ESCALATED"
    assert db.execute("SELECT COUNT(*) FROM admin_stock_moves").fetchone()[0] == 0


def test_escalated_run_can_be_processed_again(db, tmp_path):
    quote_id = add_quote(db, [(101, 2, 50000)])
    run_id = s1.run(db, quote_id, out_dir=tmp_path)
    assert run_status(db, run_id) == "ESCALATED"
    stock.register(db, 101, safety_stock=3, order_qty=5, initial=20)
    assert s1.run(db, quote_id, out_dir=tmp_path) == run_id
    assert run_status(db, run_id) == "COMPLETED" and stock.on_hand(db, 101) == 18


def test_audit_failure_blocks_deduction(db, tmp_path):
    quote_id = seed_one(db, on_hand=10)
    db.execute("""CREATE TRIGGER block_audit BEFORE INSERT ON admin_work_steps
                  WHEN NEW.kind = 'ACTION' BEGIN SELECT RAISE(ABORT, 'audit down'); END""")
    with pytest.raises(sqlite3.DatabaseError):
        s1.run(db, quote_id, out_dir=tmp_path)
    assert stock.on_hand(db, 101) == 10
    db.execute("DROP TRIGGER block_audit")
    s1.run(db, quote_id, out_dir=tmp_path)  # FAILED 실행을 다시 처리
    assert stock.on_hand(db, 101) == 8


def test_pending_order_is_not_duplicated(db, tmp_path):
    first = s1.run(db, seed_one(db, on_hand=4), out_dir=tmp_path)
    second = s1.run(db, add_quote(db, [(101, 1, 50000)]), out_dir=tmp_path)
    assert outputs_of(db, first) and outputs_of(db, second) == []
    assert run_status(db, second) == "COMPLETED"


def test_only_admin_decides_once(db, tmp_path, admin):
    run_id = s1.run(db, seed_one(db, on_hand=4), out_dir=tmp_path)
    with pytest.raises(PermissionError):
        approval.decide(db, run_id, {**admin, "role": "AGENT"}, True)
    assert approval.decide(db, run_id, admin, True) == "COMPLETED"
    assert outputs_of(db, run_id)[0]["status"] == "CONFIRMED"
    assert audit.steps(db, run_id)[-1]["approved_by"] == admin["user_id"]
    with pytest.raises(ValueError):
        approval.decide(db, run_id, admin, False)


def test_rejection_marks_order_rejected(db, tmp_path, admin):
    run_id = s1.run(db, seed_one(db, on_hand=4), out_dir=tmp_path)
    assert approval.decide(db, run_id, admin, False, "수량 확인 필요") == "REJECTED"
    assert outputs_of(db, run_id)[0]["status"] == "REJECTED"


def test_csv_neutralizes_formula_names(db, tmp_path):
    run_id, _ = audit.open_run(db, "S1", "EVENT", "quote:csv")
    line = {
        "part_id": 1,
        "name": "=1+1",
        "quantity": 1,
        "unit_price": None,
        "amount": None,
        "reference_price": 10,
    }
    outputs.write_purchase_order(db, run_id, [line], tmp_path)
    assert "'=1+1" in next(tmp_path.glob("PO_*.csv")).read_text(encoding="utf-8-sig")


def test_run_stuck_in_running_is_picked_up_after_a_while(db, tmp_path):
    quote_id = seed_one(db, on_hand=20)
    run_id, _ = audit.open_run(
        db, "S1", "EVENT", f"quote:{quote_id}"
    )  # 처리 중 프로세스가 죽은 상태
    assert s1.run(db, quote_id, out_dir=tmp_path) == run_id
    assert (
        run_status(db, run_id) == "RUNNING" and stock.on_hand(db, 101) == 20
    )  # 방금 것은 건드리지 않음
    db.execute(
        "UPDATE admin_work_runs SET updated_at = '2000-01-01T00:00:00.000Z' WHERE run_id = ?",
        (run_id,),
    )
    s1.run(db, quote_id, out_dir=tmp_path)
    assert run_status(db, run_id) == "COMPLETED" and stock.on_hand(db, 101) == 18
