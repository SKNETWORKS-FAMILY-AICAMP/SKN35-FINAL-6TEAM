# 어드민(고객센터 관리) 화면 — 실행·구조·검증 안내

> 2026-11-23 작성. 기준 설계: `docs/작업일지/주차별/2주차/11월19일/설계/어드민_기초설계.md`, `docs/설계/2026-11-18/판매자_관리화면_정리.md`(결정 5개).
> 아직 커밋하지 않은 로컬 작업입니다. 확인 후 수정·반영 여부를 정합니다.
> 2026-11-24: **"추가만" 방식**으로 바꿨습니다. 팀 테이블·팀 파일은 하나도 고치지 않고, 어드민은 `admin_` 테이블과 새 파일만 씁니다(`추가방식_계획.md`, ERD는 `erd/admin_extension.mmd`).

## 1. 한눈에 보기

```mermaid
flowchart LR
  C[손님 상담] --> I[접수<br/>상담 창구]
  I -->|상담 종료·사람 연결| H[전달 데스크<br/>전달 에이전트]
  H -->|전달 요약| S[업무 보조<br/>업무 보조 에이전트]
  S -->|정책 RAG 근거 + 분류| T1[기술지원팀]
  S --> T2[AS·교환팀]
  S --> T3[클레임팀]
  S --> T4[영업 후속팀]
  I -. 욕설 감지 .-> A[악성 사용자 관리]
  S -. 실시간 이벤트(SSE) .-> D[대시보드·칸반·2D 오피스]
```

| 메뉴 | 관리자 | 상담원 | 내용 |
|---|---|---|---|
| 홈 | ✅ | ✅ | 숫자 카드, 실시간 활동, 최근 전달 요약, 잘 팔리는 부품, 시연 버튼 |
| 고객 정보 | ✅ | ✅(차단은 요청만) | 고객별 상담·결제 견적·대화, 욕설 감지 목록, 차단·해제 |
| 상담·이슈 현황 | ✅ | ✅(자기 담당만 수정) | 칸반 4칸, 전달 요약·에이전트 제안·근거·처리 기록 |
| 부서 구조 | ✅ | ✅ | 조직도, 부서별 업무량·인원·평균 처리 시간 |
| 2D 오피스 | ✅ | ✅ | 부서별 방, AI 에이전트·직원·서류, 이벤트가 오면 방이 깜빡임 |
| 판매 통계 | ✅ | 🔒(API 403) | 일·주·월 매출 추이, TOP 10, 분야 비중, 수요 vs 판매, 전환율 |
| 문서·정책 | ✅ | 🔒 | 내부 문서 올리기(버전·문단 색인), RAG 검색 시험, 판매 정책 |
| 직원 관리 | ✅ | 🔒 | 역할·부서·상태 변경, 직원 인증번호 발급 |

## 2. 실행 방법

```powershell
# 1) 백엔드 (처음 한 번 시드)
cd backend
.venv\Scripts\python -X utf8 -m app.admin.seed --reset --openai-recent 0   # 과금 없이 로컬 규칙 (숫자를 주면 최근 N건만 OpenAI)
.venv\Scripts\python -X utf8 -m uvicorn app.admin.server:app --port 8000

# 2) 프론트 (다른 터미널)
cd frontend
npx vite --config vite.admin.config.ts
# 브라우저: http://localhost:5175/admin.html   (손님 화면 npm run dev 와 따로 뜸)
```

