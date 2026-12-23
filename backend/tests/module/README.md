# 모듈(통합) 테스트

모듈이 호출됐는지뿐 아니라 **입력 → 호출 인수 → 반환값 → 다음 단계**가 올바른지 비교합니다. 실제 DB 연결, Mock DB, 로컬 Qdrant와 모의 AI 응답을 구분해 기록합니다.

## 전체 실행

프로젝트 루트에서 실행합니다. 추가 패키지를 자동 설치하지 않습니다.

```powershell
python -B backend/tests/module/run_all.py
```

프로젝트 `backend/.venv`가 있으면 그 Python을 사용합니다. 별도 실행기는 `BUILDWISE_TEST_PYTHON` 또는 `tests/config.py`로 지정합니다. Python 3.14가 필요합니다.

```powershell
# 실제 DB 접속 없이 등록 모듈 실행. DB 사례는 Blocked로 기록
python -B backend/tests/module/run.py
# 실제 DB SELECT 검사 포함
python -B backend/tests/module/run.py --with-db
# 특정 연결만
python -B backend/tests/module/run.py --test-id db-flow --with-db
# 이번 검증 결과와 기존 모델 캐시 사용
python -B backend/tests/module/run_all.py --report-dir backend/tests/system_acceptance/261130/module_refresh --model-cache backend/tests/system_acceptance/261130/cache/models
```

## DB 검사 규칙

현재 설정된 TiDB/MySQL의 기존 데이터를 읽습니다. 테스트 users·consultations·quotes 행 생성, 가격 수정, 대량 재적재, rollback 후 행 삭제 여부 검사는 이 실행기에서 제외합니다. `--full-db`는 오류를 표시하고 실행하지 않습니다.

`db_flow.py`는 cursor 경계에서 SELECT만 허용하고 commit·executemany·프로시저 호출을 거부합니다. 연결 종료 시 미완료 읽기 트랜잭션을 rollback으로 정리하며, 테스트 데이터를 생성한 뒤 되돌리는 방식과 구분합니다. DB 계정 자체의 권한을 변경하는 것은 아닙니다.

상품 PK는 현재 DB에서 선택하고, 같은 실행에서 직접 SELECT한 필드와 `list_parts` 결과를 비교합니다. 과거 PK·가격·전체 행 개수를 정답으로 고정하지 않습니다. 없는 PK는 MAX(part_id)+1로 계산해 빈 조회와 정확한 오류를 확인합니다.

분류별 최대 3개 기존 부품을 조회해 PK 정렬·분류·이름·가격·재고를 대조합니다. 상세 PK 조회는 모델명·specs JSON·전력·이미지 URL도 확인합니다. 중복/없는 PK·빈 선택·분류 불일치는 별도 검사합니다. 호환 근거는 원문 URL·발행처·조건과 DB의 판정·BIOS 필드, 선택한 부품 쌍의 근거 ID를 대조합니다.

`autocommit=False`는 실제 연결 객체의 설정을 확인하는 읽기 검사입니다. 데이터 생성·수정 여부를 확인하는 검사가 아니므로 DB 쓰기 제외 사유로 Blocked 처리하지 않습니다. 연결 종료의 rollback은 읽기 트랜잭션 정리이며 저장 후 취소 검증이 아닙니다.

DB 접속·필수 자료가 준비되지 않으면 Blocked, 기대값과 실제 반환값이 다르면 Fail입니다. 연결 성공은 전체 테이블 데이터 검증 완료를 뜻하지 않습니다.

## 등록 범위

| 모듈 | 확인하는 연결 |
|---|---|
| value-flow | 상담→검색, 설계→검증, 검증→견적의 인수·상태·근거 |
| db-flow | 실제 기존 부품 PK→DB 필드→조회 함수, 없는 PK→검증 오류 |
| graph | 재설계·수량·최종 금액·조건부 근거·중단 상태 |
| qdrant | 임시 로컬 색인의 저장·재개방·필터·출처·검색 |
| mysql | 기존 호환 근거→조회 함수→원본 URL·발행처·조건 |
| consultation-advisor | 검색 근거→AI 요청, 모의 AI 응답→답변·출처 |
| consultation-parts-db | 회사/상품 조건→SQL 인수, Mock DB 행→카탈로그 |
| consultation-service | 설문→설계, 선택→검증·견적, 로컬 응답 |
| execution-contract | DB 쓰기 차단·조회 인수 보존·실행 대상·경로 검증 |

모델 캐시가 없는 검색 검사는 기존 테스트 규칙에 따라 Blocked입니다. 라이브 LLM 답변 품질이나 실제 브라우저 E2E 합격을 뜻하지 않습니다. 현재 `catalog.json` 등록 범위이며 프로젝트 전체의 자동 통합 검사가 아닙니다.

## 결과 파일

`backend/tests/reports/<실행시각>_module/`에 XML·Excel·`execution.json`을 만듭니다. `--report-dir`을 지정하면 그 폴더 아래에 실행별 폴더를 생성합니다. 이전 실행을 덮어쓰지 않습니다.

