# 기업 관리자 화면 점검과 기능 연결표

- 기준: `dev` `de2905c`(2026-12-01) 를 `lsh/office-pc-consult` 에 합친 판
- 목업: 어드민 담당이 준 `__v17.html`. 메뉴, 기능, 업무 흐름만 참고했고 디자인, 예시 데이터, 문구는 쓰지 않았다
- 이 문서의 상태는 저장소 코드와 공용 DB 를 직접 읽어 확인한 것이다. 목업에 적힌 구현 상태는 그대로 믿지 않았다

## 1. 점검 결과

### 실제로 있는 관리자 기능 (이번 작업 전)

- 관리자 로그인, 세션, 로그아웃: `/api/pc-admin/session`, `/api/interior-admin/session`. 쿠키 세션, 쓰기 요청은 `X-PC-Admin-Request: 1` 헤더 필요. 역할은 `admin` 만 통과
- 재고 목록과 수량 수정: `/api/pc-admin/parts`, `/api/pc-admin/parts/{id}/stock`(기대 수량이 다르면 409). 인테리어도 같은 꼴(`/items`)
- 관리자 계정 만들기와 바꾸기: 명령줄 스크립트(`app/db/provision_pc_admin.py`, `change_admin_credentials.py`). API 는 없음

### 없던 것

- 승인함, 실행 엔진, 판매 통계, 정책 저장, 문서 색인, 직원과 인증번호 API. `backend/app/admin/` 은 TODO 뼈대다
  - 목업은 이 기능들이 "PC의 로컬 코드(커밋 전)"에 있다고 적었다. 저장소에는 없다
- 상담 기록. 상담, 메시지, 실행 이벤트, 견적은 서버 메모리에만 있었고 서버를 다시 켜면 사라졌다(`api/pc_sessions.py`, 확정 견적도 `storage: "session"`)
- 기업 전체 실행 이벤트 피드. 실시간 연결은 상담 한 건 단위 SSE 뿐이다
- AWS 배포 설정, 백엔드 Dockerfile. 문서에는 '미정'으로 적혀 있다

### 공용 DB (dev_database, 2026-12-01 읽기 전용 조회)

| 테이블                                                                                                                                                                            | 행     | 비고                                                                                                                                                           |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| parts                                                                                                                                                                             | 9,919  | 가격·재고·이미지·출처 모두 채워짐. 가격 상태는 전부 `test`(달러 참고가 × 2026-11-06 환율), 데이터 상태는 전부 `unverified`. 사람이 확인한 칸이 있는 부품 178개 |
| part_compatibility                                                                                                                                                                | 23,102 | 조건부 20,284, 지원 2,818                                                                                                                                      |
| companies / accounts                                                                                                                                                              | 1 / 1  | 가상전자(회사 1)와 관리자 계정 1개                                                                                                                             |
| consultation_sessions, consultation_messages, workflow_runs, agent_events, issues, feedback, policies, documents, reference_quotes(_items), validation_results, purchase_requests | 0      | 012·013 마이그레이션으로 만들어졌지만 쓰는 코드가 없었다                                                                                                       |

인테리어(`buildwise_interior`)도 같은 테이블 구성이고 `catalog_items` 3,322행 외에는 0행이다.

## 2. 목업 기능 연결표

상태: 연결 = 실서버에서 동작 확인 / 일부 = 한 화면 안에서 일부만 서버와 연결 / 연결 전 = 화면은 끝까지 만들었고 서버 기능이 없다. 연결 전 화면은 아래 4절의 제안 계약을 기준으로 만들었고, 서버가 404 를 주면 그 화면에 무엇이 비었는지 글로 보인다. 숫자를 만들지 않는다.

