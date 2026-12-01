"""Read and update the authorized furniture catalog's stock quantities."""

from contextlib import closing

from app.db.connection import get_connection

INTERIOR_COMPANY_ID = 2026113001
_CATALOG_SCOPE = """
    FROM buildwise_interior.catalog_items i
    JOIN buildwise_interior.companies c
        ON c.company_id=i.company_id AND CAST(c.domain_id AS BINARY)='interior'
    JOIN buildwise_interior.accounts a
        ON a.company_id=c.company_id AND CAST(a.role AS BINARY)='admin'
    WHERE i.company_id=%s AND i.company_id=%s AND a.account_id=%s
"""


class StockConflict(Exception):
    """The requested item changed after the administrator read it."""


def read_admin_credentials(company_id: int, account_id: int) -> tuple[str, str] | None:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT a.login_id,a.password_hash FROM buildwise_interior.accounts a "
            "JOIN buildwise_interior.companies c ON c.company_id=a.company_id "
            "WHERE a.company_id=%s AND a.company_id=%s AND a.account_id=%s "
            "AND CAST(a.role AS BINARY)='admin' AND CAST(c.domain_id AS BINARY)='interior'",
            (company_id, INTERIOR_COMPANY_ID, account_id),
        )
        return cursor.fetchone()


def _stock_item(row: tuple[int, str, str, str, int]) -> dict:
    item_id, name, color, sku, stock = row
    label = " · ".join(value for value in (name, color, sku) if value)
    return {"part_id": str(item_id), "name": label, "stock_quantity": stock}


def list_stock(company_id: int, account_id: int, *, query: str, after: int, limit: int) -> dict:
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT i.catalog_item_id,i.name,i.color,i.sku,i.stock "
            + _CATALOG_SCOPE
            + " AND i.catalog_item_id>%s AND (LOCATE(%s,i.name)>0 OR LOCATE(%s,i.color)>0 "
            "OR LOCATE(LOWER(%s),LOWER(i.sku))>0) ORDER BY i.catalog_item_id LIMIT %s",
            (company_id, INTERIOR_COMPANY_ID, account_id, after, query, query, query, limit + 1),
        )
        rows = cursor.fetchall()
    return {
        "items": [_stock_item(row) for row in rows[:limit]],
        "next_after": str(rows[limit - 1][0]) if len(rows) > limit else None,
    }


def set_stock(
    company_id: int,
    account_id: int,
    item_id: int,
    *,
    stock_quantity: int,
    expected_stock_quantity: int | None,
) -> dict | None:
    """Set stock under an account-scoped row lock and reject changes to stale values."""
    scope = (company_id, INTERIOR_COMPANY_ID, account_id, item_id)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT i.catalog_item_id,i.name,i.color,i.sku,i.stock "
            + _CATALOG_SCOPE
            + " AND i.catalog_item_id=%s FOR UPDATE",
            scope,
        )
        row = cursor.fetchone()
        if row is None:
            return None
        if row[4] != expected_stock_quantity:
            raise StockConflict
        if row[4] != stock_quantity:
            cursor.execute(
                "UPDATE buildwise_interior.catalog_items i "
                "JOIN buildwise_interior.companies c "
                "ON c.company_id=i.company_id AND CAST(c.domain_id AS BINARY)='interior' "
                "JOIN buildwise_interior.accounts a "
                "ON a.company_id=c.company_id AND CAST(a.role AS BINARY)='admin' "
                "SET i.stock=%s WHERE i.company_id=%s AND i.company_id=%s AND a.account_id=%s "
                "AND i.catalog_item_id=%s AND i.stock=%s",
                (stock_quantity, *scope, row[4]),
            )
            if cursor.rowcount != 1:
                raise StockConflict
        connection.commit()
        return _stock_item((*row[:4], stock_quantity))
