"""입고 업무 (2026-12-30 사용자 지시: 서류로 돌아가는 입고).

흐름은 이렇다.

    서류 올리기 → 봇이 읽어 거래로 묶음 → 봇이 세 장을 맞대어 차이를 냄
    → 에이전트가 차이를 사람말로 풀고 권고 → 사람이 승인 → 정상 수량만 재고로

봇(`papers.py`)이 숫자를 내고, LLM 은 설명과 권고만 한다. 재고를 바꾸는 것은
사람이 승인 단추를 눌렀을 때뿐이다.
"""

from pathlib import Path

from app.admin import store
from app.admin.work import audit, papers, stock

# 올린 서류를 두는 곳. admin_inbound_files.path 로만 찾는다.
UPLOAD_DIR = Path(__file__).resolve().parents[4] / "backend" / ".admin_data" / "inbound"

STATUSES = ("DRAFT", "REVIEWED", "APPROVED", "REJECTED")

# 시연용 재고값. 팀 데이터에 안전재고·발주 단위가 없다 (work/api.py 와 같은 값).
DEMO_SAFETY, DEMO_ORDER_QTY = 3, 5


class InboundError(ValueError):
    """입고 업무가 막혔다. 메시지를 그대로 화면에 보여 준다."""


# ---------- 올리기 ----------


def take(db, staff: dict, uploads: list[tuple[str, bytes]], storefront: str) -> list[int]:
    """서류 여러 장을 받아 거래별 입고 건으로 묶는다. (만들거나 채운 inbound_id 목록)

    같은 파일을 두 번 올리면 해시로 알아보고 넘어간다.
    """
    audit.init_schema(db)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    touched: list[int] = []
    read = [(name, data, papers.read(name, data)) for name, data in uploads]
    # 머리를 못 읽은 서류(PDF)는 같이 올라온 서류의 거래로 붙인다. 이름의 번호와
    # 케이스가 같은 것을 짝으로 본다 ('01_거래명세서_외관_불량' ↔ '01_내부발주서_외관_불량').
    by_pair = {
        papers.pair_key(name): papers.group_key(found, name)
        for name, _, found in read
        if papers.group_key(found, name)
    }
    for filename, data, found in read:
        key = papers.group_key(found, filename) or by_pair.get(papers.pair_key(filename), "")
        if not key:
            # 나중에 따로 올린 서류는 이미 올라온 서류의 이름으로도 짝을 찾는다
            key = _pair_in_db(db, filename, storefront)
        if not key:
            raise InboundError(
                f"'{filename}' 에서 거래 번호를 찾지 못했습니다."
                " 같은 거래의 발주서나 납품확인서를 함께 올려 주세요."
            )
        shop = papers.storefront_of(found, storefront)
        if shop != storefront:
            raise InboundError(
                f"'{filename}' 은 {'가구' if shop == 'interior' else 'PC 하드웨어'} 서류입니다."
                " 그 회사로 들어가서 올려 주세요."
            )
        with store.transaction(db):
            inbound_id = _open(db, key, storefront, found, staff)
            _save_file(db, inbound_id, filename, data, found)
            _fill_lines(db, inbound_id)
        if inbound_id not in touched:
            touched.append(inbound_id)
    return touched


def _pair_in_db(db, filename: str, storefront: str) -> str:
    """이미 올라온 서류 중 이름의 짝이 같은 것을 찾아 그 거래 번호를 돌려준다.

    거래명세서 PDF 처럼 머리를 못 읽는 서류를 나중에 따로 올릴 때 쓴다.
    """
    want = papers.pair_key(filename)
    for row in store.rows(
        db.execute(
            """SELECT f.filename, i.transaction_id FROM admin_inbound_files f
                 JOIN admin_inbound i ON i.inbound_id = f.inbound_id
                WHERE i.storefront = ? AND i.status IN ('DRAFT', 'REVIEWED')
                ORDER BY f.file_id DESC LIMIT 200""",
            (storefront,),
        )
    ):
        if papers.pair_key(row["filename"]) == want:
            return row["transaction_id"]
    return ""


