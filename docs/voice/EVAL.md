# 음성 평가 방법

음성 기능을 무엇으로, 어떻게 재는지 적은 문서입니다. 결과는 [RESULTS.md](./RESULTS.md), 그 결과로 정한 것은 [DECISIONS.md](./DECISIONS.md)에 있습니다.

## 데이터

`data/voice_eval/` 에 있습니다. 칸의 뜻은 그 폴더의 README 에 있습니다.

| 파일 | 문장 | 쓰는 곳 |
|---|---|---|
| `hardware_dev.jsonl` | 40 | 규칙과 별칭을 만들고 고칠 때 |
| `hardware_test.jsonl` | 60 | 결과표. 정규화 코드보다 먼저 커밋했습니다(6cd7034) |
| `interior_test.jsonl` | 20 | 같은 엔진을 인테리어에 붙였을 때 |

문장 유형은 일반 상담, 예산, 영문과 숫자가 섞인 모델명, 같은 모델의 다른 읽기, 비슷한 모델, 없는 모델, 여러 상품, 추임새, 말하다 고치기, 부정과 조건, 잡음 낱말, 붙여 말하기, 앞 대화 가리키기, 받아쓰기 오류, 숫자 쪼개짐, 모델 번호가 아닌 수, 사양 용어, 단위, 그 밖의 부품, 같은 번호의 변형입니다.

받아쓴 글은 출처를 나눠 셉니다.

1. 직접 쓴 변형. 같은 사람이 규칙도 만들어서 가장 좋게 나옵니다.
2. 합성음. 문장을 읽기 모델로 소리 내고 받아쓰기 모델로 다시 받아쓴 글입니다(`scripts/voice/synth_stt.py`).
3. 보류 합성음. 같은 방법에 다른 목소리로 만들고, 규칙을 고치는 동안 보지 않았습니다.
4. 사람 목소리. 측정 화면(`?voice-eval`)에서 사람이 읽은 것. 아직 없습니다.

중간 침묵, 주변 소음, 끼어들기는 글로 담을 수 없어서 아래 실측 절차에서 봅니다.

## 지표

| 지표 | 재는 법 | 지금 |
|---|---|---|
| 글자 오류율(CER) | 정답 글과 비교. 띄어쓰기, 문장부호, 대소문자는 보지 않음. 한국어는 낱말 경계가 흔들려 WER 대신 씁니다 | 합성음으로 잼 |
| 모델명 일치 | 정답 상품의 번호와 접미사가 결과 글에 그대로 있는지. 평가 도구의 판정식으로 봅니다 | 잼 |
| 상품 연결 정확도 | 연결할 것을 정확히 연결하고, 물을 것은 묻고, 없는 것은 그대로 보냈는지('기대대로 처리') | 잼 |
| 잘못 확정 비율 | 연결한 상품 가운데 정답이 아닌 비율 | 잼 |
| 고객 확인 비율 | 보내기 전에 물은 비율 | 잼 |
| 필수 정보 보존 | 예산, 부정어, 수량이 처리한 글에 남았는지 | 잼 |
| 받아쓰기 지연 | 서버 받아쓰기는 호출 시간, 브라우저 받아쓰기는 말 끝 알림에서 확정 글까지 | 서버만(합성음) |
| 정규화 지연 | 확인 경로의 단계별 시간(`trace.timings_ms`) | 잼(서버 안 처리) |
| 상담 답 시간 | 상담 서버가 답을 통째로 주므로 첫 토큰이 아니라 답 전체 시간(`bench_backend.py`) | RESULTS 1, 7절 |
| 읽기 첫 소리 | `bench_tts.py` | RESULTS 2절 |
| 말 끝에서 첫 소리까지 | 화면 턴 시간 기록(`?voice-debug`) | 개선 전 값만(RESULTS 5, 7절) |
| 실제 말 끝 대기 | 마이크 소리 크기로 잡은 목소리 끝에서 판정까지(`?voice-debug`, 음수는 목소리가 끝나기 전에 판정한 턴) | 계측만 넣음, 실측 전 |
| 말 끝 오판 | 판정 뒤 2초 안에 목소리가 다시 난 턴(끊김 의심)과 목소리 끝 뒤 2초 넘게 판정이 없던 턴(판정 늦음). 상담원 소리가 난 뒤의 끊김 의심은 스피커 소리가 섞였을 수 있어 따로 셉니다 | 계측만 넣음, 실측 전 |
| 끼어들기 성공률 | 실측 절차 3 | 안 잼 |
| 발음 정확도 | 합성한 소리를 다시 받아써 가격과 번호를 맞게 읽었는지 | 14문장(RESULTS 6절) |
| 비용 | LLM 호출 수 | 토큰과 단가는 안 셈 |
| 과업 완료율 | 실측 절차 4 | 안 잼 |

