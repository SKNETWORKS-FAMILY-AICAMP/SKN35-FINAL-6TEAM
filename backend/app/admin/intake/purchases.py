"""고객이 확정한 구매(영수증)를 어드민 쪽으로 가져온다 (2026-12-23).

팀 고객 도메인은 구매를 확정하면 다음을 남긴다.
  reference_quotes      status='CONFIRMED', consent_snapshot(영수증 전체)
  reference_quote_items 품목(상품 식별값 source_ref · 이름 · 수량 · 단가)
  consultation_sessions status='quote_confirmed'

어드민은 이 영수증을 견적 사본(quotes·quote_items)으로 담아 화면에 쓴다.
- 팀 DB 에는 SELECT 만 한다. 고객 자료를 고치지 않는다.
- 영수증 번호는 UUID 라 어드민의 숫자 번호와 짝을 지어 둔다(admin_team_quote_map).
- 어드민 DB 가 MySQL 이면 사본을 만들지 않는다. 어드민 VIEW 가 팀 표를 바로 읽으므로 번호만 지어 준다.
"""

from app.admin import store
from app.db.connection import get_connection

SCHEMA = {"pc": "dev_database", "interior": "buildwise_interior"}
CONFIRMED = "r.status='CONFIRMED' AND r.consent_snapshot IS NOT NULL"


def read(domain, company_id):
    """팀 DB 의 확정 구매·품목과, 상품 식별값 → 상품 번호 대응표를 읽는다."""
    schema = SCHEMA[domain]
    with get_connection() as source:
        cursor = source.cursor(dictionary=True)
        cursor.execute(
            f"""SELECT r.quote_id, r.session_id, s.customer_id, r.currency, r.total_amount,
                       r.created_at,
                       r.consent_snapshot->>'$.survey.mode' AS mode,
                       CAST(r.consent_snapshot->'$.survey' AS CHAR) AS survey
                FROM {schema}.reference_quotes r
                JOIN {schema}.consultation_sessions s
                  ON s.company_id=r.company_id AND s.session_id=r.session_id
                WHERE r.company_id=%s AND {CONFIRMED}
                ORDER BY r.created_at, r.quote_id""",
            (company_id,),
        )
        quotes = cursor.fetchall()
        cursor.execute(
            f"""SELECT i.quote_item_id, i.quote_id, i.source_ref, i.name_snapshot,
                       i.quantity, i.unit_price
                FROM {schema}.reference_quote_items i
                JOIN {schema}.reference_quotes r
                  ON r.company_id=i.company_id AND r.quote_id=i.quote_id
                WHERE i.company_id=%s AND {CONFIRMED}
                ORDER BY i.quote_item_id""",
            (company_id,),
        )
        items = cursor.fetchall()
        if domain == "interior":
            cursor.execute(
                "SELECT sku AS source_ref, catalog_item_id AS part_id"
                " FROM buildwise_interior.catalog_items WHERE company_id=%s",
                (company_id,),
            )
        else:
            cursor.execute(
                "SELECT p.specs->>'$._provenance.source_key' AS source_ref, p.part_id"
                " FROM dev_database.parts p"
                " WHERE p.specs->>'$._provenance.source_key' IS NOT NULL"
            )
        parts = {row["source_ref"]: row["part_id"] for row in cursor.fetchall()}
    return quotes, items, parts


def sync(connection, domain, company_id, plain):
    """읽어 온 구매를 어드민 쪽에 반영하고 건수를 돌려준다."""
    quotes, items, parts = read(domain, company_id)
    mysql = store.is_mysql_backend(connection)
    if not mysql:
        connection.execute("""CREATE TABLE IF NOT EXISTS admin_team_quote_map (
            company_id INTEGER NOT NULL, quote_id TEXT NOT NULL,
            quote_no INTEGER NOT NULL UNIQUE,
            PRIMARY KEY(company_id, quote_id))""")
    numbers = {}
    with store.transaction(connection):
        for quote in quotes:
            numbers[quote["quote_id"]] = _number(connection, company_id, quote["quote_id"], mysql)
        if not mysql:
            _write_mirror(connection, domain, company_id, quotes, items, parts, numbers, plain)
    return {"purchases": len(quotes), "purchase_items": len(items)}


