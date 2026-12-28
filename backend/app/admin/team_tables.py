"""어드민 화면용 로컬 조회 형태.

users/consultations/messages는 현행 팀 원본 표가 아니라 기존 화면 호환용 투영이다.
원격 조회는 intake의 accounts/consultation_sessions/consultation_messages를 사용한다.
parts/quotes/quote_items는 현재 팀 스키마와 동일하다. 원격 표를 생성·수정하지 않는다.
"""

TEAM_COLUMNS: dict[str, tuple[str, ...]] = {
    "users": ("user_id", "display_name", "created_at"),
    # team_status 는 팀이 매긴 상담 상태(active/quote_confirmed/completed)다 (2026-12-27)
    "consultations": (
        "consultation_id",
        "user_id",
        "purpose",
        "requirements",
        "created_at",
        "team_status",
    ),
    "messages": ("message_id", "consultation_id", "role", "content", "created_at"),
    "parts": (
        "part_id",
        "category",
        "brand",
        "name",
        "model_number",
        "specs",
        "current_price",
        "stock_quantity",
        "power_draw_w",
        "image_url",
    ),
    "quotes": (
        "quote_id",
        "user_id",
        "consultation_type",
        "payment_reference",
        "paid_at",
        "currency",
        "total_amount",
        "performance_goal_snapshot",
        "created_at",
    ),
    "quote_items": (
        "quote_item_id",
        "quote_id",
        "part_id",
        "part_name_snapshot",
        "quantity",
        "unit_price",
        "price_source_url",
        "price_checked_at",
        "configuration",
        "selection_basis",
    ),
}

# 손님 상태(차단 여부) — SELECT 안에서 u 를 users 별칭으로 쓴다.
# 기간이 지난 제한은 저절로 풀린 것으로 본다 (2026-12-28 사용자 요청).
# CURRENT_TIMESTAMP 는 MySQL 과 SQLite 에서 꼴이 달라 쓰지 않고, 저장 꼴과 같은 글자로 견준다.
# 시각은 우리가 만든 값이라 SQL 에 그대로 넣어도 안전하다.


def customer_status_sql(now: str) -> str:
    """손님 상태(이용 제한 여부). now 는 ISO 꼴 시각 글자다."""
    return (
        "CASE WHEN EXISTS ("
        "SELECT 1 FROM admin_user_blocks b"
        " WHERE b.user_id = u.user_id AND b.unblocked_at IS NULL"
        f" AND (b.blocked_until IS NULL OR b.blocked_until > '{now}')"
        ") THEN 'BLOCKED' ELSE 'ACTIVE' END"
    )


# 손님 표시 번호 (팀 users 에 로그인 아이디가 없어 번호로 보여 준다)
CUSTOMER_CODE_SQL = "('고객 #' || u.user_id)"
# 상담 상태 — c 는 consultations, s 는 admin_consultation_status 별칭. 상태 줄이 없으면 완료로 본다.
CONSULTATION_STATUS_SQL = "COALESCE(s.status, 'COMPLETED')"
