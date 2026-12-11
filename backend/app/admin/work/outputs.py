"""서류 생성 도구. 에이전트가 아니라 일반 코드다."""

import csv
from pathlib import Path

from app.admin import store

HEADER = ("부품ID", "부품명", "수량", "단가", "합계", "참고 판매가")
KEYS = ("part_id", "name", "quantity", "unit_price", "amount", "reference_price")


def _cell(value):
    if value is None:
        return ""
    # 엑셀이 수식으로 실행하지 않게 한다.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_purchase_order(db, run_id: int, lines: list[dict], out_dir: Path) -> int:
    """발주서 초안(DRAFT)을 만든다. 파일은 admin_outputs 행의 경로로만 찾는다."""
    version = db.execute(
        "SELECT COUNT(*) + 1 FROM admin_outputs WHERE run_id = ? AND kind = 'PURCHASE_ORDER'",
        (run_id,),
    ).fetchone()[0]
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    path = Path(out_dir) / f"PO_{run_id}_v{version}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows([_cell(line[key]) for key in KEYS] for line in lines)
    return db.execute(
        """INSERT INTO admin_outputs (run_id, kind, path, version, status, lines, created_at)
           VALUES (?, 'PURCHASE_ORDER', ?, ?, 'DRAFT', ?, ?)""",
        (run_id, str(path), version, store.dumps(lines), store.now()),
    ).lastrowid
