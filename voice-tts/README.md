# voice-tts

상담원 목소리를 공개 TTS 모델로 만들어 보는 작업 폴더입니다. 공개 데이터로 모델을 미세조정하고, 지금 쓰는 OpenAI 음성(marin)과 같은 문장으로 비교합니다. 기준을 넘으면 백엔드의 `http` 음성 공급자로 붙입니다(`backend/app/voice/speech.py` 의 `HttpProvider`, `BUILDWISE_TTS_PROVIDER=http`).

학습과 추론은 RunPod GPU 파드에서 돌리고, 이 폴더에는 코드와 설정만 둡니다.

## 구성

| 경로 | 하는 일 |
|---|---|
| `data/fetch_kss_meta.py`, `data/make_splits.py` | KSS 글과 길이를 받아 학습, 평가, 기준 음성 후보로 나눈 행 번호(`data/kss_splits.json`)를 만듭니다 |
| `data/prep_kss.py` | 파드에서 KSS parquet 를 받아 고른 행의 WAV 와 글을 씁니다. 행 순서 해시가 분리 목록과 다르면 멈춥니다 |
| `eval/SCORING.md` | 측정 전에 정한 채점 규칙 |
| `eval/spoken.ts`, `eval/qa_sets.py`, `eval/sets/` | 평가 문장을 실서비스와 같은 읽기 변환으로 만듭니다. QA 시트 문장은 저장소 밖에 두고 해시만 둡니다 |
| `engines/` | 합성 엔진(VoxCPM2, Qwen3-TTS, 시험용 가짜 엔진)과 WAV 처리 |
| `bakeoff/run.py` | 엔진 하나로 평가 문장을 합성하고 문장마다 시간을 잽니다(파드) |
| `bakeoff/pick_reference.py` | 복제 기준 음성을 화자 임베딩으로 고릅니다(파드) |
| `bakeoff/pod_bakeoff.sh` | 겨루기 전체 순서(파드): 설치, 데이터, 합성, 받아쓰기, 묶기 |
| `bakeoff/inputs.py` | 파드로 올릴 잘림 시험 문장(봉인 제외)을 만듭니다(노트북) |
| `eval/marin.py` | 운영 설정 그대로 marin 으로 같은 문장을 합성합니다(노트북) |
| `eval/transcribe.py` | Whisper large-v3 받아쓰기, 끝 에너지, 화자 유사도(파드) |
| `eval/score.py` | CER, 잘림과 오독 후보, 쌍 부트스트랩 구간(노트북) |
| `pod/filewindow.py` | 파드와 노트북 사이에 파일을 주고받는 창구. 모든 요청에 토큰이 필요하고, 끊긴 전송은 이어서 합니다 |
| `tools/transfer.py` | 노트북 쪽 받기, 올리기. 끝나면 sha256 을 맞춰 봅니다 |
| `tools/podspec.py` | 파드를 만들 때 넣을 요청 본문을 찍습니다. 파드는 켜지자마자 정한 시각에 스스로 지우는 감시부터 띄웁니다. `job` 은 이 폴더만 받아 스크립트를 돌립니다 |
| `train/build_manifest.py` | KSS 학습 묶음으로 VoxCPM2 LoRA 학습 목록을 만듭니다. 클립 앞뒤 무음을 맞추고 짧은 클립을 잇습니다(파드) |
| `train/pod_train.sh` | LoRA 학습 한 회차(파드): 설치, 데이터, 학습, 에폭마다 개발용 평가, 묶기. 학습 스크립트는 voxcpm 2.0.3 태그 판을 받아 해시를 맞춥니다 |
| `server/app.py` | 모델 음성 서버. 백엔드 `HttpProvider` 가 부르는 `POST /speech` 를 받아 24kHz WAV 전체를 돌려줍니다 |
| `tests/` | 위 도구의 시험 |

## 모델 서버

```bash
SPEECH_TOKEN=<16자 이상> python voice-tts/server/app.py --engine voxcpm2 \
    --reference /workspace/data/reference.json --port 8000
```

