# 가구 상담 답변 모델의 로컬 QLoRA 실험

저장소 루트의 PowerShell에서 실행한다. 학습·생성은 CUDA GPU를 사용한다. 원문, 비교표, 가중치와 독립 Python 환경은 `var/buildwise-interior/llama-sft`에 둔다.

## 현재 데스크톱에서 재실행

```powershell
$work = 'var/buildwise-interior/llama-sft'
$scripts = 'scripts/rag_ml/interior_sft'
$gpu = "$work/.venv/Scripts/python.exe"
$api = "$work/api-venv/Scripts/python.exe"
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
& $gpu -B -X utf8 "$scripts/prepare.py"
& $api -B -X utf8 "$scripts/evidence.py"
& $gpu -B -X utf8 -u "$scripts/train.py" --output repeat-01
& $gpu -B -X utf8 -u "$scripts/compare.py" --run repeat-01
```

매 실험에 새 출력 폴더명을 준다. 중단된 실행은 같은 폴더명과 `--resume`을 쓰면 마지막 저장 스텝에서 재개한다. 복원에는 AI Hub 102·544의 TAR 두 개, 102 원본 위치 색인, 544 문답 색인, 두 인벤토리가 필요하다. 스크립트는 `var/buildwise-interior/supervised_qa`와 이 데스크톱의 `var/var/buildwise-interior/supervised_qa`에서 찾는다. 파일 내부의 실문답은 터미널에 출력하지 않는다.

원본 상담번호와 질문·답변 해시를 대조하고 검증 쪽을 보존한다. 같은 질문이 학습 질문이나 이전 고객 발화에 있는 경우와, 질문·답변이 모두 90% 이상 유사한 후보도 제외한다. 선행 대화·정답을 포함한 한 예제가 1,024토큰을 넘으면 통째로 제외한다. 최종 예제와 제외 사유는 `audit.json`, `exclusions.jsonl`, `token_audit.json`에 저장한다. `heldout.jsonl`에는 학습 전에 선택한 상담별 한 문항씩이 들어간다.

## 고객 요청 해결을 기준으로 재학습

위의 PowerShell 변수와 검증된 로컬 원본 분할을 사용한다. 재실행할 때는 데이터와 어댑터에 새 디렉터리 이름을 준다.

```powershell
$dataName = 'intent-data-repeat'
$runName = 'intent-repeat'
& $api -B -X utf8 -u "$scripts/intent_data.py" --data $dataName
& $gpu -B -X utf8 -u "$scripts/intent_screen.py" --data $dataName
& $gpu -B -X utf8 -u "$scripts/train.py" --intent-data $dataName --output $runName --lr 0.00005
& $gpu -B -X utf8 -u "$scripts/intent_compare.py" --run $runName
```

102번은 원본 고객 발화의 인텐트로 층화하고 544번은 별도 그룹을 쓴다. 상담당 한 문답씩 뽑고 기존 가구 BGE 색인에서 현재 질문으로 근거 두 건을 조회한다. 학습 전에 실제 평가 상담과 성공 기준, 별도 가상 질문을 고정한다. 로컬 기본 모델이 판매자 원답의 요청 대응과 해결 여부를 검사한다. 일부 탈락 문항에서는 입력 이력과 근거만 보고 새 답변을 생성해 같은 기준으로 검사한다. `target_source`로 원답과 생성 답변을 구분한다. 서비스와 학습에는 같은 메시지 구성을 쓴다.

기본·1차·새 모델의 실제 상담 답변 및 자동 판정은 `intent_comparison.jsonl`, 집계는 `intent_metrics.json`에 둔다. 기존에 본 후속 상담은 `previous_followup_metrics.json`에 따로 집계한다. 새 가상 상담은 `synthetic_blind.json`에 적힌 기준으로 출력 A·B·C를 먼저 읽고 판정한 다음 `synthetic_key.json`으로 모델을 확인한다. 학습한 모델을 로컬에서 선택하려면 아래 생성기 명령의 `--run` 뒤에 해당 실행 이름을 넣는다.

## 후속 상담 승인 실험 followup-v3

이 실험은 고정된 기본 가중치 위에 별도 어댑터를 학습한다. 아래는 저장소 루트에서 위의 `$api`, `$gpu`, `$scripts`, `$work`, `PYTHONPATH`를 설정한 뒤 최초 실행하는 순서다. 기존 실험이 있는 컴퓨터에서는 동결된 입력과 저장한 모델을 사용해 평가만 다시 확인할 수 있다.

```powershell
& $api -B -X utf8 -u "$scripts/followup_trial.py" intent-v2 --diagnose
& $api -B -X utf8 -u "$scripts/followup_data.py"
& $gpu -B -X utf8 -u "$scripts/followup_screen.py"
& $gpu -B -X utf8 -u "$scripts/followup_mix.py"
$length = (Get-Content -Raw "$work/followup-data-v3/screening.json" | ConvertFrom-Json).max_length
& $gpu -B -X utf8 -u "$scripts/train.py" --intent-data followup-data-v3 --output followup-v3 --lr 0.00005 --max-length $length
foreach ($variant in @('base', 'epoch1', 'intent-v2', 'followup-v3')) {
    & $api -B -X utf8 -u "$scripts/followup_trial.py" $variant
    if ($LASTEXITCODE -ne 0) { throw "상담 API 평가 중단" }
}
& $gpu -B -X utf8 -u "$scripts/followup_real.py"
& $api -B -X utf8 -u "$scripts/followup_trial.py" followup-v3 --diagnose
& $api -B -X utf8 "$scripts/followup_grade.py" blind
```

