"""어드민 메뉴별 조회·처리 (설계 4-4 메뉴별 데이터 출처, 5-4 권한표).

"추가만" 방식(2026-11-24):
- 팀 테이블(users·consultations·messages·quotes·quote_items·parts)은 칼럼 그대로 읽기만 한다.
- 어드민 정보는 admin_ 테이블에서 읽고 쓰고, 연결된 상담 이슈에는 처리 상태만 반영한다.
- 팀 모드 결제는 현재 판매점의 기업과 고객을 기준으로 원본에서 읽는다.
화면 호환을 위해 내보내는 이름은 예전과 같게 둔다(직원 번호=user_id, 상담 시작=started_at,
담당 직원=assignee_id, 손님 표시 번호=login_id).
"""

from collections import Counter, defaultdict, deque
from contextlib import closing
from datetime import UTC, datetime, timedelta

from app.admin import abuse, company_policy_rag, events, llm, store
from app.admin.demand import (
    budget_band,
    budget_bands,
    budget_of,
    wanted_categories,
    wanted_uses,
)
from app.admin.departments import TEAM_CODES, TEAM_DESCRIPTIONS
from app.admin.intake import issues
from app.admin.team_tables import (
    CONSULTATION_STATUS_SQL,
    CUSTOMER_CODE_SQL,
    customer_status_sql,
)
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
        ", i.part_name_snapshot AS name, i.quantity, i.unit_price, i.part_id, p.category,"
        " q.consultation_type"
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


def _interior_categories(db) -> dict:
    """가구 품목의 분야(침대·책상…)는 PC 부품 표에 없다. 가구 상품 기록에서 찾는다."""
    if store.current_storefront() != "interior":
        return {}
    try:
        rows = store.rows(
            db.execute("SELECT payload FROM admin_interior_records WHERE kind = 'catalog'")
        )
    except Exception:  # 가구 상품을 아직 한 번도 가져오지 않았다
        return {}
    found = {}
    for row in rows:
        item = store.loads(row["payload"], {})
        if item.get("catalog_item_id") and item.get("category"):
            found[item["catalog_item_id"]] = item["category"]
    return found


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
    catalog = _interior_categories(db)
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
            category = (
                row.get("category")
                or categories.get(key, {}).get(row.get("source_ref"))
                or catalog.get(row.get("part_id"))
            )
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
    customer_sql = f"""SELECT u.user_id, u.display_name, {CUSTOMER_CODE_SQL} AS login_id, {customer_status_sql(store.now())} AS status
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


# 고객 관리 등급 (2026-12-28 사용자 결정).
# 팀 DB 에는 등급 칸이 없다. 구매 기록으로 계산한다. 지어낸 값이 아니다.
#   우수 고객  구매 2회 이상
#   구매 고객  구매 1회
#   상담 고객  상담만 함
#   이용 제한  제한 중
# 비속어 기록이 있으면 등급과 별개로 '제한 검토' 표시가 붙는다.
GRADES = ("vip", "buyer", "talker", "blocked")
GRADE_LABEL = {
    "vip": "우수 고객",
    "buyer": "구매 고객",
    "talker": "상담 고객",
    "blocked": "이용 제한",
}


def customer_counts(db, staff: dict) -> dict:
    """고객 관리 화면 위에 보일 숫자 (2026-12-28 사용자 지시)."""
    one = lambda sql, args=(): int(store.row(db.execute(sql, args))["n"])  # noqa: E731
    paid = """SELECT q.user_id, COUNT(*) AS orders FROM quotes q
               WHERE q.paid_at IS NOT NULL GROUP BY q.user_id"""
    return {
        "all": one("SELECT COUNT(*) AS n FROM users"),
        "vip": one(f"SELECT COUNT(*) AS n FROM ({paid}) b WHERE b.orders >= 2"),
        "buyer": one(f"SELECT COUNT(*) AS n FROM ({paid}) b"),
        # 비속어 기록이 있어 제한을 볼 고객
        "watch": one(
            """SELECT COUNT(DISTINCT user_id) AS n FROM admin_abuse_flags
                WHERE kind = 'PROFANITY' AND status != 'DISMISSED'"""
        ),
        "blocked": one(
            """SELECT COUNT(DISTINCT user_id) AS n FROM admin_user_blocks
                WHERE unblocked_at IS NULL
                  AND (blocked_until IS NULL OR blocked_until > ?)""",
            (store.now(),),
        ),
        # 가입한 지 이레가 안 된 고객 (2026-12-28 사용자 요청)
        "fresh": one("SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (fresh_line(),)),
    }


def fresh_line(days: int = 7) -> str:
    """'신규 가입' 으로 볼 기준 시각. 오늘에서 이레 전이 기본이다."""
    then = datetime.now(UTC) - timedelta(days=days)
    return then.strftime("%Y-%m-%dT%H:%M:%SZ")


def customers(
    db,
    staff: dict,
    q: str = "",
    status: str = "",
    # 아래는 2026-12-28 에 더한 조회 조건이다. 빈 값이면 거르지 않는다.
    grade: str = "",
    since: str = "",
    until: str = "",
    bought: str = "",
    # 'fresh' 면 가입한 지 이레가 안 된 고객만, 'watch' 면 비속어 기록이 있는 고객만
    only: str = "",
    # 무엇으로 줄 세울지. 방향은 asc 로 따로 받는다 (2026-12-28 사용자 지적).
    sort: str = "",
    asc: bool = False,
    limit: int = 500,
) -> list[dict]:
    sql = f"""
        SELECT * FROM (
          SELECT u.user_id, u.display_name, {CUSTOMER_CODE_SQL} AS login_id, {customer_status_sql(store.now())} AS status, u.created_at,
                 (SELECT COUNT(*) FROM consultations c WHERE c.user_id = u.user_id) AS consultations,
                 0 AS quotes, 0 AS spent, NULL AS last_buy,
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
    # 가입한 날로 거른다 (2026-12-28).
    if since:
        sql += " AND x.created_at >= ?"
        args.append(f"{since}T00:00:00Z")
    if until:
        sql += " AND x.created_at <= ?"
        args.append(f"{until}T23:59:59Z")
    sql += " ORDER BY x.last_seen DESC, x.user_id"
    rows = store.rows(db.execute(sql, args))
    by_user = {row["user_id"]: row for row in rows}
    if by_user:
        for payment in _payment_rows(
            db,
            "q.user_id, COUNT(*) AS orders, SUM(q.total_amount) AS revenue, MAX(q.paid_at) AS last_buy",
            "GROUP BY q.user_id",
        ):
            if customer := by_user.get(payment["user_id"]):
                customer["quotes"] += payment["orders"]
                customer["spent"] += round(payment["revenue"])
                customer["last_buy"] = payment["last_buy"]
    # 등급은 구매 기록으로 정한다 (2026-12-28). 팀 DB 에 등급 칸이 없다.
    for row in rows:
        if row["status"] == "BLOCKED":
            row["grade"] = "blocked"
        elif row["quotes"] >= 2:
            row["grade"] = "vip"
        elif row["quotes"] >= 1:
            row["grade"] = "buyer"
        else:
            row["grade"] = "talker"
    # 등급·구매 여부는 결제를 더한 뒤라야 알 수 있어, 여기서 거른다 (2026-12-28).
    if grade in GRADES:
        rows = [r for r in rows if r["grade"] == grade]
    if bought == "yes":
        rows = [r for r in rows if r["quotes"] >= 1]
    elif bought == "no":
        rows = [r for r in rows if r["quotes"] == 0]
    if only == "big":
        # '고액 구매 고객'. 명단 탭과 같은 기준이다 (구매가 있는 고객을 구매액 차례로).
        rows = [r for r in rows if r["quotes"] >= 1]
        rows.sort(key=lambda r: (-r["spent"], r["user_id"]))
        return rows[:limit]
    if only == "fresh":
        line = fresh_line()
        rows = [r for r in rows if (r["created_at"] or "") >= line]
    elif only == "watch":
        rows = [r for r in rows if r["flags"] > 0]
    # 차례 (2026-12-28 사용자 지적으로 다시 짬).
    # '무엇으로' 와 '오름/내림' 을 따로 받는다. 내림이 기본이다.
    #   joined  가입일 / talked 최근 상담 / bought 최근 구매
    #   spent   구매액 / orders 구매 횟수 / watch  제한 검토
    # 값이 없는 줄(상담도 구매도 없는 고객)은 어느 방향이든 맨 뒤로 보낸다.
    keys = {
        "joined": lambda r: r["created_at"] or "",
        "talked": lambda r: r["last_seen"] or "",
        "bought": lambda r: r["last_buy"] or "",
        "spent": lambda r: r["spent"],
        "orders": lambda r: r["quotes"],
        "watch": lambda r: r["flags"],
    }
    pick = keys.get(sort or "talked")
    if pick is not None:
        blank = "" if sort in {"joined", "talked", "bought", ""} or sort is None else 0
        has = [r for r in rows if pick(r) != blank]
        none = [r for r in rows if pick(r) == blank]
        has.sort(key=lambda r: (pick(r), r["user_id"]), reverse=not asc)
        rows = has + none
    return rows[:limit]


def customer_notes(db, user_id: int) -> list[dict]:
    """고객에게 붙인 쪽지 (2026-12-28 사용자 요청)."""
    return store.rows(
        db.execute(
            """SELECT note_id, body, written_by, written_at
                FROM admin_customer_notes WHERE user_id = ? ORDER BY note_id DESC""",
            (user_id,),
        )
    )


def add_customer_note(db, staff: dict, user_id: int, body: str) -> list[dict]:
    """쪽지를 하나 남긴다. 덮어쓰지 않고 쌓는다."""
    text = (body or "").strip()
    if not text:
        raise Invalid("메모를 적어 주세요.")
    _customer_row(db, staff, user_id)
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_customer_notes (user_id, body, written_by, written_at)
                VALUES (?, ?, ?, ?)""",
            (user_id, text[:1000], staff["display_name"], store.now()),
        )
    return customer_notes(db, user_id)


# 넘길 수 있는 자리 (2026-12-28 사용자 요청).
HANDOFF_TARGETS = {"SALES": "판매 관리", "CENTER": "센터장"}


def customer_handoffs(db, staff: dict, target: str = "", open_only: bool = False) -> list[dict]:
    """고객을 다른 자리로 넘긴 이력."""
    sql = "SELECT * FROM admin_customer_handoffs WHERE 1 = 1"
    args: list = []
    if target in HANDOFF_TARGETS:
        sql += " AND target = ?"
        args.append(target)
    if open_only:
        sql += " AND done_at IS NULL"
    sql += " ORDER BY handoff_id DESC"
    rows = store.rows(db.execute(sql, args))
    for row in rows:
        row["user_ids"] = store.loads(row["user_ids"], [])
        row["target_name"] = HANDOFF_TARGETS.get(row["target"], row["target"])
    return rows


def send_customers(
    db, staff: dict, target: str, title: str, note: str, user_ids: list, group_key: str = ""
) -> list[dict]:
    """고른 고객을 판매 관리나 센터장에 넘긴다 (2026-12-28 사용자 요청).

    넘긴다는 것은 '이 명단을 봐 주세요' 하고 기록을 남기는 것이다. 고객 자료를
    복사하지 않고 번호만 남기므로, 받는 쪽은 늘 지금 자료를 본다.
    """
    if target not in HANDOFF_TARGETS:
        raise Invalid("넘길 자리를 고르세요.")
    name = (title or "").strip()[:120]
    if not name:
        raise Invalid("무엇을 넘기는지 한 줄로 적어 주세요.")
    ids = [int(x) for x in (user_ids or [])][:500]
    if not ids:
        raise Invalid("넘길 고객을 고르세요.")
    now = store.now()
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_customer_handoffs
                 (target, group_key, title, note, user_ids, how_many, sent_by, sent_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                target,
                group_key[:20],
                name,
                (note or "").strip()[:1000],
                store.dumps(ids),
                len(ids),
                staff["display_name"][:50],
                now,
            ),
        )
    events.append(
        db,
        "handoff.created",  # events.py 는 검수 창 담당이라 이미 있는 유형을 쓴다
        f"{HANDOFF_TARGETS[target]}에 {len(ids)}명 넘김 — {name}",
        actor=staff["display_name"],
    )
    return customer_handoffs(db, staff)


def finish_handoff(db, staff: dict, handoff_id: int, note: str = "") -> list[dict]:
    """넘긴 건을 처리했다고 표시한다."""
    found = store.row(
        db.execute(
            "SELECT handoff_id, done_at FROM admin_customer_handoffs WHERE handoff_id = ?",
            (handoff_id,),
        )
    )
    if found is None:
        raise NotFound("넘긴 기록을 찾을 수 없습니다.")
    if found["done_at"]:
        raise Invalid("이미 처리한 건입니다.")
    with store.transaction(db):
        db.execute(
            """UPDATE admin_customer_handoffs
                SET done_by = ?, done_at = ?, done_note = ? WHERE handoff_id = ?""",
            (staff["display_name"][:50], store.now(), (note or "").strip()[:500], handoff_id),
        )
    return customer_handoffs(db, staff)


_CUSTOMER_CHAT_RULE = """너는 고객센터에서 고객 관리를 함께 보는 동료다.
관리자가 고객 명단을 두고 묻는 말에 답한다.
- 주어진 숫자와 명단에서만 가져온다. 없는 것을 지어내지 않는다.
- 우리 자료에는 이름·전화·주소·나이·지역이 없다. 물어보면 "그 자료는 없습니다" 라고 말한다.
- 누구를 어떻게 하라고 정하지 않는다. 무엇이 눈에 띄는지, 왜 그런지까지만 말한다.
- 이용 제한은 사람이 정한다. 제한하라고 시키지 않는다.
- 짧게, 한국어로. 길어도 대여섯 줄."""


def customer_chat(db, limit: int = 40) -> list[dict]:
    """고객 관리 화면에서 주고받은 말. 상담별이 아니라 화면 하나에 하나다."""
    rows = store.rows(
        db.execute(
            """SELECT chat_id, role, body, said_by, said_at
                FROM admin_consultation_chat WHERE consultation_id = 0
                ORDER BY chat_id DESC LIMIT ?""",
            (limit,),
        )
    )
    return list(reversed(rows))


def ask_about_customers(db, staff: dict, question: str) -> list[dict]:
    """관리자가 고객 명단을 두고 묻는 말에 AI 가 답한다 (2026-12-28 사용자 요청)."""
    question = (question or "").strip()[:1000]
    if not question:
        raise Invalid("물어볼 말을 적어 주세요.")
    if llm.provider() != "openai":
        raise llm.AgentModelError(
            "AI 가 꺼져 있습니다. .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER 를 openai 로 두세요."
        )

    insight = customer_insight(db, staff)
    payload = {
        "오늘": store.now()[:10],
        "고객_수": customer_counts(db, staff),
        "명단": [
            {
                "갈래": g["title"],
                "왜": g["why"],
                "사람_수": g["total"],
                "누적_구매": g["sum_spent"],
                "보기": [
                    {
                        "아이디": r["login_id"] or f"고객 {r['user_id']}",
                        "등급": GRADE_LABEL.get(r["grade"], r["grade"]),
                        "구매": r["orders"],
                        "구매액": r["spent"],
                        "상담": r["consultations"],
                        "비속어": r["flags"],
                    }
                    for r in g["rows"][:5]
                ],
            }
            for g in insight["groups"]
        ],
        "넘긴_이력": [
            {
                "어디로": h["target_name"],
                "무엇": h["title"],
                "몇_명": h["how_many"],
                "처리됨": bool(h["done_at"]),
            }
            for h in customer_handoffs(db, staff)[:10]
        ],
        "지금까지_주고받은_말": [
            {"누가": c["role"], "말": str(c["body"])[:400]} for c in customer_chat(db, limit=12)
        ],
        "관리자_질문": question,
    }

    result, by = llm.structured(
        "customer_chat", _CUSTOMER_CHAT_RULE, payload, _CHAT_SCHEMA, max_tokens=1200
    )
    answer = str(result.get("answer") or "").strip()[:1200] or "답을 만들지 못했습니다."

    now = store.now()
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (0, 'staff', ?, ?, ?)""",
            (question, str(staff.get("display_name") or "")[:50], now),
        )
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (0, 'ai', ?, ?, ?)""",
            (answer, by[:50], store.now()),
        )
    return customer_chat(db)


def block_history(db, staff: dict) -> list[dict]:
    """이용 제한 내역 전체 (2026-12-28 사용자 요청: 따로 탭으로 본다)."""
    return store.rows(
        db.execute(
            """SELECT b.block_id, b.user_id, u.display_name AS customer, b.reason,
                      b.blocked_at, b.blocked_until, b.unblocked_at,
                      s.display_name AS blocked_by_name, s2.display_name AS unblocked_by_name
                FROM admin_user_blocks b
                JOIN users u ON u.user_id = b.user_id
                JOIN admin_staff s ON s.staff_id = b.blocked_by
                LEFT JOIN admin_staff s2 ON s2.staff_id = b.unblocked_by
                ORDER BY b.block_id DESC"""
        )
    )


def customer_insight(db, staff: dict) -> dict:
    """고객 관리 에이전트가 짚어 주는 명단 (2026-12-28 사용자 요청).

    판매와 센터장에 넘길 만한 것만 모은다. 목록을 볼 때마다 LLM 을 부르지
    않으므로 요금이 들지 않는다. 쌓인 자료를 세는 것뿐이다.
    """
    rows = customers(db, staff, limit=100000)
    now = store.now()
    quiet_line = (datetime.fromisoformat(now.replace("Z", "+00:00")) - timedelta(days=60)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    def brief(r: dict) -> dict:
        return {
            "user_id": r["user_id"],
            "customer": r["display_name"],
            "login_id": r["login_id"],
            "grade": r["grade"],
            "orders": r["quotes"],
            "spent": r["spent"],
            "consultations": r["consultations"],
            "flags": r["flags"],
            "last_seen": r["last_seen"],
        }

    vip = sorted((r for r in rows if r["quotes"] >= 2), key=lambda r: -r["spent"])
    big = sorted((r for r in rows if r["quotes"] >= 1), key=lambda r: -r["spent"])
    # 상담은 했는데 아직 사지 않은 고객. 실제 운영에서 가장 돈이 되는 명단이다.
    warm = sorted(
        (r for r in rows if r["quotes"] == 0 and r["consultations"] >= 1 and not r["flags"]),
        key=lambda r: r["last_seen"] or "",
        reverse=True,
    )
    # 산 적이 있는데 60 일 넘게 조용한 고객. 다시 연락할 대상이다.
    quiet = sorted(
        (r for r in rows if r["quotes"] >= 1 and (r["last_seen"] or "") < quiet_line),
        key=lambda r: r["last_seen"] or "",
    )
    watch = sorted(
        (r for r in rows if r["flags"] > 0 and r["status"] != "BLOCKED"),
        key=lambda r: -r["flags"],
    )
    return {
        "as_of": now,
        "quiet_days": 60,
        "groups": [
            {
                "key": "vip",
                "title": "우수 고객",
                "why": "두 번 이상 산 고객입니다. 판매 관리에 넘겨 우대할 만합니다.",
                "total": len(vip),
                "sum_spent": sum(r["spent"] for r in vip),
                "rows": [brief(r) for r in vip[:10]],
            },
            {
                "key": "big",
                "title": "고액 구매 고객",
                "why": "누적 구매액이 큰 고객입니다. 매출에서 차지하는 몫이 큽니다.",
                "total": len(big),
                "sum_spent": sum(r["spent"] for r in big),
                "rows": [brief(r) for r in big[:10]],
            },
            {
                "key": "warm",
                "title": "미구매 상담 고객",
                "why": "상담은 했는데 아직 구매가 없습니다. 다시 권해 볼 대상입니다.",
                "total": len(warm),
                "sum_spent": 0,
                "rows": [brief(r) for r in warm[:10]],
            },
            {
                "key": "quiet",
                "title": "휴면 고객",
                "why": "산 적이 있는데 60 일 넘게 상담이 없습니다. 다시 깨울 대상입니다.",
                "total": len(quiet),
                "sum_spent": sum(r["spent"] for r in quiet),
                "rows": [brief(r) for r in quiet[:10]],
            },
            {
                "key": "watch",
                "title": "제한 검토 대상",
                "why": "비속어 기록이 있고 아직 제한하지 않은 고객입니다. 센터장 보고 대상입니다.",
                "total": len(watch),
                "sum_spent": 0,
                "rows": [brief(r) for r in watch[:10]],
            },
        ],
    }


def _customer_row(db, staff: dict, user_id: int) -> dict:
    found = store.row(
        db.execute(
            f"""SELECT u.user_id, u.display_name, {CUSTOMER_CODE_SQL} AS login_id, {customer_status_sql(store.now())} AS status, u.created_at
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
        # 고객에게 붙인 쪽지 (2026-12-28 사용자 요청)
        "notes": customer_notes(db, user_id),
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
            f"""SELECT a.flag_id, a.user_id, u.display_name AS customer, {customer_status_sql(store.now())} AS customer_status, a.kind,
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


# 이용 제한을 얼마나 할지 (2026-12-28 사용자 지시: 숫자를 직접 넣는다).
# 분으로 바꾸는 값이다. 가장 긴 제한은 10 년으로 막는다.
BLOCK_UNITS = {"minute": 1, "hour": 60, "day": 60 * 24}
BLOCK_MAX_MINUTES = 60 * 24 * 365 * 10


def block_until(amount: int, unit: str) -> str:
    """제한이 끝나는 시각."""
    minutes = amount * BLOCK_UNITS[unit]
    return (datetime.now(UTC) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def block_customer(
    db,
    staff: dict,
    user_id: int,
    reason: str,
    amount: int = 0,
    unit: str = "day",
    until: str = "",
) -> dict:
    """고객의 이용을 제한한다.

    기간을 정하는 길이 셋이다 (2026-12-28 사용자 지시).
      amount 와 unit  : "30 분", "12 시간", "7 일" 처럼 숫자를 직접 넣는다
      until           : 끝나는 날짜·시각을 바로 준다
      둘 다 비면      : 풀 때까지 이어진다
    """
    customer = _customer_row(db, staff, user_id)
    if customer["status"] == "BLOCKED":
        raise Invalid("이미 차단된 고객입니다.")
    if not reason.strip():
        raise Invalid("차단 사유를 입력해 주세요.")
    if until:
        # 화면에서 날짜·시각을 직접 고른 경우. 지난 시각은 받지 않는다.
        ends = until if until.endswith("Z") else f"{until}:00Z" if len(until) == 16 else until
        if ends <= store.now():
            raise Invalid("제한이 끝나는 시각은 지금보다 뒤여야 합니다.")
    elif amount:
        if unit not in BLOCK_UNITS:
            raise Invalid("기간 단위는 분·시간·일 중 하나입니다.")
        if amount < 0:
            raise Invalid("기간은 0 보다 커야 합니다.")
        if amount * BLOCK_UNITS[unit] > BLOCK_MAX_MINUTES:
            raise Invalid("한 번에 10 년을 넘겨 제한할 수 없습니다.")
        ends = block_until(amount, unit)
    else:
        ends = None  # 풀 때까지
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_user_blocks
                 (user_id, reason, blocked_by, blocked_at, blocked_until)
               VALUES (?, ?, ?, ?, ?)""",
            (user_id, reason.strip()[:300], staff["user_id"], store.now(), ends),
        )
        db.execute(
            "UPDATE admin_abuse_flags SET status = 'BLOCKED', reviewed_by = ? WHERE user_id = ? AND status IN ('OPEN','REQUESTED')",
            (staff["user_id"], user_id),
        )
        events.append(
            db,
            "customer.blocked",
            f"{customer['display_name']} 이용 제한 — {reason.strip()[:40]}"
            + (f" (~{ends[:16].replace('T', ' ')})" if ends else " (풀 때까지)"),
            actor=staff["display_name"],
            department="CLAIM",
            ref_kind="user",
            ref_id=user_id,
        )
    return customer_detail(db, staff, user_id)


