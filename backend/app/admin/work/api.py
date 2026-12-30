"""업무 실행 API. 로그인·역할 검사는 기존 어드민 security 를 그대로 쓴다."""

import re
from base64 import b64decode
from binascii import Error as BinasciiError
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.admin import events, store
from app.admin.security import current_staff, get_db
from app.admin.work import approval, audit, inbound, purchase, s1, stock

router = APIRouter(prefix="/api/admin/work")


# 판매 중지 표시에 쓰는 계획 이름 (admin_focus_parts.plan)
def _log(db, type_: str, message: str, staff: dict) -> None:
    """작업 로그에 한 줄 남긴다. 기록이 실패해도 업무는 막지 않는다 (2026-12-30)."""
    try:
        with store.transaction(db):
            events.append(db, type_, message, actor=staff.get("display_name") or "직원")
    except Exception:  # 기록 실패로 업무를 막지 않는다
        pass


PAUSE_PLAN = "판매 중지"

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
    _log(
        db,
        "stock.registered",
        f"재고 등록 · 상품 {body.part_id}번 (처음 수량 {body.initial}개)",
        staff,
    )
    return {"part_id": body.part_id}


class StockBulkIn(BaseModel):
    """고른 상품 여럿의 재고 관리 값을 한 번에 고친다 (2026-12-30 사용자 요청)."""

    part_ids: list[int] = Field(min_length=1, max_length=500)
    safety_stock: int = Field(ge=0, le=100_000)
    order_qty: int = Field(ge=1, le=100_000)


@router.post("/stock/bulk")
def bulk_stock_settings(body: StockBulkIn, staff=Depends(current_staff), db=Depends(get_db)):
    """안전재고·발주 단위만 바꾼다. 수량은 건드리지 않는다(입출고 기록으로만 움직인다)."""
    with store.transaction(db):
        found = [
            row["part_id"]
            for row in store.rows(
                db.execute(
                    f"SELECT part_id FROM parts WHERE part_id IN ({','.join('?' * len(body.part_ids))})",
                    tuple(body.part_ids),
                )
            )
        ]
        if not found:
            raise HTTPException(404, "상품을 찾을 수 없습니다.")
        for part_id in found:
            db.execute(
                """INSERT INTO admin_stock_items (part_id, safety_stock, order_qty)
                        VALUES (?, ?, ?)
                   ON CONFLICT(part_id) DO UPDATE
                        SET safety_stock = excluded.safety_stock,
                            order_qty = excluded.order_qty""",
                (part_id, body.safety_stock, body.order_qty),
            )
    _log(db, "stock.updated", f"재고 기준 일괄 수정 · {len(found)}종", staff)
    return {"changed": len(found)}


class StockPauseIn(BaseModel):
    """고른 상품 여럿의 판매를 멈추거나 다시 연다 (2026-12-30 사용자 요청).

    팀 parts 표는 읽기만 하므로, 중지 표시는 어드민 표(admin_focus_parts)에 남긴다.
    """

    part_ids: list[int] = Field(min_length=1, max_length=500)
    paused: bool
    reason: str = Field(default="", max_length=200)


class ReceiveLine(BaseModel):
    part_id: int
    quantity: int = Field(ge=1, le=100_000)


class ReceiveIn(BaseModel):
    """확정된 발주서가 들어왔을 때 상품 관리에서 입고를 찍는다 (2026-12-30 사용자 요청)."""

    run_id: int
    lines: list[ReceiveLine] = Field(min_length=1, max_length=200)