def _number(connection, company_id, quote_id, mysql, attempts=5):
    """영수증 UUID 에 숫자 번호를 준다. 번호가 겹치지 않게 (회사, 번호) 고유 키로 지킨다."""
    lock = " FOR UPDATE" if mysql else ""
    for _ in range(attempts):
        found = connection.execute(
            "SELECT quote_no FROM admin_team_quote_map WHERE company_id=? AND quote_id=?" + lock,
            (company_id, quote_id),
        ).fetchone()
        if found:
            return found[0]
        candidate = connection.execute(
            "SELECT COALESCE(MAX(quote_no),0)+1 FROM admin_team_quote_map WHERE company_id=?"
            + lock,
            (company_id,),
        ).fetchone()[0]
        try:
            connection.execute(
                "INSERT INTO admin_team_quote_map (company_id,quote_id,quote_no) VALUES(?,?,?)",
                (company_id, quote_id, candidate),
            )
            return candidate
        except Exception as error:  # 다른 프로세스가 같은 영수증이나 번호를 먼저 넣었다
            if not _conflict(error):
                raise
    raise RuntimeError("구매 번호를 정하지 못했습니다. 잠시 뒤 다시 시도해 주세요.")


def _conflict(error):
    from sqlite3 import IntegrityError as SqliteIntegrityError

    from mysql.connector.errors import IntegrityError

    return isinstance(error, IntegrityError | SqliteIntegrityError)


def _write_mirror(connection, domain, company_id, quotes, items, parts, numbers, plain):
    """로컬 사본(quotes·quote_items)에 담는다. 상담이 아직 없으면 그 구매는 건너뛴다."""
    written = set()
    for quote in quotes:
        owner = connection.execute(
            """SELECT c.user_id FROM consultations c
               JOIN admin_team_session_map m ON m.consultation_id=c.consultation_id
               WHERE m.company_id=? AND m.session_id=?""",
            (company_id, quote["session_id"]),
        ).fetchone()
        if owner is None:
            continue
        kind = "FURNITURE" if domain == "interior" else _pc_kind(quote["mode"])
        written.add(numbers[quote["quote_id"]])
        connection.execute(
            """INSERT INTO quotes (quote_id,user_id,consultation_type,payment_reference,paid_at,
                                   currency,total_amount,performance_goal_snapshot,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(quote_id) DO UPDATE SET user_id=excluded.user_id,
                 consultation_type=excluded.consultation_type,
                 total_amount=excluded.total_amount,
                 performance_goal_snapshot=excluded.performance_goal_snapshot""",
            (
                numbers[quote["quote_id"]],
                owner[0],
                kind,
                quote["quote_id"],
                plain(quote["created_at"]),
                quote["currency"],
                float(plain(quote["total_amount"]) or 0),
                plain(quote["survey"]) or "{}",
                plain(quote["created_at"]),
            ),
        )
    for item in items:
        number = numbers.get(item["quote_id"])
        if number not in written:
            continue  # 상담이 없어 건너뛴 구매의 품목
        connection.execute(
            """INSERT INTO quote_items (quote_item_id,quote_id,part_id,part_name_snapshot,quantity,
                                        unit_price,configuration,selection_basis)
               VALUES(?,?,?,?,?,?,'{}','{}')
               ON CONFLICT(quote_item_id) DO UPDATE SET part_id=excluded.part_id,
                 part_name_snapshot=excluded.part_name_snapshot, quantity=excluded.quantity,
                 unit_price=excluded.unit_price""",
            (
                item["quote_item_id"],
                number,
                parts.get(item["source_ref"]),
                item["name_snapshot"],
                int(item["quantity"]),
                float(plain(item["unit_price"]) or 0),
            ),
        )


def _pc_kind(mode):
    return "NEW_BUILD" if mode == "new" else "UPGRADE"