- DB: SQLite `backend/.admin_data/admin.sqlite3`(경로는 `ADMIN_SQLITE_PATH`로 변경). 안에는 ① 팀 ERD와 칼럼이 똑같은 사본 6개(users·consultations·messages·parts·quotes·quote_items)와 ② 어드민 전용 `admin_` 테이블 13개가 있습니다. 팀 TiDB에는 쓰지 않고, 부품 정보만 읽어 `data/admin/seed/parts_snapshot.json`으로 저장했습니다.
- 테이블만 만들기: `python -X utf8 -m app.admin.migrate`. MySQL/TiDB용 SQL은 `--mysql-sql`로 화면에 출력만 합니다(팀 합의 전에는 실행하지 않음).
- 에이전트: `.env`의 `OPENAI_API_KEY`가 있으면 OpenAI Responses API(`gpt-5-mini`), 없거나 실패하면 같은 출력 모양의 로컬 규칙. `BUILDWISE_ADMIN_AGENT_PROVIDER=local`로 강제할 수 있습니다.
- `app.main`은 수정하지 않았습니다. `app.admin.server`가 팀 앱(`create_app`)에 어드민 라우터만 붙입니다.

## 3. 시연 계정 (빌드와이즈, 테스트 값)

공통 비밀번호: `buildwise-demo-1234`

| 아이디 | 역할 | 부서 |
|---|---|---|
| `admin_bw` | 관리자 | 업무 보조 |
| `tech_bw` / `as_bw` / `claim_bw` / `sales_bw` / `intake_bw` | 상담원 | 각 팀 |

