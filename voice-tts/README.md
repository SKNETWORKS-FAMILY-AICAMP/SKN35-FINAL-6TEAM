# voice-tts

상담원 목소리를 공개 TTS 모델로 만들어 보는 작업 폴더입니다. 공개 데이터로 모델을 미세조정하고, 지금 쓰는 OpenAI 음성(marin)과 같은 문장으로 비교합니다. 기준을 넘으면 백엔드의 `http` 음성 공급자로 붙입니다(`backend/app/voice/speech.py` 의 `HttpProvider`, `BUILDWISE_TTS_PROVIDER=http`).

학습과 추론은 RunPod GPU 파드에서 돌리고, 이 폴더에는 코드와 설정만 둡니다.

## 구성

| 경로 | 하는 일 |
|---|---|
| `pod/filewindow.py` | 파드와 노트북 사이에 파일을 주고받는 창구. 모든 요청에 토큰이 필요하고, 끊긴 전송은 이어서 합니다 |
| `tools/transfer.py` | 노트북 쪽 받기, 올리기. 끝나면 sha256 을 맞춰 봅니다 |
| `tools/podspec.py` | 파드를 만들 때 넣을 요청 본문을 찍습니다. 파드는 켜지자마자 정한 시각에 스스로 지우는 감시부터 띄웁니다 |
| `tests/` | 위 도구의 시험 |

데이터 준비, 비교 실행, 모델 서버, 평가 스크립트는 만드는 대로 여기에 더합니다.

## 파드 규칙

- 파드 이름은 `voice-` 로 시작합니다.
- 켜자마자 스스로 지우는 시각을 겁니다. 시각을 늘려도 켤 때 정한 상한은 넘지 못합니다.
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