def _open(db, key: str, storefront: str, found: dict, staff: dict) -> int:
    """아직 승인하지 않은 같은 거래가 있으면 거기에 붙이고, 없으면 새로 연다.

    한 발주에 여러 차례 입고가 올 수 있으므로, 이미 승인된 건에는 붙이지 않는다.
    """
    row = db.execute(
        """SELECT inbound_id FROM admin_inbound
            WHERE transaction_id = ? AND storefront = ? AND status IN ('DRAFT', 'REVIEWED')
            ORDER BY inbound_id DESC LIMIT 1""",
        (key, storefront),
    ).fetchone()
    if row is not None:
        return int(dict(row)["inbound_id"])
    head = found.get("head") or {}
    return int(
        db.execute(
            """INSERT INTO admin_inbound
               (transaction_id, storefront, supplier, order_no, memo, status, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, 'DRAFT', ?, ?)""",
            (
                key[:60],
                storefront,
                str(head.get("supplier") or "")[:100],
                str(head.get("order_no") or "")[:60],
                str(head.get("case") or "")[:300],
                staff.get("user_id"),
                store.now(),
            ),
        ).lastrowid
    )


def _save_file(db, inbound_id: int, filename: str, data: bytes, found: dict) -> None:
    sha = papers.digest(data)
    seen = db.execute(
        "SELECT 1 FROM admin_inbound_files WHERE inbound_id = ? AND sha256 = ?",
        (inbound_id, sha),
    ).fetchone()
    if seen is not None:
        return  # 같은 파일을 두 번 올렸다
    safe = "".join(c for c in Path(filename).name if c not in '\\/:*?"<>|')[:200]
    path = UPLOAD_DIR / f"{inbound_id}_{sha[:12]}_{safe}"
    path.write_bytes(data)
    db.execute(
        """INSERT INTO admin_inbound_files
           (inbound_id, kind, filename, sha256, path, result, detail, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            inbound_id,
            found.get("kind", "UNKNOWN"),
            safe,
            sha,
            str(path),
            found.get("result", "ok"),
            store.dumps(
                {
                    "head": found.get("head", {}),
                    "rows": found.get("rows", []),
                    "tail": found.get("tail", {}),
                    "where": found.get("where", {}),
                    "raw": found.get("raw", "")[:4000],
                    "note": found.get("note", ""),
                }
            ),
            store.now(),
        ),
    )


def _read_files(db, inbound_id: int) -> dict[str, dict]:
    """이 입고 건에 올라온 서류를 종류별로 모은다. 같은 종류가 둘이면 나중 것."""
    by_kind: dict[str, dict] = {}
    for row in store.rows(
        db.execute(
            "SELECT kind, detail, result FROM admin_inbound_files WHERE inbound_id = ? ORDER BY file_id",
            (inbound_id,),
        )
    ):
        detail = store.loads(row["detail"], {})
        detail["result"] = row["result"]
        by_kind[row["kind"]] = detail
    return by_kind


def _fill_lines(db, inbound_id: int) -> None:
    """읽은 서류로 품목 줄을 다시 만든다. 사람이 고친 값(fixed_*)은 건드리지 않는다."""
    by_kind = _read_files(db, inbound_id)
    lines = papers.merge(by_kind)
    shop = dict(
        db.execute(
            "SELECT storefront FROM admin_inbound WHERE inbound_id = ?", (inbound_id,)
        ).fetchone()
    )["storefront"]
    papers.match_parts(db, lines, shop)
    for line in lines:
        db.execute(
            """INSERT INTO admin_inbound_lines
               (inbound_id, item_key, part_id, name, spec, read_ordered, read_received,
                read_accepted, read_rejected, read_unit, invoiced, invoice_unit)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (inbound_id, item_key) DO UPDATE SET
                 part_id = excluded.part_id, name = excluded.name, spec = excluded.spec,
                 read_ordered = excluded.read_ordered, read_received = excluded.read_received,
                 read_accepted = excluded.read_accepted, read_rejected = excluded.read_rejected,
                 read_unit = excluded.read_unit, invoiced = excluded.invoiced,
                 invoice_unit = excluded.invoice_unit""",
            (
                inbound_id,
                str(line.get("item_key") or "")[:60],
                line.get("part_id"),
                str(line.get("name") or "")[:200],
                str(line.get("spec") or "")[:100],
                int(line.get("ordered", 0)),
                int(line.get("received", 0)),
                int(line.get("accepted", 0)),
                int(line.get("rejected", 0)),
                int(line.get("unit", 0)),
                int(line.get("invoiced", 0)),
                int(line.get("invoice_unit", 0)),
            ),
        )


# ---------- 보기 ----------


def detail(db, inbound_id: int) -> dict:
    """입고 건 하나를 화면이 그릴 수 있게 펼친다."""
    row = db.execute("SELECT * FROM admin_inbound WHERE inbound_id = ?", (inbound_id,)).fetchone()
    if row is None:
        raise InboundError("그 입고 건이 없습니다.")
    head = dict(row)
    files = store.rows(
        db.execute(
            """SELECT file_id, kind, filename, result, detail, created_at
                 FROM admin_inbound_files WHERE inbound_id = ? ORDER BY file_id""",
            (inbound_id,),
        )
    )
    by_kind = _read_files(db, inbound_id)
    lines = []
    for item in store.rows(
        db.execute(
            "SELECT * FROM admin_inbound_lines WHERE inbound_id = ? ORDER BY line_id",
            (inbound_id,),
        )
    ):
        accepted = (
            item["read_accepted"] if item["fixed_accepted"] is None else item["fixed_accepted"]
        )
        rejected = (
            item["read_rejected"] if item["fixed_rejected"] is None else item["fixed_rejected"]
        )
        lines.append(
            {
                **item,
                "ordered": item["read_ordered"],
                "received": item["read_received"],
                "accepted": accepted,
                "rejected": rejected,
                "unit": item["read_unit"],
                "fixed": item["fixed_accepted"] is not None or item["fixed_rejected"] is not None,
                "where": {
                    kind: next(
                        (
                            r.get("where", "")
                            for r in (by_kind.get(kind) or {}).get("rows", [])
                            if str(r.get("item_key") or "") == item["item_key"]
                        ),
                        "",
                    )
                    for kind in ("PO", "RECEIPT", "INVOICE")
                },
            }
        )
    troubles = papers.gaps(lines, bool((by_kind.get("INVOICE") or {}).get("rows")))
    sums = papers.totals(lines, troubles, (by_kind.get("PAYMENT") or {}).get("tail"))
    return {
        **head,
        "lines": lines,
        "files": [
            {
                "file_id": f["file_id"],
                "kind": f["kind"],
                "label": papers.KIND_LABEL.get(f["kind"], f["kind"]),
                "filename": f["filename"],
                "result": f["result"],
                "note": store.loads(f["detail"], {}).get("note", ""),
                "created_at": f["created_at"],
            }
            for f in files
        ],
        "gaps": troubles,
        "totals": sums,
        "review": _last_review(db, head.get("run_id")),
    }


def listing(db, status: str = "") -> list[dict]:
    """입고 작업함 목록. 상태로 거를 수 있다."""
    where, args = "", []
    if status in STATUSES:
        where, args = "WHERE i.status = ?", [status]
    return store.rows(
        db.execute(
            f"""SELECT i.inbound_id, i.transaction_id, i.storefront, i.supplier, i.order_no,
                       i.memo, i.status, i.created_at, i.decided_at,
                       (SELECT COUNT(*) FROM admin_inbound_files f
                         WHERE f.inbound_id = i.inbound_id) AS files,
                       (SELECT COUNT(*) FROM admin_inbound_lines l
                         WHERE l.inbound_id = i.inbound_id) AS items,
                       (SELECT COALESCE(SUM(COALESCE(l.fixed_accepted, l.read_accepted)), 0)
                          FROM admin_inbound_lines l WHERE l.inbound_id = i.inbound_id) AS accepted
                  FROM admin_inbound i {where}
                 ORDER BY i.inbound_id DESC LIMIT 200""",
            tuple(args),
        )
    )


def _last_review(db, run_id) -> dict | None:
    """에이전트가 남긴 마지막 검수 의견."""
    if not run_id:
        return None
    row = db.execute(
        """SELECT reason, created_at FROM admin_work_steps
            WHERE run_id = ? AND kind = 'REVIEW' ORDER BY step_id DESC LIMIT 1""",
        (run_id,),
    ).fetchone()
    return dict(row) if row is not None else None


# ---------- 고치기 ----------


def fix_line(db, inbound_id: int, line_id: int, accepted: int, rejected: int) -> None:
    """사람이 정상·격리 수를 고친다. 봇이 읽은 값은 그대로 남겨 둔다."""
    row = db.execute(
        "SELECT read_received FROM admin_inbound_lines WHERE line_id = ? AND inbound_id = ?",
        (line_id, inbound_id),
    ).fetchone()
    if row is None:
        raise InboundError("그 품목 줄이 없습니다.")
    if accepted < 0 or rejected < 0:
        raise InboundError("수량은 0보다 작을 수 없습니다.")
    received = int(dict(row)["read_received"])
    if received and accepted + rejected > received:
        raise InboundError(f"정상 + 격리가 실수령 {received}개를 넘을 수 없습니다.")
    with store.transaction(db):
        _guard_open(db, inbound_id)
        db.execute(
            "UPDATE admin_inbound_lines SET fixed_accepted = ?, fixed_rejected = ? WHERE line_id = ?",
            (accepted, rejected, line_id),
        )


def enroll(db, inbound_id: int, line_id: int) -> int:
    """서류에서 읽은 품목을 어드민 상품 목록에 올린다. (매긴 part_id)

    가구 쪽은 팀 상품 자료가 비어 있어 SKU 로만 오므로, 서류에 적힌 이름·규격·단가로
    admin_catalog 에 적어 두고 재고를 붙인다. 팀 parts 는 건드리지 않는다.
    """
    row = db.execute(
        "SELECT item_key, name, spec, read_unit FROM admin_inbound_lines WHERE line_id = ? AND inbound_id = ?",
        (line_id, inbound_id),
    ).fetchone()
    if row is None:
        raise InboundError("그 품목 줄이 없습니다.")
    line = dict(row)
    sku = str(line["item_key"] or "").strip()
    if not sku:
        raise InboundError("서류에 품목 키가 없어 상품으로 올릴 수 없습니다.")
    digits = "".join(c for c in sku if c.isdigit())
    if not digits:
        raise InboundError(f"품목 키 '{sku}' 로는 상품 번호를 만들 수 없습니다.")
    part_id = int(digits)
    with store.transaction(db):
        _guard_open(db, inbound_id)
        db.execute(
            """INSERT INTO admin_catalog (part_id, sku, name, spec, unit_price, source, created_at)
               VALUES (?, ?, ?, ?, ?, '서류', ?)
               ON CONFLICT (part_id) DO UPDATE SET
                 name = excluded.name, spec = excluded.spec, unit_price = excluded.unit_price""",
            (
                part_id,
                sku[:60],
                line["name"][:200],
                line["spec"][:100],
                line["read_unit"],
                store.now(),
            ),
        )
        db.execute(
            "UPDATE admin_inbound_lines SET part_id = ? WHERE line_id = ?", (part_id, line_id)
        )
    return part_id


def link_many(db, ids: list[int], staff: dict, note: str = "") -> dict:
    """체크리스트로 고른 입고 건을 한꺼번에 재고에 연동한다 (2026-12-30 사용자 지시).

    한 건이 막혀도 나머지는 넣고, 막힌 건의 까닭을 그대로 돌려준다.
    """
    done, failed, total = [], [], 0
    for inbound_id in ids[:50]:
        try:
            got = link_stock(db, inbound_id, staff, note)
            done.append(inbound_id)
            total += int(got["accepted"])
        except (InboundError, stock.StockError) as error:
            failed.append({"inbound_id": inbound_id, "why": str(error)})
    return {"linked": done, "failed": failed, "accepted": total}


def pick_part(db, inbound_id: int, line_id: int, part_id: int) -> None:
    """봇이 못 맞춘 품목을 사람이 고른다. 팀 parts 는 읽기만 한다."""
    known = (
        db.execute("SELECT 1 FROM parts WHERE part_id = ?", (part_id,)).fetchone()
        or db.execute("SELECT 1 FROM admin_catalog WHERE part_id = ?", (part_id,)).fetchone()
    )
    if known is None:
        raise InboundError("그 상품이 이 회사 자료에 없습니다.")
    with store.transaction(db):
        _guard_open(db, inbound_id)
        db.execute(
            "UPDATE admin_inbound_lines SET part_id = ? WHERE line_id = ? AND inbound_id = ?",
            (part_id, line_id, inbound_id),
        )


def _guard_open(db, inbound_id: int) -> None:
    row = db.execute(
        "SELECT status FROM admin_inbound WHERE inbound_id = ?", (inbound_id,)
    ).fetchone()
    if row is None:
        raise InboundError("그 입고 건이 없습니다.")
    if dict(row)["status"] in ("CONFIRMED", "LINKED", "REJECTED"):
        raise InboundError("이미 등록·연동한 입고 건은 고칠 수 없습니다.")


# ---------- 승인 ----------


def confirm(db, inbound_id: int, staff: dict, note: str = "") -> dict:
    """사람이 '이상없음' 을 누른다. 입고 서류로 등록만 하고 재고는 아직 안 바뀐다.

    재고에 넣는 것은 그다음 '재고 연동' 에서 한다 (2026-12-30 사용자 지시).
    """
    found = detail(db, inbound_id)
    if found["status"] in ("CONFIRMED", "LINKED"):
        raise InboundError("이미 등록한 입고 서류입니다.")
    if found["status"] == "REJECTED":
        raise InboundError("반려한 건은 등록할 수 없습니다.")
    with store.transaction(db):
        run_id = found.get("run_id") or _open_run(db, inbound_id)
        audit.add_step(
            db,
            run_id,
            "사람",
            "APPROVAL",
            "OK",
            reason=(note or "이상없음 · 입고 서류로 등록")[:300],
            approval_required=True,
            approved_by=staff.get("user_id"),
        )
        db.execute(
            "UPDATE admin_inbound SET status = 'CONFIRMED', decided_at = ? WHERE inbound_id = ?",
            (store.now(), inbound_id),
        )
    return {"inbound_id": inbound_id, "status": "CONFIRMED"}


def _open_run(db, inbound_id: int) -> int:
    run_id, _ = audit.open_run(db, "INBOUND", "EVENT", f"inbound:{inbound_id}")
    db.execute("UPDATE admin_inbound SET run_id = ? WHERE inbound_id = ?", (run_id, inbound_id))
    return run_id


def link_stock(db, inbound_id: int, staff: dict, note: str = "") -> dict:
    """등록한 입고 서류를 재고 현황에 연동한다. 정상 수량만 들어간다.

    상태 바꾸기·재고 넣기·기록을 한 트랜잭션에 묶는다. 중간에 실패하면
    재고도 함께 되돌아간다. 같은 서류를 두 번 눌러도 재고는 한 번만 는다
    (admin_stock_moves 의 UNIQUE (source_ref, part_id)).
    """
    found = detail(db, inbound_id)
    if found["status"] == "LINKED":
        raise InboundError("이미 재고에 연동한 입고 건입니다.")
    if found["status"] != "CONFIRMED":
        raise InboundError("먼저 '이상없음' 을 눌러 입고 서류로 등록해 주세요.")
    missing = [line for line in found["lines"] if not line.get("part_id")]
    if missing:
        raise InboundError(
            f"아직 상품을 못 고른 품목이 {len(missing)}개 있습니다. 먼저 골라 주세요."
        )

    put = 0
    # 재고 표식은 입고 건 번호가 아니라 **서류** 기준이다. 같은 증빙을 다시 올려
    # 승인해도 수량이 두 번 들어가지 않는다 (admin_stock_moves 의 UNIQUE).
    mark = _mark(db, inbound_id, found)
    with store.transaction(db):
        run_id = found.get("run_id") or _open_run(db, inbound_id)
        for line in found["lines"]:
            amount = int(line["accepted"])
            if amount <= 0:
                continue  # 전량 보류·격리면 재고가 늘지 않는다
            part_id = int(line["part_id"])
            # 재고 관리에 아직 없는 상품이면 먼저 올린다(초기 수량 0으로)
            stock.register(
                db,
                part_id=part_id,
                safety_stock=DEMO_SAFETY,
                order_qty=DEMO_ORDER_QTY,
                initial=0,
                run_id=run_id,
                approved_by=staff.get("user_id"),
            )
            # 같은 서류를 두 번 올려도 한 번만 들어간다 (source_ref 가 UNIQUE)
            added = db.execute(
                """INSERT OR IGNORE INTO admin_stock_moves
                       (part_id, delta, reason, source_ref, approved_by, run_id, created_at)
                   VALUES (?, ?, '서류 입고', ?, ?, ?, ?)""",
                (
                    part_id,
                    amount,
                    f"{mark}:{part_id}",
                    staff.get("user_id"),
                    run_id,
                    store.now(),
                ),
            ).rowcount
            if added:
                put += amount
        audit.add_step(
            db,
            run_id,
            "사람",
            "ACTION",
            "OK",
            reason=(note or f"재고 연동 · 정상 {put}개")[:300],
            approved_by=staff.get("user_id"),
        )
        audit.set_status(db, run_id, "COMPLETED")
        db.execute("UPDATE admin_inbound SET status = 'LINKED' WHERE inbound_id = ?", (inbound_id,))
    return {"inbound_id": inbound_id, "accepted": put, "status": "LINKED"}


def _mark(db, inbound_id: int, found: dict) -> str:
    """이 입고가 어느 서류로 들어온 것인지. 납품 증빙의 문서 번호를 먼저 쓴다.

    한 발주에 2차 입고가 오면 증빙의 문서 번호가 달라서 따로 들어가고,
    같은 증빙을 다시 올리면 같은 표식이라 한 번만 들어간다.
    """
    by_kind = _read_files(db, inbound_id)
    for kind in ("RECEIPT", "INVOICE", "PO"):
        doc_no = str(((by_kind.get(kind) or {}).get("head") or {}).get("doc_no") or "").strip()
        if doc_no:
            return f"inbound:{doc_no}"[:70]
    return f"inbound:{found.get('transaction_id') or inbound_id}"[:70]


def reject(db, inbound_id: int, staff: dict, note: str = "") -> dict:
    """반려한다. 재고는 건드리지 않는다."""
    row = db.execute(
        "SELECT status, run_id FROM admin_inbound WHERE inbound_id = ?", (inbound_id,)
    ).fetchone()
    if row is None:
        raise InboundError("그 입고 건이 없습니다.")
    found = dict(row)
    if found["status"] == "LINKED":
        raise InboundError("이미 재고에 연동한 건은 반려할 수 없습니다.")
    with store.transaction(db):
        run_id = found.get("run_id") or _open_run(db, inbound_id)
        audit.add_step(
            db,
            run_id,
            "사람",
            "APPROVAL",
            "REJECTED",
            reason=(note or "서류를 다시 봐야 합니다")[:300],
            approval_required=True,
            approved_by=staff.get("user_id"),
        )
        audit.set_status(db, run_id, "REJECTED")
        db.execute(
            "UPDATE admin_inbound SET status = 'REJECTED', decided_at = ? WHERE inbound_id = ?",
            (store.now(), inbound_id),
        )
    return {"inbound_id": inbound_id, "status": "REJECTED"}


# ---------- 서류 발급 ----------

PAPER_KINDS = {
    "RECEIPT_OUT": "입고증",
    "INVOICE_CHECK": "거래명세 대조표",
    "PAYMENT_DRAFT": "지출결의서 초안",
}


def issue(db, inbound_id: int, kind: str) -> dict:
    """발급할 서류의 내용을 만든다. 화면이 서식대로 그려 인쇄(PDF 저장)한다.

    PDF 라이브러리를 더하지 않는다. 한글이 깨지지 않고 의존성이 늘지 않는다.
    승인 전에는 draft 가 참이라 화면이 '초안' 도장을 찍는다.
    """
    if kind not in PAPER_KINDS:
        raise InboundError("그런 서류는 발급하지 않습니다.")
    found = detail(db, inbound_id)
    totals = found["totals"]
    lines = [
        {
            "name": line["name"] or line["item_key"],
            "spec": line["spec"],
            "item_key": line["item_key"],
            "ordered": line["ordered"],
            "received": line["received"],
            "accepted": line["accepted"],
            "rejected": line["rejected"],
            "short": max(0, papers.shortfall(line)),
            "unit": line["unit"],
            "amount": line["accepted"] * line["unit"],
            "invoiced": line["invoiced"],
            "invoice_unit": line["invoice_unit"],
        }
        for line in found["lines"]
    ]
    return {
        "kind": kind,
        "label": PAPER_KINDS[kind],
        "draft": found["status"] not in ("CONFIRMED", "LINKED"),
        "transaction_id": found["transaction_id"],
        "order_no": found["order_no"],
        "supplier": found["supplier"],
        "storefront": found["storefront"],
        "memo": found["memo"],
        "issued_at": store.now(),
        "decided_at": found.get("decided_at"),
        "lines": lines,
        "totals": totals,
        "gaps": [g["text"] for g in found["gaps"]],
        "review": found.get("review"),
    }


# ---------- 서류함 ----------


def search_papers(db, q: str = "", kind: str = "", since: str = "", until: str = "") -> dict:
    """올라온 서류와 만든 서류를 함께 찾는다. 고객 조회와 같은 모양으로.

    q 는 회사명·서류 번호·품목 이름·품목 키 어디에나 걸린다.
    """
    where = ["1 = 1"]
    args: list = []
    if kind in papers.KIND_LABEL:
        where.append("f.kind = ?")
        args.append(kind)
    if since:
        where.append("f.created_at >= ?")
        args.append(since)
    if until:
        where.append("f.created_at < ?")
        args.append(_next_day(until))
    if q:
        where.append(
            """(i.supplier LIKE ? OR i.transaction_id LIKE ? OR f.filename LIKE ?
                 OR EXISTS (SELECT 1 FROM admin_inbound_lines l
                             WHERE l.inbound_id = i.inbound_id
                               AND (l.name LIKE ? OR l.item_key LIKE ?)))"""
        )
        args += [f"%{q}%"] * 5
    rows = store.rows(
        db.execute(
            f"""SELECT f.file_id, f.kind, f.filename, f.result, f.created_at,
                       i.inbound_id, i.transaction_id, i.supplier, i.status, i.memo
                  FROM admin_inbound_files f
                  JOIN admin_inbound i ON i.inbound_id = f.inbound_id
                 WHERE {" AND ".join(where)}
                 ORDER BY f.file_id DESC LIMIT 200""",
            tuple(args),
        )
    )
    for row in rows:
        row["label"] = papers.KIND_LABEL.get(row["kind"], row["kind"])
        row["side"] = "받은 서류"
    made = _made_papers(db, q, since, until)
    return {
        "rows": rows + made,
        "kinds": [{"key": k, "label": v} for k, v in papers.KIND_LABEL.items() if k != "UNKNOWN"],
        "counts": {
            "received": len(rows),
            "made": len(made),
        },
    }


def _made_papers(db, q: str, since: str, until: str) -> list[dict]:
    """발주 작업함에서 만든 발주서·지출결의서."""
    where = ["1 = 1"]
    args: list = []
    if since:
        where.append("p.created_at >= ?")
        args.append(since)
    if until:
        where.append("p.created_at < ?")
        args.append(_next_day(until))
    if q:
        where.append(
            """(p.doc_no LIKE ? OR COALESCE(s.name, '') LIKE ?
                 OR EXISTS (SELECT 1 FROM admin_purchase_lines l
                             WHERE l.purchase_id = p.purchase_id
                               AND (l.name LIKE ? OR l.item_key LIKE ?)))"""
        )
        args += [f"%{q}%"] * 4
    rows = store.rows(
        db.execute(
            f"""SELECT p.purchase_id, p.kind, p.doc_no, p.status, p.memo, p.created_at,
                       COALESCE(s.name, '') AS supplier
                  FROM admin_purchase p
                  LEFT JOIN admin_suppliers s ON s.supplier_id = p.supplier_id
                 WHERE {" AND ".join(where)}
                 ORDER BY p.purchase_id DESC LIMIT 100""",
            tuple(args),
        )
    )
    for row in rows:
        row["label"] = "발주서" if row["kind"] == "PO" else "지출결의서"
        row["side"] = "만든 서류"
        row["filename"] = row["doc_no"]
        row["result"] = "ok"
        row["transaction_id"] = row["doc_no"]
    return rows


def _next_day(day: str) -> str:
    """'YYYY-MM-DD' 의 다음 날. 끝 날짜를 하루 통째로 넣으려고 쓴다."""
    from datetime import date, timedelta

    try:
        return (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    except ValueError:
        return day


def excel(db, inbound_id: int, kind: str) -> tuple[str, bytes]:
    """입고증·명세 대조표·지출결의서 초안을 xlsx 로 (2026-12-30 사용자 요청)."""
    from app.admin.work import xlsxout

    made = issue(db, inbound_id, kind)
    rows: list[list] = [
        [f"{made['label']}{' (초안)' if made['draft'] else ''}"],
        [],
        ["공통 거래 번호", made["transaction_id"], "발주 번호", made.get("order_no") or ""],
        ["공급처", made.get("supplier") or "", "발급 시각", (made.get("issued_at") or "")[:19]],
        ["메모", made.get("memo") or ""],
        [],
        [
            "품목 및 규격",
            "품목 키",
            "발주(개)",
            "실수령(개)",
            "정상(개)",
            "격리(개)",
            "미납(개)",
            "단가(원)",
            "공급가액(원)",
        ],
    ]
    head_at = len(rows) - 1
    for line in made["lines"]:
        rows.append(
            [
                " ".join(x for x in (line["name"], line.get("spec") or "") if x),
                line["item_key"],
                line["ordered"],
                line["received"],
                line["accepted"],
                line["rejected"],
                line["short"],
                line["unit"],
                line["amount"],
            ]
        )
    t = made["totals"]
    rows += [
        [],
        [
            "검수 확정",
            "",
            "",
            "",
            t["accepted"],
            t["rejected"],
            t["short"],
            "",
            t["accepted_total"],
        ],
        ["지급 승인액", "", "", "", "", "", "", "", t["payable"]],
    ]
    if made["gaps"]:
        rows += [[], ["차이"]] + [[gap["text"]] for gap in made["gaps"]]
    if made.get("review"):
        rows += [[], ["발주·입고 에이전트 검수", made["review"]["reason"]]]
    data = xlsxout.sheet(rows, heads={0, head_at}, widths=[34, 14, 10, 11, 10, 10, 10, 12, 14])
    return f"{made['transaction_id']}_{made['label']}.xlsx", data
