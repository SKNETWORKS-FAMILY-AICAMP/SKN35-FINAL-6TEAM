"""어드민 메뉴별 조회·처리 (설계 4-4 메뉴별 데이터 출처, 5-4 권한표).

"추가만" 방식(2026-11-24):
- 팀 테이블(users·consultations·messages·quotes·quote_items·parts)은 칼럼 그대로 읽기만 한다.
- 어드민 정보는 admin_ 테이블에서 읽고 쓰고, 연결된 상담 이슈에는 처리 상태만 반영한다.
- 팀 모드 결제는 현재 판매점의 기업과 고객을 기준으로 원본에서 읽는다.
화면 호환을 위해 내보내는 이름은 예전과 같게 둔다(직원 번호=user_id, 상담 시작=started_at,
담당 직원=assignee_id, 손님 표시 번호=login_id).
"""

import secrets
from collections import Counter, defaultdict, deque
from contextlib import closing
from datetime import UTC, datetime, timedelta

from app.admin import company_policy_rag, events, store
from app.admin.demand import wanted_categories
from app.admin.departments import TEAM_CODES, TEAM_DESCRIPTIONS
from app.admin.intake import issues
from app.admin.team_tables import CONSULTATION_STATUS_SQL, CUSTOMER_CODE_SQL, CUSTOMER_STATUS_SQL
from app.db.connection import get_pooled_connection


class NotFound(LookupError):
    pass


class Forbidden(PermissionError):
    pass


class Invalid(ValueError):
    pass


KST = timedelta(hours=9)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def kst_day_start(days_ago: int = 0) -> datetime:
    local = datetime.now(UTC) + KST
    start = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return start - KST


def _kst_date(value: str) -> str:
    return (datetime.fromisoformat(value.replace("Z", "+00:00")) + KST).strftime("%Y-%m-%d")


# 상담 + 진행 상태 (팀 consultations ⟕ admin_consultation_status)
_CONSULTS = """consultations c LEFT JOIN admin_consultation_status s ON s.consultation_id = c.consultation_id"""


# ---------- 결제 조회 ----------


# 결제 원본은 어드민 VIEW와 별도 계정으로 읽는다. 목록과 일계는 품목을 조인하지 않는다.
def _payment_rows(db, columns, clause, args=(), *, lines=False):
    legacy_items = """
        LEFT JOIN {prefix}quote_items i ON i.quote_id=q.quote_id
        LEFT JOIN {prefix}parts p ON p.part_id=i.part_id"""
    legacy_columns = (
        ", i.part_name_snapshot AS name, i.quantity, i.unit_price, p.category, q.consultation_type"
    )
    if store.current_mode() != "team":
        fields = columns + legacy_columns if lines else columns
        joins = legacy_items.format(prefix="") if lines else ""
        return store.rows(db.execute(f"SELECT {fields} FROM quotes q {joins} {clause}", args))

    company = store.current_company_id()
    interior = store.current_storefront() == "interior"
    schema = "buildwise_interior" if interior else "dev_database"
    confirmed = "r.status='CONFIRMED' AND r.consent_snapshot IS NOT NULL"
    reference = f"""
        SELECT r.company_id, r.session_id, r.quote_id, s.customer_id AS user_id, r.created_at AS paid_at,
               r.total_amount, r.currency, r.created_at, r.quote_id AS payment_reference,
               r.consent_snapshot
        FROM {schema}.reference_quotes r JOIN {schema}.consultation_sessions s
          ON s.company_id=r.company_id AND s.session_id=r.session_id
        WHERE r.company_id=? AND {confirmed}"""
    fields, joins = columns, ""
    if lines:
        fields += """, q.session_id, i.name_snapshot AS name, i.quantity, i.unit_price, i.source_ref,
                     q.consent_snapshot->'$.items' AS receipt_items,
                     q.consent_snapshot->>'$.survey.mode' AS mode"""
        joins = f"""LEFT JOIN {schema}.reference_quote_items i
                    ON i.company_id=q.company_id AND i.quote_id=q.quote_id"""

    with closing(get_pooled_connection()) as source:
        reader = store._MySQLStoreConnection(source)
        params = (company, *args)
        rows = store.rows(
            reader.execute(f"SELECT {fields} FROM ({reference}) q {joins} {clause}", params)
        )
        if not interior:
            # 같은 고객의 기존 결제 식별값이 영수증 번호와 같을 때만 중복이다.
            # 날짜 필터 밖에 있는 원본도 확인해야 이관일이 달라도 두 번 집계되지 않는다.
            legacy = f"""
                SELECT l.* FROM dev_database.quotes l
                JOIN dev_database.accounts a ON a.account_id=l.user_id
                WHERE a.company_id=? AND NOT EXISTS (
                    SELECT 1 FROM dev_database.reference_quotes r
                    JOIN dev_database.consultation_sessions s
                      ON s.company_id=r.company_id AND s.session_id=r.session_id
                    WHERE r.company_id=a.company_id AND s.customer_id=l.user_id
                      AND r.quote_id=CAST(l.payment_reference AS BINARY) AND {confirmed})"""
            fields = columns + legacy_columns if lines else columns
            joins = legacy_items.format(prefix="dev_database.") if lines else ""
            rows.extend(
                store.rows(
                    reader.execute(f"SELECT {fields} FROM ({legacy}) q {joins} {clause}", params)
                )
            )
    return rows


def daily_payments(db, start: datetime) -> tuple[int, int]:
    """한국시간 하루 동안의 구매 건수와 원화 합계. start는 UTC로 표현한 자정이다."""
    rows = _payment_rows(
        db,
        "COUNT(*) AS orders, COALESCE(SUM(q.total_amount),0) AS revenue",
        "WHERE q.paid_at >= ? AND q.paid_at < ?",
        (_iso(start), _iso(start + timedelta(days=1))),
    )
    return sum(r["orders"] for r in rows), sum(int(r["revenue"]) for r in rows)


