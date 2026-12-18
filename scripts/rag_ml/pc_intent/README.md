# PC 구매 상담 의도 학습

## VS Code 터미널에서 버전 선택

저장소 최상위 폴더에서 아래 명령을 실행한다. `--project .`은 VS Code의 백엔드 프로젝트 설정과 별개로 현재 폴더를 지정한다. 실행기는 기존 CUDA 가상환경을 사용한다.

| 목적 | 명령 |
|---|---|
| V1 데이터만 확인 | `uv run --project . train_pc.py v1 check` |
| V2 데이터만 확인 | `uv run --project . train_pc.py v2 check` |
| V2 새 학습 후 자동 검증 | `uv run --project . train_pc.py v2` |
| V2 체크포인트에서 재개 후 자동 검증 | `uv run --project . train_pc.py v2 resume` |
| V2 학습 완료 후 중단된 검증 다시 실행 | `uv run --project . train_pc.py v2 validation` |

버전을 생략하면 기존 V1을 사용한다. V1과 V2는 각각 `var/buildwise-pc/intent-v1/runs/pc-v1/`, `var/buildwise-pc/intent-v2/runs/pc-v2/`에 저장한다. 같은 이름의 실행 폴더가 있으면 새 학습을 시작하지 않는다. 추가 실험은 `--run`으로 새 이름을 지정하고 재개할 때도 같은 버전과 이름을 사용한다. `--run`은 결과 이름만 바꾼다.

학습 진행률과 남은 시간은 실제 학습 스텝과 처리한 토큰을 기준으로 표시한다. 학습이 끝나면 어댑터를 저장하고 같은 검증 질문으로 기본 모델과 학습 모델을 각각 평가한다. 검증 진행률은 과제별, 모델별로 표시한다. 채점에는 생성한 응답을 그대로 사용한다. `validation-metrics.json`을 저장하면 검증이 끝난다. 최종 시험은 명시적으로 `test`를 선택할 때만 평가한다.

V2는 V1 학습 데이터에 Plan 1,350건을 추가한다. 기존 Route 검증 125건과 새 Plan 검증 100건을 쓴다. V1의 Plan 검증 30건과 구성이 다르므로 두 점수의 차이를 모델 개선 폭으로 해석하지 않는다.

## Windows 데스크톱에서 V1 ZIP으로 처음 실행하기

가구 상담 실험에 사용한 **같은 사용자 계정의 국내 데스크톱**에서 기존 CUDA 환경과 Llama 3.1 8B Instruct 4비트 기본 가중치를 재사용한다. 기존 가구 어댑터는 로드하지 않는다. ZIP에는 학습·검증·시험 데이터와 실행 코드가 들어 있다. 모델 가중치와 Python 환경은 들어 있지 않다.

1. `intent-v1.zip`을 기존 BUILDWISE 저장소 최상위 폴더로 옮긴다. 이 폴더에서 PowerShell을 연다.
2. 처음 한 번만 다음 명령으로 압축을 푼다. 이미 같은 경로에 학습 데이터나 결과가 있으면 덮어쓰지 않는다.

```powershell
Expand-Archive -LiteralPath .\intent-v1.zip -DestinationPath .
```

3. 다음 명령으로 학습을 시작한다. 파일 검사와 토큰 검사는 자동 실행된다.

```powershell
$gpu = '.\var\buildwise-interior\llama-sft\.venv\Scripts\python.exe'
$pc = '.\var\buildwise-pc\intent-v1\run.py'
& $gpu -B -X utf8 -u $pc train
```

학습 전에는 CUDA BF16 지원과 `var/buildwise-interior/llama-sft/base/` 아래의 고정 리비전을 확인한다. 가구 실험 환경은 Python 3.12.13, PyTorch 2.7.1 CUDA 12.8과 기존 transformers, peft, bitsandbytes를 사용한다. 준비된 환경이 없다면 기존 데스크톱의 `requirements.lock`과 같은 리비전의 모델 폴더가 필요하다. 코드는 오프라인으로 실행하며 외부 API를 호출하지 않는다.

## V1 ZIP 결과 확인과 재개

결과 폴더는 `var/buildwise-pc/intent-v1/runs/pc-v1/`이다. 이번 PC 실험은 기본 가중치를 고정하고 q_proj, v_proj에 rank 8 LoRA를 1 epoch 적용한다. 학습률 0.00005, 배치 1이며 마지막 JSON 정답과 종료 토큰에만 손실을 계산한다. 전체 1,024토큰과 정답 256토큰 한도를 넘거나 정답 경계가 맞지 않으면 중단한다.

- `metrics.jsonl`에 단계별 손실과 GPU 메모리 사용량이 기록된다. 50번째 스텝과 이후 250스텝마다 `resume.pt`를 갱신한다.
- `complete.json`은 어댑터 저장 완료를 뜻한다. 이후 같은 155건으로 기본 모델과 학습 모델을 자동 비교한다. `validation-metrics.json`까지 생성되면 검증도 끝난 것이다.
- `train`은 기존 실행을 덮어쓰지 않는다. 중단 시 체크포인트가 있으면 `resume`을 사용한다. 첫 저장 전에 중단됐다면 `train --run pc-v1-retry`처럼 새 실행명을 사용한다. 이후 명령에도 동일한 `--run`을 넣는다.
- 검증 중 중단됐다면 `validation`을 쓴다. 모델과 지침을 결정한 뒤에만 `test`로 최종 164건을 비교한다. 최종 시험 결과를 보고 모델을 조정했다면 새 독립 시험이 필요하다.

