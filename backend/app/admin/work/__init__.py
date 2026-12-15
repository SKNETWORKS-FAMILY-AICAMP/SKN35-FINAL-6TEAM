"""어드민 업무 실행: 실행 엔진·감사 기록·판매/재고 절차.

app 아래에서는 app.admin.store 만 가져온다(api.py 는 app.admin.security 도).
"""

COMPANY_ID = 1  # 회사는 빌드와이즈 하나. 요청에서 받지 않는다.
RULE_VERSION = "work-v1"
