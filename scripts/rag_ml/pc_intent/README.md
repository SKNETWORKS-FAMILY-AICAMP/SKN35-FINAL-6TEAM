# PC 구매 상담 의도 학습

## PC 모델 평가 보고서

[V5 최종 시험 164건](../../../docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/test-report.md) · [V1과 V5 블라인드 비교 42건](../../../docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/v1-final.md)

공유할 Markdown 보고서는 `docs/김경민/파인튜닝데이터/상담평가/PC/<버전>/<실행명>/`에 저장한다. 맥북에서 결과를 읽을 때 모델이나 원본 데이터가 필요 없다.

| 보고서 | 작성 방법 |
|---|---|
| `test-report.md` | 최종 시험 결과와 해석을 검토해 작성한다. 학습 실행기는 지표와 예측만 로컬에 저장한다. |
| `v1-final.md` | `blind.py --compare`가 최종 모델 폴더에 한 번 저장한다. |
| `review-<실행시각>.md` | `compare_pc.py --local-only`가 상담·검색·견적 검수 결과를 저장한다. |
| `comparison-<실행시각>.md` | `compare_pc.py --allow-paid`가 세 상담 방식의 비교표를 저장한다. |

학습 데이터, 원본 예측, 호출·이벤트 로그, 가중치는 실행 PC의 `var/`에 보관한다. 새 보고서를 공유하기 전에는 원문·개인정보·비밀값이 섞이지 않았는지 확인하고 저장소 루트에서 CI 버전의 `gitleaks dir --config .gitleaks.toml --redact <보고서 상대 경로>`를 파일별로 실행한다.

## 로컬 시연과 V1 대비 최종 모델 평가

시연과 비교는 본체 학습·자동 검증이 끝나고 GPU가 비었을 때 실행한다. 아래 도구는 학습을 시작하거나 재개하지 않는다. 외부 생성 API를 차단하고 PC 전용 설정을 프로세스 안에서만 적용한다. 기존 서버가 실행 중이라면 현재 코드의 `identity` 요청을 지원하는지 확인한다.

### 맥북에서 입력과 코드 검수

저장소 루트에서 실행한다. [리허설 입력](rehearsal.cjs)은 [기존 실상품 평가](../../../docs/김경민/파인튜닝데이터/상담평가/PC_판매점_DB_추천과_견적.md)의 세 문장씩을 사용한다. Node와 기존 `frontend/node_modules`의 TypeScript로 실제 화면 함수를 호출한다. 신규 조립 인식, 예산 질문 및 답변, 용도, 해상도, 목표 프레임과 작업 규모를 검사한다. 이 단계에서 GPU와 상품 DB는 필요하지 않다.

```sh
PYTHONPATH=backend .venv/bin/python -B scripts/rag_ml/pc_intent/demo.py --check
PYTHONPATH=backend .venv/bin/python -B scripts/rag_ml/pc_intent/blind.py --audit
.venv/bin/python -B -m unittest discover -s scripts/rag_ml/pc_intent
```

### Windows에서 학습 종료 후 로컬 종합 검사

