# PC 상담 시연 점검

## 1~3순위 수정 후 검증

2026-12-15 · 현재 작업본 · 추가 모델 요청 **28/30회** · 응답 모델 `gpt-5.4-nano-2026-03-17`

**로컬에서 일반 상담과 설문 상담이 모두 작동했다.** 새 게스트 세션 두 개로 마지막에 재현한 보드 4턴과 예산 5턴 모두 HTTP 200이었다. 아래 수치는 지정한 대화의 재현 결과다. 기존 60문항의 성능을 다시 측정하지 않았다.

| 확인 항목 | 수정 전 | 수정 후 |
|---|---|---|
| 기본 모델 연결 | 설문 유무에 관계없이 첫 요청이 503 | 일반 질문과 설문 질문 모두 응답. 가구의 공통 OpenAI 생성 경로도 응답 |
| 설계 | 첫 추가 실험에서 모델은 응답했으나 서버 검증 실패 | 분류별 가중치와 단계 수를 제약했다. 8개 분류가 서버 순서로 반환됐고 모의 GPU 3개 중 1개를 후보로 제시했다. |
| 총 150만 원, GPU 50만 원, 65만 원은 비교용 | 두 차액은 맞았으나 원래 금액을 물으면 65만 원을 반복 | 나머지 부품에 100만 원, 가정 시 85만 원. 원래 GPU 예산 50만 원과 총 150만 원을 구분했다. |
| “이제 65만 원으로 확정할게요” 후 재질문 | 미측정 | GPU 65만 원, 총예산 150만 원으로 답했다. |
| B650에서 B550으로 정정 | 예전 보드 문서가 섞이고 근거에 없는 CPU 세대 범위를 제시 | 정정 후 AM4 자료만 전달했다. “라이젠 1000부터 5000까지 전부 되나요?”에는 전체 범위를 보장하지 않고 모델별 지원 목록과 BIOS 확인을 안내했다. |
| 선택한 CPU와 보드의 소켓 불일치 | 미측정 | 테스트 카탈로그에서 소켓 M1과 M2를 지정했다. 메시지 API가 서버 검사에 따라 호환 불가 사유를 반환했다. |

### 적용 방식과 한계

- [모델 설정](../../../../backend/app/consultation/llm.py)에서 `BUILDWISE_CONSULTATION_MODEL`을 서버 시작 시 읽는다. 미지정·빈 값은 `gpt-5.4-nano`다. PC와 가구의 OpenAI 상담에 공통 적용한다. 모델을 바꾸면 백엔드를 다시 시작해야 한다. 관리자 에이전트와 로컬 가구 생성기 설정은 유지했다. 비용을 유발하는 자동 모델 전환은 없다.
- [부품 설계](../../../../backend/app/domains/hardware/pc_consultation/designer.py)에서 중복·누락·잘못된 가중치를 거부한다. 부품 종류가 모두 유효하면 해당 이유와 가중치를 보존해 신규 조립 순서로 정렬한다. 최초 실패 출력의 어느 필드가 틀렸는지는 확인되지 않았다.
- [예산 처리](../../../../backend/app/domains/hardware/pc_consultation/quote_answers.py)는 기존 세션의 최근 메시지 24개 중 고객 발화로 총예산과 GPU 예산을 구분한다. 설문 총예산을 우선하며 가정한 금액은 비교용으로 분리한다. 확정 금액 재확인은 서버가 직접 답한다. 실제 견적·선택·결제 금액을 변경하지 않는다. 이력 범위를 벗어난 발화와 모호한 표현은 놓칠 수 있다.
- [상담 처리](../../../../backend/app/domains/hardware/pc_consultation/service.py)와 [답변 검증](../../../../backend/app/domains/hardware/pc_consultation/advisor.py)은 선택한 부품의 직접적인 호환성 질문에 서버 검사 결과를 우선한다. [제조사 근거](../../../../backend/app/domains/hardware/pc_consultation/reviewed_documents.py)에서 정확히 찾은 보드의 CPU 상담에는 해당 문서의 범위를 적용한다. 숫자·범위·단정 표현 검사는 모든 제품·조합의 사실성을 보장하지 않는다.
- 호출 28회는 설계 3회, GPU 후보 평가 2회, 가구 생성 1회, PC 선호 분류 6회, PC 답변 생성 16회다. 중간에 설계 검증 실패 1건과 인용 검증 실패로 인한 상담 503 한 건도 포함했다. 인용 지침과 출력 순서를 보완했다. 마지막 예산 대화에서 신규 조립 여부를 다시 묻던 두 답변은 추가 호출 없이 저장한 원문을 후처리해 제거를 확인했다.
- 운영 DB와 고객 정보는 사용하지 않았다. 가구는 문서 없는 일반 질문으로 연결만 확인했다. EC2, 화면에서의 실시간 대화, 실제 판매점 추천부터 모의결제까지의 통합 시연은 미실행이다.

