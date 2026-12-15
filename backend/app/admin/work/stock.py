"""재고 원장. 현재고 칸을 두지 않고 증감 줄의 합이 재고다. 지우지 않고 반대 줄로 되돌린다."""

from app.admin import store

INITIAL = "seed:init"


class StockError(ValueError):
    """메시지 첫 낱말이 종류: quantity, unregistered, stale, shortage, conflict."""


def _add_move(
    db,
    part_id: int,
    delta: int,
    reason: str,
    source_ref: str,
    run_id: int | None,
    approved_by: int | None = None,
) -> None:
    db.execute(
        """INSERT INTO admin_stock_moves (part_id, delta, reason, source_ref, approved_by, run_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (part_id, delta, reason, source_ref, approved_by, run_id, store.now()),
    )


def register(
    db,
    part_id: int,
    safety_stock: int,
    order_qty: int,
    initial: int,
    *,
    run_id: int | None = None,
    approved_by: int | None = None,
) -> None:
    added = db.execute(
        """INSERT INTO admin_stock_items (part_id, safety_stock, order_qty) VALUES (?, ?, ?)
           ON CONFLICT (part_id) DO NOTHING""",
        (part_id, safety_stock, order_qty),
    ).rowcount
    if added and initial:
        _add_move(db, part_id, initial, "초기 수량", INITIAL, run_id, approved_by)


def on_hand(db, part_id: int) -> int | None:
    if (
        db.execute("SELECT 1 FROM admin_stock_items WHERE part_id = ?", (part_id,)).fetchone()
        is None
    ):
        return None
    return db.execute(
        "SELECT COALESCE(SUM(delta), 0) FROM admin_stock_moves WHERE part_id = ?", (part_id,)
    ).fetchone()[0]


def recorded_parts(db, source_ref: str) -> set[int]:
    return {
        r[0]
        for r in db.execute(
            "SELECT part_id FROM admin_stock_moves WHERE source_ref = ?", (source_ref,)
        )
    }


def quantities_from_items(items: list[dict]) -> dict[int, int]:
    totals: dict[int, int] = {}
    for item in items:
        if item["quantity"] <= 0:
            raise StockError(f"quantity: 수량이 0 이하입니다(부품 {item['part_id']})")
        totals[item["part_id"]] = totals.get(item["part_id"], 0) + item["quantity"]
    return totals


def apply_sale(db, source_ref: str, changes: list[dict], run_id: int | None) -> int:
    """호출자 트랜잭션 안에서 실행한다. 모든 줄을 검사한 뒤에 쓴다."""
    wanted = {c["part_id"] for c in changes}
    done = recorded_parts(db, source_ref)
    if done:
        if wanted == done:
            return 0
        raise StockError(f"conflict: {source_ref} 에 다른 구성의 차감이 이미 있습니다")
    for line in changes:
        current = on_hand(db, line["part_id"])
        if current is None:
            raise StockError(f"unregistered: 재고에 등록되지 않은 부품 {line['part_id']}")
        if current != line["before"]:
            raise StockError(f"stale: 부품 {line['part_id']} 재고가 조회 뒤에 바뀌었습니다")
        if current + line["delta"] < 0:
            raise StockError(
                f"shortage: 부품 {line['part_id']} 재고 부족(현재 {current}, 필요 {-line['delta']})"
            )
    for line in changes:
        _add_move(db, line["part_id"], line["delta"], "결제 견적 판매", source_ref, run_id)
    return len(changes)
