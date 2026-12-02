# PC·가구 상담 RAG 완료 점검

2026-12-02. 가구 실행계획의 범위는 한국어 터미널 상담이다. PC 점검은 외부 LLM을 호출하지 않는 실제 상담 함수로 진행했다. [질문별 답변과 근거](../../data/rag/evaluation/consultation_audit_2026-12-02.json)

## 가구 실행계획 판정

| 단계 | 판정 | 확인한 근거와 남은 조건 |
| --- | --- | --- |
| 01 카드·색인 | 확인 | 기존 8장의 안정 ID, 본문, 분류, 출처 15개가 원본과 일치했다. 기존 로컬 색인의 발행처 표시명은 현재 적재기가 만드는 호스트 이름과 달랐다. 상담 후보는 7장이고 나머지 1장은 배치 테스트용이다. |
| 02 질문·라벨 검수 | 사람 검수 대기 | 7개 상황, 10문항의 두 턴과 정답·오답 후보가 있다. 복수 정답, 고객 표현, 기대 답변은 검수표에 승인 대기로 남아 있다. [검수표](../../data/rag/interior/consultation_review.md) |
| 03 자료 보강·데이터 분리 | 분리 확인, 자료 보강 진행 | 기존 8장을 고정한 초기 분할은 학습 4, 검증 3, 최종 3문항이다. 세 분할의 해시와 상황 그룹 분리를 확인했다. 조건 대조 세트는 64/12/12문항이고 세 분할 간 질문·상황 중복 검사를 통과했다. 이번에 추가한 1장은 학습 원본과 별도 관리한다. [초기 분할](../../data/rag/interior/consultation_split_manifest.json) · [조건 대조 분할](../../data/rag/interior/contrast_v2/manifest.json) |
| 04 기본 검색 평가 | 재현 | 원본 기준선의 키워드·벡터·결합 검색 순위와 지표를 재현했다. 초기 검증에서 검색 정답이 있는 문항은 1개다. 나머지 2개는 대화 동작을 본다. [기준선](../../data/rag/interior/consultation_baseline.json) |
| 05 DPR 학습 | 기존 학습 결과 확인 | 두 체크포인트의 SHA-256이 학습 기록과 일치했다. 저장된 가중치를 다시 열어 실제 MiniLM 벡터로 평가했다. 이번 점검에서는 새 학습을 하지 않았다. [첫 학습](../../data/rag/models/interior_dpr/training.json) · [조건 대조 학습](../../data/rag/models/interior_dpr_condition_v2/training.json) |
| 06 후보 비교 | 재현, 기본 모델 유지 | 별도 Qdrant에 원본 8장을 색인해 초기 최종 평가의 질문별 순위와 기본 모델 유지 판정을 재현했다. 초기 최종 검색 문항은 2개이고, 접착식 레일 질문은 근거 부족 동작을 보는 문항이다. [초기 최종 비교](../../data/rag/interior/consultation_final_comparison.json) |
| 07 상담 연결 | 아래 CLI 검증 범위 | 로컬 키워드 경로와 고정 MiniLM을 사용하는 하이브리드 경로를 구분해 점검했다. 웹 고객 상담과 기업별 정책은 별도 범위다. |

## 문서가 없을 때와 상담이 근거를 놓칠 때

| 실제로 재현한 질문 | 원인 | 이번 작업 |
| --- | --- | --- |
| 가구 F02-04·05·07. 오른쪽 가림판, 바닥형 파티션, 공부 구역만 구분하기 | 필요한 문서가 있는데 상담이 후속 문맥을 놓치거나 첫 질문을 범위 밖으로 판정했다. | 두 턴에 걸쳐 필요한 주제의 문서를 찾도록 상담을 수정했다. |
| 가구 F02-06. 모델을 정하지 않은 접착식 레일을 벽지에 설치해도 되는지 | 제품과 표면에 맞는 설치 근거가 없는데 일반 가구 문서를 인용했다. | 제조사·모델·부착면·커튼 무게를 확인한다. 특정 제품에는 해당 제품 조건으로 검증한 자료만 인용한다. |
| 가구 F02-08. 문과 서랍을 열어도 통과할 수 있는지 | 개폐 카드는 찾았지만 도면의 개폐 영역이 통로와 겹쳐도 충돌 통과 메시지만 나왔다. | 가구 충돌 결과를 보이면서 개방 시 통로가 남는지 별도로 확인하도록 안내한다. |
| PC. 배송비·환불 승인과 매장 잔여 수량 | 정책·주문 근거가 없는데 하드웨어 매뉴얼을 인용했다. | 판매처 확인을 안내하고 부품 자료 인용을 멈춘다. |
| PC. 정확한 소문자 품번, 존재하지 않는 품번, 모델 없는 부품 장착 질문 | 품번 메타데이터를 놓치거나 비슷한 제품의 사양을 제시했다. | 정확 품번 조회를 재사용하고 제품을 식별할 정보가 부족하면 모델을 확인한다. |

