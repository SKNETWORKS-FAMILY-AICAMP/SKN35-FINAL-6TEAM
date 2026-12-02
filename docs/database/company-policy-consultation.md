# 기업별 정책 상담 운영자 안내

운영자는 기업 번호와 도메인을 지정해 판매처가 고객에게 공개하도록 승인한 정책 문서를 등록할 수 있다. 첫 등록은 기업과 문서 참조를 한 트랜잭션에 저장한다. 기존 기업은 등록된 이름을 그대로 사용한다. 한 항목의 정책을 갱신할 때는 버전을 올린다. 같은 버전과 같은 내용으로 재시도하면 기존 문서 번호를 반환한다.

## 문서 준비

한 JSON 파일에 한 항목을 담는다. 필수 필드는 `topic`, `version`, `title`, `text`다. `version`은 양의 정수이고, `text`는 답변에 인용할 원문(최대 5,000자)이다. 파일만 있어도 제목과 버전으로 인용할 수 있다. 고객이 열 수 있는 HTTPS 원문이 있으면 `source_url`로 함께 등록한다. 현재 지원 항목은 배송비(`shipping_fee`), 배송 소요 기간(`delivery_time`), 설치비(`installation_fee`), 설치 서비스·지역(`installation_service`)이다. 예외 지역이나 무료 배송 기준이 있다면 같은 항목 본문에 함께 적는다. [출처 링크가 있는 시험용 배송비 문서](../../data/fixtures/company_policies/seller_b_shipping.json) · [파일만 제공하는 설치비 문서](../../data/fixtures/company_policies/seller_a_installation.json)

## 등록과 상담

저장소 루트에서 실행한다. 운영자 CLI와 상담 서버는 같은 MySQL 및 같은 정책 원문 저장 경로를 사용해야 한다. 하드웨어는 `dev_database`의 012·013, 인테리어는 `buildwise_interior`의 001·002 마이그레이션에 있는 `companies`와 `documents`를 사용한다. 기본 원문 경로는 저장소의 `var/company-policies/`이고, 프로세스 환경변수 `BUILDWISE_POLICY_ROOT`로 공유 볼륨의 절대 경로를 지정할 수 있다. [DB 연결 설정](README.md)

다음은 **별도 시험 DB**에서 실행할 예다. 예제 파일에는 가상 금액과 시험용 주소가 들어 있으며 `publish`는 지정한 DB에 실제로 기록한다.

```sh
export PYTHONPATH=backend
.venv/bin/python -m app.companies.policy_documents_cli publish --domain hardware --company-id 101 --company-name "가상 판매사 A" --file data/fixtures/company_policies/seller_a_shipping.json
.venv/bin/python -m app.companies.policy_documents_cli publish --domain hardware --company-id 202 --company-name "가상 판매사 B" --file data/fixtures/company_policies/seller_b_shipping.json
.venv/bin/python -m app.companies.policy_documents_cli consult --domain hardware --company-id 101 -q "배송비 얼마예요?"
.venv/bin/python -m app.companies.policy_documents_cli consult --domain hardware --company-id 202 -q "배송비 얼마예요?"
```

인테리어 기업에는 `publish --domain interior`를 사용한다. 해당 기업으로 `python -m app.domains.interior.consultation consult --company-id 기업번호 -q "배송비 얼마예요?"`를 실행하면 기존 가구 상담에서 정책도 물을 수 있다. PC 웹은 기존 상담 세션에 서버가 배정한 판매사의 정책을 인용한다. 현재 공개 PC 매장은 기업 1에 연결되어 있다. 이번 운영자 등록 기능은 새 PC 기업의 웹 매장을 개설하거나 관리자 계정을 발급하지 않는다.

## 실제 검증 결과

격리된 MySQL 8.4.11에 가상 판매사와 문서를 등록하고 다음 결과를 확인했다. 조회한 단위는 **도메인·기업 번호·정책 항목**이다. 답변의 출처에는 정책 제목과 버전이 들어가며, 판매사가 제공한 원문 URL도 표시한다.

