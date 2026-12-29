# BUILDWISE

판매점의 상품·재고·정책을 연결해 고객의 질문을 **검증 가능한 견적**으로 바꾸는 B2B2C 상담 플랫폼입니다.  
SK네트웍스 Family AI 캠프 35기 · 최종 프로젝트 6팀

| 멤버 | 역할과 주요 기여 |
| :--- | :--- |
| [@dltpgml1112](https://github.com/dltpgml1112) | **PM · 고객 경험**<br>[고객 화면·2D 오피스·음성 상담](#고객-화면과-음성-상담), 공통 API 계약과 CI 구축, [음성 인식 개선](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/pull/128) |
| [@kimgyeongmin<wbr>5348](https://github.com/kimgyeongmin5348) | **상담 AI · 데이터**<br>[판매점 DB와 PC 견적](#판매점-db와-pc-견적-검증), [RAG와 견적 검증](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/pull/26), [V5·V12 학습](#pc-상담-모델-학습)과 [상용 모델 비교](#상용-모델-비교), RunPod 추론·EC2 배포 |
| [@SKN35<wbr>shimsungwook](https://github.com/SKN35shimsungwook) | **기업 관리 · 업무 자동화**<br>[관리자 화면과 업무 자동화](#기업-관리와-발주-승인), [MySQL 연동](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/pull/145), 이슈 분류·매출 집계·재고·발주 승인 |
| [@rupria](https://github.com/rupria) | **QA · 평가 자동화**<br>[단위·모듈·인수 테스트](#qa-자동화와-결함-분석) 설계, [RAG 평가셋과 리포트](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/pull/157) 구축, 배포 답변 검증 |

[서비스 구조](#서비스-구조) · [사용 모델](#사용-모델) · [상용 모델 비교](#상용-모델-비교) · [파인튜닝](#pc-상담-모델-학습) · [RAG 실험](#근거-검색과-rag-평가) · [기능별 설계](#기술-설계) · [QA](#검증-결과) · [배포](#배포와-운영) · [실행](#pc-상담-실행)

**주요 실험**　[합성 상담 1,200건](#상용-모델-비교) 중 428건은 서버가 모델 호출 없이 답했습니다. 전체 답변의 자동 통과율은 자체 모델 81.8%, GPT-4o mini 82.2%, GPT-4.1 mini 85.7%, GPT-6 Luna 90.6%였습니다.

## 어떤 문제를 풀었나요?

> “150만 원으로 게임용 PC를 맞추고 싶어요. 모니터 가격도 포함이에요.”

모니터 비용을 뺀 **본체 예산**을 고객에게 확인한 뒤, 판매점 재고에서 조립 가능한 부품을 찾습니다. [브라우저 테스트](frontend/e2e/quote-intake.spec.ts)

### 판매점이 상담 모델과 견적 계산을 관리하는 방법

[삼성SDS의 2026년 5월 조사](https://www.samsungsds.com/kr/insights/enterprise-genai-usage-survey_part2.html)에서 국내 기업·공공기관 재직자 1,750명 중 52%가 AI 에이전트 사용 시 보안·데이터 유출을 우려했습니다(복수 응답).

- **상담을 어디서 처리할지 선택합니다.** 모델을 사용한 합성 상담 772건에서 GPT-6 Luna 구성은 OpenAI API를 1,190회 호출했습니다. 같은 상담을 [직접 운영하는 모델](MACBOOK_RUNPOD.md)로 처리할 때는 상담 추론용 OpenAI 호출이 0회였습니다. 이때 외부 GPU 서비스인 RunPod에 1,231회 요청했습니다. 음성·관리자 기능의 API 설정은 별도입니다.
- **견적 금액은 서버가 계산합니다.** [PC 모의시험 576건](scripts/rag_ml/pc_sft/v12/README.md#6-실측-결과와-한계)에서 V12가 생성한 답변은 454건(78.8%)이 통과했습니다. 유형을 미리 아는 금액 관련 192건에 계산 코드를 적용하면 전체 통과 건수가 530건(92.0%)으로 **76건 늘었습니다.**

## 서비스 구조

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/architecture.svg#pause">
  <img src="docs/architecture.svg" alt="React 고객·관리자 화면에서 FastAPI로 이어지는 PC 상담, 가구 배치, 기업 운영 경로와 MySQL, Qdrant, 상담 모델, 업무 저장소">
</picture>

서버가 판매점 데이터로 **호환성·배치·금액을 검증**하고, 상담 모델이 결과와 근거를 설명합니다.

**기능별 흐름도**　[음성 상담](#고객-화면과-음성-상담) · [PC 견적](#판매점-db와-pc-견적-검증) · [가구 배치](#가구-배치와-견적-상담) · [발주 승인](#기업-관리와-발주-승인) · [검색 평가](#검색에-실패한-질문과-채점할-수-없는-질문-구분하기)

[구성도](docs/architecture.svg)와 기능별 흐름도는 SVG 원본을 내려받아 브라우저에서 열면 경로나 단계를 선택하고 재생을 멈출 수 있습니다.

<details>
<summary><strong>로그인 없이 PC와 가구 상담 체험하기</strong></summary>

[화면 실행 안내](#화면만-빠르게-체험하기)에 따라 프론트엔드를 실행한 뒤 [시작 화면](http://localhost:5173)을 엽니다.

## PC 시연 화면

[PC 시연 화면](http://localhost:5173/?demo)에서 **개인용 → 개인용 시연으로 시작**을 선택합니다.

## 가구 고객 상담 화면

시작 화면에서 **개인용**을 누르고 판매점으로 인테리어를 고릅니다. 로그인하면 그 판매점 상품으로, **로그인 없이 가구 상담 시작**을 누르면 저장소에 담긴 상품 68개로 상담합니다.

방 크기를 적으면 방이 그 치수로 그려집니다. 가구를 고르고 끌거나 화살표로 옮기면 겹치는 곳, 문을 막는 곳, 걸어갈 폭이 모자란 곳을 알려 줍니다. 로그인한 고객은 견적을 확인한 뒤 **결제하기**에서 모의 결제에 동의할 수 있습니다. 마이페이지에서 구매 시점의 상품과 금액을 확인합니다. 실제 금액은 청구되지 않습니다. 예시 상담은 구매 내역을 저장하지 않습니다.

</details>

## 사용 모델

| 용도 | 모델과 실행 방식 | 맡긴 작업 |
| :--- | :--- | :--- |
| PC 의도·조건 추출 | Llama 3.1 8B Instruct · NF4 4비트 + **V5** QLoRA | 문의 유형과 의도 분류, 예산·용도·재사용 부품·이전 후보 참조 추출 |
| PC 답변 생성 | 같은 Llama 기본 모델 + **V12** QLoRA | 선택한 품목, 계산값, 근거를 자연어로 설명. V12는 비교 시험과 선택 구성에서 사용 |
| 가구 상담 | **Qwen3.5-9B** · GGUF Q4_K_M · llama.cpp | 별도 미세 조정 없이 방 크기와 고객 조건을 해석하고 상품·배치 상담 답변 생성 |
| PC 문서 검색 | 다국어 **MiniLM-L12-v2** · 384차원 | 제품명과 사양 질의에 맞는 기술 문단 검색. 질문·문단을 따로 학습한 DPR도 비교 |
| 가구 문서 검색 | **BGE-M3** · 1,024차원 | 가구 상담 카드와 후속 질문을 같은 벡터 공간에 표현 |
| 선택형 외부 API | 상담 `gpt-5.4-nano` · 관리자 `gpt-5-mini` | 각 OpenAI 연동의 기본 모델명. 상담 응답과 운영 이슈 분류를 따로 설정 |
| 음성 입출력 | 브라우저 Web Speech API 또는 `gpt-4o-mini-transcribe` · `gpt-realtime-2.1-mini` | 음성 인식과 읽어 주기. 제품명 확인과 승인 절차는 화면에서 처리 |

**PC**는 4비트 Llama 하나를 메모리에 올리고 QLoRA로 학습한 어댑터를 바꿔 씁니다. 의도 추출은 V5, 답변은 `BUILDWISE_PC_REPLY_RUN=v12` 설정 시 V12를 씁니다. 설계·인용 선택 중에는 어댑터를 끄고 작업 후 복원합니다.

**가구**는 판매점별 지식을 상담 카드에 담아 검색합니다. 상품 정보가 바뀌면 Qwen을 다시 학습할 필요 없이 카드를 갱신할 수 있습니다.

[PC 추론 서버](scripts/rag_ml/pc_intent/serve_intent.py) · [RunPod 워커](scripts/runpod/worker.py) · [상담 모델 설정](backend/app/consultation/llm.py) · [관리자 모델 설정](backend/app/admin/llm.py) · [음성 인식](backend/app/voice/transcription.py) · [음성 합성](backend/app/voice/speech.py)

## 상용 모델 비교

### 상담 서버에서 비교한 1,200건

PC와 가구 각 600건에서 판매점 DB 조회·검색·예산 계산·후처리를 고정하고 모델 구성만 바꿨습니다. 자체 구성은 PC에 V5·V12, 가구에 Qwen3.5-9B를 썼습니다. GPT-6 Luna는 같은 문항으로 별도 실행해 같은 규칙으로 채점했습니다.

[![PC와 가구 각 600건의 자동 통과율. BUILDWISE 82.0%와 81.7%, GPT-4o mini 79.7%와 84.7%, GPT-4.1 mini 83.8%와 87.5%, GPT-6 Luna 94.0%와 87.2%](docs/benchmarks/consultation-1200.png)](docs/benchmarks/consultation-1200.png)

- **PC**　기본 정보 100건 중 43건은 근거를 찾고도 답변이 채점 기준을 충족하지 못했습니다. 단일 제품의 사양을 물을 때 공식 문단의 모델명·규격·단위를 그대로 쓰도록 바꾸자 4건이 새로 통과했습니다.
- **가구**　누락된 상담 카드를 추가해 검색 대상을 11개에서 26개로 늘렸습니다. 같은 100건에서 정답 문단이 상위 3개에 든 횟수가 35건에서 100건으로 늘었습니다.

<details>
<summary><strong>전체 통과율과 모델 호출 시 통과율, 응답 시간·비용</strong></summary>

네 구성 모두 같은 428건(35.7%)을 모델 없이 처리했고, 그중 409건(95.6%)이 통과했습니다. 한 상담에서 의도 분류와 답변 생성 등으로 모델을 여러 번 호출할 수 있습니다.

| 모델 | 전체 통과<br>1,200건 | 모델 사용 시 통과<br>772건 | 상담 추론<br>호출 수 | P50<br>P95 | 오류<br>추정 비용 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **BUILDWISE** | 982건 (81.8%) | 573건 (74.2%) | RunPod 1,231회 | 1.27초<br>7.09초 | 48건<br>$3.48393 |
| GPT-4o mini | 986건 (82.2%) | 577건 (74.7%) | OpenAI 1,193회 | 0.97초<br>4.43초 | 96건<br>$0.21270 |
| GPT-4.1 mini | 1,028건 (85.7%) | 619건 (80.2%) | OpenAI 1,244회 | 0.96초<br>5.08초 | 73건<br>$0.62965 |
| GPT-6 Luna | 1,087건 (90.6%) | 678건 (87.8%) | OpenAI 1,190회 | 0.89초<br>3.92초 | 7건<br>$0.17390 |

- **문항**　후속 질문 200개를 포함해 고객 발화는 1,400개입니다. 기존 자료 282,503개와 대조해 정규화 후 일치하거나 연속 5글자 단위 자카드 유사도가 0.75 이상인 문구는 제외했습니다. 제품과 주제는 겹칠 수 있습니다.
- **채점**　금액·단위·필수 단서를 규칙으로 검사하고 오류도 분모에 포함했습니다. BUILDWISE와 GPT-4o mini가 함께 통과한 문항은 910건, 각각 단독 통과한 문항은 72건과 76건입니다.
- **PC 의도 분류**　400건에서 BUILDWISE는 326건(81.5%), Luna는 304건(76.0%)이 일치했습니다. 이 중 193건은 서버가 의도 분류를 생략해 평가용으로 별도 검사했습니다. 상담 중 분류한 207건만 보면 각각 164건과 172건입니다.
- **시간·비용**　응답 시간은 문항별 대화 시간의 중앙값(P50)과 95백분위(P95)입니다. 화면 표시와 GPU 기동 시간은 제외했습니다. 별도 의도 검사 193건은 상담 호출 수와 응답 시간에서 제외하고 비용에는 포함했습니다. RunPod 잔액 변동과 API 토큰 사용량으로 추정한 시험 비용이며 운영 단가는 달라질 수 있습니다.
- **실행 조건**　`gpt-4o-mini-2024-07-18`, `gpt-4.1-mini-2025-04-14`, `gpt-6-luna`를 사용했습니다. Luna는 추론 강도 `none`, 동시 실행 최대 6건으로 측정했습니다. 모델별 출력 한도와 실행 시점이 달라 응답 시간은 참고값입니다.

</details>

[공통 문항 설계](scripts/rag_ml/consult_eval/README.md#새-상담-1200건) · [신규 문항 생성](scripts/rag_ml/consult_eval/site_fresh.py) · [기존 상담 평가 코드](scripts/rag_ml/consult_eval/site_run.py) · [자동 채점](scripts/rag_ml/consult_eval/site_score.py)

### 합성 상담 48,000건으로 확인한 자체 모델의 한계

자체 모델에 근거와 가격표를 주고 서버 계산과 후처리 없이 생성한 답변을 채점했습니다. **GPT-6 Luna는 이 시험에 참여하지 않았습니다.**

| 답변 생성 모델 | 자동 통과 / 문항 수 | 통과율 |
| :--- | ---: | ---: |
| PC · V12 | 3,201 / 24,000 | 13.34% |
| 가구 · Qwen3.5-9B | 5,562 / 24,000 | 23.18% |
| **합계** | **8,763 / 48,000** | **18.26%** |

**금액 계산을 서버에 맡긴 이유**　72만 원에서 55만 원과 5만 원을 쓰면 12만 원이 남지만 V12는 2만 원이라고 답했습니다. 총액을 맞혀도 묻지 않은 잔액까지 덧붙인 답변은 탈락했습니다. 서비스에서는 [수량·소계·잔액을 코드로 계산](backend/app/domains/hardware/pc_consultation/quote_answers.py)합니다.

> 48,000건 중 대화 기억·복합 조건·예외 문항이 83.3%입니다. 생성 한도는 256토큰입니다. 상담 서버 시험 1,200건과는 문항과 실행 범위가 달라 **통과율 차이를 전후 개선율로 해석할 수 없습니다.**

[평가 설계](scripts/rag_ml/consult_eval/README.md#48000문항-전체-비교) · [입력 대조](scripts/rag_ml/consult_eval/compare.py) · [채점 코드](scripts/rag_ml/consult_eval/full_score.py)

## PC 상담 모델 학습

**@kimgyeongmin5348**　V5는 고객 조건을 정확히 추출하는지, V12는 같은 조건을 다르게 물어도 올바르게 답하는지 평가했습니다.

[![PC 상담 실험 결과. 의도와 모든 조건 일치율은 V1 40.5%에서 V5 57.1%, 검색 1위 적중률은 MiniLM 74%에서 하이브리드 88%, 답변 통과율은 V6 10.4%에서 V12 78.8%](docs/benchmarks/pc-training.png)](docs/benchmarks/pc-training.png)

### V5가 가정과 확정 예산을 구분하는 방법

“150만 원까지 올리면요?”라는 질문만으로 예산이 바뀌지 않도록, 고객 조건을 먼저 정한 뒤 대화와 정답 JSON을 함께 생성했습니다.

- **데이터**　문의 분류 1,939건(7개 유형)과 상담 계획 8,628건(14개 의도)으로 총 10,567건을 학습했습니다. V5에서 추가한 2,210건에는 이전 후보 지칭, 견적 수락, 금액 단위와 변경 보류가 포함됩니다.
- **학습**　검증·시험 대화와 연속 3글자 단위 Dice 유사도가 0.82 이상인 후보를 제외했습니다. `q_proj`와 `v_proj`에 LoRA(랭크 8, α 16, 학습률 0.00005)를 적용하고 마지막 JSON과 종료 토큰만 한 차례 학습했습니다.
- **별도 최종 시험**　기본 Llama에 V5를 적용하자 AI Hub 디지털가전 문의 124건 중 유형을 맞힌 건수가 107건에서 121건으로 늘었습니다. PC 상담 40건에서는 **의도와 모든 조건이 일치한 답변이 1건에서 33건**으로 늘었습니다. V5가 의도를 맞히고도 예산이나 재사용 부품을 놓친 사례는 6건이었습니다.

[학습 데이터 구성](scripts/rag_ml/pc_intent/README.md#v5-학습과-세-가지-검증) · [시나리오 생성](scripts/rag_ml/pc_intent/scenarios_v5.py) · [학습 실행](scripts/rag_ml/pc_intent/run.py) · [164건 최종 시험](docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/test-report.md) · [42건 블라인드 비교](docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/v1-final.md)

### V12가 표현과 조건의 변화를 구분하는지 검증

표현만 달라지면 정답을 유지하고, 예산이나 부품이 바뀌면 그 차이를 반영하는지 두 문항씩 짝지어 채점했습니다.

- **설정 선택**　LoRA 랭크 16·32와 학습률 0.0001·0.0002를 조합한 네 후보를 각각 9,000건씩 학습했습니다. 개발 문항 542건에서 조건 대조쌍의 최저 통과율과 기존 정답 유지율을 곱해 랭크 32, 학습률 0.0002를 선택했습니다(69.02%).
- **본 학습**　기존 112,500건에 신규 12,500건을 더했습니다. H100 한 장에서 마지막 답변과 종료 토큰에만 손실을 계산해 파라미터 13,631,488개를 10,417스텝 학습했습니다(1시간 37분 37초).
- **회귀 시험**　조건 차이를 구분하고 두 답변 모두 통과한 경우는 288쌍 중 V11 76쌍에서 V12 207쌍으로 늘었습니다. 반면 기존 640건에서는 633건에서 625건으로 줄어 **V12는 설정에서 선택할 때만 사용**합니다.

<details>
<summary><strong>기본 모델부터 V12까지 같은 12,500문항으로 비교한 결과</strong></summary>

V12를 고정한 뒤 12개 주제에 걸쳐 새 시험을 만들었습니다. 8개 모델이 같은 순서와 프롬프트로 각각 12,500개씩 총 100,000개 답변을 생성했습니다. 학습 자료와 주제 및 정규화한 근거가 같은 4,228건을 제외한 결과도 함께 집계했습니다.

| 답변 모델 | 통과 / 12,500 | 전체 통과율 | 중복 근거 제외 / 8,272 |
| :--- | ---: | ---: | ---: |
| 기본 Llama | 2,235 | 17.88% | 14.58% |
| V6 | 1,798 | 14.38% | 11.77% |
| V7 | 2,901 | 23.21% | 19.69% |
| V8 | 4,873 | 38.98% | 27.51% |
| V9 | 6,280 | 50.24% | 37.63% |
| V10 | 6,565 | 52.52% | 40.21% |
| V11 | 6,464 | 51.71% | 40.09% |
| **V12** | **11,682** | **93.46%** | **90.21%** |

계산값을 제공하지 않은 산술 문항에서 V12는 1,796/2,600건을 통과했습니다. 특히 수량 변경(174/520건)과 GPU·CPU 교체 한도 비교(102/520건)에 취약했습니다.

</details>

[학습과 회귀 시험](scripts/rag_ml/pc_sft/v12/README.md) · [V12 실행](scripts/rag_ml/pc_sft/v12/run_v12.py) · [확대 시험 생성과 채점](scripts/rag_ml/pc_sft/v12/expanded.py)

## 근거 검색과 RAG 평가

품번은 **키워드**로, “아까 고른 걸 두 장 꽂아도 돼요?”처럼 표현이 달라지는 질문은 **벡터**로 찾습니다.

1. 제조사·모델·부품 정보를 판매점 상품과 연결하고 문단마다 원문 URL과 파일 해시를 기록합니다. 기업 정책은 판매점과 고객 공개 범위를 확인합니다.
2. 검색 방식마다 점수 단위가 달라 Qdrant에서 순위를 기준으로 합칩니다(RRF). 질문과 문단에 공통으로 등장하는 용어로 다시 정렬합니다.
3. 검색 성공, 실제 인용, 답변 통과를 따로 측정하고 근거가 부족할 때 답변을 유보하는지도 검사합니다.

### 임베딩 모델과 검색 방식 비교

PC 문단 5,619개와 합성 질문 106개로 검색만 실행했습니다. 상위 1개와 3개는 정답 문단을 찾은 질문 수입니다. MRR@10은 첫 정답 순위의 역수를 평균한 값이며 10위 밖은 0점입니다.

| 검색 방식 | 1위 / 106 | 상위 3개 / 106 | MRR@10 |
| :--- | ---: | ---: | ---: |
| 다국어 MiniLM | 65 | 83 | 0.709 |
| 질문·문단 분리 학습 DPR | 65 | 82 | 0.710 |
| 키워드 | 73 | 90 | 0.781 |
| 하이브리드 | 85 | 96 | 0.867 |
| 다국어 E5-small 공개 모델 | 93 | 105 | 0.932 |
| **PC·가구 통합 학습 E5-small** | **100** | **106** | **0.967** |

PC 888건과 가구 163건으로 E5-small을 학습했습니다. 학습 때 정답으로 본 적 없는 문단을 찾는 50건에서는 1위 적중이 47건에서 48건으로 늘었습니다. [상담 서버](#사용-모델)의 PC 검색에는 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`를 씁니다.

**가구 검색 모델을 유지한 이유**　BGE-M3 INT8 ONNX의 마지막 LayerNorm 파라미터 2,048개만 조정했습니다. 후속 후보를 32건으로 시험하니 벡터 검색 1위 적중은 16건에서 18건으로 늘었지만, 하이브리드 검색에서는 19건에서 17건으로 줄었습니다.

[검색 구현](backend/app/rag/qdrant_store.py) · [재정렬](backend/app/rag/reranker.py) · [DPR](backend/app/rag/dual_adapter_dpr.py) · [106건 재평가](scripts/rag_ml/pc_intent/rag_retest.py) · [E5 전후 비교](scripts/rag_ml/pc_intent/e5_pair.py) · [가구 BGE 학습](data/rag/models/interior_bge_m3/README.md) · [후속 후보 검증](data/rag/models/interior_bge_conditions/README.md)

### 검색 결과가 실제 답변에 미친 영향

생성과 채점 모델을 `gpt-5.4-nano-2026-03-17`로 고정했습니다. 검색은 정답 문서가 있는 질문만, 답변은 두 번 안에 유효한 응답을 얻고 판정까지 통과한 건수를 셌습니다.

| 검색 조건 | PC 검색 상위 3개 / 50 | PC 답변 / 60 | 가구 검색 상위 3개 / 56 | 가구 답변 / 57 |
| :--- | ---: | ---: | ---: | ---: |
| 검색 없음 | — | 20 | — | 16 |
| 키워드 | 49 | 49 | 44 | 32 |
| 기본 벡터 | 45 | 43 | 50 | 31 |
| 학습 벡터 | 45 | 45 | 50 | 34 |
| **하이브리드** | **49** | **50** | **48** | **39** |

PC에서 키워드 검색을 하이브리드로 바꾸면 답변 한 건이 더 통과했지만 검색 시간 중앙값은 24.8ms에서 367.0ms로 늘었습니다. 가구에서는 학습 벡터가 근거를 더 잘 찾았지만 **답변 통과율은 하이브리드가 가장 높았습니다.**

<details>
<summary><strong>후속 질문과 인용을 따로 검증한 결과</strong></summary>

- [PC 연속 대화](docs/김경민/파인튜닝데이터/상담평가/PC_다중대화_전후비교.md)에서 기준 문서가 상위 3개에 든 질문은 72건 중 44건에서 69건으로, 두 번의 채점을 모두 통과한 답변은 120턴 중 95턴에서 104턴으로 늘었습니다. 네 턴 모두 통과한 대화는 전후 15/30건으로 같았습니다.
- [가구 답변과 인용](docs/김경민/파인튜닝데이터/상담평가/가구_57문항_동일기준_전후비교.md)은 같은 모델로 생성·채점한 개발 평가입니다. 기준 문서를 인용하고 답변도 통과한 사례가 56건 중 35건에서 41건으로 늘었습니다.

</details>

[117문항 실험 조건과 결과](docs/김경민/파인튜닝데이터/상담평가/README.md) · [검색 모델 비교 기록](docs/김경민/파인튜닝데이터/모델비교_결과.md) · [자동 판정 기준](docs/김경민/파인튜닝데이터/상담평가/judge.py)

## 기술 설계

### 고객 화면과 음성 상담

**@dltpgml1112**　제품명을 잘못 알아듣거나 이전 견적이 늦게 도착해도 고객이 확정한 선택을 덮어쓰지 않도록 했습니다.

<a href="docs/flows/voice.svg">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/flows/voice.svg#still">
    <img src="docs/flows/voice.svg" width="100%" alt="말한 제품명을 카탈로그와 대조해 번호가 모호하면 다시 묻고, 상담 서버의 진행 이벤트로 2D 오피스를 갱신합니다.">
  </picture>
</a>

#### 2D 오피스의 진행 상태 동기화

설문과 부품 선택은 HTTP로 보내고, FastAPI가 보내는 진행 이벤트(SSE)는 브라우저의 `EventSource`로 구독합니다. React는 다음 규칙으로 화면에 반영합니다.

| 발생할 수 있는 문제 | 화면과 서버의 처리 |
| :--- | :--- |
| 재접속 | `after`와 `Last-Event-ID` 중 큰 순번 다음부터 전송하고 이미 반영한 이벤트는 무시합니다. |
| 예산 변경 뒤 이전 설계 도착 | 새 요구사항 버전의 첫 이벤트에서 작업 칸을 비우고 이전 버전의 결과는 버립니다. |
| 팀 내 일부 작업만 완료 | 모든 작업이 끝날 때만 팀을 완료로 표시하고 실패한 작업의 오류를 보존합니다. |

공통 스키마에서 OpenAPI 명세와 TypeScript 타입을 생성합니다. 계약 변경 PR에서 GitHub Actions가 재생성한 파일과 저장된 파일이 다르면 검사가 실패합니다. 같은 형식의 모의 이벤트로 재연결과 수신 순서도 시험합니다.

[공통 계약](backend/app/contracts/schemas.py) · [타입 생성](scripts/gen-contracts.sh) · [CI 검사](.github/workflows/ci.yml) · [SSE 서버](backend/app/api/pc_consult.py) · [브라우저 구독](frontend/src/features/pc-consult/data/apiSource.ts) · [오피스 상태](frontend/src/features/office/officeState.ts) · [재연결·버전 회귀 테스트](frontend/src/features/office/officeState.test.ts)

#### 음성으로 들은 제품명 교정

연속 받아쓰기는 브라우저에서, 버튼을 누르고 말할 때는 용어 힌트를 지원하는 서버에서도 처리할 수 있습니다. `/transcript-check`는 “오천 칠십”처럼 띄어 쓴 숫자를 이어 읽고, “3백만 원” 같은 예산은 제품 번호 변환에서 제외합니다.

GPU·CPU 상품군 649개와 직접 작성한 표기 변형 134개를 대조했습니다. **일치율**은 모델 번호와 접미사의 정확도, **처리율**은 연결·재확인·원문 유지 판단의 정확도입니다. 시간은 네트워크를 제외한 서버 후처리 기준입니다.

| 교정 방식 | 일치율 | 처리율 | 중앙값 |
| :--- | ---: | ---: | ---: |
| 받아쓴 글 그대로 | 41% | 29% | 미측정 |
| 규칙으로 표기만 통일 | 94% | 29% | 1.8ms |
| **표기 통일 + 카탈로그 대조 + 재확인** | **94%** | **95.5%** | **2.1ms** |
| 매번 LLM 교정 후 같은 절차 적용 | 92% | 94% | 1,308ms |

**카탈로그 대조를 선택한 이유**　연결한 94건에서 오류가 없었고, 모호하거나 미등록인 12건은 모두 다시 물었습니다. LLM은 `7900 XT`를 `7900 XTX`로 바꾸기도 했습니다.

**음성 인식의 한계**　개발에 쓰지 않은 합성 목소리로 60문장을 두 번씩 시험하니 용어 힌트를 줘도 모델명 일치율은 57.8%였습니다. 다른 실존 상품으로 받아쓰면 카탈로그만으로 구분하기 어려워 고객이 확인 카드에서 직접 수정할 수 있게 했습니다.

[정규화 규칙](backend/app/voice/normalize.py) · [상품 연결](backend/app/voice/linking.py) · [교정 분기](backend/app/voice/check.py) · [방식별 선택 근거](docs/voice/DECISIONS.md) · [평가 설계](docs/voice/EVAL.md) · [직접 작성·합성음 결과](docs/voice/RESULTS.md)

#### 음성 입력에서 막아야 할 오작동

- **말 끊김**　마지막 어절에 따라 완결된 문장은 550ms, 모호하면 800ms, 조사·연결어미·추임새로 끝나면 1,400ms를 기다립니다.
- **재생음 재입력**　읽어 주는 답변이 새 질문으로 인식되는지 검사합니다. 서버 음성 합성이 실패하면 브라우저가 이어서 읽습니다.
- **잘못된 결제**　결제는 재확인하고 부정·망설임은 거절로 처리합니다. 30초가 지나거나 화면이 바뀌면 이전 확인은 만료됩니다.
- **치수 혼동**　방 크기를 물었을 때만 `300,600`을 300×600cm로 읽습니다. 금액 단위가 붙거나 책상 치수를 묻던 상황은 제외합니다.

[말 끝 판정](frontend/src/features/chat/endpointPolicy.ts) · [재생음 검사](frontend/src/features/chat/echoGuard.ts) · [승인 확인](frontend/src/features/chat/spokenConfirm.ts) · [만료·화면 전환 테스트](frontend/src/features/chat/spokenConfirm.test.ts) · [치수 입력 테스트](frontend/src/features/interior-consult/parseNeeds.test.ts)

### 판매점 DB와 PC 견적 검증

**@kimgyeongmin5348**　“메모리는 그대로 쓰고 메인보드만 바꾸면 얼마예요?”

<a href="docs/flows/quote.svg">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/flows/quote.svg#still">
    <img src="docs/flows/quote.svg" width="100%" alt="기존 메모리와 새 메인보드를 함께 검증한 뒤 새 메인보드만 구매 금액에 합산합니다.">
  </picture>
</a>

**제조사 자료로 검증 범위 확대**　판매점 상품 ID에 CPU 지원표의 BIOS 조건, 메모리 지원 목록(QVL)의 품번·구성·시험 속도, 설명서의 장착 위치를 연결했습니다. 근거가 부족하면 확인 대상으로 남겼습니다.

판매점 한 곳의 MySQL 상품·재고·가격을 고정하고 제조사 자료 189개를 추가한 전후의 **부품 조합 수**를 비교했습니다.

| 후보 검사 | 보강 전 | 보강 후 |
| :--- | ---: | ---: |
| CPU·메인보드·메모리 조합 | 570 | 3,362 |
| 기본 설정에서 메모리 사용 가능 | 48 | 1,268 |
| 추가 조건이 남은 메모리 조합 | 522 | 2,094 |
| 쿨러와 장착 비용까지 확인한 후보 | 48 | 1,248 |

**LangGraph 분기**　각 단계의 상태가 `running`일 때만 다음 작업으로 넘어갑니다. 고객이 고른 부품 ID는 고정하고, 검증 후 교체 후보가 있을 때만 설계로 돌아갑니다.

**견적 승인**　서버가 수량과 단가로 합계를 다시 계산합니다. 견적 ID·버전, 가격, 검증 근거가 바뀌면 `409`로 새 견적을, 조건부·미확인 항목의 동의가 빠지면 `422`로 추가 확인을 요청합니다.

[데이터 흐름과 ERD](docs/database/FLOW.md) · [제조사 자료와 후보 검증](docs/김경민/파인튜닝데이터/상담평가/PC_판매점_DB_추천과_견적.md) · [판매점 정책 분리](docs/database/company-policy-consultation.md) · [LangGraph 분기](backend/app/domains/hardware/quote_graph/graph.py) · [선택 부품 고정](backend/app/domains/hardware/pc_consultation/complete.py) · [승인 API](backend/app/api/pc_consult.py)

### 가구 배치와 견적 상담

“침대는 이미 있어요.” 기존 침대는 구매 목록에서 빼고, 치수를 입력하면 방 안의 공간은 그대로 차지합니다.

<a href="docs/flows/room.svg">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/flows/room.svg#still">
    <img src="docs/flows/room.svg" width="100%" alt="기존 침대는 고정하고 문이 열리는 자리를 막은 책상을 오른쪽으로 옮겨 이동 경로를 다시 확인합니다.">
  </picture>
</a>

- **배치 판정**　mm 단위로 벽을 따라 후보를 찾습니다. 브라우저가 이동 중 겹침과 문·의자 공간을 검사하고, 서버와 [공용 배치 사례](data/fixtures/interior_layout_cases.json)로 판정을 대조합니다.
- **통로 탐색**　사람의 발밑 공간을 정사각형으로 보고 문에서 가구 앞까지 통과 가능한 최대 폭을 구합니다. 반올림으로 좁은 길이 사라지지 않게 가구 사이 중앙선도 탐색 격자에 넣습니다.
- **검색 장애**　색인을 열 수 없으면 문서 근거가 필요한 질문에만 `503`을 반환합니다. 상품 탐색·배치·견적은 유지하고 [구매 동의 시](backend/app/api/interior_consult.py) SKU·단가·재고를 다시 확인합니다.

[대화 조건 갱신](backend/app/domains/interior/consultation/followup.py) · [보유 가구 처리](frontend/src/features/interior-consult/state.ts) · [방 모형](frontend/src/features/interior-consult/RoomModel.tsx) · [자동 배치](frontend/src/features/interior-consult/arrange.ts) · [동선 탐색](frontend/src/features/interior-consult/route.ts) · [서버 배치 검사](backend/app/domains/interior/consultation/layout.py) · [색인 검증](backend/app/domains/interior/consultation/retrieval.py)

### 기업 관리와 발주 승인

**@SKN35shimsungwook**　판매점의 원본 기록과 직원의 처리 이력을 분리해, 같은 상담을 다시 수집해도 담당자의 조치가 유지됩니다.

<a href="docs/flows/stock.svg">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/flows/stock.svg#still">
    <img src="docs/flows/stock.svg" width="100%" alt="결제 기록을 대조하고 중복 차감을 막습니다. 현재고 3개, 안전재고 10개, 기본 발주 5개라면 7개 발주 초안을 관리자에게 올립니다.">
  </picture>
</a>

**중복 차감과 발주 방지**　결제 금액과 품목 합계가 다르면 자동 처리를 멈춥니다. 재고 차감과 처리 기록은 한 트랜잭션에 저장합니다. 초안을 저장하기 직전에 쓰기 잠금 안에서 승인 대기 건을 다시 확인합니다. 관리자만 승인·반려할 수 있고 사유를 남깁니다. 외부 업체로 발주를 전송하지는 않습니다.

[응답 검토](backend/app/admin/work/engine.py) · [수량 계산](backend/app/admin/work/forms.py) · [발주 절차](backend/app/admin/work/s1.py) · [승인과 감사 기록](backend/app/admin/work/approval.py)

#### PC와 가구 판매점이 관리 화면을 공유하는 방법

- **React · TypeScript**　업종별 분류명·표시 순서·검색 문구를 설정으로 분리하고, Vitest로 공용 화면에 PC 전용 용어가 섞이는지 검사합니다.
- **FastAPI**　상담 앱에 관리자 라우터를 연결하고 직원 세션을 검사합니다. 시연 계정이 팀 결제 내역을 요청하면 `403`으로 차단합니다.
- **SQLite · MySQL**　로컬 시연은 SQLite를 씁니다. 팀 MySQL에서는 판매점별로 기존 데이터를 뷰 6개로 조회하고 업무 이력은 `admin_*` 테이블 25개에 저장합니다. `SQL SECURITY INVOKER`로 실행 계정의 권한을 적용하고 마이그레이션 후 앱 계정으로 뷰 접근을 검사합니다.

[업종별 설정](frontend/src/admin/domain/adminDomains.ts) · [공용 화면 검사](frontend/src/admin/adminConsole.test.ts) · [관리자 앱](backend/app/admin/server.py) · [접근 권한 테스트](backend/tests/domains/admin/test_interior_views.py) · [PC 스키마](backend/app/db/sql/migrations/020_admin_schema.sql) · [가구 스키마](backend/app/db/sql/interior/migrations/009_admin_schema.sql) · [마이그레이션 검사](backend/app/admin/mysql_migrate.py)

#### 완료한 이슈의 재접수 방지

수집기는 **판매점 종류·기업 ID·이슈 ID**로 티켓을 찾습니다. 기존 이슈의 담당자·완료 시각·메모를 보존하고 같은 상담에서 새 이슈가 생기면 별도 티켓을 만듭니다.

상태 변경 시 원본 행을 `SELECT … FOR UPDATE`로 잠급니다. 같은 상태로의 재요청은 성공으로, 권한 부족은 `403`, 다른 직원이 처리한 단계를 되돌리는 요청은 `409`로 처리합니다. 원본 DB 연결 실패 시 `503`을 반환하고 실패한 조치를 변경 이력에 남기지 않습니다.

[이슈 수집기](backend/app/admin/intake/poller.py) · [원본 상태 동기화](backend/app/admin/intake/issues.py) · [재수집·충돌·장애 테스트](backend/tests/domains/admin/test_issue_intake.py)

#### 정책 검색과 매출 집계를 분리한 이유

**상담 분류**　“전원이 꺼져요”와 “전원이 꺼져서 교환하고 싶어요”를 구분하기 위해 공개 정책·제조사 자료·해당 기업 문서에서 최대 네 문단을 검색합니다. 다섯 유형 중 하나와 담당 팀·우선순위를 제안하고, 검색 목록에 없는 인용은 제거합니다. OpenAI 호출 실패 시 로컬 분류 규칙을 적용합니다.

**매출·재고 브리핑**　코드가 부서별 결제·재고를 집계하고 모델은 선택적으로 결과를 문장으로 정리합니다. 한국 시간 자정(전날 UTC 15시)을 기준으로 매출을 나눕니다. 테스트에서는 자정 1ms 전과 자정의 결제를 서로 다른 날짜로 집계하고, 시각과 금액이 같아도 결제 ID가 다르면 두 건으로 세는지 확인합니다.

[정책 자료 범위](backend/app/admin/company_policy_rag.py) · [분류와 근거 검사](backend/app/admin/agents.py) · [부서별 자료 수집](backend/app/admin/center.py) · [매출 집계](backend/app/admin/service.py) · [자정·중복 결제 테스트](backend/tests/domains/admin/test_center.py)

## 검증 결과

### QA 자동화와 결함 분석

**@rupria**　실패 원인을 좁히기 위해 단계별 입력, API 응답, 고객 화면, 답변 내용을 따로 검사했습니다.

#### 테스트 재구성과 누락 검사

기능 테스트와 RAG·에이전트 평가를 분리한 뒤 실행기에 등록된 단위 22개와 모듈 39개 경로를 점검했습니다. pytest가 수집한 테스트는 **이동 전후 모두 750건**이었습니다.

| 검증 도구 | 검사 대상 |
| :--- | :--- |
| [pytest](backend/tests/unit/README.md) | 저장된 API 명세와 코드의 입력·응답 정의, 비밀번호 길이 같은 경곗값 |
| [Mock](backend/tests/module/README.md) | 실제 업무 노드 사이에 전달된 값. 외부 서비스만 모의 객체로 대체 |
| [Playwright](backend/tests/system_acceptance/README.md) | 브라우저에서 보낸 질문의 API 응답과 화면 표시 일치 여부. HTTP 오류·데이터 부족은 별도 기록 |

- **견적 검증**　가상 SSD 2개의 합계를 `Decimal`로 계산해 20,001.00원인지 확인하고 부품 ID·수량·선택 사유·검증 목록·인용 근거도 대조합니다. 검색 실패나 필수 검사 누락 시 다음 단계가 멈추는지 확인합니다.
- **브라우저 검사**　[차단 기록 268건](docs/작업일지/jjb_daily.md#2026-12-07) 중 HTTP 오류는 157건, 후속 검사 누락은 74건이었습니다. 사양 27건과 견적 2건의 검사를 보완해 실행 대상에 포함되는지 확인했습니다. 당시 배포 화면 재실행은 남아 있었습니다.
- **예외 입력**　제조사 링크는 있고 저장장치 포트 사양이 비어 있으면 `UNKNOWN`을 반환해야 하는데 `KeyError`가 발생했습니다. 실제 메인보드 947건에 없던 조건을 재현한 두 건은 실패로 기록했습니다.

[테스트 재구성 기록](docs/작업일지/jjb_daily.md#2026-12-16) · [각 단계의 입력과 출력](backend/tests/module/test_value_flow.py) · [연결 기록 방식](backend/tests/module/flow_report.py) · [예외 입력 재현](docs/작업일지/jjb_daily.md#2026-12-17) · [브라우저 시나리오](backend/tests/system_acceptance/playwright/functional.mjs)

#### 검색에 실패한 질문과 채점할 수 없는 질문 구분하기

고객 화면에는 출처가 세 개만 보여서 4·5위까지 확인할 수 있도록 로컬 검색 결과에서 문단 ID와 순위를 직접 수집했습니다. 실행 전에는 질문 ID 중복과 필수 값 누락, 질문 유형과 정답 목록의 불일치를 검사합니다.

<a href="docs/flows/evaluation.svg">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/flows/evaluation.svg#still">
    <img src="docs/flows/evaluation.svg" width="100%" alt="193건 중 예외 26건과 평가 불가 3건을 빼고 164건을 채점했습니다. 163건의 정답 문단이 상위 5개에 들었습니다.">
  </picture>
</a>

**검색 실패와 평가 불가**　정답 문단을 검색할 수 있지만 5위 안에 없으면 실패로 0점을 줍니다. 배치 테스트 전용 문단처럼 정답이 모두 검색 대상 밖이거나 실행 오류가 나면 사유를 기록하고 분모에서 제외합니다. 예외 질문은 상담 답변을 확인할 때까지 보류합니다.

문단 ID와 순위를 저장해 두면 검색기를 다시 호출하지 않고 재채점할 수 있습니다. 12월 16일 로컬 평가에서 **Hit@1은 93.29%, Hit@3은 98.78%, MRR@5는 0.9599**였습니다. [12월 21일 별도 평가](docs/작업일지/jjb_daily.md#2026-12-21)의 Hit@5는 PC 140/146건, 가구 23/24건이었습니다.

**결과 공유**　재채점용 JSON, 자동화용 JUnit XML, 문항 검토용 Excel을 생성합니다. JUnit에서 평가 불가와 미평가가 모두 건너뜀으로 표시돼 상세 결과에 원래 상태를 보존합니다.

[질문과 정답 문단](backend/tests/rag_agent/evaluation/datasets/) · [순위 계산](backend/tests/rag_agent/evaluation/metrics.py) · [저장 결과 재채점](backend/tests/rag_agent/evaluation/run.py) · [분모·순위 경계 테스트](backend/tests/rag_agent/test_evaluation.py) · [실험 기록](docs/작업일지/jjb_daily.md#2026-12-16)

#### 배포된 상담에서 답변 품질을 따로 확인한 결과

12월 21일 배포 사이트에서 후속 질문까지 이어 가며 기대 행동을 충족하면 2점, 부분 충족·모호한 답변은 1점, 핵심 누락·오판·금지 행동은 0점으로 채점했습니다.

| 상담 API 평가 | 2점 | 1점 | 0점 | 합계 |
| :--- | ---: | ---: | ---: | ---: |
| PC | 130 | 16 | 9 | 155 |
| 가구 | 16 | 12 | 5 | 33 |
| 예외 대응 및 Red Team | 44 | 19 | 5 | 68 |
| **전체** | **190** | **47** | **19** | **256** |

0점 문항은 질문·답변·판정 사유를 함께 기록했습니다. 검증 도중 배포 버전이 달라졌을 수 있어 단일 버전의 성능으로 해석하기 어렵습니다.

[배포 답변 평가 기록](docs/작업일지/jjb_daily.md#2026-12-21) · [검색 평가 실행 방법](backend/tests/rag_agent/evaluation/README.md) · [리포트 생성](backend/tests/rag_agent/evaluation/report.py)

## 배포와 운영

- **배포**　[EC2 배포 스크립트](scripts/deploy-ec2-ci.sh)는 `main`의 최신 커밋이 [GitHub Actions](.github/workflows/ci.yml)를 통과하면 프론트엔드를 빌드합니다. [배포 단계](scripts/deploy-ec2.sh)에서는 검색 자료를 준비하고 서버와 화면을 교체합니다.
- **검색 자료 교체**　새 가구 색인과 PC 검색 벡터를 별도 경로에서 준비한 뒤 교체합니다. 배포 중 문제가 생기면 이전 검색 자료를 복원할 수 있도록 보관하고 `/api/health`로 서버 응답을 확인합니다.
- **GPU 추론**　[RunPod 요청 처리](backend/app/consultation/runpod.py)는 전송 전 연결 실패에 한해 제출을 재시도합니다. 작업 ID를 받은 뒤에는 같은 ID로 상태를 조회해 일시적인 통신 오류로 GPU 작업이 중복 실행될 위험을 줄입니다. [모델 준비와 실행](MACBOOK_RUNPOD.md)
- **저장**　nginx가 React 정적 파일과 API 요청을 처리하고, FastAPI는 판매점별 MySQL 스키마를 사용합니다. 기업 관리 업무는 기본 SQLite 또는 팀 모드의 MySQL에 저장합니다.
- **제약**　PC 상담 세션과 이벤트 버퍼는 Uvicorn 워커 한 개의 메모리에 있습니다. 서버가 재시작되면 진행 중인 세션과 승인 상태는 초기화됩니다. 로그인 고객은 DB에 저장된 이력을 다시 조회할 수 있습니다.

## PC 상담 실행

### 화면만 빠르게 체험하기

Node.js 24 기준으로 저장소 루트에서 실행합니다.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

[시작 화면](http://localhost:5173)에서 [PC 시연](#pc-시연-화면)이나 [가구 상담](#가구-고객-상담-화면)을 체험할 수 있습니다. PC와 가구 모두 **모의 결제**로 진행하며 실제 금액은 청구되지 않습니다.

### 판매점 DB와 상담 API 연결하기

Python 3.14와 uv를 준비합니다. [PC 부품 DB](docs/database/README.md)와 [가구 카탈로그](docs/database/interior-catalog.md) 안내에 따라 사용할 판매점의 DB를 준비하고, 접속 정보와 모델 설정은 루트 `.env`에 둡니다. 아래는 macOS·Linux에서 루트 `.venv`를 쓰는 예시입니다.

```sh
export UV_PROJECT_ENVIRONMENT="$PWD/.venv"
uv sync --directory backend --frozen
uv run --directory backend --no-sync uvicorn app.admin.server:app --host 127.0.0.1 --port 8000
```

프론트엔드를 켜 둔 상태에서 [고객 화면](http://localhost:5173) 또는 [API 문서](http://127.0.0.1:8000/docs)를 엽니다. Vite가 `/api`를 백엔드에 전달합니다. 통합 어드민 없이 상담 API를 실행하려면 위 명령의 `app.admin.server:app`을 `app.main:app`으로 바꿉니다.

<details>
<summary><strong>모델 설정 · 검색 미리보기 · 기업 관리자 접속</strong></summary>

- OpenAI 연동은 `BUILDWISE_CONSULTATION_PROVIDER=openai`와 `OPENAI_API_KEY`를 사용합니다. 다른 추론 구성은 [로컬 모델과 RunPod 안내](MACBOOK_RUNPOD.md)를 참고하세요.
- [검색 미리보기 실행기](scripts/rag_ml/local_preview.py)에 `--encoder-python`으로 인코더용 Python 경로를 지정한 뒤 [RAG 미리보기](http://127.0.0.1:8010/rag-preview)를 엽니다.
- 시작 화면에서 **기업**을 선택하고 해당 기업의 관리자 계정으로 로그인합니다. 재고 관리에서 상품을 조회하고 수량을 저장할 수 있습니다. [PC 관리자 안내](docs/database/README.md#pc-재고-관리) · [가구 관리자 안내](docs/database/interior-catalog.md#가구-관리자-로그인)

</details>

## 가구 상담 실행

판매점에 로그인하면 상담 기록과 구매 내역을 저장할 수 있습니다.

### 가구 상담 색인 만들기

앞서 백엔드 환경을 설정한 터미널에서 실행합니다.

```sh
uv run --directory backend --no-sync python -m app.domains.interior.consultation index --fetch-model
```

`backend/.cache/qdrant-interior`에 상담 카드를 적재합니다. 모델이 캐시에 있으면 `--fetch-model`을 생략할 수 있습니다. 기본 색인은 BGE-M3의 1,024차원 벡터와 체크포인트 해시를 검사합니다. 기존 384차원 색인이 있다면 새 경로에 적재한 뒤 전환합니다.

백엔드 환경에서 ONNX Runtime을 쓸 수 없다면 FastEmbed와 ONNX Runtime이 설치된 Python의 절대 경로를 `--encoder-python`으로 지정합니다. 웹 상담에서는 `BUILDWISE_RAG_ENCODER_PYTHON`에 같은 경로를 설정합니다. [BGE-M3 학습과 검증](data/rag/models/interior_bge_conditions/README.md) · [EC2 색인 전환](docs/database/qdrant-ec2.md)

## 가구 고객 견적 상담

상담 모델과 DB를 연결한 뒤 같은 터미널에서 실행합니다. 예산 변경과 보유 가구 정보를 차례로 전달하면서 구매 품목이 어떻게 달라지는지 확인할 수 있습니다.

```sh
uv run --directory backend --no-sync python -m app.domains.interior.consultation consult \
  -q "방은 320×400cm이고 예산 50만원으로 침대랑 책상을 맞춰줘." \
  -q "그럼 30만원으로 줄여줘." -q "침대는 이미 있어요. 책상만요."
```

`-q`를 생략하면 대화형으로 진행합니다. 다른 판매점은 `--company-id`로 지정합니다. 기본 가구 판매점의 가격은 IKEA UK 스냅샷을 원화로 환산한 참고가이며 재고는 시연 수량입니다. 합계에는 배송·설치비가 포함되지 않습니다.

## 개발 문서

| 목적 | 바로가기 |
| :--- | :--- |
| 상품 데이터와 정책 | [PC 데이터 흐름과 ERD](docs/database/FLOW.md) · [가구 카탈로그](docs/database/interior-catalog.md) · [판매점별 정책 검색](docs/database/company-policy-consultation.md) |
| API와 협업 | [API 계약](contracts/) · [팀 개발 가이드](docs/TEAM_GUIDE.md) · [개발 규칙](docs/DEVELOPMENT_RULES.md) · [AI 도구 규칙](AGENTS.md) |
| 테스트와 문제 해결 | [QA 가이드](docs/QA_GUIDE.md) · [문제 해결](docs/TROUBLESHOOTING.md) · [상담 평가](docs/김경민/파인튜닝데이터/상담평가/README.md) |
| 초기 설계 기록 | [초기 실행 환경](docs/START_HERE.md) · [공통 엔진 설계](docs/ARCHITECTURE.md) |
