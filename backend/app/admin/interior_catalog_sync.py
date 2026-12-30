"""가구 상품을 어드민 쪽 parts 모양으로 옮겨 담는다 (2026-12-30).

가구 어드민의 상품 관리가 빈 화면이던 까닭: 어드민은 `parts` 를 보는데
가구 상품은 팀 MySQL 의 `catalog_items` 에만 있고 어드민 DB 에는 사본이 없었다.
팀 MySQL 은 **읽기만** 하고, 어드민 SQLite 의 `parts` 에 사본을 만든다.

쓰는 법:
    python -m app.admin.interior_catalog_sync --check     # 몇 행인지만 본다
    python -m app.admin.interior_catalog_sync --apply     # 사본을 만든다
"""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ADMIN_DB = Path(__file__).resolve().parents[2] / ".admin_data" / "admin_interior_team.sqlite3"
ENV = Path(__file__).resolve().parents[3] / ".env"
# .env 의 가구 DB 이름이 실제 RDS 와 달라서 실제 이름을 쓴다 (AI_HANDOFF 2026-12-10 기록)
DB_NAME = "buildwise_interior"


def _env() -> dict[str, str]:
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))
    need = (
        "INTERIOR_MYSQL_HOST",
        "INTERIOR_MYSQL_PORT",
        "INTERIOR_MYSQL_USER",
        "INTERIOR_MYSQL_PASSWORD",
    )
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"접속 정보가 없습니다: {', '.join(missing)}")
    return {k: os.environ[k] for k in need}


def _read_items() -> list[tuple]:
    import mysql.connector

    cfg = _env()
    cn = mysql.connector.connect(
        host=cfg["INTERIOR_MYSQL_HOST"],
        port=int(cfg["INTERIOR_MYSQL_PORT"]),
        database=DB_NAME,
        user=cfg["INTERIOR_MYSQL_USER"],
        password=cfg["INTERIOR_MYSQL_PASSWORD"],
        connection_timeout=15,
    )
    try:
        with cn.cursor() as cur:
            cur.execute(
                "SELECT catalog_item_id, sku, category, name, color, price, stock, image_url, specs"
                " FROM catalog_items ORDER BY catalog_item_id"
            )
            return cur.fetchall()
    finally:
        cn.close()


def _as_part(row: tuple) -> tuple:
    """catalog_items 한 줄을 어드민 parts 한 줄로 옮긴다."""
    item_id, sku, category, name, color, price, stock, image_url, specs = row
    extra = {"sku": sku or "", "color": color or ""}
    if specs:
        with_specs = specs if isinstance(specs, dict) else None
        if with_specs is None:
            try:
                with_specs = json.loads(specs)
            except TypeError, ValueError:
                with_specs = {}
        if isinstance(with_specs, dict):
            extra.update(with_specs)
    return (
        int(item_id),
        (category or "furniture"),
        # 가구는 브랜드 칸이 없다. 색을 적어 두면 목록에서 같은 이름을 가릴 수 있다
        (color or ""),
        name or "",
        sku or "",
        json.dumps(extra, ensure_ascii=False),
        int(price or 0),
        None if stock is None else int(stock),
        None,
        image_url or "",
    )


def _widen_category(db: sqlite3.Connection) -> bool:
    """가구 DB 의 parts 는 CHECK 가 PC 분류만 받는다. 가구 분류도 받게 표를 새로 만든다.

    SQLite 는 CHECK 를 고칠 수 없어 같은 칸으로 표를 만들고 옮긴다. 가구 도메인 DB 에서만 돈다.
    """
    found = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='parts'"
    ).fetchone()
    if not found or "wardrobe" in (found[0] or ""):
        return False
    db.executescript(
        """
        CREATE TABLE parts_new (
          part_id        INTEGER PRIMARY KEY,
          category       VARCHAR(30) NOT NULL,
          brand          VARCHAR(80) NOT NULL DEFAULT '',
          name           VARCHAR(200) NOT NULL,
          model_number   VARCHAR(120) NOT NULL DEFAULT '',
          specs          TEXT NOT NULL DEFAULT '{}',
          current_price  INTEGER NOT NULL DEFAULT 0,
          stock_quantity INTEGER,
          power_draw_w   INTEGER,
          image_url      VARCHAR(500) NOT NULL DEFAULT ''
        );
        INSERT INTO parts_new SELECT part_id,category,brand,name,model_number,specs,
               current_price,stock_quantity,power_draw_w,image_url FROM parts;
        DROP TABLE parts;
        ALTER TABLE parts_new RENAME TO parts;
        """
    )
    db.commit()
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="가구 상품을 어드민 parts 로 옮겨 담는다")
    ap.add_argument("--apply", action="store_true", help="실제로 사본을 만든다")
    ap.add_argument("--check", action="store_true", help="행 수만 본다")
    args = ap.parse_args(argv)

    if not ADMIN_DB.exists():
        print(f"어드민 DB 가 없습니다: {ADMIN_DB}")
        return 1

    db = sqlite3.connect(ADMIN_DB)
    before = db.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
    if args.check and not args.apply:
        rows = _read_items()
        print(f"팀 MySQL 가구 상품 {len(rows)}행 · 어드민 parts 지금 {before}행")
        db.close()
        return 0

    if not args.apply:
        print("아무것도 하지 않았습니다. --check 나 --apply 를 주세요.")
        db.close()
        return 0

    widened = _widen_category(db)
    if widened:
        print("가구 분류를 받도록 parts 표를 새로 만들었습니다")
    rows = [_as_part(r) for r in _read_items()]
    db.executemany(
        "INSERT OR REPLACE INTO parts"
        " (part_id,category,brand,name,model_number,specs,current_price,"
        "  stock_quantity,power_draw_w,image_url)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        rows,
    )
    db.commit()
    after = db.execute("SELECT COUNT(*) FROM parts").fetchone()[0]
    kinds = db.execute("SELECT COUNT(DISTINCT category) FROM parts").fetchone()[0]
    db.close()
    print(f"옮겨 담음: {before}행 → {after}행 (분류 {kinds}가지)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
