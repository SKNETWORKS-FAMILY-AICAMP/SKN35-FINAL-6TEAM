"""어드민이 '판매 중지'로 표시한 부품을 고객 쪽에서도 알아보게 한다 (2026-12-30).

어드민 상품 관리에서 판매를 멈춘 부품이 고객 화면에서는 그대로 팔리고 있었다.
고객 쪽 표(`parts`)와 어드민 표(`admin_focus_parts`)는 같은 DB에 있지만,
운영 DB에는 어드민 표가 아직 들어가 있지 않을 수 있다. 그래서 표가 없으면
아무 일도 하지 않고 빈 집합을 돌려주어 기존 동작을 그대로 둔다.
"""

from contextlib import suppress

from mysql.connector.abstracts import MySQLConnectionAbstract

PAUSE_PLAN = "판매 중지"
_TABLE = "admin_focus_parts"


def _table_exists(cursor) -> bool:
    cursor.execute(
        "SELECT 1 FROM information_schema.tables"
        " WHERE table_schema = DATABASE() AND table_name = %s LIMIT 1",
        (_TABLE,),
    )
    return cursor.fetchone() is not None


def paused_with_cursor(cursor) -> set[int]:
    """이미 열린 커서로 같은 것을 묻는다 (구매 차감처럼 트랜잭션 안에서 쓸 때)."""
    found: set[int] = set()
    with suppress(Exception):
        if not _table_exists(cursor):
            return found
        cursor.execute(
            f"SELECT DISTINCT part_id FROM {_TABLE} WHERE plan = %s AND removed_at IS NULL",
            (PAUSE_PLAN,),
        )
        found = {int(row[0]) for row in cursor.fetchall()}
    return found


def paused_part_ids(connection: MySQLConnectionAbstract) -> set[int]:
    """판매를 멈춘 부품 번호. 어드민 표가 없으면 빈 집합(= 멈춘 것 없음)."""
    found: set[int] = set()
    # 권한·표 없음 등으로 막히면 기존 동작을 그대로 둔다
    with suppress(Exception), connection.cursor() as cursor:
        return paused_with_cursor(cursor)
    return found