- 고정 인증번호(설계 결정 #1): `BW-DEMO-AGENT`(상담원·기술지원팀). 직원 가입 탭에서 씁니다.
- 회사는 **빌드와이즈 하나**입니다. 손님 이름은 모두 "가상고객 …"이며 실제 개인정보는 없습니다.
- 팀 users 에는 로그인 아이디가 없어 손님은 화면에서 `고객 #번호`로 보입니다. 차단 상태는 `admin_user_blocks`로 계산합니다.

### 빠른 시연 (팀 목업과 같은 사용 흐름)

- **원클릭 진입**: 로그인 화면에서 "관리자로 시연" 또는 "상담원으로 시연"을 누르면 빌드와이즈 계정으로 바로 들어갑니다(`POST /api/auth/demo`). 환경변수 `ADMIN_DEMO_LOGIN=0`이면 꺼집니다.
- **떠 있는 시연 패널**(오른쪽 아래, ▾로 접기): 시나리오 12개, "전체 시나리오 자동 재생"(5건을 차례로 실행), 속도 빠르게/보통.
- **AI 끄기/켜기**: 기본은 **AI 끔**(로컬 규칙, 몇 초, 과금 없음)입니다. "AI 에이전트 사용"을 켜면 OpenAI `gpt-5-mini`를 부릅니다(한 건에 수십 초, 소액 과금). 키가 없으면 체크박스가 비활성입니다. 실행 단위로 `llm.local_only()`가 적용됩니다.
- **홈 "사람의 판단이 필요한 순간"**: 담당자가 없거나 긴급·높음인 이슈(최대 6건)와 검토를 기다리는 욕설 표시(최대 3건)를 한 목록으로 보여 줍니다.
- **위쪽 바**: `Ctrl K` 검색(고객 이름·고객 번호·이슈. `#번호`로 검색 가능), "인계 알림 N"(담당자 없는 이슈 수, 실시간 갱신 → 칸반).

## 4. 폴더 구조

```
backend/app/admin/
  sql/admin_schema.sql       admin_ 테이블 13개 (부서·직원·인증번호·세션·상담 상태·전달·이슈·처리기록·욕설·차단·문서·설정·이벤트)
  sql/team_mirror_sqlite.sql 팀 테이블 6개의 로컬 사본 (팀 parts_catalog.sql 과 같은 칼럼)
  migrate.py       어드민 테이블 만들기 (팀 schema.py 대신), --mysql-sql 로 MySQL 문법 출력
  team_tables.py   팀 칼럼 목록(테스트가 팀 ERD와 비교) · 손님 번호·상태 계산식
  store.py         SQLite 연결·트랜잭션(BEGIN IMMEDIATE)
  security.py      PBKDF2 비밀번호, HttpOnly 쿠키 세션(토큰은 해시만 저장), 관리자 권한 검사
  departments.py   7개 부서와 유형→팀 기본 배정
  events.py        순번(seq) 이벤트 + SSE
  abuse.py         욕설 감지(사전 + 글자 n-gram 나이브 베이즈)
  policy_rag.py    공개 근거 + 내부 문서 검색(팀 app.rag.search 재사용, 로컬 임베딩)
  llm.py           OpenAI Responses 구조화 출력
  agents.py        전달 에이전트·업무 보조 에이전트(인용 키 검사)
  pipeline.py      상담 → 욕설 감지 → 전달 → 이슈 → 분류·배정
  service.py       화면별 조회·변경 규칙
  routes.py        /api/auth/*, /api/admin/*
  seed.py · scenarios.py · parts_source.py
frontend/admin.html            어드민 전용 HTML 진입점
frontend/vite.admin.config.ts  어드민 전용 Vite 설정 (포트 5175, /api → 8000, 빌드 dist-admin)
frontend/src/admin/  main.tsx, AdminApp, pages 9개, ui(차트 SVG), admin.css (adm- 접두사, 기본 리셋 포함)
scripts/collection/admin_collector.py   공개 자료 수집
scripts/admin/evaluate_admin.py         검증 스크립트
data/admin/   sources(승인 출처) · raw · seed · eval · models
data/rag/admin/public_policy.json       공개 근거 42문단
```

## 5. 데이터 출처

| 자료 | 용도 | 근거 |
|---|---|---|
| 위키문헌 전자상거래법(고정 판) | 청약철회 7일 등 정책 근거 | 공공 저작물, 판 번호 고정 |
| 위키문헌 소비자기본법(고정 판) | 피해 구제·분쟁 근거 | 공공 저작물 |
| 삼성 SSD 보증 안내 | 제조사 보증 근거 | robots 허용 확인 |
| 2runo/Curse-detection-data | 욕설 감지 학습·평가 | MIT, 커밋 고정 |
| 팀 고객 쪽 제조사 문서 | 기술 문의 근거 | 팀 수집 자료 재사용 |
| 빌드와이즈 내부 문서 | 기업 정책·AS 절차·FAQ·악성 응대 | 직접 작성(가상) |

거절한 출처와 이유는 `data/admin/sources/approved_sources.json`에 함께 적었습니다.

## 6. 검증 요약

자세한 내용: `docs/admin/검증/어드민_검증_리포트.md`

| 항목 | 방식 | 결과 |
|---|---|---|
| 욕설 감지 | 평가 30% 분할 | 사전만 P 0.965 / R 0.541 → 사전+분류기 F1 0.793. 사전에 걸리면 HIGH, 분류기만 걸리면 REVIEW |
| 정책 RAG | 16문항 | 키워드+벡터 hit@3 0.938, MRR 0.797 (키워드만 hit@3 0.875) |
| 이슈 분류 | 48건 | 로컬 규칙 유형 0.708·팀 0.833 → OpenAI 유형 0.896·팀 0.896, 근거 인용률 0.917 (OpenAI는 지시문 보강 전 측정) |
| API·단위 | pytest 22개 | 권한 401·403, 없는 기록 404, 팀 테이블 읽기(고객 상세·결제 분야), 이벤트 순번, 인증번호, 인용 조작 차단, **팀 사본 칼럼 = 팀 ERD**, 어드민 테이블 `admin_` 접두사 |

## 7. 팀 파일 영향

- **수정한 팀 파일: 0개** (2026-11-24 `git status` 확인, 모두 `??` 새 파일). 11-23에 고쳤던 `frontend/src/main.tsx`는 원래대로 되돌렸습니다.
- 팀 테이블은 칼럼을 바꾸지 않고 ID로만 참조합니다(외래키 제약 없음). 팀 quotes에 상담 ID가 없어 "상담 종료 전 30일 안 같은 손님의 최근 결제"로 이어 붙입니다. `SellerWorkspace`(LSH 담당), `app/main.py`는 건드리지 않았습니다.