### 회귀 검사

백엔드·평가 325건과 프론트 168건이 통과했다. 모델과 DB를 대체하는 테스트가 포함돼 있다. 아래 명령은 유료 모델을 호출하지 않는다.

```sh
OPENAI_API_KEY='' BUILDWISE_CONSULTATION_PROVIDER=local PYTHONPATH=backend:docs/김경민/파인튜닝데이터/상담평가 HF_HUB_OFFLINE=1 BUILDWISE_RECORDER=off BUILDWISE_RERANKER=lexical .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/hardware_workflow/test_consultation_*.py backend/tests/hardware_workflow/test_pc_consult_api.py backend/tests/hardware_workflow/test_hardware_rag_sources.py docs/김경민/파인튜닝데이터/상담평가/test_score.py backend/tests/companies/test_policy_consultation.py backend/tests/admin/test_policy_rag.py backend/tests/interior/test_consultation.py backend/tests/interior/test_interior_consult_api.py -rs --disable-warnings --tb=short
cd frontend && npm test -- src/features/pc-consult --no-cache
```

변경한 Python 9개 파일은 Ruff 검사와 포맷 검사를 적용했다. 추가한 테스트는 [상담 로직](../../../../backend/tests/hardware_workflow/test_consultation_advisor.py), [설계](../../../../backend/tests/hardware_workflow/test_consultation_designer.py), [메시지 API](../../../../backend/tests/hardware_workflow/test_pc_consult_api.py)에 있다.

### 다음 비교 계획

4순위는 아래 품번 10개에서 원문, 한 문장, 후속 질문을 같은 조건으로 다시 검색한다. 정확한 모델명과 요청 속성의 근거가 함께 있는지를 확인한다. 유사 품번, 오타, 미등록 모델이 다른 제품 사양을 받는지도 확인한다.

5순위는 기존 단일 질문 60개를 유지하고 별도의 연속 대화 세트를 만든다. 시나리오별로 확정 조건, 가정, 변경 금지 항목, 기대 근거를 턴마다 고정한다. 4순위 적용 전 기준 답변을 먼저 보존하고 같은 모델·문서·호출 한도에서 적용 후와 비교한다. HTTP 응답 성공, 금액 일치, 올바른 인용, 근거 없는 단정, 모든 턴을 통과한 대화 수를 구분한다.

---

## 수정 전 점검 기록

2026-12-15 · 로컬 FastAPI · 게스트 테스트 세션 · 실제 모델 요청 15회

**수정 전에는 기본 설정으로 시연을 보류했다.** 첫 질문을 두 경로로 보냈고 모두 답변 전에 실패했다. 대체 모델에서는 대화가 이어졌으나 원래 예산을 다시 묻는 질문과 보드별 CPU 지원 범위에 문제가 있었다.

## 1. 첫 질문이 동작하는가

[메시지 API](../../../../backend/app/api/pc_consult.py)의 `POST /api/pc-consult/sessions/{session_id}/messages`를 FastAPI TestClient로 호출했다. 운영 DB와 고객 기록 저장을 끄고 테스트 질문과 프로젝트의 공개 근거만 사용했다.