가구 평가 10문항 중 정답 카드가 있는 7문항에서, 키워드 상담이 정답을 한 장 이상 인용한 횟수는 첫 턴 **6→7**, 후속 턴 **5→7**이었다. 보강 후 하이브리드 상담도 양쪽 모두 7/7이었다. 여러 카드를 보여 줄 수 있어 이 값으로 답변 전체의 정확도를 판단할 수는 없다. 나머지 3문항에서는 미확인 레일 설치 보류, 치수 정정 후 기존 도면 보류, 대상이 불분명한 치수 재질문을 확인했다. 모델을 밝힌 추가 질문은 보조 카드 09와 공식 출처를 받았다. 다른 브랜드의 미확인 레일은 출처 없이 추가 정보를 요청했다.

PC 평가는 같은 60문항을 설문·선택 부품이 없는 로컬 상담 함수에 넣었다. 분모는 답변 가능 30문항, 비슷한 근거를 구별하는 20문항, 정보 부족 10문항이다. 부품 근거 99개를 사용했다.

| PC 상담 지표 | 변경 전 키워드 | 변경 후 키워드·품번 조회 | 기존 DPR 하이브리드·품번 조회 비교 실험 |
| --- | --- | --- | --- |
| 답변 가능, 정답 근거 1위 / 상위 3개 | 27 / 29 | 28 / 30 | 26 / 30 |
| 유사 근거 구별, 정답 근거 1위 / 상위 3개 | 12 / 18 | 12 / 18 | 16 / 18 |
| 정보 부족, 출처 없이 확인 안내 | 0/10 | 10/10 | 10/10 |

키워드 경로에서 MSI 메모리 지원 메뉴와 ThinkPad 메모리 슬롯·부품 조회는 정답 근거가 상위 3개 밖이었다. 별도 실행기에 기존 PC DPR을 연결해도 ThinkPad 질문은 해결되지 않았다. 이들 평가 문항은 회귀 확인용으로 유지한다. 새 학습에는 다른 제품·표현의 정답과 유사 오답을 별도로 검수해야 한다. 비교 실험은 인코더만 외부 Python으로 연결했고 동일한 상담 함수·기존 가중치·검색 저장소를 사용했다. [기본 질문](../../data/rag/evaluation/consultation_40.jsonl) · [대조 질문](../../data/rag/evaluation/contrast_20.jsonl)

## 자료 추가 후 검색기 비교

같은 12개 조건 대조 질문, 같은 체크포인트와 검색 설정으로 비교했다. 각 칸은 정답 문서가 **1위 / 상위 3위**에 든 질문 수다. 제품명으로 한 번 더 거르는 실제 상담의 인용 결과는 별도로 점검한다.

| 결합 검색 | 원본 8장 | 보강 9장 |
| --- | --- | --- |
| 기본 MiniLM | 7 / 11 | 6 / 11 |
| 초기 DPR | 5 / 10 | 4 / 10 |
| 조건 대조 DPR | 5 / 11 | 6 / 11 |

