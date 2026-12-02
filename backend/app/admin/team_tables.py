"""팀 테이블 기준 (읽기 전용 약속).

어드민은 팀 ERD(docs/database/erd/schema.mmd)의 테이블을 칼럼 그대로 읽기만 한다.
여기 적은 칼럼 목록은 팀 원본(backend/app/db/sql/parts_catalog.sql)과 같아야 하며,
테스트(test_team_mirror_matches_team_erd)가 팀 ERD 파일과 비교해 어긋나면 실패한다.

팀 users 에는 로그인 아이디·상태 칸이 없으므로 어드민 화면에서는
- 손님 표시 번호: "고객 #<user_id>"
- 손님 상태: admin_user_blocks 에 해제 안 된 차단이 있으면 BLOCKED, 아니면 ACTIVE
로 계산한다.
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
