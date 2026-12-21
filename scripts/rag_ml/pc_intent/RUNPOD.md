# PC 상담 V5를 맥북에서 RunPod로 사용하기

데스크톱에서 만든 V5 어댑터를 한 번 배포하면 맥북에서는 학습 폴더 없이 접속할 수 있다.
맥북의 백엔드가 SSH 터널을 통해 Pod의 모델을 호출한다. 가구 모델과 OpenAI 설정은 그대로 둔다.
모든 명령은 저장소 루트에서 실행한다.

## 과금 없이 준비

1. 두 기기에 [runpod_pc.py](runpod_pc.py)가 있어야 한다. 아직 브랜치에 반영하기 전이라면
   같은 브랜치의 맥북 작업 폴더에 이 파일을 같은 경로로 복사한다. 맥북에서 배포까지 하려면
   아래 ZIP도 같은 상대 경로로 직접 옮긴다. 다른 기기에서 배포했다면 ZIP은 필요 없다.
2. 각 기기의 루트 `.env`에 `RUNPOD_API_KEY`를 설정한다. 키를 채팅, Git, ZIP, 프런트엔드에 넣지 않는다.
   선택한 Pod가 여러 개 중 하나라면 `RUNPOD_POD_ID`도 설정한다. 한 개만 있으면 자동으로 선택한다.
3. 데스크톱에서 아래 첫 명령으로 파일을 만든다. 이미 만든 ZIP을 사용한다면 다시 만들 필요가 없다.
   두 번째 명령은 키로 Pod 상태만 조회한다. 두 명령 모두 Pod를 켜지 않는다.

```sh
uv run --project backend --frozen python -B scripts/rag_ml/pc_intent/runpod_pc.py pack
uv run --project backend --frozen python -B scripts/rag_ml/pc_intent/runpod_pc.py status
```

`pack`은 V5 분할, 학습 지침, 완료 스텝, 어댑터 해시를 확인한다. 결과는
`var/buildwise-pc/runpod/pc-v5-<SHA256>.zip`이다. 출력된 `BUILDWISE_PC_RELEASE=...` 한 줄을
배포 및 접속 기기의 루트 `.env`에 복사한다. 이 값은 ZIP의 SHA-256이다.
학습 원문, 사용자 대화, 예측, 체크포인트, 기본 가중치와 비밀값은 묶지 않는다.

## Pod를 켜기 전 확인

- [직접 SSH 연결](https://docs.runpod.io/pods/configuration/use-ssh)에 필요한 공개 IP와 `22/tcp`,
  Pod에서 허용한 각 기기의 SSH 공개 키가 필요하다. API 키가 SSH 개인 키를 대신하지 않는다.
  기본 키가 아닌 경우 `RUNPOD_SSH_KEY=~/.ssh/키파일명`으로 개인 키 **경로**만 지정한다.
  개인 키는 해당 기기에 보관한다. 클라이언트는 사용자 SSH 설정 파일을 읽지 않는다.
- 키에 Pod 조회와 [명령 실행 권한](https://docs.runpod.io/api-reference-v2/pods/run-a-command-in-a-pod)
  (`pods:write`)이 필요하다. 배포와 접속 시 공식 API로 서버의 ED25519 공개 키만 읽어 SSH 연결을 검증한다.
  키를 확인할 수 없으면 중단한다. 공개 HTTP 추론 포트를 만들지 않는다.
- 대상은 CUDA BF16을 지원하는 GPU, Python 3.12와 CUDA PyTorch가 설치된 Linux Pod다.
  `/workspace`에 [영구 볼륨](https://docs.runpod.io/pods/storage/types)이 연결돼 있어야 한다.
  기본 가중치와 토크나이저용으로 볼륨과 임시 디스크에 각각 6GB 이상, 환경 설치 공간이 추가로 필요하다.
- AI Hub 102는 한국지능정보사회진흥원 사업 결과다. [이용정책](https://aihub.or.kr/intrcn/guid/usagepolicy.do)과
  프로젝트의 승인 범위를 확인한다. 원본 데이터와 평가 문항, 기존 학습 ZIP은 전송하지 않는다.
  해외 Pod 및 Global Volume 사용 시 가중치 보관과 상담 입력 전송이 허용된 환경에서 가상 상담으로만 시험한다.

## 이후 유료 사용을 결정했을 때

RunPod 콘솔에서 대상 Pod의 비용과 중지 계획을 확인하고 직접 시작한다.
도구에는 생성, 시작, 종료, 삭제 기능이 없다. `EXITED` 상태에서는 배포와 연결이 중단된다.

**최초 한 번** ZIP이 있는 기기에서 실행한다.

```sh
uv run --project backend --frozen python -B scripts/rag_ml/pc_intent/runpod_pc.py deploy
```

전송 전후의 SHA-256이 일치해야 한다. `/workspace/buildwise-pc/<SHA256>.zip`만 저장한다.
같은 경로에 다른 내용이 있으면 덮어쓰지 않는다. `Verified`는 저장 파일 확인 결과다.

**맥북의 첫 터미널**에서 실행한다. 같은 포트의 다른 모델 서버나 터널을 먼저 정리한다.

```sh
uv run --project backend --frozen python -B scripts/rag_ml/pc_intent/runpod_pc.py connect
```

Pod에서 임시 환경에 기존 모델 패키지를 설치하고, 최초 실행 시
[고정된 Llama 3.1 8B NF4 배포본](https://huggingface.co/unsloth/Meta-Llama-3.1-8B-Instruct-bnb-4bit/tree/f15c379fb32bb402fa06a7ae9aecb1febf4b79ec)을
받는다. 파일별 SHA-256이 학습한 PC의 원본과 일치해야 로드한다. 다음 연결에서는 볼륨의 기본 모델을 검증해 재사용한다.
Pod에서 `Ready on 127.0.0.1:18762`가 출력되면 창을 유지한다.

**맥북의 두 번째 터미널**에서 가상 질문 한 건을 보낸다.

```sh
uv run --project backend --frozen python -B scripts/rag_ml/pc_intent/runpod_pc.py probe
```

출력된 `v5/pc-v5`, 어댑터 SHA-256 및 의도를 확인한다. 이 검사는 연결된 워커가 앞뒤로 같은지 확인한다.
SSH 대신 기존 로컬 워커가 연결되어도 응답할 수 있으므로 첫 창의 준비 문구를 확인한다.
가상 질문이 통과해도 RAG나 상품 DB 검증은 별도다.

**PC 상담 백엔드**를 실행하는 터미널에서는 다음 환경을 사용한다.

```sh
export BUILDWISE_PC_PROVIDER=local-qlora
export BUILDWISE_PC_EXPECTED_RUN=v5/pc-v5
export BUILDWISE_RECORDER=off
uv run --project backend --frozen python -B -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 18764
```

백엔드는 SSH 터널과 같은 호스트에서 실행한다. Docker 내부의 루프백은 다른 주소다.
상품 추천과 견적에는 [기존 로컬 상품 DB 설정](../../../docs/database/README.md)과 검색 자료가 필요하다.
의도 추출은 V5 어댑터를 사용하고 답변과 설계는 기본 모델을 사용한다. 운영 고객 정보는 입력하지 않는다.

**사용을 마치면** 백엔드와 터널을 각각 Ctrl+C로 종료하고 RunPod 콘솔에서 Pod도 중지한다.
터널을 닫아도 GPU 과금이 계속될 수 있다. `status`로 중지 상태를 확인한다. 저장 공간 요금은 별도다.
