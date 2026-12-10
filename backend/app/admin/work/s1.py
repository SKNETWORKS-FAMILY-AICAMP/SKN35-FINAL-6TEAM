"""S1: 결제 견적 → 판매 대조 → 재고 차감 → 부족 검사 → 발주서 초안 → 사람 승인."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.admin import store
from app.admin.work import audit, engine, forms, outputs, stock, tools

RESUMABLE = {"FAILED", "ESCALATED"}
# 절차는 규칙 코드라 몇 초면 끝난다. 이보다 오래 RUNNING 이면 처리 중에 프로세스가 죽은 것으로 본다.
STALE_AFTER = timedelta(minutes=5)


class _PendingOrderRace(Exception):
    pass


def run(db, quote_id: int, *, out_dir: Path | None = None) -> int:
    """run_id 를 돌려준다. 같은 견적은 실행 하나이고, 실패·보류한 실행만 다시 처리한다."""
    out_dir = out_dir or store.database_path().parent / "outputs"
    with store.transaction(db):
        run_id, created = audit.open_run(db, "S1", "EVENT", f"quote:{quote_id}")
        if not created:
            if not _resumable(db, run_id):
                return run_id
            audit.set_status(db, run_id, "RUNNING")
    try:
        _procedure(db, run_id, quote_id, Path(out_dir))
    except engine.Escalated:
        pass  # 엔진이 이미 상태와 사유를 남겼다
    except Exception as failure:
        with store.transaction(db):
            audit.add_step(
                db, run_id, "센터장", "REVIEW", "ERROR", reason=f"실행 실패: {failure}"[:300]
            )
            audit.set_status(db, run_id, "FAILED")
        raise
    return run_id


def _resumable(db, run_id: int) -> bool:
    status, updated_at = db.execute(
        "SELECT status, updated_at FROM admin_work_runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if status != "RUNNING":
        return status in RESUMABLE
    return (
        datetime.now(UTC) - datetime.fromisoformat(updated_at.replace("Z", "+00:00")) > STALE_AFTER
    )


def _escalate(db, run_id: int, role: str, reason: str) -> None:
    with store.transaction(db):
        audit.add_step(db, run_id, role, "REVIEW", "REJECTED", reason=reason)
        audit.set_status(db, run_id, "ESCALATED")


def _complete(db, run_id: int, reason: str) -> None:
    with store.transaction(db):
        audit.add_step(db, run_id, "센터장", "REVIEW", "OK", reason=reason)
        audit.set_status(db, run_id, "COMPLETED")


def _ask(
    db, run_id: int, role: str, form_id: str, request: dict, params: dict
) -> tuple[dict, dict]:
    """담당에게 폼을 요청한다. (필드 값, 근거 조회 결과)를 돌려준다."""

    def handler() -> dict:
        snapshots = {
            name: tools.run_tool(db, run_id, name, params) for name in forms.FORMS[form_id][0]
        }
        return forms.build(form_id, request, snapshots)

    response = engine.ask(db, run_id, role, form_id, request, handler)
    evidence = {
        name: store.loads(
            db.execute(
                "SELECT result FROM admin_tool_runs WHERE tool_run_id = ?", (tool_run_id,)
            ).fetchone()[0],
            {},
        )
        for name, tool_run_id in response["sources"].items()
    }
    return {key: field["value"] for key, field in response["fields"].items()}, evidence


def _procedure(db, run_id: int, quote_id: int, out_dir: Path) -> None:
    source = f"quote:{quote_id}"
    with store.transaction(db):
        audit.add_step(
            db,
            run_id,
            "센터장",
            "DRAFT",
            "OK",
            input={"quote_id": quote_id},
            reason="계획: 견적 대조 → 재고 반영 → 부족 검사 → 발주 초안",
        )

    checked, evidence = _ask(
        db, run_id, "판매·고객관리", "QUOTE_CHECK", {"quote_id": quote_id}, {"quote_id": quote_id}
    )
    if not checked["matched"]:
        return _escalate(
            db,
            run_id,
            "센터장",
            f"견적 합계 불일치: 견적 {checked['quote_total']}원, 품목 합 {checked['items_total']}원",
        )
    try:
        quantities = stock.quantities_from_items(evidence["read_quote"]["items"])
    except stock.StockError as failure:
        return _escalate(db, run_id, "센터장", str(failure))
    part_ids = sorted(quantities)

    if stock.recorded_parts(db, source):
        with store.transaction(db):
            audit.add_step(db, run_id, "재고", "REVIEW", "OK", reason="이미 반영한 차감이라 건너뜀")
    else:
        changed, _ = _ask(
            db,
            run_id,
            "재고",
            "STOCK_CHANGE",
            {"source_ref": source, "quantities": quantities},
            {"part_ids": part_ids},
        )
        try:
            with store.transaction(db):  # 조치와 기록은 함께 저장되거나 함께 취소된다
                stock.apply_sale(db, source, changed["changes"], run_id)
                audit.add_step(
                    db,
                    run_id,
                    "재고",
                    "ACTION",
                    "OK",
                    output=changed,
                    reason="결제 완료 판매 차감(승인 없이 기록)",
                )
        except stock.StockError as failure:
            return _escalate(db, run_id, "재고", str(failure))

    stocked, evidence = _ask(
        db, run_id, "재고", "STOCK_CHECK", {"part_ids": part_ids}, {"part_ids": part_ids}
    )
    if any(item["short"] is None for item in stocked["items"]):
        return _escalate(db, run_id, "재고", "재고에 등록되지 않은 부품이 있습니다")
    short = [item["part_id"] for item in stocked["items"] if item["short"]]
    targets = [p for p in short if p not in evidence["read_stock"]["pending_order_part_ids"]]
    if not targets:
        return _complete(
            db, run_id, "부족 부품이 승인 대기 발주서에 이미 있음" if short else "부족 부품 없음"
        )

    ordered, _ = _ask(
        db, run_id, "재고", "PURCHASE_ORDER", {"part_ids": targets}, {"part_ids": targets}
    )
    try:
        with store.transaction(db):
            # 다른 실행이 그사이에 같은 부품의 초안을 만들었는지 쓰기 잠금 안에서 다시 본다.
            pending = set()
            for (lines,) in db.execute(
                "SELECT lines FROM admin_outputs WHERE kind = 'PURCHASE_ORDER' AND status = 'DRAFT'"
            ):
                pending.update(line["part_id"] for line in store.loads(lines, []))
            if pending & set(targets):
                raise _PendingOrderRace()
            output_id = outputs.write_purchase_order(db, run_id, ordered["lines"], out_dir)
            audit.add_step(
                db,
                run_id,
                "센터장",
                "APPROVAL",
                "WAITING",
                output={"output_id": output_id},
                reason="발주 확정은 사람 승인 필요",
                approval_required=True,
            )
            audit.set_status(db, run_id, "WAITING_APPROVAL")
    except _PendingOrderRace:
        _escalate(db, run_id, "재고", "다른 실행이 같은 부품의 발주 초안을 먼저 만들었습니다")
