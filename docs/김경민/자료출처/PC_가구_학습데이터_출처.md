# PC·가구 상담 모델 학습 데이터 출처

2026-12-17 기준으로 BUILDWISE 저장소와 이 맥에 남아 있는 원본, 학습 입력, 실행 로그를 대조했다. 마지막의 **원문 링크와 학습 자료 위치**에서 PC 학습 파일의 행 번호, 가구 카드 번호, 공식 문서 ID로 출처를 찾을 수 있다.

| 범위 | 확인된 내용 | 추가 확인이 필요한 부분 |
|---|---|---|
| PC 구매 의도 LLM | ZIP 3,426건 모두 원본 또는 작성 코드와 일치 | 데스크톱 학습 완료 여부 |
| 가구 상담 LLM | AI Hub 두 자료의 8,562쌍을 복원하고 학습 후보 7,535쌍을 재현 | 실행별 최종 문답, 생성 답변 비율, 어댑터 |
| PC·가구 검색 모델 | DPR·E5·BGE 학습 입력 및 실험별 근거 문서를 연결 | 초기 PC DPR의 개별 실행 로그 |

공개 기반 모델을 가져온 뒤 프로젝트에서 추가로 학습하거나 평가한 자료를 다룬다. 기반 모델 제작사의 사전학습 원문 전체는 조사 범위에서 제외했다. 실험 간 재사용한 질문이 있어 행 수를 합쳐 고유 고객 수로 해석할 수 없다. 학습 기록과 서비스 배포 여부도 구분한다.

## 1. 상담 LLM