def unblock_customer(db, staff: dict, user_id: int) -> dict:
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
                    (reason.strip() or "차단 요청")[:300],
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
    if not db.execute("SELECT 1 FROM admin_abuse_flags WHERE flag_id = ?", (flag_id,)).fetchone():
        raise NotFound("감지 기록을 찾을 수 없습니다.")
    with store.transaction(db):
        db.execute(
            "UPDATE admin_abuse_flags SET status = 'DISMISSED', reviewed_by = ? WHERE flag_id = ?",
            (staff["user_id"], flag_id),
        )
        # 감지 표에는 해제 시각 칸이 없어, 처리 이력에 쓸 날짜를 이벤트로 남긴다
        events.append(
            db,
            "abuse.dismissed",
            "비속어 감지 해제",
            actor=staff["display_name"],
            department="CLAIM",
            ref_kind="abuse",
            ref_id=flag_id,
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


# ---------- 마케팅 (2026-12-28 사용자 지시) ----------
#
# 용어는 유통·MD 실무어를 쓴다 (R20 확장).
#   중점 관리 품목 · 저회전 품목 · 재고 부족 품목 · 품목 편중 · 판매 상위 품목
#
# 여기서 하는 일은 '고객에게 밀기'가 아니라 '파는 쪽에서 손 쓰기'다.
# 재고·발주 조절, 값 조절, 취급 목록 정리 셋 다 parts 표 값만 바꾸므로
# 고객 도메인 코드를 건드리지 않는다 (2026-12-28 사용자 결정).

# 재고가 이 아래면 부족으로 본다. 팀 자료에 안전재고 칸이 없어 어드민에서 정한 값이다.
LOW_STOCK = 5
# 한 품목군에서 상위 몇 종이 이만큼을 넘게 차지하면 편중으로 본다.
SKEW_LINE = 0.70

PART_FIELDS = """p.part_id, p.category, p.brand, p.name, p.model_number,
                 p.current_price, p.stock_quantity, p.image_url"""


# 판매 분석에서 고르는 기간 (2026-12-28 사용자 지시: 기간에 따라 현황을 본다).
# 값은 '며칠치'. all 은 기간을 나누지 않은 누계다.
MARKET_DAYS = {"7d": 7, "30d": 30, "90d": 90, "all": None}


def _sold_map(db, days: int | None = None) -> dict:
    """품목마다 팔린 수량과 금액.

    days 가 없으면 지금까지 쌓인 견적 전부를 센다(지금까지 쓰던 기준).
    days 가 있으면 그 기간에 '구매가 확정된' 견적만 센다. 기준이 다르므로
    화면에도 적어 둔다.
    """
    out = {}
    where = "WHERE i.part_id IS NOT NULL"
    args: tuple = ()
    join = ""
    if days:
        join = " JOIN quotes q ON q.quote_id = i.quote_id"
        where += " AND q.paid_at IS NOT NULL AND q.paid_at >= ?"
        args = (_iso(kst_day_start(days - 1)),)
    for row in store.rows(
        db.execute(
            f"""SELECT i.part_id AS part_id, SUM(i.quantity) AS sold,
                      SUM(i.quantity * i.unit_price) AS revenue
                FROM quote_items i{join} {where} GROUP BY i.part_id""",
            args,
        )
    ):
        out[row["part_id"]] = (int(row["sold"] or 0), round(row["revenue"] or 0))
    return out


def _part_rows(db, where: str = "", args: tuple = (), order: str = "", limit: int = 24) -> list:
    sql = f"SELECT {PART_FIELDS} FROM parts p"
    if where:
        sql += f" WHERE {where}"
    sql += f" ORDER BY {order or 'p.part_id'} LIMIT ?"
    return store.rows(db.execute(sql, (*args, limit)))


def _card(row: dict, sold: dict, focus: dict) -> dict:
    """화면에 띄울 품목 카드 한 장. 사진·값·재고·판매가 한자리에 모인다."""
    n, revenue = sold.get(row["part_id"], (0, 0))
    mine = focus.get(row["part_id"])
    return {
        "part_id": row["part_id"],
        "category": row["category"],
        "brand": row["brand"],
        "name": row["name"],
        "model_number": row["model_number"],
        "price": round(row["current_price"] or 0),
        "stock": int(row["stock_quantity"] or 0),
        "image_url": row["image_url"],
        "sold": n,
        "revenue": revenue,
        "focus": mine,
    }


def _focus_map(db) -> dict:
    out = {}
    for row in store.rows(
        db.execute(
            """SELECT focus_id, part_id, reason, plan, added_by, added_at
                FROM admin_focus_parts WHERE removed_at IS NULL ORDER BY focus_id"""
        )
    ):
        out[row["part_id"]] = row
    return out


def merchandising(db, staff: dict, period: str = "all") -> dict:
    """판매 분석 화면이 쓰는 자료 전부 (2026-12-28 사용자 요청).

    period 로 '요즘 어떤가'를 본다. 중점 관리와 재고 부족은 지금 상태라
    기간과 상관없고, 판매 상위·저회전·품목군 편중만 기간을 탄다.
    LLM 을 부르지 않는다. 쌓인 자료를 세는 것뿐이라 요금이 들지 않는다.
    """
    if period not in MARKET_DAYS:
        raise Invalid("기간은 7d, 30d, 90d, all 중 하나입니다.")
    days = MARKET_DAYS[period]
    sold = _sold_map(db, days)
    focus = _focus_map(db)
    totals = store.row(
        db.execute(
            f"""SELECT COUNT(*) AS kinds,
                       SUM(CASE WHEN p.stock_quantity <= {LOW_STOCK} THEN 1 ELSE 0 END) AS low
                FROM parts p"""
        )
    )
    kinds = int(totals["kinds"] or 0)

    # 품목군마다: 가진 종류, 실제로 쓰인 종류, 상위 두 종이 차지한 몫.
    # 품목군이 무엇인지는 parts 가 가지고 있으므로 거기서 바로 센다.
    by_cat: dict[str, list[int]] = defaultdict(list)
    skew_join, skew_where, skew_args = "", "", ()
    if days:
        skew_join = " JOIN quotes q ON q.quote_id = i.quote_id"
        skew_where = " WHERE q.paid_at IS NOT NULL AND q.paid_at >= ?"
        skew_args = (_iso(kst_day_start(days - 1)),)
    cat_sold: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # 수량, 금액
    for row in store.rows(
        db.execute(
            f"""SELECT p.category, SUM(i.quantity) AS sold,
                       SUM(i.quantity * i.unit_price) AS revenue
                FROM quote_items i JOIN parts p ON p.part_id = i.part_id{skew_join}
                {skew_where}
                GROUP BY p.category, p.part_id""",
            skew_args,
        )
    ):
        if int(row["sold"] or 0) > 0:
            by_cat[row["category"]].append(int(row["sold"]))
            box = cat_sold[row["category"]]
            box[0] += int(row["sold"] or 0)
            box[1] += round(row["revenue"] or 0)
    skew = []
    for row in store.rows(
        db.execute("SELECT category, COUNT(*) AS kinds FROM parts GROUP BY category")
    ):
        cat = row["category"]
        counts = sorted(by_cat.get(cat, []), reverse=True)
        total = sum(counts)
        top2 = sum(counts[:2])
        skew.append(
            {
                "category": cat,
                "kinds": int(row["kinds"] or 0),
                "used": len(counts),
                "sold": total,
                "top2_share": round(top2 / total, 4) if total else 0.0,
                "skewed": bool(total and top2 / total >= SKEW_LINE),
            }
        )
    skew.sort(key=lambda s: (-s["top2_share"], s["category"]))

    # 중점 관리: 관리자가 확정한 것
    focus_cards = []
    if focus:
        marks = ",".join("?" for _ in focus)
        for row in store.rows(
            db.execute(
                f"SELECT {PART_FIELDS} FROM parts p WHERE p.part_id IN ({marks})", tuple(focus)
            )
        ):
            focus_cards.append(_card(row, sold, focus))

    # 판매 상위: 실제로 많이 나간 품목
    best = sorted(sold.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))[:12]
    best_cards = []
    if best:
        ids = [pid for pid, _ in best]
        marks = ",".join("?" for _ in ids)
        rows = {
            r["part_id"]: r
            for r in store.rows(
                db.execute(
                    f"SELECT {PART_FIELDS} FROM parts p WHERE p.part_id IN ({marks})", tuple(ids)
                )
            )
        }
        best_cards = [_card(rows[pid], sold, focus) for pid in ids if pid in rows]

    # 저회전: 값이 비싸 재고를 많이 묶어 두는데 한 번도 안 나간 품목부터
    # 기간을 고르면 '그 기간에 안 나간' 품목이다 (2026-12-28).
    idle_where = "p.part_id NOT IN (SELECT part_id FROM quote_items WHERE part_id IS NOT NULL)"
    idle_args: tuple = ()
    if days:
        idle_where = """p.part_id NOT IN (
            SELECT i.part_id FROM quote_items i JOIN quotes q ON q.quote_id = i.quote_id
             WHERE i.part_id IS NOT NULL AND q.paid_at IS NOT NULL AND q.paid_at >= ?)"""
        idle_args = (_iso(kst_day_start(days - 1)),)
    idle_cards = [
        _card(row, sold, focus)
        for row in _part_rows(
            db,
            idle_where,
            idle_args,
            "p.current_price * p.stock_quantity DESC",
            12,
        )
    ]

    # 재고 부족
    low_cards = [
        _card(row, sold, focus)
        for row in _part_rows(
            db,
            f"p.stock_quantity <= {LOW_STOCK}",
            (),
            "p.stock_quantity ASC, p.current_price DESC",
            12,
        )
    ]

    used = len([1 for n, _ in sold.values() if n > 0])

    # 가구 상품은 parts 가 아니라 admin_interior_records 의 catalog 에 있다. 그대로 세면
    # 취급 0종인데 판매가 잡혀 저회전이 음수(-55종), 비율이 5500% 가 된다 (이슈 #243).
    catalog = _interior_categories(db)
    if catalog:
        kinds = max(kinds, len(catalog))
    # 어떤 경우에도 취급 종수는 판매된 종수보다 적을 수 없다. 음수 저회전을 막는다.
    kinds = max(kinds, used)

    # 품목군마다 판매와 재고를 나란히 둔다. 어디에 돈이 묶였는지 한눈에 보려는 것이다
    # (2026-12-28 사용자 지시). '묶인 돈' 은 유통 실무어로 재고 자산이다.
    by_category = []
    for row in store.rows(
        db.execute(
            """SELECT category, COUNT(*) AS kinds, SUM(stock_quantity) AS stock,
                      SUM(current_price * stock_quantity) AS stock_value,
                      SUM(CASE WHEN stock_quantity <= ? THEN 1 ELSE 0 END) AS short
                FROM parts GROUP BY category""",
            (LOW_STOCK,),
        )
    ):
        cat = row["category"]
        qty, amount = cat_sold.get(cat, [0, 0])
        stock_value = round(row["stock_value"] or 0)
        by_category.append(
            {
                "category": cat,
                "kinds": int(row["kinds"] or 0),
                "sold": qty,
                "revenue": amount,
                "stock": int(row["stock"] or 0),
                "stock_value": stock_value,
                "short": int(row["short"] or 0),
                # 재고 자산을 판매 금액으로 나눈 값. 클수록 돈이 오래 묶여 있다.
                "cover": round(stock_value / amount, 1) if amount else None,
            }
        )
    by_category.sort(key=lambda c: -c["stock_value"])

    tied_up = round(
        store.row(db.execute("SELECT SUM(current_price * stock_quantity) AS v FROM parts"))["v"]
        or 0
    )
    return {
        "as_of": store.now(),
        "period": period,
        "by_category": by_category,
        "advice": _merch_advice(by_category, skew, low_cards, best_cards, idle_cards, kinds, used),
        "low_stock_line": LOW_STOCK,
        "summary": {
            "kinds": kinds,
            "used": used,
            "idle": kinds - used,
            "low": int(totals["low"] or 0),
            "focus": len(focus_cards),
            # 재고 자산. 판매가 × 재고 수량의 합이다 (유통 실무어, 2026-12-28).
            "tied_up": tied_up,
        },
        "skew": skew,
        "groups": [
            {"key": "focus", "title": "중점 관리 품목", "cards": focus_cards},
            {"key": "best", "title": "고회전 품목", "cards": best_cards},
            {"key": "idle", "title": "저회전 품목", "cards": idle_cards},
            {"key": "low", "title": "결품 임박 품목", "cards": low_cards},
        ],
    }


