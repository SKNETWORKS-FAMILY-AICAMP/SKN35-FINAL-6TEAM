# 음성 상담

상담 화면에서 말로 묻고 답을 소리로 듣는 기능입니다. 받아쓰기, 말 끝 판정, 상담 답 받기, 말하기용 다듬기, 읽기를 묶은 것입니다.
상담 판단(근거 검색, 호환성, 견적)은 기존 상담 서버가 하고, 음성 쪽은 그 결과를 빨리, 듣기 좋게 전하는 일만 합니다.

측정 결과와 못 잰 것은 [RESULTS.md](./RESULTS.md), 재는 법은 [EVAL.md](./EVAL.md), 정한 것과 근거는 [DECISIONS.md](./DECISIONS.md), 12-01 감사 기록은 [AUDIT.md](./AUDIT.md)에 있습니다.

## 한 턴의 흐름

```mermaid
flowchart LR
  MIC[마이크] --> WS[브라우저 받아쓰기<br/>Web Speech]
  MIC -. 누르고 말하기 .-> STT["POST .../transcription<br/>(서버 받아쓰기, 기본 꺼짐)"]
  WS --> EP[말 끝 판정<br/>550 · 800 · 1400ms]
  EP --> CHK["POST .../transcript-check<br/>(상품 이름 정규화와 카탈로그 연결)"]
  STT --> CHK
  CHK -. 못 푼 상품 언급만 .-> FIX["LLM 교정<br/>(켜 둔 경우)"]
  CHK -->|카탈로그에 없는 번호| ASK[확인 카드와 질문]
  ASK --> MSG
  CHK --> MSG["POST .../messages<br/>(기존 상담 서버)"]
  EP -. 답이 350ms 안에 없으면 .-> ACK[즉시 반응 읽기]
  MSG --> SHAPE[말하기용 다듬기<br/>앞부분만 읽기]
  SHAPE --> TEXT[서버용 글<br/>숫자 · 가격 · 단위만 한글로]
  SHAPE --> BTEXT[브라우저용 글<br/>영문 이름까지 한글로]
  TEXT --> TTS["POST .../speech<br/>(서버 음성 marin, 기본 꺼짐)"]
  BTEXT -. 서버 음성 꺼짐 · 실패 .-> BR[브라우저 읽기]
  TTS --> OUT[스피커]
  BR --> OUT
  SSE["GET .../events/stream"] --> LINE[상태 한 줄<br/>지금 일하는 팀]
```

- 받아쓴 글은 보내기 전에 확인을 거칩니다(`/transcript-check`).
  - 소리가 비슷해 자모 하나가 다르게 적힌 낱말을 바로잡습니다. 예: 보성능을 고성능으로, 플로드를 클로드로. 낱말 목록으로 하는 규칙이라 LLM 을 부르지 않습니다.
  - 상품 이름을 표준 표기로 바꿉니다. 예: "알티엑스 오공칠공 티아이"를 "RTX 5070 Ti"로, "구팔공공 엑스쓰리디"를 "9800X3D"로.
  - 매장 카탈로그(GPU와 CPU 상품군)에 정확히 하나로 맞으면 그 표기로 보냅니다. 숫자는 비슷하다고 고치지 않습니다.
  - 카탈로그에 없는 번호면 상담 서버로 보내지 않고 묻습니다. 대화 칸의 확인 카드에서 후보를 누르거나, "두 번째", 상품 이름, 번호를 다시 말해 고릅니다. '직접 고치기'는 입력칸에 글을 채웁니다.
  - 같은 번호의 변형(RTX 3060 12GB, 8GB)은 묻지 않고 그대로 보냅니다.
  - 확인이 거듭 실패하면 글 입력을 권합니다. 확인이 2.8초 안에 안 오면 받아쓴 글을 그대로 보냅니다.
- LLM 교정은 확인 단계 안에서, 규칙으로 못 푼 상품 언급이 있을 때만 부릅니다(켜 둔 경우).
  - 상품이 없는 문장에는 부르지 않습니다. 불러 보니 나아진 글과 나빠진 글이 비슷했습니다(RESULTS.md 10절).
  - 숫자가 바뀌거나 길이가 크게 변하면 고친 글을 버리고 받아쓴 글을 씁니다. 2.8초 안에 답이 없을 때도 그렇습니다.
  - 고치는 동안에도 즉시 반응은 그대로 읽습니다.