| 시험 | 확인한 답변과 출처 |
| --- | --- |
| PC 판매사 A와 B에 동일한 배송비 질문 | A는 무료, B는 5,000원. 각각 자기 문서 1건만 인용했다. |
| 인테리어 C와 PC A에 같은 기업 번호 사용 | 가구 상담 CLI가 C의 9,000원과 C 출처만 표시했다. |
| A에만 설치비 문서 등록 | PC 메시지 API가 A의 20,000원과 출처를 반환했다. B는 출처 없이 판매처 확인을 안내했다. |
| 같은 PC 세션에서 등록 전·후·갱신 후 조회 | 등록 전에는 출처가 없었다. 등록 후 v1을 인용했고, v2 발행 직후에는 변경된 2,000원과 v2 출처를 인용했다. B의 답변은 5,000원을 유지했다. |
| A의 v2 파일을 재등록 | 새 행이 추가되지 않았다. |

이 검사를 재현하려면 `BUILDWISE_TEST_MYSQLD`를 로컬 MySQL 서버 실행 파일의 절대 경로로 지정한 뒤 아래 명령을 실행한다. 테스트가 임시 DB를 만들고 종료 시 정리한다.

```sh
PYTHONPATH=backend .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/companies/test_policy_documents_mysql.py
```

2026-12-02에 위 MySQL 통합 검사는 1개 PASS, 아래 관련 테스트는 116개 PASS였다. 변경된 Python 파일 9개는 `ruff check`와 `ruff format --check`를 통과했다.

```sh
BUILDWISE_RECORDER=off HF_HUB_OFFLINE=1 PYTHONPATH=backend .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/companies/test_policy_documents.py backend/tests/companies/test_policy_consultation.py backend/tests/interior backend/tests/hardware_workflow/test_pc_consult_api.py backend/tests/hardware_workflow/test_consultation_service.py backend/tests/hardware_workflow/test_consultation_advisor.py
```

`backend/`에서 `RUN_MYSQL_TESTS=0 BUILDWISE_RECORDER=off HF_HUB_OFFLINE=1 ../.venv/bin/python -B -m pytest -q --tb=line -p no:cacheprovider tests`로 실행한 전체 검사는 495개 통과, 1개 실패, 2개 오류, 8개 제외였다. 기존 QA 목록의 계약 불일치로 1개가 실패했고 Python 3.14의 ONNX Runtime 부재로 2개가 시작되지 않았다. 실제 OpenAPI와 저장된 계약은 일치했다. 제외 항목은 별도로 통과한 위 MySQL 통합 검사와 기존 부품 DB용 선택 검사 7개다. 브라우저 UI와 실제 판매사 자료를 사용하는 검사는 이번 범위에서 실행하지 않았다.

상담용 공개 정책 게시와 견적 요금 적용은 별개다. 예를 들어 여기에 배송비 문서를 올려도 견적 계산용 요금은 기존 견적 정책 절차에서 관리한다. 판매사의 웹 자가 등록·업로드는 공통 계약 검토 이후의 단계다. [견적 요금 등록](../../backend/app/db/register_pc_policy.py)

## 이번 변경 파일

- 기업 등록·원문 저장·정책 상담·운영자 명령. [저장소](../../backend/app/companies/policy_documents.py) · [상담](../../backend/app/companies/policy_consultation.py) · [운영자 CLI](../../backend/app/companies/policy_documents_cli.py)
- 기존 고객 상담 연결. [PC 메시지 API](../../backend/app/api/pc_consult.py) · [가구 상담 CLI](../../backend/app/domains/interior/consultation/__main__.py)
- 시험용 문서 3개. [A 배송비](../../data/fixtures/company_policies/seller_a_shipping.json) · [B 배송비](../../data/fixtures/company_policies/seller_b_shipping.json) · [A 설치비](../../data/fixtures/company_policies/seller_a_installation.json)
- 테스트 4개 파일. [문서 저장·갱신](../../backend/tests/companies/test_policy_documents.py) · [질문과 인용](../../backend/tests/companies/test_policy_consultation.py) · [MySQL 통합](../../backend/tests/companies/test_policy_documents_mysql.py) · [가구 상담 회귀](../../backend/tests/interior/test_consultation.py)
- 운영자 안내(이 문서)와 [기존 단계별 점검 기록](rag-consultation-audit.md)