def _merch_advice(
    by_category: list[dict],
    skew: list[dict],
    low: list[dict],
    best: list[dict],
    idle: list[dict],
    kinds: int,
    used: int,
) -> list[dict]:
    """지금 손 쓸 일을 규칙으로 뽑는다 (2026-12-28 사용자 지시).

    LLM 을 부르지 않는다. 세어 둔 값으로만 만들어 요금이 들지 않는다.
    자세한 풀이가 필요하면 화면에서 '›' 로 에이전트에게 넘긴다.
    """
    out: list[dict] = []

    # 1) 나가는데 재고가 없는 품목. 가장 급하다.
    gone = [c for c in best if c["sold"] > 0 and c["stock"] <= 0]
    if gone:
        names = ", ".join(c["name"] for c in gone[:3])
        out.append(
            {
                "level": "danger",
                "head": "발주",
                "title": f"팔리는데 재고가 없는 품목 {len(gone)}종",
                "detail": f"{names} 은(는) 판매가 있는데 재고가 0입니다. 먼저 발주할 자리입니다.",
                "ask": f"{names} 은(는) 판매가 있는데 재고가 0입니다. 얼마나 급한지, 어느 것부터 발주할지 설명해 주세요.",
            }
        )

    # 2) 결품 임박
    if low:
        out.append(
            {
                "level": "warn",
                "head": "발주",
                "title": f"결품 임박 {len(low)}종",
                "detail": f"재고가 {LOW_STOCK}개 이하입니다. 판매가 이어지면 곧 품절입니다.",
                "ask": f"결품 임박 품목은 {', '.join(c['name'] for c in low[:5])} 입니다. 어느 것을 얼마나 발주하면 좋을지 설명해 주세요.",
            }
        )

    # 3) 저회전에 묶인 재고 자산
    dead = sum(c["price"] * c["stock"] for c in idle)
    if dead > 0:
        names = ", ".join(c["name"] for c in idle[:3])
        out.append(
            {
                "level": "warn",
                "head": "재고 조정",
                "title": f"저회전 품목에 묶인 재고 자산 {round(dead):,}원",
                "detail": f"{names} 처럼 나가지 않는데 값이 큰 품목입니다. 값을 내리거나 재고를 줄일 자리입니다.",
                "ask": f"저회전 품목에 재고 자산 {round(dead):,}원이 묶여 있습니다({names} 등). 값을 내릴지 재고를 줄일지, 무엇부터 손볼지 설명해 주세요.",
            }
        )

    # 4) 품목군 편중
    skewed = [s for s in skew if s["skewed"]]
    if skewed:
        top = skewed[0]
        out.append(
            {
                "level": "info",
                "head": "구성",
                "title": f"{CATEGORY_KO.get(top['category'], top['category'])} 등 {len(skewed)}개 품목군이 편중",
                "detail": f"{CATEGORY_KO.get(top['category'], top['category'])}는 {top['kinds']}종 가운데 {top['used']}종만 쓰이고 상위 두 종이 {round(top['top2_share'] * 100)}%입니다.",
                "ask": f"{CATEGORY_KO.get(top['category'], top['category'])} 품목군은 {top['kinds']}종 중 {top['used']}종만 팔리고 상위 두 종이 {round(top['top2_share'] * 100)}%를 차지합니다. 왜 이렇게 쏠리는지, 무엇을 해 볼 수 있는지 설명해 주세요.",
            }
        )

    # 5) 재고 자산이 가장 큰 품목군
    if by_category:
        head = by_category[0]
        name = CATEGORY_KO.get(head["category"], head["category"])
        out.append(
            {
                "level": "info",
                "head": "재고 자산",
                "title": f"{name}에 재고 자산이 가장 많음",
                "detail": f"{name} 재고 자산 {head['stock_value']:,}원, 같은 기간 판매 {head['sold']:,}개입니다.",
                "ask": f"{name} 품목군은 재고 자산 {head['stock_value']:,}원에 판매 {head['sold']:,}개입니다. 재고가 알맞은지, 줄일지 늘릴지 설명해 주세요.",
            }
        )

    # 6) 취급 폭
    if kinds and used / kinds < 0.1:
        out.append(
            {
                "level": "info",
                "head": "취급",
                "title": f"취급 {kinds:,}종 가운데 {used:,}종만 판매",
                "detail": "대부분이 한 번도 나가지 않았습니다. 추천 후보에 들지 못한 것인지 함께 볼 자리입니다.",
                "ask": f"취급 {kinds:,}종 중 {used:,}종만 팔렸습니다. 나머지가 왜 안 나가는지, 무엇부터 정리할지 설명해 주세요.",
            }
        )
    return out


# 판매 분석 에이전트. 판매 통계(-1)와 섞이지 않게 -2 를 쓴다.
MERCH_CHAT_ID = -2

_MERCH_CHAT_RULE = """너는 재고와 상품 구성을 함께 보는 유통 MD 동료다.
관리자가 판매 분석 화면을 두고 묻는 말에 답한다.
- 주어진 숫자에서만 가져온다. 없는 것을 지어내지 않는다.
- 할 일을 분명히 말한다: 발주, 재고 줄이기, 값 조정, 취급 중단 가운데 무엇인지.
- 용어는 유통 실무어를 쓴다: 고회전·저회전, 결품, 재고 자산, 발주, 회전율.
- 매입가·납기·창고비 자료는 없다. 물으면 "그 자료는 없습니다" 라고 말한다.
- 정하지 말고 권한다. '~해 볼 수 있습니다', '~이 먼저입니다' 로 말한다.
- 짧게, 한국어로. 길어도 대여섯 줄."""


def merch_chat(db, limit: int = 40) -> list[dict]:
    """판매 분석 화면에서 주고받은 말."""
    rows = store.rows(
        db.execute(
            """SELECT chat_id, role, body, said_by, said_at
                FROM admin_consultation_chat WHERE consultation_id = ?
                ORDER BY chat_id DESC LIMIT ?""",
            (MERCH_CHAT_ID, limit),
        )
    )
    return list(reversed(rows))


def ask_about_merch(db, staff: dict, question: str, period: str = "all") -> list[dict]:
    """재고·상품 구성을 두고 묻는 말에 AI 가 답한다. 물을 때만 부른다."""
    question = (question or "").strip()[:1000]
    if not question:
        raise Invalid("물어볼 말을 적어 주세요.")
    if llm.provider() != "openai":
        raise llm.AgentModelError(
            "AI 가 꺼져 있습니다. .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER 를 openai 로 두세요."
        )

    board = merchandising(db, staff, period if period in MARKET_DAYS else "all")
    cards = {g["key"]: g["cards"] for g in board["groups"]}

    def brief(key: str, many: int = 8) -> list[dict]:
        return [
            {
                "품목": c["name"],
                "품목군": CATEGORY_KO.get(c["category"], c["category"]),
                "판매가": c["price"],
                "재고": c["stock"],
                "판매": c["sold"],
            }
            for c in cards.get(key, [])[:many]
        ]

    payload = {
        "보는_기간": board["period"],
        "요약": board["summary"],
        "결품_기준_재고": board["low_stock_line"],
        "품목군별_판매와_재고": [
            {
                "품목군": CATEGORY_KO.get(c["category"], c["category"]),
                "취급_종수": c["kinds"],
                "판매_수량": c["sold"],
                "판매_금액": c["revenue"],
                "재고_수량": c["stock"],
                "재고_자산": c["stock_value"],
                "결품_임박_종수": c["short"],
            }
            for c in board["by_category"]
        ],
        "고회전_품목": brief("best"),
        "저회전_품목": brief("idle"),
        "결품_임박_품목": brief("low"),
        "중점_관리_품목": brief("focus"),
        "지금_눈에_띄는_것": [a["title"] for a in board["advice"]],
        "지금까지_주고받은_말": [
            {"누가": c["role"], "말": str(c["body"])[:400]} for c in merch_chat(db, limit=12)
        ],
        "관리자_질문": question,
    }

    result, by = llm.structured(
        "merch_chat", _MERCH_CHAT_RULE, payload, _CHAT_SCHEMA, max_tokens=1200
    )
    answer = str(result.get("answer") or "").strip()[:1200] or "답을 만들지 못했습니다."

    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (?, 'staff', ?, ?, ?)""",
            (MERCH_CHAT_ID, question, str(staff.get("display_name") or "")[:50], store.now()),
        )
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (?, 'ai', ?, ?, ?)""",
            (MERCH_CHAT_ID, answer, by[:50], store.now()),
        )
    return merch_chat(db)


def add_focus(db, staff: dict, part_id: int, reason: str, plan: str) -> dict:
    """중점 관리로 확정한다. 에이전트가 추천하고 사람이 누를 때 들어온다."""
    found = store.row(db.execute("SELECT part_id FROM parts WHERE part_id = ?", (part_id,)))
    if found is None:
        raise NotFound("품목을 찾을 수 없습니다.")
    already = store.row(
        db.execute(
            "SELECT focus_id FROM admin_focus_parts WHERE part_id = ? AND removed_at IS NULL",
            (part_id,),
        )
    )
    if already is None:
        with store.transaction(db):
            db.execute(
                """INSERT INTO admin_focus_parts (part_id, reason, plan, added_by, added_at)
                    VALUES (?, ?, ?, ?, ?)""",
                (
                    part_id,
                    (reason or "")[:200],
                    (plan or "")[:50],
                    staff["display_name"],
                    store.now(),
                ),
            )
    return merchandising(db, staff)


def drop_focus(db, staff: dict, part_id: int) -> dict:
    """중점 관리에서 뺀다. 기록은 남긴다."""
    with store.transaction(db):
        db.execute(
            "UPDATE admin_focus_parts SET removed_at = ? WHERE part_id = ? AND removed_at IS NULL",
            (store.now(), part_id),
        )
    return merchandising(db, staff)


# ---------- 판매 통계 에이전트 (2026-12-28 사용자 지시) ----------
#
# AI 에게는 'gpu' 가 아니라 '그래픽카드' 로 준다. center_advice.LABEL 과 같은 표인데,
# 그 모듈이 이 모듈을 불러오므로(순환) 여기에 따로 둔다.
CATEGORY_KO = {
    "cpu": "CPU",
    "motherboard": "메인보드",
    "ram": "메모리",
    "gpu": "그래픽카드",
    "storage": "저장장치",
    "psu": "파워",
    "case": "케이스",
    "cooler": "쿨러",
    "bed": "침대",
    "desk": "책상",
    "chair": "의자",
    "wardrobe": "옷장",
    "sofa": "소파",
    "table": "테이블",
}

# 화면 하나에 대화 하나다. 고객 관리가 consultation_id=0 을 쓰므로 판매는 -1 을 쓴다.
# 표를 새로 만들지 않으려고 같은 표를 나눠 쓴다(미작성 migration 을 더 늘리지 않는다).
SALES_CHAT_ID = -1

