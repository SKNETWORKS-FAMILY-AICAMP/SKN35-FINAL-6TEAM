"""고객센터 부서 구조 (2026-11-23 결정: 실제 고객센터 조직).

흐름: 고객 → 접수(상담 창구, 상담 에이전트) → 전달 데스크(전달 에이전트)
      → 업무 보조(업무 보조 에이전트)가 분류해 아래 4개 팀 중 하나로 배정.
"""

DEPARTMENTS = (
    # code, 이름, 상위, 일하는 에이전트, 순서
    ("INTAKE", "접수 · 상담 창구", None, "상담 에이전트", 1),
    ("HANDOFF", "전달 데스크", None, "전달 에이전트", 2),
    ("SUPPORT", "업무 보조 본부", None, "업무 보조 에이전트", 3),
    ("TECH", "기술지원팀", "SUPPORT", None, 4),
    ("AS", "AS · 교환팀", "SUPPORT", None, 5),
    ("CLAIM", "클레임 대응팀", "SUPPORT", None, 6),
    ("SALES", "영업 후속팀", "SUPPORT", None, 7),
)

TEAM_CODES = ("TECH", "AS", "CLAIM", "SALES")

# 티켓 유형 → 기본 배정 팀. 업무 보조 에이전트가 근거에 따라 바꿀 수 있다.
TYPE_TO_TEAM = {
    "INQUIRY": "TECH",  # 사양·호환·사용 문의
    "ERROR": "TECH",  # 고장·오류 증상 진단
    "ISSUE": "AS",  # 불량·교환·반품·배송 문제 처리
    "CLAIM": "CLAIM",  # 불만·보상·분쟁
    "SALES": "SALES",  # 구매 의향·견적 후속·대량 구매
}

TEAM_DESCRIPTIONS = {
    "TECH": "호환성·사양 문의와 고장 증상 1차 진단",
    "AS": "초기 불량·교환·반품·배송 파손 처리",
    "CLAIM": "불만·보상 요구·분쟁 대응, 악성 사용자 검토",
    "SALES": "견적 후속 연락, 기업·대량 구매 상담",
}


def seed_departments(connection) -> None:
    for code, name, parent, agent, order in DEPARTMENTS:
        connection.execute(
            """
            INSERT INTO admin_departments (code, name, parent_code, agent_name, sort_order)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (code) DO UPDATE SET
              name = excluded.name, parent_code = excluded.parent_code,
              agent_name = excluded.agent_name, sort_order = excluded.sort_order
            """,
            (code, name, parent, agent, order),
        )


def department_name(connection, code: str) -> str:
    found = connection.execute(
        "SELECT name FROM admin_departments WHERE code = ?", (code,)
    ).fetchone()
    return found[0] if found else code