- `POST /speech` 는 `{"text", "voice"}` 와 `Authorization: Bearer <토큰>` 을 받습니다. 목소리가 하나라 `voice` 는 받기만 합니다.
- `GET /health` 는 토큰 없이 `{"ok": true, "ready": ...}` 를 돌려줍니다. 모델을 올리고 데우는 동안 `/speech` 는 503 입니다.
- GPU 하나로 한 번에 하나씩 합성합니다. 대기열이 차거나 오래 기다리면 503 을 돌려줘서 백엔드가 다른 길로 읽게 합니다.
- 긴 글은 문장 끝, 쉼표, 띄어쓰기 순서로 나눠 합성한 뒤 짧은 쉼을 넣어 잇습니다.
- 요청 글과 음성은 저장하지 않습니다. 기록에는 상태, 글자 수, 걸린 시간만 남깁니다.
- 응답 머리에 `X-Synth-Ms`, `X-Queue-Ms`, `X-Audio-Seconds` 를 넣습니다. 지연을 잴 때 서버 시간과 오가는 시간을 가르는 데 씁니다.
- 백엔드 쪽 설정은 `BUILDWISE_TTS_PROVIDER=http`, `BUILDWISE_TTS_URL=https://<파드>-<포트>.proxy.runpod.net`, `BUILDWISE_TTS_TOKEN` 입니다.

## 겨루기 순서

1. 노트북: `bakeoff/inputs.py` 로 잘림 시험 문장을 만든다.
2. 노트북: `tools/podspec.py job ... --script voice-tts/bakeoff/pod_bakeoff.sh` 로 본문을 찍어 GPU 파드를 만든다. CUDA 12.8 이상인 호스트만 고른다(`--min-cuda 12.8`).
3. 노트북: `tools/transfer.py put` 으로 `in/qa_trunc.jsonl` 을 올리고, 마지막에 `in/qa_trunc.jsonl.sha256` 을 올린다. 파드는 해시가 맞을 때만 읽는다.
4. 노트북: `eval/marin.py` 로 같은 문장을 marin 으로 합성하고 `in/marin.tar` 와 `.sha256` 을 올린다.
5. 파드가 `DONE` 을 쓰면 `pack/` 의 묶음을 받고 `SHA256SUMS` 로 맞춰 본 뒤 파드를 지운다.
6. 노트북: `eval/score.py` 로 채점한다. 문장별 값과 음성은 저장소 밖에 두고, 모은 수치만 결과서에 적는다.

## 파드 규칙

- 파드 이름은 `voice-` 로 시작합니다.
- 켜자마자 스스로 지우는 시각을 겁니다. 시각을 늘려도 켤 때 정한 상한은 넘지 못합니다.
- 지우는 길은 셋입니다. 감시가 시각을 넘기면 지우고, 따로 도는 두 번째 타이머가 상한 1분 뒤에 한 번 더 지우고, 노트북이 `tools/transfer.py close` 로 `in/SHUTDOWN` 을 올리면 20초 안에 지웁니다.
- 파드는 켜자마자 파드 전용 키로 자기 파드를 읽어 보고 `logs/guard.txt` 에 남깁니다. `fail` 이면 스스로 못 지울 수 있으니 바로 손으로 지웁니다.
- 결과를 받으면 상한을 기다리지 않고 바로 지웁니다. 지운 뒤 파드 목록에 `voice-` 파드가 없는지 다시 봅니다.
- 네트워크 볼륨과 서버리스 엔드포인트는 쓰지 않습니다.
- SSH 는 켜지 않습니다. 파일은 `pod/filewindow.py` 로 주고받습니다.
- RunPod 프록시는 파이썬 기본 User-Agent(`Python-urllib/…`)를 403 으로 막습니다. 프록시 주소로 보내는 요청에는 User-Agent 를 따로 넣습니다.

## 데이터와 라이선스

학습 데이터는 KSS(Korean Single Speaker Speech Dataset)입니다.

- 저작자: Kyubyong Park
- 라이선스: CC BY-NC-SA 4.0 (https://creativecommons.org/licenses/by-nc-sa/4.0/)
- 받는 곳: Hugging Face `Bingsu/KSS_Dataset`(재배포 사본)
- 바꾼 내용: 클립을 골라 다듬고 이어 붙여 공개 TTS 모델의 미세조정에 씁니다.

지키는 것:

- 상업 이용은 하지 않습니다. 이 데이터로 만든 모델과 합성 음성도 마찬가지입니다.
- KSS 오디오와 문장 글, 학습한 가중치, 합성 음성은 이 저장소에 올리지 않습니다. 저장소에는 클립 ID 만 둡니다.
- 합성 음성을 쓰는 화면과 발표에는 AI 음성이라는 것과 위 출처를 적습니다.

이 폴더의 코드는 KSS 를 바꾼 것이 아니어서 위 라이선스를 따르지 않습니다.

## 시험

```bash
backend/.venv/Scripts/python.exe -m pytest voice-tts/tests -q -p no:cacheprovider   # 윈도우
backend/.venv/bin/python -m pytest voice-tts/tests -q -p no:cacheprovider           # 리눅스, 맥
```