_SALES_CHAT_RULE = """너는 판매 숫자를 함께 보는 유통 MD 동료다.
관리자가 판매 통계 화면을 두고 묻는 말에 답한다.
- 주어진 숫자에서만 가져온다. 없는 것을 지어내지 않는다.
- 숫자를 그대로 읊지 말고, 무엇이 눈에 띄는지와 왜 그런지를 말한다.
- 매출은 견적 총액, 품목군 금액은 단가×수량이라 두 값은 원래 다르다. 이것을 오류라 하지 않는다.
- 광고비·경쟁사·시장 자료는 우리에게 없다. 물으면 "그 자료는 없습니다" 라고 말한다.
- 무엇을 하라고 정하지 않는다. 해 볼 만한 것은 '~해 볼 수 있습니다' 로 말한다.
- 보는_화면이 '발주·입고' 면 너는 센터장이 아니라 그 일을 맡은 발주·입고 담당이다.
  거래처·발주 수량·납기·입고 서류·재고 연동을 중심으로 답한다.
- 짧게, 한국어로. 길어도 대여섯 줄."""


def sales_chat(db, limit: int = 40) -> list[dict]:
    """판매 통계 화면에서 주고받은 말."""
    rows = store.rows(
        db.execute(
            """SELECT chat_id, role, body, said_by, said_at
                FROM admin_consultation_chat WHERE consultation_id = ?
                ORDER BY chat_id DESC LIMIT ?""",
            (SALES_CHAT_ID, limit),
        )
    )
    return list(reversed(rows))


def ask_about_sales(db, staff: dict, question: str, period: str = "day") -> list[dict]:
    """관리자가 판매 숫자를 두고 묻는 말에 AI 가 답한다.

    화면에 보이는 숫자를 그대로 자료로 준다. 묻지 않으면 부르지 않으므로,
    화면을 열어 두는 것만으로는 요금이 들지 않는다.
    """
    question = (question or "").strip()[:1000]
    if not question:
        raise Invalid("물어볼 말을 적어 주세요.")
    if llm.provider() != "openai":
        raise llm.AgentModelError(
            "AI 가 꺼져 있습니다. .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER 를 openai 로 두세요."
        )

    stats = sales_stats(db, staff, period if period in PERIODS else "day")
    unit = PERIODS[stats["period"]][1]
    payload = {
        "오늘": today_board(db, staff),
        "보고_있는_기간": f"{unit} 단위 {len(stats['trend'])}칸",
        "기간_요약": stats["summary"],
        "추이": stats["trend"],
        "판매_상위_품목": [
            {
                "품목": t["name"],
                "부품": CATEGORY_KO.get(t["category"], t["category"]),
                "수량": t["sold"],
                "금액": t["revenue"],
            }
            for t in stats["top10"]
        ],
        "품목군별_매출": [
            {
                "품목군": CATEGORY_KO.get(c["category"], c["category"]),
                "금액": c["revenue"],
                "비중": c["ratio"],
            }
            for c in stats["category_share"]
        ],
        "상담수요_대비_판매": [
            {
                "품목군": CATEGORY_KO.get(d["category"], d["category"]),
                "상담_수요": d["demand"],
                "실제_판매": d["sold"],
            }
            for d in stats["demand_vs_sales"]
        ],
        "상담에서_고른_용도": stats["uses"][:10],
        "상담에서_고른_예산": stats["budgets"],
        "지금까지_주고받은_말": [
            {"누가": c["role"], "말": str(c["body"])[:400]} for c in sales_chat(db, limit=12)
        ],
        "관리자_질문": question,
    }

    result, by = llm.structured(
        "sales_chat", _SALES_CHAT_RULE, payload, _CHAT_SCHEMA, max_tokens=1200
    )
    answer = str(result.get("answer") or "").strip()[:1200] or "답을 만들지 못했습니다."

    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (?, 'staff', ?, ?, ?)""",
            (SALES_CHAT_ID, question, str(staff.get("display_name") or "")[:50], store.now()),
        )
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (?, 'ai', ?, ?, ?)""",
            (SALES_CHAT_ID, answer, by[:50], store.now()),
        )
    return sales_chat(db)


def today_board(db, staff: dict) -> dict:
    """판매 통계 맨 위 '오늘 현황' 줄 (2026-12-28 사용자 지시).

    쇼핑몰 어드민의 '오늘 주문 처리 현황' 자리다. 우리 자료에 없는 것(반품 확정,
    관리자 주문, 탈퇴자)은 만들어 내지 않고 실제로 세는 값만 올린다.
    기간 선택과 상관없이 늘 오늘(한국시간) 치라 주소를 따로 둔다.
    """
    today = kst_day_start()
    orders, revenue = daily_payments(db, today)
    orders_before, revenue_before = daily_payments(db, kst_day_start(1))
    bounds = (_iso(today), _iso(today + timedelta(days=1)))
    one = lambda sql, args=bounds: int(store.row(db.execute(sql, args))["n"])  # noqa: E731
    return {
        "date": (datetime.now(UTC) + KST).strftime("%Y-%m-%d"),
        "revenue": revenue,
        "orders": orders,
        # 어제 같은 시각까지가 아니라 어제 하루 전체다. 늘고 줄었는지만 본다
        "revenue_before": revenue_before,
        "orders_before": orders_before,
        "consultations": one(
            "SELECT COUNT(*) AS n FROM consultations WHERE created_at >= ? AND created_at < ?"
        ),
        # 교환·반품·환불처럼 되돌리는 요청. 팀 표가 아니라 어드민 분류(ISSUE)를 센다
        "issues": one(
            """SELECT COUNT(*) AS n FROM admin_tickets
                WHERE type = 'ISSUE' AND created_at >= ? AND created_at < ?"""
        ),
        "joined": one("SELECT COUNT(*) AS n FROM users WHERE created_at >= ? AND created_at < ?"),
        "customers": one("SELECT COUNT(*) AS n FROM users", ()),
        # 고객 관리에서 '판매 관리에 넘기기' 한 것 중 아직 처리하지 않은 것
        "handoffs": one(
            """SELECT COUNT(*) AS n FROM admin_customer_handoffs
                WHERE target = 'SALES' AND done_at IS NULL""",
            (),
        ),
    }


def sales_calendar(db, staff: dict, month: str = "", date: str = "") -> dict:
    """일별 구매 현황 달력과, 고른 날 하루의 구매 목록 (2026-12-28 사용자 지시).

    쇼핑몰 어드민의 '일별 주문 현황' 자리다. month 는 'YYYY-MM', date 는 'YYYY-MM-DD'.
    비면 이번 달, 오늘이다. 날짜는 모두 한국시간으로 센다.
    """
    today_kst = (datetime.now(UTC) + KST).strftime("%Y-%m-%d")
    month = month if len(month) == 7 and month[4] == "-" else today_kst[:7]
    picked = date if len(date) == 10 and date[:7] == month else ""
    try:
        year, mon = int(month[:4]), int(month[5:7])
        first = datetime(year, mon, 1, tzinfo=UTC) - KST
    except ValueError as bad:
        raise Invalid("달은 2026-12 꼴로 적어 주세요.") from bad
    next_first = datetime(year + (mon == 12), (mon % 12) + 1, 1, tzinfo=UTC) - KST

    rows = _payment_rows(
        db,
        "q.quote_id, q.user_id, q.paid_at, q.total_amount",
        "WHERE q.paid_at >= ? AND q.paid_at < ?",
        (_iso(first), _iso(next_first)),
    )
    by_day: dict[str, dict] = {}
    for row in rows:
        day = by_day.setdefault(_kst_date(row["paid_at"]), {"date": "", "orders": 0, "revenue": 0})
        day["orders"] += 1
        day["revenue"] += round(row["total_amount"])
    for key, day in by_day.items():
        day["date"] = key

    # 고른 날 하루치는 품목까지 읽어 한 줄 요약을 만든다. 하루면 양이 적다.
    rows_of_day: list[dict] = []
    if picked:
        start = datetime.fromisoformat(f"{picked}T00:00:00+00:00") - KST
        quotes = _paid_quotes(
            db,
            "WHERE q.paid_at >= ? AND q.paid_at < ?",
            (_iso(start), _iso(start + timedelta(days=1))),
        )
        names = {}
        if quotes:
            marks = ",".join("?" * len({q["user_id"] for q in quotes}))
            ids = list({q["user_id"] for q in quotes})
            names = {
                r["user_id"]: r["display_name"]
                for r in store.rows(
                    db.execute(
                        f"SELECT user_id, display_name FROM users WHERE user_id IN ({marks})", ids
                    )
                )
            }
        for quote in quotes[:100]:
            items = quote["items"]
            first_name = items[0]["name"] if items else "품목 없음"
            rows_of_day.append(
                {
                    "quote_id": quote["quote_id"],
                    "reference": str(quote["payment_reference"] or "")[:20],
                    "customer": names.get(quote["user_id"]) or f"고객 {quote['user_id']}",
                    "summary": first_name
                    if len(items) <= 1
                    else f"{first_name} 외 {len(items) - 1}건",
                    "amount": quote["total_amount"],
                    "paid_at": quote["paid_at"],
                }
            )
    return {
        "month": month,
        "today": today_kst,
        "date": picked,
        "days": sorted(by_day.values(), key=lambda d: d["date"]),
        "month_total": {
            "orders": sum(d["orders"] for d in by_day.values()),
            "revenue": sum(d["revenue"] for d in by_day.values()),
        },
        "rows": rows_of_day,
    }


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
    storefront = store.current_storefront()
    demand, uses, budgets = Counter(), Counter(), Counter()
    for consult in consults:
        requirements = store.loads(consult["requirements"], {})
        messages = said[consult["consultation_id"]]
        demand.update(wanted_categories(storefront, requirements, messages))
        # 시연 자료는 상담 제목에 용도가 있다. 팀 자료의 제목은 "PC 상담", "가구 상담"이라 걸리지 않는다
        uses.update(wanted_uses(storefront, requirements, [consult["purpose"], *messages]))
        budget = budget_of(requirements, messages)
        if budget:
            budgets[budget_band(storefront, budget)] += 1
    sold_count = Counter()
    for item in items:
        sold_count[item["category"]] += item["quantity"]
    categories = sorted(set(demand) | set(sold_count), key=lambda c: -(demand[c] + sold_count[c]))
    demand_vs_sales = [
        {"category": c, "demand": demand[c], "sold": sold_count[c]} for c in categories
    ]
    converted = _converted_count(consults, quotes)
    total_revenue = sum(q["total_amount"] for q in quotes)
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
        # PC는 용도, 가구는 공간. 상담 하나에 여러 개일 수 있다
        "uses": [{"label": name, "count": n} for name, n in uses.most_common()],
        "budgets": [
            {"label": band, "count": budgets[band]}
            for band in budget_bands(storefront)
            if budgets[band]
        ],
    }


# ---------- 상담·이슈 (칸반) ----------

_TICKET_SELECT = f"""
    SELECT t.ticket_id, t.type, t.status, t.priority, t.title, t.suggestion, t.evidence, t.classified_by,
           t.created_at, t.closed_at, t.assignee_staff_id AS assignee_id, a.display_name AS assignee_name,
           t.department_code, d.name AS department_name,
           t.user_id, u.display_name AS customer, {customer_status_sql(store.now())} AS customer_status, t.handoff_id
    FROM admin_tickets t
    LEFT JOIN admin_staff a ON a.staff_id = t.assignee_staff_id
    LEFT JOIN admin_departments d ON d.code = t.department_code
    LEFT JOIN users u ON u.user_id = t.user_id
"""


# 상담 상태를 자료로 다시 판정한다 (2026-12-27, 12-28 다시 나눔).
#
# 왜: 고객이 상담을 끝낼 길이 "상담 완료" 버튼 하나뿐이고 그마저 조건이 맞아야 보여서,
# 그냥 떠난 상담이 모두 팀 표에 active 로 남는다. 그래서 어드민은 "진행 중"이라 부르지
# 않고, 가진 자료로 아래처럼 다시 판정한다. 팀 표는 읽기만 한다.
#
#   purchased 구매 완료   견적을 받고 결제까지 간 것
#   quoted    견적 완료   견적은 냈으나 결제 기록이 없는 것
#   done      종결       팀이 completed 로 적었거나 어드민이 COMPLETED 로 닫음
#   live      응대 중     마지막 말이 1시간 안
#   stalled   재상담 필요  말이 오가다 1시간 넘게 멈춘 것
#   unanswered 미응대     고객이 설문(예산·용도)을 냈는데 대화가 한 줄도 없는 것
#   blank     빈 접수     설문도 대화도 없는 것
#
# 위에서부터 먼저 맞는 것 하나를 고른다.
_LAST_MSG = """(SELECT MAX(m.created_at) FROM messages m
                 WHERE m.consultation_id = c.consultation_id)"""
_HAS_MSG = """EXISTS (SELECT 1 FROM messages m
                       WHERE m.consultation_id = c.consultation_id)"""
# 고객이 상담 첫머리에 채우는 설문. 이것만 있고 대화가 없으면 '미응대'다.
_HAS_SURVEY = "json_extract(c.requirements, '$.survey') IS NOT NULL"
# 1시간. 시각은 '2026-12-27T10:30:00Z' 꼴의 글자라 글자 비교로 충분하다.
_FRESH = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 hour')"
# 결제까지 갔는지 가리는 식 (2026-12-28 고침).
# 앞서 '결제 기록 없음' 으로 본 것은 잘못이었다. 팀 견적(quotes)에는 결제 번호와
# 결제 시각이 다 들어 있고, 팀 DB 의 확정 견적(status='CONFIRMED')은 곧 구매 확정이다.
# 상담 쪽 team_status='quote_confirmed' 81건과 결제된 견적 81건이 1:1 로 맞는다.
# 한 고객이 상담을 여러 번 하므로, 상담이 시작된 뒤의 결제만 그 상담의 것으로 본다.
_IS_PAID = """EXISTS (SELECT 1 FROM quotes pq
                      WHERE pq.user_id = c.user_id
                        AND pq.paid_at IS NOT NULL
                        AND pq.paid_at >= c.created_at)"""


# 상담이 닫혔는지 가리는 식 (2026-12-28 사용자 지시).
# 전에는 '종결'이 하나의 상태라, 종결된 구매 건이 '구매 완료'에 안 보이고 모두
# '종결'에 묻혔다. 이제 종결은 상태가 아니라 줄에 붙는 표시다.
_IS_CLOSED = """(COALESCE(s.status, '') = 'COMPLETED'
                 OR COALESCE(c.team_status, 'active') = 'completed')"""


# 견적서가 나온 상담인지 가리는 식 (2026-12-28 사용자 지시).
# 견적서 발행과 구매가 늘 함께 일어나 '견적서 발행' 탭이 0건으로 보였다. 그래서
# 이 탭은 '견적서가 있는 상담 전부'로 바꾸고, 그 안에서 구매 여부를 고르게 한다.
# 고객 번호로만 이으면 그 고객의 다른 상담까지 걸린다(708건). 팀 쪽에서 견적이
# 확정된 상담만 센다. 상담 81건과 견적 81건이 1:1 로 맞는 기준이다.
_HAS_QUOTE = "COALESCE(c.team_status, 'active') = 'quote_confirmed'"


def _state_sql(fresh: str) -> str:
    """상담 한 줄의 상태를 정하는 CASE 식. 종결은 여기 들어가지 않는다."""
    return f"""CASE
        WHEN COALESCE(c.team_status, 'active') = 'quote_confirmed' AND {_IS_PAID}
            THEN 'purchased'
        WHEN COALESCE(c.team_status, 'active') = 'quote_confirmed' THEN 'quoted'
        WHEN NOT {_HAS_MSG} AND {_HAS_SURVEY} THEN 'unanswered'
        WHEN NOT {_HAS_MSG} THEN 'blank'
        WHEN {_LAST_MSG} >= {fresh} THEN 'live'
        ELSE 'stalled' END"""


