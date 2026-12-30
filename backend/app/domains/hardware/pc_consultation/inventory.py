"""Read and update the existing shop's catalog quantities."""

from contextlib import closing

from app.db.connection import get_connection
from app.db.reference_quotes import ReferenceQuoteConflict
from app.db.sale_pause import paused_with_cursor
from app.domains.hardware.pc_consultation.parts_db import SHOP_COMPANY_ID, SHOP_SOURCE

_SCOPE = """
    FROM parts p
    JOIN companies c ON c.company_id=%s AND c.company_id=%s AND CAST(c.domain_id AS BINARY)='hardware'
    JOIN accounts a ON a.company_id=c.company_id AND a.account_id=%s AND CAST(a.role AS BINARY)='admin'
    WHERE p.specs->>'$._provenance.source'=%s
"""


class StockConflict(Exception):
    """The quantity changed after the administrator read it."""


def deduct_purchase_stock(cursor, company_id: int, items):
    """Use the receipt transaction and lock overlapping baskets in the same order."""
    # 어드민이 판매를 멈춘 부품은 재고가 남아 있어도 팔지 않는다 (2026-12-30)
    paused = paused_with_cursor(cursor)
    for item in sorted(items, key=lambda line: line.part_id):
        if item.part_id in paused:
            raise ReferenceQuoteConflict(
                f"{item.part_name_snapshot}은(는) 현재 판매하지 않습니다. 부품을 다시 선택해 주세요."
            )
        if item.quantity < 1:
            raise ReferenceQuoteConflict("구매 수량을 확인해 주세요.")
        # Only bundled and reused CPU coolers have a zero price in a server quote.
        if item.category == "cooler" and item.unit_price == 0:
            continue
        cursor.execute(
            "UPDATE parts p JOIN (SELECT %s AS company_id, %s AS source) shop"
            " ON p.specs->>'$._provenance.source'=shop.source"
            " SET p.stock_quantity=p.stock_quantity-%s"
            " WHERE shop.company_id=%s AND p.part_id=%s"
            " AND p.specs->>'$._provenance.source_key'=%s AND p.current_price=%s"
            " AND p.stock_quantity>=%s",
            (
                SHOP_COMPANY_ID,
                SHOP_SOURCE,
                item.quantity,
                company_id,
                item.part_id,
                item.source_key,
                item.unit_price,
                item.quantity,
            ),
        )
        if cursor.rowcount != 1:
            raise ReferenceQuoteConflict(
                f"{item.part_name_snapshot}의 재고가 부족하거나 가격이 변경됐습니다. "
                "부품을 다시 선택해 주세요."
            )


def _stock_part(row):
    part_id, name, stock_quantity = row
    return {"part_id": str(part_id), "name": name, "stock_quantity": stock_quantity}


def list_stock(company_id: int, account_id: int, *, query: str, after: int, limit: int):
    scope = (company_id, SHOP_COMPANY_ID, account_id, SHOP_SOURCE)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.part_id,p.name,p.stock_quantity "
            + _SCOPE
            + " AND p.part_id>%s AND (LOCATE(%s,p.name)>0 OR LOCATE(%s,p.brand)>0) "
            "ORDER BY p.part_id LIMIT %s",
            (*scope, after, query, query, limit + 1),
        )
        rows = cursor.fetchall()
    return {
        "items": [_stock_part(row) for row in rows[:limit]],
        "next_after": str(rows[limit - 1][0]) if len(rows) > limit else None,
    }


def set_stock(
    company_id: int,
    account_id: int,
    part_id: int,
    *,
    stock_quantity: int,
    expected_stock_quantity: int | None,
):
    """Save an absolute quantity when the caller still has access and has seen the current value."""
    scope = (company_id, SHOP_COMPANY_ID, account_id, SHOP_SOURCE, part_id)
    with closing(get_connection()) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.part_id,p.name,p.stock_quantity " + _SCOPE + " AND p.part_id=%s FOR UPDATE",
            scope,
        )
        row = cursor.fetchone()
        if row is None:
            return None
        if row[2] != expected_stock_quantity:
            raise StockConflict
        if row[2] != stock_quantity:
            cursor.execute(
                "UPDATE parts p "
                "JOIN companies c ON c.company_id=%s AND c.company_id=%s "
                "AND CAST(c.domain_id AS BINARY)='hardware' "
                "JOIN accounts a ON a.company_id=c.company_id AND a.account_id=%s "
                "AND CAST(a.role AS BINARY)='admin' "
                "SET p.stock_quantity=%s WHERE p.specs->>'$._provenance.source'=%s AND p.part_id=%s",
                (company_id, SHOP_COMPANY_ID, account_id, stock_quantity, SHOP_SOURCE, part_id),
            )
            if cursor.rowcount != 1:
                return None
        connection.commit()
        return _stock_part((row[0], row[1], stock_quantity))
