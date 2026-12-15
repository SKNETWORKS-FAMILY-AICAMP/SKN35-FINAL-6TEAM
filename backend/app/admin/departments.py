"""확정된 5역할과 과거 부서 코드의 호환 연결."""

from app.admin import store

DEPARTMENTS = (
    ("CENTER", "센터장", None, "센터장", 1),
    ("CONSULT", "상담·클레임", "CENTER", "상담·클레임", 2),
    ("SALES", "판매·고객관리", "CENTER", "판매·고객관리", 3),
    ("STOCK", "재고", "CENTER", "재고", 4),
    ("DOCS", "서류·경영", "CENTER", "서류·경영", 5),
)
TEAM_CODES = ("CONSULT", "SALES", "STOCK", "DOCS")
ROLE_CODES = ("CENTER", *TEAM_CODES)
LEGACY = {
    "INTAKE": "CONSULT",
    "HANDOFF": "CONSULT",
    "SUPPORT": "CONSULT",
    "TECH": "CONSULT",
    "AS": "CONSULT",
    "CLAIM": "CONSULT",
}
TYPE_TO_TEAM = {
    "INQUIRY": "CONSULT",
    "ERROR": "CONSULT",
    "ISSUE": "CONSULT",
    "CLAIM": "CONSULT",
    "SALES": "SALES",
}
TEAM_DESCRIPTIONS = {
    "CENTER": "5역할의 현황·계획·예외를 모아 판매자의 결정을 돕습니다.",
    "CONSULT": "상담 요약·문의·클레임·반품·고객 제재 검토",
    "SALES": "판매 이력·통계·신상품·고객 정보 관리",
    "STOCK": "재고 장부·부족 수량·발주·입고 관리",
    "DOCS": "서류 제작·정책·법적 점검·경영 근거 관리",
}


def seed_departments(connection):
    for row in DEPARTMENTS:
        connection.execute(
            "INSERT INTO admin_departments(code,name,parent_code,agent_name,sort_order) VALUES(?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,parent_code=excluded.parent_code,agent_name=excluded.agent_name,sort_order=excluded.sort_order",
            row,
        )
    # 옛 코드 행은 삭제하지 않는다. 옛 시연 데이터·기록의 참조를 유지한다.
    for code, target in LEGACY.items():
        connection.execute(
            "INSERT INTO admin_departments(code,name,parent_code,sort_order) VALUES(?,?,?,99) ON CONFLICT DO NOTHING",
            (code, TEAM_DESCRIPTIONS[target], "CENTER"),
        )
    for table in ("admin_staff", "admin_tickets", "admin_events", "admin_invite_codes"):
        if (
            not store.is_mysql_backend(connection)
            and not connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
        ):
            continue
        for old, new in LEGACY.items():
            connection.execute(
                f"UPDATE {table} SET department_code=? WHERE department_code=?", (new, old)
            )


def department_name(connection, code):
    code = LEGACY.get(code, code)
    row = connection.execute("SELECT name FROM admin_departments WHERE code=?", (code,)).fetchone()
    return row[0] if row else code
