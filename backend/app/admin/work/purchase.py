"""발주 작업함: 발주서·지출결의서를 만드는 자리 (2026-12-30 사용자 지시).

흐름은 이렇다.

    거래처 고르기(저장된 양식) → 품목 채우기(재고에서 자동 / 손으로)
    → 제출 → 발주·입고 에이전트가 검수 → 출력

거래처 양식은 한 번 적어 두면 다음부터 그대로 쓴다. 자동 연동을 고르면
재고가 안전재고보다 모자란 품목이 발주 단위만큼 채워진다.
"""

from app.admin import store
from app.admin.work import audit, stock

KINDS = {"PO": "발주서", "PAYMENT": "지출결의서"}
STATUSES = ("DRAFT", "REVIEWED", "DONE", "CANCELLED")


class PurchaseError(ValueError):
    """발주 작업이 막혔다. 메시지를 그대로 화면에 보여 준다."""


# ---------- 거래처 ----------


def suppliers(db, storefront: str) -> list[dict]:
    """저장된 거래처 양식. 늘 같은 회사에 보내므로 한 번 적어 두고 쓴다."""
    return store.rows(
        db.execute(
            "SELECT * FROM admin_suppliers WHERE storefront = ? ORDER BY name",
            (storefront,),
        )
    )


def add_supplier(db, storefront: str, body: dict) -> int:
    """거래처를 더한다. 같은 이름이 있으면 그 양식을 고쳐 준다."""
    name = str(body.get("name") or "").strip()
    if not name:
        raise PurchaseError("거래처 이름을 적어 주세요.")
    fields = ("biz_no", "person", "contact", "address", "place", "terms", "memo")
    values = [str(body.get(key) or "").strip() for key in fields]
    with store.transaction(db):
        row = db.execute(
            "SELECT supplier_id FROM admin_suppliers WHERE storefront = ? AND name = ?",
            (storefront, name),
        ).fetchone()
        if row is not None:
            supplier_id = int(dict(row)["supplier_id"])
            db.execute(
                f"UPDATE admin_suppliers SET {', '.join(f'{k} = ?' for k in fields)}"
                " WHERE supplier_id = ?",
                (*values, supplier_id),
            )
            return supplier_id
        return int(
            db.execute(
                f"""INSERT INTO admin_suppliers (storefront, name, {", ".join(fields)}, created_at)
                   VALUES (?, ?, {", ".join("?" for _ in fields)}, ?)""",
                (storefront, name[:100], *values, store.now()),
            ).lastrowid
        )


def drop_supplier(db, storefront: str, supplier_id: int) -> None:
    """거래처를 뺀다. 이미 만든 서류는 그대로 둔다."""
    used = db.execute(
        "SELECT 1 FROM admin_purchase WHERE supplier_id = ? LIMIT 1", (supplier_id,)
    ).fetchone()
    if used is not None:
        raise PurchaseError("이미 서류를 만든 거래처는 뺄 수 없습니다.")
    with store.transaction(db):
        db.execute(
            "DELETE FROM admin_suppliers WHERE supplier_id = ? AND storefront = ?",
            (supplier_id, storefront),
        )


# ---------- 서류 만들기 ----------


def open_doc(db, storefront: str, staff: dict, kind: str, body: dict) -> int:
    """서류 한 장을 연다. 자동 연동을 고르면 모자란 품목이 바로 채워진다."""
    if kind not in KINDS:
        raise PurchaseError("발주서나 지출결의서만 만듭니다.")
    audit.init_schema(db)
    supplier_id = body.get("supplier_id")
    if supplier_id is not None:
        found = db.execute(
            "SELECT 1 FROM admin_suppliers WHERE supplier_id = ? AND storefront = ?",
            (int(supplier_id), storefront),
        ).fetchone()
        if found is None:
            raise PurchaseError("그 거래처가 없습니다.")
    from_stock = 1 if body.get("from_stock") else 0
    with store.transaction(db):
        purchase_id = int(
            db.execute(
                """INSERT INTO admin_purchase
                   (storefront, kind, supplier_id, doc_no, due_on, period, memo, from_stock,
                    status, created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?, ?)""",
                (
                    storefront,
                    kind,
                    supplier_id,
                    _next_no(db, storefront, kind),
                    str(body.get("due_on") or "")[:20],
                    str(body.get("period") or "")[:60],
                    str(body.get("memo") or "")[:300],
                    from_stock,
                    staff.get("user_id"),
                    store.now(),
                ),
            ).lastrowid
        )
        if from_stock:
            _fill_from_stock(db, purchase_id)
    return purchase_id


