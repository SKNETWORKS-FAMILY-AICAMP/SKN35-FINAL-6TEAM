# PC 상담 보완 및 모의결제 통합 검증

2026-12-15 · 로컬 · `interior_rag_part` 작업본 · 테스트 판매점

**최종 견적 1,210,000원, 모의결제 1건, 구매 품목 8종.** 고객 구매 이력과 관리자 결제 내역에서 같은 상담·견적 번호를 확인했다. 판매 통계도 주문 1건, 매출 1,210,000원이었다. 결제 후 두 번 재전송해도 주문·재고가 중복 반영되지 않았다. 이 프로젝트에서는 모의결제가 최종 구매다.

## 1. 남은 상담 문제와 개선 결과

[기존 다중 대화 평가](PC_다중대화_전후비교.md)의 [질문](pc_dialogues.jsonl)과 [수정 후 답변](pc_dialogue_results.jsonl)을 기준선으로 사용했다. 기존 120턴 중 미통과·보류 16턴과 메모리 사양을 근거 없이 추론할 위험이 있었던 통과 2턴을 골랐다. 기존 질문, 설문, 앞선 사용자·상담 답변은 고정하고 대상 턴만 다시 생성했다. 기존 답변과 새 답변의 순서를 바꿔 같은 평가기로 2회 채점했다. 두 판정이 다르면 보류했다.

| 선별 18턴 | 통과 | 부분 충족 | 미충족 | 판정 불일치 |
| --- | ---: | ---: | ---: | ---: |
| 기존 답변 재채점 | 6 | 5 | 0 | 7 |
| 1차 보완 답변 | 12 | 3 | 1 | 2 |

- **신규 통과 6턴** · pc-02-3 미완성 총액, pc-03-2 소음 비교, pc-04-1 본체 예산, pc-08-4 양면 SSD, pc-09-4 SATA 포트, pc-21-2 인텔 CPU와 AMD 보드. 기존 통과 6턴도 모두 유지했다.
- **한계** · 18건 모두 응답을 받았다. 규칙으로 답한 8건, 모델을 호출한 10건이다. 선별 당시 통과는 2건이었으나 같은 기존 답변을 재채점하면 6건이 됐다. 따라서 최초 2건을 개선 폭 계산에 쓰지 않았다. 이 표는 선별 표본 결과이며 전체 120턴을 다시 평가한 수치로 사용할 수 없다.

남은 6턴에 추가 보완을 적용하고 각각 최초 비교의 기존 답변과 다시 교차 채점했다. 별도 실행이라 앞 표의 결과와 합산하지 않았다.

| 대상 | 추가 보완 후 판정 | 답변·근거 대조 |
| --- | --- | --- |
| pc-01-1 | 불일치 | GPU를 우선 제시하고 목표 화질을 물었다. 한 채점은 이를 총예산 재질문으로 오인했다. |
| pc-06-4 | 불일치 | 저장장치 슬롯은 총 2개다. 실제 장착 수를 알아야 남은 수를 확인할 수 있다고 답했다. |
| pc-16-4 | 불일치 | 개별 메모리 검증과 혼용 조합 검증을 구분했다. |
| pc-20-1 | 불일치 | 한 채점은 PCIe x16을 근거 없음으로 봤다. 인용한 로컬 자료 `HWFIT:verified-motherboard-f4c6d46c2b8a73c0`의 본문에서 해당 지원 문구를 확인했다. |
| pc-22-4 | 통과 | 해당 모델 자료에 명시된 양면 SSD 규격과 최대 용량으로 답했다. |
| pc-27-1 | 부분 충족 | 정확히 일치하는 품번을 찾지 못해 검증 여부를 단정하지 않고 접미사 확인을 요청했다. 실제 오타 여부는 자료만으로 확정할 수 없다. |

수동 대조로 점수를 덮어쓰지 않았다. 다음 평가에서는 채점자가 답변의 실제 인용 자료를 모두 볼 수 있는지, 재질문 대상과 미확인 사실의 처리 기준을 먼저 점검하는 것이 좋다.

## 2. 수정한 로직

- 설문 예산을 미완성 견적 총액이나 실제 결제액으로 표현하지 않도록 분리했다. 설문에서 확인한 조립 유형을 재질문하는 표현, 내부 필드명 노출을 줄였다.
- 정확한 품번과 근거 범위를 확인한다. 검증 목록만으로 속도·용량을 추론하지 않도록 검사하고, 확인된 AM4·AM5 보드의 인텔 CPU 장착 불가 여부를 직접 안내한다. 한 제품의 근거가 분명할 때만 SSD 지원 한도, 빈 슬롯, SATA 포트와 메모리 혼용 조건을 설명한다.
- 가정한 금액과 상담사가 제시한 금액을 사용자 확정액에서 제외한다. 판매점 최저가와 다른 부품의 최소 비용을 감당할 수 없을 때 조정을 안내한다. 시연 조건에서 GPU 초기 배정액이 337,500원인 문제를 발견해 확정액 500,000원을 반영했다.
- 구매 시연 뒤 추천 설명을 점검했다. 쿨러 기준 전력을 CPU TDP로 잘못 쓰거나 특정 FPS를 보장하는 문구가 있으면 추천 근거를 재검사한다. 신규 조립에서 CPU·보드·RAM 선택 후 GPU를 추천할 때도 기존 케이스 장착 검사를 적용한다.

