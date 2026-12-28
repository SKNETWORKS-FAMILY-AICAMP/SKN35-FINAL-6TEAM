# BUILDWISE PC V5와 가구 Qwen3.5를 맥북에서 준비하기

> **배포 링크용 절차는 [요청이 있을 때만 GPU 사용](#요청이-있을-때만-gpu-사용)을 따릅니다.** 검증한 V5 ZIP과 루트 `.env`의 `BUILDWISE_PC_RELEASE`가 있으면 기존 Pod 시작, SSH 연결, 10~12단계는 필요 없습니다.

> **맥북에서 이미 `git pull`을 마쳤다면 [4단계 개발 환경](#4-맥북-개발-환경)부터 시작하세요.**
> Windows에서 가져온 배포 ZIP이 다운로드 폴더에 있는지 먼저 확인하세요.
> **지금은 [9단계 준비 검사](#9-과금-없이-준비-검사)까지만 진행하세요.** Pod를 켜지 않아도 됩니다.
> 가구 상담은 별도로 [맥북에서 기본 모델 실행](#맥북에서-가구-기본-모델-실행)을 따라 GPU 없이 시험할 수 있습니다.

이 문서는 `interior_rag_part` 브랜치에서 학습한 PC 상담 V5를 맥북에서 개발하고 이후 RunPod로 실행하는 절차입니다.
Windows에서는 PowerShell을, 맥북에서는 터미널(zsh)을 사용합니다. 따로 안내한 경우를 제외하고 모든 명령은 **저장소 루트**에서 실행하세요.
VS Code에서 `MACBOOK_RUNPOD.md`를 열고 `⌘ + Shift + V`를 누르면 미리보기로 읽을 수 있습니다.

**평가 결과만 확인할 때**는 [V5 최종 시험 보고서](docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/test-report.md)와 [V1·V5 블라인드 비교표](docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/v1-final.md)를 열면 됩니다. ZIP이나 GPU가 필요 없습니다. 두 시험은 이미 완료했습니다.

| 순서 | 기기 | 할 일 | GPU 과금 |
|---|---|---|---|
| [1](#1-windows에서-코드와-안내서-푸시) | Windows | 코드와 안내서, 평가 보고서 공유 | 없음 |
| [2](#2-windows에서-배포-zip-챙기기) | Windows → 맥북 | V5 ZIP 하나 별도 전송 | 없음 |
| [3](#3-맥북에서-코드-받기) | 맥북 | 브랜치 받기 | 없음 |
| [4](#4-맥북-개발-환경) | 맥북 | Python 및 프런트엔드 준비 | 없음 |
| [5](#5-배포-zip-복사와-무결성-검사) | 맥북 | ZIP 위치와 SHA-256 확인 | 없음 |
| [6](#6-루트-env-설정) | 맥북 | RunPod 키와 모델 설정 | 없음 |
| [7](#7-맥북-전용-ssh-키-만들기) · [8](#8-runpod에-맥북-공개-키-등록) | 맥북 | SSH 키 생성 및 공개 키 등록 | 없음 |
| [9](#9-과금-없이-준비-검사) | 맥북 | 상태 조회와 오프라인 테스트 후 중단 | 없음 |
| [10](#10-유료-사용을-결정한-뒤-배포) · [11](#11-맥북에서-실제-상담-실행) | 맥북 → RunPod | GPU 시작, 첫 배포, 추론과 웹 상담 | 실행 중 발생 |
| [12](#12-사용-종료와-과금-확인) | 맥북 | Pod 중지 및 재확인 | 중지 상태 확인 |

[문제 해결](#문제-해결) · [맥북 Codex에 전달할 내용](#맥북-codex에-전달할-내용) · [기존 배포 도구 안내](scripts/rag_ml/pc_intent/RUNPOD.md)

## 1. Windows에서 코드와 안내서 푸시

Git 작업은 사용자가 직접 실행합니다. 현재 브랜치는 [interior_rag_part](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/tree/interior_rag_part)입니다.
같은 원격 브랜치에서 이어서 작업할 수 있으므로 맥북으로 옮기는 데 PR 병합은 필요 없습니다.

| Git에 담을 파일 | 역할 |
|---|---|
| [MACBOOK_RUNPOD.md](MACBOOK_RUNPOD.md) | 지금 읽고 있는 맥북 이전 안내서 |
| [runpod_pc.py](scripts/rag_ml/pc_intent/runpod_pc.py) | 상태 조회, 파일 배포, SSH 터널과 연결 검사 |
| [runpod_worker.py](scripts/rag_ml/pc_intent/runpod_worker.py) | Pod에서 기본 모델 확인과 GPU 실행 |
| [serve_intent.py](scripts/rag_ml/pc_intent/serve_intent.py) | 데스크톱과 Pod에서 공통으로 쓰는 추론 코드 |
| [test_runpod_pc.py](scripts/rag_ml/pc_intent/test_runpod_pc.py) | 오프라인 연동 테스트 |
| [RUNPOD.md](scripts/rag_ml/pc_intent/RUNPOD.md) | 배포 도구 사용법과 실행 조건 |
| [PC 평가 안내](scripts/rag_ml/pc_intent/README.md)와 관련 코드·테스트 | 검수 및 비교 보고서의 저장 경로와 확인 방법 |
| [V5 보고서 폴더](docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/) | 최종 시험과 블라인드 비교 결과 |

### 브랜치와 기존 작업 확인

```powershell
Set-Location -LiteralPath 'D:\SK_encoa\SKN35-FINAL-6TEAM'
git branch --show-current
git status --short --branch
git diff --cached --name-only
```

브랜치가 `interior_rag_part`인지 확인하세요. 다른 작업이 이미 스테이징되어 있다면 이번 커밋과 분리하세요.
아래 두 블록은 같은 PowerShell 창에서 실행하세요.

```powershell
$files = @(
    'MACBOOK_RUNPOD.md'
    'scripts/rag_ml/pc_intent/runpod_pc.py'
    'scripts/rag_ml/pc_intent/runpod_worker.py'
    'scripts/rag_ml/pc_intent/serve_intent.py'
    'scripts/rag_ml/pc_intent/test_runpod_pc.py'
    'scripts/rag_ml/pc_intent/RUNPOD.md'
    'compare_pc.py'
    'scripts/rag_ml/pc_intent/README.md'
    'scripts/rag_ml/pc_intent/blind.py'
    'scripts/rag_ml/pc_intent/test_compare_pc.py'
    'scripts/rag_ml/pc_intent/test_demo.py'
    'backend/tests/hardware_workflow/test_consultation_service.py'
    'docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/test-report.md'
    'docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/v1-final.md'
)
git add -- $files
git diff --cached --name-only
git diff --cached --check
```

위 목록에서 이번에 변경한 파일과 새 보고서가 포함됐는지 확인하세요. 먼저 커밋한 파일은 변경 목록에 다시 나오지 않습니다.
`.env`, `var/`, 키 파일이나 다른 작업이 섞여 있지 않고 마지막 검사에 오류가 없으면 진행하세요.

```powershell
git commit --only -m "PC 상담 V5 RunPod 연동과 맥북 작업 가이드 추가" -- $files
git push -u origin interior_rag_part
git log -1 --oneline
```

마지막 줄의 짧은 커밋 번호를 메모해 두면 맥북에서 같은 버전을 받았는지 확인할 수 있습니다.
푸시가 거절되면 강제 푸시하지 말고 원격 변경을 먼저 확인하세요.

## 2. Windows에서 배포 ZIP 챙기기

**맥북에서 최초 배포를 하려면 ZIP 한 개가 필요합니다.** `var/`는 Git에서 제외되므로 `git pull`로는 내려오지 않습니다.
이미 같은 배포본을 같은 RunPod 볼륨에 올린 적이 있다면 이후 `connect`에는 맥북의 ZIP이 필요하지 않습니다.

- Windows 폴더 경로는 `D:\SK_encoa\SKN35-FINAL-6TEAM\var\buildwise-pc\runpod`입니다.
- 이번 파일은 13,723,441바이트(약 13.7MB)입니다. 아래 이름을 그대로 유지하세요.

```text
pc-v5-ef13684a1ffc7f97b498933f4de563195d8f1acee4ac01a65e9d029d62c828b7.zip
```

```powershell
$zip = 'var\buildwise-pc\runpod\pc-v5-ef13684a1ffc7f97b498933f4de563195d8f1acee4ac01a65e9d029d62c828b7.zip'
Get-Item -LiteralPath $zip | Select-Object FullName, Length
Get-FileHash -LiteralPath $zip -Algorithm SHA256 | Format-List Hash
```

USB나 허용된 기기 간 직접 전송으로 맥북의 `다운로드` 폴더에 복사합니다. 압축을 풀지 마세요.
ZIP에는 V5 LoRA 어댑터, 설정, 추론 코드, 출처 안내와 검증 정보가 들어 있습니다.

| 따로 옮기지 않는 항목 | 처리 방법 |
|---|---|
| Llama 기본 모델 약 5.7GB | 첫 연결 때 Pod에서 고정 리비전을 내려받고 검증합니다. |
| `var/buildwise-interior/`, `var/buildwise-pc/intent-v1/`부터 `intent-v5/`까지 | 원문과 학습 환경은 데스크톱에 보존합니다. |
| 학습용 ZIP, 예측 기록, `resume.pt` | 재학습·학습 재개용 자료입니다. 추론 배포에 넣지 않습니다. |
| `.venv/`, `backend/.venv/`, `frontend/node_modules/` | 맥북에서 로컬 환경을 설치합니다. |
| Windows `.env` 및 SSH 개인 키 | 맥북에서 각각 설정하고 새 키를 만듭니다. |

이전 대상은 PC 상담 V5의 추론과 코드 개발입니다. 가구 모델, 원본 학습 데이터 및 상품 MySQL DB는 ZIP에 들어 있지 않습니다.
추후 모델이나 ZIP 내부 코드를 바꾸면 데스크톱에서 [다시 패키징](scripts/rag_ml/pc_intent/RUNPOD.md)하고 새 ZIP과 새 `BUILDWISE_PC_RELEASE`를 함께 사용하세요. 맥북에 원본 학습 폴더가 없을 때는 `pack`을 실행하지 마세요.

## 3. 맥북에서 코드 받기

### 기존 프로젝트가 있는 경우

VS Code에서 기존 저장소 루트를 열고 터미널을 실행하세요.

```bash
git status --short --branch
```

미커밋 작업이 있다면 안전하게 보존한 다음 진행하세요.

```bash
git fetch origin
git switch interior_rag_part
git pull --ff-only origin interior_rag_part
```

로컬 브랜치가 없어서 `git switch`가 실패하고 원격 브랜치가 있다면 아래 명령으로 로컬 브랜치를 연결하세요.

```bash
git switch --track origin/interior_rag_part
```

### 처음 받는 경우

프로젝트를 둘 상위 폴더에서 실행합니다.

```bash
git clone -b interior_rag_part https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM.git
cd SKN35-FINAL-6TEAM
```

### 공통 확인

```bash
git branch --show-current
git log -1 --oneline
ls -l MACBOOK_RUNPOD.md scripts/rag_ml/pc_intent/serve_intent.py
ls scripts/rag_ml/pc_intent/ | grep -i runpod
```

브랜치와 최신 커밋 번호를 Windows에서 메모한 값과 비교하세요. 마지막 명령에는
`RUNPOD.md`, `runpod_pc.py`, `runpod_worker.py`, `test_runpod_pc.py`가 나옵니다.

## 4. 맥북 개발 환경

```bash
uname -m
sw_vers -productVersion
uv --version
node --version
npm --version
ssh -V
```

| 항목 | 프로젝트 기준 |
|---|---|
| 맥북 | 아래 기본 설치 절차는 Apple Silicon(`arm64`), macOS 14 이상 기준 |
| Python | 백엔드 3.14, Pod의 모델 실행 환경은 별도 Python 3.12 |
| uv | 0.13 이상 |
| Node.js | 24 권장, 프런트엔드 최소 22.13 |
| MySQL | 실상품 추천·견적까지 시험할 때 8.4 권장 |
| SSH | macOS 기본 OpenSSH 사용 |

맥북에 CUDA나 NVIDIA 드라이버를 설치할 필요는 없습니다.
`uv`가 없고 Homebrew를 사용한다면 `brew install uv`로 설치합니다.
[uv 설치 방법](https://docs.astral.sh/uv/getting-started/installation/)과 [Node.js 다운로드](https://nodejs.org/en/download)를 참고하세요.

**Intel Mac(`x86_64`) 또는 이전 macOS**에서는 잠금 파일의 ONNX Runtime 호환성을 확인하세요.
기존에 정상 작동하는 가상환경은 유지하고 [DB 환경 안내](docs/database/README.md)와 [Intel Mac 테스트 안내](backend/tests/unit/README.md)를 참고하세요.
설치 실패를 해결하려고 공유 잠금 파일을 새로 만들지 마세요.

아래 명령은 저장소 루트에 `.venv`를 만듭니다. 이후 각 터미널에서 `.venv/bin/python`을 직접 사용하므로 가상환경 활성화는 생략할 수 있습니다.

```bash
export UV_PROJECT_ENVIRONMENT="$PWD/.venv"
uv sync --project backend --frozen --python 3.14
.venv/bin/python --version
.venv/bin/python -c "import dotenv, fastapi; print('백엔드 의존성 확인 완료')"
npm --prefix frontend ci
```

## 5. 배포 ZIP 복사와 무결성 검사

맥북의 `~/Downloads`에 ZIP이 있다는 전제입니다. USB에서 바로 복사한다면 원본 경로만 바꾸세요.
이미 같은 이름의 파일이 있으면 `cp -n`이 덮어쓰지 않습니다.

```bash
release=ef13684a1ffc7f97b498933f4de563195d8f1acee4ac01a65e9d029d62c828b7
zip_name="pc-v5-$release.zip"
mkdir -p var/buildwise-pc/runpod
cp -n "$HOME/Downloads/$zip_name" var/buildwise-pc/runpod/
ls -lh "var/buildwise-pc/runpod/$zip_name"
printf '%s  %s\n' "$release" "var/buildwise-pc/runpod/$zip_name" | shasum -a 256 -c -
```

마지막 줄에 **`OK`** 가 나와야 합니다. `FAILED`가 나오면 업로드하지 말고 Windows 원본과 파일명, 복사본을 대조하세요.
이 문서의 배포본을 기준으로 최종 폴더 구조는 다음과 같습니다.

```text
SKN35-FINAL-6TEAM/
├── MACBOOK_RUNPOD.md
├── .env
├── .venv/
├── backend/
├── frontend/
├── scripts/rag_ml/pc_intent/
│   ├── RUNPOD.md
│   ├── runpod_pc.py
│   ├── runpod_worker.py
│   ├── serve_intent.py
│   └── test_runpod_pc.py
└── var/buildwise-pc/runpod/
    └── pc-v5-ef13684a…zip
```

## 6. 루트 .env 설정

```bash
touch .env
chmod 600 .env
```

VS Code에서 저장소 루트의 `.env`를 엽니다. 기존 DB 설정 등은 유지하고 같은 이름의 항목은 한 번만 작성하세요.
아래 첫 줄의 등호 뒤에 실제 RunPod API 키를 입력합니다. 키를 터미널 명령이나 채팅에 붙여 넣지 마세요.

```dotenv
RUNPOD_API_KEY=
BUILDWISE_PC_RELEASE=ef13684a1ffc7f97b498933f4de563195d8f1acee4ac01a65e9d029d62c828b7
BUILDWISE_PC_PROVIDER=local-qlora
BUILDWISE_PC_EXPECTED_RUN=v5/pc-v5
RUNPOD_SSH_KEY=~/.ssh/id_ed25519_buildwise_runpod
BUILDWISE_RECORDER=off
```

- `RUNPOD_API_KEY`는 기존 계정에서 안전하게 보관 중인 키를 쓰거나 맥북용 키를 별도로 발급하세요.
  [상태 조회](https://docs.runpod.io/api-reference-v2/pods/list-pods)에는 `pods:read`,
  [SSH 서버 공개 키 확인](https://docs.runpod.io/api-reference-v2/pods/run-a-command-in-a-pod)에는 `pods:write` 권한이 필요합니다.
- 계정에 Pod가 하나라면 자동 선택됩니다. 여러 개라면 `RUNPOD_POD_ID`에 대상 Pod의 ID를 추가합니다.
- `BUILDWISE_PC_RELEASE`는 데스크톱에서 만든 **ZIP 전체의 SHA-256**입니다. 11단계의 어댑터 해시와 용도가 다릅니다.
- `RUNPOD_SSH_KEY`에는 맥북 개인 키의 **파일 경로만** 입력합니다. 7단계에서 이 경로에 키를 생성합니다.
- PC 상담 V5는 OpenAI 키 없이 실행할 수 있습니다. 가구 상담 등 다른 기능의 설정은 유지하세요.
- `.env`는 Git에서 제외됩니다. 루트 `.env.example`이나 프런트엔드에 실제 키를 넣지 마세요.
  같은 이름의 프로세스 환경변수가 있으면 파일보다 우선합니다.

### RunPod를 쓸 때도 local-qlora를 지정하는 이유

```text
맥북 브라우저        http://localhost:5173
     ↓ Vite가 /api 요청 전달
맥북 FastAPI        http://127.0.0.1:8000
     ↓ 기존 PC 상담 모델 호출
맥북 루프백         127.0.0.1:18762
     ↓ SSH 터널
RunPod 루프백       127.0.0.1:18762
     ↓ CUDA GPU
Llama 3.1 8B Instruct NF4 + PC 상담 V5 LoRA
```

백엔드는 기존 로컬 주소를 호출하고 SSH 터널이 요청을 GPU로 전달합니다. 의도와 조건 추출에 V5 어댑터를 사용하고
답변과 설계에는 어댑터를 끈 기본 모델을 사용합니다. 백엔드는 터널과 같은 맥북 호스트에서 실행하세요.
Docker 컨테이너의 `127.0.0.1`은 맥북 호스트의 주소와 다릅니다.

## 7. 맥북 전용 SSH 키 만들기

Windows에서 등록한 키는 보존합니다. 맥북에서는 새 키 쌍을 만들거나 이 맥북에 이미 만든 전용 키를 사용합니다.

### 기존 파일 확인과 생성

아래 블록은 개인 키나 공개 키가 하나라도 있으면 생성을 건너뜁니다.

```bash
mkdir -p "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
ls -la "$HOME/.ssh"
key_file="$HOME/.ssh/id_ed25519_buildwise_runpod"
if [ -e "$key_file" ] || [ -e "$key_file.pub" ]; then
  echo "기존 키 파일을 확인하세요. 덮어쓰지 않았습니다."
else
  ssh-keygen -t ed25519 -C "buildwise-runpod-macbook" -f "$key_file"
fi
```

새로 만드는 경우 `Enter passphrase`가 나오면 개인 키를 보호할 암호를 입력하고 다음 질문에 한 번 더 입력합니다.
입력한 문자는 화면에 표시되지 않습니다. 이 암호는 맥북에서 SSH 개인 키를 열 때 사용합니다.

| 파일 | 용도 |
|---|---|
| `~/.ssh/id_ed25519_buildwise_runpod` | 개인 키. 맥북에만 보관하고 업로드하거나 공유하지 않습니다. |
| `~/.ssh/id_ed25519_buildwise_runpod.pub` | 공개 키. RunPod 계정에 이 파일의 한 줄을 등록합니다. |

개인 키만 있고 공개 키가 없으면 아래 명령으로 공개 키를 복구할 수 있습니다. 공개 키만 있다면 개인 키는 복구할 수 없습니다.
그 경우 다른 이름으로 새 쌍을 만들고 `.env` 및 이후 명령의 경로도 함께 바꾸세요.

```bash
key_file="$HOME/.ssh/id_ed25519_buildwise_runpod"
if [ -f "$key_file" ] && [ ! -e "$key_file.pub" ]; then
  ssh-keygen -y -f "$key_file" > "$key_file.pub"
fi
```

### 권한 설정과 공개 키 복사

```bash
chmod 600 ~/.ssh/id_ed25519_buildwise_runpod
chmod 644 ~/.ssh/id_ed25519_buildwise_runpod.pub
ssh-keygen -lf ~/.ssh/id_ed25519_buildwise_runpod.pub
cat ~/.ssh/id_ed25519_buildwise_runpod.pub
pbcopy < ~/.ssh/id_ed25519_buildwise_runpod.pub
```

`ssh-keygen -lf`는 비교용 지문을 보여 줍니다. 마지막 명령은 `ssh-ed25519`로 시작하는 공개 키 한 줄을 클립보드에 복사합니다.

## 8. RunPod에 맥북 공개 키 등록

Pod를 켜지 않고 계정에서 등록할 수 있습니다.

1. Windows에서 사용한 계정으로 [RunPod Credentials](https://console.runpod.io/user/credentials)에 로그인합니다.
2. **SSH Public Keys** 탭을 선택합니다. 같은 공개 키가 이미 등록되어 있으면 중복 등록을 생략합니다.
3. **Add SSH Key**를 선택합니다.
4. 이름 칸에 `buildwise-runpod-macbook`을 입력합니다.
5. 공개 키 칸에 `⌘ + V`로 7단계에서 복사한 **`.pub` 한 줄**을 붙여 넣습니다. 앞부분이 `ssh-ed25519`인지 확인합니다.
6. **Save** 또는 **Add**로 저장합니다. 기존 키는 그대로 두고 새 항목이 보이는지 확인합니다.
7. 필요하면 아래 명령으로 맥북 키 지문을 다시 확인합니다.

```bash
ssh-keygen -lf ~/.ssh/id_ed25519_buildwise_runpod.pub
```

Windows 작업 당시 기존 키와 `buildwise-runpod-windows` 두 개가 등록되어 있었습니다. 다른 변경이 없다면 맥북 키를 추가한 뒤 세 개가 됩니다.
[RunPod의 키 등록 안내](https://docs.runpod.io/get-started/credentials)에 따라 계정 등록을 먼저 마칩니다.
기존 Pod에 실제로 접속되는지는 10단계에서 확인합니다. 준비 중에는 Pod의 `PUBLIC_KEY`를 직접 수정하지 마세요.
[Pod 환경변수 변경](https://docs.runpod.io/pods/templates/environment-variables)은 재시작과 임시 디스크 데이터 손실을 일으킬 수 있습니다.

## 9. 과금 없이 준비 검사

### API 키와 Pod 상태

```bash
.venv/bin/python -B scripts/rag_ml/pc_intent/runpod_pc.py status
```

이 명령은 상태만 조회합니다. Windows에서 마지막으로 확인한 대상은 다음과 같습니다.

```text
EXITED NVIDIA GeForce RTX 4090 EUR-IS-2
```

`EXITED`는 중지 상태입니다. GPU와 데이터센터도 확인하세요. `RUNNING`이면 이미 실행 중이므로 콘솔에서 사용 주체와 과금 상태를 확인하세요.
조회 성공만으로 SSH 인증이나 모델 추론이 확인되지는 않습니다.

### SSH 설정 확인

```bash
ssh -G -F none -o IdentitiesOnly=yes \
  -i ~/.ssh/id_ed25519_buildwise_runpod root@localhost | grep '^identityfile '
```

`ssh -G`는 연결을 열지 않고 적용할 설정만 표시합니다.
`identityfile`에 맥북의 `id_ed25519_buildwise_runpod` 경로가 표시되는지 확인합니다.

### 연동 테스트와 화면 입력 검사

```bash
.venv/bin/python -B -m unittest discover -s scripts/rag_ml/pc_intent -p 'test_runpod_pc.py'
PYTHONPATH=backend .venv/bin/python -B scripts/rag_ml/pc_intent/demo.py --check
```

현재 연동 테스트는 8개이고 마지막에 `OK`가 나와야 합니다. 화면 검사는 설문 입력 6건과 가상 대화 4건의 발화 10개를 검사합니다.
화면 검사에는 Node.js와 프런트엔드 의존성이 필요합니다. 두 검사 모두 GPU와 상품 DB 없이 실행할 수 있습니다.

### 준비 완료 체크리스트

- [ ] Windows에서 코드와 문서 6개를 푸시하고 최신 커밋을 확인했다.
- [ ] 맥북에서 `interior_rag_part`의 같은 커밋을 받았다.
- [ ] Python 환경과 프런트엔드 의존성을 설치했다.
- [ ] 첫 배포용 ZIP을 옮겼고 `shasum` 검사 결과가 `OK`다.
- [ ] 루트 `.env`에 API 키, 모델 설정과 맥북 개인 키 경로를 넣었다.
- [ ] 맥북 전용 SSH 키를 만들고 RunPod 계정에 공개 키를 등록했다.
- [ ] `status`가 대상 Pod의 `EXITED`를 표시한다.
- [ ] SSH 경로, 오프라인 테스트 8개, 화면 입력 검사를 확인했다.

> **지금은 여기서 멈추세요.** 무과금 준비가 끝났습니다. 맥북에서 계속 개발한다면 [Codex 인계 문구](#맥북-codex에-전달할-내용)를 사용하세요.
> 다음 단계는 GPU 비용을 지불하고 실제 모델을 실행할 때만 진행합니다.

## 맥북에서 가구 기본 모델 실행

가구 상담은 기존 판매점 DB와 BGE-M3 검색 색인을 유지하고, 답변과 추천 의도 분류에 추가 학습 없이 Qwen3.5-4B를 사용합니다.
이 작업은 PC V5와 독립적입니다. RunPod를 켜거나 PC 배포 ZIP을 열 필요가 없습니다.

Intel 맥북에서 확인한 실행기는 [llama.cpp b13065 macOS x64](https://github.com/ggml-org/llama.cpp/releases/tag/b13065)이며,
가중치는 [ggml-org의 Qwen3.5-4B Q4_K_M](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/blob/8d43d974efc48399cb58957ad49c8b26bf5a109c/Qwen3.5-4B-Q4_K_M.gguf)입니다.
두 파일은 Git에서 제외되는 `var/buildwise-interior/local-base/`에 둡니다. 실행기 압축을 풀면 아래 경로가 생깁니다.

루트 `.env`에서 다음 두 항목만 설정합니다. 모델 이름은 실행기의 `--alias`와 일치해야 합니다.

```dotenv
BUILDWISE_INTERIOR_GENERATOR=local-base
BUILDWISE_INTERIOR_MODEL=Qwen3.5-4B
```

첫 번째 터미널에서 저장소 루트를 기준으로 실행하고, 모델이 로드될 때까지 기다립니다.

```sh
cd var/buildwise-interior/local-base
./llama-b13065/llama-server -m Qwen3.5-4B-Q4_K_M.gguf --alias Qwen3.5-4B \
  --host 127.0.0.1 --port 18761 --ctx-size 8192 --parallel 1 --threads 4 \
  --cache-ram 0 --reasoning off --no-ui --cors-origins localhost --no-slots --no-context-shift
```

두 번째 터미널에서 아래처럼 확인합니다. 가상 질문으로 판매점 자료를 조회하며 로그인이나 상담 기록 저장은 하지 않습니다.

```sh
curl -fsS http://127.0.0.1:18761/health
PYTHONPATH=backend .venv/bin/python -B -m app.domains.interior.consultation consult \
  -q "방은 320×400cm이고 예산 50만원으로 침대랑 책상을 맞춰줘."
```

웹에서는 [기존 백엔드와 프런트엔드](README.md#pc-상담-실행)를 실행한 뒤 인테리어 판매점에 로그인합니다.
로그인한 웹 상담은 DB에 기록됩니다. CPU에서는 요청 한 건에 수 분이 걸릴 수 있습니다.
종료할 때 첫 창에서 `Ctrl+C`를 누릅니다. 모델이 중단되면 가구 모델 요청은 오류를 반환하고 외부 생성 API로 전환하지 않습니다.
기존 공통 상담 설정을 사용하려면 가구 전용 두 항목을 제거하고 백엔드를 다시 실행합니다.
기존 가구 어댑터 실험은 [local-qlora 실행법](scripts/rag_ml/interior_sft/README.md#가구-api에서-사용)을 사용합니다. 두 실행기가 같은 포트를 사용하므로 하나만 실행합니다.

## 요청이 있을 때만 GPU 사용

배포 링크 → EC2 백엔드와 기존 판매점 DB·RAG → RunPod Serverless 대기열 → GPU 한 대.
PC는 같은 Llama 3.1 8B에서 V5가 의도·조건을 추출하고 V12가 고객에게 보일 상담 본문을 생성합니다. 기본 모델은 문서 필요 여부, 인용 선택과 설계 등 구조화 출력을 담당합니다. DB 조회, RAG 검색, 가격 계산, 인용 검증은 기존 백엔드가 처리합니다.
가구는 별도 학습 없이 [Qwen3.5-9B Q4_K_M](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF)으로 의도를 분류하고 답변합니다.
두 모델은 한 이미지에 담고 워커가 요청받은 모델만 처음에 로드합니다. 다음에 다른 모델을 쓰면 같은 워커에 추가로 로드합니다.
맥북, SSH 터널, 기존 일반 Pod를 운영 중에 켜 둘 필요가 없습니다.

### 맥북에서 오프라인 검사까지

이 블록은 이미지 업로드, 엔드포인트 생성, GPU 과금을 시작하지 않습니다. Docker Desktop에서 로컬 Linux 빌더를 사용합니다.
일반 저장소 루트나 홈 디렉터리를 Docker 빌드 컨텍스트로 지정하지 마세요. 이미지에는 회사 어댑터가 들어가므로 비공개로 관리합니다.

```sh
# 첫 준비 때만 공개 배포처에서 약 11.6GB 다운로드. 기존 파일이 다르면 덮어쓰지 않고 중단합니다.
.venv/bin/python -B scripts/runpod/prepare.py --download
# 이후에는 아래 명령으로 파일 무결성을 다시 검사합니다.
.venv/bin/python -B scripts/runpod/prepare.py
.venv/bin/python -B -m unittest discover -s scripts/runpod -p 'test_*.py'
docker build --platform linux/amd64 --build-context assets=var/buildwise-serverless \
  -t buildwise-inference:pc-v5-qwen35-9b scripts/runpod
docker run --rm -i --network none --entrypoint python buildwise-inference:pc-v5-qwen35-9b \
  -u - < scripts/runpod/check_image.py
```

마지막 검사는 CPU로 PC 파일과 양쪽 한국어 토크나이저, 가구 모델 서버 로딩까지 확인합니다. CUDA 추론과 두 모델을 함께 올렸을 때의 VRAM은 실제 GPU에서 확인합니다.
기존 맥북용 가구 4B 설정은 그대로 둡니다. 아래 운영용 변수는 맥북에 넣지 않습니다.

### V12 상담 이미지 준비

위 V5 로컬 이미지가 있으면 그 이미지에서 시작합니다. PC 의도 모델과 인테리어 모델은 유지합니다. 빌드에는 현재 추론 코드 두 파일과 검증한 V12 어댑터 두 파일만 추가합니다. 원본 ZIP은 수정하지 않습니다. 명령은 저장소 루트에서 실행합니다.

```sh
docker build --pull=false --platform linux/amd64 --network none \
  --build-context pc=scripts/rag_ml/pc_intent \
  --build-context reply=var/buildwise-pc/reply-v12/v12/adapter \
  -f scripts/runpod/Dockerfile.v12 -t buildwise-inference:pc-v5-v12-qwen35-9b scripts/runpod
docker run --rm -i --network none --entrypoint python buildwise-inference:pc-v5-v12-qwen35-9b \
  -B -u - --require-v12 < scripts/runpod/check_image.py
```

CPU 검사는 어댑터 해시와 리비전, 실제 LoRA 가중치 장착, 활성 어댑터 전환과 복귀를 확인합니다. 전체 모델이 생성한 상담 내용이나 응답 시간은 CUDA에서 측정해야 합니다. 이 단계에는 이미지 푸시나 RunPod 호출이 없습니다.

### 유료 전환 전 준비와 설정

1. 회사 가중치와 상담 입력의 허용 보관 장소, 처리 지역, [AI Hub 이용 범위](https://aihub.or.kr/intrcn/guid/usagepolicy.do), 모델 라이선스와 고지 의무를 확인합니다.
   조회한 회사 자료와 질문 일부가 GPU 사업자에게 전달됩니다. 연락처 마스킹으로 모든 개인정보가 제거되지는 않습니다. 지역 제한이 있다면 엔드포인트의 `dataCenterIds`에 승인된 리전만 지정합니다.
2. 공개 웹 요청이 과금을 일으킬 수 있습니다. 먼저 테스트 접근을 제한하고, 운영 프록시에서 사용자별 요청 빈도와 동시 요청을 제한합니다. 비용 알림과 잔액을 확인합니다.
3. 승인 후에만 이미지를 비공개 레지스트리에 올리고 변경 불가 태그와 다이제스트를 기록합니다. [RunPod 자격 증명](https://docs.runpod.io/get-started/credentials)에서 해당 저장소 읽기 전용 인증을 연결합니다. SSH 개인 키, 계정 관리 키, DB 비밀번호는 GPU에 넣지 않습니다.
4. [엔드포인트 예시](scripts/runpod/endpoint.example.json)는 [REST v2 형식](https://docs.runpod.io/api-reference-v2/serverless/create-a-serverless-endpoint)입니다. `image`와 `registry`는 실제 비공개 이미지 경로 및 등록된 자격 증명 ID로 교체합니다. 이 파일 자체는 실행되지 않습니다.

| 콘솔 설정 | 처음 사용할 값 |
|---|---|
| 유형 | Serverless, Queue, Flex |
| GPU | ADA_24 한 장, CUDA 12.8 이상, 초기 디스크 40GB |
| Active workers / Max workers | 0 / 1 |
| Idle timeout | 5초 |
| Scaling | Queue delay 0.5초 |
| Execution timeout | 180초 |
| FlashBoot | 초기에는 끔 |

한 번에 한 작업만 처리하므로 다른 요청은 대기합니다. 상담 한 턴에 의도 분류, 답변 생성, 검증 후 재생성 등 여러 작업이 필요할 수 있습니다.
[GPU 요금](https://docs.runpod.io/serverless/pricing)은 시작, 실행, 유휴 대기 동안 발생합니다. 5초는 마지막 작업 뒤 대기 설정이며 실제 종료 시각을 보장하지 않습니다.
기존 [중지된 Pod의 저장 비용](https://docs.runpod.io/pods/manage-pods)과 레지스트리 보관료는 별도입니다.
[장기 미사용 정책](https://docs.runpod.io/serverless/endpoints/endpoint-configurations)에 따라 14일이 지나 최대 워커가 0이 되면 사용 전에 콘솔에서 다시 1로 올립니다. 주기적인 추론 요청은 보내지 않습니다.

### EC2에 연결하고 검증하기

[배포 절차](scripts/deploy-ec2-ci.sh)는 `main`의 CI 통과를 확인합니다. [백엔드와 검색 색인](scripts/deploy-ec2.sh)이 반영된 뒤, V12 비공개 이미지의 다이제스트를 기존 Serverless 엔드포인트에 지정하고 EC2 전용 비밀 설정에서 답변 버전을 활성화합니다. 이미 설정된 값은 유지하고 빈 두 값은 해당 엔드포인트 ID와 그 엔드포인트만 호출 가능한 Restricted 키로 채웁니다. 소스나 프런트엔드에는 넣지 않습니다.

```dotenv
BUILDWISE_PC_PROVIDER=local-qlora
BUILDWISE_PC_EXPECTED_RUN=v5/pc-v5
BUILDWISE_PC_REPLY_RUN=v12/pc-v12
BUILDWISE_INTERIOR_GENERATOR=local-base
BUILDWISE_INTERIOR_MODEL=Qwen3.5-9B
BUILDWISE_RUNPOD_ENDPOINT_ID=
BUILDWISE_RUNPOD_INFERENCE_KEY=
```

- `BUILDWISE_PC_EXPECTED_RUN`은 V5로 유지합니다. EC2의 `BUILDWISE_PC_REPLY_RUN`은 상담 본문에만 적용합니다. V12를 요청했는데 이전 워커가 V5 식별자를 돌려주면 응답을 거절합니다. 이전 경로로 복구하려면 먼저 EC2의 답변 변수를 해제하고 백엔드를 재시작한 뒤 필요하면 기존 이미지 다이제스트로 복원합니다.
- 두 RunPod 변수가 모두 비어 있으면 같은 호스트의 루프백 서버를 사용합니다. 하나만 설정했거나 버전이 다르면 원격 추론을 차단합니다. EC2의 추론 키에는 해당 엔드포인트의 [작업 제출과 상태 조회](https://docs.runpod.io/serverless/endpoints/operation-reference) 권한이 필요합니다.
- EC2는 추론 작업마다 `POST /run`을 한 번 보내고, 대기 또는 실행 중이면 같은 작업 ID로 `GET /status/{id}`를 조회합니다. 제출 전 연결 실패와 일시적인 상태 조회 장애는 연속 최대 3회 재시도합니다. POST 전송 중 연결이 끊겨 ID를 받지 못하면 중복 과금을 피하기 위해 재제출하지 않습니다. 외부 생성 API로 우회하지 않습니다.
- 제출부터 260초 동안 다음 조회를 시작할 수 있습니다. 제출 연결 제한은 최대 270초, 개별 상태 조회 제한은 10초, 프록시 제한은 300초입니다. [작업 수명](https://docs.runpod.io/serverless/endpoints/send-requests)은 기존 450초(대기 260초, 실행 180초, 전송 여유 10초)를 유지합니다. 화면에서 대기가 끝나도 작업은 계속 실행되고 과금될 수 있으므로 같은 작업을 다시 제출하거나 워커를 강제로 끄지 마세요.
- 장애가 발생하면 EC2에서 `journalctl -u buildwise.service --since "10 minutes ago" --grep "RunPod target="`으로 연결·제출·조회·결과 검증 단계, HTTP 코드, 작업 상태, 오류 유형, 소요 시간을 확인합니다. 상담 내용과 키는 기록하지 않습니다.
- 기존 설정을 보관하고 백엔드 서비스를 재시작합니다. API 상태, DB, [EC2 검색 색인](docs/database/qdrant-ec2.md)을 먼저 확인합니다. 일반 상태 조회가 GPU를 켜지 않는지 확인합니다.
- **유료 시험**은 승인 후 가상 계정으로 일반 상담 화면에서 진행합니다. `/?demo`와 서버가 직접 계산하는 단순 잔액 질문만으로는 V12 호출을 확인할 수 없습니다. 새 PC 상담에서 “ThinkPad T14 Gen 4 인텔 모델 RAM 슬롯은 몇 개예요?”를 묻고 제조사 출처와 답변을 대조합니다. 백엔드에서 `app.domains.hardware.pc_consultation.intent`의 INFO 로그를 켜면 `PC 상담 본문 수신 model=v12/pc-v12`로 모델을 확인할 수 있습니다. 이 기록은 버전과 JSON 형식 확인 시 남습니다. 인용 검증을 통과해 화면에 전달됐는지는 별도로 확인합니다.
- 별도 상담에서 “게임용 본체를 150만 원에 맞춰줘”, 인테리어에서 “방은 320×400cm이고 예산 50만원으로 침대랑 책상을 맞춰줘”를 보냅니다. PC 의도와 추천, 가구 단가·합계·출처를 확인하고 두 모델 동시 적재 시 VRAM, 첫 요청과 후속 요청 시간, 대기열 오류를 기록합니다.
- 평소와 시험 종료 후에는 최소 0대, 최대 1대, 유휴 5초를 그대로 유지합니다. 마지막 응답 뒤에는 [워커가 자동으로 중지](https://docs.runpod.io/serverless/workers/overview)됩니다. 최대치를 바로 0으로 내리면 다음 작업을 조회하던 워커가 410을 받거나 실행 중이던 작업의 결과 전송이 404로 실패할 수 있습니다.
- **전체 점검으로 상담을 중단할 때만** 먼저 모든 발신처의 신규 요청을 차단하고 진행 중인 상담 턴을 마칩니다. 아래 확인과 설정 변경은 원자적이지 않으므로 점검이 끝날 때까지 차단을 유지하세요. 루트 `.env`의 관리용 `RUNPOD_API_KEY`를 사용하며 EC2의 추론 키는 변경하지 않습니다.

  ```sh
  # 기본 동작은 읽기 전용입니다. 유휴 간격을 두고 작업과 워커 상태를 두 번 확인합니다.
  .venv/bin/python -B scripts/runpod/pause_endpoint.py "$BUILDWISE_RUNPOD_ENDPOINT_ID"
  # 신규 요청 차단 후 전체 중지가 필요할 때만 같은 검사를 거쳐 최대치를 0으로 변경합니다.
  .venv/bin/python -B scripts/runpod/pause_endpoint.py "$BUILDWISE_RUNPOD_ENDPOINT_ID" --pause
  ```

  점검 후 최대치를 1로 복구하고 엔드포인트 상태를 확인한 뒤 신규 요청을 허용합니다. 키 노출이 의심되면 해당 키를 폐기합니다.

아래 10~12단계는 기존 일반 Pod로 PC만 수동 시험할 때 사용합니다. Serverless 운영에서는 건너뜁니다.

---

## 10. 유료 사용을 결정한 뒤 배포

### 시작 직전 확인

- Windows에서 확인했던 시간당 표시 단가는 **US$0.89**였습니다. 요금은 바뀔 수 있으므로 시작 직전 콘솔의 실제 요금과 예상 사용 시간을 확인하세요. 종료 알림을 설정하면 도움이 됩니다.
- 대상은 유럽 리전 `EUR-IS-2`의 RTX 4090입니다. AI Hub 102는 한국지능정보사회진흥원 사업 결과입니다.
  [AI Hub 이용정책](https://aihub.or.kr/intrcn/guid/usagepolicy.do)과 승인 범위에 따라 가중치의 해외 보관 및 상담 입력 전송이 허용되는지 확인하세요.
  AI Hub 원문, 평가 문항, 기존 학습 ZIP은 올리지 않습니다. 가상 상담으로만 시험하세요.
- [직접 SSH](https://docs.runpod.io/pods/configuration/use-ssh)에 필요한 공개 IP, `22/tcp`, CUDA BF16 지원 GPU, Python 3.12와 CUDA PyTorch가 준비돼 있어야 합니다.
  `18762`를 인터넷에 공개할 필요는 없습니다.
- [영구 볼륨](https://docs.runpod.io/pods/storage/types)이 `/workspace`에 연결돼 있어야 합니다. 기본 모델용으로 볼륨과 임시 디스크 각각 6GB 이상에 환경 설치 여유 공간이 필요합니다.
- 세 터미널 모두 프로젝트 루트에서 엽니다. 기존 로컬 모델이나 다른 SSH 터널이 `18762`를 사용하고 있다면 어떤 프로세스인지 먼저 확인하세요.

### 터미널 1에서 Pod 시작 상태 확인

[RunPod Pods](https://console.runpod.io/pods)에서 대상 Pod를 선택하고 직접 시작합니다.
도구에는 Pod 생성·시작·종료·삭제 기능이 없습니다.

```bash
.venv/bin/python -B scripts/rag_ml/pc_intent/runpod_pc.py status
```

대상이 맞고 `RUNNING`이 표시되면 계속 진행합니다. SSH 주소가 아직 준비되지 않았다면 콘솔의 **Connect** 탭에서 직접 SSH 연결 정보가 표시될 때까지 기다리세요.

### 같은 볼륨에 같은 ZIP을 처음 올릴 때만 실행

```bash
.venv/bin/python -B scripts/rag_ml/pc_intent/runpod_pc.py deploy
```

업로드 대상은 `/workspace/buildwise-pc/<ZIP의 SHA256>.zip`입니다.
`Verified`와 5단계의 해시가 표시되면 저장된 파일이 일치합니다. 기존 파일의 내용이 다르면 덮어쓰지 않습니다.
배포 후 같은 볼륨을 다시 사용할 때는 바로 다음 연결 단계로 넘어갑니다.

### 터미널 1에서 모델 실행과 터널 유지

```bash
.venv/bin/python -B scripts/rag_ml/pc_intent/runpod_pc.py connect
```

도구가 공식 API로 SSH 서버의 ED25519 공개 키를 확인하고 SSH 터널을 엽니다. Pod에서 ZIP을 다시 검증하고 임시 Python 환경에 모델 패키지를 설치합니다.
첫 연결에서는 [고정된 Llama 3.1 8B Instruct NF4 배포본](https://huggingface.co/unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit/tree/f15c379fb32bb402fa06a7ae9aecb1febf4b79ec)을 내려받습니다.
파일별 체크섬과 어댑터를 확인한 뒤 GPU에 올립니다. 다음 연결에서는 볼륨에 있는 기본 모델을 검증해 재사용합니다.

아래 문구가 나오면 **터미널 1을 열어 둡니다.**

```text
Ready on 127.0.0.1:18762
```

## 11. 맥북에서 실제 상담 실행

| 터미널 | 역할 | 주소 |
|---|---|---|
| 1 | RunPod 추론 서버와 SSH 터널 유지 | `127.0.0.1:18762` |
| 2 | 가상 질문으로 검사 후 FastAPI 실행 | `127.0.0.1:8000` |
| 3 | React 화면 실행 | `localhost:5173` |

### 터미널 2에서 실제 추론 검사

```bash
.venv/bin/python -B scripts/rag_ml/pc_intent/runpod_pc.py probe
```

가상 질문 한 건으로 모델이 응답하는지, 호출 전후에 같은 모델이 연결돼 있는지 검사합니다.
출력에서 실행 이름과 어댑터 SHA-256을 각각 아래 값과 비교하세요. 마지막에 분류된 의도가 나옵니다.

```text
v5/pc-v5
65ee538a90e44190d6e1feb48946722033a14e535a9a59efd4c3da6eb8eb1ff3
```

이 값은 **어댑터 가중치**의 해시입니다. `.env`에 넣은 **ZIP 전체**의 해시와 다릅니다.
다른 로컬 워커가 같은 포트를 쓰면 그 워커가 응답할 수도 있으므로 터미널 1의 준비 문구도 확인하세요.

### 터미널 2에서 백엔드 실행

```bash
.venv/bin/python -B -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

[API 문서](http://127.0.0.1:8000/docs)에서 실행 상태를 확인할 수 있습니다.
기본 Vite 프록시가 사용하는 포트는 `8000`입니다. 별도의 고객 화면 검수기 예시에서 사용하는 `18764`와 구분하세요.

### 터미널 3에서 프런트엔드 실행

```bash
npm --prefix frontend run dev
```

[PC 상담 화면](http://localhost:5173)에서 **개인용**을 선택하고 “150만 원 안에서 게임용 PC 맞춰줘”처럼 가상의 질문을 입력하세요.

실제 상품 조회, 추천, 검증과 견적에는 맥북의 MySQL 상품 DB와 로컬 RAG 자료가 필요합니다.
`probe`는 모델만 확인합니다. [PC 상담 실행 안내](README.md#pc-상담-실행)와 [상품 DB 설정 및 적재 절차](docs/database/README.md)를 참고하세요.
이미 DB를 구성했다면 아래 명령으로 읽기 전용 연결 검사를 할 수 있습니다.

```bash
PYTHONPATH=backend .venv/bin/python -B -m app.db.schema
```

## 12. 사용 종료와 과금 확인

1. 터미널 3에서 `Ctrl + C`로 프런트엔드를 종료합니다.
2. 터미널 2에서 `Ctrl + C`로 백엔드를 종료합니다.
3. 터미널 1에서 `Ctrl + C`로 모델 연결과 터널을 종료합니다.
4. **[RunPod 콘솔](https://console.runpod.io/pods)에서 해당 Pod의 Stop을 누릅니다.** 보관 중인 Pod를 삭제하는 Terminate와 구분하세요.
5. 아래 명령을 다시 실행해 `EXITED`를 확인합니다.

```bash
.venv/bin/python -B scripts/rag_ml/pc_intent/runpod_pc.py status
```

**터미널을 닫거나 맥북을 덮어도 GPU가 계속 실행될 수 있습니다.** 모델 설치나 SSH 연결에 실패해서 중단한 경우에도 콘솔에서 중지하세요.
GPU를 중지해도 영구 저장소 요금은 별도로 적용될 수 있습니다.

## 문제 해결

| 증상 | 확인할 내용 |
|---|---|
| `git pull --ff-only`가 실패함 | 맥북에 별도 커밋이 있는지 `git status`로 확인하세요. 변경을 보존하고 팀과 동기화 방법을 정하세요. |
| `ModuleNotFoundError` | 저장소 루트 및 `.venv/bin/python` 경로와 4단계 설치 결과를 확인하세요. |
| `status`에서 HTTP 401 또는 403 | 루트 `.env`, 사용 중인 계정, API 키 만료 여부와 `pods:read` 권한을 확인하세요. |
| `status`는 되는데 `deploy` 또는 `connect`에서 403 | SSH 서버 공개 키 확인에 필요한 `pods:write` 권한을 확인하세요. |
| `Permission denied (publickey)` | 맥북의 공개 키 등록 여부, 개인 키 경로와 권한, 대상 계정 및 직접 SSH 정보를 확인하세요. 개인 키를 업로드하지 마세요. |
| ZIP을 찾지 못함 또는 SHA-256 오류 | ZIP 이름, 5단계 경로, 6단계 배포 해시를 대조하세요. 원본을 보존하고 손상된 복사본은 사용하지 마세요. |
| 포트 충돌 | `lsof -nP -iTCP:18762 -sTCP:LISTEN`으로 기존 서버 또는 터널을 확인하세요. |
| 모델은 응답하지만 상품이나 견적이 나오지 않음 | MySQL 연결, 부품 데이터 적재와 RAG 검색 환경을 따로 확인하세요. |

## 맥북 Codex에 전달할 내용

맥북에서 새 대화를 시작할 때 아래 문구를 붙여 넣으세요. 준비하지 못한 단계가 있으면 함께 알려 주세요.

```text
BUILDWISE 프로젝트의 PC 상담 모델 개발을 이어서 진행해 줘.
작업 브랜치는 interior_rag_part야. Git 명령과 GitHub 쓰기는 내가 직접 할게.

Windows 데스크톱에서 Llama 3.1 8B Instruct NF4 기반 PC 상담 V5 QLoRA 학습을 완료했어.
학습 데이터는 10,567건이고 실행 이름은 v5/pc-v5야.
최종 시험 164건과 V1·V5 블라인드 비교 42건은 완료했어. 공유 보고서는 docs/김경민/파인튜닝데이터/상담평가/PC/<버전>/<실행명>/에 저장하고 원본 예측과 로그는 var/에 보관해 줘.
기존 RunPod RTX 4090과 SSH 터널을 사용해 맥북에서 모델을 호출하는 코드를 준비했어.

먼저 다음 파일을 읽어 줘.
- AGENTS.md
- MACBOOK_RUNPOD.md
- scripts/rag_ml/pc_intent/RUNPOD.md
- scripts/rag_ml/pc_intent/README.md
- docs/김경민/파인튜닝데이터/상담평가/PC/v5/pc-v5/test-report.md
- scripts/rag_ml/pc_intent/runpod_pc.py
- scripts/rag_ml/pc_intent/runpod_worker.py
- scripts/rag_ml/pc_intent/serve_intent.py

모델 배포 ZIP의 예정 위치는 var/buildwise-pc/runpod/야.
루트 .env에 RunPod API 키, 모델 버전, SSH 개인 키 경로가 설정됐는지 확인해 줘.
API 키와 개인 키의 실제 내용은 출력하지 마.

개발 환경, 모델 ZIP 무결성, SSH 키 설정, RunPod 상태, 맥북의 DB와 RAG 환경을 확인해 줘.
GPU는 시작하지 말고, 유료 작업이나 모델 업로드도 진행하지 마.
```