본체에서 `검증 완료`가 출력되고 GPU가 비면 저장소 루트에서 실행한다. 기존 CUDA 환경과 가중치, 백엔드 환경, Node와 프런트엔드 의존성, PC 검색 자료, 판매점 상품이 있는 로컬 MySQL과 루트 `.env`의 [DB 설정](../../../docs/database/README.md#빠른-사용)이 필요하다.

```powershell
uv run --project backend --frozen python -B -X utf8 compare_pc.py --dataset v5 --local-only
```

- 기본 실행명은 버전에서 정한다. 별도 이름으로 학습했다면 `--run 실제실행명`을 추가한다. V4도 `--dataset v4`로 선택할 수 있다. `--local-only`와 유료 비교 옵션은 함께 쓸 수 없다.
- 완료 기록과 검증 파일, 검증별 과제 건수, 데이터 해시, 학습과 평가 코드의 개발 문항을 대조한다. 실행명·기본 모델 리비전·어댑터가 맞는 로컬 워커만 사용한다. 워커가 없으면 시작하며 직접 시작한 워커만 종료한다. 학습과 자동 검증을 재개하지 않는다.
- V5 개발용 Plan 문항은 공통 100건, V4 신규 100건, V5 신규 100건으로 나누어 측정한다. 의도 정확도와 전체 조건 일치율은 별도 수치로 보고하고 호출 실패도 오답에 포함한다. 자동 검증의 Route 문항, 최종 시험, 블라인드 평가는 이 검사에서 모델에 보내지 않는다.
- 검색 40건은 근거가 있는 질문에서 정답 문서를 실제로 찾고 같은 문서를 인용했는지, 근거가 부족하면 인용을 생략했는지 검사한다. 인용 여부만으로 답변의 사실성을 보장하지 않는다.
- [자유 대화 검수 문항](dialogues.json)은 이 프로젝트에서 따로 작성한 가상 대화 4건, 고객 발화 10개다. 각 대화는 독립 게스트 세션으로 시작한다. 고객 발화만 전송하고 실제 직전 답변을 이어 쓴다. 예산 가정·확정·회상, 선호 철회, 교체 대상과 재사용 부품, 추가 질문과 후속 답변을 의도 출력과 저장된 조건으로 대조한다. 예상 상태에서 `null`은 해당 조건이 없어야 한다는 뜻이다.
- 실상품 견적은 아래 화면 리허설과 같은 6건을 실행한다. 추천 위임, 검색 결과, 상품 조회, 추천 출처, 예산, 품목·단가, 모든 최종 검사 PASS, RAM QVL 원문 링크와 워크플로 완료가 필요하다. 주문과 결제는 실행하지 않는다.

실행할 때마다 `var/buildwise-pc/demo/<버전>/<실행명>/<실행시각>/events.jsonl`을 만들고 완료 시 [보고서 폴더](#pc-모델-평가-보고서)에 같은 시각의 검수 결과를 저장한다. 오답 문항 ID, 대화별 응답·조건, 견적 품목·가격·근거, 실패한 단계는 로컬 로그에서 확인할 수 있다. 호출 장애, 검색·인용 불일치, 대화 오류 또는 견적 미완료가 있으면 종료 코드가 0이 아니다. 의도 정확도 자체에는 임의의 통과선을 두지 않는다. 입력 형식 검사나 가상 워커 테스트 결과를 실제 모델 성적으로 사용하지 않는다.

### Windows 시연

두 PowerShell 창에서 저장소 루트를 사용한다. 첫 창에서 시연할 완료 모델 한 개를 실행한다. 아래는 V5 예시다. 다른 버전을 사용할 때 양쪽 창의 실행명을 맞춘다. 백엔드와 CUDA 서버는 같은 호스트의 루프백에서 통신한다.

```powershell
$gpu = '.\var\buildwise-interior\llama-sft\.venv\Scripts\python.exe'
& $gpu -B -X utf8 -u scripts/rag_ml/pc_intent/serve_intent.py --dataset v5 --run pc-v5
```

로컬 워커는 의도 요청에만 선택한 어댑터를 사용한다. 상담과 설계에서는 어댑터를 끄고 기본 모델이 답변, 추가 제약, 부품별 이유와 예산 비중을 생성한다. `structured.py`는 서버가 보낸 스키마에서 필드, 자료형, 선택 가능한 값, 신규 조립 순서를 읽어 생성 범위를 제한한다. 선택 위임 여부와 견적의 유효성은 기존 서버가 검사한다. 워커 코드를 수정한 뒤에는 첫 창에서 기존 워커를 종료하고 위 명령으로 다시 실행한다.

V5에서는 실제 설문에 대한 후보가 표시된 동안에만 서버가 로컬 워커에 `selecting` 신호를 보낸다. V5 어댑터가 마지막 발화의 목적을 분류하고, 전체 선택 위임으로 판단한 경우 질문·가정인지, 주문이나 결제를 포함하는지 추가로 확인한다. 위임 판단이 일치하면 기존 `accept` 의도로 전달한다. 나머지 요청은 일반 의도와 조건을 추출하며, 일반 추론만 수락으로 판단하면 자동 선택을 보류한다. 서버는 기본 모델의 독립된 위임 판단까지 일치해야 선택을 진행한다. 이 과정에서 주문이나 결제는 실행하지 않는다.

위임을 검수할 때는 질문, 단일 부품 선택, 거절, 조건 변경, 결제 요청도 함께 확인한다. 이 기능은 후보를 표시한 시점의 상담용이다. 일반 의도 검증 점수와 구분하여 기록한다.

로컬 자유 상담에서 서버는 현재 조건과 이번에 바뀐 항목의 이전 값과 새 값을 구분해 전달한다. 비교용 가정은 따로 전달하며 변경 내역은 고객 상태에 저장하지 않는다. 조건을 추가하거나 철회하는 대화에서 기본 모델은 최신 요청을 보고 기술 자료가 필요한지 판정한다. 조건만 확인할 때는 이전 답변이나 무관한 상품 자료를 옮기지 않도록 현재 기록을 바탕으로 답한다. 금액을 바꾼 경우 본문 작성용 기록에서는 대체된 한도를 제외한다. 판매 정책, 설문, 호환성 검사, 선택 상품이 포함된 상담은 기존 자료와 대화 이력을 사용한다.

조건 확인 답변이 고객 원문으로 시작하거나 기록에 없는 아라비아 숫자를 쓰거나 새로 정한 한도를 빠뜨리면 한 번 다시 생성한다. 두 답변 모두 검사를 통과하지 못하면 오류로 처리한다. 새 한도를 여러 번 말한 답변도 한 번 더 생성하되, 조건이 맞는 답변 중 금액을 한 번만 언급한 쪽을 우선한다. 원과 만 원 표기는 원 단위로 환산해서 비교한다.

그래픽카드 예산 질문이 필요한 것으로 분류하면 대기 중인 질문이 없는 경우 최신 고객 요청만 보고 기본 모델이 다시 판정한다. 이 판단은 견적 선택이나 위임을 실행하지 않는다. 숫자 검사와 내부 분류는 문장의 의미나 말투까지 보장하지 않으므로 리허설 결과의 실제 답변을 함께 읽는다.

두 번째 창에는 기존 백엔드 환경과 PC 검색 자료, 판매점 DB 설정, Node와 기존 프런트엔드 의존성이 필요하다. `--rehearse`로 여섯 사례를 자동 실행한 뒤 화면 서버를 실행한다. [시연 화면](http://127.0.0.1:18763/)을 열면 자유 상담과 개별 리허설을 선택할 수 있다. 화면 서버는 Ctrl+C로 종료한다.

```powershell
$env:PYTHONPATH = (Resolve-Path .\backend).Path
$pc = 'scripts/rag_ml/pc_intent'
$run = 'v5/pc-v5'
uv run --project backend --frozen python -B -X utf8 "$pc/demo.py" --expected-run $run --rehearse
uv run --project backend --frozen python -B -X utf8 "$pc/demo.py" --expected-run $run
```

- 자유 상담은 새 게스트 세션에서 시작한다. 같은 창에서 예산을 정하고 가정 후 다시 묻거나, 선호를 철회해 보자. 새 대화는 이전 세션을 이어받지 않는다. 모의 고객 문장만 입력한다.
- 실상품 리허설은 독립 세션에서 첫 두 문장으로 화면 설문을 만들고, 첫 후보 이후 세 번째 문장으로 선택을 위임한다. 모델은 설문 요청 문구와 상담 메시지에서 호출된다. 화면 설문 값, PC 어댑터의 조건 추출, 기본 모델의 구조화 응답, 실제 문서 검색 및 DB 조회를 따로 표시한다. 표시되는 처리 시간은 해당 요청의 시작부터 잰다.
- 추천 품목과 가격을 지정하지 않는다. 추천 출처, 예산, 견적 품목과 수량·단가, 모든 최종 검사 PASS, RAM QVL 원문 근거, 워크플로 완료를 확인한다. 임시 견적까지만 실행한다. 테스트 가격과 호환 판정은 실물 성능을 보장하지 않는다. 워커가 없거나 잘못된 버전이면 중단한다. 자동 실행은 미완료가 하나라도 있으면 종료 코드 1을 반환한다.

### 실제 고객 화면에서 대화부터 견적까지 검수

위의 로컬 워커를 실행한 상태에서 별도 PowerShell 창으로 게스트 상담 API를 띄운다. 시연용 관찰 화면과 동시에 요청을 보내지 않는다. GPU 학습과 검증이 모두 끝난 뒤 실행한다.

```powershell
$env:BUILDWISE_PC_PROVIDER = 'local-qlora'
$env:BUILDWISE_PC_EXPECTED_RUN = 'v5/pc-v5'
$env:BUILDWISE_RECORDER = 'off'
uv run --project backend --frozen python -B -X utf8 -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 18764
```

저장소 루트의 다른 창에서 [고객 화면 검수기](customer.cjs)를 실행한다. 기존 프런트엔드 의존성과 Chrome이 필요하다. 검수기는 지정한 포트의 API 설정을 그대로 사용한다. 외부 모델로 설정된 서버에 연결하면 비용이 발생하며 이 명령 자체에는 호출 한도가 없다.

```powershell
node scripts/rag_ml/pc_intent/customer.cjs 18764
```

- 각 사례는 새 게스트 세션에서 자유 질문, 용도 입력, 추가 예산 질문, 설계, 추천 위임, 임시 견적 순으로 진행한다. 설문 입력과 화면 명령은 React가 처리한다. 채팅 응답과 추천 위임은 서버 요청 및 결과를 확인한다. API 응답이나 상품을 모의 처리하지 않는다.
- 품목 ID·단가·수량·합계·예산, 추천 근거, 최종 검사 전체 PASS, 워크플로 완료, RAM QVL 원문 링크를 확인한다. 외부 이미지와 승인·구매 요청은 차단한다. 원문 링크의 실제 접속 가능 여부까지 검사하지 않는다.
- 포트 뒤에 `fhd` 등 사례 ID를 붙여 일부만 실행할 수 있다. FHD에서는 같은 세션에서 예산을 다시 묻고 화면에 나온 다른 저장장치와 메인보드를 차례로 고른 뒤 예산을 바꿔 전체 재설계한다. 직접 선택한 부품은 전체 재설계 시 고정하지 않는다. 실패한 단계는 FAIL로 남기고 하나라도 실패하면 종료 코드 1을 반환한다.
- [로컬 시연 화면](demo.html)에서는 실제 검색어, 추천 이유·원문, PC LoRA 의도 분석과 기본 모델 생성, 검색별 누적 호출 시간 및 전체 경과 시간을 볼 수 있다. 자유 대화 검수에서는 명시한 조건 외에 이전 조건의 소실과 확정 예산에 어긋나는 답변도 검사한다.

### V1과 최종 모델만 비교

[블라인드 평가](blind.jsonl)는 이 프로젝트에서 별도 작성한 가상 상담 42건이다. 14개 의도별로 3건씩, 단일 발화 18건과 다중 대화 24건으로 구성했다. 제품명은 고객 발화의 예시다. 성능·가격을 사실로 단정하는 문항은 없다. 학습·튜닝이나 시연 대본으로 재사용하지 않는다. `--audit`는 해당 PC에 실제로 있는 버전별 분할을 읽고, 각 측정은 선택한 버전과 중복을 검사한다. 기존 정규화·문자 3개 단위 Dice 기준을 적용한다. 모델에는 대화만 보내며 정답은 채점기에만 남는다.

1. 첫 창의 시연 워커를 종료하고 `--dataset v1 --run pc-v1`으로 실행한다. 두 번째 창에서 아래 첫 측정 명령을 실행한다.
2. 첫 창에서 V1을 종료하고 최종으로 선정한 어댑터를 실행한다. 두 번째 창에서 아래 최종 측정과 비교를 실행한다. 최종 버전을 미리 정하지 않는다.

```powershell
$env:PYTHONPATH = (Resolve-Path .\backend).Path
$pc = 'scripts/rag_ml/pc_intent'
uv run --project backend --frozen python -B -X utf8 "$pc/blind.py" --measure v1/pc-v1

# 최종 모델로 워커를 바꾼 뒤 실행
$final = Read-Host '최종 모델의 버전/실행명'
uv run --project backend --frozen python -B -X utf8 "$pc/blind.py" --measure $final
uv run --project backend --frozen python -B -X utf8 "$pc/blind.py" --compare v1/pc-v1 $final
```

실측 예측은 `var/buildwise-pc/demo/<버전>/<실행명>/blind.json`, 두 모델 비교는 최종 모델의 [보고서 폴더](#pc-모델-평가-보고서)에 `v1-final.md`로 저장한다. 기존 결과는 덮어쓰지 않는다. 문항·지침, 실행명과 기본 모델 리비전을 대조하고 같은 어댑터 중복 비교를 거절한다. 연결 중단이나 워커 교체로 유효한 측정을 확보하지 못하면 보고서를 만들지 않는다. 개별 출력 오류는 오답으로 포함한다. 모델 간 정확도 변화는 퍼센트포인트로 표시한다. 이전 V3 개발 검증 수치는 이 표에 합치지 않는다.

## VS Code 터미널에서 버전 선택

저장소 최상위 폴더에서 아래 명령을 실행한다. `--project .`은 VS Code의 백엔드 프로젝트 설정과 별개로 현재 폴더를 지정한다. 실행기는 기존 CUDA 가상환경을 사용한다.

| 목적 | 명령 |
|---|---|
| V1 데이터만 확인 | `uv run --project . train_pc.py v1 check` |
| V2 데이터만 확인 | `uv run --project . train_pc.py v2 check` |
| V2 새 학습 후 자동 검증 | `uv run --project . train_pc.py v2` |
| V2 체크포인트에서 재개 후 자동 검증 | `uv run --project . train_pc.py v2 resume` |
| V2 학습 완료 후 중단된 검증 다시 실행 | `uv run --project . train_pc.py v2 validation` |
| V3 데이터만 확인 | `uv run --project . train_pc.py v3 check` |
| V3 새 학습 후 자동 검증 | `uv run --project . train_pc.py v3` |
| V3 체크포인트에서 재개 후 자동 검증 | `uv run --project . train_pc.py v3 resume` |
| V3 학습 완료 후 중단된 검증 다시 실행 | `uv run --project . train_pc.py v3 validation` |
| V4 데이터만 확인 | `uv run --project . train_pc.py v4 check` |
| V4 새 학습 후 기존·신규 검증 자동 실행 | `uv run --project . train_pc.py v4` |
| V4 체크포인트에서 재개 후 자동 검증 | `uv run --project . train_pc.py v4 resume` |
| V4 학습 완료 후 결과가 없는 검증만 재개 | `uv run --project . train_pc.py v4 validation` |
| V5 데이터만 확인 | `uv run --project . train_pc.py v5 check` |
| V5 새 학습 후 세 검증 자동 실행 | `uv run --project . train_pc.py v5` |
| V5 체크포인트에서 재개 후 자동 검증 | `uv run --project . train_pc.py v5 resume` |
| V5 학습 완료 후 결과가 없는 검증만 재개 | `uv run --project . train_pc.py v5 validation` |

버전을 생략하면 기존 V1을 사용한다. 각 버전은 `var/buildwise-pc/intent-<버전>/runs/pc-<버전>/`에 저장한다. 예를 들어 V3의 기본 결과 폴더는 `var/buildwise-pc/intent-v3/runs/pc-v3/`이다. 같은 이름의 실행 폴더가 있으면 새 학습을 시작하지 않는다. 추가 실험은 `--run`으로 새 이름을 지정하고 재개할 때도 같은 버전과 이름을 사용한다. `--run`은 결과 이름만 바꾼다.

학습 진행률과 남은 시간은 실제 학습 스텝과 처리한 토큰을 기준으로 표시한다. 학습이 끝나면 어댑터를 저장하고 같은 검증 질문으로 기본 모델과 학습 모델을 각각 평가한다. 검증 진행률은 과제별, 모델별로 표시한다. 채점에는 생성한 응답을 그대로 사용한다. 선택한 버전의 검증 결과를 모두 저장하면 `검증 완료`가 표시된다. 최종 시험은 명시적으로 `test`를 선택할 때만 평가한다.

V2는 V1 학습 데이터에 Plan 1,350건을 추가한다. 기존 Route 검증 125건과 새 Plan 검증 100건을 쓴다. V1의 Plan 검증 30건과 구성이 다르므로 두 점수의 차이를 모델 개선 폭으로 해석하지 않는다.

## V3 학습 데이터

V3는 V2 학습 4,457건을 보존하고 가상 Plan 상담 1,800건을 추가한다. 학습은 총 6,257건(Route 1,309건, Plan 4,948건)으로 기존 기본 모델에서 새 어댑터를 만드는 방식이다. V2 검증 225건과 최종 시험 164건은 파일 내용까지 동일하게 유지한다. V2 검증에서 관찰한 오류 유형을 데이터 설계에 활용했으므로 이 검증은 개발용이다. 최종 시험은 모델과 지침을 확정한 뒤 한 번만 평가한다.

| 새 학습 사례 | 건수 |
|---|---:|
| 소액 부품 구매·교체와 금액 표기 | 420 |
| 확정·가정 예산, 변경과 원래 금액 조회 | 360 |
| 추가 질문이 필요한 조건과 이미 답한 조건 | 300 |
| 재사용 부품·선호·제외 조건 철회 | 260 |
| 대화 속 후보 지칭, 불명확한 대상과 호환 문의 | 240 |
| 본체·모니터 구매 범위와 조립 예산 | 220 |

`scenarios_v3.py`는 고객 조건을 먼저 뽑고 같은 값에서 발화와 정답을 생성한다. 금액은 가상 고객의 한도다. `prepare_v3.py`는 V1·V2 검증 및 시험 발화와의 중복, 금액·숫자를 정규화한 고객 발화의 유사도(문자 3개 단위 Dice 0.82 이상), 학습 데이터 내 유사 사례를 검사한다. 평가 정답과 모델 예측은 생성기에 전달하지 않는다. 프롬프트와 채점 규칙은 V2와 같으며 모델이 생성한 응답을 그대로 채점한다.

V1·V2 데이터가 있는 저장소 루트에서 아래 명령으로 V3의 재현성을 검사한다. V3가 아직 없는 PC에서 처음 생성할 때만 마지막 `--check`를 뺀다. 기존 폴더에 덮어쓰지 않는다.

```powershell
& .\var\buildwise-interior\llama-sft\.venv\Scripts\python.exe -B -X utf8 scripts/rag_ml/pc_intent/prepare_v3.py --check
```

## V4 학습과 두 가지 검증

`var/buildwise-pc/intent-v4/`의 학습 데이터는 V3의 6,257건에 가상 상담 2,100건을 추가한 총 8,357건이다. 기존 기본 모델에서 새 어댑터를 학습한다. 학습과 검증 결과는 기본적으로 `runs/pc-v4/`에 저장한다.

| 파일 | Route | Plan | 용도 |
|---|---:|---:|---|
| `train.jsonl` | 1,729 | 6,628 | 학습에 사용하는 유일한 분할 |
| `validation.jsonl` | 125 | 100 | V2·V3와 같은 문항으로 비교. `validation-metrics.json`에 저장 |
| `validation_new.jsonl` | 42 | 100 | 학습 생성기와 별도로 작성한 새 문항. `validation_new-metrics.json`에 저장 |
| `test.jsonl` | 124 | 40 | 기존 최종 시험 보존 |

V4의 두 검증은 각각 원문 예측과 지표를 별도 저장한다. V3의 Plan Exact Match 77%와 직접 비교할 대상은 첫 번째 검증이다. 두 번째에는 가상 Route 7개 의도를 각 6건씩, 가상 Plan 14개 의도를 총 100건 담았다. 새 검증은 새로운 표현에 대한 개발용 점검이며 실사용자 분포를 대표하지 않는다.

`scenarios_v4.py`는 가상 Route 420건과 Plan 1,680건을 만든다. Plan은 구매 범위(300), 가정과 확정(280), 조건 철회·유지(280), 추가 질문(240), 후보 지칭과 호환(230), 가격·사양·재고·수리(200), 화면과 목표 프레임(150)으로 구성한다. 취소·미정 조건은 정답에서 해당 키를 생략한다. 실제 응답의 키나 값을 보정하지 않는다.

`validation_v4.py`에는 검증용 대화와 정답만 들어 있다. 생성 시 V1~V3 및 새 검증·시험 입력과의 중복을 검사하며, 숫자를 정규화한 고객 발화의 문자 3개 단위 Dice 유사도가 0.82 이상인 신규 학습 후보를 제외한다. 모델 입력은 기존 지침과 대화만 사용한다. 세대별 원본이 있는 저장소에서 아래 명령으로 데이터 재현성을 확인한다. V4가 없는 PC에서 처음 생성할 때만 `--check`를 뺀다.

```powershell
& .\var\buildwise-interior\llama-sft\.venv\Scripts\python.exe -B -X utf8 scripts/rag_ml/pc_intent/prepare_v4.py --check
```

## V5 학습과 세 가지 검증

`var/buildwise-pc/intent-v5/`에는 V4 학습 8,357건을 그대로 두고 가상 상담 2,210건을 추가했다. V5는 기본 모델에서 새 어댑터를 학습한다. 진행률과 남은 시간이 터미널에 표시되고 결과는 기본적으로 `runs/pc-v5/`에 저장된다.

| 파일 | Route | Plan | 용도 |
|---|---:|---:|---|
| `train.jsonl` | 1,939 | 8,628 | 학습에 사용하는 10,567건 |
| `validation.jsonl` | 125 | 100 | V2부터 사용한 문항으로 비교 |
| `validation_new.jsonl` | 42 | 100 | V4에서 추가한 문항으로 비교 |
| `validation_v5.jsonl` | 42 | 100 | V5에서 새로 작성한 개발용 문항 |
| `test.jsonl` | 124 | 40 | 이전과 같은 최종 시험. 자동 검증에서 제외 |

학습이 끝나면 검증 509건을 세 묶음으로 나눠 기본 모델과 학습 모델의 원문 예측 및 지표를 각각 저장한다. `validation-metrics.json`과 `validation_new-metrics.json`의 Plan Exact Match는 V4의 같은 문항 점수(각각 89%, 78%)와 비교할 수 있다. `validation_v5-metrics.json`은 새 문항의 첫 기준점이다. 새 검증은 가상 대화로 구성해 실제 사용자 분포와 다를 수 있다.

`scenarios_v5.py`는 선택한 후보와 모호한 지칭(340), 견적 수락과 대상 확인(140), 금액 단위와 지출 항목(400), 확정·가정 예산과 변경 보류(320), 조건 철회와 교체(360), 선호와 재사용 조건(240), 추가 질문과 답변(200)으로 Plan 2,000건을 만든다. Route는 7개 의도마다 30건씩 추가한다. 가상 고객의 조건을 바탕으로 대화와 학습 정답을 함께 만든다. 모델에 전달하는 지침, 생성 방식, 채점 기준은 V4와 같다.

`validation_v5.py`의 검증 문항은 학습 생성기와 별도로 작성했다. `prepare_v5.py`는 기존 데이터와 신규 검증을 대조해 분할 간 고객 발화 중복을 차단한다. 숫자를 정규화한 전체 고객 발화의 문자 3개 단위 Dice 유사도가 0.82 이상인 신규 학습 후보도 제외한다. V1~V4 원본이 있는 저장소 루트에서 아래 명령으로 V5 데이터의 재현성을 확인할 수 있다. V5 폴더가 없는 PC에서 처음 생성할 때만 마지막 `--check`를 뺀다. 기존 폴더가 있으면 덮어쓰지 않는다.

```powershell
& .\var\buildwise-interior\llama-sft\.venv\Scripts\python.exe -B -X utf8 scripts/rag_ml/pc_intent/prepare_v5.py --check
```

## V4 검증 완료 후 세 가지 상담 방식 한 번에 비교

Windows 데스크톱에서 V4 학습이 `검증 완료`까지 끝나면 저장소 루트의 PowerShell에서 한 줄을 실행한다. 기존 CUDA 학습 환경과 기본 가중치, 판매점 상품이 들어 있는 로컬 MySQL, PC 검색 자료, 루트 `.env`의 DB 설정과 `OPENAI_API_KEY`가 필요하다. [DB 연결 확인](../../../docs/database/README.md#빠른-사용)

```powershell
uv run --project backend --frozen python compare_pc.py --allow-paid
```

`--allow-paid`는 평가용 설문과 상품·검색 근거를 OpenAI로 보내고 유료 호출을 허용한다. OpenAI 단독과 혼합 방식의 요청 수는 **합산 최대 210회**다. 금액 한도는 아니다. 먼저 150만 원 게임용 한 건만 비교하려면 같은 명령 끝에 `--case fhd --call-limit 45`를 붙인다. 학습 실행명만 바꿨다면 `--run 실제실행명`도 붙인다.

- [비교 실행기](../../../compare_pc.py)가 `127.0.0.1:18762`에서 V4를 시작한다. 같은 버전과 어댑터가 이미 실행 중이면 재사용한다. 직접 띄운 서버만 종료한다. 백엔드는 프로세스 안에서 실행하므로 웹 화면이나 별도 서버를 시작할 필요가 없다. 기존 `.env`와 가구 상담은 그대로 유지한다.
- [판매점 평가기](catalog_benchmark.py)의 기본 설문 6건을 로컬, OpenAI, 혼합 순서로 각각 실행한다. 로컬은 의도 분석에 V4, 설계와 후보 판단에 기본 Llama를 사용한다. 혼합은 의도 분석에 V4, 생성에 OpenAI를 사용한다. 동일한 판매점 자료로 비교할 수 있도록 실행 중에는 DB와 검색 자료를 변경하지 않는다. 임시 견적까지만 진행한다.
- 터미널과 V4 [보고서 폴더](#pc-모델-평가-보고서)의 `comparison-<실행시각>.md`에 비교표가 남는다. VS Code에서 파일을 열고 `Ctrl+Shift+V`로 표를 볼 수 있다. 단계별 결과는 `var/buildwise-pc/intent-v4/runs/pc-v4/comparisons/<실행시각>/events.jsonl`에 저장된다. 오류나 한도 때문에 평가가 끝나지 않은 경우에도 앞서 기록한 결과를 확인할 수 있다.
- 성공한 공통 설문끼리만 견적 시간을 비교한다. 모델 시작과 색인 준비 시간은 제외한다. 실패·미실행 사례가 있으면 종료 코드는 1이다. 이 비교는 견적 완료와 검증을 측정한다. 대화의 자연스러움과 의도 정답률은 별도 평가 항목이다.

## 학습 완료 후 PC 상담에 연결하기

학습과 자동 검증을 마치고 GPU가 비었을 때 실행한다. 저장소 루트에서 PowerShell 창 두 개를 사용한다. 첫 창의 서버는 학습 데이터 파일과 manifest, 기본 모델 리비전, 지침, 완료 기록, 어댑터 해시를 검사한다. 학습 재개나 모델 다운로드는 하지 않는다.

```powershell
$gpu = '.\var\buildwise-interior\llama-sft\.venv\Scripts\python.exe'
& $gpu -B -X utf8 -u scripts/rag_ml/pc_intent/serve_intent.py --dataset v4 --run pc-v4
```

`127.0.0.1:18762` 준비 문구가 뜨면 같은 호스트의 두 번째 창에서 아래 설정으로 평가하거나 백엔드를 직접 실행한다. Docker 컨테이너 안에서의 루프백 주소는 호스트가 아니다. V3를 비교할 때는 서버를 종료하고 두 창의 버전과 실행명을 모두 `v3`, `pc-v3`로 바꾼다. 사용자 지정 실행명은 학습 당시의 `--run`을 쓴다.

PC 상담의 의도 분석·답변·설계는 `BUILDWISE_PC_PROVIDER`를 우선하고, 값이 없거나 비어 있으면 기존 `BUILDWISE_CONSULTATION_PROVIDER`를 따른다. 가구 상담은 PC 설정을 읽지 않는다. 가구를 OpenAI로 유지하려면 공통 설정 `openai`와 기존 API 키를 유지하고 `BUILDWISE_INTERIOR_GENERATOR`는 비워 둔다.

```powershell
$env:PYTHONPATH = (Resolve-Path .\backend).Path
$env:BUILDWISE_PC_PROVIDER = 'local-qlora'
$env:BUILDWISE_PC_EXPECTED_RUN = 'v4/pc-v4'
uv run --project backend --frozen python -B -X utf8 scripts/rag_ml/pc_intent/evaluate_local.py --expected-run $env:BUILDWISE_PC_EXPECTED_RUN --retrieval
uv run --project backend --frozen python -B -X utf8 scripts/rag_ml/pc_intent/catalog_benchmark.py --live --mode local --expected-run $env:BUILDWISE_PC_EXPECTED_RUN
```

백엔드는 프로젝트 의존성이 설치된 Python 환경과 기존 RAG 설정을 사용한다. 판매점 평가는 로컬 상품 DB 연결도 필요하다. 전체 로컬 모드에서 의도 분석은 PC LoRA, 상담 답변과 설계·후보 판단은 같은 기본 모델에서 어댑터를 끄고 수행한다. 기본 모델의 구조화 출력 품질은 별도로 검증해야 한다. 형식 오류, 근거 불일치, 서버 장애나 지정 버전 불일치가 발생하면 해당 요청을 실패 처리한다. OpenAI로 자동 전환하지 않는다. 실행 폴더의 `inference.jsonl`에는 작업 종류, 모델 식별자, 해시, 활성 어댑터, 응답 크기가 남는다.

- 의도 분석에는 최근 두 쌍까지의 대화와 현재 발화를 보낸다. 입력 한도를 넘으면 오래된 대화 쌍부터 제외한다. 현재 발화 자체가 한도를 초과하면 거부한다. 모델의 가정 금액과 구매 수락을 주문에 적용하지 않는다. 확정 금액은 고객 발화와 대조하고, 설문과 충돌하거나 재사용 상품을 확인할 수 없으면 재확인을 요청한다. 조건 변경 후에는 재설계해야 한다.
- `evaluate_local.py`는 공통 Plan 100건과 V4 신규 Plan 100건을 따로 평가한다. V5에서는 V5 신규 Plan 100건도 측정한다. 개발 문항만 사용하며 오류도 분모에 포함한다. `--retrieval`은 검수 문항 40건에서 정답 문서 검색, 실제 답변 인용, 정답 문서 없는 경우의 무인용을 구분한다. 무인용만으로 답변 내용의 정확성을 보장하지 않는다.
- `catalog_benchmark.py`는 75만원을 제외한 여섯 설문에서 선택 위임, 추천 근거, 품목과 가격, 예산, 견적 검증 상태, 실행 모델과 호출 수, 소요 시간을 출력한다. 필수 검사가 모두 PASS이고 워크플로가 완료된 임시 견적만 성공이다. 구매와 결제는 실행하지 않는다. `benchmark.py`는 별도의 가상 상품 검사로, 호환 근거 부족도 실패로 보고한다.
- 유료 비교는 별도로 허가받은 경우만 실행한다. 두 번째 창의 `BUILDWISE_PC_PROVIDER`를 `openai`로 설정하고 API 키가 준비된 환경에서 같은 판매점 평가 명령에 `--mode hybrid`를 쓰면 로컬 의도와 OpenAI 생성을 조합한다. `--mode openai`는 `--expected-run` 없이 실행한다. 한도는 실행당 최대 210회이고 `--call-limit`으로 줄일 수 있다. 평가기 밖에서 혼합 모드를 쓰려면 `BUILDWISE_PC_INTENT=local-qlora`도 설정한다. 혼합 모드에서 실행명을 지정하지 않으면 의도 모델 장애 시 기존 검색을 사용한다.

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