## 3. 로컬 시연과 재현 순서

1. 테스트 판매점에 로그인해 신규 조립, 게임, QHD, 초당 144프레임 목표, 150만 원으로 시작한다. 동일 브라우저의 상담 API에서 GPU 50만 원 확정 → 65만 원 가정 → 원래 예산 질문을 순서대로 보냈다. 다른 부품 예산은 100만 원 → 85만 원, 원안은 GPU 50만 원과 전체 150만 원으로 복원됐다.
2. 설계·후보를 조회하고 추천 CPU 소켓을 화면에서 질문했다. AM5라고 답했고 선택 후 품번을 생략한 API 후속 질문에는 8코어 16스레드라고 답했다. 호환성 API로 테스트 CPU 102와 보드 209를 조합하면 실패하고 보드 201로 변경하면 통과했다.
3. 화면에서 8종을 선택했다. CPU·메모리·GPU·쿨러·파워에는 AI 추천 표시가 있었고 나머지 3종은 통과 후보 중에서 골랐다. 블랙 케이스를 화이트로 바꿔 1차 견적 1,200,000원이 2차 1,210,000원으로 갱신됐다. 남은 예산은 290,000원이다.
4. 메모리 제조사 검증 목록 관련 확인 조건(`RAM_QVL`)이 남았다. 검증 워크플로는 `completed`, 호환성은 `CONDITIONAL`이었다. 화면에서 조건을 확인하고 승인한 뒤 2차 견적만 모의결제했다.
5. 마이페이지 → 관리자 구매·견적의 결제 내역 → 판매 통계를 확인했다. 같은 시연 주문이 세 화면에 반영됐다. 관리자 집계에는 사전 점검을 포함해 상담 3건, 주문 1건이 있었다.

| 서버 검사 | 관찰 결과 |
| --- | --- |
| 승인 전 결제 / 1원으로 금액 지정 시도 | HTTP 409 / 422 |
| 2차 견적 생성 뒤 1차 승인 / 결제 | 각각 HTTP 409 |
| 2차 승인·모의결제 / 성공 뒤 동시 재요청 2회 | HTTP 200, 동일 영수증, 구매 1건 |
| 최종 품목 합산 | CPU 245,000 + 보드 120,000 + RAM 105,000 + GPU 350,000 + SSD 130,000 + 쿨러 65,000 + 파워 110,000 + 케이스 85,000 = 1,210,000원 |
| 재고 | 선택 8종은 각각 25 → 24, 이전 케이스 포함 미선택 14종은 25 유지 |
| 기업·고객 분리 | 다른 기업에서 동일 고객 이력 0건, 같은 기업의 다른 고객 이력 0건, 다른 기업에서 시연 상품 0건 |
| 테스트 상담 번호 | `406361c0-efd7-4283-b432-5fbe533f8c5b` |
| 결제한 견적 번호 | `df4de691-6560-4e71-828b-c732103b4feb` |

**캡처와 최종 코드의 차이** · 결제 당시 선택한 GPU는 260mm, 350,000원이었다. 이후 추천 설명 재검사 중 365mm 카드가 추천됐으나 판매점의 케이스 한도는 320mm였다. 필터 수정 뒤 같은 선택과 예산으로 실제 추천을 다시 실행해 365mm 제외, 260mm·290mm 유지, 이번에는 290mm 추천을 확인했다. 원래 선택한 260mm로 다시 계산한 견적은 1,210,000원과 조건부 판정을 유지했다. 결제를 반복하지 않았다.

**예산 해석** · GPU 50만 원은 초기 설계 배정액이다. 기존 화면은 앞 단계의 절감액을 합쳐 GPU 후보 조회 시 584,700원을 전달했다. 고정 상한이 필요하면 부품 선택 화면의 GPU 한도 변경을 이용한다. 초기 배정액을 무조건 구매 상한으로 강제하지 않았다.

## 4. 환경과 검사