- 말로 상담하는 동안에는 첫 화면 카드와 음성 안내 대신 대화를 챗봇처럼 크게 보입니다.
  - 받아쓰는 중인 글이 고객 말풍선에 실시간으로 이어지고, 읽고 있는 답에는 '읽는 중'이 붙습니다.
- 화면 글은 그대로 두고, 소리로 읽을 글만 줄이고 바꿉니다.
  - 되묻기가 여러 개면 첫 질문까지만 읽습니다.
  - 긴 답은 100자 안팎만 읽고 "자세한 내용은 화면에 적어 드렸어요."로 맺습니다.
- 서버 음성에는 영문 제품명(RTX, Ti, DDR5, NVMe)을 원문대로 보내고, 숫자·가격·단위만 한글로 바꿔 보냅니다.
  - 원문을 그대로 넣으면 쉼표가 든 가격을 자주 틀리게 읽었습니다(RESULTS.md 6절).
  - 브라우저 읽기로 넘어가면 영문 이름까지 한글로 바꾼 글을 읽습니다.
- 답을 기다리는 동안 상태 줄에는 상담 서버 이벤트로 실제로 일하는 팀만 보입니다. 진행률은 만들지 않습니다.
- 음성 턴의 답이 10초 넘게 안 오면 "아직 답을 만들고 있어요."를 한 번 읽습니다.
  - 그 문장을 다 읽고도 답이 없으면 "조금만 기다려 주세요."를 이어 읽습니다. 그 사이 답이 왔으면 바로 답을 읽습니다.
  - 90초가 지나면 늦은 답은 화면에만 둡니다.
  - 어느 경우에도 상담 요청은 취소하지 않습니다.
- 읽는 동안에는 마이크를 쉽니다(반이중). 끼어들기는 `?barge-in` 에서만 켜집니다.
- 대화 칸이 잠기는 동안에도 마이크·읽기 설정은 그대로이고, 그 사이에 온 답도 읽습니다. 설계 수정 중이 그런 경우입니다.

## 켜는 법

기본 설정에서는 브라우저 받아쓰기와 브라우저 읽기만 씁니다. 서버 음성과 서버 받아쓰기는 환경변수로 켭니다.

| 환경변수 | 기본 | 뜻 |
|---|---|---|
| `BUILDWISE_TTS_PROVIDER` | `none` | `openai`(gpt-4o-mini-tts) 또는 `http`(직접 띄운 모델 서버) |
| `BUILDWISE_TTS_VOICE` · `BUILDWISE_TTS_INSTRUCTIONS` | `marin` · 대화하듯 말하는 지시 | 읽기 목소리와 말투 지시 |
| `BUILDWISE_TTS_DAILY_CHARS` · `BUILDWISE_TTS_TOTAL_CHARS` | 30,000 · 250,000 | 하루·누적 합성 글자 상한 |
| `BUILDWISE_TTS_USAGE_DB` | 비움 | 비우면 상한을 메모리에서 셉니다(서버를 다시 켜면 처음부터). 파일 경로를 주면 SQLite 에 남깁니다 |
| `BUILDWISE_STT_PROVIDER` | `none` | `openai` 면 누르고 말하기 버튼이 보입니다(gpt-4o-mini-transcribe) |
| `BUILDWISE_STT_DAILY_BYTES` | 60,000,000 | 하루 받는 소리 바이트 상한(Opus 기준 약 5시간) |
| `BUILDWISE_STT_CORRECTION` | `none` | `openai` 면 받아쓴 글을 보내기 전에 고칩니다 |
| `BUILDWISE_STT_CORRECTION_MODEL` · `BUILDWISE_STT_CORRECTION_DAILY_CHARS` | `gpt-4.1-mini` · 300,000 | 교정 모델과 하루 글자 상한 |
| `BUILDWISE_STT_CORRECTION_MODE` | `gated` | `gated` 는 확인이 필요한 언급이 있을 때만 교정, `always` 는 매번 교정(비교용) |

