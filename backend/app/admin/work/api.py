"""업무 실행 API. 로그인·역할 검사는 기존 어드민 security 를 그대로 쓴다."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.admin import store
from app.admin.security import current_staff, get_db, require_admin
from app.admin.work import approval, audit, s1, stock

router = APIRouter(prefix="/api/admin/work")

# 시연용 재고값. 팀 데이터에 재고가 없다.
DEMO_SAFETY, DEMO_ORDER_QTY, DEMO_INITIAL = 3, 5, 10


class QuoteIn(BaseModel):
    quote_id: int


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=300)


def _quote_parts(db, quote_id: int) -> list[int]:
    if db.execute("SELECT 1 FROM quotes WHERE quote_id = ?", (quote_id,)).fetchone() is None:
        raise HTTPException(404, "견적을 찾을 수 없습니다.")
    return [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT part_id FROM quote_items WHERE quote_id = ? ORDER BY part_id",
            (quote_id,),
        )
    ]


def _run_row(db, run_id: int) -> dict:
    found = store.row(db.execute("SELECT * FROM admin_work_runs WHERE run_id = ?", (run_id,)))
    if found is None:
        raise HTTPException(404, "실행을 찾을 수 없습니다.")
    return found


def _decoded(db, table: str, order: str, run_id: int, columns: tuple[str, ...]) -> list[dict]:
    found = store.rows(
        db.execute(f"SELECT * FROM {table} WHERE run_id = ? ORDER BY {order}", (run_id,))
    )
    return [{**row, **{c: store.loads(row[c], None) for c in columns}} for row in found]


@router.post("/s1")
def start_s1(body: QuoteIn, staff=Depends(current_staff), db=Depends(get_db)):
    _quote_parts(db, body.quote_id)
    run_id = s1.run(db, body.quote_id)
    return {"run_id": run_id, "status": audit.status_of(db, run_id)}


@router.get("/runs")
def runs(staff=Depends(current_staff), db=Depends(get_db)):
    return store.rows(db.execute("SELECT * FROM admin_work_runs ORDER BY run_id DESC LIMIT 50"))


@router.get("/runs/{run_id}")
def run_detail(run_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    outputs = _decoded(db, "admin_outputs", "output_id", run_id, ("lines",))
    for output in outputs:
        output["file_name"] = Path(output.pop("path")).name  # 서버 경로는 내보내지 않는다
    return {
        "run": _run_row(db, run_id),
        "steps": _decoded(
            db, "admin_work_steps", "seq", run_id, ("input", "output", "check_result")
        ),
        "requests": _decoded(
            db, "admin_team_requests", "request_id", run_id, ("request", "response")
        ),
        "tool_runs": _decoded(db, "admin_tool_runs", "tool_run_id", run_id, ("params", "result")),
        "outputs": outputs,
    }


@router.post("/runs/{run_id}/decision")
def decision(run_id: int, body: DecisionIn, staff=Depends(require_admin), db=Depends(get_db)):
    _run_row(db, run_id)
    try:
        status = approval.decide(db, run_id, staff, body.approve, body.note)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return {"run_id": run_id, "status": status}


@router.post("/demo-stock")
def demo_stock(body: QuoteIn, staff=Depends(require_admin), db=Depends(get_db)):
    part_ids = _quote_parts(db, body.quote_id)
    with store.transaction(db):
        missing = [p for p in part_ids if stock.on_hand(db, p) is None]
        if missing:  # 재고를 만드는 것도 조치라 누가 했는지 같은 트랜잭션에 남긴다
            run_id, _ = audit.open_run(db, "DEMO_STOCK", "EVENT", f"quote:{body.quote_id}")
            for part_id in missing:
                stock.register(
                    db,
                    part_id,
                    DEMO_SAFETY,
                    DEMO_ORDER_QTY,
                    DEMO_INITIAL,
                    run_id=run_id,
                    approved_by=staff["user_id"],
                )
            audit.add_step(
                db,
                run_id,
                "사람",
                "ACTION",
                "OK",
                output={"registered": missing},
                reason="시연용 재고 등록",
                approved_by=staff["user_id"],
            )
            audit.set_status(db, run_id, "COMPLETED")
    return {"demo": True, "registered": missing}
