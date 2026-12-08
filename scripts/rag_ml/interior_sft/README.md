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

## 가구 API에서 사용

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