def _next_no(db, storefront: str, kind: str) -> str:
    """서류 번호. 'BW-PO-2612-07' 꼴로 한 해·한 달 안에서 센다."""
    head = f"BW-{'PO' if kind == 'PO' else 'PAY'}-{store.now()[2:4]}{store.now()[5:7]}"
    count = db.execute(
        "SELECT COUNT(*) FROM admin_purchase WHERE storefront = ? AND kind = ? AND doc_no LIKE ?",
        (storefront, kind, f"{head}%"),
    ).fetchone()[0]
    return f"{head}-{count + 1:02d}"


def _fill_from_stock(db, purchase_id: int) -> int:
    """재고가 안전재고보다 모자란 품목을 발주 단위만큼 채운다. (채운 줄 수)

    상품 이름·단가는 거울 표(parts)와 서류에서 알게 된 품목(admin_catalog)에서 읽는다.
    """
    rows = store.rows(
        db.execute(
            """SELECT i.part_id, i.safety_stock, i.order_qty,
                      COALESCE(SUM(m.delta), 0) AS on_hand
                 FROM admin_stock_items i
                 LEFT JOIN admin_stock_moves m ON m.part_id = i.part_id
                GROUP BY i.part_id, i.safety_stock, i.order_qty
               HAVING COALESCE(SUM(m.delta), 0) < i.safety_stock
                ORDER BY (i.safety_stock - COALESCE(SUM(m.delta), 0)) DESC
                LIMIT 50"""
        )
    )
    for row in rows:
        info = _part_info(db, int(row["part_id"]))
        short = int(row["safety_stock"]) - int(row["on_hand"])
        # 모자란 만큼을 발주 단위로 올려 잡는다 (낱개로 사지 않는다)
        unit_qty = max(1, int(row["order_qty"]))
        quantity = ((short + unit_qty - 1) // unit_qty) * unit_qty
        db.execute(
            """INSERT INTO admin_purchase_lines
               (purchase_id, part_id, item_key, name, spec, quantity, unit, memo)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                purchase_id,
                row["part_id"],
                str(info.get("sku") or row["part_id"]),
                info.get("name", ""),
                info.get("spec", ""),
                quantity,
                int(info.get("unit_price") or 0),
                f"재고 {row['on_hand']}개 · 안전재고 {row['safety_stock']}개",
            ),
        )
    return len(rows)


def _part_info(db, part_id: int) -> dict:
    """상품 하나의 이름·규격·단가. 거울 표에 없으면 서류에서 알게 된 품목을 본다."""
    row = db.execute(
        "SELECT name, model_number AS spec, current_price FROM parts WHERE part_id = ?",
        (part_id,),
    ).fetchone()
    if row is not None:
        found = dict(row)
        return {
            "sku": str(part_id),
            "name": found["name"] or "",
            "spec": found["spec"] or "",
            "unit_price": int(found["current_price"] or 0),
        }
    row = db.execute(
        "SELECT sku, name, spec, unit_price FROM admin_catalog WHERE part_id = ?", (part_id,)
    ).fetchone()
    return dict(row) if row is not None else {"sku": str(part_id), "name": "", "spec": ""}


# ---------- 품목 줄 ----------


def add_line(db, purchase_id: int, body: dict) -> int:
    """품목을 손으로 더한다. 상품을 고르면 이름·단가를 끌어온다."""
    _guard_open(db, purchase_id)
    part_id = body.get("part_id")
    info = _part_info(db, int(part_id)) if part_id else {}
    quantity = max(0, int(body.get("quantity") or 0))
    unit = int(body.get("unit") or info.get("unit_price") or 0)
    name = str(body.get("name") or info.get("name") or "").strip()
    if not name and not part_id:
        raise PurchaseError("품목 이름이나 상품을 골라 주세요.")
    with store.transaction(db):
        return int(
            db.execute(
                """INSERT INTO admin_purchase_lines
                   (purchase_id, part_id, item_key, name, spec, quantity, unit, memo)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    purchase_id,
                    int(part_id) if part_id else None,
                    str(body.get("item_key") or info.get("sku") or "")[:60],
                    name[:200],
                    str(body.get("spec") or info.get("spec") or "")[:100],
                    quantity,
                    unit,
                    str(body.get("memo") or "")[:200],
                ),
            ).lastrowid
        )