콘솔과 실행 명세는 Pass / Fail / Blocked로 표시합니다. XML의 failure/error는 Fail, skipped는 Blocked로 해석합니다. 실제 기대·관측값은 Excel의 검증 요소 상세 및 XML checks 속성에 기록합니다. 테스트 개수와 세부 확인 항목 개수는 따로 집계하며 행 고정은 사용하지 않습니다.


## DB 현재 개수 기록

```powershell
python -B backend/tests/module/run.py --test-id db-inventory --with-db
```

기존 `.env` 연결로 하드웨어 기본 스키마와 `buildwise_interior`를 조회합니다.
기본 테이블 수, 컬럼 수 합계, 데이터 행 합계와 테이블별 컬럼·데이터 건수를 기록합니다.
고정된 과거 개수와 비교하지 않으며 0건도 유효한 현재값입니다. 데이터 내용의 정확성 검증과 구분합니다.
6개 pytest 항목 아래에 현재 테이블 수에 따른 개별 측정값이 XML·Excel에 표시됩니다.
동일 리포트 폴더의 `db_inventory.json`에 조회 시작·종료 시각과 현재 개수를 남깁니다.
접속·스키마 접근 조건 미충족은 Blocked이며 DB 쓰기·임시 데이터 생성은 하지 않습니다.
`--with-db`가 없는 실행은 DB를 연결하지 않습니다. BASE 단위테스트에는 포함하지 않습니다.


## 2026-12-03 계정·관리자 연결 추가

기존 고객 인증·PC/가구 관리자·업무·계정 변경 테스트 8개 파일을 카탈로그에 등록했습니다. 이 테스트는 실제 API/인증 코드와 Mock DB를 연결합니다. 모의 가입·재고 수정·트랜잭션 검사는 실제 TiDB에 쓰지 않습니다.

`account-db`는 기존 계정 PK→고객 조회(PC·가구), 회사 계정 목록, 고객 소유 상담 목록을 직접 SELECT와 대조합니다. 비밀번호/해시·토큰은 리포트에 기록하지 않습니다. 기존 고객/상담이 없으면 해당 검사를 Blocked로 남깁니다. `db-inventory`의 전체 테이블·컬럼·행 수 기록은 유지합니다.

```powershell
python -B backend/tests/module/run.py --test-id customer-auth --test-id pc-admin-api --test-id interior-admin-api
python -B backend/tests/module/run.py --test-id account-db --with-db
```

실제 DB 모드는 SELECT만 허용합니다. 계정 생성·수정·재적재·쓰기 후 rollback 검사는 추가하지 않습니다. 기존 계정 데이터를 이용한 로그인 비밀번호 검증은 이번 `account-db`의 PK 조회 대조와 별도 범위입니다.


## 도메인 변경은 모듈 테스트에서 검증

`domain-switch`는 PC→가구와 가구→PC를 모두 검사합니다. 고객 쿠키 분리, 대상 도메인 로그인 필요, 기업 ID 조작 방어, 로그아웃 영향, 관리자 쿠키 재사용 거부, 동일 상품 PK의 도메인별 반환 및 PC 상담 접근 차단을 확인합니다. 알 수 없는 도메인은 PC로 대체하지 않고 거부해야 합니다.

실제 HTTP 라우트·세션 저장소와 명시적 Mock DB를 사용합니다. 실제 상품 자료 전환·브라우저 화면 전환·가구 상담 엔진 완주를 통과했다고 주장하지 않습니다. 실제 DB 도메인 연결은 기존 account-db의 SELECT 대조로 별도 검증합니다.

```powershell
python -B backend/tests/module/run.py --test-id domain-switch
python -B backend/tests/module/run.py --test-id account-db --with-db
```

## 2026-12-10 범위 최신화

12월 2일 이후 구현된 검색 라우팅, 도메인 학습 자료, 호환성 사양, 가구 상담 및 견적 후속 질문 연결을 전체 실행 카탈로그에 등록했습니다. 이 6개 모듈은 기존 로컬·Mock 경계를 유지하며 실제 운영 DB에 데이터를 생성하거나 수정하지 않습니다. 시트에만 남아 있는 `test_storage_counts.py` 등 존재하지 않는 테스트는 실행 범위에 넣지 않습니다. DB 현황은 현재 `db_inventory.py`로 조회합니다.

## 2026-12-14 실행 목록 정리

판매사 정책, 이슈 이력, PC 상담·구매·계정, 가구 견적·구매 요청 확인을 모의 DB·모의 모델 기반 모듈 검사에 추가했습니다. 기존 RAG 평가와 등록된 RAG 검사 범위는 변경하지 않습니다.

`db-flow`의 중복·부재 PK, 분류 불일치와 부재 PK를 전달받은 검증 서비스의 오류 검사 2건을 SELECT 전용 목록에 복구했습니다. 가구 구매 이력 파일은 인증·요청 입력 검증 함수만 포함하고, 실제 DB 쓰기·롤백 함수와 별도 MySQL이 필요한 정책 문서 검사는 공용 실행기에서 제외합니다.