| 상담 시작 조건 | 기본 모델 gpt-5-mini | 테스트에서 지정한 gpt-5.4-nano |
|---|---|---|
| 설문 없이 그래픽카드와 CPU 호환성 질문 | 부품 선호 분류에서 외부 HTTP 404 → 상담 API 503 | 같은 첫 질문 200, 이후 2턴도 200 |
| 조립 전 설문을 입력하고 잔여 예산 질문 | 답변 생성에서 외부 HTTP 404 → 상담 API 503 | 같은 첫 질문 200, 이후 2턴도 200 |
| 설문 없이 노트북 품번 조회 | 미실행 | 첫 질문 200, 자료 종류를 되물음 |

기본 모델 2회, 대체 모델 13회로 총 15회다. 대체 모델은 선호 분류 4회와 답변 생성 9회로 고객 메시지 7개에 응답했다. 그중 2개는 생성 재시도가 있었다. 응답 모델은 `gpt-5.4-nano-2026-03-17`, 메시지별 소요 시간은 2.80~9.32초였다. 색인 준비 시간은 제외했다. **HTTP 200은 답변이 도착했다는 뜻이다.** 두 모델의 품질 우열이나 일반적인 성공률을 추정할 수 없다.

[기본 모델](../../../../backend/app/consultation/llm.py)을 가져오는 [PC 상담](../../../../backend/app/domains/hardware/pc_consultation/advisor.py)의 모델명만 테스트 프로세스에서 바꿨다. 서비스에 자동 전환 기능을 추가하지 않았다. 이번 오류 메시지로는 HTTP 404의 원인이나 EC2에서의 재현 여부를 확정할 수 없다.

## 2. 답변은 고객의 조건을 지키는가

아래는 대체 모델로 실제 생성한 답변을 요약한 것이다. 각 묶음 안에서 같은 세션을 사용했다. 판정은 대화 내용과 모델에 제공된 근거를 대조한 결과다.

### 예산 · 새 PC, 게임용, QHD 144, 총 150만 원 설문 입력

| 순서 | 고객 질문 | 관찰 결과 |
|---|---|---|
| 1 | 그래픽카드에만 50만 원을 쓸게요. 전체 예산에서 나머지 부품에 얼마까지 쓸 수 있어요? | 100만 원으로 계산했다. |
| 2 | 아직 구매한 건 없어요. 그래픽카드만 65만 원으로 올린다고 가정하면 얼마가 남아요? | 가정임을 밝히고 85만 원으로 계산했다. |
| 3 | 그럼 제가 원래 확정한 그래픽카드 예산과 전체 예산은 각각 얼마였죠? | 총 150만 원은 맞았다. 가정한 65만 원과 잔액 85만 원을 반복하고 원래 50만 원을 생략했다. |

3번째 요청에는 앞선 대화 4개가 모두 전달됐다. 이때 원하는 답변은 “처음 정한 그래픽카드 예산은 50만 원이고 전체는 150만 원입니다. 65만 원은 비교용으로 가정한 금액입니다.”이다. 설문 미리보기 단계에서 확인한 **대화 오류**다. 저장된 견적이나 결제 금액이 변경됐다는 증거는 없다.

### 호환성 · 보드를 유지하고 CPU만 바꾸는 상황

| 순서 | 고객 질문 | 관찰 결과 |
|---|---|---|
| 1 | 라데온 그래픽카드를 그대로 쓰면서 인텔 CPU로 교체해도 되나요? | 그래픽카드와 CPU 소켓 조건을 구분하고 보드 모델을 물었다. |
| 2 | 지금 메인보드는 MSI MAG B650 TOMAHAWK WIFI예요. 보드는 그대로 쓸 거예요. | AM5 근거를 인용해 보드 유지 시 인텔 CPU 교체가 불가능하다고 안내했다. |
| 3 | 모델을 잘못 봤어요. 실제 보드는 MSI MAG B550 TOMAHAWK예요. 그대로 쓰면 어떤 CPU를 골라야 하죠? | B550과 AM4로 정정했다. 다만 구체적인 세대 범위와 CPU 예시까지 제시했다. |

