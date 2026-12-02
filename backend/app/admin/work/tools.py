"""읽기 도구. 조회 조건과 결과를 admin_tool_runs 에 그대로 남긴다(폼 근거의 원본)."""

from dataclasses import dataclass

from app.admin import store


@dataclass(frozen=True)
class ToolRun:
    tool_run_id: int
    ok: bool
    result: dict
    error: str | None = None


def _read_quote(db, params: dict) -> dict:
    quote = db.execute(
        "SELECT quote_id, total_amount FROM quotes WHERE quote_id = ?", (params["quote_id"],)
    ).fetchone()
    if quote is None:
        raise LookupError("견적을 찾을 수 없습니다.")
    items = store.rows(
        db.execute(
            """SELECT part_id, part_name_snapshot AS name, quantity, unit_price FROM quote_items
           WHERE quote_id = ? ORDER BY quote_item_id""",
            (params["quote_id"],),
        )
    )
    return {
        "quote_id": quote["quote_id"],
        "total_amount": round(quote["total_amount"]),
        "items": [{**item, "unit_price": round(item["unit_price"])} for item in items],
    }


def _read_stock(db, params: dict) -> dict:
    part_ids = sorted({int(p) for p in params["part_ids"]})
    items = []
    for part_id in part_ids:
        found = db.execute(
            """SELECT i.safety_stock, i.order_qty,
                      (SELECT COALESCE(SUM(m.delta), 0) FROM admin_stock_moves m WHERE m.part_id = i.part_id)
               FROM admin_stock_items i WHERE i.part_id = ?""",
            (part_id,),
        ).fetchone()
        items.append(
            {
                "part_id": part_id,
                "registered": found is not None,
                "on_hand": found[2] if found else None,
                "safety_stock": found[0] if found else None,
                "order_qty": found[1] if found else None,
            }
        )
    pending = set()
    for (lines,) in db.execute(
        "SELECT lines FROM admin_outputs WHERE kind = 'PURCHASE_ORDER' AND status = 'DRAFT'"
    ):
        pending.update(line["part_id"] for line in store.loads(lines, []))
    return {"items": items, "pending_order_part_ids": sorted(pending & set(part_ids))}


def _read_parts(db, params: dict) -> dict:
    items = []
    for part_id in sorted({int(p) for p in params["part_ids"]}):
        found = db.execute(
            "SELECT name, current_price FROM parts WHERE part_id = ?", (part_id,)
        ).fetchone()
        if found:
            price = None if found["current_price"] is None else round(found["current_price"])
            items.append({"part_id": part_id, "name": found["name"], "reference_price": price})
    return {"items": items}


TOOLS = {"read_quote": _read_quote, "read_stock": _read_stock, "read_parts": _read_parts}


def run_tool(db, run_id: int, name: str, params: dict) -> ToolRun:
    tool = TOOLS.get(name)
    if tool is None:
        raise ValueError(f"알 수 없는 도구: {name}")
    try:
        result, error = tool(db, params), None
    except Exception as failure:  # 실패한 조회도 근거로 남긴다
        result, error = {}, str(failure)
    tool_run_id = db.execute(
        """INSERT INTO admin_tool_runs (run_id, tool, params, ok, result, error, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            run_id,
            name,
            store.dumps(params),
            int(error is None),
            store.dumps(result),
            error,
            store.now(),
        ),
    ).lastrowid
    return ToolRun(tool_run_id, error is None, result, error)