표본이 작으면 p50, p95 대신 n, 가운데값, 최댓값을 씁니다.

## 실험 A: 받아쓴 글 처리

| 방식 | 내용 |
|---|---|
| A1 | 받아쓴 글 그대로 |
| L | 기존 LLM 교정만(gpt-4.1-mini, 숫자 검사) |
| A2 | 규칙 정규화 |
| A3 | 정규화, 카탈로그 연결, 확인 질문 |
| A4a | 매번 LLM 교정 뒤 A3 |
| A4b | A3 에서 확인이 필요할 때만 LLM 교정 |

```bash
# 저장소 루트에서. 카탈로그는 공용 DB 를 읽기만 합니다. L, A4 는 OPENAI_API_KEY 를 쓰고 비용이 있습니다.
cd backend
PYTHONPATH=. uv run --frozen python ../scripts/voice/eval_transcripts.py \
  --set ../data/voice_eval/hardware_test.jsonl --configs A1,L,A2,A3,A4a,A4b \
  --out ../../voice-eval-runs/eval_hw_test.json
# 합성음 받아쓰기 만들기(문장 80개에 합성 160번, 받아쓰기 320번)
PYTHONPATH=. uv run --frozen python ../scripts/voice/synth_stt.py \
  --set ../data/voice_eval/hardware_test.jsonl --set ../data/voice_eval/interior_test.jsonl \
  --voices cedar,sage --label holdout --out ../../voice-eval-runs/synth_stt_holdout.jsonl
# 합성음을 더해 다시 재기
PYTHONPATH=. uv run --frozen python ../scripts/voice/eval_transcripts.py \
  --set ../data/voice_eval/hardware_test.jsonl --configs A1,A2,A3 \
  --extra ../../voice-eval-runs/synth_stt_holdout.jsonl --out ../../voice-eval-runs/eval_hw_holdout.json
```

결과 원본(JSON)에는 받아쓴 글이 들어 있어 저장소 밖에 둡니다. 표에는 숫자만 옮깁니다.

## 실험 B: 말 끝 판정 (대리 지표만 잼, RESULTS 9절)

| 방식 | 내용 |
|---|---|
| B1 | 지금 규칙. 마지막 어절에 따라 550, 800, 1400ms |
| B2 | B1 에 모델명이 끝나지 않은 경우를 더함. "알티엑스 오공"이나 "라이젠"에서 끝나면 길게 기다림 |
| B3 | 맥락으로 문장이 끝났는지 LLM 이 판단 |

- 대리 지표: 시험 문장을 어절마다 잘라, 끝나지 않은 앞부분에서 짧게(550ms) 기다리는 비율. `endpointPolicy.ts` 를 그대로 부르는 `scripts/voice/eval_endpoint.ts` 로 잽니다(`node scripts/voice/eval_endpoint.ts <합성음 JSONL>`).
- 실제 말 끝 오판은 사람 목소리로만 잴 수 있습니다(실측 절차 2).
- B3 는 판단 한 번에 LLM 이 1초 안팎 걸려(RESULTS 7, 8절) 기다리는 시간(0.55~1.4초) 안에 끝나지 않을 수 있습니다. 대리 지표에서 B2 로 충분하면 B3 는 재지 않습니다.

## 실험 C: 읽기 (일부만)