`openai` 는 저장소 루트 `.env` 의 `OPENAI_API_KEY` 를 씁니다. 키가 없으면 그 기능만 꺼지고 상담은 그대로 됩니다.

주소에 붙이는 표지:

| 표지 | 어디서 | 하는 일 |
|---|---|---|
| `?voice-debug` | 어디서나 | 턴 시간 표와 JSON 내보내기 |
| `?barge-in` | 어디서나 | 읽는 중에 말하면 읽기를 멈춤(자기 목소리 오인율을 재기 전이라 기본 꺼짐) |
| `?tts=browser` | 어디서나 | 서버 음성이 켜져 있어도 브라우저로 읽기 |
| `?voice-lab` | 개발 서버만 | 가짜 상담 서버로 음성 엔진만 돌려 보는 화면. `&fake-check` 를 붙이면 상품 이름 확인도 가짜로 |
| `?voice-eval` | 개발 서버만 | 측정 화면. 시험 문장을 실제 마이크로 읽고 받아쓴 글, 확인 결과, 시간을 내보냄. `&bias` 는 Chrome 어휘 힌트 |
| `?voice-inject` | 개발 서버만 | 받아쓰기 대신 시험이 넣는 글을 씀(끝단 시험용) |
| `?speech-shape=off` | 개발 서버만 | 말하기용 다듬기를 끄고 답 전체를 읽음(전후 비교용) |

## 개인정보와 비용

- 브라우저 받아쓰기는 Chrome 음성 인식 서비스(Google)를 거칩니다. 녹음 파일은 만들지 않습니다.
- 누르고 말하기를 켜면 그동안의 소리를 상담 서버를 거쳐 OpenAI 로 보냅니다. 서버는 소리를 글로 바꾼 뒤 버리고 저장하지 않습니다.
- 서버 음성을 켜면 읽을 글을 합성 서비스로 보냅니다. 읽은 소리는 메모리 캐시에만 잠깐 둡니다.
- 교정을 켜면 받아쓴 글을 상담 서버를 거쳐 OpenAI 로 보냅니다. 상담 답을 만들 때 글이 가는 곳과 같고, 저장하지 않습니다.
- 턴 시간 기록에는 시각과 숫자만 남고 받아쓴 글·답 글·소리는 없습니다.
- 비용 상한
  - 합성 글자는 세션이 받은 답 글자의 3배까지입니다. 서버가 만든 확인 질문의 글자도 더하되 세션마다 200자까지만 더합니다. 합성 요청은 세션당 1분에 40번까지입니다.
  - 받아쓰기는 세션당 1분에 12번까지이고, 한 세션은 하루 상한의 10분의 1(기본 6,000,000바이트)까지 씁니다.
  - 교정은 세션당 1분에 20번까지이고, 넘으면 받아쓴 글을 그대로 씁니다. 한 세션은 하루 상한의 10분의 1(기본 30,000자)까지 씁니다.
  - 받아쓴 글 확인은 세션당 1분에 20번까지이고, 넘으면 확인 없이 받아쓴 글을 그대로 씁니다.
  - 합성, 받아쓰기, 교정의 하루 상한은 위 환경변수 표에 있습니다.

## 확인하는 법 (QA)

1. 백엔드를 서버 음성을 켜고 띄웁니다.
   - 저장소 루트에서 `BUILDWISE_TTS_PROVIDER=openai uv run --directory backend --frozen uvicorn app.main:app --port 8000`
   - 검색 색인이 없으면 먼저 `uv run --directory backend --frozen python -m app.rag index`
2. 화면을 띄웁니다: `npm --prefix frontend run dev`
3. Chrome 으로 `http://localhost:5173/?voice-debug` 를 엽니다.
4. 개인용 시연으로 들어가 **음성 답**과 **마이크 켜기**를 누르고 말합니다. 끝나면 턴 시간 표의 **JSON 내보내기**로 기록을 받습니다.
5. 사람 없이 도는 시험

| 무엇 | 명령(frontend/) | 필요 |
|---|---|---|
| 단위 시험 | `npm test` | 없음 |
| 음성 엔진 흐름 21건 | `PLAYWRIGHT_CHANNEL=chrome npx playwright test e2e/voice-lab.spec.ts` | 개발 서버 |
| 실서버 10턴 | `VOICE_LIVE=1 PLAYWRIGHT_CHANNEL=chrome npx playwright test e2e/voice-live.spec.ts` | 개발 서버 + 백엔드 + 공용 DB + OpenAI 키(비용 있음) |
| 백엔드 음성 경로 | `uv run --directory backend --frozen pytest tests/unit/consultation -q` | 없음 |