| 화면          | 기능                                                                                                                                   | 관련 API (`/api/pc-admin` 아래)                                                    | 관련 DB                                              | 상태    | 남은 일과 의존                                                                                               |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- | ---------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------------ |
| 오늘(기업 홈) | 사람이 처리할 일(승인 대기, 열린 이슈, 서버 오류), 오늘 상담 흐름(고객 상담, 업무팀, 견적, 확정), 서비스 상태, 상품 데이터             | `/consultations/summary`, `/catalog/health`, `/approvals`, `/api/health`           | sessions, runs, events, issues, parts                | 연결    | 승인 대기는 `/approvals` 가 생기면 바로 합쳐진다                                                             |
| 승인함        | 사람에게 온 이유, AI·규칙 결과, 근거 표, 승인하지 않으면/결정하면 바뀌는 것, 처리 이력, 사유 필수 결정, 결정 전 확인                   | `GET /approvals`, `POST /approvals/{id}/decision` (제안)                           | 승인 테이블 없음                                     | 연결 전 | 어드민 담당의 승인·실행 엔진                                                                                 |
| 인계·이슈     | 열린 이슈, 내게 배정·담당 놓기, 접수, 분류, 처리 중, 완료 순서의 상태 변경(완료는 확인 뒤), 다른 관리자가 먼저 바꿨으면 409, 멈춘 실행 | `GET /issues`, `PATCH /issues/{id}`                                                | issues, workflow_runs, agent_events                  | 연결    | 내부 메모·처리 이력 칸 없음(스키마), 고객 답장 기능 없음                                                     |
| 상담 기록     | 목록·상세, 고객 원문과 AI 답 구분, 처리 단계, 견적, 검증                                                                               | `/consultations`, `/consultations/{id}`, `/consultations/{id}/events`              | sessions, messages, runs, events, validation_results | 연결    | 상담 기록 저장(`BUILDWISE_RECORDER=on`)이 켜져 있어야 쌓인다                                                 |
| 고객          | 고객별 상담·확정 견적, 고객이 말한 것과 AI 추정 구분, 차단은 승인함으로                                                                | `GET /customers`, `GET /customers/{id}` (제안)                                     | accounts(고객 계정 구조 미정)                        | 연결 전 | 지금 상담은 로그인 없는 손님이라 고객 단위로 묶을 수 없다                                                    |
| 고객 반응     | 상담 목적, 예산대, 멈춘 단계, 인계 이유. 만족도·재방문은 미수집 표시                                                                   | `GET /feedback/summary`                                                            | sessions.requirements, runs, issues                  | 연결    | 만족도는 고객 화면에서 받아 `feedback` 에 저장해야 한다                                                      |
| 견적          | 초안·확정 목록, 확정 금액, 결제 아님 표시                                                                                              | `GET /quotes`                                                                      | agent_events.artifact(견적 스냅샷)                   | 연결    | 실서버 상담이 견적 단계에서 422 로 멈춰 실제 기록은 아직 0건. `reference_quotes` 는 정책 행이 생긴 뒤 옮긴다 |
| 판매 통계     | 확정 견적 기준 금액·건수·전환율, 기간 막대, 많이 나간 상품, 분류별 원한 수와 판매 수, 지표 정의                                        | `GET /sales/summary?period=` (제안)                                                | 견적 기록                                            | 연결 전 | 결제 기능이 없어 '매출'로 부르지 않는다. 어드민 담당의 통계 API                                              |
| 재고 관리     | 수량 조회·수정(PC, 인테리어)                                                                                                           | `/parts`, `/parts/{id}/stock`, 인테리어 `/items`                                   | parts, catalog_items                                 | 연결    | 입고 기록 없음                                                                                               |
| 발주서        | 승인·발송·입고 단계, 품목, 원가 없음 표시                                                                                              | `GET /purchase-orders` (제안)                                                      | 없음                                                 | 연결 전 | 어드민 담당의 발주 엔진                                                                                      |
| 상품 데이터   | 분류별 수, 가격·재고·이미지 채움, 출처·환율 기준일·가격 상태                                                                           | `/catalog/health`, 인테리어 `/api/interior-admin/catalog/health`                   | parts, part_compatibility, catalog_items             | 연결    | 인테리어 출처·환율·미검증은 카탈로그 문서 기준 값                                                            |
| 판매 정책     | 배송비·조립비·할인율·유효기간·반품 기간, 범위 검사, 바뀐 값 확인 뒤 저장, 견적 반영 여부, 변경 기록                                    | `GET /policy`, `PATCH /policy` (제안)                                              | policies(0행)                                        | 연결 전 | 지금 견적 계산은 상품 가격 합계만 쓴다. 정책 저장과 견적 반영이 함께 필요                                    |
| 기업 문서     | 색인 상태, 문단, 검색 시험, 새 문서·고치기(버전 충돌 409)                                                                              | `GET·POST /documents`, `GET·PATCH /documents/{id}`, `GET /documents/search` (제안) | documents(0행)                                       | 연결 전 | 상담 RAG 는 로컬 색인을 쓴다                                                                                 |
| AI·사람 직원  | 업무팀별 처리 방식, 최근 7일 처리·실패·p50·p95, 사람 직원 역할·권한, 초대                                                              | `GET /teams/stats`, `GET·PATCH /staff`, `GET·POST /invites` (뒤 둘 제안)           | agent_events                                         | 일부    | 토큰·비용은 기록하지 않아 미측정. 직원 변경·초대는 어드민 담당 코드                                          |
| 실행 기록     | 실행 목록, 팀, 처리 방식, 걸린 시간, 상태, 실패 사유                                                                                   | `GET /runs`                                                                        | workflow_runs, agent_events                          | 연결    |                                                                                                              |
| 성능·품질     | 평가 데이터 결과와 운영 기록 결과 구분, 표본·실패·코드 판·모델·환경                                                                    | `GET /quality/runs` (제안)                                                         | 없음                                                 | 연결 전 | 저장소에 커밋된 평가 결과 파일이 없다                                                                        |
| 음성 상담     | 단계별 p50·p95, 실패                                                                                                                   | `GET /voice/summary` (제안)                                                        | 없음                                                 | 연결 전 | 음성 쪽 측정 기록과 연결 방식 협의                                                                           |