def _fresh_mark(db) -> str:
    """'1시간 전' 시각을 DB 종류에 맞게 만든다."""
    return "?" if store.is_mysql_backend(db) else _FRESH


def _fresh_args(db) -> list:
    if not store.is_mysql_backend(db):
        return []
    from datetime import datetime, timedelta

    moment = datetime.now(UTC) - timedelta(hours=1)
    return [moment.strftime("%Y-%m-%dT%H:%M:%SZ")]


# 이슈 표가 쓰는 갈래. 화면에서 골라 볼 때 쓴다 (2026-12-28).
ISSUE_TYPES = ("INQUIRY", "ISSUE", "CLAIM", "ERROR", "SALES")
# 'done'(종결)은 2026-12-28 에 상태에서 빠졌다. 종결은 줄에 붙는 표시로 따로 센다.
STATE_KINDS = ("live", "stalled", "quoted", "purchased", "unanswered", "blank")


def consultations(
    db,
    kind: str = "",
    limit: int = 200,
    since: str = "",
    until: str = "",
    oldest: bool = False,
    # 'priority' 면 급한 것부터. 비면 시각 차례 (2026-12-28 사용자 지시).
    order: str = "",
) -> list[dict]:
    """상담 목록. 고객 관리는 이슈가 아니라 상담 전체를 다룬다 (2026-12-24 사용자 결정).

    kind: "" 전체 / "live" 응대 중 / "stalled" 재상담 필요 / "quoted" 견적 완료 /
          "purchased" 구매 완료 / "done" 종결 / "unanswered" 미응대 /
          "blank" 미작성 / "issue" 이슈가 생긴 것
    since·until: 'YYYY-MM-DD'. 상담이 들어온 날로 거른다. 비면 전체 (2026-12-28).
    oldest: 참이면 오래된 것부터. 기본은 최근 것부터 (2026-12-28).
    """
    mark = _fresh_mark(db)
    state = _state_sql(mark)
    # 정렬 방향. 글자를 SQL 에 직접 넣으므로 둘 중 하나로만 정한다 (값을 받아 쓰지 않는다).
    way = "ASC" if oldest else "DESC"
    args: list = []
    sql = f"""
        SELECT c.consultation_id, c.user_id, c.purpose, c.created_at,
               u.display_name AS customer,
               {state} AS state,
               (SELECT COUNT(*) FROM messages m WHERE m.consultation_id = c.consultation_id) AS messages,
               {_LAST_MSG} AS last_at,
               (SELECT COUNT(*) FROM quotes q WHERE q.user_id = c.user_id) AS quotes,
               (SELECT MIN(t.ticket_id) FROM admin_tickets t
                 WHERE t.consultation_id = c.consultation_id) AS ticket_id,
               -- 목록 줄에 붙일 꼬리표 (2026-12-28 사용자 요청).
               -- 이슈가 여럿이면 가장 먼저 들어온 것 하나만 보인다.
               (SELECT t.type FROM admin_tickets t
                 WHERE t.consultation_id = c.consultation_id
                 ORDER BY t.ticket_id LIMIT 1) AS issue_type,
               (SELECT t.status FROM admin_tickets t
                 WHERE t.consultation_id = c.consultation_id
                 ORDER BY t.ticket_id LIMIT 1) AS issue_step,
               (SELECT t.priority FROM admin_tickets t
                 WHERE t.consultation_id = c.consultation_id
                 ORDER BY t.ticket_id LIMIT 1) AS issue_level,
               -- 사전에 걸린 것만 '욕설'. 분류기만 걸린 것은 '말 검토'로 따로 센다.
               EXISTS (SELECT 1 FROM admin_abuse_flags f
                       WHERE f.consultation_id = c.consultation_id
                         AND f.kind = 'PROFANITY') AS abusive,
               {_IS_CLOSED} AS closed,
               EXISTS (SELECT 1 FROM admin_abuse_flags f
                       WHERE f.consultation_id = c.consultation_id
                         AND f.kind = 'MANUAL') AS rude
          FROM consultations c
          LEFT JOIN users u ON u.user_id = c.user_id
          LEFT JOIN admin_consultation_status s ON s.consultation_id = c.consultation_id
    """
    args += _fresh_args(db)
    sql += " WHERE 1 = 1"
    if kind.startswith("issue"):
        sql += """ AND EXISTS (SELECT 1 FROM admin_tickets t
                                WHERE t.consultation_id = c.consultation_id)"""
        # 'issue:CLAIM' 처럼 갈래를 붙이면 그 갈래만 (2026-12-28 사용자 지시).
        want = kind.split(":", 1)[1] if ":" in kind else ""
        if want in ISSUE_TYPES:
            sql += """ AND EXISTS (SELECT 1 FROM admin_tickets t2
                                    WHERE t2.consultation_id = c.consultation_id
                                      AND t2.type = ?)"""
            args.append(want)
        elif want == "ABUSE":
            # 욕설은 이슈 갈래가 아니라 따로 검사해 남긴 것이다.
            sql += """ AND EXISTS (SELECT 1 FROM admin_abuse_flags f2
                                    WHERE f2.consultation_id = c.consultation_id
                                      AND f2.kind = 'PROFANITY')"""
    elif kind == "today":
        # 오늘 들어온 상담. 위 숫자 칸의 '오늘 상담' 과 같은 수다 (2026-12-28 사용자 지시).
        sql += " AND c.created_at >= ?"
        args.append(store.now()[:10] + "T00:00:00Z")
    elif kind.startswith("quote"):
        # 견적서가 나온 상담. 'quote:BOUGHT' 는 구매까지, 'quote:NOT' 은 구매 전 (2026-12-28).
        sql += f" AND {_HAS_QUOTE}"
        want = kind.split(":", 1)[1] if ":" in kind else ""
        if want == "BOUGHT":
            sql += f" AND {_IS_PAID}"
        elif want == "NOT":
            sql += f" AND NOT {_IS_PAID}"
    elif kind == "done":
        # 종결은 상태가 아니라 표시다. 이 탭은 닫힌 상담을 모아 본다 (2026-12-28).
        sql += f" AND {_IS_CLOSED}"
    elif kind in STATE_KINDS:
        # 이슈가 생긴 상담은 이슈 탭에서만 본다 (2026-12-28 사용자 지시).
        # 그러지 않으면 욕설이 걸린 상담이 '견적 완료'에 그대로 남는다.
        sql += f""" AND {state} = ?
                     AND NOT EXISTS (SELECT 1 FROM admin_tickets t3
                                      WHERE t3.consultation_id = c.consultation_id)"""
        args += _fresh_args(db)
        args.append(kind)
    # 상담이 들어온 날로 거른다. created_at 은 '2026-12-28T…' 꼴이라 글자 비교로 충분하다.
    if since:
        sql += " AND c.created_at >= ?"
        args.append(f"{since[:10]}T00:00:00Z")
    if until:
        sql += " AND c.created_at <= ?"
        args.append(f"{until[:10]}T23:59:59Z")
    if order == "suggest":
        # 추천 차례 (2026-12-28 사용자 지시). 상담 관리 에이전트가 이미 남긴 판단을
        # 점수로 쓴다. 목록을 볼 때마다 LLM 을 부르지 않으므로 요금이 들지 않는다.
        # 점수가 높을수록 위로 온다.
        #   이슈 우선순위(분류기가 매김)  급함 40 · 높음 25 · 보통 10
        #   말 검토(분류기만 걸린 것)                        15
        #   견적서는 나왔는데 구매 전 (놓치면 매출 손실)      30
        #   아직 안 끝난 이슈                                 20
        #   고객이 말을 걸었는데 답이 없음                    20
        #   오래 기다린 만큼 (하루에 1점, 최대 15)
        sql += f"""
        ORDER BY (
            COALESCE((SELECT MAX(CASE st.priority
                                   WHEN 'URGENT' THEN 40 WHEN 'HIGH' THEN 25
                                   WHEN 'NORMAL' THEN 10 ELSE 0 END)
                        FROM admin_tickets st
                       WHERE st.consultation_id = c.consultation_id), 0)
          + CASE WHEN EXISTS (SELECT 1 FROM admin_abuse_flags sf
                               WHERE sf.consultation_id = c.consultation_id
                                 AND sf.kind = 'MANUAL') THEN 15 ELSE 0 END
          + CASE WHEN {_HAS_QUOTE} AND NOT {_IS_PAID} THEN 30 ELSE 0 END
          + CASE WHEN EXISTS (SELECT 1 FROM admin_tickets ot
                               WHERE ot.consultation_id = c.consultation_id
                                 AND ot.status <> 'DONE') THEN 20 ELSE 0 END
          + CASE WHEN {_HAS_MSG} AND NOT EXISTS (
                     SELECT 1 FROM messages am
                      WHERE am.consultation_id = c.consultation_id
                        AND am.role <> 'user') THEN 20 ELSE 0 END
          + MIN(15, CAST((julianday('now') - julianday(c.created_at)) AS INTEGER))
        ) DESC, {_LAST_MSG} DESC, c.consultation_id DESC LIMIT ?"""
    elif order == "priority":
        # 급한 것부터 (2026-12-28 사용자 지시). 욕설 → 급한 이슈 → 높은 이슈 →
        # 아직 안 끝난 이슈 → 최근 순. 같은 급이면 최근 것이 위로 온다.
        sql += f"""
        ORDER BY EXISTS (SELECT 1 FROM admin_abuse_flags pf
                          WHERE pf.consultation_id = c.consultation_id
                            AND pf.kind = 'PROFANITY') DESC,
                 (SELECT MIN(CASE pt.priority
                               WHEN 'URGENT' THEN 1 WHEN 'HIGH' THEN 2
                               WHEN 'NORMAL' THEN 3 ELSE 4 END)
                    FROM admin_tickets pt
                   WHERE pt.consultation_id = c.consultation_id) ASC,
                 ({_LAST_MSG} IS NOT NULL) DESC, {_LAST_MSG} DESC,
                 c.created_at DESC, c.consultation_id DESC LIMIT ?"""
    else:
        # 말이 오간 상담을 먼저, 그 안에서 최근 것부터
        sql += f"""
        ORDER BY ({_LAST_MSG} IS NOT NULL) DESC, {_LAST_MSG} {way},
                 c.created_at {way}, c.consultation_id {way} LIMIT ?"""
    args += _fresh_args(db) * 0  # ORDER BY 의 _LAST_MSG 에는 값이 들어가지 않는다
    args.append(max(1, min(int(limit), 500)))
    return store.rows(db.execute(sql, args))


def consultation_counts(db, since: str = "", until: str = "") -> dict:
    """탭에 붙일 수치. 목록과 같은 기준·같은 기간으로 센다."""
    mark = _fresh_mark(db)
    state = _state_sql(mark)
    where = ""
    span: list = []
    if since:
        where += " AND c.created_at >= ?"
        span.append(f"{since[:10]}T00:00:00Z")
    if until:
        where += " AND c.created_at <= ?"
        span.append(f"{until[:10]}T23:59:59Z")

    found = store.rows(
        db.execute(
            f"""SELECT {state} AS state, COUNT(*) AS n
                  FROM consultations c
                  LEFT JOIN admin_consultation_status s ON s.consultation_id = c.consultation_id
                 WHERE NOT EXISTS (SELECT 1 FROM admin_tickets t3
                                    WHERE t3.consultation_id = c.consultation_id){where}
                 GROUP BY {state}""",
            [*_fresh_args(db), *span, *_fresh_args(db)],
        )
    )
    counts = {k: 0 for k in STATE_KINDS}
    for row in found:
        if row["state"] in counts:
            counts[row["state"]] = int(row["n"])
    issue = int(
        store.row(
            db.execute(
                f"""SELECT COUNT(*) AS n FROM consultations c
                     WHERE EXISTS (SELECT 1 FROM admin_tickets t
                                    WHERE t.consultation_id = c.consultation_id){where}""",
                span,
            )
        )["n"]
    )
    counts["issue"] = issue
    # 이슈 갈래별 수. 이슈 탭 안에서 골라 볼 때 쓴다 (2026-12-28).
    by_type = {
        row["type"]: int(row["n"])
        for row in store.rows(
            db.execute(
                f"""SELECT t.type, COUNT(DISTINCT c.consultation_id) AS n
                      FROM consultations c
                      JOIN admin_tickets t ON t.consultation_id = c.consultation_id
                     WHERE 1 = 1{where}
                     GROUP BY t.type""",
                span,
            )
        )
    }
    for name in ISSUE_TYPES:
        counts[f"issue:{name}"] = by_type.get(name, 0)
    counts["issue:ABUSE"] = int(
        store.row(
            db.execute(
                f"""SELECT COUNT(DISTINCT c.consultation_id) AS n
                      FROM consultations c
                      JOIN admin_abuse_flags f ON f.consultation_id = c.consultation_id
                     WHERE f.kind = 'PROFANITY'{where}""",
                span,
            )
        )["n"]
    )
    # 상태별 수는 이슈를 뺀 것이므로, 전체는 이슈를 다시 더해야 맞다.
    # 종결은 상태가 아니라 표시이므로 따로 센다. 전체에는 더하지 않는다 (겹친다).
    counts["done"] = int(
        store.row(
            db.execute(
                f"""SELECT COUNT(*) AS n FROM consultations c
                      LEFT JOIN admin_consultation_status s
                             ON s.consultation_id = c.consultation_id
                     WHERE {_IS_CLOSED}{where}""",
                span,
            )
        )["n"]
    )
    # 견적서가 나온 상담 수와, 그 안에서 구매까지 간 수 (2026-12-28).
    for key, cond in (
        ("quote", "1 = 1"),
        ("quote:BOUGHT", _IS_PAID),
        ("quote:NOT", f"NOT {_IS_PAID}"),
    ):
        counts[key] = int(
            store.row(
                db.execute(
                    f"""SELECT COUNT(*) AS n FROM consultations c
                         WHERE {_HAS_QUOTE} AND {cond}{where}""",
                    span,
                )
            )["n"]
        )
    counts["all"] = sum(counts[k] for k in STATE_KINDS) + issue
    # '오늘 들어온 상담'은 기간 고르기와 상관없이 늘 오늘 수다 (2026-12-28 사용자 요청).
    counts["today"] = int(
        store.row(
            db.execute(
                "SELECT COUNT(*) AS n FROM consultations c WHERE c.created_at >= ?",
                (store.now()[:10] + "T00:00:00Z",),
            )
        )["n"]
    )
    return counts


# --- 상담 하나를 깊게 보는 칸 (2026-12-28) -------------------------------------
# 센터장 화면은 승인·반려·차단 같은 결재를 맡는다. 여기는 상담 하나를 두고
# 설문·지난 상담·재연락·메모를 다룬다.