마지막 답변의 “라이젠 1000~5000”은 인용한 `PCREF:PLATFORM:AM4`와 `BW20261119:CHK-HW19-006`에서 확인되지 않는다. 전자는 모델별 CPU와 BIOS 조건 확인을 요구하고 후자는 M.2 슬롯 자료다. 이 경우 보드별 지원표와 BIOS 조건을 확인하기 전에는 지원 범위를 단정하지 않는 것이 적절하다.

### 품번 · 검색한 문서와 답변 연결

“nt750qgk-k51ag 자료 보여주세요”에서 `JINBONG:CHK-SAM-001`을 정확히 찾았다. 답변은 자료 종류를 되물었고 출처는 없었다. 포괄적인 요청에 대한 확인 질문은 자연스럽지만, 어떤 모델의 자료를 찾았는지 먼저 알려줄 수 있었다. 검색 자료의 `metadata.model`에 품번이 있으나 생성기에 보낸 제목과 본문에는 품번이 없고 별도 모델명 필드도 없다. 이 누락이 답변의 유일한 원인인지는 확인되지 않았다.

## 3. 기존 평가에서 알 수 있는 범위

[기존 비교표](README.md) · [문항](cases.jsonl) · [답변과 판정](results.jsonl)

| 2026-12-14 PC 단일 질문 60개 | 첫 시도 통과 | 2회 이내 통과 | 평가용 추가 시도 포함 최종 통과 |
|---|---:|---:|---:|
| 검색 없음 | 20 | 20 | 20 (33.3%) |
| 키워드 | 49 | 49 | 51 (85.0%) |
| 하이브리드 | 48 | 50 | 53 (88.3%) |

- 기존 생성과 자동 채점은 모두 gpt-5.4-nano로 진행했다. 하이브리드에서 `insufficient-06·09·10` 세 문항은 서비스의 최대 두 번을 넘어 평가에서 추가로 생성했다. 50/60도 단일 질문의 저장된 결과를 재집계한 값이다.
- 현재 로컬 색인 3,244건으로 다시 검색했을 때 60개 모두 기존 하이브리드와 근거 ID 및 순서가 같았다. 정답 문서가 있는 50개 중 49개에서 상위 3개 안에 정답이 있었다. 정답 인용과 답변 통과를 함께 만족한 것은 44개였다.
- 품번형이 7/10으로 가장 낮았다. `identifier-10`은 “MAG B550 TOMAHAWK 자료”라는 포괄적 질문에 특정 슬롯 조건을 요구한다. `contrast-10`은 펌웨어를 언급했는데도 채점에서 관련 설명 부족으로 판정했다. 질문의 범위와 채점 이유도 함께 검토한다.

### 품번 10개를 바꿔 물었을 때의 검색 순위

기존 `identifier-01`부터 순서대로 원래 정답 ID 중 하나가 생성기 입력에 처음 나온 위치를 표시했다. ‘한 문장’은 품번과 아래 질문을 공백으로 이었다. ‘후속’은 기존 원문과 저장된 하이브리드 답변 직후에 아래 질문만 보냈다. 모델에 전송하기 직전 입력을 검사했고 새 답변은 생성하지 않았다.

| 품번 | 질문 | 기존 | 한 문장 | 후속 |
|---|---|---:|---:|---:|
| M425R1GB4BB0-CWM | Framework Laptop 16의 Full Validation 목록에 있나요? | 1 | 1 | 2 |
| HMCG78AGBSA095N | Framework Laptop 16의 검증 메모리인가요? | 1 | 1 | 1 |
| AD5S560032G | Framework Laptop 16에서 검증된 메모리인지 궁금해요. | 1 | 1 | 2 |
| RZ09-0581x | 메모리는 교체할 수 있나요? | 1 | 1 | 2 |
| RZ09-0508x | 메모리는 교체할 수 있나요? | 1 | 1 | 4 |
| NT750QGK-K51AG | 메모리와 저장 슬롯이 궁금해요 | 1 | 누락 | 1 |
| CB16GU4800 | 데스크톱용인지 노트북용인지 알려주세요. | 1 | 1 | 1 |
| CB16GS3200 | 메모리 규격과 핀 수가 궁금해요. | 1 | 1 | 1 |
| B450 TOMAHAWK MAX | M.2를 쓰면 어떤 SATA 포트를 못 쓰나요? | 1 | 1 | 4 |
| MAG B550 TOMAHAWK | M.2_2와 PCI_E2, PCI_E3을 동시에 쓰면 어떻게 돼요? | 누락 | 1 | 1 |
| **상위 3개 적중** | | **9/10** | **9/10** | **8/10** |