def _paid_quotes(db, clause, args):
    """견적마다 총액은 한 번만 세고 품목 분류는 구매 시점 정보를 사용한다."""
    rows = _payment_rows(
        db,
        "q.quote_id, q.user_id, q.payment_reference, q.paid_at, q.currency, q.total_amount, q.created_at",
        clause + " ORDER BY q.paid_at DESC, q.quote_id, i.quote_item_id",
        args,
        lines=True,
    )
    quotes = {}
    categories = {}
    for row in rows:
        key = row["quote_id"]
        if key not in quotes:
            kind = row.get("consultation_type")
            if "receipt_items" in row:
                if store.current_storefront() == "interior":
                    kind = "FURNITURE"
                else:
                    kind = "NEW_BUILD" if row["mode"] == "new" else "UPGRADE"
                categories[key] = {
                    item.get("source_key", item.get("sku")): item.get("category", item.get("role"))
                    for item in store.loads(row["receipt_items"], [])
                }
            quotes[key] = {
                "quote_id": key,
                "user_id": row["user_id"],
                "session_id": row.get("session_id"),
                "consultation_type": kind,
                "payment_reference": row["payment_reference"],
                "paid_at": row["paid_at"],
                "currency": row["currency"],
                "total_amount": round(row["total_amount"]),
                "created_at": row["created_at"],
                "items": [],
            }
        if row["name"] is not None:
            category = row.get("category") or categories.get(key, {}).get(row.get("source_ref"))
            quotes[key]["items"].append(
                {
                    "category": category or "기타",
                    "name": row["name"],
                    "quantity": row["quantity"],
                    "unit_price": round(row["unit_price"]),
                }
            )
    return sorted(quotes.values(), key=lambda q: datetime.fromisoformat(q["paid_at"]), reverse=True)


def payment_page(db, *, search: str, today: bool, offset: int, limit: int) -> dict:
    """기업 관리자의 읽기 전용 결제 내역. 페이지 경계에서 한 영수증의 품목을 나누지 않는다."""
    conditions = []
    args = []
    if today:
        start = kst_day_start()
        conditions.append("q.paid_at >= ? AND q.paid_at < ?")
        args.extend((_iso(start), _iso(start + timedelta(days=1))))
    if search:
        conditions.append(
            """LOCATE(LOWER(?), LOWER(CONCAT('고객 #', q.user_id, ' ',
                CAST(q.quote_id AS CHAR CHARACTER SET utf8mb4), ' ',
                CAST(q.payment_reference AS CHAR CHARACTER SET utf8mb4)))) > 0"""
        )
        args.append(search)
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    # PC 원본과 기존 견적의 순서를 합친 뒤 해당 페이지의 품목만 가져온다.
    headers = _payment_rows(
        db,
        "q.quote_id, q.paid_at",
        f"{where} ORDER BY q.paid_at DESC, q.quote_id DESC LIMIT ?",
        (*args, offset + limit + 1),
    )
    headers.sort(key=lambda row: datetime.fromisoformat(row["paid_at"]), reverse=True)
    ids = [row["quote_id"] for row in headers[offset : offset + limit]]
    if not ids:
        return {"payments": [], "has_more": False}

    # 숫자 견적과 UUID를 한 목록에서 비교할 때 MySQL의 숫자 자동 변환을 막는다.
    marks = ",".join("?" for _ in ids)
    quotes = _paid_quotes(db, f"WHERE CAST(q.quote_id AS CHAR) IN ({marks})", tuple(map(str, ids)))
    by_id = {q["quote_id"]: q for q in quotes}
    return {
        "payments": [by_id[key] for key in ids if key in by_id],
        "has_more": len(headers) > offset + limit,
    }


def top_products(db, start, end, limit):
    quotes = _paid_quotes(db, "WHERE q.paid_at >= ? AND q.paid_at < ?", (_iso(start), _iso(end)))
    sold = Counter()
    for quote in quotes:
        for item in quote["items"]:
            sold[item["name"], item["category"]] += item["quantity"]
    return [
        {"name": name, "category": category, "sold": count}
        for (name, category), count in sorted(sold.items(), key=lambda x: (-x[1], x[0]))[:limit]
    ]


# ---------- 홈 ----------


def dashboard(db, staff: dict) -> dict:
    start = kst_day_start()
    today = _iso(start)
    payments, revenue = daily_payments(db, start)
    one = lambda sql, *args: db.execute(sql, args).fetchone()[0]  # noqa: E731
    cards = {
        "consultations_today": one(
            "SELECT COUNT(*) FROM consultations WHERE created_at >= ?", today
        ),
        "consultations_live": one(
            f"SELECT COUNT(*) FROM {_CONSULTS} WHERE {CONSULTATION_STATUS_SQL} = 'IN_PROGRESS'"
        ),
        "open_tickets": one("SELECT COUNT(*) FROM admin_tickets WHERE status != 'DONE'"),
        "urgent_tickets": one(
            "SELECT COUNT(*) FROM admin_tickets WHERE status != 'DONE' AND priority IN ('HIGH','URGENT')"
        ),
        "sales_today": revenue,
        "orders_today": payments,
        "abuse_open": one(
            "SELECT COUNT(*) FROM admin_abuse_flags WHERE status IN ('OPEN','REQUESTED')"
        ),
        "unassigned": one(
            "SELECT COUNT(*) FROM admin_tickets WHERE status != 'DONE' AND assignee_staff_id IS NULL"
        ),
    }
    handoffs = store.rows(
        db.execute(
            """SELECT h.handoff_id, h.summary, h.customer_request, h.created_by_agent, h.created_at,
                  u.display_name AS customer, t.ticket_id, t.type, t.priority, d.name AS department
           FROM admin_handoffs h JOIN users u ON u.user_id = h.user_id
           LEFT JOIN admin_tickets t ON t.handoff_id = h.handoff_id
           LEFT JOIN admin_departments d ON d.code = t.department_code
           ORDER BY h.handoff_id DESC LIMIT 5"""
        )
    )
    top = top_products(db, start - timedelta(days=29), start + timedelta(days=1), 5)
    # '사람의 판단이 필요한 순간' (목업 홈과 같은 자리): 담당자 없는 이슈 · 긴급·높음 · 욕설 검토 대기
    todo = store.rows(
        db.execute(
            """SELECT 'ticket' AS kind, t.ticket_id AS ref_id, t.type, t.priority, t.status, t.title,
                  u.display_name AS customer, d.name AS department, t.assignee_staff_id AS assignee_id, t.created_at
           FROM admin_tickets t LEFT JOIN users u ON u.user_id = t.user_id
           LEFT JOIN admin_departments d ON d.code = t.department_code
           WHERE t.status != 'DONE' AND (t.assignee_staff_id IS NULL OR t.priority IN ('HIGH','URGENT'))
           ORDER BY CASE t.priority WHEN 'URGENT' THEN 0 WHEN 'HIGH' THEN 1 ELSE 2 END, t.created_at DESC LIMIT 6"""
        )
    )
    todo += store.rows(
        db.execute(
            """SELECT 'abuse' AS kind, a.flag_id AS ref_id, NULL AS type, 'HIGH' AS priority, a.status, a.matched_text AS title,
                  u.display_name AS customer, NULL AS department, NULL AS assignee_id, a.created_at, a.user_id
           FROM admin_abuse_flags a JOIN users u ON u.user_id = a.user_id
           WHERE a.status IN ('OPEN','REQUESTED') ORDER BY a.created_at DESC LIMIT 3"""
        )
    )
    return {
        "cards": cards,
        "todo": todo,
        "handoffs": handoffs,
        "top_parts": top,
        "events": events.recent(db, 20),
        "last_seq": events.last_seq(db),
    }