## 3. 이번에 더한 것

### 상담 기록 저장 (`backend/app/recorder/`)

- `BUILDWISE_RECORDER=on` 일 때만 동작한다. 기본은 꺼짐
- 요청은 크기 제한 큐에 넣기만 하고 기록 스레드 하나가 쓴다. DB 가 느리거나 실패해도 상담 요청은 막히지 않는다
- 세션 하나의 기록은 한 트랜잭션으로 쓴다. 모든 문장은 다시 실행해도 같은 결과라 연결이 끊기면 같은 묶음을 다시 쓴다
- 기록하는 곳: `consultation_sessions`, `consultation_messages`, `workflow_runs`, `agent_events`, `validation_results`
- 견적은 견적팀 `task.completed` 이벤트의 `artifact`(`kind: quotation`)에 스냅샷으로 둔다. 수수료가 적용되지 않았다는 표시(`fees_applied: false`)를 같이 남긴다
- 시험 상담 구분: `requirements._source.kind` 가 `test` 또는 `live`. 기본 `test`, 배포에서만 `BUILDWISE_RECORDER_TRAFFIC=live`
- 메시지와 설문 메모는 전화번호, 이메일, 주민번호, 카드번호를 가린 뒤 저장한다
- 상담 코드에는 호출 한 줄씩만 넣었다(세션 생성, 설문, 메시지, 단독 검증, 견적, 승인). `events/service.py` 의 `SessionEventLog` 에 선택 `sink` 필드

### 관리자 API

- PC: `backend/app/api/pc_admin_ops.py`. 인테리어: `backend/app/api/interior_admin_ops.py`(상품 데이터만)
- 기존 관리자 쿠키, 쓰기 헤더, `no-store` 를 그대로 쓴다
- 모든 SQL 은 로그인한 관리자의 `company_id` 로 묶는다. 다른 회사 상담은 404
- 시험 상담은 기본으로 빼고, `include_test=true` 일 때만 센다
- `PATCH /issues/{id}` 는 기대 상태·기대 담당자를 같이 받아 다르면 409, 허용되지 않는 상태 이동은 422

### 화면 (`frontend/src/admin/`)

- 업무 순서 메뉴: 오늘 / 처리할 일 / 상담 / 판매·재고 / 기업 설정 / AI 운영. 17개 화면 모두 있다
- 업종별 용어(조립비·설치비), 분류, 부서, 팀 설명은 `domain/pc.ts`와 `domain/interior.ts`에서 관리한다. 공용 화면은 `domain/adminDomains.ts`에서 해당 업종 설정을 읽는다. 공용 컴포넌트와 화면 파일에 한 업종의 용어가 들어가면 vitest가 실패한다
- 가구 상담은 글을 만드는 AI 를 부르지 않는다. 업무팀은 도구(자료 찾기)와 규칙으로 표시하고 답도 "자료와 규칙으로 낸 답"으로 적는다. 실제 로그인에서는 상담 기록을 저장하지 않으므로 상담 관련 메뉴는 연결 전이고, 업무팀별 처리는 미측정이다
- 되돌리기 어려운 조작(이슈 완료, 승인·반려, 정책 저장)은 바뀌는 내용을 한 번 더 보이고 확인받는다
- 처리 주체(AI 호출, 규칙, 도구, 사람)는 색만이 아니라 표시 모양과 글자로 같이 나눈다