@router.post("/stock/receive")
def receive_stock(body: ReceiveIn, staff=Depends(current_staff), db=Depends(get_db)):
    """발주서 품목을 입고로 기록한다. 판매자가 수량을 고쳐 보낼 수 있다.

    같은 발주서의 같은 상품은 한 번만 들어간다(source_ref 가 UNIQUE).
    재고 관리에 올리지 않은 상품은 먼저 등록해야 입고할 수 있다.
    """
    run = db.execute(
        """SELECT o.status FROM admin_outputs o
            WHERE o.run_id = ? AND o.kind = 'PURCHASE_ORDER'
            ORDER BY o.output_id DESC LIMIT 1""",
        (body.run_id,),
    ).fetchone()
    if run is None:
        raise HTTPException(404, "발주서를 찾을 수 없습니다.")
    if run["status"] != "CONFIRMED":
        raise HTTPException(409, "확정된 발주서만 입고할 수 있습니다.")
    when = store.now()
    taken = 0
    with store.transaction(db):
        for line in body.lines:
            listed = db.execute(
                "SELECT 1 FROM admin_stock_items WHERE part_id = ?", (line.part_id,)
            ).fetchone()
            if listed is None:
                raise HTTPException(409, "재고 관리에 등록되지 않은 상품이 있습니다.")
            taken += db.execute(
                """INSERT OR IGNORE INTO admin_stock_moves
                       (part_id, delta, reason, source_ref, approved_by, run_id, created_at)
                   VALUES (?, ?, '발주 입고', ?, ?, ?, ?)""",
                (
                    line.part_id,
                    line.quantity,
                    f"po-in:{body.run_id}:{line.part_id}",
                    staff["user_id"],
                    body.run_id,
                    when,
                ),
            ).rowcount
    _log(
        db,
        "stock.received",
        f"발주 입고 승인 · 발주서 {body.run_id}번 {taken}품목",
        staff,
    )
    return {"run_id": body.run_id, "received": taken}


class RejectIn(BaseModel):
    """발주서를 다시 서류 확인으로 돌려보낸다 (2026-12-30 사용자 요청)."""

    run_id: int
    reason: str = Field(default="", max_length=300)