def search(db, staff: dict, q: str) -> dict:
    """상단 검색(Ctrl K): 손님 이름·번호, 이슈 제목·번호."""
    like = f"%{q}%"
    number = q.lstrip("#").replace("고객", "").strip()
    customer_sql = f"""SELECT u.user_id, u.display_name, {CUSTOMER_CODE_SQL} AS login_id, {CUSTOMER_STATUS_SQL} AS status
                       FROM users u WHERE u.display_name LIKE ?"""
    customer_args: list = [like]
    if number.isdigit():
        customer_sql += " OR u.user_id = ?"
        customer_args.append(int(number))
    found_customers = store.rows(
        db.execute(customer_sql + " ORDER BY u.user_id DESC LIMIT 6", customer_args)
    )
    ticket_sql = """SELECT t.ticket_id, t.title, t.type, t.status, t.priority, u.display_name AS customer
                    FROM admin_tickets t LEFT JOIN users u ON u.user_id = t.user_id
                    WHERE (t.title LIKE ? OR u.display_name LIKE ?"""
    args: list = [like, like]
    if number.isdigit():
        ticket_sql += " OR t.ticket_id = ?"
        args.append(int(number))
    found_tickets = store.rows(db.execute(ticket_sql + ") ORDER BY t.ticket_id DESC LIMIT 8", args))
    return {"customers": found_customers, "tickets": found_tickets}


# ---------- 고객 정보 ----------


def customers(db, staff: dict, q: str = "", status: str = "") -> list[dict]:
    sql = f"""
        SELECT * FROM (
          SELECT u.user_id, u.display_name, {CUSTOMER_CODE_SQL} AS login_id, {CUSTOMER_STATUS_SQL} AS status, u.created_at,
                 (SELECT COUNT(*) FROM consultations c WHERE c.user_id = u.user_id) AS consultations,
                 0 AS quotes, 0 AS spent,
                 (SELECT COUNT(*) FROM admin_abuse_flags a WHERE a.user_id = u.user_id AND a.status != 'DISMISSED') AS flags,
                 (SELECT MAX(created_at) FROM consultations c WHERE c.user_id = u.user_id) AS last_seen
          FROM users u
        ) x WHERE 1 = 1
    """
    args: list = []
    if q:
        sql += " AND (x.display_name LIKE ? OR x.login_id LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if status in {"ACTIVE", "BLOCKED"}:
        sql += " AND x.status = ?"
        args.append(status)
    sql += " ORDER BY x.last_seen DESC, x.user_id"
    rows = store.rows(db.execute(sql, args))
    by_user = {row["user_id"]: row for row in rows}
    if by_user:
        for payment in _payment_rows(
            db,
            "q.user_id, COUNT(*) AS orders, SUM(q.total_amount) AS revenue",
            "GROUP BY q.user_id",
        ):
            if customer := by_user.get(payment["user_id"]):
                customer["quotes"] += payment["orders"]
                customer["spent"] += round(payment["revenue"])
    return rows


def _customer_row(db, staff: dict, user_id: int) -> dict:
    found = store.row(
        db.execute(
            f"""SELECT u.user_id, u.display_name, {CUSTOMER_CODE_SQL} AS login_id, {CUSTOMER_STATUS_SQL} AS status, u.created_at
            FROM users u WHERE u.user_id = ?""",
            (user_id,),
        )
    )
    if found is None:
        raise NotFound("고객을 찾을 수 없습니다.")
    return found


def customer_detail(db, staff: dict, user_id: int) -> dict:
    customer = _customer_row(db, staff, user_id)
    consultations = store.rows(
        db.execute(
            f"""SELECT c.consultation_id, c.purpose, c.requirements, {CONSULTATION_STATUS_SQL} AS status,
                   c.created_at AS started_at, s.ended_at,
                   h.summary, h.customer_request, t.ticket_id, t.status AS ticket_status
            FROM {_CONSULTS} LEFT JOIN admin_handoffs h ON h.consultation_id = c.consultation_id
            LEFT JOIN admin_tickets t ON t.handoff_id = h.handoff_id
            WHERE c.user_id = ? ORDER BY c.created_at DESC""",
            (user_id,),
        )
    )
    for item in consultations:
        item["requirements"] = store.loads(item["requirements"], {})
    quotes = _paid_quotes(db, "WHERE q.user_id = ?", (user_id,))
    for quote in quotes:
        del quote["user_id"]
        del quote["session_id"]
    flags = store.rows(
        db.execute(
            "SELECT flag_id, kind, matched_text, score, status, created_at FROM admin_abuse_flags WHERE user_id = ? ORDER BY flag_id DESC",
            (user_id,),
        )
    )
    blocks = store.rows(
        db.execute(
            """SELECT b.*, s.display_name AS blocked_by_name, s2.display_name AS unblocked_by_name FROM admin_user_blocks b
           JOIN admin_staff s ON s.staff_id = b.blocked_by LEFT JOIN admin_staff s2 ON s2.staff_id = b.unblocked_by
           WHERE b.user_id = ? ORDER BY b.block_id DESC""",
            (user_id,),
        )
    )
    return {
        "customer": customer,
        "consultations": consultations,
        "quotes": quotes,
        "flags": flags,
        "blocks": blocks,
    }


def consultation_messages(db, staff: dict, consultation_id: int) -> list[dict]:
    if not db.execute(
        "SELECT 1 FROM consultations WHERE consultation_id = ?", (consultation_id,)
    ).fetchone():
        raise NotFound("상담을 찾을 수 없습니다.")
    msgs = store.rows(
        db.execute(
            """SELECT m.message_id, m.role, m.content, m.created_at, a.matched_text, a.status AS flag_status
           FROM messages m LEFT JOIN admin_abuse_flags a ON a.message_id = m.message_id
           WHERE m.consultation_id = ? AND m.role IN ('user', 'assistant') ORDER BY m.message_id""",
            (consultation_id,),
        )
    )
    for m in msgs:  # 욕설 문장은 화면에 가림 처리본만 보낸다
        if m["matched_text"]:
            m["content"] = m["matched_text"]
    return msgs