아래 명령은 필요한 경우에만 개별 실행한다. 새 PowerShell에서는 앞의 `$gpu`, `$pc` 경로를 다시 설정한다.

```powershell
& $gpu -B -X utf8 $pc check
& $gpu -B -X utf8 -u $pc resume
& $gpu -B -X utf8 -u $pc validation
& $gpu -B -X utf8 -u $pc test
```

## V1 데이터 구성과 한계

| 작업 | 학습 | 검증 | 최종 시험 |
|---|---:|---:|---:|
| 실제 고객 질문의 의도 분류 `route` | 1,309 | 125 | 124 |
| PC 요구사항 추출 `plan` | 1,798 | 30 | 40 |
| 합계 | 3,107 | 155 | 164 |

- `route`는 한국지능정보사회진흥원 [AI Hub 소상공인 고객 주문 질의-응답 텍스트 102](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=102) 디지털가전의 한국어 고객 질문이다. 노트북·주변기기·수리 문의도 들어 있다. 판매자 답변은 학습하지 않는다. 추천, 비교, 가격, 호환 문의, 사양, 재고, 수리의 7개 의도로 원 라벨을 묶었다. 원 라벨, PC 키워드, 의도를 뒷받침하는 표현, 개인정보 필터로 자동 선별했다. 사람이 전수 검수하지 않았으며 실제 상담 유형별 빈도와는 다르다.
- `plan`은 별도로 작성한 가상 PC 구매 상황이다. 14개 의도와 함께 구매 범위·용도·예산·보유 부품·선호·제외·해상도·목표 FPS·추가 질문을 구조화한다. 학습 1,798건 중 1,176건이 후속 대화를 포함한다. 표현 틀과 조건을 조합한 변형들이므로 독립적인 고객 수로 해석하면 안 된다. 검증과 시험은 학습 생성기를 사용하지 않고 별도 작성했다. 실사용자 요구사항 추출 성능은 추가 검증이 필요하다.
- `turns`는 고객부터 번갈아 이어지며 마지막은 고객 발화다. 모델에는 지침과 이 발화들만 준다. `target`은 학습 정답, `group`은 사례 식별자, `locator`는 원본 대조용이다. AI Hub는 상담번호당 한 건만 사용한다. 검증 분할을 우선하고 숫자만 바꾼 질문과 문자 3개 단위 Dice 유사도 0.82 이상인 질문은 제거한다. 공식 Training에서만 학습하며 공식 Validation에서 의도별 교대로 검증과 시험을 분리한다.
- `what_if`는 확정 예산을 유지하면서 `trial_budget_krw` 또는 `trial_gpu_krw`에 가정만 넣는다. 모니터 주사율은 `hz`, 고객이 요구한 프레임은 `fps`다. `accept`는 추천 수락 의도이며 구매·결제를 실행하지 않는다. 상품명은 가상 질문의 언급으로 사용했으며 사양·가격의 정답으로 사용하지 않는다.
- `accuracy`는 의도 정확도, `macro_f1`은 정답에 등장한 의도별 F1의 평균, `exact_match`는 모든 키와 값이 일치한 비율이다. `valid`는 JSON 형식과 필드 제약을 통과한 비율이다. 형식 오류도 분모에 포함한다. `fields`는 해당 키가 정답이나 예측에 존재한 경우의 [일치 건수, 전체 건수]를 보여 준다.
- `query_match`는 정답 조건과 예측 조건으로 만든 기술 검색어가 일치한 건수, `skip_match`는 기술 검색이 필요 없는 경우 이를 보류한 건수다. 둘 다 [일치 건수, 전체 건수]로 기록한다. 검색어는 용도·대상·재사용 부품·해상도·목표 FPS로 만들며 가격·재고 조회와 예산 계산은 분리한다. 실제 문서 검색 성공률이나 상품 추천 정확도는 측정하지 않는다.
- 데이터, 예측, ZIP은 `var/`에만 보관한다. [AI Hub 이용정책](https://aihub.or.kr/intrcn/guid/usagepolicy.do)에 따라 한국지능정보사회진흥원 사업 결과임을 표시하고 승인된 학습 범위를 준수한다. 외부 Git 저장소, 공유 드라이브, 외부 모델 API에 업로드하지 않는다. 국외 반출에는 별도 합의가 필요하다.

## 맥에서 재현하기

저장소 루트에서 프로젝트 Python을 사용한다. 데이터 생성에는 기존 `var/buildwise-interior/supervised_qa/aihub_102_full_inventory.json`과 `source_files/aihub_102_all.tar`가 필요하다. `prepare.py`는 출력 폴더와 ZIP이 없는 새 작업 공간에서만 생성한다. 기존 결과의 무결성 검사는 `check`만 실행하면 된다.

```sh
.venv/bin/python -B scripts/rag_ml/pc_intent/prepare.py
.venv/bin/python -B scripts/rag_ml/pc_intent/run.py check
.venv/bin/python -B -m unittest discover -s scripts/rag_ml/pc_intent
.venv/bin/python -B scripts/rag_ml/pc_intent/prepare.py --bundle
```