기본 모델은 보강 후 I2-H02-A의 정답 순위가 1위에서 3위로 내려갔다. 조건 쌍에서 양쪽 정답이 각각 유사 오답보다 앞선 경우는 보강 후 기본 모델 2/6쌍, 조건 대조 DPR 3/6쌍이다. 이 12문항으로 전체 상담 정확도나 모델 채택 우위를 결론내리기 어렵다. 새 카드의 제조사 사양은 원문이 다루는 두 제품 버전에 한정했다. 9장의 임베딩 입력 최대 길이는 113토큰, 한도는 128토큰이었다. [보조 카드](../../data/rag/interior/consultation_supplement.jsonl) · [브랜드 공식 제품 설명](https://urbanconcepts.se/en/products/selfadhesive-curtain-track)

## 기업별 정책 상담의 초기 점검

실제 앱 구성에서 기업 등록·정책 문서 업로드 경로를 찾지 못했다. 새 PC 게스트 세션 두 개는 모두 같은 고정 기업에 연결됐다. PC 요금 등록 CLI는 기존 기업의 견적 계산용이다. 기업별 문서 인용은 해당 판매처로 귀속된 세션, 정책 등록, 기업 범위를 적용한 검색과 인용, 서로 다른 조건을 가진 두 판매처의 검증이 필요하다. 실제 판매사의 배송·설치 정책은 제공되지 않았다. [앱 초기화](../../backend/app/main.py) · [견적 요금 등록](../../backend/app/db/register_pc_policy.py)

실제 메시지 API에서 같은 배송 정책 질문을 보냈을 때, 변경 전에는 두 세션 모두 부품 문서 3개를 받았다. 변경 후 두 세션 모두 HTTP 200, 인용 0개로 배송비와 예정일을 판매처에서 확인하도록 안내했다. 별도 시험에서 가상 제조사 두 곳과 겹치는 제품 별칭을 검증한 범위는 공개 제품 사양의 출처 매칭이다. 서로 다른 판매사의 비공개 정책 격리와 신규 가입부터의 실증은 미완료다. 기업 등록·정책 업로드용 공통 API에는 계약 변경 PR이 필요하다.

후속 작업에서 운영자가 기업·공개 정책 문서를 등록하고 기존 PC 메시지 API와 가구 상담 CLI가 해당 기업의 문서를 인용하는 과정을 검증했다. 신규 판매사의 웹 자가 등록과 실제 판매사 정책 검증은 남아 있다. [운영자 등록 방법과 기업별 인용 결과](company-policy-consultation.md)

## 재현

저장소 루트에서 실행한다. 아래의 `ENCODER_PYTHON`은 ONNX Runtime과 FastEmbed가 설치된 로컬 Python 경로다. 현재 환경은 프로젝트 Python 3.14.10과 인코더 Python 3.13.12, ONNX Runtime 1.23.0, FastEmbed 0.9.1을 사용했다. 가상 도면·질문에는 시험값을 사용했다.

```sh
export PYTHONPATH=backend
workdir=$(mktemp -d)
.venv/bin/python -m app.domains.interior.consultation.benchmark --encoder-python "$ENCODER_PYTHON" > "$workdir/baseline.json"
.venv/bin/python -m app.domains.interior.consultation.compare_dpr --encoder-python "$ENCODER_PYTHON" --candidate-index "$workdir/candidate" --report "$workdir/comparison.json"
.venv/bin/python -m app.domains.interior.consultation index --encoder-python "$ENCODER_PYTHON" --index-path "$workdir/current"
.venv/bin/python -m app.domains.interior.consultation consult --encoder-python "$ENCODER_PYTHON" --index-path "$workdir/current" -q 'Urban Concepts 접착식 커튼 레일을 벽지에 쓸 수 있나요?'
.venv/bin/python -m pytest -q backend/tests/interior backend/tests/hardware_workflow/test_consultation_advisor.py backend/tests/hardware_workflow/test_consultation_service.py backend/tests/rag/test_routing.py
```

### 검사 결과

| 검사 | 결과 |
| --- | --- |
| 위의 상담·검색 관련 pytest | PASS, 86개 |
| 변경한 Python 파일 13개에 `ruff check`, `ruff format --check` | PASS |
| `backend/`에서 `RUN_MYSQL_TESTS=0 BUILDWISE_RECORDER=off HF_HUB_OFFLINE=1 ../.venv/bin/python -B -m pytest -q --tb=line -p no:cacheprovider tests` | FAIL, 통과 471개, 실패 1개, 오류 2개, 제외 7개 |
| 실패 1개 | `test_api_contract_has_no_breaking_changes`가 읽는 [기존 QA 계약 비교 목록](../../backend/tests/unit/inventory.json)에 경로 불일치가 남아 있다. 별도로 앱이 생성한 OpenAPI 전체를 [저장된 계약](../../contracts/pc-consult.openapi.json)과 비교한 결과는 일치했다(30개 경로). |
| 오류 2개 | 로컬 Python 3.14에 ONNX Runtime이 없어 토큰 길이 및 한국어 벡터 검색 테스트가 시작되지 않았다. 고정 모델을 기존 Python 3.13 ONNX 실행기에 연결해 같은 두 테스트를 다시 돌린 결과는 2개 PASS였다. |
| 안 돌림 | MySQL 통합 테스트 7개는 명시적 실행 대상이다. 브라우저 상담과 외부 LLM 응답은 이번 로컬 상담 평가 범위에서 제외했다. |

공통 계약, DB 스키마·마이그레이션, 공유 설정, 의존성 변경은 없다.

### 변경 파일

- PC 상담의 판매처 질문·품번·부품 식별 처리 — `backend/app/domains/hardware/pc_consultation/{advisor,candidate_answers,service}.py`, `backend/app/rag/routing.py`, `backend/tests/hardware_workflow/test_consultation_advisor.py`.
- 가구 상담의 대화 문맥·출처·색인·인코더 연결 — `backend/app/domains/interior/consultation/{__main__,benchmark,encoder,requirements,retrieval,service}.py`, `backend/tests/interior/{test_consultation,test_interior_index}.py`.
- 근거와 기록 — `data/rag/interior/consultation_supplement.jsonl`, `data/rag/evaluation/consultation_audit_2026-12-02.json`, 이 문서. 로컬 가구 상담 색인에는 카드 9장이 들어 있다.

## 고객 견적 상담 검증

PC는 실제 Chrome과 메시지 API를 연결해 “150만 원 안에서 게임용 PC 맞춰줘”로 개인용 신규 조립 설문에 150만 원과 게임 용도가 반영되는 것을 확인했다. 같은 메시지 API에서 화면 목표를 이어 말하면 앞서 정한 예산과 용도를 유지한다. 카탈로그에서 시험용 CPU 하나를 선택해 75,993원 소계와 1,424,007원 잔액을 대조했다. 이번 검증에서 외부 모델로 새 PC 전체 조합을 생성하고 최종 주문을 승인하는 흐름은 실행하지 않았다.

가구 CLI는 실제 데모 판매사 DB에서 방 320×400cm, 예산 50만 원에 데이베드 프레임과 책상을 조회했다. 참고가는 각각 241,385원, 69,463원으로 합계는 310,848원이었다. 30만 원으로 예산을 바꾸면 10,848원 초과를 안내했고, 침대를 이미 보유한다고 하자 책상만 남겼다. 데모 재고와 IKEA UK 표시가의 원화 환산 기준을 답변에 표시한다. [고객 사용 방법](../../README.md#가구-고객-견적-상담)

| 이번 변경 | 파일 |
| --- | --- |
| PC 견적 대화와 계산 | `backend/app/domains/hardware/pc_consultation/{quote_answers,service}.py`, `backend/tests/hardware_workflow/{test_pc_consult_api,test_consultation_service}.py` |
| 개인용 화면의 설문 연결 | `frontend/src/features/pc-consult/{quoteIntake.ts,quoteIntake.test.ts,state.ts,PcConsult.tsx,IntegratedWorkspace.tsx}`, `frontend/src/features/chat/ChatPanel.tsx`, `frontend/e2e/quote-intake.spec.ts` |
| 가구 견적 대화와 카탈로그 조회 | `backend/app/domains/interior/consultation/{__main__,quote_dialogue,quote_catalog}.py`, `backend/tests/interior/{test_quote_dialogue,test_quote_catalog}.py` |
| 실행 방법과 검증 기록 | `README.md`, 이 문서 |

저장소 루트에서 실행한 관련 검사는 다음과 같다.

```sh
PYTHONPATH=backend BUILDWISE_RECORDER=off HF_HUB_OFFLINE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/interior backend/tests/hardware_workflow/test_consultation_service.py backend/tests/hardware_workflow/test_pc_consult_api.py backend/tests/hardware_workflow/test_consultation_advisor.py
npm --prefix frontend test
npm --prefix frontend run build
```

관련 백엔드 테스트는 115개, 프론트엔드 단위 테스트는 347개 PASS였다. Chrome E2E 3개는 시험용 API로 첫 견적 접수, 응답 대기 중 설문 보존, 진행 중인 설계 변경을 확인했다. 실제 메시지 API와 Chrome 연결도 별도로 확인했다. 프론트 빌드·린트와 변경된 Python 파일의 Ruff 검사도 통과했다.

`backend/`에서 `RUN_MYSQL_TESTS=0 BUILDWISE_RECORDER=off HF_HUB_OFFLINE=1 ../.venv/bin/python -B -m pytest -q -p no:cacheprovider --tb=line tests`로 실행한 전체 결과는 517개 통과, 실패 1개, 오류 2개, 제외 8개였다. 기존 QA 계약 목록 검사 1개가 실패했고 Python 3.14의 ONNX Runtime 부재로 기존 벡터 검사 2개가 시작되지 않았다. 선택 실행인 MySQL 검사 8개는 이번 전체 검사에서 제외했다. 실행 중인 앱의 OpenAPI는 저장된 계약과 일치했다. 공통 계약·DB 스키마·공유 설정 변경은 없다.
