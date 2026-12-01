"""Read-only coverage of the furniture catalog for its administrator.

The catalog is a 2026-11-30 IKEA UK snapshot. Prices are UK display prices converted to won with
the ECB reference rate of the same day, and items have not been checked one by one against the
official pages (docs/database/interior-catalog.md). Those facts are not stored per row, so they
are reported here as the catalog's provenance.
"""

from contextlib import closing
from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from app.db.connection import get_connection
from app.domains.interior.admin_inventory import _CATALOG_SCOPE, INTERIOR_COMPANY_ID

CACHE_SECONDS = 60
SOURCE = "IKEA UK 카탈로그 스냅샷"
FX_DATE = "2026-11-30"
PROVENANCE_NOTE = (
    "출처, 가격 기준, 환율 기준일, 검증 상태는 상품마다 저장된 값이 아니라 카탈로그를 적재할 때 "
    "기록한 값입니다. 상품별 공식 페이지 대조는 아직 하지 않았습니다."
)
_cache: dict[tuple[int, int], tuple[float, dict]] = {}
_cache_lock = Lock()


def _read(company_id: int, account_id: int) -> dict:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT i.category, COUNT(*), SUM(i.price>0), SUM(i.stock IS NOT NULL),"
            " SUM(i.stock>0), SUM(i.image_url IS NOT NULL AND i.image_url<>'') "
            + _CATALOG_SCOPE
            + " GROUP BY i.category",
            (company_id, INTERIOR_COMPANY_ID, account_id),
        )
        rows = cursor.fetchall()
    categories = [
        {
            "category": category,
            "total": int(total),
            "priced": int(priced or 0),
            "stock_known": int(stock_known or 0),
            "in_stock": int(in_stock or 0),
            "with_image": int(with_image or 0),
            "reviewed": None,
        }
        for category, total, priced, stock_known, in_stock, with_image in rows
    ]
    total = sum(item["total"] for item in categories)
    return {
        "checked_at": datetime.now(UTC),
        "source": SOURCE,
        "total": total,
        "categories": categories,
        "price_status": [],
        "data_status": [{"value": "unverified", "count": total}] if total else [],
        "price_basis": [{"value": "GBP_ECB_REFERENCE", "count": total}] if total else [],
        "revisions": [],
        "fx_date_min": FX_DATE if total else None,
        "fx_date_max": FX_DATE if total else None,
        "compatibility": [],
        "provenance_note": PROVENANCE_NOTE,
    }


def catalog_health(company_id: int, account_id: int) -> dict:
    key = (company_id, account_id)
    now = monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and now - cached[0] < CACHE_SECONDS:
            return cached[1]
    result = _read(company_id, account_id)
    with _cache_lock:
        _cache[key] = (monotonic(), result)
    return result