# ---------- 악성 사용자 ----------


def abuse_overview(db, staff: dict) -> dict:
    flags = store.rows(
        db.execute(
            f"""SELECT a.flag_id, a.user_id, u.display_name AS customer, {CUSTOMER_STATUS_SQL} AS customer_status, a.kind,
                   a.matched_text, a.score, a.status, a.created_at, r.display_name AS requested_by_name
            FROM admin_abuse_flags a JOIN users u ON u.user_id = a.user_id
            LEFT JOIN admin_staff r ON r.staff_id = a.requested_by
            ORDER BY CASE a.status WHEN 'REQUESTED' THEN 0 WHEN 'OPEN' THEN 1 ELSE 2 END, a.flag_id DESC"""
        )
    )
    blocked = store.rows(
        db.execute(
            """SELECT b.block_id, b.user_id, u.display_name AS customer, b.reason, b.blocked_at, s.display_name AS blocked_by_name
           FROM admin_user_blocks b JOIN users u ON u.user_id = b.user_id JOIN admin_staff s ON s.staff_id = b.blocked_by
           WHERE b.unblocked_at IS NULL ORDER BY b.block_id DESC"""
        )
    )
    return {"flags": flags, "blocked": blocked}


def block_customer(db, staff: dict, user_id: int, reason: str) -> dict:
    if staff["role"] != "ADMIN":
        raise Forbidden("차단은 관리자만 할 수 있습니다. 상담원은 차단 요청을 보내 주세요.")
    customer = _customer_row(db, staff, user_id)
    if customer["status"] == "BLOCKED":
        raise Invalid("이미 차단된 고객입니다.")
    if not reason.strip():
        raise Invalid("차단 사유를 입력해 주세요.")
    with store.transaction(db):
        db.execute(
            "INSERT INTO admin_user_blocks (user_id, reason, blocked_by, blocked_at) VALUES (?, ?, ?, ?)",
            (user_id, reason.strip()[:300], staff["user_id"], store.now()),
        )
        db.execute(
            "UPDATE admin_abuse_flags SET status = 'BLOCKED', reviewed_by = ? WHERE user_id = ? AND status IN ('OPEN','REQUESTED')",
            (staff["user_id"], user_id),
        )
        events.append(
            db,
            "customer.blocked",
            f"{customer['display_name']} 차단 — {reason.strip()[:40]}",
            actor=staff["display_name"],
            department="CLAIM",
            ref_kind="user",
            ref_id=user_id,
        )
    return customer_detail(db, staff, user_id)


def unblock_customer(db, staff: dict, user_id: int) -> dict:
    if staff["role"] != "ADMIN":
        raise Forbidden("차단 해제는 관리자만 할 수 있습니다.")
    customer = _customer_row(db, staff, user_id)
    if customer["status"] != "BLOCKED":
        raise Invalid("차단된 고객이 아닙니다.")
    with store.transaction(db):
        db.execute(
            "UPDATE admin_user_blocks SET unblocked_by = ?, unblocked_at = ? WHERE user_id = ? AND unblocked_at IS NULL",
            (staff["user_id"], store.now(), user_id),
        )
        events.append(
            db,
            "customer.unblocked",
            f"{customer['display_name']} 차단 해제",
            actor=staff["display_name"],
            department="CLAIM",
            ref_kind="user",
            ref_id=user_id,
        )
    return customer_detail(db, staff, user_id)


def request_block(db, staff: dict, user_id: int, reason: str) -> dict:
    customer = _customer_row(db, staff, user_id)
    with store.transaction(db):
        updated = db.execute(
            "UPDATE admin_abuse_flags SET status = 'REQUESTED', requested_by = ? WHERE user_id = ? AND status = 'OPEN'",
            (staff["user_id"], user_id),
        ).rowcount
        if not updated:
            db.execute(
                """INSERT INTO admin_abuse_flags (user_id, kind, matched_text, status, requested_by, created_at)
                   VALUES (?, 'MANUAL', ?, 'REQUESTED', ?, ?)""",
                (
                    user_id,
                    (reason.strip() or "상담원 차단 요청")[:300],
                    staff["user_id"],
                    store.now(),
                ),
            )
        events.append(
            db,
            "abuse.flagged",
            f"{staff['display_name']} → {customer['display_name']} 차단 요청",
            actor=staff["display_name"],
            department="CLAIM",
            ref_kind="user",
            ref_id=user_id,
        )
    return abuse_overview(db, staff)


def dismiss_flag(db, staff: dict, flag_id: int) -> dict:
    if staff["role"] != "ADMIN":
        raise Forbidden("감지 해제는 관리자만 할 수 있습니다.")
    if not db.execute("SELECT 1 FROM admin_abuse_flags WHERE flag_id = ?", (flag_id,)).fetchone():
        raise NotFound("감지 기록을 찾을 수 없습니다.")
    db.execute(
        "UPDATE admin_abuse_flags SET status = 'DISMISSED', reviewed_by = ? WHERE flag_id = ?",
        (staff["user_id"], flag_id),
    )
    return abuse_overview(db, staff)


# ---------- 판매 통계 ----------

PERIODS = {"day": (14, "일"), "week": (12, "주"), "month": (6, "월")}


def _bucket(date_text: str, period: str) -> str:
    day = datetime.strptime(date_text, "%Y-%m-%d")
    if period == "week":
        start = day - timedelta(days=day.weekday())
        return start.strftime("%m/%d주")
    if period == "month":
        return day.strftime("%Y-%m")
    return day.strftime("%m/%d")


def _sales_window(period, today):
    """현재 주·월도 한 칸으로 세고 한국 시각의 달력 경계에서 시작한다."""
    count = PERIODS[period][0]
    local = today + KST
    if period == "month":
        year, month = divmod(local.year * 12 + local.month - count, 12)
        local = local.replace(year=year, month=month + 1, day=1)
    elif period == "week":
        local -= timedelta(weeks=count - 1, days=local.weekday())
    else:
        local -= timedelta(days=count - 1)
    return local - KST, today + timedelta(days=1)