### 화면 견본 모드 (개발 서버 전용)

- 개발 서버에서 주소에 `?admin-preview` 를 붙이면(예: `http://localhost:5173/?admin-preview#admin-pc`) 관리자 API 요청을 `frontend/src/admin/preview/previewApi.ts` 가 받는다. 로그인 화면에도 개발 서버에서만 링크가 보인다
- 예시 자료는 업종별로 나눈다. PC 는 `preview/pcData.ts`, 가구는 `preview/interiorData.ts` 이고 둘 다 `preview/previewStore.ts` 의 같은 모양을 채운다. 가구 견본(`#admin-interior`)도 17개 화면이 가구 예시로 채워진다
- 화면 위에 '화면 견본' 띠가 붙는다. 바꾼 값은 그 탭에서만 남고 서버에 가지 않는다
- `import.meta.env.DEV` 분기라 배포 빌드에는 들어가지 않는다. 빌드 결과에서 예시 데이터 문자열을 찾아 0건인지 확인한다
- 서버가 없는 화면을 끝까지 만들어 보고, 서버 담당과 응답 모양을 맞춰 보는 용도다. 발표나 심사에서 실제 데이터처럼 쓰지 않는다

## 4. 팀과 정할 데이터 계약

1. 게스트 대표 계정: `consultation_sessions.customer_id` 가 필수라 회사마다 로그인할 수 없는 계정 1개(`login_id = system:pc-guest`, `role = customer`, 비밀번호 해시 자리 `!`)를 기록기가 만든다. 계정 목록 화면에서는 이 계정을 빼야 한다
2. 견적 저장 위치: `reference_quotes.policy_id` 가 필수다. 정책 v1 행이 생기면 기록기가 `reference_quotes`·`reference_quote_items` 로 옮겨 쓰도록 바꾼다
3. 이슈 메모와 처리 이력: `issues` 에는 메모·변경 시각·변경자 칸이 없다. 담당자 메모와 이력을 남기려면 칸이나 테이블 추가가 필요하다(스키마 변경이라 팀 합의 뒤)
4. 음성 상담 표시: `MessageIn` 에 채널 칸이 없어 음성으로 보낸 질문도 `text` 로 기록된다
5. 기업 전체 실행 피드: 지금 실시간은 상담 한 건 SSE 뿐이라 관리자 화면은 15초 폴링으로 읽는다
6. 서버에 없는 기능의 응답 모양은 `frontend/src/admin/contracts.ts` 에 제안 계약으로 적었다. 승인함, 발주서, 판매 통계, 정책, 문서, 직원·초대, 고객, 품질, 음성. 어드민 담당 코드가 올라오면 그 코드의 응답에 맞춰 둘 중 하나를 고치고, OpenAPI 계약(`pcSchema`)으로 옮긴 뒤 제안 타입을 지운다. 같은 기능을 따로 만들지 않는다
7. 쓰기 요청은 모두 `expected_version`(또는 기대 상태)을 보내고, 다르면 409 를 받는 것으로 맞췄다. 화면은 409 를 받으면 알리고 다시 읽는다

## 5. 확인 방법

```bash
# 백엔드
uv run --directory backend --frozen python -m pytest tests/hardware_workflow/test_consultation_recorder.py tests/hardware_workflow/test_pc_admin_ops_api.py tests/hardware_workflow/test_admin_operations.py tests/interior/test_interior_admin_ops.py -q
# 프론트
cd frontend && npx vitest run src/admin
E2E_BASE_URL=http://localhost:5173 npx playwright test e2e/admin-console.spec.ts e2e/stock-admin.spec.ts e2e/interior-admin.spec.ts
```

실서버로 볼 때는 `.env` 에 `BUILDWISE_RECORDER=on` 을 넣고 백엔드를 다시 켠 뒤, 고객 화면에서 상담을 하고 관리자 화면 위 띠의 '시험 기록 보기'를 켠다. 서버 없이 화면만 볼 때는 화면 견본 모드를 쓴다.