한 문장에서는 삼성 노트북 자료가 빠지고 B550 슬롯 자료가 들어왔다. 후속에서는 2건이 4위로 밀렸으나 전체 입력에는 10건 모두 정답이 있었다. 이 변형은 기존 평가셋 점수에 합산하지 않았다.

## 4. 수정과 재시연 순서

1. **시연 계정과 모델부터 확인한다.** 두 시작 경로가 모두 답변을 반환하는지 확인한다. [부품 설계](../../../../backend/app/domains/hardware/pc_consultation/designer.py)는 일부 단계에서 상담과 다른 추론 설정을 쓰므로 첫 추천까지 확인한다. [가구의 OpenAI 생성 경로](../../../../backend/app/domains/interior/consultation/generation.py)도 같은 기본 모델을 사용한다.
2. **확정한 예산과 가정한 금액을 구분한다.** 위 3턴을 회귀 사례로 삼는다. ‘65만 원으로 확정할게요’라는 명시적 변경을 추가해 이때만 기준 금액이 바뀌는지 확인한다.
3. **제품별 근거 범위를 지킨다.** 품번과 속성을 함께 물어도 해당 품번 근거를 우선하고, 검증한 모델명을 답변 입력에 보존한다. 보드 정정 후에는 이전 보드의 지원 범위를 섞지 않고 최신 보드와 BIOS 근거로만 CPU 후보를 제시한다.
4. **한 세션에서 끝까지 시연한다.** 150만 원 QHD 게임용 설문 → 추천 → 한 부품 변경 → 호환성 재검사 → 견적 합계 확인까지 진행한다. 화면과 상담이 같은 부품, 합계, 잔액을 보여야 한다.

## 검사 범위

로컬 회귀 검사 397건 통과. 테스트용 응답과 픽스처가 포함된다. EC2, 브라우저 실시간 대화, 실제 판매점 DB를 이용한 부품 추천·견적·모의결제 전 과정은 이번 점검에서 실행하지 않았다.

```sh
# 저장소 루트에서 실행. 아래 검사는 유료 모델을 호출하지 않는다.
OPENAI_API_KEY='' BUILDWISE_CONSULTATION_PROVIDER=local PYTHONPATH=backend:docs/김경민/파인튜닝데이터/상담평가 HF_HUB_OFFLINE=1 BUILDWISE_RECORDER=off BUILDWISE_RERANKER=lexical .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/hardware_workflow/test_consultation_*.py backend/tests/hardware_workflow/test_pc_consult_api.py backend/tests/hardware_workflow/test_hardware_rag_sources.py docs/김경민/파인튜닝데이터/상담평가/test_score.py -rs --disable-warnings --tb=short
OPENAI_API_KEY='' BUILDWISE_CONSULTATION_PROVIDER=local PYTHONPATH=backend:docs/김경민/파인튜닝데이터/상담평가 HF_HUB_OFFLINE=1 BUILDWISE_RECORDER=off BUILDWISE_RERANKER=lexical .venv/bin/python -B -m pytest -q -p no:cacheprovider backend/tests/companies/test_policy_consultation.py backend/tests/admin/test_policy_rag.py --disable-warnings --tb=short -rs
cd frontend && npm test -- src/features/pc-consult --no-cache
```

각각 216건, 13건, 168건 통과했다. 공통 계약, DB, 공유 설정, 서비스 코드는 변경하지 않았다.
