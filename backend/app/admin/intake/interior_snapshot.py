"""buildwise_interior의 회사별 자료를 가구 전용 로컬 DB로 읽는다."""

from app.admin import store
from app.admin.intake import pc_snapshot
from app.db.connection import get_connection


def sync(connection, company_id, plain):
    counts = pc_snapshot.sync(connection, company_id, plain, storefront="interior")
    source = get_connection()
    try:
        cursor = source.cursor(dictionary=True)
        cursor.execute(
            "SELECT catalog_item_id,sku,category,name,color,price,stock,image_url,specs FROM buildwise_interior.catalog_items WHERE company_id=%s",
            (company_id,),
        )
        items = cursor.fetchall()
        cursor.execute(
            "SELECT p.request_id,p.quote_id,p.status,p.requested_at,q.currency,q.total_amount FROM buildwise_interior.purchase_requests p JOIN buildwise_interior.reference_quotes q ON q.company_id=p.company_id AND q.quote_id=p.quote_id WHERE p.company_id=%s",
            (company_id,),
        )
        purchases = cursor.fetchall()
    finally:
        source.close()
    if not store.is_mysql_backend(connection):
        connection.execute(
            "CREATE TABLE IF NOT EXISTS admin_interior_records(kind TEXT NOT NULL, source_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(kind,source_id))"
        )
    with store.transaction(connection):
        for kind, rows, key in (
            ("catalog", items, "catalog_item_id"),
            ("purchases", purchases, "request_id"),
        ):
            for row in rows:
                payload = store.dumps({k: plain(v) for k, v in row.items()})
                if store.is_mysql_backend(connection):
                    connection.execute(
                        """INSERT INTO admin_interior_records
                           (company_id,storefront,kind,source_id,payload) VALUES(?,?,?,?,?)
                           ON CONFLICT(company_id,kind,source_id) DO UPDATE SET payload=excluded.payload""",
                        (company_id, "interior", kind, str(row[key]), payload),
                    )
                else:
                    connection.execute(
                        "INSERT INTO admin_interior_records VALUES(?,?,?) ON CONFLICT(kind,source_id) DO UPDATE SET payload=excluded.payload",
                        (kind, str(row[key]), payload),
                    )
    return {**counts, "catalog_items": len(items), "purchase_requests": len(purchases)}
