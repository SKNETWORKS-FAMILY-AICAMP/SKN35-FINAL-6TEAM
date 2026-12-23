"""업무 화면용 읽기 전용 목록 API: 결제 견적 · 재고 · 발주서 · 승인함.

SELECT 만 쓴다(쓰기·상태 변경 없음). 결정·다시 처리는 기존 API(work/api.py, routes.py)를 그대로 쓴다.
팀 표(quotes·quote_items·parts·users)는 읽기만 하고, 재고·발주서는 어드민 표(admin_stock_*, admin_outputs)에서 읽는다.
"""

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.admin import agent_api, service, store
from app.admin.security import current_staff, get_db

router = APIRouter(prefix="/api/admin/work")

LIMIT = 200
_QUOTE_REF = re.compile(r"^quote:(\d+)$")


def _quote_no(source_ref: str) -> int | None:
    found = _QUOTE_REF.match(source_ref or "")
    return int(found.group(1)) if found else None


def _s1_runs(db) -> dict[int, dict]:
    """견적 번호 → 그 견적의 S1 실행(run_id, status, updated_at)"""
    found = {}
    for run in store.rows(
        db.execute(
            "SELECT run_id, status, source_ref, updated_at FROM admin_work_runs WHERE procedure = 'S1'"
        )
    ):
        quote_id = _quote_no(run["source_ref"])
        if quote_id is not None:
            found[quote_id] = run
    return found


def _po_status_by_part(db) -> dict[int, str]:
    """부품 번호 → 그 부품이 들어간 가장 최근 발주서 상태"""
    found: dict[int, str] = {}
    for output in store.rows(
        db.execute(
            "SELECT output_id, status, lines FROM admin_outputs WHERE kind = 'PURCHASE_ORDER' ORDER BY output_id"
        )
    ):
        for line in store.loads(output["lines"], []):
            found[line["part_id"]] = output["status"]  # 오래된 것부터 읽어 마지막 값이 남는다
    return found


@router.get("/quotes")
def quotes(
    staff=Depends(current_staff),
    db=Depends(get_db),
    *,
    view: Literal["work", "payments"] = "work",
    search: Annotated[str, Query(max_length=191)] = "",
    today: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=LIMIT)] = 50,
):
    if view == "payments":
        if store.current_mode() != "team":
            raise HTTPException(403, "기업 관리자 로그인이 필요합니다.")
        return service.payment_page(
            db, search=search.strip(), today=today, offset=offset, limit=limit
        )

    runs = _s1_runs(db)
    found = store.rows(
        db.execute(
            """SELECT q.quote_id, q.user_id, u.display_name AS customer, q.paid_at, q.total_amount,
                  (SELECT COALESCE(SUM(i.quantity * i.unit_price), 0) FROM quote_items i WHERE i.quote_id = q.quote_id) AS items_total,
                  (SELECT COUNT(*) FROM quote_items i WHERE i.quote_id = q.quote_id) AS item_count
           FROM quotes q JOIN users u ON u.user_id = q.user_id
           ORDER BY q.paid_at DESC, q.quote_id DESC LIMIT ?""",
            (LIMIT,),
        )
    )
    for quote in found:
        quote["total_amount"] = round(quote["total_amount"])
        quote["items_total"] = round(quote["items_total"])
        run = runs.get(quote["quote_id"])
        quote["run"] = {"run_id": run["run_id"], "status": run["status"]} if run else None
    return found


