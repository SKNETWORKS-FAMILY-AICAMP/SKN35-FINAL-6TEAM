"""사람 승인·반려. AI 검토와 별개이며, 외부로 보내지 않는다."""

from app.admin import store
from app.admin.work import audit


def decide(db, run_id: int, staff: dict, approve: bool, note: str = "") -> str:
    if staff.get("role") != "ADMIN":
        raise PermissionError("이 계정으로는 발주를 승인할 수 없습니다.")
    output_status, run_status = ("CONFIRMED", "COMPLETED") if approve else ("REJECTED", "REJECTED")
    with store.transaction(db):  # 상태 확인·변경·기록을 한 번에
        if audit.status_of(db, run_id) != "WAITING_APPROVAL":
            raise ValueError("승인 대기 중인 실행이 아닙니다.")
        db.execute(
            "UPDATE admin_outputs SET status = ? WHERE run_id = ? AND status = 'DRAFT'",
            (output_status, run_id),
        )
        audit.add_step(
            db,
            run_id,
            "사람",
            "APPROVAL",
            "OK" if approve else "REJECTED",
            reason=note[:300],
            approval_required=True,
            approved_by=staff["user_id"],
        )
        audit.set_status(db, run_id, run_status)
    return run_status