가상 세션은 완료된 대화 단위로 저장해 중단된 평가를 재개할 수 있다. 실제 원문과 원답이 들어 있는 비교 파일은 로컬에만 보관한다. 모델을 가린 출력 목록을 고정된 턴별 성공 기준과 대조하고, `followup-v3-eval/blind_marks.json`에 출력 순서대로 Y(완전), P(부분), N(미해결)을 기록한다. 필요한 경우 w(금액 누락·오류), p(상품 누락·오류), x(참조 오류), c(정정 오류), m(복합 요청 일부 누락·오류), u(근거 없는 금액·부대비용·배치 확답), r(기제공 정보 재질문)을 붙인다. 구체적인 금액을 답변에 명시한 경우에는 맞고 틀림에 관계없이 a를 붙인다. 이 표시와 학습 전 고정한 money 태그로 금액 제시 행동의 TP·FP·FN·TN을 계산한다. 금액 자체의 정확도는 w로 별도 집계한다. `& $api -B -X utf8 "$scripts/followup_grade.py" score`로 모델별 결과를 집계한다.

## 가구 API에서 사용

저장한 후보의 가상 상담을 새로 생성할 때는 기존 평가와 별도의 결과 폴더명을 지정한다. 각 모델은 해당 폴더에서 완료된 세션만 건너뛴다.

```powershell
$replay = 'followup-v3-api-repeat-01'
foreach ($variant in @('base', 'epoch1', 'intent-v2', 'followup-v3')) {
    & $api -B -X utf8 -u "$scripts/followup_trial.py" $variant --eval-dir $replay
    if ($LASTEXITCODE -ne 0) { throw "상담 API 평가 중단" }
}
& $api -B -X utf8 "$scripts/followup_grade.py" blind --eval-dir $replay
```

새 결과 폴더의 블라인드 답변을 채점한 뒤 같은 `--eval-dir`로 `score`를 실행한다. 기존 후보를 로컬 상담에 연결할 때는 아래 명령의 `epoch1` 자리에 `followup-v3`를 지정한다.

```powershell
& $gpu -B -X utf8 -u "$scripts/serve.py" --run epoch1
```

생성기를 켜 둔 상태에서 백엔드 실행 환경에 `BUILDWISE_INTERIOR_GENERATOR=local-qlora`를 지정한다. 기존 로그인·상담 API가 검색, 고객 이력, 판매점 조회를 수행하고 루프백 생성기를 호출한다. 생성기는 해당 실행의 완료 기록과 어댑터 SHA-256을 검증한 뒤 모델을 로드한다. `inference.jsonl`에는 어댑터 해시, 활성 어댑터 이름, 응답 바이트 수만 남긴다.

별도 PowerShell에서 아래 명령으로 가상 대화를 실행한다. 위의 `$work`, `$scripts`, `$api` 변수를 새 창에도 설정한다. 이 검사는 실제 HTTP 서버·로그인·상담 기록을 쓰며 임시 MySQL 8.4 판매점의 상품 목록은 비어 있다. 네 질문은 `synthetic_questions.json`에서 읽는다.

```powershell
& $api -B -X utf8 "$scripts/api_trial.py" --run epoch1
& $api -B -X utf8 "$scripts/api_trial.py" --run epoch1 --sources
```

## 실행 환경

학습은 CPython 3.12.13과 CUDA 12.8용 PyTorch 2.7.1을 사용한다. 학습용 전체 패키지 버전은 로컬 `requirements.lock`, 서비스 의존성은 `backend/uv.lock`에 있다. 학습용 환경은 백엔드 CPython 3.14 환경과 분리한다. 가구 BGE-M3의 기존 인덱싱 명령은 `& $api -m app.domains.interior.consultation index`다.

기본 모델은 Meta Llama 3.1 8B Instruct이며 실행에 사용한 NF4 가중치는 Unsloth 배포본이다. `base/f15c379fb32bb402fa06a7ae9aecb1febf4b79ec/` 안에 토크나이저·설정·가중치를 둔다. 새 환경에서 받을 때에는 해당 리비전으로 고정한다. [NF4 배포본](https://huggingface.co/unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit/tree/f15c379fb32bb402fa06a7ae9aecb1febf4b79ec)

## 비교표 읽기

실행 폴더의 `comparison.html`은 판매자 원답과 두 모델의 출력을 나란히 보여준다. `comparison.jsonl`에는 같은 행의 검색 자료·이력·판정도 들어 있다. `comparison_metrics.json`은 핵심 사실, 고객 조건 유지, 근거 없는 가격과 배치 단정을 따로 집계한다. 평가 모델은 어댑터를 끈 기본 모델이며 각 출력을 따로 읽는다. Y·N·U는 각각 예·아니오·판단 불가를 뜻한다. 별도로 답변 글자 수와 입력 어디에도 없는 아라비아 숫자 원화 금액이 나온 행을 집계한다. `synthetic_api.json`은 가상 고객 네 턴의 실제 API 응답이고, `synthetic_sources.json`은 독립된 출처 확인 질문의 응답이다.