def _converted_count(consults, quotes):
    # 영수증은 상담에 직접 연결한다. 상담 번호가 없는 기존 결제만 24시간 내 1:1로 센다.
    paid_sessions = set()
    legacy = defaultdict(deque)
    for quote in reversed(quotes):
        if quote["session_id"]:
            paid_sessions.add((quote["user_id"], quote["session_id"]))
        else:
            legacy[quote["user_id"]].append(datetime.fromisoformat(quote["paid_at"]))
    converted = 0
    for consult in consults:
        if (consult["user_id"], consult["session_id"]) in paid_sessions:
            converted += 1
            continue
        start = datetime.fromisoformat(consult["created_at"])
        payments = legacy[consult["user_id"]]
        while payments and payments[0] < start:
            payments.popleft()
        if payments and payments[0] <= start + timedelta(days=1):
            payments.popleft()
            converted += 1
    return converted


def sales_stats(db, staff: dict, period: str = "day") -> dict:
    if period not in PERIODS:
        raise Invalid("기간은 day, week, month 중 하나입니다.")
    since, until = _sales_window(period, kst_day_start())
    bounds = (_iso(since), _iso(until))
    quotes = _paid_quotes(db, "WHERE q.paid_at >= ? AND q.paid_at < ?", bounds)
    items = [item for quote in quotes for item in quote["items"]]
    session_id, join, args = "NULL", "", bounds
    if store.current_mode() == "team":
        session_id = "m.session_id"
        join = """LEFT JOIN admin_team_session_map m
                  ON m.company_id=? AND m.consultation_id=c.consultation_id"""
        args = (store.current_company_id(), *bounds)
    consults = store.rows(
        db.execute(
            f"""SELECT {session_id} AS session_id, c.consultation_id, c.user_id, c.purpose,
                       c.requirements, c.created_at
                FROM consultations c {join}
                WHERE c.created_at >= ? AND c.created_at < ? ORDER BY c.created_at""",
            args,
        )
    )
    labels = []
    for offset in range((until - since).days):
        label = _bucket(_kst_date(_iso(since + timedelta(days=offset))), period)
        if label not in labels:
            labels.append(label)
    revenue = defaultdict(int)
    orders = defaultdict(int)
    for quote in quotes:
        key = _bucket(_kst_date(quote["paid_at"]), period)
        revenue[key] += quote["total_amount"]
        orders[key] += 1
    trend = [
        {"label": label, "revenue": revenue[label], "orders": orders[label]} for label in labels
    ]
    # TOP10 · 분야 비중
    by_part: dict[tuple, dict] = {}
    by_category = Counter()
    for item in items:
        key = (item["name"], item["category"])
        slot = by_part.setdefault(
            key, {"name": item["name"], "category": item["category"], "sold": 0, "revenue": 0}
        )
        slot["sold"] += item["quantity"]
        slot["revenue"] += item["quantity"] * item["unit_price"]
        by_category[item["category"]] += item["quantity"] * item["unit_price"]
    top10 = sorted(by_part.values(), key=lambda x: (-x["sold"], -x["revenue"], x["name"]))[:10]
    total_cat = sum(by_category.values()) or 1
    share = [
        {"category": c, "revenue": v, "ratio": round(v / total_cat, 4)}
        for c, v in by_category.most_common()
    ]
    # 수요(상담에서 원한 분야) vs 판매(실제 팔린 분야) — 고객이 한 말과 보유 부품 설문으로 센다(#180)
    said = defaultdict(list)
    for row in db.execute(
        """SELECT m.consultation_id, m.content FROM messages m
           JOIN consultations c ON c.consultation_id = m.consultation_id
           WHERE m.role = 'user' AND c.created_at >= ? AND c.created_at < ?""",
        bounds,
    ).fetchall():
        said[row["consultation_id"]].append(row["content"])
    demand = Counter()
    for consult in consults:
        demand.update(
            wanted_categories(
                store.current_storefront(),
                store.loads(consult["requirements"], {}),
                said[consult["consultation_id"]],
            )
        )
    sold_count = Counter()
    for item in items:
        sold_count[item["category"]] += item["quantity"]
    categories = sorted(set(demand) | set(sold_count), key=lambda c: -(demand[c] + sold_count[c]))
    demand_vs_sales = [
        {"category": c, "demand": demand[c], "sold": sold_count[c]} for c in categories
    ]
    converted = _converted_count(consults, quotes)
    total_revenue = sum(q["total_amount"] for q in quotes)
    purposes = Counter(c["purpose"] for c in consults)
    return {
        "period": period,
        "unit": PERIODS[period][1],
        "summary": {
            "revenue": total_revenue,
            "orders": len(quotes),
            "average_order": round(total_revenue / len(quotes)) if quotes else 0,
            "consultations": len(consults),
            "conversion": round(converted / len(consults), 4) if consults else 0,
        },
        "trend": trend,
        "top10": top10,
        "category_share": share,
        "demand_vs_sales": demand_vs_sales,
        "purposes": [{"purpose": p, "count": n} for p, n in purposes.most_common()],
    }


# ---------- 상담·이슈 (칸반) ----------

_TICKET_SELECT = f"""
    SELECT t.ticket_id, t.type, t.status, t.priority, t.title, t.suggestion, t.evidence, t.classified_by,
           t.created_at, t.closed_at, t.assignee_staff_id AS assignee_id, a.display_name AS assignee_name,
           t.department_code, d.name AS department_name,
           t.user_id, u.display_name AS customer, {CUSTOMER_STATUS_SQL} AS customer_status, t.handoff_id
    FROM admin_tickets t
    LEFT JOIN admin_staff a ON a.staff_id = t.assignee_staff_id
    LEFT JOIN admin_departments d ON d.code = t.department_code
    LEFT JOIN users u ON u.user_id = t.user_id
"""


def tickets(
    db, staff: dict, status: str = "", department: str = "", mine: bool = False
) -> list[dict]:
    sql = _TICKET_SELECT + " WHERE 1 = 1"
    args: list = []
    if status:
        sql += " AND t.status = ?"
        args.append(status)
    if department:
        sql += " AND t.department_code = ?"
        args.append(department)
    if mine:
        sql += " AND t.assignee_staff_id = ?"
        args.append(staff["user_id"])
    sql += """ ORDER BY CASE t.priority WHEN 'URGENT' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'NORMAL' THEN 2 ELSE 3 END,
               t.ticket_id DESC"""
    found = store.rows(db.execute(sql, args))
    for item in found:
        item["evidence"] = store.loads(item["evidence"], [])
    return found


