"""Read-only catalog coverage for the shop administrator.

Counts come straight from the shared catalog. Nothing here edits parts, prices or stock.
"""

from contextlib import closing
from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from app.db.connection import get_connection
from app.domains.hardware.pc_consultation.inventory import _SCOPE
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID, SHOP_SOURCE

CACHE_SECONDS = 60
_PROVENANCE_KEYS = ("price_status", "data_status", "price_basis", "revision")
_cache: dict[tuple[int, int], tuple[float, dict]] = {}
_cache_lock = Lock()


def _scope(company_id: int, account_id: int) -> tuple:
    return (company_id, SHOP_COMPANY_ID, account_id, SHOP_SOURCE)


def _value_counts(rows) -> list[dict]:
    return [{"value": value, "count": int(count)} for value, count in rows]


def _read(company_id: int, account_id: int) -> dict:
    scope = _scope(company_id, account_id)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.category, COUNT(*),"
            " SUM(p.current_price>0 AND p.current_price=FLOOR(p.current_price)),"
            " SUM(p.stock_quantity IS NOT NULL), SUM(p.stock_quantity>0),"
            " SUM(p.image_url IS NOT NULL AND p.image_url<>''),"
            " SUM(COALESCE(JSON_LENGTH(p.specs->'$._provenance.reviewed_fields'),0)>0) "
            + _SCOPE
            + " GROUP BY p.category",
            scope,
        )
        categories = [
            {
                "category": category,
                "total": int(total),
                "priced": int(priced or 0),
                "stock_known": int(stock_known or 0),
                "in_stock": int(in_stock or 0),
                "with_image": int(with_image or 0),
                "reviewed": int(reviewed or 0),
            }
            for category, total, priced, stock_known, in_stock, with_image, reviewed in (
                cursor.fetchall()
            )
        ]
        provenance = {}
        for key in _PROVENANCE_KEYS:
            cursor.execute(
                f"SELECT p.specs->>'$._provenance.{key}' AS v, COUNT(*) "
                + _SCOPE
                + " GROUP BY v ORDER BY COUNT(*) DESC LIMIT 10",
                scope,
            )
            provenance[key] = _value_counts(cursor.fetchall())
        cursor.execute(
            "SELECT MIN(p.specs->>'$._provenance.fx_date'), MAX(p.specs->>'$._provenance.fx_date') "
            + _SCOPE,
            scope,
        )
        fx_date_min, fx_date_max = cursor.fetchone() or (None, None)
        cursor.execute(
            "SELECT pc.support_status, COUNT(*) FROM part_compatibility pc"
            " WHERE pc.part_a_id IN (SELECT p.part_id " + _SCOPE + ")"
            " GROUP BY pc.support_status ORDER BY COUNT(*) DESC",
            scope,
        )
        compatibility = _value_counts(cursor.fetchall())
    return {
        "checked_at": datetime.now(UTC),
        "source": SHOP_SOURCE,
        "total": sum(item["total"] for item in categories),
        "categories": categories,
        "price_status": provenance["price_status"],
        "data_status": provenance["data_status"],
        "price_basis": provenance["price_basis"],
        "revisions": provenance["revision"],
        "fx_date_min": fx_date_min,
        "fx_date_max": fx_date_max,
        "compatibility": compatibility,
    }


def catalog_health(company_id: int, account_id: int) -> dict:
    """Return coverage counts for the administrator's shop, cached briefly per account."""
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