def fix_line(db, purchase_id: int, line_id: int, body: dict) -> None:
    """품목 줄의 수량·단가를 고친다."""
    _guard_open(db, purchase_id)
    with store.transaction(db):
        db.execute(
            """UPDATE admin_purchase_lines SET quantity = ?, unit = ?, memo = ?
                WHERE line_id = ? AND purchase_id = ?""",
            (
                max(0, int(body.get("quantity") or 0)),
                max(0, int(body.get("unit") or 0)),
                str(body.get("memo") or "")[:200],
                line_id,
                purchase_id,
            ),
        )


def drop_line(db, purchase_id: int, line_id: int) -> None:
    _guard_open(db, purchase_id)
    with store.transaction(db):
        db.execute(
            "DELETE FROM admin_purchase_lines WHERE line_id = ? AND purchase_id = ?",
            (line_id, purchase_id),
        )


def refill(db, purchase_id: int) -> int:
    """재고에서 다시 채운다. 손으로 적은 줄은 지우고 새로 담는다."""
    _guard_open(db, purchase_id)
    with store.transaction(db):
        db.execute("DELETE FROM admin_purchase_lines WHERE purchase_id = ?", (purchase_id,))
        db.execute("UPDATE admin_purchase SET from_stock = 1 WHERE purchase_id = ?", (purchase_id,))
        return _fill_from_stock(db, purchase_id)


def _guard_open(db, purchase_id: int) -> None:
    row = db.execute(
        "SELECT status FROM admin_purchase WHERE purchase_id = ?", (purchase_id,)
    ).fetchone()
    if row is None:
        raise PurchaseError("그 서류가 없습니다.")
    if dict(row)["status"] in ("DONE", "CANCELLED"):
        raise PurchaseError("이미 끝난 서류는 고칠 수 없습니다.")


# ---------- 보기 ----------


def listing(db, storefront: str, kind: str = "", status: str = "") -> list[dict]:
    where = ["p.storefront = ?"]
    args: list = [storefront]
    if kind in KINDS:
        where.append("p.kind = ?")
        args.append(kind)
    if status in STATUSES:
        where.append("p.status = ?")
        args.append(status)
    return store.rows(
        db.execute(
            f"""SELECT p.*, s.name AS supplier_name,
                       (SELECT COUNT(*) FROM admin_purchase_lines l
                         WHERE l.purchase_id = p.purchase_id) AS items,
                       (SELECT COALESCE(SUM(l.quantity * l.unit), 0) FROM admin_purchase_lines l
                         WHERE l.purchase_id = p.purchase_id) AS total
                  FROM admin_purchase p
                  LEFT JOIN admin_suppliers s ON s.supplier_id = p.supplier_id
                 WHERE {" AND ".join(where)}
                 ORDER BY p.purchase_id DESC LIMIT 200""",
            tuple(args),
        )
    )


