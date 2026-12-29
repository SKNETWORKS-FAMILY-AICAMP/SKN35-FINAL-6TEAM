# 백엔드 테스트

기능별 테스트는 domains, 검색과 에이전트 테스트는 rag_agent에서 관리합니다.
단위·모듈 실행 범위는 각각 unit/catalog.json과 module/catalog.json에서 정합니다.

| 위치 | 검증 범위 |
|---|---|
| domains/admin | 관리자 정책 검색·접근 권한, 매출 집계, 가구 조회, 이슈 수집·티켓 처리 |
| domains/companies | 기업 정책 문서와 상담, 별도 MySQL 환경 |
| domains/db | DB 연결 풀 |
| domains/hardware_data | 부품 데이터, 조립, 호환 규격, 견적과 이슈 이력 |
| domains/hardware_workflow | PC 상담, 계정, 운영, 구매와 부품 문서 |
| domains/interior | 인테리어 상담, 추천, 견적, 관리자와 도메인별 색인 |
| domains/test_catalog_and_domain.py | 공통 카탈로그 및 도메인 규칙 |
| rag_agent | 문단 처리, 검색, 임베딩, 학습 및 평가 도구 검사 |
| rag_agent/agent | 상담 조언, 설계, 견적 그래프 연결 |
| rag_agent/evaluation | 평가 질문, 상위 5개 검색 결과 채점 및 재채점 |
| unit / module | 단위 검증과 모듈 간 전달 검증 |
| system_acceptance/playwright | 사용자 화면 및 기능 시나리오 |
| common / reports | 공통 실행 도구와 결과 파일 |

## 단위·모듈 분류 기준

파일의 주된 검증 범위로 실행 목록을 정합니다. 한 기능 안의 판단·계산은 단위, 요청부터 처리 결과까지 여러 기능을 연결하는 검사는 모듈로 분류합니다.

| 범위 | 파일 | 확인 내용 |
|---|---|---|
| 단위 | `test_customer_safety.py`, `test_voice_interior.py` | 고객 이용 제한, 가구 음성 교정과 사용 한도 |
| 단위 | `test_admin_units.py`, `test_demand_uses.py` | 관리자 업무 규칙, 고객 분류, 용도와 예산 집계 |
| 단위 | `test_admin_work_audit.py`, `test_admin_work_stock.py` | 이력 순번과 상태, 재고 중복 차감 방지 |
| 모듈 | `test_admin_api.py`, `test_admin_work_api.py`, `test_admin_work_views.py` | 권한 확인부터 업무 처리와 결과 조회까지 |
| 모듈 | `test_admin_work_engine.py`, `test_admin_work_forms.py`, `test_admin_work_s1.py` | 견적 근거 대조, 재시도, 재고와 승인 처리 |
| 모듈 | `test_center_advice.py`, `test_purchase_intake.py` | 자료에 따른 관리자 조언, 구매 확정 후 견적 동기화 |

관리자 검사의 저장·변경은 로컬 임시 SQLite에서만 진행합니다. 공유 DB의 데이터 변경, 테이블 생성, 복구 검사는 제외합니다.
기존 PC 상담 모델과 가구 구매 수량 파일은 단위 전체와 모듈의 일부 항목이 겹칩니다. 전체 고유 건수는 pytest 항목 ID로 중복을 한 번만 셉니다.

## 실행 방법

backend 폴더에서 프로젝트 Python 3.14 환경으로 실행합니다.

```powershell
python -B tests/run_base.py
python -B tests/unit/run_all.py
python -B tests/module/run_all.py
python -B -m pytest tests/rag_agent -q
python -B -m pytest tests/rag_agent/agent -q
python -B tests/run_rag.py --validate-only
```

모듈 전체 실행에는 설정된 DB의 읽기 검사가 포함됩니다. 별도 MySQL 쓰기 테스트는 공유 DB에서 실행하지 않습니다.
pytest의 RAG·에이전트 검사와 [질문별 검색 평가](rag_agent/evaluation/README.md)는 별도로 실행합니다.
기존 run_rag.py 진입점과 reports/rag 저장 위치는 유지합니다.

기존 tests/admin 등 기능 경로는 tests/domains/ 아래로 이동했습니다.
기존 tests/rag는 tests/rag_agent로 변경했습니다. PC의 test_graph.py, test_consultation_advisor.py,
test_consultation_designer.py는 tests/rag_agent/agent 아래에 있습니다.

## 저장장치 포트 사양 누락 예외 검사

ALL-0654·ALL-0657은 제조사 출처 URL만 있고 포트 사양이 없는 경우를 검증한다.
기본 CI와 단위 전체에서 제외하며, 수집·전처리 또는 호환 판정 로직 변경 시 저장소 루트에서 별도 실행한다.
기대값은 UNKNOWN이다. KeyError 발생 시 실패로 기록한다.

```powershell
uv run --directory backend --frozen python -m pytest -q tests/domains/hardware_workflow/exception_storage_ports.py
```