상황별 시험 시나리오와 시연 순서는 [QA.md](./QA.md) 에 있습니다.

실서버 10턴 시험은 받아쓰기만 넣은 글로 바꿉니다. 그래서 받아쓰기가 확정될 때까지의 시간과 스피커 출력 지연이 빠진 값입니다. 실제 마이크 값은 4번 방법으로만 잽니다.

지연 측정 도구(저장소 루트 `scripts/voice/`):

- `bench_backend.py`: 상담 한 턴의 단계별 시간(모델 호출, 근거 검색, DB). 팀 코드는 고치지 않고 실행 중에만 시간을 잽니다.
- `bench_flow.py`: 설문에서 견적까지 단계별 시간. 한 단계가 모델, DB, 호환 검사 가운데 어디서 걸렸는지 나눕니다.
- `bench_tts.py`: 읽기 첫 소리 조각과 문장 전체 시간
- `summarize.py`: 위 결과와 화면 턴 기록을 n · 가운데값 · 최댓값 표로 줄입니다.
- `eval_transcripts.py`: 받아쓴 글 처리 방식(A1~A4)을 평가 문장(`data/voice_eval/`)으로 비교합니다.
- `synth_stt.py`: 평가 문장을 합성음으로 만들어 서버 받아쓰기로 다시 받아씁니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `frontend/src/features/chat/useVoiceConsultation.ts` | 음성 턴을 묶는 훅(듣기·보내기·읽기·늦은 답·끝내기·누르고 말하기) |
| `frontend/src/features/chat/voiceState.ts` | 음성 상태 기계 |
| `frontend/src/features/chat/endpointPolicy.ts` | 말 끝 판정(마지막 어절 기준 대기 시간) |
| `frontend/src/features/chat/speechShaping.ts` | 말하기용 다듬기(도메인 무관 규칙) |
| `frontend/src/features/chat/speechText.ts` | 읽기용 글(숫자·단위·모델 번호·사전). `keepNames` 는 서버용으로 영문 이름을 남깁니다 |
| `frontend/src/features/chat/serverSpeech.ts` · `browserSpeech.ts` | 서버 음성 재생과 실패 시 브라우저 읽기 |
| `frontend/src/features/chat/serverTranscription.ts` | 누르고 말하기 녹음·전송 |
| `frontend/src/features/chat/transcriptCorrection.ts` | 받아쓴 글 교정 요청(확인 경로가 없을 때만, 늦거나 실패하면 원문) |
| `frontend/src/features/chat/transcriptCheck.ts` | 받아쓴 글 확인 요청, 확인 질문에 말로 한 답 풀기 |
| `frontend/src/features/chat/VoiceEval.tsx` | 측정 화면(`?voice-eval`) |
| `frontend/src/features/chat/turnTiming.ts` · `VoiceTimingPanel.tsx` | 턴 시간 기록 |
| `backend/app/api/voice.py` | `/speech` · `/transcription` · `/transcript-correction` 경로 |
| `backend/app/voice/` | 합성·받아쓰기·교정 공급자, 사용량 상한. 교정은 `correction.py`(숫자·길이 검사, 한글로 읽은 수 포함) |
| `backend/app/voice/normalize.py`, `linking.py`, `check.py` | 받아쓴 글 정규화, 카탈로그 연결, 확인 질문(도메인 무관 엔진) |
| `backend/app/voice/profile.py` | 도메인 음성 프로필 등록부 |
| `backend/app/domains/hardware/pc_consultation/voice_lexicon.py` | 하드웨어 별칭, 상품 언급 패턴, 공용 DB 에서 만드는 GPU와 CPU 상품군 색인(10분 캐시) |
| `backend/app/voice/profiles/interior.py` | 인테리어 실험 프로필(IKEA 시연 카탈로그) |
| `backend/app/domains/hardware/pc_consultation/reading.py` | 부품 이름 읽는 법, 하드웨어 단위(`_UNITS`), 받아쓰기 용어 힌트, 교정 용어(하드웨어 도메인) |