def ticket_detail(db, staff: dict, ticket_id: int) -> dict:
    found = store.row(db.execute(_TICKET_SELECT + " WHERE t.ticket_id = ?", (ticket_id,)))
    if found is None:
        raise NotFound("이슈를 찾을 수 없습니다.")
    found["evidence"] = store.loads(found["evidence"], [])
    handoff = (
        store.row(
            db.execute("SELECT * FROM admin_handoffs WHERE handoff_id = ?", (found["handoff_id"],))
        )
        if found["handoff_id"]
        else None
    )
    if handoff:
        handoff["check_points"] = store.loads(handoff["check_points"], [])
        handoff["result_snapshot"] = store.loads(handoff["result_snapshot"], {})
    logs = store.rows(
        db.execute(
            "SELECT * FROM admin_ticket_logs WHERE ticket_id = ? ORDER BY log_id", (ticket_id,)
        )
    )
    messages = consultation_messages(db, staff, handoff["consultation_id"]) if handoff else []
    return {"ticket": found, "handoff": handoff, "logs": logs, "messages": messages}


def update_ticket(db, staff: dict, ticket_id: int, changes: dict) -> dict:
    with store.transaction(db):
        lock = " FOR UPDATE" if store.is_mysql_backend(db) else ""
        current = db.execute(
            """SELECT status, assignee_staff_id AS assignee_id, department_code, classified_by
               FROM admin_tickets WHERE ticket_id = ?"""
            + lock,
            (ticket_id,),
        ).fetchone()
        if current is None:
            raise NotFound("이슈를 찾을 수 없습니다.")
        _update_ticket(db, staff, ticket_id, changes, current)
    return ticket_detail(db, staff, ticket_id)


def _update_ticket(db, staff, ticket_id, changes, current):
    is_admin = staff["role"] == "ADMIN"
    assignee = changes.get("assignee_id", current["assignee_id"])
    if not is_admin:
        # 상담원: 자기 담당 건만, 또는 담당자 없는 건을 자기에게 가져오기만 (권한표 5-4)
        own = current["assignee_id"] == staff["user_id"]
        claiming = current["assignee_id"] is None and changes.get("assignee_id") == staff["user_id"]
        if not (own or claiming):
            raise Forbidden("상담원은 자기 담당 이슈만 바꿀 수 있습니다.")
        if "assignee_id" in changes and changes["assignee_id"] not in (staff["user_id"], None):
            raise Forbidden("상담원은 다른 직원에게 배정할 수 없습니다.")
        if "department" in changes:
            raise Forbidden("부서 이관은 관리자만 할 수 있습니다.")
    sets, args, notes = [], [], []
    if "status" in changes and changes["status"] != current["status"]:
        status = changes["status"]
        if status not in issues.SOURCE_STATUS:
            raise Invalid("알 수 없는 상태입니다.")
        sets.append("status = ?")
        args.append(status)
        sets.append("closed_at = ?")
        args.append(store.now() if status == "DONE" else None)
        notes.append(f"상태 {current['status']} → {status}")
    if "assignee_id" in changes and assignee != current["assignee_id"]:
        if assignee is not None:
            member = db.execute(
                "SELECT display_name FROM admin_staff WHERE staff_id = ? AND status = 'ACTIVE'",
                (assignee,),
            ).fetchone()
            if not member:
                raise Invalid("활성 직원에게만 배정할 수 있습니다.")
            notes.append(f"담당자 → {member[0]}")
        else:
            notes.append("담당자 해제")
        sets.append("assignee_staff_id = ?")
        args.append(assignee)
    if "department" in changes and changes["department"] != current["department_code"]:
        if changes["department"] not in TEAM_CODES:
            raise Invalid("배정할 수 없는 부서입니다.")
        dept = db.execute(
            "SELECT name FROM admin_departments WHERE code = ?", (changes["department"],)
        ).fetchone()
        sets.append("department_code = ?")
        args.append(changes["department"])
        notes.append(f"부서 이관 → {dept[0]}")
    memo = (changes.get("memo") or "").strip()
    linked_status = (
        store.current_mode() == "team"
        and current["classified_by"] == "team-recorder"
        and "status" in changes
    )
    if not sets and not memo:
        if linked_status:
            # 이전 버전에서 완료한 티켓은 상태를 다시 보내 원본만 복구할 수 있다.
            issues.sync_status(db, ticket_id, current["status"], changes["status"])
            return
        raise Invalid("바꿀 내용이 없습니다.")
    if sets:
        db.execute(
            f"UPDATE admin_tickets SET {', '.join(sets)} WHERE ticket_id = ?",
            (*args, ticket_id),
        )
    db.execute(
        """INSERT INTO admin_ticket_logs (ticket_id, actor_type, actor_id, actor_name, action, memo, created_at)
           VALUES (?, 'STAFF', ?, ?, ?, ?, ?)""",
        (
            ticket_id,
            staff["user_id"],
            staff["display_name"],
            "UPDATED" if sets else "MEMO",
            " · ".join(notes + ([memo] if memo else []))[:500],
            store.now(),
        ),
    )
    events.append(
        db,
        "ticket.updated",
        f"#{ticket_id} {' · '.join(notes) or '메모 추가'}",
        actor=staff["display_name"],
        department=changes.get("department") or current["department_code"],
        ref_kind="ticket",
        ref_id=ticket_id,
    )
    if linked_status:
        issues.sync_status(db, ticket_id, current["status"], changes["status"])


# ---------- 부서 ----------


