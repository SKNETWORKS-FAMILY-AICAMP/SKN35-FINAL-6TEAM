"""업무 실행 API. 로그인·역할 검사는 기존 어드민 security 를 그대로 쓴다."""

import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.admin import store
from app.admin.security import current_staff, get_db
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


def _named_steps(db, steps: list[dict]) -> list[dict]:
    """사유에 적힌 '부품 102'를 상품 이름으로 바꾼다."""
    pattern = r"부품 (\d+)"
    ids = sorted({int(n) for step in steps for n in re.findall(pattern, step["reason"] or "")})
    if not ids:
        return steps
    marks = ",".join("?" for _ in ids)
    names = {
        str(row["part_id"]): row["name"]
        for row in store.rows(
            db.execute(f"SELECT part_id, name FROM parts WHERE part_id IN ({marks})", ids)
        )
    }
    return [
        {
            **step,
            "reason": re.sub(pattern, lambda m: names.get(m[1], m[0]), step["reason"] or ""),
        }
        for step in steps
    ]


def _unregistered(db, run: dict) -> list[dict]:
    if run["status"] != "ESCALATED" or not run["source_ref"].startswith("quote:"):
        return []
    return store.rows(
        db.execute(
            """SELECT i.part_id, MAX(i.part_name_snapshot) AS name, SUM(i.quantity) AS quantity
               FROM quote_items i LEFT JOIN admin_stock_items s ON s.part_id = i.part_id
               WHERE i.quote_id = ? AND s.part_id IS NULL GROUP BY i.part_id ORDER BY i.part_id""",
            (int(run["source_ref"].removeprefix("quote:")),),
        )
    )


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
    run = _run_row(db, run_id)
    outputs = _decoded(db, "admin_outputs", "output_id", run_id, ("lines",))
    for output in outputs:
        output["file_name"] = Path(output.pop("path")).name  # 서버 경로는 내보내지 않는다
    return {
        "run": run,
        # 멈춘 견적에서 아직 재고에 없는 상품. 등록하면 다시 처리할 수 있다
        "unregistered": _unregistered(db, run),
        "steps": _named_steps(
            db,
            _decoded(db, "admin_work_steps", "seq", run_id, ("input", "output", "check_result")),
        ),
        "requests": _decoded(
            db, "admin_team_requests", "request_id", run_id, ("request", "response")
        ),
        "tool_runs": _decoded(db, "admin_tool_runs", "tool_run_id", run_id, ("params", "result")),
        "outputs": outputs,
    }


@router.post("/runs/{run_id}/decision")
def decision(run_id: int, body: DecisionIn, staff=Depends(current_staff), db=Depends(get_db)):
    _run_row(db, run_id)
    try:
        status = approval.decide(db, run_id, staff, body.approve, body.note)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return {"run_id": run_id, "status": status}


class StockIn(BaseModel):
    part_id: int
    safety_stock: int = Field(ge=0, le=100_000)
    order_qty: int = Field(ge=1, le=100_000)
    initial: int = Field(ge=0, le=100_000)


@router.post("/stock/register", status_code=201)
def register_stock(body: StockIn, staff=Depends(current_staff), db=Depends(get_db)):
    """재고에 없는 상품을 등록한다. 이미 있으면 바꾸지 않는다(수량은 재고 현황에서 고친다)."""
    if db.execute("SELECT 1 FROM parts WHERE part_id = ?", (body.part_id,)).fetchone() is None:
        raise HTTPException(404, "상품을 찾을 수 없습니다.")
    with store.transaction(db):
        if stock.on_hand(db, body.part_id) is not None:
            raise HTTPException(409, "이미 재고에 등록된 상품입니다.")
        run_id, _ = audit.open_run(db, "STOCK_REGISTER", "EVENT", f"part:{body.part_id}")
        stock.register(
            db,
            body.part_id,
            body.safety_stock,
            body.order_qty,
            body.initial,
            run_id=run_id,
            approved_by=staff["user_id"],
        )
        audit.add_step(
            db,
            run_id,
            "사람",
            "ACTION",
            "OK",
            output=body.model_dump(),
            reason=f"재고 등록(처음 수량 {body.initial}개)",
            approved_by=staff["user_id"],
        )
        audit.set_status(db, run_id, "COMPLETED")
    return {"part_id": body.part_id}


@router.post("/demo-stock")
def demo_stock(body: QuoteIn, staff=Depends(current_staff), db=Depends(get_db)):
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