def consultation_detail(db, consultation_id: int) -> dict:
    """상담 한 건의 자세한 칸: 설문, 이 고객의 지난 상담, 재연락, 메모 이력."""
    # 상담을 열 때 고객 말을 검사한다. 이미 본 말은 건너뛰어 두 번 세지 않는다
    # (2026-12-28: 사전은 있었지만 팀 대화에 한 번도 돌지 않아 아무것도 안 떴다).
    scan_abuse(db, consultation_id)
    head = store.row(
        db.execute(
            """SELECT c.consultation_id, c.user_id, c.purpose, c.created_at,
                      c.requirements, u.display_name AS customer
                 FROM consultations c
                 LEFT JOIN users u ON u.user_id = c.user_id
                WHERE c.consultation_id = ?""",
            (consultation_id,),
        )
    )
    if not head:
        return {}

    mark = _fresh_mark(db)
    state = _state_sql(mark)
    past = store.rows(
        db.execute(
            f"""SELECT c.consultation_id, c.purpose, c.created_at, {state} AS state,
                       (SELECT COUNT(*) FROM messages m
                         WHERE m.consultation_id = c.consultation_id) AS messages
                  FROM consultations c
                  LEFT JOIN admin_consultation_status s
                         ON s.consultation_id = c.consultation_id
                 WHERE c.user_id = ? AND c.consultation_id <> ?
                 ORDER BY c.created_at DESC, c.consultation_id DESC
                 LIMIT 20""",
            [*_fresh_args(db), head["user_id"], consultation_id],
        )
    )
    return {
        "consultation_id": head["consultation_id"],
        "customer": head.get("customer") or "",
        "survey": _survey_rows(head.get("requirements")),
        "past": past,
        "followup": followup_of(db, consultation_id),
        "notes": notes_of(db, consultation_id),
        "analysis": analysis_of(db, consultation_id),
        # 견적서가 발행된 상담은 설문 말고 견적서도 보여 준다 (2026-12-28).
        "quote": quote_of(db, consultation_id),
        "chat": chat_of(db, consultation_id),
    }


# 설문 칸 이름과 값을 사람 말로 바꾼다 (2026-12-28).
# 실제 팀 자료에 쓰인 값만 적었다. 목록에 없는 값은 적힌 그대로 보여 준다.
_SURVEY_LABELS = {
    "mode": "상담 종류",
    "budget": "예산",
    "purposes": "쓸 곳",
    "problems": "지금 불편한 점",
    "problemNote": "고객이 적은 말",
    "frameRate": "목표 프레임",
    "resolution": "해상도",
    "workScale": "작업 크기",
    "owned": "가진 부품",
}
_SURVEY_VALUES = {
    "new": "새로 맞춤",
    "upgrade": "업그레이드",
    "replacement": "바꿔 달기",
    "gaming": "게임",
    "video": "영상 편집",
    "image": "사진·그림",
    "other": "그 밖",
    "basic": "가벼운 작업",
    "large": "무거운 작업",
    "fhd": "FHD",
    "qhd": "QHD",
    "4k": "4K",
    "storage": "저장 공간",
    "heat": "발열",
    "noise": "소음",
}


def _survey_word(value: str) -> str:
    """설문 값 하나를 사람 말로. 모르는 값은 그대로 둔다."""
    return _SURVEY_VALUES.get(value, value)


def _survey_rows(raw) -> list[dict]:
    """고객이 상담 첫머리에 채운 설문을 보여 줄 줄로 바꾼다."""
    import json

    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError, TypeError:
        return []
    survey = (data or {}).get("survey")
    if not isinstance(survey, dict):
        return []

    rows: list[dict] = []
    for key, value in survey.items():
        if key.startswith("_") or value in (None, "", [], {}):
            continue
        if key == "budget" and isinstance(value, (int, float)):
            shown = f"{int(value):,}원"
        elif isinstance(value, list):
            shown = ", ".join(_survey_word(str(v)) for v in value)
        elif isinstance(value, dict):
            shown = ", ".join(f"{_survey_word(k)} {v}" for k, v in value.items())
        else:
            shown = _survey_word(str(value))
        rows.append({"label": _SURVEY_LABELS.get(key, key), "value": shown})
    return rows


def followup_of(db, consultation_id: int) -> dict | None:
    """이 상담에 잡아 둔 재연락. 없으면 None."""
    return (
        store.row(
            db.execute(
                """SELECT consultation_id, due_on, reason, done_at, updated_by, updated_at
                     FROM admin_consultation_followup WHERE consultation_id = ?""",
                (consultation_id,),
            )
        )
        or None
    )


def set_followup(db, staff: dict, consultation_id: int, due_on: str, reason: str) -> dict:
    """재연락 날짜를 잡거나 고친다. due_on 이 비면 지운다."""
    who = str(staff.get("display_name") or "")[:50]
    now = store.now()
    with store.transaction(db):
        if not due_on:
            db.execute(
                "DELETE FROM admin_consultation_followup WHERE consultation_id = ?",
                (consultation_id,),
            )
            return {}
        db.execute(
            """INSERT INTO admin_consultation_followup
                 (consultation_id, due_on, reason, done_at, updated_by, updated_at)
               VALUES (?, ?, ?, NULL, ?, ?)
               ON CONFLICT(consultation_id) DO UPDATE SET
                 due_on = excluded.due_on, reason = excluded.reason,
                 updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
            (consultation_id, due_on[:10], reason[:500], who, now),
        )
    return followup_of(db, consultation_id) or {}


def finish_followup(db, consultation_id: int) -> dict:
    """재연락을 마쳤다고 표시한다."""
    with store.transaction(db):
        db.execute(
            "UPDATE admin_consultation_followup SET done_at = ? WHERE consultation_id = ?",
            (store.now(), consultation_id),
        )
    return followup_of(db, consultation_id) or {}


def notes_of(db, consultation_id: int) -> list[dict]:
    """이 상담에 쌓인 메모. 최근 것부터."""
    return store.rows(
        db.execute(
            """SELECT note_id, body, written_by, written_at
                 FROM admin_consultation_notes
                WHERE consultation_id = ?
                ORDER BY note_id DESC LIMIT 100""",
            (consultation_id,),
        )
    )


def add_note(db, staff: dict, consultation_id: int, body: str) -> list[dict]:
    """메모를 한 줄 쌓는다. 앞의 메모를 덮어쓰지 않는다."""
    text = body.strip()
    if not text:
        return notes_of(db, consultation_id)
    who = str(staff.get("display_name") or "")[:50]
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_notes
                 (consultation_id, body, written_by, written_at) VALUES (?, ?, ?, ?)""",
            (consultation_id, text[:2000], who, store.now()),
        )
    return notes_of(db, consultation_id)


# --- 상담 하나를 AI 로 분석하기 (2026-12-28) -----------------------------------
# 왜: "이 고객은 왜 견적만 받고 샀는지/못 샀는지"를 사람이 일일이 읽지 않고 보기 위해서다.
# 요금이 드니 직원이 버튼을 눌렀을 때만 부르고, 결과는 표에 남겨 다시 부르지 않는다.
# 켜는 법: .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER=openai. 기본값은 local 이라 꺼져 있다.

_ANALYSIS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "reasons", "next_steps"],
    "properties": {
        "verdict": {"type": "string", "maxLength": 200},
        "reasons": {
            "type": "array",
            "maxItems": 4,
            "items": {"type": "string", "maxLength": 200},
        },
        "next_steps": {
            "type": "array",
            "maxItems": 4,
            "items": {"type": "string", "maxLength": 200},
        },
    },
}

_ANALYSIS_RULE = """너는 PC·가구 견적 상담을 돌아보는 고객센터 분석가다.
주어진 상담 하나만 보고, 이 고객이 왜 이 상태에 머물렀는지 적어라.
- verdict: 한 문장 결론. 예) "예산 안에서 그래픽카드를 못 정해 멈췄다".
- reasons: 그렇게 본 근거. 반드시 주어진 설문·대화에서 가져온다. 없는 말을 지어내지 않는다.
- next_steps: 직원이 다음에 할 일. 짧은 명령문.
모두 한국어 존댓말이 아닌 평서문으로, 짧게 쓴다. 고객 이름이나 연락처는 쓰지 않는다."""


def analysis_of(db, consultation_id: int) -> dict | None:
    """이미 해 둔 분석. 없으면 None."""
    import json

    found = store.row(
        db.execute(
            """SELECT consultation_id, verdict, reasons, next_steps, model, made_at
                 FROM admin_consultation_analysis WHERE consultation_id = ?""",
            (consultation_id,),
        )
    )
    if not found:
        return None
    for key in ("reasons", "next_steps"):
        try:
            found[key] = json.loads(found[key])
        except ValueError, TypeError:
            found[key] = []
    return found


def analyze_consultation(db, consultation_id: int, *, again: bool = False) -> dict:
    """상담 하나를 분석한다. 이미 있으면 그대로 돌려준다(요금을 아낀다).

    again=True 면 다시 부른다. OPENAI 가 꺼져 있으면 AgentModelError 를 올린다.
    """
    import json

    if not again:
        done = analysis_of(db, consultation_id)
        if done:
            return done

    detail = consultation_detail(db, consultation_id)
    if not detail:
        raise LookupError("상담을 찾을 수 없습니다.")

    talk = store.rows(
        db.execute(
            """SELECT role, content FROM messages
                WHERE consultation_id = ? ORDER BY message_id LIMIT 40""",
            (consultation_id,),
        )
    )
    payload = {
        "설문": {r["label"]: r["value"] for r in detail["survey"]},
        "대화": [{"누가": m["role"], "말": str(m["content"])[:500]} for m in talk],
        "지난_상담_수": len(detail["past"]),
    }

    if llm.provider() != "openai":
        raise llm.AgentModelError(
            "AI 분석이 꺼져 있습니다. .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER 를 openai 로 두세요."
        )
    result, by = llm.structured(
        "consultation_analysis", _ANALYSIS_RULE, payload, _ANALYSIS_SCHEMA, max_tokens=900
    )

    row = {
        "consultation_id": consultation_id,
        "verdict": str(result.get("verdict") or "")[:200],
        "reasons": [str(x)[:200] for x in (result.get("reasons") or [])][:4],
        "next_steps": [str(x)[:200] for x in (result.get("next_steps") or [])][:4],
        "model": by[:80],
        "made_at": store.now(),
    }
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_analysis
                 (consultation_id, verdict, reasons, next_steps, model, made_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(consultation_id) DO UPDATE SET
                 verdict = excluded.verdict, reasons = excluded.reasons,
                 next_steps = excluded.next_steps, model = excluded.model,
                 made_at = excluded.made_at""",
            (
                consultation_id,
                row["verdict"],
                json.dumps(row["reasons"], ensure_ascii=False),
                json.dumps(row["next_steps"], ensure_ascii=False),
                row["model"],
                row["made_at"],
            ),
        )
    return row


# --- 고객 말에서 욕설 찾기 (2026-12-28) ------------------------------------------
# 왜 필요했나: 욕설 사전은 있었지만 팀 대화에는 한 번도 돌지 않아, 화면에 아무것도
# 안 떴다. 상담을 열 때 그 상담의 고객 말만 검사해 표에 남긴다. 사전 찾기라 빠르다.


def scan_abuse(db, consultation_id: int) -> int:
    """이 상담의 고객 말을 검사해 새로 걸린 것을 표에 남긴다. 새로 걸린 수를 돌려준다."""
    seen = {
        row["message_id"]
        for row in store.rows(
            db.execute(
                "SELECT message_id FROM admin_abuse_flags WHERE consultation_id = ?",
                (consultation_id,),
            )
        )
        if row["message_id"] is not None
    }
    said = store.rows(
        db.execute(
            """SELECT m.message_id, m.content, c.user_id
                 FROM messages m
                 JOIN consultations c ON c.consultation_id = m.consultation_id
                WHERE m.consultation_id = ? AND m.role = 'user'
                ORDER BY m.message_id LIMIT 200""",
            (consultation_id,),
        )
    )
    model = abuse._model()
    found = []
    for row in said:
        if row["message_id"] in seen:
            continue
        verdict = abuse.detect(str(row["content"] or ""), model)
        if not verdict.flagged:
            continue
        found.append((row["user_id"], row["message_id"], verdict))

    if not found:
        return 0
    now = store.now()
    with store.transaction(db):
        for user_id, message_id, verdict in found:
            db.execute(
                """INSERT INTO admin_abuse_flags
                     (user_id, consultation_id, message_id, kind, matched_text, score,
                      status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)""",
                (
                    user_id,
                    consultation_id,
                    message_id,
                    # 사전 어근이 확인된 것만 PROFANITY. 분류기만 걸린 것은 MANUAL 로 두어
                    # 사람이 보게 한다. '게이밍' 같은 말이 욕설로 찍히면 안 된다.
                    "PROFANITY" if verdict.confidence == "HIGH" else "MANUAL",
                    # 원문은 남기지 않는다. 가린 글만 둔다 (기존 규칙).
                    verdict.masked[:500],
                    float(verdict.score or 0.0),
                    now,
                ),
            )
        # 욕설이 나온 상담은 이슈로 올린다 (2026-12-28 사용자 지시).
        # 이미 이 상담에 욕설 이슈가 있으면 또 만들지 않는다.
        hard = [v for _, _, v in found if v.confidence == "HIGH"]
        if hard:
            _open_abuse_ticket(db, consultation_id, found[0][0], len(hard), now)
    return len(found)


def _open_abuse_ticket(db, consultation_id: int, user_id, how_many: int, now: str) -> None:
    """욕설 이슈를 연다. 이미 있으면 아무것도 하지 않는다."""
    already = store.row(
        db.execute(
            """SELECT ticket_id FROM admin_tickets
                WHERE consultation_id = ? AND type = 'CLAIM'
                  AND title LIKE '욕설%' LIMIT 1""",
            (consultation_id,),
        )
    )
    if already:
        return
    # 클레임 부서가 아직 없는 DB 도 있다. 그때는 부서를 비워 둔다.
    has_claim = store.row(db.execute("SELECT code FROM admin_departments WHERE code = 'CLAIM'"))
    ticket_id = db.execute(
        """INSERT INTO admin_tickets
             (consultation_id, user_id, type, status, priority, department_code,
              title, suggestion, evidence, classified_by, created_at)
           VALUES (?, ?, 'CLAIM', 'NEW', 'HIGH', ?, ?, ?, '[]', '욕설 검사', ?)""",
        (
            consultation_id,
            user_id,
            "CLAIM" if has_claim else None,
            f"욕설 {how_many}건",
            "고객 말에 욕설이 있습니다. 내용을 확인하고 차단할지 정해 주세요.",
            now,
        ),
    ).lastrowid
    db.execute(
        """INSERT INTO admin_ticket_logs
             (ticket_id, actor_type, actor_name, action, memo, created_at)
           VALUES (?, 'AGENT', '욕설 검사', 'CREATED', ?, ?)""",
        (ticket_id, f"상담 {consultation_id} 에서 욕설 {how_many}건", now),
    )
    events.append(
        db,
        "abuse.flagged",
        f"상담 {consultation_id} 욕설 {how_many}건 — 차단 검토 대상",
        actor="욕설 검사",
        department="CLAIM",
        ref_kind="consultation",
        ref_id=consultation_id,
    )


def scan_all_abuse(db) -> dict:
    """DB 에 있는 모든 상담의 고객 말을 한 번에 검사한다 (2026-12-28 사용자 지시).

    상담을 열어야만 검사가 돌면 안 본 상담은 영영 안 걸린다. 이 함수는 전부 훑는다.
    사전 찾기라 빠르다(고객 말 700여 줄에 0.2초). 이미 본 말은 건너뛴다.
    """
    seen = {
        row["message_id"]
        for row in store.rows(
            db.execute("SELECT message_id FROM admin_abuse_flags WHERE message_id IS NOT NULL")
        )
    }
    said = store.rows(
        db.execute(
            """SELECT m.message_id, m.content, m.consultation_id, c.user_id
                 FROM messages m
                 JOIN consultations c ON c.consultation_id = m.consultation_id
                WHERE m.role = 'user'
                ORDER BY m.message_id"""
        )
    )
    model = abuse._model()
    found: list = []
    for row in said:
        if row["message_id"] in seen:
            continue
        verdict = abuse.detect(str(row["content"] or ""), model)
        if verdict.flagged:
            found.append((row["consultation_id"], row["user_id"], row["message_id"], verdict))

    if not found:
        return {"checked": len(said), "new_flags": 0, "new_tickets": 0}

    now = store.now()
    hard_by_consult: dict = {}
    with store.transaction(db):
        for consultation_id, user_id, message_id, verdict in found:
            db.execute(
                """INSERT INTO admin_abuse_flags
                     (user_id, consultation_id, message_id, kind, matched_text, score,
                      status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)""",
                (
                    user_id,
                    consultation_id,
                    message_id,
                    "PROFANITY" if verdict.confidence == "HIGH" else "MANUAL",
                    verdict.masked[:500],
                    float(verdict.score or 0.0),
                    now,
                ),
            )
            if verdict.confidence == "HIGH":
                hard_by_consult.setdefault(consultation_id, [user_id, 0])
                hard_by_consult[consultation_id][1] += 1
        made = 0
        for consultation_id, (user_id, how_many) in hard_by_consult.items():
            before = store.row(
                db.execute(
                    "SELECT ticket_id FROM admin_tickets WHERE consultation_id = ? LIMIT 1",
                    (consultation_id,),
                )
            )
            _open_abuse_ticket(db, consultation_id, user_id, how_many, now)
            if not before:
                made += 1
    return {"checked": len(said), "new_flags": len(found), "new_tickets": made}


def quote_of(db, consultation_id: int) -> dict | None:
    """이 상담에서 나온 견적서를 돌려준다 (2026-12-28 사용자 지시).

    팀 견적(quotes)에는 상담 번호가 없고 고객 번호만 있다. 한 고객이 상담을 여러 번
    하므로, 상담이 시작된 뒤 가장 먼저 나온 견적을 그 상담의 것으로 본다.
    설문만 보이고 견적서가 안 보이던 것을 고치려고 만들었다.
    """
    head = store.row(
        db.execute(
            """SELECT q.quote_id, q.consultation_type, q.currency, q.total_amount,
                      q.paid_at, q.payment_reference, q.created_at
                 FROM quotes q
                 JOIN consultations c ON c.user_id = q.user_id
                WHERE c.consultation_id = ? AND q.created_at >= c.created_at
                ORDER BY q.created_at, q.quote_id
                LIMIT 1""",
            (consultation_id,),
        )
    )
    if not head:
        return None
    head = dict(head)
    head["items"] = [
        dict(row)
        for row in store.rows(
            db.execute(
                """SELECT part_name_snapshot AS name, quantity, unit_price
                     FROM quote_items WHERE quote_id = ?
                    ORDER BY quote_item_id""",
                (head["quote_id"],),
            )
        )
    ]
    return head


def find_consultations(db, q: str, limit: int = 12) -> list[dict]:
    """고객 아이디나 대화 내용으로 상담을 찾는다 (2026-12-28 사용자 지시).

    에이전트 팝업의 검색창에서 쓴다. 목록(consultations)과 같은 모양을 돌려주므로,
    찾은 줄을 그대로 열 수 있다. 목록은 200건만 가져오기 때문에, 옛 상담은
    같은 모양이 아니면 열리지 않는다.
    """
    q = (q or "").strip()[:60]
    if len(q) < 2:
        return []
    like = f"%{q}%"
    rows = consultations(db, "", limit=5000)
    found = {
        row["consultation_id"]
        for row in store.rows(
            db.execute(
                """SELECT c.consultation_id
                     FROM consultations c
                     LEFT JOIN users u ON u.user_id = c.user_id
                    WHERE u.display_name LIKE ?
                       OR EXISTS (SELECT 1 FROM messages m
                                   WHERE m.consultation_id = c.consultation_id
                                     AND m.content LIKE ?)
                    LIMIT ?""",
                (like, like, limit * 4),
            )
        )
    }
    return [row for row in rows if row["consultation_id"] in found][:limit]


# --- 상담을 두고 AI 와 주고받는 대화 (2026-12-28) ---------------------------------
# 사용자 말 그대로: "메세지를 보내는게 버튼처럼 호출이다".
# 직원이 보내기를 누를 때마다 OpenAI 를 한 번 부른다. 요금이 드니 자동 호출은 없다.

_CHAT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string", "maxLength": 1200}},
}

_CHAT_RULE = """너는 PC·가구 견적 상담을 함께 보는 고객센터 동료다.
직원이 이 상담 하나를 두고 묻는 말에 답한다.
- 주어진 설문·대화·이슈에서만 가져온다. 없는 말을 지어내지 않는다.
- 자료에 없으면 "그건 자료에 없습니다" 라고 분명히 말한다.
- 고객 이름이나 연락처는 쓰지 않는다.
- 짧게, 한국어로. 길어도 대여섯 줄."""


def chat_of(db, consultation_id: int, limit: int = 40) -> list[dict]:
    """이 상담을 두고 오간 말. 오래된 것부터."""
    return store.rows(
        db.execute(
            """SELECT chat_id, role, body, said_by, said_at
                 FROM admin_consultation_chat
                WHERE consultation_id = ? ORDER BY chat_id LIMIT ?""",
            (consultation_id, limit),
        )
    )


def _chat_payload(db, consultation_id: int) -> dict:
    """AI 에게 넘길 이 상담의 자료."""
    detail = consultation_detail(db, consultation_id)
    if not detail:
        raise LookupError("상담을 찾을 수 없습니다.")
    talk = store.rows(
        db.execute(
            """SELECT role, content FROM messages
                WHERE consultation_id = ? ORDER BY message_id LIMIT 40""",
            (consultation_id,),
        )
    )
    issues = store.rows(
        db.execute(
            """SELECT type, status, priority, title FROM admin_tickets
                WHERE consultation_id = ? ORDER BY ticket_id LIMIT 5""",
            (consultation_id,),
        )
    )
    return {
        "설문": {r["label"]: r["value"] for r in detail["survey"]},
        "고객과의_대화": [{"누가": m["role"], "말": str(m["content"])[:500]} for m in talk],
        "이슈": [
            {"갈래": i["type"], "단계": i["status"], "급함": i["priority"], "제목": i["title"]}
            for i in issues
        ],
        "지난_상담_수": len(detail["past"]),
        "직원_메모": [str(n["body"])[:300] for n in detail["notes"][:5]],
    }


def ask_about_consultation(db, staff: dict, consultation_id: int, question: str) -> list[dict]:
    """직원이 보낸 말에 AI 가 답한다. 둘 다 쌓고 전체 대화를 돌려준다."""
    question = (question or "").strip()[:1000]
    if not question:
        raise ValueError("물어볼 말을 적어 주세요.")
    if llm.provider() != "openai":
        raise llm.AgentModelError(
            "AI 분석이 꺼져 있습니다. .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER 를 openai 로 두세요."
        )

    payload = _chat_payload(db, consultation_id)
    payload["지금까지_주고받은_말"] = [
        {"누가": c["role"], "말": str(c["body"])[:400]}
        for c in chat_of(db, consultation_id, limit=12)
    ]
    payload["직원_질문"] = question

    result, by = llm.structured(
        "consultation_chat", _CHAT_RULE, payload, _CHAT_SCHEMA, max_tokens=1200
    )
    answer = str(result.get("answer") or "").strip()[:1200] or "답을 만들지 못했습니다."

    who = str(staff.get("display_name") or "")[:50]
    now = store.now()
    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_chat
                 (consultation_id, role, body, said_by, said_at)
               VALUES (?, 'staff', ?, ?, ?)""",
            (consultation_id, question, who, now),
        )
        db.execute(
            """INSERT INTO admin_consultation_chat
                 (consultation_id, role, body, said_by, said_at)
               VALUES (?, 'ai', ?, ?, ?)""",
            (consultation_id, answer, by[:50], store.now()),
        )
    return chat_of(db, consultation_id)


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
    assignee = changes.get("assignee_id", current["assignee_id"])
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
                raise Invalid("활성 사용자에게만 배정할 수 있습니다.")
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