def departments_overview(db, staff: dict) -> list[dict]:
    depts = store.rows(
        db.execute(
            "SELECT * FROM admin_departments WHERE code IN ('CENTER','CONSULT','SALES','STOCK','DOCS') ORDER BY sort_order"
        )
    )
    members = defaultdict(list)
    for m in store.rows(
        db.execute(
            "SELECT staff_id AS user_id, display_name, role, status, department_code FROM admin_staff"
        )
    ):
        members[m["department_code"]].append(m)
    stats = defaultdict(lambda: Counter())
    durations = defaultdict(list)
    for t in store.rows(
        db.execute(
            "SELECT department_code, status, priority, created_at, closed_at FROM admin_tickets"
        )
    ):
        stats[t["department_code"]][t["status"]] += 1
        if t["status"] != "DONE" and t["priority"] in ("HIGH", "URGENT"):
            stats[t["department_code"]]["urgent"] += 1
        if t["closed_at"]:
            start = datetime.fromisoformat(t["created_at"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(t["closed_at"].replace("Z", "+00:00"))
            durations[t["department_code"]].append((end - start).total_seconds() / 3600)
    live = db.execute(
        f"SELECT COUNT(*) FROM {_CONSULTS} WHERE {CONSULTATION_STATUS_SQL} = 'IN_PROGRESS'"
    ).fetchone()[0]
    today = _iso(kst_day_start())
    handoffs_today = db.execute(
        "SELECT COUNT(*) FROM admin_handoffs WHERE created_at >= ?", (today,)
    ).fetchone()[0]
    classified_today = db.execute(
        "SELECT COUNT(*) FROM admin_ticket_logs WHERE action = 'CLASSIFIED' AND created_at >= ?",
        (today,),
    ).fetchone()[0]
    result = []
    for d in depts:
        counter = stats[d["code"]]
        hours = durations[d["code"]]
        result.append(
            {
                **d,
                "description": TEAM_DESCRIPTIONS.get(
                    d["code"],
                    {
                        "INTAKE": "손님과 상담 에이전트가 만나는 첫 창구",
                        "HANDOFF": "상담 내용을 요약해 고객센터로 넘김",
                        "SUPPORT": "넘겨받은 건을 이슈·클레임으로 분류해 팀에 배정",
                    }.get(d["code"], ""),
                ),
                "members": members[d["code"]],
                "open": sum(
                    v for k, v in counter.items() if k in ("NEW", "CLASSIFIED", "IN_PROGRESS")
                ),
                "in_progress": counter["IN_PROGRESS"],
                "done": counter["DONE"],
                "urgent": counter["urgent"],
                "avg_hours": round(sum(hours) / len(hours), 1) if hours else None,
                "live": live
                if d["code"] == "CONSULT"
                else (
                    handoffs_today
                    if d["code"] == "HANDOFF"
                    else (classified_today if d["code"] == "SUPPORT" else None)
                ),
            }
        )
    return result


# ---------- 문서·정책 ----------


def documents(db, staff: dict) -> list[dict]:
    return store.rows(
        db.execute(
            """SELECT d.doc_id, d.title, d.kind, d.version, d.status, d.chunk_count, d.updated_at, s.display_name AS uploaded_by_name,
                  LENGTH(d.content) AS length
           FROM admin_documents d LEFT JOIN admin_staff s ON s.staff_id = d.uploaded_by
           ORDER BY d.updated_at DESC"""
        )
    )


def document_detail(db, staff: dict, doc_id: int) -> dict:
    found = store.row(db.execute("SELECT * FROM admin_documents WHERE doc_id = ?", (doc_id,)))
    if found is None:
        raise NotFound("문서를 찾을 수 없습니다.")
    found["chunks"] = company_policy_rag.split_document(found["content"])
    return found


def save_document(
    db, staff: dict, title: str, kind: str, content: str, doc_id: int | None = None
) -> dict:
    title, content = title.strip(), content.strip()
    if kind not in ("MANUAL", "POLICY", "FAQ"):
        raise Invalid("문서 종류는 MANUAL, POLICY, FAQ 중 하나입니다.")
    if not title or len(content) < 20:
        raise Invalid("제목과 20자 이상의 본문을 입력해 주세요.")
    if len(content) > 60_000:
        raise Invalid("문서는 60,000자 이하로 올려 주세요.")
    with store.transaction(db):
        if doc_id is None:
            doc_id = db.execute(
                "INSERT INTO admin_documents (title, kind, content, uploaded_by, updated_at) VALUES (?, ?, ?, ?, ?)",
                (title, kind, content, staff["user_id"], store.now()),
            ).lastrowid
        else:
            document_detail(db, staff, doc_id)
            db.execute(
                """UPDATE admin_documents SET title = ?, kind = ?, content = ?, version = version + 1,
                       status = 'UPLOADED', uploaded_by = ?, updated_at = ? WHERE doc_id = ?""",
                (title, kind, content, staff["user_id"], store.now(), doc_id),
            )
    chunks = company_policy_rag.index_document(db, doc_id)
    with store.transaction(db):
        events.append(
            db,
            "document.indexed",
            f"문서 반영: {title} ({chunks}개 문단)",
            actor=staff["display_name"],
            department="SUPPORT",
            ref_kind="document",
            ref_id=doc_id,
        )
    return document_detail(db, staff, doc_id)


POLICY_CATEGORIES = {
    "pc": ["cpu", "motherboard", "ram", "gpu", "storage", "psu", "case", "cooler"],
    "interior": ["bed", "desk", "chair", "wardrobe", "sofa", "table"],
}
DEFAULT_POLICY = {
    "shipping_fee": 3000,
    "free_shipping_over": 1_000_000,
    "assembly_fee": 30000,
    "discount_rate": 0.0,
    "quote_valid_days": 7,
    "return_days": 7,
}
_POLICY_KEY = "sales_policy"


def _read_policy(raw) -> dict:
    """취급 분야는 지금 판매점의 것만 돌려준다(#187). 맞는 분야가 없으면 전체를 기본값으로 쓴다."""
    allowed = POLICY_CATEGORIES[store.current_storefront()]
    saved = store.loads(raw, {})
    chosen = [c for c in allowed if c in (saved.get("categories") or [])]
    return {**DEFAULT_POLICY, **saved, "categories": chosen or list(allowed)}


def policy(db, staff: dict) -> dict:
    if store.is_mysql_backend(db):
        raw = db.execute(
            "SELECT value FROM admin_settings WHERE company_id=? AND storefront=? AND setting_key=?",
            (store.current_company_id(), store.current_storefront(), _POLICY_KEY),
        ).fetchone()
        return _read_policy(raw[0] if raw else None)
    raw = db.execute(
        "SELECT value FROM admin_settings WHERE setting_key = ?", (_POLICY_KEY,)
    ).fetchone()
    return _read_policy(raw[0] if raw else None)


def update_policy(db, staff: dict, changes: dict) -> dict:
    current = policy(db, staff)
    checks = {
        "shipping_fee": (0, 100_000),
        "free_shipping_over": (0, 100_000_000),
        "assembly_fee": (0, 1_000_000),
        "discount_rate": (0, 0.5),
        "quote_valid_days": (1, 90),
        "return_days": (7, 90),
    }
    for key, (low, high) in checks.items():
        if key in changes:
            value = changes[key]
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not low <= value <= high
            ):
                raise Invalid(f"{key} 값은 {low}~{high} 범위여야 합니다.")
            current[key] = value
    if "categories" in changes:
        allowed = POLICY_CATEGORIES[store.current_storefront()]
        chosen = [c for c in changes["categories"] if c in allowed]
        if not chosen:
            raise Invalid("취급 분야를 하나 이상 고르세요.")
        current["categories"] = chosen
    with store.transaction(db):
        if store.is_mysql_backend(db):
            db.execute(
                """INSERT INTO admin_settings
                   (company_id,storefront,setting_key,value,updated_by,updated_at) VALUES(?,?,?,?,?,?)
                   ON CONFLICT (company_id,storefront,setting_key) DO UPDATE SET
                     value=excluded.value,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
                (
                    store.current_company_id(),
                    store.current_storefront(),
                    _POLICY_KEY,
                    store.dumps(current),
                    staff["user_id"],
                    store.now(),
                ),
            )
        else:
            db.execute(
                """INSERT INTO admin_settings (setting_key, value, updated_by, updated_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT (setting_key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by,
                                                           updated_at = excluded.updated_at""",
                (_POLICY_KEY, store.dumps(current), staff["user_id"], store.now()),
            )
        events.append(
            db, "policy.updated", "판매 정책 변경", actor=staff["display_name"], department="SALES"
        )
    return current


# ---------- 직원 ----------


def staff_list(db, staff: dict) -> dict:
    members = store.rows(
        db.execute(
            """SELECT s.staff_id AS user_id, s.display_name, s.login_id, s.role, s.status, s.created_at,
                  s.department_code, d.name AS department_name,
                  (SELECT COUNT(*) FROM admin_tickets t WHERE t.assignee_staff_id = s.staff_id AND t.status != 'DONE') AS open_tickets,
                  (SELECT COUNT(*) FROM admin_tickets t WHERE t.assignee_staff_id = s.staff_id AND t.status = 'DONE') AS done_tickets
           FROM admin_staff s LEFT JOIN admin_departments d ON d.code = s.department_code
           ORDER BY s.role, s.staff_id"""
        )
    )
    codes = store.rows(
        db.execute(
            """SELECT c.code, c.role, c.expires_at, c.used_at, c.created_at, d.name AS department_name, u.display_name AS used_by_name
           FROM admin_invite_codes c LEFT JOIN admin_departments d ON d.code = c.department_code
           LEFT JOIN admin_staff u ON u.staff_id = c.used_by ORDER BY c.created_at DESC"""
        )
    )
    return {"members": members, "invite_codes": codes}


def update_staff(db, staff: dict, user_id: int, changes: dict) -> dict:
    member = db.execute(
        "SELECT role, status FROM admin_staff WHERE staff_id = ?", (user_id,)
    ).fetchone()
    if not member:
        raise NotFound("직원을 찾을 수 없습니다.")
    if user_id == staff["user_id"] and (
        changes.get("role", "ADMIN") != "ADMIN" or changes.get("status", "ACTIVE") != "ACTIVE"
    ):
        raise Invalid("자기 자신의 관리자 권한이나 활성 상태는 바꿀 수 없습니다.")
    sets, args = [], []
    if "role" in changes:
        if changes["role"] not in ("ADMIN", "AGENT"):
            raise Invalid("역할은 ADMIN 또는 AGENT 입니다.")
        sets.append("role = ?")
        args.append(changes["role"])
    if "status" in changes:
        if changes["status"] not in ("ACTIVE", "INACTIVE"):
            raise Invalid("상태는 ACTIVE 또는 INACTIVE 입니다.")
        sets.append("status = ?")
        args.append(changes["status"])
    if "department" in changes:
        if not db.execute(
            "SELECT 1 FROM admin_departments WHERE code = ?", (changes["department"],)
        ).fetchone():
            raise Invalid("부서를 찾을 수 없습니다.")
        sets.append("department_code = ?")
        args.append(changes["department"])
    if not sets:
        raise Invalid("바꿀 내용이 없습니다.")
    with store.transaction(db):
        db.execute(f"UPDATE admin_staff SET {', '.join(sets)} WHERE staff_id = ?", (*args, user_id))
        if changes.get("status") == "INACTIVE":
            db.execute("DELETE FROM admin_sessions WHERE staff_id = ?", (user_id,))
        events.append(
            db, "staff.updated", f"직원 정보 변경 (#{user_id})", actor=staff["display_name"]
        )
    return staff_list(db, staff)


def create_invite(db, staff: dict, role: str, department: str, days: int = 7) -> dict:
    if role not in ("ADMIN", "AGENT"):
        raise Invalid("역할은 ADMIN 또는 AGENT 입니다.")
    if not db.execute("SELECT 1 FROM admin_departments WHERE code = ?", (department,)).fetchone():
        raise Invalid("부서를 찾을 수 없습니다.")
    # 같은 역할·부서에 아직 쓸 수 있는 번호가 있으면 새로 만들지 않고 그 번호를 알려 준다.
    unused = db.execute(
        """SELECT code FROM admin_invite_codes
           WHERE role = ? AND department_code = ? AND used_at IS NULL
             AND (expires_at IS NULL OR expires_at >= ?)
           ORDER BY created_at DESC LIMIT 1""",
        (role, department, store.now()),
    ).fetchone()
    if unused:
        return {**staff_list(db, staff), "reused_code": unused["code"]}
    code = "BW-" + "-".join(secrets.token_hex(2).upper() for _ in range(2))
    expires = _iso(datetime.now(UTC) + timedelta(days=max(1, min(days, 30))))
    db.execute(
        """INSERT INTO admin_invite_codes (code, role, department_code, created_by, expires_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (code, role, department, staff["user_id"], expires, store.now()),
    )
    return staff_list(db, staff)


# ---------- 2D 오피스 ----------


def office(db, staff: dict) -> dict:
    rooms = departments_overview(db, staff)
    desks = store.rows(
        db.execute(
            """SELECT t.ticket_id, t.type, t.status, t.priority, t.title, t.department_code, a.display_name AS assignee_name
           FROM admin_tickets t LEFT JOIN admin_staff a ON a.staff_id = t.assignee_staff_id
           WHERE t.status != 'DONE' ORDER BY t.ticket_id DESC LIMIT 40"""
        )
    )
    live = store.rows(
        db.execute(
            f"""SELECT c.consultation_id, c.purpose, u.display_name AS customer, c.created_at AS started_at
            FROM {_CONSULTS} JOIN users u ON u.user_id = c.user_id
            WHERE {CONSULTATION_STATUS_SQL} = 'IN_PROGRESS' ORDER BY c.created_at DESC LIMIT 8"""
        )
    )
    return {
        "rooms": rooms,
        "open_tickets": desks,
        "live_consultations": live,
        "events": events.recent(db, 25),
        "last_seq": events.last_seq(db),
    }