- 실제 응답 모델 `gpt-5.4-nano-2026-03-17`, 로컬 검색 자료 3,244개. 유료 호출은 실패·재시도를 포함해 95/102회로 마쳤다. 선별 평가 초기 점검·비교 50회, 브라우저 통합 30회, 추가 6턴 비교 6회, 추천 근거·케이스·견적 재검사 9회다. 직전 작업 298회를 포함하면 393/400회다.
- 로컬 FastAPI와 프런트 빌드, Playwright Chrome, 일회용 MySQL 8.4와 관리자 SQLite를 사용했다. 테스트 카탈로그 22개와 가상 가격·재고·호환 기록만 사용했다. 최초 가상 CPU 이름은 성능 근거가 없어 추천이 거절됐다. 공개 게임 자료에 포함된 모델명을 테스트 상품에 사용하고, 가상 호환 기록의 출처를 테스트 전용 주소에 연결했다. 실제 판매처 가격이나 제조사 조립 인증을 의미하지 않는다.
- 임시 DB에 기본 카탈로그와 012·013·016·017·018·020 SQL을 적용했다. MySQL 8.4에서 016의 `CREATE UNIQUE INDEX IF NOT EXISTS` 구문 오류가 있어 새 임시 DB에서만 해당 구문의 `IF NOT EXISTS`를 빼고 실행했다. 저장소 SQL은 그대로다. 종료 후 임시 DB와 테스트 로그인 정보를 정리했다.
- **PASS** · 아래 백엔드 테스트 384건(경고 17건), 프런트 17개 파일 168건, 프런트 빌드, Python 변경 파일 7개 정적 검사·포맷 검사. CI와 같은 Gitleaks 8.30.1로 변경 파일과 평가 산출물을 각각 검사한다.
- **PASS** · 시연 캡처 11장과 18턴 비교 보고서를 오프라인 Chrome에서 검사했다. 375·1280px에서 검색, 단계 이동, 확대, 필터 4개, 답변 펼치기와 가로 넘침을 확인했다.
- **안 돌림** · EC2, 운영 DB, 전체 120턴 신규 생성 및 저장소 전체 CI. 로컬 시연과 관련 범위 회귀 검사로 한정했다. 공통 계약·DB 스키마·공유 설정·프런트 소스 변경은 없다.

격리된 테스트 DB 연결 환경변수와 임시 경로는 생략했다. 아래 검사용 명령은 저장소 루트 기준이다. 실제 모델 호출과 브라우저 시연은 별도로 수행했다.

```sh
RUN_MYSQL_TESTS=1 OPENAI_API_KEY='' BUILDWISE_CONSULTATION_PROVIDER=local PYTHONPATH=backend:docs/김경민/파인튜닝데이터/상담평가 HF_HUB_OFFLINE=1 BUILDWISE_RECORDER=off BUILDWISE_RERANKER=lexical .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/hardware_workflow/test_consultation_*.py backend/tests/hardware_workflow/test_pc_consult_api.py backend/tests/hardware_workflow/test_hardware_rag_sources.py docs/김경민/파인튜닝데이터/상담평가/test_score.py backend/tests/companies/test_policy_consultation.py backend/tests/admin/test_policy_rag.py backend/tests/interior/test_consultation.py backend/tests/interior/test_interior_consult_api.py backend/tests/rag/test_routing.py -rs --disable-warnings --tb=short backend/tests/hardware_workflow/test_customer_api.py backend/tests/hardware_workflow/test_pc_purchases.py backend/tests/hardware_workflow/test_pc_admin_api.py backend/tests/admin/test_center.py backend/tests/admin/test_interior_views.py
.venv/bin/ruff check --no-cache backend/app/domains/hardware/pc_consultation/advisor.py backend/app/domains/hardware/pc_consultation/quote_answers.py backend/app/domains/hardware/pc_consultation/service.py backend/tests/hardware_workflow/test_consultation_advisor.py backend/tests/hardware_workflow/test_consultation_service.py backend/app/domains/hardware/pc_consultation/designer.py backend/tests/hardware_workflow/test_consultation_designer.py
.venv/bin/ruff format --no-cache --check backend/app/domains/hardware/pc_consultation/advisor.py backend/app/domains/hardware/pc_consultation/quote_answers.py backend/app/domains/hardware/pc_consultation/service.py backend/tests/hardware_workflow/test_consultation_advisor.py backend/tests/hardware_workflow/test_consultation_service.py backend/app/domains/hardware/pc_consultation/designer.py backend/tests/hardware_workflow/test_consultation_designer.py
(cd frontend && npm test -- src/features/pc-consult src/company-admin --no-cache)
(cd frontend && node node_modules/vite/bin/vite.js build --outDir "$TEMP_UI")
gitleaks dir --config .gitleaks.toml --redact "$file"
```

## 5. 변경 파일

- `backend/app/domains/hardware/pc_consultation/advisor.py`
- `backend/app/domains/hardware/pc_consultation/quote_answers.py`
- `backend/app/domains/hardware/pc_consultation/service.py`
- `backend/tests/hardware_workflow/test_consultation_advisor.py`
- `backend/tests/hardware_workflow/test_consultation_service.py`
- `backend/app/domains/hardware/pc_consultation/designer.py`
- `backend/tests/hardware_workflow/test_consultation_designer.py`
- `docs/김경민/파인튜닝데이터/상담평가/PC_상담_모의결제_통합검증.md`

화면과 질문별 응답을 담은 `pc-payment.html`은 외부 연결이 필요 없는 별도 로컬 보고서로 작성했다. 기존 120턴 결과 파일은 변경하지 않았다.