def _seed_documents(db, staff: dict) -> None:
    """정책 문서가 하나도 없으면 기본 정책 네 가지를 한 번 깐다 (2026-12-30).

    시드는 시연 DB 에만 넣어서, 직접 로그인한 팀 모드에서는 정책 관리가 비어
    보였다. 사람이 지운 뒤에 다시 생기지 않도록 '한 건도 없을 때' 만 깐다.
    """
    import contextlib
    import json

    from app.admin import company_policy_rag
    from app.admin.seed import DOCS

    if not staff.get("staff_id"):
        return
    try:
        docs = json.loads(DOCS.read_text(encoding="utf-8"))["buildwise-demo"]
    except OSError, ValueError, KeyError:
        return
    for doc in docs:
        with store.transaction(db):
            doc_id = db.execute(
                "INSERT INTO admin_documents (title, kind, content, uploaded_by, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (doc["title"], doc["kind"], doc["content"], staff["staff_id"], store.now()),
            ).lastrowid
        # 색인은 선택 — 색인이 안 되어도 문서 자체는 보여야 한다
        with contextlib.suppress(Exception):
            company_policy_rag.index_document(db, doc_id)


def documents(db, staff: dict) -> list[dict]:
    if not db.execute("SELECT 1 FROM admin_documents LIMIT 1").fetchone():
        _seed_documents(db, staff)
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


def read_setting(db, key: str):
    """admin_settings 한 칸의 저장된 값(JSON 글자). 없으면 None."""
    if store.is_mysql_backend(db):
        raw = db.execute(
            "SELECT value FROM admin_settings WHERE company_id=? AND storefront=? AND setting_key=?",
            (store.current_company_id(), store.current_storefront(), key),
        ).fetchone()
    else:
        raw = db.execute(
            "SELECT value FROM admin_settings WHERE setting_key = ?", (key,)
        ).fetchone()
    return raw[0] if raw else None


def write_setting(db, key: str, value: dict, staff: dict) -> None:
    """호출자가 연 트랜잭션 안에서 저장한다."""
    if store.is_mysql_backend(db):
        db.execute(
            """INSERT INTO admin_settings
               (company_id,storefront,setting_key,value,updated_by,updated_at) VALUES(?,?,?,?,?,?)
               ON CONFLICT (company_id,storefront,setting_key) DO UPDATE SET
                 value=excluded.value,updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
            (
                store.current_company_id(),
                store.current_storefront(),
                key,
                store.dumps(value),
                staff["user_id"],
                store.now(),
            ),
        )
        return
    db.execute(
        """INSERT INTO admin_settings (setting_key, value, updated_by, updated_at) VALUES (?, ?, ?, ?)
           ON CONFLICT (setting_key) DO UPDATE SET value = excluded.value, updated_by = excluded.updated_by,
                                                   updated_at = excluded.updated_at""",
        (key, store.dumps(value), staff["user_id"], store.now()),
    )


def policy(db, staff: dict) -> dict:
    return _read_policy(read_setting(db, _POLICY_KEY))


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
        write_setting(db, _POLICY_KEY, current, staff)
        events.append(
            db, "policy.updated", "판매 정책 변경", actor=staff["display_name"], department="SALES"
        )
    return current


# ---------- 직원 ----------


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


# ---------- 센터장 띠 (화면 바닥에서 바로 묻는 곳) ----------
#
# 2026-12-30 사용자 지시: 에이전트를 쓰는 자리를 화면 바닥 띠 하나로 맞춘다.
# 운영 관리 화면들은 부서 에이전트를 따로 만들지 않고 센터장에게 바로 묻는다.
# 센터장 화면의 /chat 은 그대로 두고, 띠 전용 통로만 하나 더 둔다.
CENTER_BAR_CHAT_ID = -3

_CENTER_BAR_RULE = """너는 이 고객센터를 함께 보는 센터장이다.
관리자가 지금 보고 있는 화면을 두고 묻는 말에 답한다.
- 주어진 자료에서만 가져온다. 없는 것을 지어내지 않는다.
- 어느 화면에서 물었는지(보는_화면)를 먼저 헤아려 그 일에 맞게 답한다.
- 숫자를 그대로 읊지 말고, 무엇이 눈에 띄는지와 다음에 무엇을 보면 좋을지 말한다.
- 사람 이름·연락처는 자료에 있는 대로만 쓰고, 없으면 쓰지 않는다.
- 무엇을 하라고 정하지 않는다. 해 볼 만한 것은 '~해 볼 수 있습니다' 로 말한다.
- 보는_화면이 '발주·입고' 면 너는 센터장이 아니라 그 일을 맡은 발주·입고 담당이다.
  거래처·발주 수량·납기·입고 서류·재고 연동을 중심으로 답한다.
- 짧게, 한국어로. 길어도 대여섯 줄."""

# 띠를 띄운 화면 이름. 프런트의 area 값과 같아야 한다.
CENTER_BAR_AREAS = {
    "runs": "운영 관리 › 작업 로그",
    "documents": "운영 관리 › 정책 관리",
    "worktime": "운영 관리 › 업무 설정",
    "home": "기업 홈",
    "orders": "재고 관리 › 발주·입고",
}


def _orders_board(db) -> dict:
    """발주·입고 화면에서 띠가 함께 보는 것 (2026-12-30)."""
    from app.admin.work import inbound as inbound_work
    from app.admin.work import purchase as purchase_work

    shop = store.current_storefront()
    return {
        "입고_작업함": [
            {
                "거래": row["transaction_id"],
                "공급처": row["supplier"],
                "상태": row["status"],
                "품목": row["items"],
                "정상": row["accepted"],
                "건_요약": row["memo"],
            }
            for row in inbound_work.listing(db)[:15]
        ],
        "발주_작업함": [
            {
                "서류": row["doc_no"],
                "종류": "발주서" if row["kind"] == "PO" else "지출결의서",
                "거래처": row["supplier_name"],
                "상태": row["status"],
                "품목": row["items"],
                "금액": row["total"],
            }
            for row in purchase_work.listing(db, shop)[:15]
        ],
        "저장된_거래처": [row["name"] for row in purchase_work.suppliers(db, shop)[:20]],
    }


def center_bar_chat(db, limit: int = 40) -> list[dict]:
    """센터장 띠에서 주고받은 말."""
    rows = store.rows(
        db.execute(
            """SELECT chat_id, role, body, said_by, said_at
                FROM admin_consultation_chat WHERE consultation_id = ?
                ORDER BY chat_id DESC LIMIT ?""",
            (CENTER_BAR_CHAT_ID, limit),
        )
    )
    return list(reversed(rows))


def ask_center_bar(db, staff: dict, question: str, area: str = "") -> list[dict]:
    """화면 바닥 띠에서 센터장에게 묻는다.

    묻지 않으면 AI 를 부르지 않으므로, 띠를 띄워 두는 것만으로는 요금이 들지 않는다.
    """
    question = (question or "").strip()[:4000]
    if not question:
        raise Invalid("물어볼 말을 적어 주세요.")
    if llm.provider() != "openai":
        raise llm.AgentModelError(
            "AI 가 꺼져 있습니다. .env 의 BUILDWISE_ADMIN_AGENT_PROVIDER 를 openai 로 두세요."
        )

    payload = {
        "보는_화면": CENTER_BAR_AREAS.get(area, "어드민"),
        **(_orders_board(db) if area == "orders" else {}),
        "오늘": today_board(db, staff),
        "최근_작업_로그": [
            {"때": e["occurred_at"], "종류": e["type"], "누가": e["actor"], "일": e["message"]}
            for e in events.in_days(db, 7, limit=25)
        ],
        "정책_문서": [
            {"제목": d["title"], "올린_때": d.get("created_at")} for d in documents(db, staff)[:20]
        ],
        "지금까지_주고받은_말": [
            {"누가": c["role"], "말": str(c["body"])[:400]} for c in center_bar_chat(db, limit=12)
        ],
        "관리자_질문": question,
    }

    result, by = llm.structured(
        "center_bar", _CENTER_BAR_RULE, payload, _CHAT_SCHEMA, max_tokens=1200
    )
    answer = str(result.get("answer") or "").strip()[:1200] or "답을 만들지 못했습니다."

    with store.transaction(db):
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (?, 'staff', ?, ?, ?)""",
            (
                CENTER_BAR_CHAT_ID,
                question[:1000],
                str(staff.get("display_name") or "")[:50],
                store.now(),
            ),
        )
        db.execute(
            """INSERT INTO admin_consultation_chat (consultation_id, role, body, said_by, said_at)
                VALUES (?, 'ai', ?, ?, ?)""",
            (CENTER_BAR_CHAT_ID, answer, by[:50], store.now()),
        )
    return center_bar_chat(db)