AI Hub 두 자료는 한국지능정보사회진흥원의 인공지능 학습용 데이터 구축 사업 결과물이다. [AI Hub 이용정책](https://aihub.or.kr/intrcn/guid/usagepolicy.do)과 각 자료의 승인 범위를 따른다. 원본, 고객 발화, 판매자 답변, 가공 ZIP은 공개 문서에 싣지 않았다.

| 자료 | 적용 범위 | 원본 위치를 찾는 방법 |
|---|---|---|
| [AI Hub 102 · 소상공인 고객 주문 질의-응답 텍스트](https://www.aihub.or.kr/aihubdata/data/view.do?currMenu=115&dataSetSn=102&topMenu=100) | PC는 디지털가전 고객 질문과 의도 라벨, 가구는 선별한 판매자 문답 | `aihub_102_full_inventory.json`의 원본·분할 해시와 `source_files/aihub_102_all.tar`. 가구는 `aihub_102_furniture_refs.jsonl`의 CSV·행 번호·발화 순서·`pair_sha256` |
| [AI Hub 544 · 용도별 목적대화](https://aihub.or.kr/aihubdata/data/view.do?dataSetSn=544) | 가구 쇼핑 대화 144개에서 194쌍 선별. PC 의도 ZIP에는 0건 | `aihub_544_full_inventory.json`과 `source_files/aihub_544_shopping.tar`. `qa.jsonl`의 `metadata.raw_member`·`metadata.source_sha256`·질문 및 답변 발화 번호·`pair_sha256` |

위 경로의 기준은 이 맥의 `var/buildwise-interior/supervised_qa/`다. 두 인벤토리에 기록된 [Qwen3-4B-GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b)는 문답 검수용이다. 상담 학습 스크립트는 [Meta Llama 3.1 8B Instruct](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct)의 [Unsloth 4비트 배포본](https://huggingface.co/unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit/tree/f15c379fb32bb402fa06a7ae9aecb1febf4b79ec)을 사용하도록 [리비전을 고정](../../../scripts/rag_ml/interior_sft/runtime.py)했다.

### PC 구매 의도 v1

| 출처와 정답 | 학습 | 검증 | 시험 | 추적 근거 |
|---|---:|---:|---:|---|
| AI Hub 102 고객 질문 → 7개 의도 | 1,309 | 125 | 124 | [자동 선별·라벨 변환](../../../scripts/rag_ml/pc_intent/prepare.py), `source=aihub102`, `original_label`, `locator`의 공식 분할·CSV명·IDX |
| 프로젝트 합성 구매 상황 → 의도 및 검색 조건 | 1,798 | 0 | 0 | [학습 시나리오](../../../scripts/rag_ml/pc_intent/scenarios.py), `source=synthetic`. 후속 대화 1,176건 포함 |
| 프로젝트에서 별도로 작성한 평가 상황 | 0 | 30 | 40 | [검증·시험 예시](../../../scripts/rag_ml/pc_intent/heldout.py), `source=authored` |
| **합계** | **3,107** | **155** | **164** | [구성·실행 방법](../../../scripts/rag_ml/pc_intent/README.md) |

PC 모델의 학습 정답은 의도와 요구사항 JSON이다. 판매자 답변은 사용하지 않았다. 호환성 문의도 의도로 분류하며 제품 호환 판정은 별도 검색 영역이다. 실고객 질문은 공식 Training에서 학습용을, 공식 Validation에서 검증·시험용을 선별했다. 합성 질문의 가격과 부품명은 가상 조건이다.

`var/buildwise-pc/intent-v1.zip` 안의 `manifest.json`에 102 원본과 세 분할의 SHA-256이 있다. ZIP에서 꺼낸 세 분할을 원본과 코드로 재구성한 결과, 분할·내용·중복 횟수 불일치 0건, 실제 질문의 고유 원본 위치 1,558개였다. ZIP에는 실행 코드와 데이터가 들어 있고 생성 코드와 과거 실험 기록은 저장소에서 관리한다.

### 가구 상담 QLoRA

[복원 코드](../../../scripts/rag_ml/interior_sft/prepare.py)를 임시 폴더에서 실행했다. 아래는 토큰 길이와 실험별 품질 검사를 적용하기 전 수량이다.

| 출처 | 최초 학습 후보 | 제외 후 학습 후보 | 검증 | 검증 중 비교 표본 |
|---|---:|---:|---:|---:|
| AI Hub 102 | 7,468 | 7,348 | 900 | 12 |
| AI Hub 544 | 187 | 187 | 7 | 5 |
| **합계** | **7,655** | **7,535** | **907** | **17** |

검증 질문이 학습 입력에 포함된 99건, 검증 상담과 ID가 같은 12건, 유사 문답 3건, 단순 확인 답변 6건을 제외했다. 비교 표본 17건은 검증 907건에 포함된다. [544 수집·검수 기록](../파인튜닝데이터/가구_상담_지도학습_결과.md)은 수집 시점 기록이다.

| 실행명 | 질문·정답의 출처와 가공 과정 |
|---|---|
| `epoch1` | 위 두 자료에서 복원한 고객 문맥과 판매자 답변. [학습 코드](../../../scripts/rag_ml/interior_sft/train.py)의 길이 제한을 통과한 ID는 `token_audit.json`의 `trained_candidate_ids`로 확인한다. |
| `intent-v2` | [의도별 선별과 가구 검색 근거](../../../scripts/rag_ml/interior_sft/intent_data.py), [답변 검수](../../../scripts/rag_ml/interior_sft/intent_screen.py). `target_source`로 판매자 원답 `seller_original`과 로컬 모델이 작성한 `local_teacher`를 구분한다. |
| `followup-v3` | [후속 상담 자료](../../../scripts/rag_ml/interior_sft/followup_data.py), [가상 문답](../../../scripts/rag_ml/interior_sft/followup_examples.py), [검수](../../../scripts/rag_ml/interior_sft/followup_screen.py), [최종 혼합](../../../scripts/rag_ml/interior_sft/followup_mix.py). `synthetic_verified` 등 정답 출처별 최종 수는 `screening.json`에서 확인한다. |

**데스크톱 확인이 남은 기록**은 [가구 실행 안내](../../../scripts/rag_ml/interior_sft/README.md)의 `var/buildwise-interior/llama-sft/` 아래 각 실행과 [PC 실행 코드](../../../scripts/rag_ml/pc_intent/run.py)의 `var/buildwise-pc/intent-v1/runs/` 아래에 저장하도록 되어 있다. 이 맥에서는 해당 완료 기록을 찾지 못했다.

1. 각 `run.json`의 모델 리비전과 `input_sha256`을 실제 입력과 대조한다. PC는 `manifest.json`을 거쳐 분할 파일을 확인한다.
2. 가구는 실행별 `train.jsonl`과 `token_audit.json`을 대조한다. v2·v3는 `selection.json`, `screening.json`과 선택된 행의 `target_source`를 함께 확인한다.
3. `complete.json`의 `adapter_sha256`과 `adapter/adapter_model.safetensors`가 일치하면 해당 실행의 어댑터 저장 완료를 확인할 수 있다.

## 2. 검색 모델 학습과 데이터 출처

[기존 실험별 학습·평가 이력](../파인튜닝데이터/학습_및_평가_이력.md)과 [기존 질문 887개의 원본 파일·행·결과](../파인튜닝데이터/기존_질문별_기록.jsonl)에 아래 자료를 연결했다. 표의 8자리 값은 체크포인트 SHA-256의 앞부분이다. [MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/faf4aa4225822f3bc6376869cb1164e8e3feedd0) 기반 DPR, [E5-small](https://huggingface.co/intfloat/multilingual-e5-small/tree/614241f622f53c4eeff9890bdc4f31cfecc418b3), [BGE-M3](https://huggingface.co/BAAI/bge-m3/tree/25b9af8e87a38eb120cfe87125383677b9cd309e)는 검색 모델이다. [BGE reranker](../../../backend/app/rag/reranker.py)는 후보 재정렬에 사용한다.

| 실험 | 학습·검증 자료 | 증빙과 한계 |
|---|---|---|
| 초기 PC DPR `6746cfb5` | [질문 150개·정답 문단 50개](../../../data/rag/training/consultation_domain_train.jsonl), [질문당 대조 1개](../../../data/rag/training/consultation_domain_negatives.jsonl) | [실행 코드](../../../backend/app/rag/dual_adapter_benchmark.py)와 모델 파일 확인. 당시 학습 입력 해시·폴드별 실행 로그 미확인 |
| PC DPR v2 `5395d310` | [PC 888 / 160](../../../data/rag/training/hardware_finetune_v2/manifest.json) | 12월 2일 로그의 학습·검증 파일, 초기·후보 체크포인트 해시 일치 |
| PC·가구 통합 E5 `a3ecfe89` | 위 PC 자료와 [가구 163 / 29](../../../data/rag/training/interior_finetune_v2/manifest.json). 학습 1,051문항, 검증 189문항 | [합치는 코드](../../../backend/app/rag/st_finetune.py). 1,052개 학습 삼중항, 264회 업데이트. 데이터 4개와 모델·ONNX `8063c95e` 해시 일치 |
| 초기 가구 DPR `4159e4ad` | [학습 4 / 검증 3 / 시험 3](../../../data/rag/interior/consultation_split_manifest.json) | [학습 입력과 분할 해시](../../../data/rag/models/interior_dpr/training.json) |
| 가구 조건 대조 DPR `487358a9` | [학습 64 / 검증 12 / 시험 12](../../../data/rag/interior/contrast_v2/manifest.json) | [학습 기록](../../../data/rag/models/interior_dpr_condition_v2/training.json) |
| 가구 BGE-M3 `d4ec0456` | 위 조건 대조 64 / 12 재사용. [별도 가상 시험 22개](../../../data/rag/interior/bge_m3_holdout.jsonl) | [실험 설명](../../../data/rag/models/interior_bge_m3/README.md) · [학습 기록](../../../data/rag/models/interior_bge_m3/training.json) |
| 가구 BGE 조건 보강 `50c3d822` | [추가 가상 질문](../../../data/rag/interior/bge_conditions/README.md) 66 / 29와 기존 64 / 12를 합쳐 130 / 41. 시험 32, 전이 8 | [실험 설명](../../../data/rag/models/interior_bge_conditions/README.md) · [학습 기록](../../../data/rag/models/interior_bge_conditions/training.json) |

12월 2일 두 실행은 이 맥의 캐시에서 확인했다. 경로는 `backend/.cache/dpr-v2-pc-torch-20261202/training_and_comparison.json`과 `backend/.cache/st-finetune-e5-small-docker-20261202/training_report.json`이다. 다른 환경에 이 로그가 없을 수 있다.

- **PC v2** [질문 구성 코드](../../../backend/app/domains/hardware/finetune_dataset.py)와 [학습 파일](../../../data/rag/training/hardware_finetune_v2/train.jsonl)을 대조했다. 합성 749개, 기존 검토 110개, 추가 작성 29개다. 비합성 표시 139개를 고객 실발화로 집계하지 않는다.
- **PC 근거**는 `gold`와 `negative`의 문단 ID를 [기본 자료 로더](../../../backend/app/rag/loader.py)와 [확장 자료 로더](../../../backend/app/domains/hardware/rag_sources.py)에 연결한다. [11월 18일 배포 ZIP](../../../data/rag/releases/2026-11-18/BUILDWISE_RAG_통합데이터_최종본_2026-11-17.zip)의 `데이터화/normalized/source_master.jsonl`, [11월 19일 증분](../../../data/rag/releases/2026-11-19/normalized/source_master.jsonl), [게임·조립 추가 자료](../../../data/rag/staging/2026-11-19-gaming-fit/normalized/source_master.jsonl), [부품 규격](../../../data/hardware/reviewed_fit_specs.json), [전력](../../../data/hardware/reviewed_power_specs.json), [GPU 전력](../../../data/hardware/gpu_power_references.json)이 원본 색인이다. PC v2 학습의 정답·대조 문단 884개 모두 URL을 찾았다.
- **가구 근거**는 [기본](../../../data/rag/interior/consultation_cards.jsonl)·[보충](../../../data/rag/interior/consultation_supplement.jsonl)·[확장](../../../data/rag/interior/consultation_expanded_cards.jsonl) 카드의 `id`와 `sources[]`의 제목·URL·용도로 추적한다. [가구 v2 학습](../../../data/rag/training/interior_finetune_v2/train.jsonl) 163건은 모두 합성 질문이다. 정답·대조 카드 22개 모두 URL을 찾았다.

### 12월 3일 공식 자료와 후속 실험

[발행처·문서별 원문 목록](../../데이터_수집/2026-12-03/자료_목록.md)과 [수집 이력](../../../data/rag/staging/2026-12-03-official-knowledge/sources.jsonl) 80개 중 45개를 확보했고 33개는 참조 전용, 2개는 수집 실패였다. 확보한 45개 원본의 SHA-256이 수집 기록과 일치했다. [검색 문단](../../../data/rag/staging/2026-12-03-official-knowledge/full_experiment/chunks.jsonl) 31,854건 전부 `metadata.source_id`로 연결했고 `source_url`과 `metadata.source_sha256`이 수집 기록과 일치했다. [문단 생성 코드](../../../backend/app/rag/ingestion.py)의 `document_hash`는 추출 텍스트의 해시다.

| 실험 | 사용 근거 및 재사용 범위 |
|---|---|
| [PC DPR `5eb54edc`](../../../data/rag/staging/2026-12-03-official-knowledge/full_experiment/hardware-training.json) · [가구 DPR `323745cc`](../../../data/rag/staging/2026-12-03-official-knowledge/full_experiment/interior-training.json) | [분할](../../../data/rag/staging/2026-12-03-official-knowledge/full_experiment/split_manifest.json) 기준 PC 26 / 8 / 12, 가구 61 / 28 / 34. [최초 학습 87개](../../../data/rag/staging/2026-12-03-official-knowledge/full_experiment/train.jsonl)의 정답·대조 원문은 PC 5개와 가구 16개다. |
| [가구 복습 DPR `2a04e957`](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_retrain/selected.json) | [학습 125개](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_retrain/train.jsonl)는 공식 61개와 기존 상담 64개. 검증 41개, 시험 48개 |
| [가구 혼합 블라인드](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_blind/locked.json) | [학습 파일 161개](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_blind/train.jsonl)는 공식 61개와 상담 100개. 개발 95개, 시험 73개. 복습 행에는 `training_track`·`source_file`·`source_line`이 있다. |
| [가구 공식문서 DPR `998537e3`](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_official_blind/official-training.json) | [학습 123개](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_official_blind/train.jsonl)는 최초 가구 61·28·34를 모두 재사용했다. 최초 시험 34개는 이 모델에서 회귀 확인용이다. |
| [가구 상담 전용](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_consultation_blind/locked.json) | [참조 133개](../../../data/rag/staging/2026-12-03-official-knowledge/interior_dpr_consultation_blind/training_references.jsonl), 개발 84개, 시험 42개. 참조 건수만으로 가중치 학습 건수를 확정하지 않았다. |

## 3. 평가·검토 자료

- [상담 Recall@3](../../../data/rag/staging/2026-12-03-official-knowledge/interior_recall_r5/manifest.json)과 [후속](../../../data/rag/staging/2026-12-03-official-knowledge/interior_recall_r5_followup/manifest.json), [R6 최초](../../../data/rag/staging/2026-12-03-official-knowledge/interior_top1_r6/manifest.json)·[상담](../../../data/rag/staging/2026-12-03-official-knowledge/interior_top1_r6_consultation/manifest.json)·[공식](../../../data/rag/staging/2026-12-03-official-knowledge/interior_top1_r6_official/manifest.json)은 검색·재정렬 실험으로 별도 관리한다.
- [가구 고정 평가](../파인튜닝데이터/고정평가/README.md)는 제조사 원문 9개, 근거 단락 19개, 가상 문항 23개다. [상담 평가](../파인튜닝데이터/상담평가/README.md)는 117문항에 5조건, 응답 585개다. [PC 다중 대화](../파인튜닝데이터/상담평가/PC_다중대화_전후비교.md)와 [가구 57문항](../파인튜닝데이터/상담평가/가구_57문항_동일기준_전후비교.md)도 평가 기록이다.
- 가구 LLM의 [초기 가상 질문](../../../scripts/rag_ml/interior_sft/synthetic_questions.json), [의도 평가](../../../scripts/rag_ml/interior_sft/intent_holdout.json), [후속 평가](../../../scripts/rag_ml/interior_sft/followup_holdout.json)는 학습 데이터와 구분한다.
- [공정위 사후상담, 소프시스, 오늘의집 검토 내역](../파인튜닝데이터/가구_상담_지도학습_결과.md)은 위 가구 지도학습 복원 입력에서 제외했다. [KorQuAD v1](https://korquad.github.io/category/1.0_KOR.html)은 [실험 코드](../../../backend/app/rag/korquad.py)만으로 이번 모델의 학습을 확인할 수 없다. PC 의도 v1에는 AI Hub 102와 프로젝트 자체 제작 자료만 들어 있다.
- [부품 가격·사진·호환성·전력 등 카탈로그 출처](데이터_출처와_검증_근거.md)는 별도 관리한다. 카탈로그 전체를 상담 LLM 학습 건수에 포함하지 않는다.

## 원문 링크와 학습 자료 위치

아래 표는 2026-12-17에 저장된 파일 기준이다. PC와 가구 카드 표는 URL별로 묶었다. 공식 문서 표는 같은 법령 페이지의 서로 다른 별표까지 구분해 문서 ID별로 적었다. 원문 페이지의 현재 내용이나 재사용 권한은 별도 확인이 필요하다.

<details>
<summary>PC 초기 DPR과 v2에서 정답 또는 대조 근거로 지정한 URL 557개</summary>

숫자는 해당 학습 JSONL의 첫 줄을 1로 센 행 번호다. 초기 입력은 [정답](../../../data/rag/training/consultation_domain_train.jsonl)과 [대조](../../../data/rag/training/consultation_domain_negatives.jsonl)의 같은 행에 같은 ID가 있다. [PC v2](../../../data/rag/training/hardware_finetune_v2/train.jsonl)는 한 행에 둘 다 있다. 초기 입력은 코드 기준이며 v2는 DPR과 통합 E5가 공유했다. 정규 URL을 우선하고 여러 제목이 있으면 대표 제목을 표시했다.

| 원문 | 초기 입력 행 | v2 학습 행 |
|---|---|---|
| [Radeon RX 9070 XT 제품 요구사항](<https://www.amd.com/en/products/graphics/desktops/radeon/9000-series/amd-radeon-rx-9070xt.html>) | 109, 110, 111, 112, 113, 114, 115, 116, 117 | 73, 74, 75, 76, 77, 78, 79, 80, 81 |
| [AMD Socket AM4 CPU·칩셋 호환표](<https://www.amd.com/en/products/processors/chipsets/am4.html>) | 61, 62, 63, 64, 65, 66 | — |
| [AMD Socket AM5 칩셋 호환성](<https://www.amd.com/en/products/processors/chipsets/am5.html>) | 61, 62, 63, 64, 65, 66 | — |
| [AMD Ryzen 7 5800X 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/5000-series/amd-ryzen-7-5800x.html>) | — | 607 |
| [AMD Ryzen 5 7600 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-5-7600.html>) | — | 636 |
| [AMD Ryzen 5 7600X 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-5-7600x.html>) | — | 636 |
| [AMD Ryzen 7 7700 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-7-7700.html>) | — | 604, 607, 634 |
| [AMD Ryzen 9 7900 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-9-7900.html>) | — | 615, 647 |
| [AMD Ryzen 9 7900X 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-9-7900x.html>) | — | 615 |
| [AMD Ryzen 9 7950X 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/7000-series/amd-ryzen-9-7950x.html>) | — | 647 |
| [AMD Ryzen 7 8700F 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/8000-series/amd-ryzen-7-8700f.html>) | — | 634 |
| [AMD Ryzen 7 8700G 제조사 공식 규격](<https://www.amd.com/en/products/processors/desktops/ryzen/8000-series/amd-ryzen-7-8700g.html>) | — | 604 |
| [AMD Ryzen 7 9800X3D Desktop Processor · Specifications](<https://www.amd.com/en/products/processors/desktops/ryzen/9000-series/amd-ryzen-7-9800X3D.html>) | — | 135, 136, 137, 138, 167 |
| [FirePro W600 공식 전력 사양](<https://www.amd.com/en/support/downloads/drivers.html/graphics/firepro/firepro-wx000-series/firepro-w600.html>) | — | 875 |
| [FirePro W5100 공식 전력 사양](<https://www.amd.com/en/support/downloads/drivers.html/graphics/firepro/firepro-wx100-series/firepro-w5100.html>) | — | 875 |
| [Liquid Freezer III 240 – Technical specifications](<https://www.arctic.de/en/Liquid-Freezer-III-240/ACFRE00134A>) | — | 155, 156, 164 |
| [ASRock Challenger OC 제조사 공식 규격](<https://www.asrock.com/Graphics-Card/AMD/Radeon%20RX%207700%20XT%20Challenger%2012GB%20OC/>) | — | 509, 518 |
| [ASRock Intel Arc A380 Challenger ITX 제조사 공식 규격](<https://www.asrock.com/Graphics-Card/Intel/Intel%20Arc%20A380%20Challenger%20ITX%206GB%20OC/#Specification>) | — | 509, 518 |
| [ASRock Memory QVL](<https://www.asrock.com/support/supportlist.asp?cat=memory>) | 85, 86, 87, 88, 89, 90 | 49, 50, 51, 52, 53, 54 |
| [Fractal Design Torrent 제조사 공식 규격 외 1건](<https://assets.fractal-design.com/files/uxzbxy2o/production/03b86180d162fdc4ef0e881e1c9ea24e1fa6d846.pdf>) | — | 578, 580 |
| [Fractal Design Meshify 3 XL 제조사 공식 규격 외 4건](<https://assets.fractal-design.com/files/uxzbxy2o/production/07e9eb4bd1d64a691a08c19653ab59010a56ee53.pdf>) | — | 267, 268, 287, 288, 527 |
| [Fractal Design Meshify C 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/08ea73445ffbd607b475bea97ac1ac4f00757bf5.pdf>) | — | 547 |
| [Fractal Design Meshify 2 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/1b5e72d86317371ecfa754c2f99957b7ae3ce173.pdf>) | — | 521, 547 |
| [Fractal Design Meshify 2 XL 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/1bc60fe11df0e6b0269090a88eec38f36586ff3c.pdf>) | — | 521 |
| [North Product Sheet (English) 외 2건](<https://assets.fractal-design.com/files/uxzbxy2o/production/23a01a08f4b1cecd7b3efda20f85d8dcee09d891.pdf>) | — | 143, 144, 145, 146, 147, 148, 149, 150, 151, 152, 155, 157, 271, 272, 575, 581 |
| [Fractal Design Terra 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/391efea65d814bee3d8774ce5cab5d10d8719c7c.pdf>) | — | 573, 577 |
| [Fractal Design Meshify 3 제조사 공식 규격 외 1건](<https://assets.fractal-design.com/files/uxzbxy2o/production/50476fee3b3101e6d05d1bd5c1ff30f1738e378b.pdf>) | — | 301, 302, 527, 582 |
| [Fractal Design Define 7 XL Dark 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/5132765576dd5fff6c58e2e7fe06d7ff98f78ef7.pdf>) | — | 524 |
| [Fractal Design Pop Mini Silent 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/5283ee72b065511c5a27c3ad8ace4171877e6c54.pdf>) | — | 528 |
| [Fractal Design Pop XL Air 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/53d34a56d9cb8b633a5609ca65f39de498ff4b27.pdf>) | — | 541, 567 |
| [Fractal Design Epoch 제조사 공식 규격 외 3건](<https://assets.fractal-design.com/files/uxzbxy2o/production/63689e50c0c316464914235f9bb29525bd6787c3.pdf>) | — | 329, 330, 349, 350 |
| [Fractal Design Era 2 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/74b237a6f0ad974a72d19a47b972c0c082b38882.pdf>) | — | 536 |
| [Fractal Design Pop Mini Air 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/7bfbaea350f51ede3fb798612c886ee1571ad92b.pdf>) | — | 541, 567 |
| [Fractal Design Define 7 제조사 공식 규격 외 1건](<https://assets.fractal-design.com/files/uxzbxy2o/production/852dd68250fda2057eea5ec696e97507d568f1e7.pdf>) | — | 524, 534 |
| [Fractal Design Define 7 Compact 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/9469a1a218e61563c36ec487d1401fc21f583103.pdf>) | — | 534 |
| [Fractal Design Focus 2 제조사 공식 규격 외 1건](<https://assets.fractal-design.com/files/uxzbxy2o/production/a00f2005cd343c77435958320ffdaf2cbfb5926e.pdf>) | — | 536, 563 |
| [Fractal Design North XL 제조사 공식 규격 외 1건](<https://assets.fractal-design.com/files/uxzbxy2o/production/b37905543999e978d5829a0baf766a6e086de742.pdf>) | — | 539, 550 |
| [Fractal Design Pop XL Silent 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/be7ff0c6143475c122e2e02c4aae489be3d9a841.pdf>) | — | 528 |
| [Fractal Design Focus G 제조사 공식 규격 외 1건](<https://assets.fractal-design.com/files/uxzbxy2o/production/bfcdae7ef9022e9b706aafcdfd1203c23153bf2b.pdf>) | — | 565, 574 |
| [Fractal Design Core 1100 제조사 공식 규격](<https://assets.fractal-design.com/files/uxzbxy2o/production/ccd8e9dc6d654fc3c815766556bb44741a8c898c.pdf>) | — | 577 |
| [현재 설치된 메모리 및 드라이브의 최대 용량 확인 방법](<https://www.asus.com/kr/support/faq/1043136>) | 40, 41, 42 | — |
| [Asus Prime AP201 제조사 공식 규격](<https://www.asus.com/motherboards-components/cases/prime/asus-prime-ap201-microatx-case/techspec/>) | — | 564 |
| [ASUS GeForce RTX 5080 16GB GDDR7 Noctua OC Edition — Tech Specs](<https://www.asus.com/motherboards-components/graphics-cards/asus/rtx5080-o16g-noctua/techspec/>) | — | 154, 163, 164, 165, 166 |
| [Asus TUF GAMING X870E-PLUS WIFI7 제조사 공식 규격](<https://www.asus.com/motherboards-components/motherboards/tuf-gaming/tuf-gaming-x870e-plus-wifi7/techspec/>) | — | 652 |
| [Asus TUF GAMING Z790-BTF WIFI 제조사 공식 규격](<https://www.asus.com/motherboards-components/motherboards/tuf-gaming/tuf-gaming-z790-btf-wifi/techspec/>) | — | 652 |
| [ASUS CPU·메모리 QVL 조회 방법](<https://www.asus.com/support/faq/1043883>) | 67, 68, 69 | 37, 38, 39 |
| [be quiet! Pure Base 500 제조사 공식 규격](<https://bequiet.com/en/case/1720>) | — | 263, 264, 529 |
| [be quiet! Pure Base 500 공식 소비전력 자료](<https://www.bequiet.com/en/case/1720>) | — | 263, 264 |
| [Noctua NH-U12A · product information sheet](<https://cdn.noctua.at/media/noctua_nh_u12a_infosheet_en_web.pdf>) | — | 131, 132, 133, 134 |
| [Can I upgrade the hardware in my notebook or netbook?](<https://community.acer.com/en/kb/articles/577-can-i-upgrade-the-hardware-in-my-notebook-or-netbook>) | 43, 44, 45, 49, 50, 51 | 22, 23, 24, 28, 29, 30 |
| [MateBook 메모리·저장장치·그래픽 교체 가능 여부](<https://consumer.huawei.com/pe/support/content/es-us15809400>) | 52, 53, 54, 76, 77, 78 | — |
| [Cooler Master MasterBox Q300L 제조사 공식 규격](<https://www.coolermaster.com/en-us/products/masterbox-q300l-white.html>) | — | 573 |
| [HXi Series Fully Modular Ultra-Low Noise Platinum ATX Power Supplies – HX1000i](<https://www.corsair.com/ca/en/explorer/diy-builder/power-supply-units/corsair-hxi-series/>) | — | 153, 159, 160 |
| [CORSAIR Memory Finder](<https://www.corsair.com/us/en/c/memory>) | 55, 56, 57, 103, 104, 105 | 31, 32, 33, 67, 68, 69 |
| [Corsair iCUE H150i RGB PRO XT 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060045-ww/icue-h150i-rgb-pro-xt-liquid-cpu-cooler-cw-9060045-ww>) | — | 726, 732 |
| [Corsair iCUE H100i ELITE CAPELLIX XT 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060068-ww/icue-h100i-elite-capellix-xt-liquid-cpu-cooler>) | — | 714, 721, 723 |
| [Corsair iCUE H150i ELITE CAPELLIX XT 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060073-ww/icue-h150i-elite-capellix-xt-liquid-cpu-cooler-white>) | — | 721, 723 |
| [Corsair iCUE H100i RGB ELITE 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060078-ww/icue-h100i-rgb-elite-liquid-cpu-cooler-white-cw-9060078-ww>) | — | 714 |
| [Corsair NAUTILUS 240 RS 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060088-ww/nautilus-240-rs-liquid-cpu-cooler-cw-9060088-ww>) | — | 710, 716, 719 |
| [Corsair NAUTILUS 360 RS 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060089-ww/nautilus-360-rs-liquid-cpu-cooler-cw-9060089-ww>) | — | 719 |
| [Corsair NAUTILUS 240 RS ARGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060092-ww/nautilus-240-rs-argb-liquid-cpu-cooler-cw-9060092-ww>) | — | 716 |
| [Corsair NAUTILUS 240 RS ARGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9060094-ww/nautilus-240-rs-argb-liquid-cpu-cooler-white-cw-9060094-ww>) | — | 710 |
| [Corsair iCUE LINK H100i RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061001-ww/icue-link-h100i-rgb-aio-liquid-cpu-cooler-cw-9061001-ww>) | — | 708, 733, 734 |
| [Corsair iCUE LINK H115i RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061002-ww/icue-link-h115i-rgb-aio-liquid-cpu-cooler-cw-9061002-ww>) | — | 734 |
| [Corsair iCUE LINK H100i RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061005-ww/icue-link-h100i-rgb-aio-liquid-cpu-cooler-white-cw-9061005-ww>) | — | 731 |
| [Corsair iCUE LINK H150i RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061006-ww/icue-link-h150i-rgb-aio-liquid-cpu-cooler-white-cw-9061006-ww>) | — | 708, 726 |
| [Corsair iCUE LINK H100i LCD 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061007-ww/icue-link-h100i-lcd-liquid-cpu-cooler-cw-9061007-ww>) | — | 731, 733 |
| [Corsair iCUE LINK TITAN 360 RX RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061021-ww/icue-link-titan-360-rx-rgb-aio-liquid-cpu-cooler-white-cw-9061021-ww>) | — | 704, 707 |
| [Corsair iCUE LINK TITAN 240 RX LCD 제조사 공식 규격](<https://www.corsair.com/us/en/p/cpu-coolers/cw-9061022-ww/icue-link-titan-240-rx-lcd-liquid-cpu-cooler-cw-9061022-ww>) | — | 704, 707 |
| [Corsair Vengeance RGB RS 32 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmg32gx4m2e3200c16/vengeance-rgb-rs-32gb-2-x-16gb-ddr4-dram-3200mhz-c16-memory-kit-cmg32gx4m2e3200c16>) | — | 811 |
| [Corsair Vengeance RGB RS 8 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmg8gx4m1d3600c18/vengeance-rgb-rs-8gb-1-x-8gb-ddr4-dram-3600mhz-c18-memory-kit-cmg8gx4m1d3600c18>) | — | 811 |
| [Corsair Vengeance RGB Pro SL 128 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmh128gx4m4e3200c16/vengeance-rgb-pro-sl-128gb-4x32gb-ddr4-dram-3200mhz-c16-memory-kit-a-black-cmh128gx4m4e3200c16>) | — | 803 |
| [Corsair Vengeance RGB Pro SL 16 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmh16gx4m2z4000c18/vengeance-rgb-pro-sl-16gb-2-x-8gb-ddr4-dram-4000mhz-c18-memory-kit-a-black-cmh16gx4m2z4000c18>) | — | 800 |
| [Corsair Vengeance RGB Pro SL 32 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmh32gx4m2k4000c18/vengeance-rgb-pro-sl-32gb-2-x-16gb-ddr4-dram-4000mhz-c18-memory-kit-a-black-cmh32gx4m2k4000c18>) | — | 815 |
| [Corsair Vengeance RGB Pro SL 32 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmh32gx4m4e3200c16/vengeance-rgb-pro-sl-32gb-4x8gb-ddr4-dram-3200mhz-c16-memory-kit-a-black-cmh32gx4m4e3200c16>) | — | 802 |
| [Corsair Vengeance RGB Pro SL 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmh64gx4m4d3600c18w/vengeance-rgb-pro-sl-64gb-4-x-16gb-ddr4-dram-3600mhz-c18-memory-kit-a-white-cmh64gx4m4d3600c18w>) | — | 799, 815 |
| [Corsair Vengeance RGB 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmh64gx5m2b6400c32/vengeance-rgb-64gb-2x32gb-ddr5-dram-6400mts-c32-memory-kit-black-cmh64gx5m2b6400c32>) | — | 797 |
| [Corsair Vengeance LPX 16 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk16gx4m2a2666c16w/vengeancea-lpx-16gb-2-x-8gb-ddr4-dram-2666mhz-c16-memory-kit-a-white-cmk16gx4m2a2666c16w>) | — | 780 |
| [Corsair Vengeance LPX 32 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk32gx4m2a2133c13/vengeancea-lpx-32gb-2-x-16gb-ddr4-dram-2133mhz-c13-memory-kit-black-cmk32gx4m2a2133c13>) | — | 804 |
| [Corsair Vengeance LPX 4 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk4gx4m1a2400c16/vengeancea-lpx-4gb-1-x-4gb-ddr4-dram-2400mhz-c16-memory-kit-black-cmk4gx4m1a2400c16>) | — | 798 |
| [Corsair Vengeance 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk64gx5m2a4400c36/vengeancea-64gb-2x32gb-ddr5-dram-4400mhz-c36-memory-kit-a-black-cmk64gx5m2a4400c36>) | — | 779 |
| [Corsair Vengeance LPX 8 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk8gx4m2a2666c16/vengeancea-lpx-8gb-2-x-4gb-ddr4-dram-2666mhz-c16-memory-kit-black-cmk8gx4m2a2666c16>) | — | 780, 804 |
| [Corsair Vengeance LPX 8 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk8gx4m2a2666c16r/vengeancea-lpx-8gb-2-x-4gb-ddr4-dram-2666mhz-c16-memory-kit-red-cmk8gx4m2a2666c16r>) | — | 807 |
| [Corsair Vengeance 96 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmk96gx5m2b6000z30/vengeance-96gb-2x48gb-ddr5-dram-6000mts-cl30-amd-expo-intel-xmp-memory-kit-cmk96gx5m2b6000z30>) | — | 830 |
| [Corsair Dominator Titanium 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmp64gx5m2b6400c32/dominator-titanium-rgb-2x32gb-ddr5-dram-6400mt-s-cl32-intel-xmp-memory-kit-cmp64gx5m2b6400c32>) | — | 812 |
| [Corsair Dominator Titanium First Edition 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmp64gx5m2x6600c32few/dominator-titanium-2x32gb-first-edition-ddr5-dram-6600mt-s-cl32-intel-xmp-white-memory-kit-cmp64gx5m2x6600c32few>) | — | 827 |
| [Corsair Dominator Titanium 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmp64gx5m4b6400c32w/dominator-titanium-rgb-4x16gb-ddr5-dram-6400mt-s-cl32-intel-xmp-memory-kit-white-cmp64gx5m4b6400c32w>) | — | 827 |
| [Corsair Dominator Titanium 96 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmp96gx5m2b6400c32/dominator-titanium-rgb-2x48gb-ddr5-dram-6400mt-s-cl32-intel-xmp-memory-kit-cmp96gx5m2b6400c32>) | — | 830 |
| [Corsair Dominator Titanium 96 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmp96gx5m4b6000c30/dominator-titanium-rgb-4x24gb-ddr5-dram-6000mt-s-cl30-intel-xmp-memory-kit-cmp96gx5m4b6000c30>) | — | 812 |
| [Corsair Vengeance Performance 16 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmsx16gx4m2a2400c16/vengeancea-series-16gb-2x8gb-ddr4-sodimm-2400mhz-cl16-memory-kit-cmsx16gx4m2a2400c16>) | — | 810 |
| [Corsair CMSX4GX4M1A2400C16 4 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmsx4gx4m1a2400c16/vengeancea-series-4gb-1-x-4gb-ddr4-sodimm-2400mhz-cl16-memory-kit-cmsx4gx4m1a2400c16>) | — | 805 |
| [Corsair Vengeance Performance 8 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmsx8gx4m1a2400c16/vengeancea-series-8gb-1-x-8gb-ddr4-sodimm-2400mhz-cl16-memory-kit-cmsx8gx4m1a2400c16>) | — | 810 |
| [Corsair Dominator Platinum RGB 16 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmt16gx4m2k4000c19w/dominatora-platinum-rgb-16gb-2-x-8gb-ddr4-dram-4000mhz-c19-memory-kit-a-white-cmt16gx4m2k4000c19w>) | — | 801, 808 |
| [Corsair Vengeance RGB Pro 128 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmw128gx4m4d3000c16/vengeancea-rgb-pro-128gb-4-x-32gb-ddr4-dram-3000mhz-c16-memory-kit-a-black-cmw128gx4m4d3000c16>) | — | 803 |
| [Corsair Vengeance RGB Pro 32 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmw32gx4m4c3600c18w/vengeancea-rgb-pro-32gb-4-x-8gb-ddr4-dram-3600mhz-c18-memory-kit-a-white-cmw32gx4m4c3600c18w>) | — | 802 |
| [Corsair Vengeance RGB Pro 64 GB 제조사 공식 규격](<https://www.corsair.com/us/en/p/memory/cmw64gx4m2e3200c16/vengeancea-rgb-pro-64gb-2-x-32gb-ddr4-dram-3200mhz-c16-memory-kit-a-black-cmw64gx4m2e3200c16>) | — | 797, 799 |
| [Corsair iCUE 220T RGB Airflow 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011173-ww/icue-220t-rgb-airflow-tempered-glass-mid-tower-smart-case-black-cc-9011173-ww>) | — | 579 |
| [Corsair 4000D Airflow 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011201-ww/4000d-airflow-tempered-glass-mid-tower-atx-case-white-cc-9011201-ww>) | — | 583 |
| [Corsair 5000D AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011211-ww/5000d-airflow-tempered-glass-mid-tower-atx-pc-case-white-cc-9011211-ww>) | — | 557 |
| [Corsair iCUE 5000X RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011213-ww/icue-5000x-rgb-tempered-glass-mid-tower-atx-pc-smart-case-white-cc-9011213-ww>) | — | 543 |
| [Corsair 7000D AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011219-ww/7000d-airflow-full-tower-atx-pc-case-white-cc-9011219-ww>) | — | 554, 564 |
| [Corsair iCUE 4000D RGB Airflow QL Edition 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011232-ww/icue-4000d-rgb-airflow-ql-edition-mid-tower-atx-case-true-white-cc-9011232-ww>) | — | 548 |
| [Corsair iCUE 5000X RGB QL Edition 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011233-ww/icue-5000x-rgb-ql-edition-mid-tower-atx-case-true-white-cc-9011233-ww>) | — | 543, 548 |
| [Corsair iCUE 4000D RGB AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011240-ww/icue-4000d-rgb-airflow-mid-tower-case-black-3x-af120-rgb-elite-fans-icue-lighting-node-pro-controller-high-airflow-design-cc-9011240-ww>) | — | 579, 583 |
| [Corsair iCUE 5000D RGB AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011242-ww/icue-5000d-rgb-airflow-mid-tower-case-black-3x-af120-rgb-elite-fans-icue-lighting-node-pro-controller-high-airflow-design-cc-9011242-ww>) | — | 557 |
| [Corsair 2000D AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011245-ww/2000d-airflow-mini-itx-pc-case-white-cc-9011245-ww>) | — | 532, 554 |
| [Corsair 2000D RGB AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011246-ww/2000d-rgb-airflow-mini-itx-pc-case-black-cc-9011246-ww>) | — | 532 |
| [Corsair 3000D AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011252-ww/3000d-tempered-glass-mid-tower-white-cc-9011252-ww>) | — | 558, 559 |
| [Corsair 3000D RGB AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011255-ww/3000d-rgb-tempered-glass-mid-tower-black-cc-9011255-ww>) | — | 559 |
| [Corsair 3000D RGB AIRFLOW 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011256-ww/3000d-rgb-tempered-glass-mid-tower-white-cc-9011256-ww>) | — | 558 |
| [Corsair 2500X 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011265-ww/2500x-mid-tower-dual-chamber-pc-case-black-cc-9011265-ww>) | — | 560, 572, 584 |
| [Corsair 2500X 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011266-ww/2500x-mid-tower-dual-chamber-pc-case-white-cc-9011266-ww>) | — | 549 |
| [Corsair iCUE LINK 6500X RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011269-ww/icue-link-6500x-rgb-mid-tower-atx-dual-chamber-pc-case-black-cc-9011269-ww>) | — | 538 |
| [Corsair iCUE LINK 6500X RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011270-ww/icue-link-6500x-rgb-mid-tower-atx-dual-chamber-pc-case-white-cc-9011270-ww>) | — | 544 |
| [Corsair 3500X 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011276-ww/3500x-mid-tower-pc-case-cc-9011276-ww>) | — | 540 |
| [Corsair 3500X 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011277-ww/3500x-mid-tower-pc-case-white-cc-9011277-ww>) | — | 535 |
| [Corsair 3500X ARGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011279-ww/3500x-argb-mid-tower-pc-case-white-cc-9011279-ww>) | — | 535, 540 |
| [Corsair iCUE LINK 3500X RGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011281-ww/icue-link-3500x-rgb-mid-tower-pc-case-white-cc-9011281-ww>) | — | 538 |
| [Corsair 6500X 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011284-ww/6500x-mid-tower-dual-chamber-pc-case-white-bamboo-wood-cc-9011284-ww>) | — | 544 |
| [Corsair 2500X Walnut 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011286-ww/2500x-micro-atx-dual-chamber-pc-case-black-walnut-wood-cc-9011286-ww>) | — | 549 |
| [Corsair 2500X Obsidian 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011287-ww/2500x-micro-atx-dual-chamber-pc-case-black-obsidian-aluminum-cc-9011287-ww>) | — | 584 |
| [Corsair 2500X Bamboo 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011288-ww/2500x-micro-atx-dual-chamber-pc-case-white-bamboo-wood-cc-9011288-ww>) | — | 572 |
| [Corsair 2500X Satin 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011289-ww/2500x-micro-atx-dual-chamber-pc-case-white-satin-gray-aluminum-cc-9011289-ww>) | — | 560 |
| [Corsair FRAME 4000D RS ARGB 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011296-ww/frame-4000d-rs-argb-modular-mid-tower-pc-case-cc-9011296-ww>) | — | 531 |
| [Corsair FRAME 4000D RS 제조사 공식 규격](<https://www.corsair.com/us/en/p/pc-cases/cc-9011313-ww/frame-4000d-rs-modular-mid-tower-pc-case-white-cc-9011313-ww>) | — | 531 |
| [Corsair HX1200i 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020070-na/hxi-series-hx1200i-high-performance-atx-power-supply-1200-watt-80-plus-platinum-certified-psu-cp-9020070-na>) | — | 747 |
| [Corsair RM1000x 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020094-na/rmx-series-rm1000x-1000-watt-80-plus-gold-certified-fully-modular-psu-cp-9020094-na>) | — | 739, 741, 747, 774 |
| [Corsair CX650 (2017) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020122-na/cx-series-cx650-650-watt-80-plus-bronze-certified-atx-psu-cp-9020122-na>) | — | 774 |
| [Corsair HX1000 Platinum 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020139-na/hx-series-hx1000-1000-watt-80-plus-platinum-certified-fully-modular-psu-cp-9020139-na>) | — | 737, 768 |
| [Corsair HX1200 Platinum 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020140-na/hx-series-hx1200-1200-watt-80-plus-platinum-certified-fully-modular-psu-cp-9020140-na>) | — | 737, 768 |
| [Corsair RM750x (2018) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020179-na/rmx-series-rm750x-750-watt-80-plus-gold-certified-fully-modular-psu-cp-9020179-na>) | — | 762, 769 |
| [Corsair RM850x (2018) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020180-na/rmx-series-rm850x-850-watt-80-plus-gold-certified-fully-modular-psu-cp-9020180-na>) | — | 762 |
| [Corsair RM850x (2018) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020188-na/rmx-white-series-rm850x-850-watt-80-plus-gold-certified-fully-modular-psu-cp-9020188-na>) | — | 761, 769 |
| [Corsair RM650 (2019) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020194-na/rm-series-rm650-650-watt-80-plus-gold-certified-fully-modular-psu-cp-9020194-na>) | — | 743 |
| [Corsair RM850x (2021) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020200-na/rmx-series-rm850x-850-watt-80-plus-gold-fully-modular-atx-psu-cp-9020200-na>) | — | 758, 777 |
| [Corsair HX1500i (2022) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020215-na/hxi-series-fully-modular-atx-power-supply-cp-9020215-na>) | — | 766, 776 |
| [Corsair CX650M (2021) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020221-na/cx-m-series-cx650m-650-watt-80-plus-bronze-semi-modular-atx-psu-cp-9020221-na>) | — | 758, 777 |
| [Corsair RM650 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020233-na/rm-series-rm650-650-watt-80-plus-gold-fully-modular-atx-psu-cp-9020233-na>) | — | 743 |
| [Corsair RM750x SHIFT 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020251-na/rm750x-shift-80-plus-gold-fully-modular-atx-power-supply-cp-9020251-na>) | — | 749 |
| [Corsair RM850x SHIFT 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020252-na/rm850x-shift-80-plus-gold-fully-modular-atx-power-supply-cp-9020252-na>) | — | 761 |
| [Corsair RM1000x SHIFT 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020253-na/rm1000x-shift-80-plus-gold-fully-modular-atx-power-supply-cp-9020253-na>) | — | 741, 745 |
| [Corsair RM1200x SHIFT 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020254-na/rm1200x-shift-80-plus-gold-fully-modular-atx-power-supply-cp-9020254-na>) | — | 745 |
| [Corsair HX1000i (2023) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020259-na/hx1000i-fully-modular-ultra-low-noise-platinum-atx-1000-watt-pc-power-supply-cp-9020259-na>) | — | 763 |
| [Corsair HX1500i (2023) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020261-na/hx1500i-fully-modular-ultra-low-noise-platinum-atx-1500-watt-pc-power-supply-cp-9020261-na>) | — | 766, 776 |
| [Corsair RM850e (2023) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020263-na/rme-series-rm850e-fully-modular-low-noise-atx-power-supply-cp-9020263-na>) | — | 738, 770 |
| [Corsair RM1000e (2023) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020264-na/rme-series-rm1000e-fully-modular-low-noise-atx-power-supply-cp-9020264-na>) | — | 750, 755 |
| [Corsair RM850x (2024) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020270-na/rmx-series-rm850x-fully-modular-power-supply-cp-9020270-na>) | — | 757, 775 |
| [Corsair RM1000x (2024) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020271-na/rmx-series-rm1000x-fully-modular-power-supply-cp-9020271-na>) | — | 751 |
| [Corsair RM850x SHIFT 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020274-na/rm850x-shift-80-plus-gold-fully-modular-atx-power-supply-white-na-cp-9020274-na>) | — | 736 |
| [Corsair RM1000x SHIFT 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020275-na/rm1000x-shift-80-plus-gold-fully-modular-atx-power-supply-white-na-cp-9020275-na>) | — | 736 |
| [Corsair CX (2023) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020277-na/cx-series-cx550-550-watt-80-plus-bronze-atx-power-supply-cp-9020277-na>) | — | 763 |
| [Corsair RM750x (2024) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020285-na/rmx-series-rm750x-fully-modular-power-supply-cp-9020285-na>) | — | 749, 751, 757, 775 |
| [Corsair RM750e (2025) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020292-na/rme-series-rm750e-fully-modular-low-noise-atx-power-supply-white-na-cp-9020292-na>) | — | 754 |
| [Corsair RM850e (2025) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020293-na/rme-series-rm850e-fully-modular-low-noise-atx-power-supply-white-na-cp-9020293-na>) | — | 738, 770 |
| [Corsair RM750e (2025) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020295-na/rme-series-rm750e-fully-modular-low-noise-atx-power-supply-cp-9020295-na>) | — | 744 |
| [Corsair RM1000e (2025) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020297-na/rme-series-rm1000e-fully-modular-low-noise-atx-power-supply-cp-9020297-na>) | — | 744, 750, 755 |
| [RM850x SHIFT Fully Modular ATX Power Supply · CP-9020299-NA](<https://www.corsair.com/us/en/p/psu/cp-9020299-na/rm850x-shift-fully-modular-atx-power-supply-cp-9020299-na>) | — | 141, 142 |
| [Corsair RM650e (2025) 제조사 공식 규격](<https://www.corsair.com/us/en/p/psu/cp-9020302-na/rme-series-rm650e-fully-modular-low-noise-atx-power-supply-cp-9020302-na>) | — | 754 |
| [Crucial P3 Plus 제조사 공식 규격](<https://www.crucial.com/content/dam/crucial/ssd-products/p3-plus/flyers/b2c/crucial-p3plus-productflyer-consumer.pdf>) | — | 837 |
| [Corsair RM850x (ATX v3.1) · Test Results Report 24PS2399A](<https://www.cybenetics.com/ISO17025/psus/2399/>) | — | 127, 128, 129, 130 |
| [Corsair RM850x Shift (ATX v3.1) · Test Results Report 25PS2879A](<https://www.cybenetics.com/ISO17025/psus/2879/>) | — | 127, 128, 129, 130, 141, 142 |
| [How to Daisy Chain Monitors for a Multi-Display Setup](<https://www.dell.com/support/contents/en-us/article/product-support/self-support-knowledgebase/monitor-screen-video/guide-daisy-chain-monitors>) | 145, 146, 147, 148, 149, 150 | 105, 106, 107, 108, 109, 110 |
| [Dell 컴퓨터에 RAM 또는 시스템 메모리를 설치하거나 업그레이드하는 방법](<https://www.dell.com/support/kbdoc/ko-kr/000129299/dell-%ec%bb%b4%ed%93%a8%ed%84%b0%ec%97%90-ram-%eb%98%90%eb%8a%94-%ec%8b%9c%ec%8a%a4%ed%85%9c-%eb%a9%94%eb%aa%a8%eb%a6%ac%eb%a5%bc-%ec%84%a4%ec%b9%98%ed%95%98%ea%b1%b0%eb%82%98-%ec%97%85%ea%b7%b8%eb%a0%88%ec%9d%b4%eb%93%9c%ed%95%98%eb%8a%94-%eb%b0%a9%eb%b2%95>) | 31, 32, 33, 34, 35, 36, 40, 41, 42 | — |
| [Dell PowerEdge R760 Installation and Service Manual](<https://www.dell.com/support/manuals/en-ca/oth-r760/per760_ism_pub/general-memory-module-installation-guidelines?guid=guid-841ca5c9-cf8d-4c22-9ea0-761296b8c5d7&lang=en-us>) | 118, 119, 120, 121, 122, 123, 124, 125, 126 | 82, 83, 84, 85, 86, 87, 88, 89, 90 |
| [Accelerated PyTorch training on Mac](<https://developer.apple.com/metal/pytorch>) | 7, 8, 9, 70, 71, 72 | — |
| [ROG STRIX Z590-A GAMING WIFI II User Manual (E18501)](<https://dlcdnets.asus.com/pub/ASUS/mb/LGA1200/ROG_STRIX_Z590-A_GAMING_WIFI_II/E18501_ROG_STRIX_Z590-A_GAMING_WIFI_II_UM_WEB.pdf>) | 128, 130, 131, 132, 133, 134, 135 | 91, 92, 93, 94, 95 |
| [CUDA Installation Guide for Microsoft Windows](<https://docs.nvidia.com/cuda/cuda-installation-guide-microsoft-windows>) | 10, 11, 12, 25, 26, 27 | 7, 8, 9, 16, 17, 18 |
| [OpenVINO System Requirements](<https://docs.openvino.ai/2026/about-openvino/release-notes-openvino/system-requirements.html>) | 16, 17, 18, 19, 20, 21 | — |
| [Configurations for Intel NPU with OpenVINO](<https://docs.openvino.ai/2026/get-started/install-openvino/configurations/configurations-intel-npu.html>) | 16, 17, 18, 19, 20, 21 | — |
| [Samsung 870 QVO 제조사 공식 규격](<https://download.semiconductor.samsung.com/resources/brochure/SATA_SSD_870_EVO_QVO_Brochure.pdf>) | — | 181, 182, 831, 832 |
| [Samsung 860 Evo 제조사 공식 규격](<https://download.semiconductor.samsung.com/resources/data-sheet/Samsung_SSD_860_EVO_Data_Sheet_Rev1.pdf>) | — | 239, 240, 836 |
| [Samsung 870 Evo 제조사 공식 규격](<https://download.semiconductor.samsung.com/resources/data-sheet/Samsung_SSD_870_EVO_Data_Sheet_Rev1.1_230509_10129505074839.pdf>) | — | 183, 184, 831, 832, 836, 838 |
| [Get Ready for Battlefield 6 - Launch Times, Secure Boot and PC Specs](<https://www.ea.com/games/battlefield/battlefield-6/news/get-ready-for-battlefield-6>) | — | 111, 112, 113, 114, 115, 116 |
| [Thermaltake Ceres 350 MX 제조사 공식 규격](<https://file.thermaltake.com/file/qig/Ceres_350_MX_Manual.pdf>) | — | 177, 178, 571 |
| [Thermaltake Smart 제조사 공식 규격](<https://file.thermaltake.com/file/qig/SMART_500W600W700W_Manual.pdf>) | — | 746 |
| [Thermaltake The Tower 250 제조사 공식 규격](<https://file.thermaltake.com/file/qig/The%20Tower%20250_Manual.pdf>) | — | 235, 236, 530, 568 |
| [Thermaltake The Tower 600 제조사 공식 규격](<https://file.thermaltake.com/file/qig/TheTower600_Manual.pdf>) | — | 169, 170, 522 |
| [Fractal Design Meshify 3 공식 소비전력 자료](<https://www.fractal-design.com/app/uploads/2025/01/Meshify-3_Product_Sheet_EN.pdf>) | — | 301, 302 |
| [Fractal Design Ion Gold 제조사 공식 규격](<https://www.fractal-design.com/news/fractal-releases-ion-gold-psu/>) | — | 739 |
| [Framework Laptop 16 지원 저장장치](<https://frame.work/products/laptop16-diy-amd-ai300/faq?faqable_id=209&faqable_type=section>) | 46, 47, 48, 106, 107, 108, 127, 129 | 25, 26, 27, 70, 71, 72 |
| [Best CPU Coolers We've Tested (2025): Thermals, Noise Levels, & Value · 26 Coolers Tested](<https://gamersnexus.net/coolers/best-cpu-coolers-weve-tested-2025-thermals-noise-levels-value-26-coolers-tested>) | — | 161, 162, 167, 168 |
| [NVIDIA is Selling Lies · RTX 5070 Founders Edition Review & Benchmarks](<https://gamersnexus.net/gpus/nvidia-selling-lies-rtx-5070-founders-edition-review-benchmarks>) | — | 122, 123, 124, 125, 126 |
| [B650EM DS3H WIFI6E CPU·메모리 지원](<https://www.gigabyte.com/motherboard/b650em-ds3h-wifi6e/support>) | 85, 86, 87, 88, 89, 90 | 49, 50, 51, 52, 53, 54 |
| [G.Skill Ares 8 GB 제조사 공식 규격 외 40건](<https://www.gskill.com/faq/1502180912/DRAM-Memory>) | — | 781, 782, 783, 785, 786, 787, 788, 789, 790, 791, 792, 794, 795, 796, 806, 809, 813, 814, 816, 817, 818, 819, 821, 822, 823, 824, 825, 826, 828 |
| [Corsair XMS3 4 GB 제조사 공식 규격 외 6건](<https://help.corsair.com/hc/en-us/articles/34381966388881-RAM-Memory-Module-Dimensions>) | — | 779, 793, 798, 800, 801, 805, 807, 808 |
| [Transformers Quantization Overview](<https://huggingface.co/docs/transformers/en/quantization/overview>) | 1, 2, 3, 4, 5, 6 | 1, 2, 3, 4, 5, 6 |
| [HYTE Gundam Wing Y70 Touch Infinite 제조사 공식 규격](<https://hyte.com/en-GB/store/gundam-wing-y70tti/cs-hyte-y70tti-gwing>) | — | 569 |
| [HYTE Y40 제조사 공식 규격](<https://hyte.com/store/y40/cs-hyte-y40-bw>) | — | 533 |
| [HYTE Y70 제조사 공식 규격](<https://hyte.com/store/y70/cs-hyte-y70-b>) | — | 533, 566 |
| [HYTE Y70 Touch Infinite 제조사 공식 규격](<https://hyte.com/store/y70/cs-hyte-y70tti-ww>) | — | 566, 569 |
| [Iceberg Thermal IceFLOE T95 제조사 공식 규격](<https://www.iceberg-thermal.com/product/consumer/cooler/icefloe-t95/>) | — | 720 |
| [ID-COOLING FX360 PRO 제조사 공식 규격](<https://www.idcooling.com/product/detail?id=497>) | — | 732 |
| [Intel Core Ultra 5 225F 공식 소비전력 자료 외 6건](<https://www.intel.com/content/www/us/en/products/docs/processors/core-ultra/core-ultra-desktop-processors-series-2-brief.html>) | — | 247, 248, 273, 274, 277, 278, 341, 342, 395, 396, 413, 414, 443, 444 |
| [Intel Core i3-12100F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/132223/intel-core-i312100f-processor-12m-cache-up-to-4-30-ghz/specifications.html>) | — | 221, 222 |
| [Intel Core i3-12100 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134584/intel-core-i312100-processor-12m-cache-up-to-4-30-ghz/specifications.html>) | — | 469, 470 |
| [Intel Core i5-12400 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134586/intel-core-i512400-processor-18m-cache-up-to-4-40-ghz/specifications.html>) | — | 389, 390 |
| [Intel Core i5-12400F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134587/intel-core-i512400f-processor-18m-cache-up-to-4-40-ghz/specifications.html>) | — | 333, 334 |
| [Intel Core i5-12600K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134589/intel-core-i512600k-processor-20m-cache-up-to-4-90-ghz/specifications.html>) | — | 365, 366 |
| [Intel Core i7-12700 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134591/intel-core-i712700-processor-25m-cache-up-to-4-90-ghz/specifications.html>) | — | 275, 276 |
| [Intel Core i7-12700K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134594/intel-core-i712700k-processor-25m-cache-up-to-5-00-ghz/specifications.html>) | — | 407, 408 |
| [Intel Core i7-12700KF 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134595/intel-core-i712700kf-processor-25m-cache-up-to-5-00-ghz/specifications.html>) | — | 207, 208 |
| [Intel Core i9-12900 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134597/intel-core-i912900-processor-30m-cache-up-to-5-10-ghz/specifications.html>) | — | 293, 294 |
| [Intel Core i9-12900F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134598/intel-core-i912900f-processor-30m-cache-up-to-5-10-ghz/specifications.html>) | — | 377, 378 |
| [Intel Core i9-12900K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/134599/intel-core-i912900k-processor-30m-cache-up-to-5-20-ghz/specifications.html>) | — | 297, 298 |
| [Intel Core i9-12900KS 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/225916/intel-core-i912900ks-processor-30m-cache-up-to-5-50-ghz/specifications.html>) | — | 355, 356 |
| [Arc A380 공식 전력 사양](<https://www.intel.com/content/www/us/en/products/sku/227959/intel-arc-a380-graphics/specifications.html>) | — | 853, 882, 883 |
| [Intel Core i7-13700KF 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230489/intel-core-i713700kf-processor-30m-cache-up-to-5-40-ghz/specifications.html>) | — | 461, 462 |
| [Intel Core i7-13700F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230491/intel-core-i713700f-processor-30m-cache-up-to-5-20-ghz/specifications.html>) | — | 367, 368 |
| [Intel Core i5-13400 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230495/intel-core-i513400-processor-20m-cache-up-to-4-60-ghz/specifications.html>) | — | 195, 196 |
| [Intel Core i9-13900K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230496/intel-core-i913900k-processor-36m-cache-up-to-5-80-ghz/specifications.html>) | — | 291, 292 |
| [Intel Core i9-13900KF 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230497/intel-core-i913900kf-processor-36m-cache-up-to-5-80-ghz/specifications.html>) | — | 351, 352 |
| [Intel Core i9-13900 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230499/intel-core-i913900-processor-36m-cache-up-to-5-60-ghz/specifications.html>) | — | 359, 360 |
| [Intel Core i7-13700K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230500/intel-core-i713700k-processor-30m-cache-up-to-5-40-ghz/specifications.html>) | — | 453, 454 |
| [Intel Core i5-13400F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230501/intel-core-i513400f-processor-20m-cache-up-to-4-60-ghz/specifications.html>) | — | 171, 172 |
| [Intel Core i9-13900F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230502/intel-core-i913900f-processor-36m-cache-up-to-5-60-ghz/specifications.html>) | — | 391, 392 |
| [Intel Core i3-13100 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230575/intel-core-i313100-processor-12m-cache-up-to-4-50-ghz/specifications.html>) | — | 231, 232 |
| [Intel Core i3-13100F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230576/intel-core-i313100f-processor-12m-cache-up-to-4-50-ghz/specifications.html>) | — | 477, 478 |
| [Intel Core i5-13500 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/230580/intel-core-i513500-processor-24m-cache-up-to-4-80-ghz/specifications.html>) | — | 441, 442 |
| [Intel Core i9-13900KS 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/232167/intel-core-i913900ks-processor-36m-cache-up-to-6-00-ghz/specifications.html>) | — | 397, 398 |
| [Intel Core i3-14100 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236774/intel-core-i3-processor-14100-12m-cache-up-to-4-70-ghz/specifications.html>) | — | 331, 332 |
| [Intel Core i7-14700 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236781/intel-core-i7-processor-14700-33m-cache-up-to-5-40-ghz/specifications.html>) | — | 385, 386 |
| [Intel Core i7-14700K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236783/intel-core-i7-processor-14700k-33m-cache-up-to-5-60-ghz/specifications.html>) | — | 225, 226 |
| [Intel Core i3-14100F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236786/intel-core-i3-processor-14100f-12m-cache-up-to-4-70-ghz/specifications.html>) | — | 203, 204 |
| [Intel Core i9-14900KF 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236787/intel-core-i9-processor-14900kf-36m-cache-up-to-6-00-ghz/specifications.html>) | — | 445, 446 |
| [Intel Core i7-14700KF 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236789/intel-core-i7-processor-14700kf-33m-cache-up-to-5-60-ghz/specifications.html>) | — | 415, 416 |
| [Intel Core i9-14900 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236793/intel-core-i9-processor-14900-36m-cache-up-to-5-80-ghz/specifications.html>) | — | 399, 400 |
| [Intel Core i5-14600K 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236799/intel-core-i5-processor-14600k-24m-cache-up-to-5-30-ghz/specifications.html>) | — | 425, 426 |
| [Intel Core i9-14900F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236853/intel-core-i9-processor-14900f-36m-cache-up-to-5-80-ghz/specifications.html>) | — | 243, 244 |
| [Intel Core i7-14700F 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/236854/intel-core-i7-processor-14700f-33m-cache-up-to-5-40-ghz/specifications.html>) | — | 309, 310 |
| [Intel Core i9-14900KS 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/237504/intel-core-i9-processor-14900ks-36m-cache-up-to-6-20-ghz/specifications.html>) | — | 363, 364 |
| [Intel Arc B580 제품 사양](<https://www.intel.com/content/www/us/en/products/sku/241598/intel-arc-b580-graphics/specifications.html>) | 112, 113, 114, 115, 116, 117 | 76, 77, 78, 79, 80, 81 |
| [Intel Core i5-12500 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/96144/intel-core-i512500-processor-18m-cache-up-to-4-60-ghz/specifications.html>) | — | 403, 404 |
| [Intel Core i5-12600 공식 소비전력 자료](<https://www.intel.com/content/www/us/en/products/sku/96149/intel-core-i512600-processor-18m-cache-up-to-4-80-ghz/specifications.html>) | — | 299, 300 |
| [Intel Core i3-4340 제조사 공식 규격 외 92건](<https://www.intel.com/content/www/us/en/support/articles/000005505/processors.html>) | — | 171, 172, 195, 196, 203, 204, 207, 208, 221, 222, 225, 226, 231, 232, 243, 244, 247, 248, 273, 274, 275, 276, 277, 278, 291, 292, 293, 294, 297, 298, 299, 300, 309, 310, 331, 332, 333, 334, 341, 342, 351, 352, 355, 356, 359, 360, 363, 364, 365, 366, 367, 368, 377, 378, 385, 386, 389, 390, 391, 392, 395, 396, 397, 398, 399, 400, 403, 404, 407, 408, 413, 414, 415, 416, 425, 426, 441, 442, 443, 444, 445, 446, 453, 454, 461, 462, 469, 470, 477, 478, 585, 586, 587, 588, 589, 590, 591, 592, 593, 594, 595, 596, 597, 598, 599, 600, 601, 602, 603, 605, 606, 608, 609, 610, 611, 612, 613, 614, 616, 617, 618, 619, 620, 621, 622, 623, 624, 625, 626, 627, 628, 629, 630, 631, 632, 633, 635, 637, 638, 639, 640, 641, 642, 643, 644, 645, 646 |
| [Intel 제품 호환성 정보](<https://www.intel.com/content/www/us/en/support/articles/000025102/processors/intel-core-processors.html>) | 58, 59, 60 | 34, 35, 36 |
| [Arc A750 공식 전력 사양 외 1건](<https://www.intel.com/content/www/us/en/support/articles/000092523/graphics.html>) | — | 853, 882 |
| [Kingston FURY Beast 8 GB 제조사 공식 규격](<https://www.kingston.com/datasheets/KF552C40BB-8.pdf>) | — | 784 |
| [Kingston FURY Beast RGB 32 GB 제조사 공식 규격](<https://www.kingston.com/datasheets/KF556C36BBEAK2-32.pdf>) | — | 820 |
| [Kingston FURY Beast KF560C36BBE2K2-32 – Memory Module Specifications](<https://www.kingston.com/datasheets/KF560C36BBE2K2-32.pdf>) | — | 157, 158 |
| [Kingston FURY Beast RGB 32 GB 제조사 공식 규격](<https://www.kingston.com/datasheets/KF560C36BBEA-32.pdf>) | — | 820 |
| [Kingston FURY Beast RGB 16 GB 제조사 공식 규격](<https://www.kingston.com/datasheets/KF560C40BBAK2-16.pdf>) | — | 829 |
| [Kingston FURY Beast RGB 32 GB 제조사 공식 규격](<https://www.kingston.com/datasheets/KF560C40BBAK2-32.pdf>) | — | 829 |
| [Kingston KHX1600C9D3LK2/8GX 8 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KHX1600C9D3LK2_8GX.pdf>) | — | 303, 304 |
| [Kingston KVR1333D3E9S/4G 4 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR1333D3E9S_4G.pdf>) | — | 381, 382 |
| [Kingston KVR1333D3N9K2/8G 8 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR1333D3N9K2_8G.pdf>) | — | 435, 436 |
| [Kingston KVR1333D3N9/4G 4 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR1333D3N9_4G.pdf>) | — | 451, 452 |
| [Kingston KVR1333D3S8N9HK3/6G 6 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR1333D3S8N9HK3_6G.pdf>) | — | 269, 270 |
| [Kingston KVR13N9S6/2 2 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR13N9S6_2.pdf>) | — | 249, 250 |
| [Kingston KVR13N9S8HK2/8 8 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR13N9S8HK2_8.pdf>) | — | 471, 472 |
| [Kingston KVR13S9S8/4 4 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR13S9S8_4.pdf>) | — | 311, 312 |
| [Kingston KVR16E11K4/32 32 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16E11K4_32.pdf>) | — | 459, 460 |
| [Kingston KVR16E11/8 8 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16E11_8.pdf>) | — | 295, 296 |
| [Kingston KVR16N11H/4 4 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16N11H_4.pdf>) | — | 199, 200 |
| [Kingston KVR16N11H/8 8 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16N11H_8.pdf>) | — | 179, 180 |
| [Kingston KVR16N11S6/2 2 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16N11S6_2.pdf>) | — | 419, 420 |
| [Kingston KVR16R11D4K4/64 64 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16R11D4K4_64.pdf>) | — | 473, 474 |
| [Kingston KVR16R11D4/16HA 16 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16R11D4_16HA.pdf>) | — | 281, 282 |
| [Kingston KVR16S11K2/16 16 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR16S11K2_16.pdf>) | — | 421, 422 |
| [Kingston KVR21R15D4/16 16 GB 제조사 공식 규격 외 1건](<https://www.kingston.com/datasheets/KVR21R15D4_16.pdf>) | — | 323, 324 |
| [Kingston NV2 제조사 공식 규격](<https://www.kingston.com/datasheets/SNV2S_us.pdf>) | — | 833, 834, 835, 837 |
| [Kingston NV3 제조사 공식 규격](<https://www.kingston.com/datasheets/SNV3S_en.pdf>) | — | 834, 835 |
| [DDR4 vs DDR5 DRAM: The Differences in Performance, Compatibility, and Platform Support](<https://www.kingston.com/en/blog/pc-performance/ddr-memory-generation-differences>) | 124, 125, 126 | 88, 89, 90 |
| [Kingston 메모리 파인더](<https://www.kingston.com/en/memory>) | 55, 56, 57, 100, 101, 102 | 31, 32, 33, 64, 65, 66 |
| [Kingston FURY Beast 8 GB 제조사 공식 규격](<https://www.kingston.com/en/memory/gaming/kingston-fury-beast-ddr4-memory>) | — | 784 |
| [Kingston PC Scanner 호환 업그레이드](<https://www.kingston.com/en/solutions/pc-performance/pc-scanner>) | 100, 101, 102, 103, 104, 105 | 64, 65, 66, 67, 68, 69 |
| [MSI 노트북에서 M.2 PCIe SSD로 업그레이드하고 RAID 설정하는 방법](<https://kr.msi.com/support/technical_details/nb_pcie_ssd_raid>) | 46, 47, 48, 106, 107, 108 | 25, 26, 27, 70, 71, 72 |
| [DirectML 개요](<https://learn.microsoft.com/ko-kr/windows/ai/directml/dml>) | 22, 23, 24 | 13, 14, 15 |
| [WSL의 GPU 가속 ML 학습](<https://learn.microsoft.com/ko-kr/windows/wsl/tutorials/gpu-compute>) | 10, 11, 12, 22, 23, 24, 25, 26, 27 | 7, 8, 9, 13, 14, 15, 16, 17, 18 |
| [Phanteks XT View 제조사 공식 규격](<https://legacy.phanteks.com/XT-View.html>) | — | 537 |
| [LG 노트북 2026년 메모리·SSD 업그레이드 지원 용량](<https://www.lge.co.kr/support/solutions-20154988332870>) | 43, 44, 45, 49, 50, 51 | 22, 23, 24, 28, 29, 30 |
| [Flash Memory Guide](<https://media.kingston.com/pdfs/MKF_283.2_Flash_Memory_Guide_EN.pdf>) | 127, 128, 129, 135 | — |
| [Montech AIR 100 ARGB 제조사 공식 규격](<https://www.montechpc.com/air-100-argb>) | — | 525 |
| [Montech AIR 903 BASE 제조사 공식 규격](<https://www.montechpc.com/air-903-base>) | — | 525, 529 |
| [Montech APX 제조사 공식 규격](<https://www.montechpc.com/apx-750w>) | — | 746 |
| [Montech Heritage 제조사 공식 규격](<https://www.montechpc.com/heritage>) | — | 562 |
| [Montech HS02 제조사 공식 규격](<https://www.montechpc.com/hs02>) | — | 546 |
| [Montech HS02 Pro 제조사 공식 규격](<https://www.montechpc.com/hs02-pro>) | — | 546 |
| [Montech KING 95 제조사 공식 규격](<https://www.montechpc.com/king-95>) | — | 552, 556 |
| [Montech KING 95 PRO 제조사 공식 규격](<https://www.montechpc.com/king-95-pro>) | — | 552, 556 |
| [Montech SKY TWO 제조사 공식 규격](<https://www.montechpc.com/sky-two>) | — | 553 |
| [Montech SKY TWO GX 제조사 공식 규격](<https://www.montechpc.com/sky-two-gx>) | — | 553 |
| [Montech X5M 제조사 공식 규격](<https://www.montechpc.com/x5m>) | — | 562 |
| [GeForce RTX 4080 SUPER 16G VENTUS 3X OC – Specification](<https://www.msi.com/Graphics-Card/GeForce-RTX-4080-SUPER-16G-VENTUS-3X-OC/Specification>) | — | 153, 154 |
| [MSI 메인보드 호환 메모리 확인 방법](<https://www.msi.com/support/technical_details/mb_memory_installation>) | 67, 68, 69, 79, 80, 81, 82, 83, 84 | 37, 38, 39, 43, 44, 45, 46, 47, 48 |
| [Assassin's Creed Shadows: PC Specs Revealed, Pre-Orders Open](<https://news.ubisoft.com/en-us/article/5dWbPvxtnNdQQVI3cb2m3p/assassins-creed-shadows-pc-specs-revealed-preorders-open>) | — | 121, 122 |
| [AMD Ryzen 7 9800X3D · Noctua CPU compatibility](<https://www.noctua.at/en/compatibility/by-components/cpus/amd-ryzen-7-9800x3d>) | — | 133, 134, 135, 136, 137, 138, 139, 168 |
| [Superior quiet cooling: ASUS RTX 5080 Noctua Edition performance analysis](<https://www.noctua.at/en/expertise/tech/asus-rtx-5080-noctua-edition-performance-analysis>) | — | 163, 165, 166 |
| [Noctua NH-C14S 제조사 공식 규격](<https://www.noctua.at/en/products/nh-c14s/specifications>) | — | 713 |
| [Noctua NH-D12L CHROMAX.BLACK 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-d12l-chromax-black/specifications>) | — | 223, 224 |
| [Noctua NH-D12L 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-d12l/specifications>) | — | 251, 252 |
| [Noctua NH-D15 chromax.black 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-d15-chromax-black/specifications>) | — | 255, 256, 724 |
| [NH-D15 G2 — Features](<https://www.noctua.at/en/products/nh-d15-g2/features>) | 142, 143, 144 | 102, 103, 104 |
| [NH-D15 G2 – Specifications](<https://www.noctua.at/en/products/nh-d15-g2/specifications>) | — | 140, 158, 161, 162 |
| [Noctua NH-D15 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-d15/specifications>) | — | 313, 314, 724 |
| [Noctua NH-D15S 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-d15s/specifications>) | — | 345, 346, 715 |
| [Noctua NH-D9L chromax.black 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-d9l-chromax-black/specifications>) | — | 325, 326, 718 |
| [Noctua NH-D9L 제조사 공식 규격](<https://www.noctua.at/en/products/nh-d9l/specifications>) | — | 718 |
| [Noctua NH-L12S 제조사 공식 규격](<https://www.noctua.at/en/products/nh-l12s/specifications>) | — | 717 |
| [Noctua NH-L12Sx77 제조사 공식 규격](<https://www.noctua.at/en/products/nh-l12sx77/specifications>) | — | 712 |
| [Noctua NH-L9a-AM4 chromax.black 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-l9a-am4-chromax-black/specifications>) | — | 305, 306, 728 |
| [Noctua NH-L9a-AM4 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-l9a-am4/specifications>) | — | 465, 466, 712, 713, 715, 717, 720, 729 |
| [Noctua NH-L9A-AM5 CHROMAX.BLACK 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-l9a-am5-chromax-black/specifications>) | — | 475, 476, 711, 728 |
| [Noctua NH-L9i-17xx chromax.black 제조사 공식 규격](<https://www.noctua.at/en/products/nh-l9i-17xx-chromax-black/specifications>) | — | 703, 706, 725 |
| [Noctua NH-L9i-17xx 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-l9i-17xx/specifications>) | — | 257, 258, 703, 706 |
| [Noctua NH-L9i chromax.black 제조사 공식 규격](<https://www.noctua.at/en/products/nh-l9i-chromax-black/specifications>) | — | 709, 725 |
| [Noctua NH-L9i 제조사 공식 규격](<https://www.noctua.at/en/products/nh-l9i/specifications>) | — | 709 |
| [Noctua NH-L9x65 chromax.black 제조사 공식 규격](<https://www.noctua.at/en/products/nh-l9x65-chromax-black/specifications>) | — | 711 |
| [Noctua NH-U12A chromax.black 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u12a-chromax-black/specifications>) | — | 401, 402, 722, 730 |
| [Noctua NH-U12A 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u12a/specifications>) | — | 315, 316, 722, 730 |
| [Noctua NH-U12S chromax.black 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u12s-chromax-black/specifications>) | — | 383, 384 |
| [Noctua NH-U12S redux 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u12s-redux/specifications>) | — | 261, 262, 705, 727 |
| [Noctua NH-U12S 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u12s/specifications>) | — | 265, 266, 705, 727 |
| [Noctua NH-U14S 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u14s/specifications>) | — | 219, 220, 729 |
| [Noctua NH-U9S chromax.black 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u9s-chromax-black/specifications>) | — | 193, 194 |
| [Noctua NH-U9S 제조사 공식 규격 외 1건](<https://www.noctua.at/en/products/nh-u9s/specifications>) | — | 319, 320 |
| [FAQ · In which orientation should Noctua coolers be installed?](<https://www.noctua.at/en/support/faqs/in-which-orientation-should-noctua-coolers-be-installed>) | — | 139, 140 |
| [Which offset mounting bars do I need for my cooler?](<https://www.noctua.at/en/support/faqs/which-offset-mounting-bars-do-i-need-for-my-cooler>) | 136, 137, 138, 139, 140, 141, 142, 143, 144 | 96, 97, 98, 99, 100, 101, 102, 103, 104 |
| [Quadro K600 공식 전력 사양](<https://www.nvidia.com/content/PDF/data-sheet/nv-ds-quadro-k600-us.pdf>) | — | 839 |
| [Quadro 5000 공식 전력 사양](<https://www.nvidia.com/content/quadro_oem/datasheets/NV_DS_QUADRO_5000_Jul10_HR_final.pdf>) | — | 839 |
| [GeForce GTX 950 공식 전력 사양 외 4건](<https://www.nvidia.com/en-us/geforce/900-series/>) | — | 848, 851, 859, 863 |
| [GeForce RTX 5090 시스템 준비 사양](<https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5090>) | 109, 110, 111 | 73, 74, 75 |
| [GeForce GTX 1660 공식 전력 사양 외 32건](<https://www.nvidia.com/en-us/geforce/graphics-cards/compare/>) | — | 841, 843, 844, 845, 846, 848, 849, 850, 852, 854, 855, 856, 857, 860, 861, 862, 863, 864, 865, 866, 867, 868, 869, 870, 872, 873, 876, 877, 879, 884, 885, 887, 888 |
| [GeForce GTX 660 공식 전력 사양](<https://www.nvidia.com/en-us/geforce/graphics-cards/geforce-gtx-660/specifications/>) | — | 846 |
| [GeForce GTX 680 공식 전력 사양](<https://www.nvidia.com/en-us/geforce/graphics-cards/geforce-gtx-680/specifications/>) | — | 856 |
| [GeForce GTX 760 공식 전력 사양](<https://www.nvidia.com/en-us/geforce/graphics-cards/geforce-gtx-760/specifications/>) | — | 879 |
| [GeForce GTX Titan Black 공식 전력 사양](<https://www.nvidia.com/en-us/geforce/graphics-cards/geforce-gtx-titan-black/specifications/>) | — | 874, 880 |
| [GeForce GT 1030 공식 전력 사양 외 1건](<https://www.nvidia.com/en-us/geforce/graphics-cards/gt-1030/specifications/>) | — | 842, 847 |
| [RTX 4500 Ada Generation 공식 전력 사양](<https://www.nvidia.com/en-us/products/workstations/rtx-4500/>) | — | 855 |
| [Titan Xp 공식 전력 사양](<https://www.nvidia.com/sv-se/titan/titan-xp/>) | — | 840 |
| [Marvel's Spider-Man 2 for PC](<https://www.playstation.com/en-us/games/marvels-spider-man-2/marvels-spider-man-2-pc/>) | — | 117, 118, 119, 120, 121 |
| [PNY CS1030 제조사 공식 규격](<https://www.pny.com/file%20library/company/support/product%20brochures/solid%20state%20drives/pny-ssd-cs1030-sell-sheet.pdf>) | — | 833 |
| [Get Started Locally](<https://pytorch.org/get-started/locally>) | 7, 8, 9, 13, 14, 15, 28, 29, 30 | 10, 11, 12, 19, 20, 21 |
| [ROCm 호환성 매트릭스](<https://rocm.docs.amd.com/en/latest/compatibility/compatibility-matrix.html>) | 13, 14, 15, 28, 29, 30 | 10, 11, 12, 19, 20, 21 |
| [Asus ROG CROSSHAIR X870E APEX 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-crosshair/rog-crosshair-x870e-apex/spec/>) | — | 686, 696, 700 |
| [Asus ROG CROSSHAIR X870E EXTREME 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-crosshair/rog-crosshair-x870e-extreme/spec/>) | — | 674, 700 |
| [Asus ROG CROSSHAIR X870E HERO 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-crosshair/rog-crosshair-x870e-hero/spec/>) | — | 674, 696 |
| [Asus ROG MAXIMUS Z790 DARK HERO 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-maximus/rog-maximus-z790-dark-hero/spec/>) | — | 694 |
| [Asus ROG MAXIMUS Z790 EXTREME 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-maximus/rog-maximus-z790-extreme-model/spec/>) | — | 694 |
| [Asus ROG STRIX B850-A GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-b850-a-gaming-wifi/spec/>) | — | 649 |
| [Asus ROG STRIX B850-E GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-b850-e-gaming-wifi/spec/>) | — | 649, 671 |
| [Asus ROG STRIX B850-I GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-b850-i-gaming-wifi/spec/>) | — | 669 |
| [Asus ROG STRIX X870-A GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-x870-a-gaming-wifi/spec/>) | — | 685 |
| [Asus ROG STRIX X870-I GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-x870-i-gaming-wifi/spec/>) | — | 669 |
| [Asus ROG STRIX X870E-E GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-x870e-e-gaming-wifi/spec/>) | — | 671 |
| [Asus ROG STRIX Z790-E GAMING WIFI II 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-z790-e-gaming-wifi-ii/spec/>) | — | 657 |
| [Asus ROG STRIX Z790-E GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-z790-e-gaming-wifi-model/spec/>) | — | 657 |
| [Asus ROG STRIX Z790-F GAMING WIFI II 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-z790-f-gaming-wifi-ii/spec/>) | — | 688 |
| [Asus ROG STRIX Z790-F GAMING WIFI 제조사 공식 규격](<https://rog.asus.com/motherboards/rog-strix/rog-strix-z790-f-gaming-wifi-model/spec/>) | — | 688 |
| [Samsung 870 Evo 공식 소비전력 자료](<https://www.samsung.com/us/memory-storage/sata-ssd/870-evo-sata-2-5-ssd-250gb-sku-mz-77e250b-am/>) | — | 183, 184 |
| [Samsung Spinpoint M8 제조사 공식 규격](<https://www.seagate.com/files/www-content/support-content/internal-products/spinpoint-m-series/en-us/100698122e.pdf>) | — | 838 |
| [Samsung 860 Evo 공식 소비전력 자료](<https://semiconductor.samsung.com/resources/data-sheet/Samsung_SSD_860_EVO_Data_Sheet_Rev1.pdf>) | — | 239, 240 |
| [Samsung 870 QVO 공식 소비전력 자료](<https://semiconductor.samsung.com/resources/data-sheet/Samsung_SSD_870_QVO_Data_Sheet_Rev1.1.pdf>) | — | 181, 182 |
| [Sparkle ELF 제조사 공식 규격](<https://www.sparkle.com.tw/files/20240202124124576.pdf>) | — | 491 |
| [MSI A520M-A PRO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/A520M-A-PRO.pdf>) | — | 665 |
| [MSI A520M PRO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/A520M-PRO.pdf>) | — | 665 |
| [MSI B350M BAZOOKA 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B350M-BAZOOKA.pdf>) | — | 686 |
| [MSI B450-A PRO MAX 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B450-A-PRO-MAX.pdf>) | — | 648, 667 |
| [MSI B450M PRO-VDH MAX 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B450M-PRO-VDH-MAX.pdf>) | — | 667 |
| [MSI B550 GAMING GEN3 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B550-GAMING-GEN3.pdf>) | — | 698 |
| [MSI B760 GAMING PLUS WIFI DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B760-GAMING-PLUS-WIFI-DDR4.pdf>) | — | 679, 682 |
| [MSI B760 GAMING PLUS WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B760-GAMING-PLUS-WIFI.pdf>) | — | 679, 682 |
| [MSI B850 GAMING PLUS WIFI PZ 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B850-GAMING-PLUS-WIFI-PZ.pdf>) | — | 666 |
| [MSI B850 GAMING PLUS WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/B850-GAMING-PLUS-WIFI.pdf>) | — | 666 |
| [MSI MAG A520M VECTOR WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-A520M-VECTOR-WIFI.pdf>) | — | 676 |
| [MSI MAG B550 TOMAHAWK MAX WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B550-TOMAHAWK-MAX-WIFI.pdf>) | — | 663 |
| [MSI MAG B550 TOMAHAWK 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B550-TOMAHAWK.pdf>) | — | 663 |
| [MSI MAG B560M MORTAR WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B560M-MORTAR-WIFI.pdf>) | — | 672 |
| [MSI MAG B650 TOMAHAWK WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B650-TOMAHAWK-WIFI.pdf>) | — | 656, 659, 676, 684 |
| [MSI MAG B650M MORTAR WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B650M-MORTAR-WIFI.pdf>) | — | 672 |
| [MSI MAG B760 TOMAHAWK WIFI DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B760-TOMAHAWK-WIFI-DDR4.pdf>) | — | 653, 697 |
| [MSI MAG B760 TOMAHAWK WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B760-TOMAHAWK-WIFI.pdf>) | — | 653, 697 |
| [MSI MAG B860 TOMAHAWK WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-B860-TOMAHAWK-WIFI.pdf>) | — | 659 |
| [MSI MAG X670E TOMAHAWK WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-X670E-TOMAHAWK-WIFI.pdf>) | — | 684 |
| [MSI MAG Z790 TOMAHAWK MAX WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-Z790-TOMAHAWK-MAX-WIFI.pdf>) | — | 680 |
| [MSI MAG Z790 TOMAHAWK WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-Z790-TOMAHAWK-WIFI.pdf>) | — | 680 |
| [MSI MAG Z890 TOMAHAWK WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MAG-Z890-TOMAHAWK-WIFI.pdf>) | — | 656 |
| [MSI MEG Z390 ACE 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MEG-Z390-ACE.pdf>) | — | 681, 689 |
| [MSI MEG Z490 ACE 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MEG-Z490-ACE.pdf>) | — | 689 |
| [MSI MEG Z890 ACE 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MEG-Z890-ACE.pdf>) | — | 681 |
| [MSI MPG B550 GAMING CARBON WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-B550-GAMING-CARBON-WIFI.pdf>) | — | 673 |
| [MSI MPG B650I EDGE WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-B650I-EDGE-WIFI.pdf>) | — | 701 |
| [MSI MPG B850 EDGE TI WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-B850-EDGE-TI-WIFI.pdf>) | — | 678, 683 |
| [MSI MPG B850I EDGE TI WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-B850I-EDGE-TI-WIFI.pdf>) | — | 678 |
| [MSI MPG Z390 GAMING PLUS 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z390-GAMING-PLUS.pdf>) | — | 692 |
| [MSI MPG Z390 GAMING PRO CARBON 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z390-GAMING-PRO-CARBON.pdf>) | — | 692 |
| [MSI MPG Z490 GAMING EDGE WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z490-GAMING-EDGE-WIFI.pdf>) | — | 654, 693 |
| [MSI MPG Z490 GAMING PLUS 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z490-GAMING-PLUS.pdf>) | — | 654, 693 |
| [MSI MPG Z590 GAMING CARBON WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z590-GAMING-CARBON-WIFI.pdf>) | — | 673, 691 |
| [MSI MPG Z590 GAMING PLUS 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z590-GAMING-PLUS.pdf>) | — | 691 |
| [MSI MPG Z690 EDGE WIFI DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z690-EDGE-WIFI-DDR4.pdf>) | — | 670 |
| [MSI MPG Z790 EDGE WIFI DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z790-EDGE-WIFI-DDR4.pdf>) | — | 670 |
| [MSI MPG Z790I EDGE WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z790I-EDGE-WIFI.pdf>) | — | 701 |
| [MSI MPG Z890I EDGE TI WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/MPG-Z890I-EDGE-TI-WIFI.pdf>) | — | 683 |
| [MSI PRO A620M-B 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-A620M-B.pdf>) | — | 661, 699 |
| [MSI PRO A620M-E 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-A620M-E.pdf>) | — | 661, 699 |
| [MSI PRO B550M-P GEN3 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B550M-P-GEN3.pdf>) | — | 698 |
| [MSI PRO B650-P WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B650-P-WIFI.pdf>) | — | 668 |
| [MSI PRO B650-S WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B650-S-WIFI.pdf>) | — | 668 |
| [MSI PRO B650M-A WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B650M-A-WIFI.pdf>) | — | 664 |
| [MSI PRO B650M-B 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B650M-B.pdf>) | — | 702 |
| [MSI PRO B650M-P 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B650M-P.pdf>) | — | 702 |
| [MSI PRO B760-P II 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B760-P-II.pdf>) | — | 675 |
| [MSI PRO B760-P WIFI DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B760-P-WIFI-DDR4.pdf>) | — | 660 |
| [MSI PRO B760-P WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B760-P-WIFI.pdf>) | — | 660, 675 |
| [MSI PRO B760M-A WIFI DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B760M-A-WIFI-DDR4.pdf>) | — | 677 |
| [MSI PRO B760M-P DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B760M-P-DDR4.pdf>) | — | 677 |
| [MSI PRO B850-P WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B850-P-WIFI.pdf>) | — | 651 |
| [MSI PRO B860-P WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B860-P-WIFI.pdf>) | — | 662 |
| [MSI PRO B860-P 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B860-P.pdf>) | — | 662 |
| [MSI PRO B860M-A WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-B860M-A-WIFI.pdf>) | — | 664 |
| [MSI PRO H610M-E 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-H610M-E.pdf>) | — | 655 |
| [MSI PRO H610M-G DDR4 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-H610M-G-DDR4.pdf>) | — | 650 |
| [MSI PRO H610M-G 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-H610M-G.pdf>) | — | 650, 655 |
| [MSI PRO X870E-P WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-X870E-P-WIFI.pdf>) | — | 651 |
| [MSI PRO Z790-A MAX WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/PRO-Z790-A-MAX-WIFI.pdf>) | — | 648 |
| [MSI X470 GAMING PLUS MAX 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/X470-GAMING-PLUS-MAX.pdf>) | — | 695 |
| [MSI X470 GAMING PRO CARBON 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/X470-GAMING-PRO-CARBON.pdf>) | — | 687, 695 |
| [MSI X870 GAMING PLUS WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/X870-GAMING-PLUS-WIFI.pdf>) | — | 685 |
| [MSI Z270-A PRO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/Z270-A-PRO.pdf>) | — | 658 |
| [MSI Z270 SLI PLUS 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/Z270-SLI-PLUS.pdf>) | — | 658 |
| [MSI Z370 GAMING PRO CARBON 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/Z370-GAMING-PRO-CARBON.pdf>) | — | 687 |
| [MSI Z590-A PRO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/Z590-A-PRO.pdf>) | — | 690 |
| [MSI Z590 PRO WIFI 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/mb/global/Z590-PRO-WIFI.pdf>) | — | 690 |
| [MSI MAG A1250GL PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A1250GL-PCIE5.pdf>) | — | 753, 764, 771, 773 |
| [MSI MAG A550BN 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A550BN.pdf>) | — | 767 |
| [MSI MAG A650BE 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A650BE.pdf>) | — | 742, 760 |
| [MSI MAG A650BN 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A650BN.pdf>) | — | 778 |
| [MSI MAG A650GL 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A650GL.pdf>) | — | 752, 767, 778 |
| [MSI MAG A750BE 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A750BE.pdf>) | — | 742, 752, 760 |
| [MSI MAG A750BN PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A750BN-PCIE5.pdf>) | — | 764 |
| [MSI MAG A750GL PCIE5 II 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A750GL-PCIE5-II.pdf>) | — | 735, 740, 759 |
| [MSI MAG A750GL PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A750GL-PCIE5.pdf>) | — | 735, 740 |
| [MSI MAG A850GL PCIE5 II 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A850GL-PCIE5-II.pdf>) | — | 759 |
| [MSI MAG A850GN PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MAG-A850GN-PCIE5.pdf>) | — | 753, 771 |
| [MSI MEG Ai1300P PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MEG-Ai1300P-PCIE5.pdf>) | — | 773 |
| [MSI MPG A1000G 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MPG-A1000G.pdf>) | — | 772 |
| [MSI MPG A1250GS PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MPG-A1250GS-PCIE5.pdf>) | — | 748, 765 |
| [MSI MPG A850G PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MPG-A850G-PCIE5.pdf>) | — | 756 |
| [MSI MPG A850GS PCIE5 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/power-supply/global/MPG-A850GS-PCIE5.pdf>) | — | 748, 756, 765, 772 |
| [MSI GT 1030 2GHD4 LP OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GT-1030-2GHD4-LP-OC.pdf>) | — | 455, 456 |
| [MSI D4 LP OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GT-1030-4GD4-LP-OC.pdf>) | — | 417, 418 |
| [MSI GTX 1050 Ti 4GT OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1050-Ti-4GT-OC.pdf>) | — | 449, 450, 483 |
| [MSI GAMING X 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1050-Ti-GAMING-X-4G.pdf>) | — | 511 |
| [MSI GT OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1060-3GT-OC.pdf>) | — | 439, 440 |
| [MSI GeForce GTX 1060 6G OCV1 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1060-6G-OCV1.pdf>) | — | 307, 308, 507 |
| [MSI ARMOR OCV1 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1060-ARMOR-6G-OCV1.pdf>) | — | 447, 448, 484 |
| [MSI AERO ITX OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1070-AERO-ITX-8G-OC.pdf>) | — | 347, 348 |
| [MSI GAMING 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1070-Ti-GAMING-8G.pdf>) | — | 321, 322, 511 |
| [MSI GTX 1070 TI TITANIUM 8G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1070-Ti-Titanium-8G.pdf>) | — | 317, 318, 483 |
| [MSI DUKE OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1080-DUKE-8G-OC.pdf>) | — | 492 |
| [MSI DUKE OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1080-Ti-DUKE-11G-OC.pdf>) | — | 353, 354 |
| [MSI GAMING X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1080-Ti-GAMING-X-11G.pdf>) | — | 173, 174 |
| [MSI D6 VENTUS XS OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1650-D6-VENTUS-XS-OC.pdf>) | — | 431, 432, 489, 501 |
| [MSI GeForce GTX 1650 SUPER 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1650-SUPER-VENTUS-XS-OC.pdf>) | — | 187, 188, 500, 507 |
| [MSI VENTUS XS OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-GTX-1660-Ti-VENTUS-XS-6G-OC.pdf>) | — | 253, 254 |
| [MSI GAMING Z 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2060-GAMING-Z-6G.pdf>) | — | 498 |
| [MSI GeForce RTX 2060 VENTUS GP OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2060-VENTUS-GP-OC.pdf>) | — | 411, 412 |
| [MSI GeForce RTX 2070 SUPER VENTUS GP OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2070-SUPER-VENTUS-GP-OC.pdf>) | — | 175, 176, 500 |
| [MSI MSI RTX 2070 Ventus 8G Video Card 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2070-VENTUS-8G.pdf>) | — | 375, 376, 505 |
| [MSI DUKE 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2080-DUKE-8G-OC.pdf>) | — | 259, 260, 492 |
| [MSI SEA HAWK X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2080-SEA-HAWK-X.pdf>) | — | 197, 198 |
| [MSI VENTUS XS OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2080-SUPER-VENTUS-XS-OC.pdf>) | — | 489, 501 |
| [MSI GeForce RTX 2080 TI VENTUS 11G OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2080-Ti-VENTUS-11G-OC.pdf>) | — | 213, 214 |
| [MSI VENTUS 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-2080-VENTUS-8G.pdf>) | — | 283, 284 |
| [MSI VENTUS 2X XS OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3050-VENTUS-2X-XS-8G-OC.pdf>) | — | 437, 438, 488 |
| [MSI VENTUS 2X OCV1 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3060-Ti-VENTUS-2X-8G-OCV1-LHR.pdf>) | — | 393, 394, 484, 520 |
| [MSI VENTUS 3X 8GD6X OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3060-Ti-VENTUS-3X-8GD6X-OC.pdf>) | — | 369, 370, 479, 480 |
| [MSI RTX 3070 GAMING X TRIO 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-GAMING-X-TRIO.pdf>) | — | 433, 434, 517 |
| [MSI GAMING Z TRIO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-GAMING-Z-TRIO-8G-LHR.pdf>) | — | 498 |
| [MSI SUPRIM X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-Ti-SUPRIM-X-8G.pdf>) | — | 209, 210 |
| [MSI VENTUS 2X OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-VENTUS-2X-8G-OC-LHR.pdf>) | — | 201, 202 |
| [MSI GeForce RTX 3070 Ventus 3X 8G OC LHR 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-VENTUS-3X-8G-OC-LHR.pdf>) | — | 504, 506 |
| [MSI GeForce RTX 3070 VENTUS 3X OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-VENTUS-3X-OC.pdf>) | — | 504, 506 |
| [MSI GeForce RTX 3070 VENTUS 3X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3070-VENTUS-3X.pdf>) | — | 189, 190 |
| [MSI GeForce RTX 3080 GAMING X TRIO 10G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-GAMING-X-TRIO-10G.pdf>) | — | 229, 230, 517 |
| [MSI GAMING Z TRIO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-GAMING-Z-TRIO-10G-LHR.pdf>) | — | 482 |
| [MSI GAMING Z TRIO 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-GAMING-Z-TRIO-12G-LHR.pdf>) | — | 205, 206 |
| [MSI SUPRIM X 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-SUPRIM-X-10G-LHR.pdf>) | — | 485 |
| [MSI GeForce RTX 3080 RTX 3080 SUPRIM X 10G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-SUPRIM-X-10G.pdf>) | — | 327, 328, 485, 502 |
| [MSI GeForce RTX 3080 VENTUS 3X 10G OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-VENTUS-3X-10G-OC.pdf>) | — | 502 |
| [MSI VENTUS 3X PLUS OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3080-VENTUS-3X-PLUS-12G-OC-LHR.pdf>) | — | 457, 458, 499 |
| [MSI GeForce RTX 3090 TI GAMING X TRIO 24G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3090-Ti-GAMING-X-TRIO-24G.pdf>) | — | 373, 374, 519 |
| [MSI GeForce RTX 3090 VENTUS 3X 24G OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-3090-VENTUS-3X-24G-OC.pdf>) | — | 343, 344, 496, 519 |
| [MSI VENTUS 2X BLACK OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4060-Ti-VENTUS-2X-BLACK-16G-OC.pdf>) | — | 490, 503 |
| [MSI VENTUS 2X BLACK OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4060-Ti-VENTUS-2X-BLACK-8G-OC.pdf>) | — | 215, 216 |
| [MSI VENTUS 3X OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4060-Ti-VENTUS-3X-8G-OC.pdf>) | — | 480 |
| [MSI GAMING X SLIM 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4070-Ti-GAMING-X-SLIM-12G.pdf>) | — | 495 |
| [MSI VENTUS 2X OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4070-Ti-SUPER-16G-VENTUS-2X-WHITE-OC.pdf>) | — | 488, 503 |
| [MSI VENTUS 2X OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4070-Ti-VENTUS-2X-12G-OC.pdf>) | — | 490 |
| [MSI VENTUS 3X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4080-16GB-VENTUS-3X.pdf>) | — | 429, 430, 515 |
| [MSI EXPERT 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4080-SUPER-16G-EXPERT.pdf>) | — | 379, 380, 491, 505 |
| [MSI VENTUS 3X OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4080-SUPER-16G-VENTUS-3X-OC.pdf>) | — | 233, 234, 515 |
| [MSI RTX 4090 GAMING SLIM 24G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4090-GAMING-SLIM-24G.pdf>) | — | 387, 388, 494, 495 |
| [MSI GAMING TRIO 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4090-GAMING-TRIO-24G.pdf>) | — | 335, 336, 516 |
| [MSI GAMING X SLIM 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4090-GAMING-X-SLIM-24G.pdf>) | — | 217, 218 |
| [MSI RTX 4090 VENTUS 3X 24G OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-4090-VENTUS-3X-24G-OC.pdf>) | — | 467, 468, 494, 496 |
| [MSI GAMING OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5060-8G-GAMING-OC.pdf>) | — | 463, 464 |
| [MSI VENTUS 2X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5060-8G-VENTUS-2X.pdf>) | — | 409, 410 |
| [MSI VENTUS 3X OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5060-8G-VENTUS-3X-OC.pdf>) | — | 479 |
| [MSI VENTUS 2X PLUS 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5060-Ti-16G-VENTUS-2X-PLUS.pdf>) | — | 227, 228 |
| [MSI GAMING OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5060-Ti-8G-GAMING-OC.pdf>) | — | 493 |
| [MSI VENTUS 2X PLUS 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5060-Ti-8G-VENTUS-2X-PLUS.pdf>) | — | 499 |
| [MSI SHADOW 3X OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5070-12G-SHADOW-3X-OC.pdf>) | — | 279, 280 |
| [MSI SHADOW 3X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5070-Ti-16G-SHADOW-3X.pdf>) | — | 191, 192, 481, 512 |
| [MSI VANGUARD SOC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5070-Ti-16G-VANGUARD-SOC.pdf>) | — | 508, 510 |
| [MSI INSPIRE 3X OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5080-16G-INSPIRE-3X-OC.pdf>) | — | 185, 186 |
| [MSI SHADOW 3X OC 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5080-16G-SHADOW-3X-OC.pdf>) | — | 481, 512 |
| [MSI SUPRIM SOC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5080-16G-SUPRIM-SOC.pdf>) | — | 337, 338, 508, 510 |
| [MSI GAMING TRIO OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5090-32G-GAMING-TRIO-OC.pdf>) | — | 285, 286, 493, 516 |
| [MSI VANGUARD SOC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/GeForce-RTX-5090-32G-VANGUARD-SOC.pdf>) | — | 241, 242 |
| [MSI Radeon RX 480 4G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-480-4G.pdf>) | — | 427, 428 |
| [MSI MECH OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-5700-XT-MECH-OC.pdf>) | — | 361, 362 |
| [MSI Radeon RX 6600 MECH 2X 8G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6600-MECH-2X-8G.pdf>) | — | 289, 290, 514 |
| [MSI GAMING X 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6600-XT-GAMING-X-8G.pdf>) | — | 486 |
| [MSI RX 6600 XT MECH 2X 8G OC 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6600-XT-MECH-2X-8G-OC.pdf>) | — | 237, 238 |
| [MSI Radeon RX 6600 XT MECH 2X 8G OCV1 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6600-XT-MECH-2X-8G-OCV1.pdf>) | — | 357, 358, 514, 520 |
| [MSI MECH 2X 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6700-XT-MECH-2X-12G.pdf>) | — | 405, 406, 497 |
| [MSI MECH 2X V1 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6750-XT-MECH-2X-12G-V1.pdf>) | — | 423, 424, 497 |
| [MSI Radeon RX 6800 XT Gaming X Trio 16G 제조사 공식 규격 외 1건](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6800-XT-GAMING-X-TRIO-16G.pdf>) | — | 245, 246, 487, 513 |
| [MSI Radeon RX 6900 XT GAMING Z TRIO 16G 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6900-XT-GAMING-Z-TRIO-16G.pdf>) | — | 482, 487, 513 |
| [MSI GAMING X TRIO 제조사 공식 규격](<https://storage-asset.msi.com/datasheet/vga/global/Radeon-RX-6950-XT-GAMING-X-TRIO-16G.pdf>) | — | 486 |
| [GeForce GTX 950 75W 공식 전력 사양](<https://storage-asset.msi.com/datasheet/vga/jp/GTX-950-2GD5-OCV2.pdf>) | — | 859 |
| [GeForce GT 720 공식 전력 사양](<https://storage-asset.msi.com/datasheet/vga/us/N720-1GD3HLP.pdf>) | — | 858 |
| [Radeon R7 370 공식 전력 사양](<https://storage-asset.msi.com/datasheet/vga/us/R7-370-2GD5T-OC.pdf>) | — | 871, 881 |
| [Radeon R9 390 공식 전력 사양](<https://storage-asset.msi.com/datasheet/vga/us/R9-390-GAMING-8G.pdf>) | — | 878, 886 |
| [Radeon R7 265 공식 전력 사양 외 2건](<https://subscriptions.amd.com/newsletters/channelnews/pdf_guides/51884i_update_to_the_qrg_october2014.pdf>) | — | 871, 878, 881, 886 |
| [MacBook Pro 외장 디스플레이 지원](<https://support.apple.com/en-us/101571>) | 91, 92, 93, 94, 95, 96 | 55, 56, 57, 58, 59, 60 |
| [Mac Studio 외장 디스플레이 지원](<https://support.apple.com/en-us/101910>) | 73, 74, 75, 97, 98, 99 | 40, 41, 42, 61, 62, 63 |
| [MacBook Air 외장 디스플레이 지원](<https://support.apple.com/en-us/122212>) | 91, 92, 93, 94, 95, 96 | 55, 56, 57, 58, 59, 60 |
| [macOS 27 Golden Gate 호환 Mac 모델](<https://support.apple.com/en-us/127255>) | 70, 71, 72 | — |
| [Mac mini에 디스플레이 연결하기](<https://support.apple.com/guide/mac-mini/connect-displays-apd22d9b4f8e/mac>) | 73, 74, 75, 97, 98, 99 | 40, 41, 42, 61, 62, 63 |
| [North PSU Compatibility](<https://support.fractal-design.com/support/solutions/articles/4000189451-north-psu-compatibility>) | — | 145, 149, 150, 159, 160 |
| [North Radiator Compatibility](<https://support.fractal-design.com/support/solutions/articles/4000189453-north-radiator-compatibility>) | — | 151, 152, 156 |
| [HP PC - 메모리 업그레이드(RAM)(Windows)](<https://support.hp.com/kr-ko/document/ish_4480553-4645500-16>) | 31, 32, 33, 34, 35, 36, 37, 38, 39 | — |
| [최대 지원되는 RAM 용량에 대한 정보 찾기](<https://support.lenovo.com/kr/ko/solutions/ht504725>) | 37, 38, 39 | — |
| [Surface 장치에 대한 자체 수리 정보](<https://support.microsoft.com/ko-kr/surface/self-repair-information-for-your-surface-device>) | 52, 53, 54, 76, 77, 78 | — |
| [NZXT H9 Flow RGB (2025) 제조사 공식 규격 외 1건](<https://support.nzxt.com/hc/en-us/articles/37159688790171-H9-Flow-2025-Specs>) | — | 561, 576 |
| [NZXT H6 Flow 제조사 공식 규격 외 1건](<https://support.nzxt.com/hc/en-us/articles/40183529624347-H6-Flow-2023-Specs>) | — | 551, 555 |
| [NZXT H5 Flow (2024) 제조사 공식 규격 외 1건](<https://support.nzxt.com/hc/en-us/articles/40225168535451-H5-Flow-2024-Specs>) | — | 545 |
| [NZXT H7 Flow (2024) 제조사 공식 규격](<https://support.nzxt.com/hc/en-us/articles/40379376386203-H7-Flow-2024-Specs>) | — | 523, 570 |
| [Thermaltake Ceres 300 TG ARGB 제조사 공식 규격](<https://thermaltake.com/products/ceres-300-tg-argb-mid-tower-chassis>) | — | 339, 340, 542, 571 |
| [Thermaltake Ceres 350 MX 공식 소비전력 자료](<https://thermaltake.com/products/ceres-350-mx-snow-mid-tower-chassis>) | — | 177, 178 |
| [Thermaltake S200 TG ARGB 제조사 공식 규격](<https://thermaltake.com/products/s200-tg-argb-mid-tower-chassis>) | — | 542 |
| [Thermaltake The Tower 200 제조사 공식 규격](<https://thermaltake.com/products/the-tower-200-mini-chassis>) | — | 211, 212, 522, 526, 530, 568 |
| [Thermaltake The Tower 200 공식 소비전력 자료](<https://thermaltake.com/products/the-tower-200-turquoise-mini-chassis>) | — | 211, 212 |
| [Thermaltake The Tower 250 공식 소비전력 자료](<https://thermaltake.com/products/the-tower-250-snow-mini-tower-chassis>) | — | 235, 236 |
| [Thermaltake The Tower 300 제조사 공식 규격 외 1건](<https://thermaltake.com/products/the-tower-300-micro-tower-chassis>) | — | 371, 372, 526 |
| [Thermaltake The Tower 600 공식 소비전력 자료](<https://thermaltake.com/products/the-tower-600-light-year-green-mid-tower-chassis>) | — | 169, 170 |
| [Thermaltake View 380 XL TG ARGB 제조사 공식 규격](<https://thermaltake.com/products/view-380-xl-tg-argb-mid-tower-chassis>) | — | 537 |
| [Thermaltake Ceres 300 TG ARGB 공식 소비전력 자료](<https://thermaltakeusa.com/products/ceres-300-tg-argb-matcha-green-mid-tower-chassis-ca-1y2-00mewn-00>) | — | 339, 340 |
| [MSI 메인보드 CPU 호환성 확인 방법](<https://us.msi.com/support/technical_details/mb_cpu_upgrade_installation>) | 58, 59, 60, 79, 80, 81, 82, 83, 84 | 34, 35, 36, 43, 44, 45, 46, 47, 48 |
| [GeForce GTX Titan 공식 전력 사양](<https://www.zotac.com/br/product/graphics_card/gtx-titan>) | — | 840, 874, 880 |
| [GeForce GTX 275 공식 전력 사양](<https://www.zotac.com/old_zotac/fileadmin/Redakteure/Products/Pdf/ZT-275E3KG-FCP_GTX-275-AMP_v1.pdf>) | — | 867 |
| [GeForce GTX 570 공식 전력 사양](<https://www.zotac.com/old_zotac/fileadmin/Redakteure/Products/Pdf/master_zt-50202-10p_gtx-570-amp_v1.1.pdf>) | — | 861 |
| [GeForce GT 520 공식 전력 사양](<https://www.zotac.com/us/product/graphics_card/gt-520>) | — | 858 |
| [GeForce GTS 250 공식 전력 사양](<https://www.zotac.com/us/product/graphics_card/gts-250-0?l=ko>) | — | 883 |
| [GeForce GTX 1050 공식 전력 사양](<https://www.zotac.com/us/product/graphics_card/zotac-geforce-gtx-1050-oc>) | — | 869 |

</details>

<details>
<summary>가구 상담 카드 27장의 원문 URL 19개</summary>

번호는 카드 ID의 숫자 부분이다. 초기 4문항, 대조 64문항, 추가 66문항, E5 가구 163문항, 복습 125문항, 혼합 161문항의 정답·대조 ID를 카드에 연결했다. 조건부 근거나 후보에만 등장한 카드는 이 표에서 학습 정답·대조로 세지 않았다. 같은 URL의 여러 카드 중 하나라도 해당하면 실험명을 적었다.

| 원문 | 카드 번호 | 학습 파일에 등장한 실험 |
|---|---|---|
| [LH주택평면계획기준 연구, 본문 186쪽](<https://www.codil.or.kr/filebank/original/RK/OTKCRK150014/OTKCRK150014.pdf#page=215>) | 2, 14, 24 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [LH주택평면계획기준 연구, 본문 188쪽](<https://www.codil.or.kr/filebank/original/RK/OTKCRK150014/OTKCRK150014.pdf#page=217>) | 2, 17 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [데스커 독립형 파티션과 데스크 부착형 스크린 선택 가이드](<https://www.desker.co.kr/a/guide/6-seat-consulting-space-partition-comparison>) | 4, 17, 21 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [데스커 안정대 포함 파티션](<https://www.desker.co.kr/product/detail/722>) | 4 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 책상조명·독서등](<https://www.ikea.com/kr/ko/cat/work-lamps-20502/>) | 5, 22 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 대형 가구 반입 안내](<https://www.ikea.com/kr/ko/customer-service/knowledge/articles/01101dc3-3458-40ef-g74c-c7g653ddd6f6.html>) | 25 | 추가 |
| [IKEA 코리아 PAX 최소 천장 높이](<https://www.ikea.com/kr/ko/customer-service/knowledge/articles/08196551-1gg9-47e4-g1b8-96b809f0f392.html>) | 26 | 추가 |
| [IKEA 코리아 침실 상담 안내 3단계](<https://www.ikea.com/kr/ko/customer-service/knowledge/articles/2047cf7e-ca04-42b3-b704-3cde1c481827.html>) | 1, 10, 19, 20 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 문·창 실측 안내](<https://www.ikea.com/kr/ko/customer-service/knowledge/articles/f8e6c8a8-02df-47a2-a88a-72f026a122c6.html>) | 6, 13, 19 | 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA와 함께 디자인하기](<https://www.ikea.com/kr/ko/customer-service/services/interior-design-service-home/ikea-pube36dd800/>) | 1, 12, 23 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 VIDGA 커튼 시스템 가이드](<https://www.ikea.com/kr/ko/files/pdf/2d/3c/2d3c42ef/vidga_buying_guide_jan2023.pdf#page=1>) | 3, 18 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 SMÅSTAD 로프트침대프레임 304.540.37](<https://www.ikea.com/kr/ko/p/smastad-loft-bed-frame-w-desk-and-storage-white-30454037/>) | 27 | 추가 |
| [IKEA 코리아 러그를 고르는 유용한 팁](<https://www.ikea.com/kr/ko/rooms/bedroom/how-to/-pub86354190/>) | 5 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 우리 집에 딱 맞는 서랍장 선택 안내](<https://www.ikea.com/kr/ko/rooms/bedroom/how-to/how-to-choose-the-best-chest-of-drawers-pubd668e560/>) | 6, 11, 14, 15 | 대조 · 추가 · E5 · 복습 · 혼합 |
| [IKEA 코리아 침실에 업무 공간을 구성하는 방법](<https://www.ikea.com/kr/ko/rooms/bedroom/how-to/how-to-set-up-a-desk-area-in-your-bedroom-pub4ceed4c0/>) | 3, 12, 16, 22 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [일룸 학생방 공간 분리 사례](<https://www.iloom.com/magazine/product_13>) | 7, 16 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [일룸 모드 파티션 수납형책상 활용 사례](<https://www.iloom.com/product/detail.do?productCd=HSGD122P>) | 7, 21 | 초기 · 대조 · 추가 · E5 · 복습 · 혼합 |
| [LH 공동주택 주력평면 BIM 라이브러리 활용 안내](<https://www.lh.or.kr/boardDownload.es?bid=0027&list_no=729956&seq=1#page=1>) | 8, 24 | E5 |
| [Urban Concepts Self-adhesive Curtain Track](<https://urbanconcepts.se/en/products/selfadhesive-curtain-track>) | 9 | 추가 · E5 |

</details>

<details>
<summary>12월 3일 확보한 PC·가구 공식 원문 45개와 실험별 사용 범위</summary>

각 실험의 학습 파일에서 정답 또는 대조 문단으로 지정한 원문을 표시했다. 별도로 사용한 검색 후보 전체는 표에 표시한 학습 근거보다 많을 수 있다.

| 문서 ID | 발행처와 원문 | 학습 파일에 등장한 실험 |
|---|---|---|
| PC-021 | [Linux Kernel · CPU Performance Scaling](<https://docs.kernel.org/6.12/admin-guide/pm/cpufreq.html>) | PC 26 |
| PC-022 | [Linux Kernel · amd-pstate CPU Performance Scaling Driver](<https://docs.kernel.org/6.12/admin-guide/pm/amd-pstate.html>) | PC 26 |
| PC-023 | [Linux Kernel · intel_pstate CPU Performance Scaling Driver](<https://docs.kernel.org/6.12/admin-guide/pm/intel_pstate.html>) | PC 26 |
| PC-024 | [MLCommons · MLPerf Client Benchmark: Implementation and Run Rules](<https://github.com/mlcommons/mlperf_client/blob/main/rules/MLPerf_Client_Rules.md>) | 검증·시험 분할 |
| PC-025 | [Phoronix Media · Phoronix Test Suite Documentation](<https://github.com/phoronix-test-suite/phoronix-test-suite/blob/master/documentation/phoronix-test-suite.md>) | PC 26 |
| PC-026 | [Intel / GameTechDev · PresentMon Capture Application](<https://github.com/GameTechDev/PresentMon/blob/main/README-CaptureApplication.md>) | 검증·시험 분할 |
| pc-epa-energystar-computers9 | [미국 환경보호청(EPA) · ENERGY STAR Program Requirements for Computers Version 9.0](<https://www.energystar.gov/products/computers_specification_version_9_0>) | PC 26 |
| pc-khronos-vulkan-versions | [Khronos Group · Vulkan Versions & Porting Guide](<https://docs.vulkan.org/guide/latest/versions.html>) | 검증·시험 분할 |
| intl-cn-light-fatigue-2022 | [다롄공업대 연구진 / International Journal of Environmental Research and Public Health · A Study of the Effects of Different Indoor Lighting Environments on Computer Work Fatigue](<https://www.mdpi.com/1660-4601/19/11/6866>) | 공식 123 |
| intl-uk-ad-7 | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document 7: Materials and workmanship](<https://www.gov.uk/government/publications/material-and-workmanship-approved-document-7>) | 공식 123 |
| intl-uk-ad-e | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document E: Resistance to the passage of sound](<https://www.gov.uk/government/publications/resistance-to-sound-approved-document-e>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-ad-f1 | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document F, Volume 1: Dwellings](<https://www.gov.uk/government/publications/ventilation-approved-document-f>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-ad-f1-2026 | [영국 Ministry of Housing, Communities and Local Government · Approved Document F, Volume 1: Dwellings (2026 edition)](<https://www.gov.uk/government/publications/approved-document-f-2026>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-ad-f2 | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document F, Volume 2: Buildings other than dwellings](<https://www.gov.uk/government/publications/ventilation-approved-document-f>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-ad-k | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document K: Protection from falling, collision and impact](<https://www.gov.uk/government/publications/protection-from-falling-collision-and-impact-approved-document-k>) | 공식 123 |
| intl-uk-ad-m1 | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document M, Volume 1: Dwellings](<https://www.gov.uk/government/publications/access-to-and-use-of-buildings-approved-document-m>) | 공식 123 |
| intl-uk-ad-m2 | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document M, Volume 2: Buildings other than dwellings](<https://www.gov.uk/government/publications/access-to-and-use-of-buildings-approved-document-m>) | 공식 123 |
| intl-uk-ad-o | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document O: Overheating](<https://www.gov.uk/government/publications/overheating-approved-document-o>) | 공식 123 |
| intl-uk-ad-p | [영국 주택·지역사회·지방정부부(MHCLG) · Approved Document P: Electrical safety – Dwellings](<https://www.gov.uk/government/publications/electrical-safety-approved-document-p>) | 공식 123 |
| intl-uk-bb93 | [영국 교육부(DfE) · Building Bulletin 93: Acoustic design of schools – performance standards](<https://www.gov.uk/government/publications/bb93-acoustic-design-of-schools-performance-standards>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-hse-hsg264 | [영국 산업안전보건청(HSE) · Asbestos: The survey guide (HSG264)](<https://www.hse.gov.uk/PuBns/books/hsg264.htm>) | 공식 123 |
| intl-uk-hse-hsg57 | [영국 산업안전보건청(HSE) · Seating at work (HSG57)](<https://www.hse.gov.uk/PuBns/books/hsg57.htm>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-hse-indg36 | [영국 산업안전보건청(HSE) · Working with display screen equipment (DSE), INDG36(rev4)](<https://www.hse.gov.uk/pubns/indg36.htm>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-uk-hse-l108 | [영국 산업안전보건청(HSE) · Controlling noise at work (L108)](<https://www.hse.gov.uk/pubns/books/l108.htm>) | 공식 123 |
| intl-uk-hse-l24 | [영국 산업안전보건청(HSE) · Workplace health, safety and welfare (L24)](<https://www.hse.gov.uk/pubns/books/l24.htm>) | 공식 123 |
| intl-us-ada-2010 | [미국 법무부(DOJ) · 2010 ADA Standards for Accessible Design](<https://www.ada.gov/law-and-regs/design-standards/2010-stds/>) | 공식 123 |
| intl-us-cpsc-anchor | [미국 소비자제품안전위원회(CPSC) · Get On Top of It Before They Do! (Pub. 250)](<https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/AnchorItgov>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| intl-us-gsa-cbs-2026 | [미국 연방총무청(GSA) Public Buildings Service · 2026 PBS Core Building Standards with Memorandum](<https://www.gsa.gov/real-estate/core-building-standards-for-the-public-buildings-service>) | 공식 123 |
| kr-access-facilities | [보건복지부 · 장애인등편의법 시행규칙 별표 1 — 편의시설의 구조·재질 등에 관한 세부기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260702&lsiSeq=285263>) | 공식 123 |
| kr-accessible-home | [국토교통부 · 장애인·고령자 등 주거약자 지원에 관한 법률 시행령 별표 2 — 주거약자용 주택의 편의시설 설치기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20251001&lsiSeq=277975>) | 공식 123 |
| kr-accessible-home-safety | [국토교통부 · 장애인·고령자 등 주거약자 지원에 관한 법률 시행령 별표 1 — 주거약자용 주택의 안전기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20251001&lsiSeq=277975>) | 공식 123 |
| kr-apartment-noise | [국토교통부·환경부(공포 당시) · 공동주택 층간소음의 범위와 기준에 관한 규칙 별표 — 층간소음의 기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20230102&lsiSeq=247421>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-fire-corridors-finish | [국토교통부 · 건축물의 피난·방화구조 등의 기준에 관한 규칙](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20261006&lsiSeq=291033>) | 공식 123 |
| kr-furniture-safety | [국가기술표준원 · 안전기준준수대상생활용품의 안전기준 부속서 5 — 가구](<https://www.law.go.kr/admRulLsInfoP.do?admRulId=63445&efYd=0>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-housing-electric | [국토교통부 · 주택건설기준 등에 관한 규정 — 제40조 전기시설](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260908&lsiSeq=289501>) | 공식 123 |
| kr-iaq-maintenance | [기후에너지환경부 · 실내공기질 관리법 시행규칙 별표 2 — 실내공기질 유지기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260622&lsiSeq=287429>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-iaq-new-homes | [기후에너지환경부 · 실내공기질 관리법 시행규칙 별표 4의2 — 신축 공동주택의 실내공기질 권고기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260622&lsiSeq=287429>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-kec | [기후에너지환경부 · 한국전기설비규정(KEC) — 2026년 일부개정 전문](<https://www.mcee.go.kr/home/web/board/read.do?boardId=1832950&boardMasterId=39&menuId=10524>) | 공식 123 |
| kr-led-label | [기후에너지환경부 · 고효율에너지기자재 보급 촉진에 관한 규정 별표 5 — LED 조명 성능표시방법](<https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq=2100000272598&chrClsCd=010201>) | 공식 123 |
| kr-material-emissions | [기후에너지환경부 · 실내공기질 관리법 시행규칙 별표 5 — 건축자재의 오염물질 방출 기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260622&lsiSeq=287429>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-mechanical-standard | [국토교통부 · 기계설비 기술기준 — 별표 3 환기설비 설계 및 시공](<https://law.go.kr/admRulSc.do?menuId=5&query=%EA%B8%B0%EA%B3%84%EC%84%A4%EB%B9%84%EA%B8%B0%EC%88%A0%EA%B8%B0%EC%A4%80&subMenuId=41&tabMenuId=183>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-vdt-guideline | [고용노동부 · 영상표시단말기(VDT) 취급근로자 작업관리지침](<https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq=2100000185801&chrClsCd=010201>) | 공식 123 |
| kr-ventilation-dwellings | [국토교통부 · 건축물의 설비기준 등에 관한 규칙 별표 1의5 — 신축공동주택등의 기계환기설비의 설치기준](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260824&lsiSeq=289011>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-ventilation-public | [국토교통부 · 건축물의 설비기준 등에 관한 규칙 별표 1의6 — 기계환기 대상과 시설별 필요 환기량](<https://www.law.go.kr/LSW/lsInfoR.do?chrClsCd=010202&efYd=20260824&lsiSeq=289011>) | 가구 61 · 복습 125 · 혼합 161 · 공식 123 |
| kr-workstation-safety | [고용노동부 · 산업안전보건기준에 관한 규칙 — 제8조와 제667조](<https://law.go.kr/LSW/lsLinkCommonInfo.do?chrClsCd=010202&lsJoLnkSeq=1024005655>) | 공식 123 |

</details>