def detail(db, purchase_id: int) -> dict:
    row = db.execute(
        """SELECT p.*, s.name AS supplier_name, s.biz_no, s.person, s.contact,
                  s.address, s.place, s.terms
             FROM admin_purchase p
             LEFT JOIN admin_suppliers s ON s.supplier_id = p.supplier_id
            WHERE p.purchase_id = ?""",
        (purchase_id,),
    ).fetchone()
    if row is None:
        raise PurchaseError("그 서류가 없습니다.")
    head = dict(row)
    lines = store.rows(
        db.execute(
            "SELECT * FROM admin_purchase_lines WHERE purchase_id = ? ORDER BY line_id",
            (purchase_id,),
        )
    )
    for line in lines:
        line["amount"] = int(line["quantity"]) * int(line["unit"])
        line["on_hand"] = stock.on_hand(db, int(line["part_id"])) if line["part_id"] else None
    supply = sum(line["amount"] for line in lines)
    return {
        **head,
        "kind_label": KINDS.get(head["kind"], head["kind"]),
        "lines": lines,
        "totals": {
            "items": len(lines),
            "quantity": sum(int(line["quantity"]) for line in lines),
            "supply": supply,
            "vat": round(supply * 0.1),
            "total": supply + round(supply * 0.1),
        },
        "review": _last_review(db, head.get("run_id")),
    }


def _last_review(db, run_id) -> dict | None:
    if not run_id:
        return None
    row = db.execute(
        """SELECT reason, created_at FROM admin_work_steps
            WHERE run_id = ? AND kind = 'REVIEW' ORDER BY step_id DESC LIMIT 1""",
        (run_id,),
    ).fetchone()
    return dict(row) if row is not None else None


# ---------- 끝내기 ----------


def finish(db, purchase_id: int, staff: dict, note: str = "") -> dict:
    """검수까지 끝난 서류를 확정한다. 바깥으로 보내지는 않는다."""
    found = detail(db, purchase_id)
    if found["status"] == "DONE":
        raise PurchaseError("이미 끝낸 서류입니다.")
    if not found["lines"]:
        raise PurchaseError("품목이 하나도 없습니다.")
    if not found.get("review"):
        raise PurchaseError("에이전트 검수를 먼저 받아 주세요.")
    with store.transaction(db):
        run_id = found.get("run_id") or _open_run(db, purchase_id)
        audit.add_step(
            db,
            run_id,
            "사람",
            "APPROVAL",
            "OK",
            reason=(note or f"{found['kind_label']} 확정")[:300],
            approval_required=True,
            approved_by=staff.get("user_id"),
        )
        audit.set_status(db, run_id, "COMPLETED")
        db.execute(
            "UPDATE admin_purchase SET status = 'DONE', decided_at = ? WHERE purchase_id = ?",
            (store.now(), purchase_id),
        )
    return {"purchase_id": purchase_id, "status": "DONE"}


def cancel(db, purchase_id: int, staff: dict, note: str = "") -> dict:
    """서류를 접는다."""
    row = db.execute(
        "SELECT status, run_id FROM admin_purchase WHERE purchase_id = ?", (purchase_id,)
    ).fetchone()
    if row is None:
        raise PurchaseError("그 서류가 없습니다.")
    found = dict(row)
    if found["status"] == "DONE":
        raise PurchaseError("이미 끝낸 서류는 접을 수 없습니다.")
    with store.transaction(db):
        run_id = found.get("run_id") or _open_run(db, purchase_id)
        audit.add_step(
            db,
            run_id,
            "사람",
            "APPROVAL",
            "REJECTED",
            reason=(note or "서류를 접음")[:300],
            approval_required=True,
            approved_by=staff.get("user_id"),
        )
        audit.set_status(db, run_id, "REJECTED")
        db.execute(
            "UPDATE admin_purchase SET status = 'CANCELLED', decided_at = ? WHERE purchase_id = ?",
            (store.now(), purchase_id),
        )
    return {"purchase_id": purchase_id, "status": "CANCELLED"}


def _open_run(db, purchase_id: int) -> int:
    run_id, _ = audit.open_run(db, "PURCHASE", "EVENT", f"purchase:{purchase_id}")
    db.execute("UPDATE admin_purchase SET run_id = ? WHERE purchase_id = ?", (run_id, purchase_id))
    return run_id