@router.get("/quotes/{quote_id}")
def quote_detail(quote_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    head = store.row(
        db.execute(
            """SELECT q.quote_id, q.user_id, u.display_name AS customer, q.paid_at, q.total_amount
           FROM quotes q JOIN users u ON u.user_id = q.user_id WHERE q.quote_id = ?""",
            (quote_id,),
        )
    )
    if head is None:
        raise HTTPException(404, "견적을 찾을 수 없습니다.")
    source = f"quote:{quote_id}"
    items = store.rows(
        db.execute(
            """SELECT i.part_id, i.part_name_snapshot AS name, p.category, i.quantity, i.unit_price,
                  EXISTS (SELECT 1 FROM admin_stock_moves m WHERE m.source_ref = ? AND m.part_id = i.part_id) AS stocked
           FROM quote_items i LEFT JOIN parts p ON p.part_id = i.part_id
           WHERE i.quote_id = ? ORDER BY i.quote_item_id""",
            (source, quote_id),
        )
    )
    for item in items:
        item["unit_price"] = round(item["unit_price"])
        item["stocked"] = bool(item["stocked"])
    run = _s1_runs(db).get(quote_id)
    steps, outputs = [], []
    if run:
        steps = store.rows(
            db.execute(
                "SELECT seq, role, kind, status, reason FROM admin_work_steps WHERE run_id = ? ORDER BY seq",
                (run["run_id"],),
            )
        )
        outputs = store.rows(
            db.execute(
                "SELECT output_id, status FROM admin_outputs WHERE run_id = ? AND kind = 'PURCHASE_ORDER' ORDER BY output_id",
                (run["run_id"],),
            )
        )
    return {
        **head,
        "total_amount": round(head["total_amount"]),
        "items": items,
        "items_total": sum(i["quantity"] * i["unit_price"] for i in items),
        "run": run,
        "steps": steps,
        "outputs": outputs,
    }


@router.get("/stock")
def stock_list(staff=Depends(current_staff), db=Depends(get_db)):
    pending = _po_status_by_part(db)
    found = store.rows(
        db.execute(
            """SELECT i.part_id, COALESCE(p.name, '부품 ' || i.part_id) AS name, p.category, i.safety_stock, i.order_qty,
                  (SELECT COALESCE(SUM(m.delta), 0) FROM admin_stock_moves m WHERE m.part_id = i.part_id) AS on_hand
           FROM admin_stock_items i LEFT JOIN parts p ON p.part_id = i.part_id
           ORDER BY i.part_id"""
        )
    )
    for item in found:
        item["po_status"] = (
            pending.get(item["part_id"]) if item["on_hand"] < item["safety_stock"] else None
        )
    return found


@router.get("/stock/{part_id}/moves")
def stock_moves(part_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    if (
        db.execute("SELECT 1 FROM admin_stock_items WHERE part_id = ?", (part_id,)).fetchone()
        is None
    ):
        raise HTTPException(404, "재고에 등록되지 않은 부품입니다.")
    moves = store.rows(
        db.execute(
            "SELECT move_id, delta, reason, source_ref, run_id, created_at FROM admin_stock_moves WHERE part_id = ? ORDER BY move_id",
            (part_id,),
        )
    )
    left = 0
    for move in moves:
        left += move["delta"]
        move["balance"] = left
        move["quote_id"] = _quote_no(move["source_ref"])
    return moves


def _order_rows(db) -> list[dict]:
    found = store.rows(
        db.execute(
            """SELECT o.output_id, o.run_id, o.version, o.status, o.lines, o.created_at, o.path,
                  r.source_ref, r.status AS run_status
           FROM admin_outputs o JOIN admin_work_runs r ON r.run_id = o.run_id
           WHERE o.kind = 'PURCHASE_ORDER' ORDER BY o.output_id DESC LIMIT ?""",
            (LIMIT,),
        )
    )
    parts = {
        r["part_id"]: r
        for r in db.execute(
            "SELECT part_id, safety_stock, order_qty FROM admin_stock_items"
        ).fetchall()
    }
    for order in found:
        order["file_name"] = re.split(r"[\\/]", order.pop("path"))[
            -1
        ]  # 서버 경로는 내보내지 않는다
        order["lines"] = store.loads(order["lines"], [])
        order["quote_id"] = _quote_no(order["source_ref"])
        for line in order["lines"]:
            setting = parts.get(line["part_id"])
            line["safety_stock"] = setting["safety_stock"] if setting else None
            line["order_qty"] = setting["order_qty"] if setting else None
    return found


@router.get("/orders")
def orders(staff=Depends(current_staff), db=Depends(get_db)):
    return _order_rows(db)


@router.get("/approvals")
def approvals(staff=Depends(current_staff), db=Depends(get_db)):
    """사람이 정해야 하는 일(발주 승인 · 합계 불일치 보류 · 고객 차단 확인)과 처리한 일을 한 목록으로."""
    items = []
    for order in _order_rows(db):
        items.append(
            {
                "key": f"po:{order['run_id']}",
                "kind": "po",
                "open": order["status"] == "DRAFT",
                "status": order["status"],
                "at": order["created_at"],
                "run_id": order["run_id"],
                "quote_id": order["quote_id"],
                "lines": order["lines"],
            }
        )
    for run in store.rows(
        db.execute(
            """SELECT run_id, status, source_ref, updated_at FROM admin_work_runs
               WHERE procedure = 'S1' AND status IN ('ESCALATED', 'FAILED') ORDER BY run_id DESC LIMIT ?""",
            (LIMIT,),
        )
    ):
        items.append(
            {
                "key": f"hold:{run['run_id']}",
                "kind": "hold",
                "open": True,
                "status": run["status"],
                "at": run["updated_at"],
                "run_id": run["run_id"],
                "quote_id": _quote_no(run["source_ref"]),
            }
        )
    for flag in store.rows(
        db.execute(
            """SELECT a.flag_id, a.user_id, a.consultation_id, a.kind, a.matched_text, a.status, a.created_at,
                      u.display_name AS customer, r.display_name AS requested_by_name
               FROM admin_abuse_flags a JOIN users u ON u.user_id = a.user_id
               LEFT JOIN admin_staff r ON r.staff_id = a.requested_by
               ORDER BY a.flag_id DESC LIMIT ?""",
            (LIMIT,),
        )
    ):
        items.append(
            {
                "key": f"block:{flag['flag_id']}",
                "kind": "block",
                "open": flag["status"] in ("OPEN", "REQUESTED"),
                "status": flag["status"],
                "at": flag["created_at"],
                "flag_id": flag["flag_id"],
                "user_id": flag["user_id"],
                "customer": flag["customer"],
                "consultation_id": flag["consultation_id"],
                "matched_text": flag["matched_text"],
                "flag_kind": flag["kind"],
                "requested_by_name": flag["requested_by_name"],
            }
        )
    items.extend(agent_api.inbox_items())  # 에이전트 이용 정지 후보 등(승인함 하나로, S6)
    items.sort(key=lambda item: item["at"], reverse=True)
    return items