## 도메인을 더할 때

음성 엔진 파일은 고치지 않습니다. `backend/app/voice/profile.py` 의 등록부에 프로필 하나를 더하고, 아래를 내려 주면 됩니다.

- 읽기 사전: `ReadingEntry` 목록. 이름은 `text`·`spoken`, 모델 번호처럼 뒤 숫자를 한 자리씩 읽을 이름은 `prefix`, 수 바로 뒤 단위는 `unit` 입니다.
  - 엔진(`speechText.ts`)에는 여러 도메인이 같이 쓰는 단위만 있습니다(기가, 테라, 헤르츠, 와트, 볼트, 밀리, 센티, 퍼센트, 도 등).
  - 하드웨어 단위(GB/s, Gbps, GbE, fps, RPM, nm)는 `reading.py` 의 `_UNITS` 로 내려 줍니다.
  - 같은 단위를 도메인이 다르게 읽게 하면 도메인 쪽이 이깁니다. "m", "kg" 처럼 영문 낱말과 헷갈리는 짧은 단위는 쓰는 도메인만 더합니다.
- 받아쓰기 용어 힌트(`transcription_hint`)와 교정 용어(`correction_terms`)
- 받아쓴 글 확인용 별칭(한글 읽기를 표준 표기로), 상품 언급 패턴, 카탈로그 색인. 하드웨어는 `voice_lexicon.py`, 인테리어 예는 `profiles/interior.py` 입니다.
- 인테리어 예: 시험 파일(`speechText.test.ts` 의 '도메인 단위')에 상품 데이터 없는 시험용 프로필로만 있습니다. m, ㎡, 평, kg, L 을 사전으로 더해 "폭 1.5m" 를 "폭 일 점 오 미터" 로 읽는지 봅니다.
- 아직 없는 것: 세션의 도메인으로 프로필을 고르는 일. 지금 상담 세션은 하드웨어 매장 하나라 `backend/app/api/voice.py` 의 `_DOMAIN` 이 하드웨어로 고정입니다.

## 안 되는 것, 아직 안 한 것

- 상담 답은 통째로 온 뒤에 읽기 시작합니다. 모델 응답 스트리밍은 상담 서버 쪽 변경이라 하지 않았습니다.
- 답 한 턴의 대부분은 상담 서버의 모델 호출 두 번입니다(RESULTS.md). 2026-12-01 부터 두 호출을 동시에 시작합니다. 답 생성 자체의 시간은 줄지 않았습니다. 날에 따라 가운데값이 6~8초입니다.
- 끼어들기는 기본 꺼짐입니다. 스피커로 들을 때 자기 목소리를 사람 말로 잘못 아는 비율을 아직 재지 않았습니다.
- 브라우저 받아쓰기는 Chrome 에서만 됩니다. 다른 브라우저는 누르고 말하기(켜 둔 경우)나 글 입력을 씁니다.
- 받아쓰기 정확도와 사람 귀로 듣는 발음 평가는 아직 녹음으로 재지 않았습니다.
- 도메인별 음성 설정은 지금 하드웨어 하나입니다. 읽기 사전(이름과 하드웨어 단위)과 받아쓰기 힌트가 도메인 폴더에 있고, 공통 단위와 숫자 읽기는 프론트 `speechText.ts` 에 있습니다. 즉시 반응·진행 안내 문구와 목소리 지시는 아직 공통 값 하나입니다.
- 받아쓴 글 확인은 GPU 와 CPU 만 카탈로그에 잇습니다. 저장장치, 쿨러, 케이스 이름(990 Pro, 4000D)은 잇지 않습니다.
- 받아쓰기가 다른 실제 모델 번호로 적으면(5070 을 3070 으로) 카탈로그에 있는 상품이라 묻지 못합니다(RESULTS 8절).
- 서버 읽기 상태(`GET .../speech`)를 못 받으면 사전이 비어서 하드웨어 단위도 공통 규칙으로만 읽습니다("7,000MB/s" 의 "/s" 를 못 읽음). 이때는 부품 이름도 같은 이유로 글자 이름으로 읽습니다.