| 방식 | 내용 | 지금 |
|---|---|---|
| C1 | 상담 답 원문을 그대로 읽기 모델에 넣음 | 가격 9번 중 1번 맞게 읽음(RESULTS 6절) |
| C2 | LLM 이 말하기 좋게 다시 씀 | 안 잼 |
| C3 | 말하기용 다듬기와 읽기 사전(숫자, 가격, 단위를 한글로) | 가격 4번 중 4번(RESULTS 6절) |
| C4 | LoRA 로 말투를 학습한 모델이 다시 씀 | 학습하지 않음(DECISIONS.md) |

- 재는 법: 상담 답 모양 문장 30개(카탈로그의 실제 이름과 가격)를 방식마다 읽기 모델로 소리 내고 다시 받아써서, 가격, 번호, 모델명을 맞게 읽었는지 셉니다.
- C2 는 숫자, 상품명, 호환 판단이 바뀌었는지 코드로 검사합니다. 하나라도 바뀌면 실패입니다.
- 자연스러움은 블라인드 청취(문장마다 두 판 중 고르기)로만 봅니다.

## 실험 D: 도메인

같은 엔진에 인테리어 프로필(`backend/app/voice/profiles/interior.py`)만 바꿔 실험 A 와 같은 지표를 잽니다.

```bash
PYTHONPATH=. uv run --frozen python ../scripts/voice/eval_transcripts.py \
  --set ../data/voice_eval/interior_test.jsonl --domain interior --company 2026113001 \
  --configs A1,A2,A3 --extra ../../voice-eval-runs/synth_stt_holdout.jsonl
```

## 실측 절차 (사람 목소리, 30분 안팎)

준비

- 백엔드를 음성 기능을 켜고 띄웁니다(QA.md '준비'). 받아쓴 글 확인은 따로 켤 것이 없습니다.
- 화면: `npm --prefix frontend run dev`, Chrome 으로 `http://localhost:5173/...` 를 엽니다.
- 녹음 파일은 만들지 않습니다. 내보낸 기록에는 받아쓴 글이 있으니 저장소에 올리지 않습니다.

1. 측정 화면 `?voice-eval`: 시험 문장 60개(시간이 없으면 앞 40개)를 평소 말투로 읽고 '내보내기'. 모델 번호는 편한 대로 읽습니다. Chrome 이 어휘 힌트를 지원하면 `?voice-eval&bias` 로 같은 문장을 한 번 더 읽습니다.
   처리: `eval_transcripts.py --set ../data/voice_eval/hardware_test.jsonl --configs A1,A2,A3 --extra <내보낸 파일>`
2. 실서버 대화 20턴 `?voice-debug`: QA.md 의 시연 순서대로 말하고, 남는 턴은 자유롭게 말합니다. 끝나면 턴 시간 표의 'JSON 내보내기'. 말하는 도중 끊긴 턴(말 끝 오판)은 그 자리에서 셉니다. 표 아래 줄의 끊김 의심, 판정 늦음 수와 견줍니다.
   처리: `scripts/voice/summarize.py turns <내보낸 파일>` (실제 말 끝 대기, 받아쓰기 끝 신호 지연, 끊김 의심, 판정 늦음 포함)
3. 끼어들기 `?barge-in&voice-debug`(끼어들기 스위치를 켠 채로 열림): 스피커로 들으면서 읽는 중에 말하기 5번, 가만히 듣기 5번. 읽기가 멈췄는지와, 말하지 않았는데 멈췄는지(오검출)를 셉니다.
4. 음성과 글 비교: 같은 과업 세 개를 음성으로 한 번, 글로 한 번 합니다. 예: 150만 원 게임용 견적 받기, Ryzen 5 7600 발열 묻기, 지금 고른 부품에 맞는 파워 용량 묻기. 첫 요청부터 원하는 답을 받을 때까지 시간과 고쳐 말한 횟수를 적습니다.

결과에는 날짜, 브라우저 버전, 마이크 종류, 켠 환경변수를 적습니다.

## 한계

- 문장은 한 사람이 썼습니다. 실제 고객의 말 분포와 다릅니다.
- 합성음은 사람 목소리보다 깨끗합니다. 잡음, 사투리, 빠른 말은 거의 없습니다.
- 카탈로그는 2026-12-01 공용 DB 기준입니다. 상품이 바뀌면 정답 키를 다시 대조합니다.
