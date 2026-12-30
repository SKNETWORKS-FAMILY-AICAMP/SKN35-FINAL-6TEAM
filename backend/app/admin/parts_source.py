"""시연 견적에 쓸 실제 부품 (팀 TiDB dev_database.parts 를 읽기만 한다).

연결 설정은 .env 의 DB_HOST·DB_PORT·DB_USERNAME·DB_PASSWORD·DB_DATABASE (TLS).
한 번 읽은 결과는 data/admin/seed/parts_snapshot.json 에 저장해 오프라인에서도 쓴다.
가짜 '모아' 부품(fixture)은 쓰지 않는다 — 팀 요청(2026-11-20).
"""

import json
import os
import re

from dotenv import dotenv_values

from app.core.config import REPO_ROOT

SNAPSHOT = REPO_ROOT / "data" / "admin" / "seed" / "parts_snapshot.json"
CATEGORIES = ("cpu", "motherboard", "ram", "gpu", "storage", "psu", "case", "cooler")


def _tidb_settings() -> dict:
    s = {**dotenv_values(REPO_ROOT / ".env", interpolate=False), **os.environ}
    keys = ("DB_HOST", "DB_PORT", "DB_USERNAME", "DB_PASSWORD", "DB_DATABASE")
    missing = [k for k in keys if not s.get(k)]
    if missing:
        raise RuntimeError(f".env 에 TiDB 설정이 없습니다: {', '.join(missing)}")
    config = {
        "host": s["DB_HOST"],
        "port": int(s["DB_PORT"]),
        "user": s["DB_USERNAME"],
        "password": s["DB_PASSWORD"],
        "database": s["DB_DATABASE"],
        "charset": "utf8mb4",
        "connection_timeout": 10,
        "ssl_disabled": False,
        "use_pure": True,
    }
    if s.get("DB_SSL_CA"):
        config.update(ssl_ca=s["DB_SSL_CA"], ssl_verify_cert=True, ssl_verify_identity=True)
    return config


def fetch_from_tidb(per_category: int = 14) -> list[dict]:
    import mysql.connector

    try:
        connection = mysql.connector.connect(**_tidb_settings())
    except RuntimeError:
        # .env 에 TiDB 설정이 없으면 팀 공용 연결 설정을 쓴다 (읽기만) — 2026-12-30
        from app.db.connection import get_connection

        connection = get_connection()
    try:
        cursor = connection.cursor(dictionary=True)
        found = []
        for category in CATEGORIES:
            cursor.execute(
                """SELECT part_id, category, brand, name, model_number,
                          current_price, stock_quantity, image_url FROM parts
                   WHERE category = %s AND current_price IS NOT NULL AND current_price > 0
                   ORDER BY part_id LIMIT %s""",
                (category, per_category * 6),
            )
            rows = cursor.fetchall()
            step = max(len(rows) // per_category, 1)
            found.extend(rows[::step][:per_category])
        return [
            {
                "part_id": r["part_id"],
                "category": r["category"],
                "brand": r["brand"],
                "name": r["name"],
                "price": int(r["current_price"]),
                # 2026-12-30: 사진·모델번호·재고도 팀 표에서 그대로 가져온다.
                # 전에는 다섯 칸만 퍼 와서 상품 관리 화면에 사진이 없고 재고가 늘 0이었다.
                "model_number": r.get("model_number"),
                "stock": int(r["stock_quantity"] or 0),
                "image_url": r.get("image_url"),
            }
            for r in found
        ]
    finally:
        connection.close()


def display_name(name: str) -> str:
    """수집 때 붙인 12자리 식별 꼬리표([abc123...])는 화면에서 뗀다."""
    return re.sub(r"\s*\[[0-9a-f]{12}\]$", "", name).strip()


def load(refresh: bool = False) -> tuple[list[dict], str]:
    """(부품 목록, 출처). TiDB 실패 시 마지막 스냅샷을 쓴다."""
    if refresh or not SNAPSHOT.exists():
        try:
            parts = fetch_from_tidb()
            SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
            SNAPSHOT.write_text(json.dumps(parts, ensure_ascii=False, indent=1), encoding="utf-8")
            return parts, "tidb"
        except Exception as error:
            if not SNAPSHOT.exists():
                raise RuntimeError(f"TiDB 부품을 읽지 못했고 스냅샷도 없습니다: {error}") from None
    return json.loads(SNAPSHOT.read_text(encoding="utf-8")), "snapshot"