def issue(db, purchase_id: int) -> dict:
    """발급할 서류의 내용. 화면이 서식대로 그려 인쇄(PDF 저장)한다."""
    found = detail(db, purchase_id)
    return {
        "kind": "PURCHASE_ORDER" if found["kind"] == "PO" else "PAYMENT_DRAFT",
        "label": found["kind_label"],
        "draft": found["status"] != "DONE",
        "transaction_id": found["doc_no"],
        "order_no": found["doc_no"],
        "supplier": found.get("supplier_name") or "",
        "storefront": found["storefront"],
        "memo": " · ".join(
            x
            for x in (
                found.get("memo") or "",
                f"납기 {found['due_on']}" if found.get("due_on") else "",
                f"기간 {found['period']}" if found.get("period") else "",
                f"납품 장소 {found['place']}" if found.get("place") else "",
                f"결제 {found['terms']}" if found.get("terms") else "",
            )
            if x
        ),
        "issued_at": store.now(),
        "decided_at": found.get("decided_at"),
        "lines": [
            {
                "name": line["name"] or line["item_key"],
                "spec": line["spec"],
                "item_key": line["item_key"],
                "ordered": line["quantity"],
                "received": 0,
                "accepted": line["quantity"],
                "rejected": 0,
                "short": 0,
                "unit": line["unit"],
                "amount": line["amount"],
                "invoiced": 0,
                "invoice_unit": 0,
            }
            for line in found["lines"]
        ],
        "totals": {
            "ordered": found["totals"]["quantity"],
            "received": 0,
            "accepted": found["totals"]["quantity"],
            "rejected": 0,
            "short": 0,
            "over": 0,
            "accepted_total": found["totals"]["supply"],
            "payable": found["totals"]["total"],
            "invoice_mismatch": False,
            "payment_said": None,
        },
        "gaps": [],
        "review": found.get("review"),
    }


def excel(db, purchase_id: int) -> tuple[str, bytes]:
    """발주서·지출결의서를 xlsx 로. 올려 받은 내부발주서와 같은 칸 구성."""
    from app.admin.work import xlsxout

    found = detail(db, purchase_id)
    po = found["kind"] == "PO"
    rows: list[list] = [
        [f"{found['kind_label']}{'' if found['status'] == 'DONE' else ' (초안)'}"],
        [],
        ["문서 번호", found["doc_no"], "작성일", (found["created_at"] or "")[:10]],
        ["공급처", found.get("supplier_name") or "", "사업자 번호", found.get("biz_no") or ""],
        ["담당자", found.get("person") or "", "연락처", found.get("contact") or ""],
        ["납품 장소", found.get("place") or "", "결제 조건", found.get("terms") or ""],
        [
            "납기일" if po else "지급 예정일",
            found.get("due_on") or "",
            "대상 기간",
            found.get("period") or "",
        ],
        ["메모", found.get("memo") or ""],
        [],
        ["품목 및 규격", "품목 키", "발주(개)" if po else "청구(개)", "단가(원)", "공급가액(원)"],
    ]
    head_at = len(rows) - 1
    for line in found["lines"]:
        rows.append(
            [
                " ".join(x for x in (line["name"], line["spec"]) if x),
                line["item_key"],
                line["quantity"],
                line["unit"],
                line["amount"],
            ]
        )
    totals = found["totals"]
    rows += [
        [],
        ["공급가액", "", "", "", totals["supply"]],
        ["부가세", "", "", "", totals["vat"]],
        ["합계" if po else "지급 승인액", "", "", "", totals["total"]],
    ]
    if found.get("review"):
        rows += [[], ["발주·입고 에이전트 검수", found["review"]["reason"]]]
    data = xlsxout.sheet(rows, heads={0, head_at}, widths=[38, 16, 11, 13, 15])
    return f"{found['doc_no']}_{found['kind_label']}.xlsx", data