# ---------- 입고 검수 에이전트 (2026-12-30) ----------

_INBOUND_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "summary", "points"],
    "properties": {
        "verdict": {"type": "string", "enum": ["승인", "일부 승인", "보류", "반려"]},
        "summary": {"type": "string", "maxLength": 500},
        "points": {
            "type": "array",
            "maxItems": 8,
            "items": {"type": "string", "maxLength": 200},
        },
    },
}

_INBOUND_RULE = """너는 입고 서류를 함께 보는 검수 담당이다.
봇이 서류에서 읽어 낸 숫자와 차이 목록을 받아, 관리자가 바로 판단할 수 있게 풀어 준다.
- 숫자를 새로 만들거나 고치지 않는다. 주어진 값만 쓴다.
- 차이가 없으면 그대로 승인을 권한다. 없는 문제를 만들지 않는다.
- 격리·미납·초과는 재고에 들어가지 않는다는 것을 알고 말한다.
- 명세 수량이나 단가가 발주·검수와 어긋나면 지급은 따로 막아야 한다고 짚는다.
- 봇이 못 읽은 서류가 있으면 무엇을 확인해야 하는지 알려 준다.
- verdict 는 승인 / 일부 승인 / 보류 / 반려 중 하나.
- points 는 한 줄에 한 가지씩, 줄바꿈 없이 한 문장으로. 많아야 다섯 줄.
- 한국어로, 짧게."""


def review_inbound(db, staff: dict, inbound_id: int) -> dict:
    """에이전트가 입고 건을 검수한다. 의견은 작업 기록에 남는다.

    봇이 낸 숫자와 차이만 주고, 설명과 권고만 받는다. 재고와 승인은 건드리지 않는다.
    """
    from app.admin.work import audit
    from app.admin.work import inbound as inbound_work

    found = inbound_work.detail(db, inbound_id)
    payload = {
        "거래_번호": found.get("transaction_id"),
        "공급처": found.get("supplier"),
        "케이스": found.get("memo"),
        "합계": found.get("totals"),
        "봇이_찾은_차이": [g["text"] for g in found.get("gaps", [])],
        "품목": [
            {
                "이름": line.get("name"),
                "발주": line.get("ordered"),
                "실수령": line.get("received"),
                "정상": line.get("accepted"),
                "격리": line.get("rejected"),
                "상품_연결": "됨" if line.get("part_id") else "안 됨",
            }
            for line in found.get("lines", [])[:30]
        ],
        "못_읽은_서류": [
            f"{f['label']} ({f['result']})" for f in found.get("files", []) if f["result"] != "ok"
        ],
    }
    answer, model = llm.structured("inbound_review", _INBOUND_RULE, payload, _INBOUND_SCHEMA)
    note = f"[{answer['verdict']}] {answer['summary']}"
    with store.transaction(db):
        run_id = found.get("run_id")
        if not run_id:
            run_id, _ = audit.open_run(db, "INBOUND", "EVENT", f"inbound:{inbound_id}")
            db.execute(
                "UPDATE admin_inbound SET run_id = ? WHERE inbound_id = ?", (run_id, inbound_id)
            )
        audit.add_step(db, run_id, "AI", "REVIEW", "OK", output=answer, reason=note[:300])
        if found["status"] == "DRAFT":
            db.execute(
                "UPDATE admin_inbound SET status = 'REVIEWED' WHERE inbound_id = ?", (inbound_id,)
            )
    return answer | {"model": model}


def reread_paper(db, inbound_id: int, file_id: int) -> dict:
    """봇이 못 읽은 서류를 다시 돌린다. 그래도 안 되면 에이전트가 표를 되살린다.

    되살린 값은 '확인 필요' 로 표시해 두고, 사람이 확인해야 확정된다.
    """
    from pathlib import Path

    from app.admin.work import inbound as inbound_work
    from app.admin.work import papers

    row = db.execute(
        "SELECT kind, filename, path, detail FROM admin_inbound_files WHERE file_id = ? AND inbound_id = ?",
        (file_id, inbound_id),
    ).fetchone()
    if row is None:
        raise ValueError("그 서류가 없습니다.")
    item = dict(row)
    data = Path(item["path"]).read_bytes()
    again = papers.read(item["filename"], data)
    if again["rows"]:
        with store.transaction(db):
            db.execute(
                "UPDATE admin_inbound_files SET result = 'ok', detail = ? WHERE file_id = ?",
                (store.dumps({**store.loads(item["detail"], {}), **again}), file_id),
            )
            inbound_work._fill_lines(db, inbound_id)
        return {"result": "ok", "rows": len(again["rows"]), "by": "봇"}

    raw = (store.loads(item["detail"], {}) or {}).get("raw") or again.get("raw") or ""
    if not raw.strip():
        return {"result": "failed", "rows": 0, "by": "봇", "note": "읽을 글자가 없습니다."}
    answer, model = llm.structured(
        "paper_rows",
        _PAPER_RULE,
        {"서류_종류": papers.KIND_LABEL.get(item["kind"], item["kind"]), "거친_글자": raw[:2500]},
        _PAPER_SCHEMA,
        max_tokens=4000,
    )
    rows = [
        {
            "item_key": str(line.get("item_key") or ""),
            "name": line.get("name") or "",
            "spec": "",
            "ordered": int(line.get("ordered") or 0),
            "received": int(line.get("received") or 0),
            "accepted": int(line.get("accepted") or 0),
            "rejected": int(line.get("rejected") or 0),
            "unit": int(line.get("unit") or 0),
            "invoiced": int(line.get("invoiced") or 0),
            "where": "에이전트가 되살림 · 확인 필요",
        }
        for line in answer.get("rows", [])
    ]
    # 숫자를 하나도 못 읽은 줄은 버린다. 그대로 두면 발주에 없는 유령 품목이 생긴다.
    rows = [
        r
        for r in rows
        if any(r[k] for k in ("ordered", "received", "accepted", "rejected", "unit", "invoiced"))
    ]
    with store.transaction(db):
        db.execute(
            "UPDATE admin_inbound_files SET result = ?, detail = ? WHERE file_id = ?",
            (
                "partial" if rows else "failed",
                store.dumps(
                    {
                        **store.loads(item["detail"], {}),
                        "rows": rows,
                        "restored": True,
                        "note": "에이전트가 되살린 값입니다. 원본과 맞대어 확인해 주세요.",
                    }
                ),
                file_id,
            ),
        )
        if rows:
            inbound_work._fill_lines(db, inbound_id)
    return {
        "result": "partial" if rows else "failed",
        "rows": len(rows),
        "by": "에이전트",
        "model": model,
        "note": answer.get("note", ""),
    }


_PAPER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rows", "note"],
    "properties": {
        "note": {"type": "string", "maxLength": 300},
        "rows": {
            "type": "array",
            "maxItems": 30,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "item_key",
                    "name",
                    "ordered",
                    "received",
                    "accepted",
                    "rejected",
                    "unit",
                    "invoiced",
                ],
                "properties": {
                    "item_key": {"type": "string", "maxLength": 60},
                    "name": {"type": "string", "maxLength": 200},
                    "ordered": {"type": "integer"},
                    "received": {"type": "integer"},
                    "accepted": {"type": "integer"},
                    "rejected": {"type": "integer"},
                    "unit": {"type": "integer"},
                    "invoiced": {"type": "integer"},
                },
            },
        },
    },
}

_PAPER_RULE = """너는 서류에서 글자가 흐트러진 채로 나온 표를 되살린다.
- 주어진 거친 글자에 실제로 보이는 숫자와 이름만 쓴다. 없는 줄을 만들지 않는다.
- 확실하지 않은 칸은 0 으로 둔다. 짐작해서 채우지 않는다.
- 품목 키는 서류에 적힌 숫자·코드를 그대로.
- note 에 무엇이 확실하지 않은지 한국어로 짧게 적는다.
- 글자가 너무 깨져 알아볼 수 없으면 rows 를 비우고 note 에 그렇게 적는다."""


_PURCHASE_RULE = """너는 발주서와 지출결의서를 함께 보는 발주·입고 담당이다.
사람이 만든 서류를 받아, 보내기 전에 빠진 것과 어긋난 것을 짚는다.
- 주어진 값만 쓴다. 숫자를 새로 만들거나 고치지 않는다.
- 거래처·납기·품목·수량·단가 중 비어 있거나 이상한 것을 찾는다.
- 수량이 0 이거나 단가가 0 인 품목은 반드시 짚는다.
- 재고가 모자라 넣은 줄이면 그 수량이 모자란 만큼을 채우는지 본다.
- 금액이 평소보다 큰지 작은지는 알 수 없으니 말하지 않는다.
- verdict 는 보내도 됨 / 고칠 것 있음 / 다시 봐야 함 중 하나.
- points 는 한 줄에 한 가지씩, 줄바꿈 없이. 많아야 다섯 줄. 한국어로 짧게."""

_PURCHASE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "summary", "points"],
    "properties": {
        "verdict": {"type": "string", "enum": ["보내도 됨", "고칠 것 있음", "다시 봐야 함"]},
        "summary": {"type": "string", "maxLength": 500},
        "points": {"type": "array", "maxItems": 8, "items": {"type": "string", "maxLength": 200}},
    },
}


def review_purchase(db, staff: dict, purchase_id: int) -> dict:
    """발주·입고 에이전트가 만든 서류를 검수한다. 결과는 작업 기록에 남는다."""
    from app.admin.work import audit
    from app.admin.work import purchase as purchase_work

    found = purchase_work.detail(db, purchase_id)
    payload = {
        "서류": found["kind_label"],
        "서류_번호": found["doc_no"],
        "거래처": found.get("supplier_name") or "안 고름",
        "담당자": found.get("person") or "",
        "납품_장소": found.get("place") or "",
        "결제_조건": found.get("terms") or "",
        "납기일": found.get("due_on") or "안 적음",
        "대상_기간": found.get("period") or "안 적음",
        "재고에서_자동으로_채움": bool(found.get("from_stock")),
        "합계": found["totals"],
        "품목": [
            {
                "이름": line.get("name"),
                "규격": line.get("spec"),
                "수량": line.get("quantity"),
                "단가": line.get("unit"),
                "금액": line.get("amount"),
                "지금_재고": line.get("on_hand"),
                "메모": line.get("memo"),
            }
            for line in found["lines"][:40]
        ],
    }
    answer, model = llm.structured("purchase_review", _PURCHASE_RULE, payload, _PURCHASE_SCHEMA)
    note = f"[{answer['verdict']}] {answer['summary']}"
    with store.transaction(db):
        run_id = found.get("run_id")
        if not run_id:
            run_id, _ = audit.open_run(db, "PURCHASE", "EVENT", f"purchase:{purchase_id}")
            db.execute(
                "UPDATE admin_purchase SET run_id = ? WHERE purchase_id = ?", (run_id, purchase_id)
            )
        audit.add_step(db, run_id, "AI", "REVIEW", "OK", output=answer, reason=note[:300])
        if found["status"] == "DRAFT":
            db.execute(
                "UPDATE admin_purchase SET status = 'REVIEWED' WHERE purchase_id = ?",
                (purchase_id,),
            )
    return answer | {"model": model}


# --- 비속어 더블체크: 상담 → 고객 관리 (2026-12-30 사용자 지시) -------------------
# 왜 필요했나: 상담에서 사전·분류기로 걸린 말이 그대로 '제한 검토 고객' 이 되어,
# '게이밍' 같은 말이 섞여 들어왔다. 고객 관리 에이전트가 한 번 더 보고, 두 번 다 걸린
# 고객만 제한 검토로 올린다. 차단 자체는 사람이 정한다 — 에이전트는 올리거나 내릴 뿐.

_ABUSE_REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "verdict": {"type": "string", "enum": ["제한 검토", "그냥 둠", "사람이 봐야 함"]},
        "summary": {"type": "string"},
        "reasons": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "summary", "reasons"],
}

_ABUSE_REVIEW_RULE = """너는 고객센터에서 고객 관리를 맡은 동료다.
상담 쪽에서 '비속어로 보인다' 고 올린 말을 한 번 더 본다. 이 한 번이 마지막 자동 검수다.

- 받은 말은 이미 가려진 글(*)이다. 가려진 자리를 네 마음대로 채우지 않는다.
- '제한 검토': 사람을 향한 욕이나 모욕이 되풀이되어, 사람이 이용 제한을 볼 만한 경우.
- '그냥 둠': 제품 이름이나 흔한 말이 사전에 잘못 걸린 경우('게이밍', '빡세다' 같은 말), 또는 한 번뿐인 감탄.
- '사람이 봐야 함': 가려진 글만으로는 가를 수 없는 경우.
- 네가 차단하거나 푸는 것이 아니다. 어디로 올릴지만 고른다.
- 숫자와 사실은 받은 자료에 있는 것만 쓴다. summary 는 두 줄 안쪽, reasons 는 두세 개, 한국어 존댓말."""


def review_abuse(db, staff: dict, user_id: int) -> dict:
    """고객 관리 에이전트가 상담에서 올라온 감지를 다시 본다. 표시만 바꾸고 차단은 않는다."""
    customer = _customer_row(db, staff, user_id)
    flags = store.rows(
        db.execute(
            """SELECT flag_id, kind, matched_text, score, status, created_at
                 FROM admin_abuse_flags
                WHERE user_id = ? AND status IN ('OPEN', 'REQUESTED')
                ORDER BY flag_id DESC LIMIT 20""",
            (user_id,),
        )
    )
    if not flags:
        raise NotFound("다시 볼 감지 기록이 없습니다.")
    talks = db.execute(
        """SELECT COUNT(DISTINCT consultation_id) FROM admin_abuse_flags
            WHERE user_id = ? AND consultation_id IS NOT NULL""",
        (user_id,),
    ).fetchone()[0]
    answer, model = llm.structured(
        "abuse_review",
        _ABUSE_REVIEW_RULE,
        {
            "고객": customer["display_name"],
            "걸린_말": [
                {
                    "갈래": "사전에 걸림" if f["kind"] == "PROFANITY" else "분류기만 걸림",
                    "가린_글": f["matched_text"],
                    "점수": f["score"],
                    "때": f["created_at"],
                }
                for f in flags
            ],
            "걸린_상담_수": talks,
            "지금_상태": flags[0]["status"],
        },
        _ABUSE_REVIEW_SCHEMA,
        max_tokens=900,
    )
    verdict = answer.get("verdict") or "사람이 봐야 함"
    note = " / ".join([answer.get("summary", ""), *answer.get("reasons", [])]).strip(" /")
    with store.transaction(db):
        if verdict == "제한 검토":
            db.execute(
                """UPDATE admin_abuse_flags SET status = 'REQUESTED', requested_by = ?
                    WHERE user_id = ? AND status = 'OPEN'""",
                (staff["user_id"], user_id),
            )
        events.append(
            db,
            "abuse.flagged" if verdict == "제한 검토" else "abuse.reviewed",
            f"고객 관리 에이전트 재검수 · {customer['display_name']} · {verdict}",
            actor="고객 관리 에이전트",
            department="CLAIM",
            ref_kind="user",
            ref_id=user_id,
        )
    return {
        "user_id": user_id,
        "verdict": verdict,
        "summary": answer.get("summary", ""),
        "reasons": answer.get("reasons", []),
        "note": note,
        "flags": len(flags),
        "by": model,
    }
