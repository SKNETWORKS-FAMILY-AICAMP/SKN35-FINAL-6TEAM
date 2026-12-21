"""Read-only QA account purchase evidence and scoped stock aggregates."""
import json
import os
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["BUILDWISE_QA_PROJECT_ROOT"]).resolve() / "backend"))
from app.db.connection import get_connection
from app.domains.hardware.pc_consultation.parts_db import SHOP_SOURCE

result = {"accounts": [], "stock": {}}
with closing(get_connection()) as conn, conn.cursor() as cur:
    conn.start_transaction(readonly=True)
    for schema, company, start in (("dev_database", 1, 5), ("buildwise_interior", 2026113001, 305)):
        prefix = "PCcounselTest" if start == 5 else "FurnitureCounselTest"
        lookup = {prefix + kind + str(i): start + k * 100 + i - 1 for k, kind in enumerate(("Non", "Slang", "Sys")) for i in range(1,101)}
        marks = ",".join(["%s"] * len(lookup))
        cur.execute(
            f"SELECT a.login_id,COUNT(DISTINCT q.quote_id),MAX(q.quote_id), "
            "COUNT(DISTINCT CASE WHEN JSON_EXTRACT(s.requirements, '$.survey') IS NOT NULL THEN s.session_id END), "
            "COUNT(DISTINCT CASE WHEN JSON_EXTRACT(s.requirements, '$.approved_quote.room_mm') IS NOT NULL THEN s.session_id END) "
            f"FROM {schema}.accounts a LEFT JOIN {schema}.consultation_sessions s "
            "ON s.company_id=a.company_id AND s.customer_id=a.account_id "
            f"LEFT JOIN {schema}.reference_quotes q "
            "ON q.company_id=s.company_id AND q.session_id=s.session_id AND q.consent_snapshot IS NOT NULL "
            f"WHERE a.company_id=%s AND a.login_id IN ({marks}) GROUP BY a.login_id",
            (company, *lookup),
        )
        for login, count, quote_id, surveys, room_quotes in cur.fetchall():
            result["accounts"].append({"row": lookup[login], "purchaseCount": count, "quoteId": str(quote_id) if quote_id else None, "surveySessions": surveys, "roomQuoteSessions": room_quotes})
    cur.execute(
        "SELECT category, COUNT(*), SUM(stock_quantity), MAX(stock_quantity) FROM dev_database.parts "
        "WHERE specs->>'$._provenance.source'=%s AND stock_quantity>0 GROUP BY category",
        (SHOP_SOURCE,),
    )
    result["stock"]["pc"] = [{"category": c, "products": n, "quantity": int(q), "maxPerItem": int(m)} for c,n,q,m in cur.fetchall()]
    cur.execute(
        "SELECT COUNT(*),SUM(stock),MAX(stock) FROM buildwise_interior.catalog_items WHERE company_id=%s AND stock>0",
        (2026113001,),
    )
    n,q,m = cur.fetchone()
    result["stock"]["interior"] = {"products": n, "quantity": int(q or 0), "maxPerItem": int(m or 0)}
    conn.rollback()
print(json.dumps(result, ensure_ascii=False))
