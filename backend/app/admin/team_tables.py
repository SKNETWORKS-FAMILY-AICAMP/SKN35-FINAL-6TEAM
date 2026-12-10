"""어드민 화면용 로컬 조회 형태.

users/consultations/messages는 현행 팀 원본 표가 아니라 기존 화면 호환용 투영이다.
원격 조회는 intake의 accounts/consultation_sessions/consultation_messages를 사용한다.
parts/quotes/quote_items는 현재 팀 스키마와 동일하다. 원격 표를 생성·수정하지 않는다.
"""

TEAM_COLUMNS: dict[str, tuple[str, ...]] = {
    "users": ("user_id", "display_name", "created_at"),
    "consultations": ("consultation_id", "user_id", "purpose", "requirements", "created_at"),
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
CUSTOMER_STATUS_SQL = (
    "CASE WHEN EXISTS (SELECT 1 FROM admin_user_blocks b WHERE b.user_id = u.user_id AND b.unblocked_at IS NULL)"
    " THEN 'BLOCKED' ELSE 'ACTIVE' END"
)
# 손님 표시 번호 (팀 users 에 로그인 아이디가 없어 번호로 보여 준다)
CUSTOMER_CODE_SQL = "('고객 #' || u.user_id)"
# 상담 상태 — c 는 consultations, s 는 admin_consultation_status 별칭. 상태 줄이 없으면 완료로 본다.
CONSULTATION_STATUS_SQL = "COALESCE(s.status, 'COMPLETED')"