@router.post("/stock/reject")
def reject_order(body: RejectIn, staff=Depends(current_staff), db=Depends(get_db)):
    """입고를 반려한다. 발주서를 '결정 대기(DRAFT)' 로 되돌려 다시 서류를 보게 한다.

    이미 입고를 찍은 발주서는 되돌리지 않는다(입출고 기록이 남아 있기 때문).
    """
    row = db.execute(
        """SELECT o.output_id, o.status FROM admin_outputs o
            WHERE o.run_id = ? AND o.kind = 'PURCHASE_ORDER'
            ORDER BY o.output_id DESC LIMIT 1""",
        (body.run_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "발주서를 찾을 수 없습니다.")
    if row["status"] != "CONFIRMED":
        raise HTTPException(409, "확정된 발주서만 반려할 수 있습니다.")
    taken = db.execute(
        "SELECT 1 FROM admin_stock_moves WHERE run_id = ? LIMIT 1", (body.run_id,)
    ).fetchone()
    if taken is not None:
        raise HTTPException(409, "이미 입고한 발주서는 반려할 수 없습니다.")
    with store.transaction(db):
        db.execute(
            "UPDATE admin_outputs SET status = 'DRAFT' WHERE output_id = ?",
            (row["output_id"],),
        )
        audit.add_step(
            db,
            body.run_id,
            "사람",
            "REVIEW",
            "REJECTED",
            reason=(body.reason or "상품 관리에서 입고 반려")[:300],
            approval_required=True,
            approved_by=staff["user_id"],
        )
        audit.set_status(db, body.run_id, "WAITING_APPROVAL")
    _log(db, "stock.rejected", f"발주 입고 반려 · 발주서 {body.run_id}번", staff)
    return {"run_id": body.run_id, "status": "DRAFT"}


@router.delete("/stock/{part_id}")
def unregister_stock(part_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """재고 관리에서 뺀다 (2026-12-30).

    팀 상품 자료는 지우지 않는다. 어드민이 정한 안전재고·발주 단위만 없애
    '미등록'으로 되돌린다. 입출고 기록은 그대로 남는다.
    """
    with store.transaction(db):
        gone = db.execute("DELETE FROM admin_stock_items WHERE part_id = ?", (part_id,)).rowcount
    if not gone:
        raise HTTPException(404, "재고 관리에 등록된 상품이 아닙니다.")
    _log(db, "stock.dropped", f"재고 관리 해제 · 상품 {part_id}번", staff)
    return {"part_id": part_id}


@router.post("/stock/pause")
def pause_stock(body: StockPauseIn, staff=Depends(current_staff), db=Depends(get_db)):
    marks = ",".join("?" * len(body.part_ids))
    with store.transaction(db):
        found = [
            row["part_id"]
            for row in store.rows(
                db.execute(
                    f"SELECT part_id FROM parts WHERE part_id IN ({marks})",
                    tuple(body.part_ids),
                )
            )
        ]
        if not found:
            raise HTTPException(404, "상품을 찾을 수 없습니다.")
        now = store.now()
        if body.paused:
            for part_id in found:
                already = db.execute(
                    """SELECT focus_id FROM admin_focus_parts
                        WHERE part_id = ? AND plan = ? AND removed_at IS NULL""",
                    (part_id, PAUSE_PLAN),
                ).fetchone()
                if already is None:
                    db.execute(
                        """INSERT INTO admin_focus_parts
                               (part_id, reason, plan, added_by, added_at)
                           VALUES (?, ?, ?, ?, ?)""",
                        (part_id, body.reason[:200], PAUSE_PLAN, staff["display_name"], now),
                    )
        else:
            # 자리표는 실제로 찾은 상품 수에 맞춘다 (없는 번호가 섞여 들어올 수 있다)
            db.execute(
                f"""UPDATE admin_focus_parts SET removed_at = ?
                     WHERE plan = ? AND removed_at IS NULL
                       AND part_id IN ({",".join("?" * len(found))})""",
                (now, PAUSE_PLAN, *found),
            )
    _log(
        db,
        "stock.paused",
        f"{'판매 중지' if body.paused else '판매 재개'} · {len(found)}종",
        staff,
    )
    return {"changed": len(found), "paused": body.paused}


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


# ---------- 발주·입고 (서류로 돌아가는 입고, 2026-12-30) ----------


class LineFixIn(BaseModel):
    line_id: int
    accepted: int = Field(ge=0, le=100000)
    rejected: int = Field(ge=0, le=100000)


class PickPartIn(BaseModel):
    line_id: int
    part_id: int


class UploadFileIn(BaseModel):
    filename: str = Field(max_length=200)
    # base64. 서류 한 장이 수십 KB 라 JSON 으로 받아도 넉넉하다.
    content: str = Field(max_length=11_000_000)


class UploadIn(BaseModel):
    files: list[UploadFileIn] = Field(min_length=1, max_length=20)


class InboundDecisionIn(BaseModel):
    note: str = Field(default="", max_length=300)


class LinkManyIn(BaseModel):
    inbound_ids: list[int] = Field(min_length=1, max_length=50)
    note: str = Field(default="", max_length=300)


def _inbound(call, *args):
    """inbound 쪽 오류를 화면이 읽을 수 있는 메시지로 바꾼다."""
    try:
        return call(*args)
    except inbound.InboundError as error:
        raise HTTPException(409, str(error)) from None
    except stock.StockError as error:
        raise HTTPException(409, str(error)) from None


@router.get("/inbound")
def inbound_list(status: str = "", staff=Depends(current_staff), db=Depends(get_db)):
    """입고 작업함 목록."""
    return {"rows": inbound.listing(db, status.strip()), "storefront": store.current_storefront()}


@router.get("/inbound/{inbound_id}")
def inbound_detail(inbound_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """입고 건 하나. 읽은 값·확정 값·차이·합계를 모두 담아 보낸다."""
    return _inbound(inbound.detail, db, inbound_id)


@router.post("/inbound/upload")
def inbound_upload(body: UploadIn, staff=Depends(current_staff), db=Depends(get_db)):
    """서류를 올린다. 봇이 읽어 거래별로 묶는다. 재고는 아직 바뀌지 않는다.

    파일은 base64 로 받는다. multipart 를 쓰려면 바깥 라이브러리가 하나 더 필요한데,
    서류가 한 장에 수십 KB 라 그럴 까닭이 없다.
    """
    uploads: list[tuple[str, bytes]] = []
    for item in body.files:
        try:
            data = b64decode(item.content, validate=True)
        except BinasciiError, ValueError:
            raise HTTPException(400, f"'{item.filename}' 을 읽지 못했습니다.") from None
        if len(data) > 8_000_000:
            raise HTTPException(400, f"'{item.filename}' 이 너무 큽니다(8MB 넘음).")
        uploads.append((item.filename, data))
    ids = _inbound(inbound.take, db, staff, uploads, store.current_storefront())
    _log(db, "stock.received", f"입고 서류 {len(uploads)}장 올림 · 거래 {len(ids)}건", staff)
    return {"inbound_ids": ids, "rows": inbound.listing(db)}


@router.post("/inbound/{inbound_id}/line")
def inbound_fix_line(
    inbound_id: int, body: LineFixIn, staff=Depends(current_staff), db=Depends(get_db)
):
    """사람이 정상·격리 수를 고친다."""
    _inbound(inbound.fix_line, db, inbound_id, body.line_id, body.accepted, body.rejected)
    return _inbound(inbound.detail, db, inbound_id)


@router.post("/inbound/{inbound_id}/part")
def inbound_pick_part(
    inbound_id: int, body: PickPartIn, staff=Depends(current_staff), db=Depends(get_db)
):
    """봇이 못 맞춘 품목을 사람이 고른다."""
    _inbound(inbound.pick_part, db, inbound_id, body.line_id, body.part_id)
    return _inbound(inbound.detail, db, inbound_id)


@router.post("/inbound/{inbound_id}/confirm")
def inbound_confirm(
    inbound_id: int, body: InboundDecisionIn, staff=Depends(current_staff), db=Depends(get_db)
):
    """'이상없음' — 입고 서류로 등록한다. 재고는 아직 안 바뀐다."""
    done = _inbound(inbound.confirm, db, inbound_id, staff, body.note)
    _log(db, "stock.received", f"입고 서류 등록 · 이상없음 확인 ({inbound_id}번)", staff)
    return done | {"detail": _inbound(inbound.detail, db, inbound_id)}


@router.post("/inbound/{inbound_id}/link")
def inbound_link(
    inbound_id: int, body: InboundDecisionIn, staff=Depends(current_staff), db=Depends(get_db)
):
    """재고 현황에 연동한다. 정상 수량만 들어간다."""
    done = _inbound(inbound.link_stock, db, inbound_id, staff, body.note)
    _log(db, "stock.received", f"재고 연동 · 정상 {done['accepted']}개", staff)
    return done | {"detail": _inbound(inbound.detail, db, inbound_id)}


@router.post("/inbound/link")
def inbound_link_many(body: LinkManyIn, staff=Depends(current_staff), db=Depends(get_db)):
    """체크리스트로 고른 입고 건을 한꺼번에 재고에 연동한다."""
    done = inbound.link_many(db, body.inbound_ids, staff, body.note)
    if done["linked"]:
        _log(
            db,
            "stock.received",
            f"재고 연동 {len(done['linked'])}건 · 정상 {done['accepted']}개",
            staff,
        )
    return done | {"rows": inbound.listing(db)}


@router.post("/inbound/{inbound_id}/enroll/{line_id}")
def inbound_enroll(inbound_id: int, line_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """서류에서 읽은 품목을 상품 목록에 올린다 (가구처럼 상품 자료가 없을 때)."""
    part_id = _inbound(inbound.enroll, db, inbound_id, line_id)
    _log(db, "stock.registered", f"서류에서 읽은 품목을 상품으로 올림 ({part_id})", staff)
    return {"part_id": part_id, "detail": _inbound(inbound.detail, db, inbound_id)}


@router.post("/inbound/{inbound_id}/reject")
def inbound_reject(
    inbound_id: int, body: InboundDecisionIn, staff=Depends(current_staff), db=Depends(get_db)
):
    """반려한다. 재고는 건드리지 않는다."""
    done = _inbound(inbound.reject, db, inbound_id, staff, body.note)
    _log(db, "stock.rejected", f"입고 반려 · {body.note or '서류 재확인'}", staff)
    return done | {"detail": _inbound(inbound.detail, db, inbound_id)}


@router.post("/inbound/{inbound_id}/review")
def inbound_review(inbound_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """에이전트가 차이를 풀어 주고 승인·반려를 권한다. 숫자는 바꾸지 않는다."""
    from app.admin import service

    try:
        return service.review_inbound(db, staff, inbound_id) | {
            "detail": _inbound(inbound.detail, db, inbound_id)
        }
    except inbound.InboundError as error:
        raise HTTPException(409, str(error)) from None
    except service.llm.AgentModelError as error:
        raise HTTPException(503, str(error)) from None


@router.post("/inbound/{inbound_id}/reread/{file_id}")
def inbound_reread(inbound_id: int, file_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """봇이 못 읽은 서류를 다시 돌린다. 그래도 안 되면 에이전트가 표를 되살린다."""
    from app.admin import service

    try:
        done = service.reread_paper(db, inbound_id, file_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from None
    except service.llm.AgentModelError as error:
        raise HTTPException(503, str(error)) from None
    return done | {"detail": _inbound(inbound.detail, db, inbound_id)}


@router.get("/inbound/{inbound_id}/paper/{kind}")
def inbound_paper(inbound_id: int, kind: str, staff=Depends(current_staff), db=Depends(get_db)):
    """발급할 서류의 내용. 화면이 서식대로 그려 인쇄한다."""
    return _inbound(inbound.issue, db, inbound_id, kind.upper())


# ---------- 발주 작업함 (2026-12-30 사용자 지시) ----------


class SupplierIn(BaseModel):
    name: str = Field(max_length=100)
    biz_no: str = Field(default="", max_length=20)
    person: str = Field(default="", max_length=50)
    contact: str = Field(default="", max_length=100)
    address: str = Field(default="", max_length=200)
    place: str = Field(default="", max_length=100)
    terms: str = Field(default="", max_length=100)
    memo: str = Field(default="", max_length=300)


class PurchaseIn(BaseModel):
    kind: str = Field(default="PO", max_length=10)
    supplier_id: int | None = None
    due_on: str = Field(default="", max_length=20)
    period: str = Field(default="", max_length=60)
    memo: str = Field(default="", max_length=300)
    # 재고가 모자란 품목을 자동으로 채울지
    from_stock: bool = False


class PurchaseLineIn(BaseModel):
    part_id: int | None = None
    item_key: str = Field(default="", max_length=60)
    name: str = Field(default="", max_length=200)
    spec: str = Field(default="", max_length=100)
    quantity: int = Field(default=0, ge=0, le=100000)
    unit: int = Field(default=0, ge=0, le=100_000_000)
    memo: str = Field(default="", max_length=200)


def _purchase(call, *args):
    try:
        return call(*args)
    except purchase.PurchaseError as error:
        raise HTTPException(409, str(error)) from None


@router.get("/suppliers")
def supplier_list(staff=Depends(current_staff), db=Depends(get_db)):
    """저장된 거래처 양식."""
    return {"rows": purchase.suppliers(db, store.current_storefront())}


@router.post("/suppliers")
def supplier_add(body: SupplierIn, staff=Depends(current_staff), db=Depends(get_db)):
    """거래처를 더하거나 고친다."""
    supplier_id = _purchase(
        purchase.add_supplier, db, store.current_storefront(), body.model_dump()
    )
    _log(db, "stock.updated", f"거래처 저장 · {body.name}", staff)
    return {"supplier_id": supplier_id, "rows": purchase.suppliers(db, store.current_storefront())}


@router.delete("/suppliers/{supplier_id}")
def supplier_drop(supplier_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    _purchase(purchase.drop_supplier, db, store.current_storefront(), supplier_id)
    return {"rows": purchase.suppliers(db, store.current_storefront())}


@router.get("/purchase")
def purchase_list(
    kind: str = "", status: str = "", staff=Depends(current_staff), db=Depends(get_db)
):
    """발주 작업함 목록."""
    return {
        "rows": purchase.listing(db, store.current_storefront(), kind.strip(), status.strip()),
        "suppliers": purchase.suppliers(db, store.current_storefront()),
        "storefront": store.current_storefront(),
    }


@router.get("/purchase/{purchase_id}")
def purchase_detail(purchase_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    return _purchase(purchase.detail, db, purchase_id)


@router.post("/purchase")
def purchase_open(body: PurchaseIn, staff=Depends(current_staff), db=Depends(get_db)):
    """서류 한 장을 연다. 자동 연동을 고르면 모자란 품목이 바로 채워진다."""
    purchase_id = _purchase(
        purchase.open_doc,
        db,
        store.current_storefront(),
        staff,
        body.kind.upper(),
        body.model_dump(),
    )
    found = _purchase(purchase.detail, db, purchase_id)
    _log(db, "stock.updated", f"{found['kind_label']} 만들기 시작 · {found['doc_no']}", staff)
    return found


@router.post("/purchase/{purchase_id}/line")
def purchase_add_line(
    purchase_id: int, body: PurchaseLineIn, staff=Depends(current_staff), db=Depends(get_db)
):
    _purchase(purchase.add_line, db, purchase_id, body.model_dump())
    return _purchase(purchase.detail, db, purchase_id)


@router.post("/purchase/{purchase_id}/line/{line_id}")
def purchase_fix_line(
    purchase_id: int,
    line_id: int,
    body: PurchaseLineIn,
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    _purchase(purchase.fix_line, db, purchase_id, line_id, body.model_dump())
    return _purchase(purchase.detail, db, purchase_id)


@router.delete("/purchase/{purchase_id}/line/{line_id}")
def purchase_drop_line(
    purchase_id: int, line_id: int, staff=Depends(current_staff), db=Depends(get_db)
):
    _purchase(purchase.drop_line, db, purchase_id, line_id)
    return _purchase(purchase.detail, db, purchase_id)


@router.post("/purchase/{purchase_id}/refill")
def purchase_refill(purchase_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """재고에서 다시 채운다."""
    filled = _purchase(purchase.refill, db, purchase_id)
    return _purchase(purchase.detail, db, purchase_id) | {"filled": filled}


@router.post("/purchase/{purchase_id}/review")
def purchase_review(purchase_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """발주·입고 에이전트가 서류를 검수한다."""
    from app.admin import service

    try:
        return service.review_purchase(db, staff, purchase_id) | {
            "detail": _purchase(purchase.detail, db, purchase_id)
        }
    except purchase.PurchaseError as error:
        raise HTTPException(409, str(error)) from None
    except service.llm.AgentModelError as error:
        raise HTTPException(503, str(error)) from None


@router.post("/purchase/{purchase_id}/finish")
def purchase_finish(
    purchase_id: int, body: InboundDecisionIn, staff=Depends(current_staff), db=Depends(get_db)
):
    """검수까지 끝난 서류를 확정한다."""
    done = _purchase(purchase.finish, db, purchase_id, staff, body.note)
    found = _purchase(purchase.detail, db, purchase_id)
    _log(db, "stock.updated", f"{found['kind_label']} 확정 · {found['doc_no']}", staff)
    return done | {"detail": found}


@router.post("/purchase/{purchase_id}/cancel")
def purchase_cancel(
    purchase_id: int, body: InboundDecisionIn, staff=Depends(current_staff), db=Depends(get_db)
):
    done = _purchase(purchase.cancel, db, purchase_id, staff, body.note)
    return done | {"detail": _purchase(purchase.detail, db, purchase_id)}


@router.get("/papers")
def paper_search(
    q: str = "",
    kind: str = "",
    since: str = "",
    until: str = "",
    staff=Depends(current_staff),
    db=Depends(get_db),
):
    """서류함 — 날짜·서류 종류·부품·회사명으로 찾는다 (2026-12-30 사용자 지시)."""
    return inbound.search_papers(
        db, q.strip(), kind.strip(), since.strip()[:10], until.strip()[:10]
    )


@router.get("/purchase/{purchase_id}/paper")
def purchase_paper(purchase_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """만든 발주서·지출결의서를 인쇄판으로 받는다."""
    return _purchase(purchase.issue, db, purchase_id)


def _xlsx(name: str, data: bytes) -> Response:
    """브라우저가 바로 내려받게 한다. 파일 이름은 한글이라 RFC 5987 로."""
    quoted = quote(name)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
    )


@router.get("/purchase/{purchase_id}/excel")
def purchase_excel(purchase_id: int, staff=Depends(current_staff), db=Depends(get_db)):
    """발주서·지출결의서를 엑셀 파일로 내려받는다."""
    name, data = _purchase(purchase.excel, db, purchase_id)
    return _xlsx(name, data)


@router.get("/inbound/{inbound_id}/excel/{kind}")
def inbound_excel(inbound_id: int, kind: str, staff=Depends(current_staff), db=Depends(get_db)):
    """입고 서류를 엑셀 파일로 내려받는다."""
    name, data = _inbound(inbound.excel, db, inbound_id, kind.upper())
    return _xlsx(name, data)
