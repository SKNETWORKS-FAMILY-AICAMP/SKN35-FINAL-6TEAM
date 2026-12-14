# 가구 어드민 공동 E2E 검증 체크리스트

기준은 팀 저장소 `dev 848f709`, 대상은 가구 회사 `2026113001`이다. 경민은 고객 이력과 원본 SQL을, 어드민 담당자는 기업 로그인·수집·티켓 처리를 확인한다. 합성 데이터가 있는 격리된 개발 DB 한 곳에서 같은 세션과 견적을 사용한다.

| 항목 | 2026-12-11 확인 결과 |
|---|---|
| 가구 마이그레이션 001~009 | **PASS**. 빈 MySQL 8.4.13에서 기존 시험의 SQL 블록, 합성 회사 INSERT와 COMMIT이 완료됐다. 009에 정의된 테이블 25개·VIEW 6개의 이름과 종류가 일치했고 6개 VIEW를 모두 조회했다. 시험 계정은 일회용 DB의 root였다. |
| ① 고객 이력 · ② 실제 기업 로그인 | 공동 E2E 실행 전 |
| ③ 상품·구매 요청 표시 | **MySQL 조회 API 두 개 FAIL**. 합성 직원 세션과 `admin_interior_records`의 종류별 1행으로 실제 라우터를 호출하면 둘 다 HTTP 500이다. `interior_views.py` 23행에서 `_MySQLCursor`를 직접 순회해 `TypeError: '_MySQLCursor' object is not iterable`가 발생했다. 준비된 어드민 행으로 조회 단계만 재현했다. |
| ④ 중복 방지 · ⑤ 원본 상태 보존 | 공동 E2E 실행 전. ③의 목록 API와 독립적으로 진행할 수 있다. |

## 마이그레이션 실행 근거

이 채팅의 로컬 HEAD는 `b449fa6`이고 가구 SQL은 008까지만 있었다. 원격 `dev 848f709`에서 시험 파일과 SQL 9개를 임시 폴더로 읽어 GitHub 파일 해시와 대조했다. Mac에서 Windows용 `mysqld.exe` 기동만 Docker로 대체했다. 임시 검증 스크립트는 `storefront()`의 `with conn.cursor()` 블록 전체를 원본에서 추출해 실행했다. 파일명 정렬, 007의 TiDB 전용 `AUTO_ID_CACHE` 한 문장 제외, 파일마다 `cur.execute(sql)`와 모든 `cur.nextset()` 처리, 합성 회사 삽입과 커밋까지 포함한다. 고객 상담 모델을 부르는 전체 `--check-api` 경로는 실행하지 않았다. [원본 시험 블록](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/blob/848f709/scripts/rag_ml/interior_sft/api_trial.py#L79)

실행한 명령을 아래에 기록한다. `trial_dir`은 검증한 dev 파일과 시험 보조 스크립트를 둔 임시 디렉터리이고, 비밀번호 파일은 해당 시험 전용이다.

```bash
docker run --pull=never --rm -d --name "$trial_container" --tmpfs /var/lib/mysql \
  --publish 127.0.0.1::3306 \
  --mount "type=bind,src=$trial_dir/mysql-password,dst=/run/secrets/mysql-password,readonly" \
  -e MYSQL_ROOT_PASSWORD_FILE=/run/secrets/mysql-password mysql:8.4 \
  --mysqlx=0 --innodb-buffer-pool-size=64M
docker port "$trial_container" 3306/tcp
.venv/bin/python -B "$trial_dir/verify.py" "$trial_dir" 62856
```

```text
MySQL 8.4.13 connector 26.10.0
PASS 001, 002, 003, 004, 005, 006, 007, 008, 009 and synthetic company insert/commit
PASS 25 admin tables, 6 matching and readable admin views, 1 synthetic company
```

다시 확인하려면 009가 있는 dev 작업 폴더에서 다음을 실행한다. 위와 같이 새로 띄운 일회용 MySQL의 로컬 포트와 전용 비밀번호를 입력한다. 두 업무 스키마 중 하나라도 존재하면 DDL 실행 전에 중단한다.

```bash
.venv/bin/python - <<'PY'
import ast
from getpass import getpass
from pathlib import Path
import mysql.connector

repo = Path.cwd()
files = sorted((repo / "backend/app/db/sql/interior/migrations").glob("*.sql"))
assert [f.name[:3] for f in files] == [f"{n:03}" for n in range(1, 10)]
path = repo / "scripts/rag_ml/interior_sft/api_trial.py"
tree = ast.parse(path.read_text("utf8"))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "storefront")
block, = [n for n in ast.walk(fn) if isinstance(n, ast.With)
          and ast.unparse(n.items[0].context_expr) == "conn.cursor()"]
port = int(getpass("일회용 MySQL의 로컬 포트: "))
with mysql.connector.connect(host="127.0.0.1", port=port, user="root",
                             password=getpass("일회용 비밀번호: ")) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name IN ('dev_database','buildwise_interior')")
        assert cur.fetchone()[0] == 0, "빈 시험 인스턴스 필요"
    exec(compile(ast.Module(body=[block], type_ignores=[]), str(path), "exec"),
         {"REPO": repo, "conn": conn})
    print("PASS 001~009 및 합성 회사 커밋")
PY
```

아래 체크리스트의 원본 조회 SQL 8개와 단계별 SQL 블록 7개도 같은 일회용 인스턴스에서 실행했다. 준비용 합성 데이터 트랜잭션은 롤백했다. 실제 서비스 계정의 권한과 브라우저 E2E는 공동 검증에서 판정한다.

## 실행 환경과 원본 조회 권한

- [ ] DB 담당자는 `PARTS_MYSQL_*`와 `INTERIOR_MYSQL_*`가 모두 검증용 인스턴스를 가리키는지 확인한다. 가구 데이터가 있는 스키마 이름은 `buildwise_interior`다. 원본 조회는 `app.db.connection.get_connection()`의 **팀 계정**으로, MySQL 어드민 저장은 `INTERIOR_MYSQL_*`의 **가구 어드민 계정**으로 실행된다. 팀 계정은 기본 DB `dev_database`로 접속한 뒤 가구 스키마를 읽는다. 둘의 접근 경로를 각각 시험한다.
- [ ] 저장소 루트에서 서비스와 같은 설정으로 아래 명령을 실행한다. 기대 결과는 종료 코드 0과 VIEW 6개 조회 성공이다. 가구 상품·견적·견적품목 VIEW는 정상이어도 항상 0행이다.

```bash
uv run --directory backend --no-sync python -m app.admin.mysql_migrate --storefront interior --check
```

- [ ] **팀 계정의 실제 읽기 권한**은 다음 명령으로 따로 확인한다. 회사별 1행만 읽고 내용은 출력하지 않는다. `읽기 성공 / 0행`은 권한 오류와 구별한다. ①~④에 사용할 상담·메시지·상품·구매 요청·이슈는 해당 단계를 판정할 때 실제 행이 있어야 한다. `agent_events`가 비어 있으면 권한은 확인할 수 있지만 이벤트 수집은 별도 미검증이다.

```bash
uv run --directory backend --no-sync python - <<'PY'
from contextlib import closing
from app.db.connection import get_connection

company = 2026113001
queries = {
    "기업": "SELECT company_id, domain_id, name FROM companies WHERE company_id=%s",
    "계정": "SELECT account_id, role, created_at, login_id, LENGTH(password_hash) FROM accounts WHERE company_id=%s",
    "상담": "SELECT session_id, customer_id, created_at, status, last_event_seq, requirements FROM consultation_sessions WHERE company_id=%s",
    "메시지": "SELECT session_id, message_id, role, created_at, content FROM consultation_messages WHERE company_id=%s",
    "이벤트": "SELECT session_id, seq, type, status, occurred_at, message FROM agent_events WHERE company_id=%s",
    "이슈": "SELECT issue_id, session_id, kind, status, reason, created_at FROM issues WHERE company_id=%s",
    "상품": "SELECT catalog_item_id, sku, category, name, color, price, stock, image_url, specs FROM catalog_items WHERE company_id=%s",
    "구매 요청과 견적": "SELECT p.request_id, p.quote_id, p.status, p.requested_at, q.currency, q.total_amount FROM purchase_requests p JOIN reference_quotes q ON q.company_id=p.company_id AND q.quote_id=p.quote_id WHERE p.company_id=%s",
}
with closing(get_connection()) as db, db.cursor(buffered=True) as cur:
    db.database = "buildwise_interior"
    cur.execute("SELECT DATABASE(), CURRENT_USER(), @@server_uuid")
    print("원본 조회 연결", cur.fetchone())
    for label, sql in queries.items():
        cur.execute(sql + " LIMIT 1", (company,))
        print(label, "읽기 성공", "1행" if cur.fetchone() is not None else "0행")
PY
```

- [ ] 전용 개발 서버 한 대에서 아래처럼 기동한다. 자동 폴링을 끄면 로그인 세션 교환 때마다 수집이 정확히 한 번 실행되어 재수집 전후를 구별하기 쉽다. 이후 “재수집”은 **기업 로그인 상태에서 같은 브라우저로 `POST /api/interior-admin/company-admin-session`을 다시 보내고 HTTP 200과 `team_counts`를 확인**하는 절차다. 브라우저 네트워크 탭에서 해당 요청을 재전송해도 된다.

```bash
ADMIN_DB_BACKEND=mysql ADMIN_INTAKE_POLL=0 uv run --directory backend --no-sync uvicorn app.admin.server:app --host 127.0.0.1 --port 8000
# 다른 터미널
npm --prefix frontend run dev
```

## ① 기존 고객 상담과 구매 이력

- [ ] 테스트 고객으로 가구 고객 화면에 로그인한다. 본인이 이미 주고받은 상담 1건과 구매 내역 1건을 고른다. 데이터가 없으면 개발용 고객 화면에서 상담·견적 확인·모의 구매를 한 번 진행한다. SQL 클라이언트 한 연결에서 아래 입력값을 실제 합성 데이터 값으로 바꾼다. `@sku`에는 그 구매의 품목 SKU를 넣는다. 뒤의 SQL도 같은 연결에서 실행하고 재조회할 때는 새 커밋이 보이도록 자동 커밋을 사용한다.

```sql
USE buildwise_interior;
SET @co = 2026113001, @customer = 0, @sku = '합성 SKU 입력';
SET @sid = CAST('상담 UUID 입력' AS CHAR CHARACTER SET ascii) COLLATE ascii_bin;
SET @quote = CAST('견적 UUID 입력' AS CHAR CHARACTER SET ascii) COLLATE ascii_bin;
SET @tag = CONCAT('QA-interior-', UUID());

SELECT m.message_id, m.role, m.content
FROM consultation_sessions s JOIN consultation_messages m USING (company_id, session_id)
WHERE s.company_id=@co AND s.customer_id=@customer AND s.session_id=@sid
ORDER BY m.message_id;

SELECT q.quote_id, q.total_amount, q.consent_snapshot->>'$.quote_id' AS receipt_quote,
       i.source_ref AS sku, i.quantity, i.unit_price
FROM consultation_sessions s JOIN reference_quotes q USING (company_id, session_id)
JOIN reference_quote_items i USING (company_id, quote_id)
WHERE s.company_id=@co AND s.customer_id=@customer AND s.session_id=@sid
  AND q.quote_id=@quote AND q.consent_snapshot IS NOT NULL;
```

- [ ] **PASS** — 고객 세션으로 `GET /api/interior-consult/sessions/{session_id}/messages`와 `GET /api/interior-consult/purchases`가 200이다. 대화의 ID·역할·내용·순서와 구매의 견적 ID·SKU·단가·합계가 SQL과 일치한다. 구매 API는 페이지 단위이므로 오래된 건은 `offset`으로 이동한다. 고객 구매 이력의 원본은 `reference_quotes.consent_snapshot`이다.

## ② 실제 가구 기업 로그인

- [ ] 별도 브라우저 프로필에서 **기업 → 인테리어 기업**을 선택하고 개발용 가구 관리자 계정으로 로그인한다. 네트워크 탭에서 `POST /api/interior-admin/session`과 뒤이은 `POST /api/interior-admin/company-admin-session`이 모두 200인지 확인한다. 첫 요청은 `X-Interior-Admin-Request: 1`을 사용한다.
- [ ] 두 번째 응답의 `role=ADMIN`, `user_id`, `team_counts`를 확인한다. 팀 모드와 가구 직원 세션 쿠키가 설정되고, 같은 브라우저의 `GET /api/auth/me?storefront=interior`가 같은 직원 번호를 반환해야 한다. 쿠키 값은 기록하지 않는다.
- [ ] 아래 SQL로 같은 직원의 RDS 형식 MySQL 세션 생성을 확인한다. 로그인 전 행 수를 기록한 뒤 전용 환경에서 1회 로그인하면 1건 증가해야 한다. 이때의 `CURRENT_USER()`·서버 UUID는 **어드민 서비스와 같은 접속 설정**에서 확인한다. 운영 RDS 접속은 필요하지 않다.

```sql
SELECT DATABASE(), CURRENT_USER(), @@server_uuid;
SELECT st.staff_id, COUNT(*) AS session_count, MAX(s.created_at) AS last_created
FROM admin_staff st JOIN admin_sessions s ON s.staff_id=st.staff_id
WHERE st.login_id='team-pc-admin'
GROUP BY st.staff_id;
```

`team-pc-admin`은 이 버전에서 두 도메인이 각자 자기 DB 안에 사용하는 내부 직원 로그인 ID다. **PASS**는 가구 DB 행과 응답 직원 번호가 일치하고 실제 어드민 세션이 생성된 경우다.

## ③ 같은 상품과 구매 요청이 어드민에 표시되는지

- [ ] 다음 SQL로 **원본 → 수집본**을 대조한다. 왼쪽 조인은 원본이 있지만 수집본이 빠진 경우에도 원본 행을 남긴다.

```sql
SELECT c.catalog_item_id, c.sku, c.name, c.price, c.stock, r.source_id,
       r.payload->>'$.sku' AS copied_sku, r.payload->>'$.price' AS copied_price,
       r.payload->>'$.stock' AS copied_stock
FROM catalog_items c LEFT JOIN admin_interior_records r
  ON r.company_id=c.company_id AND r.storefront='interior' AND r.kind='catalog'
  AND r.source_id=CAST(c.catalog_item_id AS CHAR)
WHERE c.company_id=@co AND c.sku=@sku;

SELECT p.request_id, p.quote_id, p.status, q.currency, q.total_amount, r.source_id,
       r.payload->>'$.request_id' AS copied_request, r.payload->>'$.quote_id' AS copied_quote,
       r.payload->>'$.status' AS copied_status, r.payload->>'$.total_amount' AS copied_total
FROM purchase_requests p JOIN reference_quotes q USING (company_id, quote_id)
LEFT JOIN admin_interior_records r
  ON r.company_id=p.company_id AND r.storefront='interior' AND r.kind='purchases'
  AND r.source_id=CAST(p.request_id AS CHAR)
WHERE p.company_id=@co AND p.quote_id=@quote;
```

- [ ] **구매 요청 원본이 0행이면** ①의 구매 성공과 별개로 기록한다. 현재 고객 구매 경로는 견적·품목·동의 스냅샷을 저장하고, 어드민은 별도 `purchase_requests`를 읽는다. 어드민 수집 검증용으로 이미 요청이 있는 합성 견적을 선택하거나, 담당자가 격리 개발 DB에서 아래 준비 SQL을 1회만 실행하고 재수집한다. 이 경우 결과에는 **준비한 요청의 수집**으로 표시한다.

```sql
INSERT INTO purchase_requests (company_id, quote_id, idempotency_key)
SELECT q.company_id, q.quote_id, CONCAT('QA-request-', q.quote_id)
FROM reference_quotes q JOIN consultation_sessions s USING (company_id, session_id)
WHERE q.company_id=@co AND q.quote_id=@quote AND s.session_id=@sid AND s.customer_id=@customer
  AND NOT EXISTS (SELECT 1 FROM purchase_requests p WHERE p.company_id=q.company_id AND p.quote_id=q.quote_id);
```

- [ ] **수집 → 화면**은 기업 세션에서 ‘가구 상품·재고’와 ‘가구 구매 요청’을 연다. `GET /api/admin/interior/catalog?storefront=interior`, `GET /api/admin/interior/purchases?storefront=interior`가 모두 200이고, 동일 SKU의 가격·수량과 동일 요청 번호의 견적 ID·상태·금액이 SQL 및 화면과 일치해야 **PASS**다. 합계는 숫자로 비교한다. 현재 재현된 500에서는 DB 수집 결과와 API·화면 결과를 따로 기록한다.

## ④ 이슈 1건이 티켓 1건이 되고 재수집에도 중복되지 않는지

- [ ] 격리 DB에서 위 상담에 합성 이슈를 한 번 만든다. 동일 테스트 동안 `@tag`를 유지한다. `@issue`가 한 건의 원본을 가리키고 `@before_status='received'`인지 확인한다. 이것이 ⑤의 비교 기준이다.

```sql
INSERT INTO issues (company_id, session_id, kind, status, reason)
SELECT s.company_id, s.session_id, 'claim', 'received', @tag
FROM consultation_sessions s
WHERE s.company_id=@co AND s.session_id=@sid AND s.customer_id=@customer
  AND NOT EXISTS (SELECT 1 FROM issues i WHERE i.company_id=@co AND i.session_id=@sid AND i.reason=@tag);
SET @issue = (SELECT issue_id FROM issues WHERE company_id=@co AND session_id=@sid AND reason=@tag);
SET @before_status = (SELECT status FROM issues WHERE company_id=@co AND issue_id=@issue);
SELECT @issue, @before_status;
```

- [ ] 재수집 전, 아래 쿼리의 `mappings`·`tickets`가 0인지 확인한다. 재수집 후 같은 쿼리를 실행하고, 한 번 더 재수집해 반복한다. 두 수집 요청 모두 200이어야 한다.

```sql
SELECT COUNT(*) AS mappings, MIN(ticket_id) AS mapped_ticket
FROM admin_intake_issues WHERE storefront='interior' AND company_id=@co AND issue_id=@issue;

SELECT COUNT(*) AS tickets, MIN(t.ticket_id) AS ticket_id, MIN(t.status) AS ticket_status
FROM admin_team_session_map m JOIN admin_tickets t ON t.consultation_id=m.consultation_id
WHERE m.company_id=@co AND m.session_id=@sid AND t.classified_by='team-recorder'
  AND t.type='CLAIM' AND t.title=@tag;
```

- [ ] **PASS** — 수집 전 `0/0`, 1회 후 `1/1`, 2회 후에도 `1/1`이다. 두 쿼리의 티켓 ID가 같고 수집 사이에도 유지된다. 새 티켓의 상태는 `NEW`다. 매핑과 테스트 제목으로 티켓 실물을 각각 세므로 매핑 없는 중복 티켓도 드러난다.

## ⑤ 티켓 처리 상태를 연결된 원본에 반영하고 재발 확인

2026-12-14 작업본부터 ⑤의 판정 기준을 변경했다. 수집기는 원본을 읽기만 한다. 인증된 관리자가 연결된 티켓의 상태를 저장하면 같은 기업·상담·이슈의 `issues.status`만 갱신한다. 관리자 직원 번호와 상담 원본 계정 번호는 별개이므로 담당자와 메모는 어드민에서 관리한다.

- [ ] MySQL 모드에서는 해당 판매점 어드민 계정에 원본 이슈 조회와 상태 열 수정 권한이 있어야 한다. SQLite 팀 모드에서는 팀 DB 계정이 원본을 갱신한다. 가구 상담 기록 계정은 `buildwise_interior.issues`에 오류를 등록할 수 있어야 한다.
- [ ] 최초 수집, 분류, 처리 중, 완료 시 각각 `NEW → received`, `CLASSIFIED → classified`, `IN_PROGRESS → working`, `DONE → done`을 대조한다. 다른 회사와 다른 상담의 원본은 변경되지 않아야 한다.

- [ ] 기업 관리자가 ‘상담·이슈’에서 ④의 티켓을 열어 완료하고 메모에 `@tag` 값을 넣는다. `PATCH /api/admin/tickets/{ticket_id}?storefront=interior`가 200이고 응답의 `ticket.status`가 `DONE`인지 확인한다. API로 수행하면 본문은 `{"status":"DONE","memo":"위에서 만든 QA 태그 값"}`이다.
- [ ] 아래 SQL을 **완료 직후와 재수집 성공 직후**에 각각 실행한다. ④의 두 개수 쿼리도 다시 확인한다.

```sql
SELECT i.issue_id, i.status AS original_status, @before_status AS baseline,
       t.ticket_id, t.status AS admin_status, t.closed_at
FROM issues i JOIN admin_intake_issues x
  ON x.storefront='interior' AND x.company_id=i.company_id AND x.issue_id=i.issue_id
JOIN admin_tickets t ON t.ticket_id=x.ticket_id
WHERE i.company_id=@co AND i.session_id=@sid AND i.issue_id=@issue;

SELECT l.ticket_id, l.action, l.memo FROM admin_ticket_logs l
JOIN admin_intake_issues x ON x.ticket_id=l.ticket_id
WHERE x.storefront='interior' AND x.company_id=@co AND x.issue_id=@issue
  AND l.action='UPDATED' AND LOCATE(@tag,l.memo)>0;
```

- [ ] **PASS** — 완료 직후와 재수집 후 모두 같은 티켓이 `DONE`이고 `closed_at`이 채워져 있다. 원본은 `received`에서 `done`으로 바뀌고, 담당자·완료 메모가 유지되며 매핑과 티켓은 각각 1건이다.
- [ ] 별도 시험 상담에서 답변 생성 시 503을 두 번 재현한다. 원본 `system_failure` 한 건이 관리자 `ERROR` 한 건으로 접수돼야 한다. 완료 후 같은 상담에서 다시 장애를 일으키면 새 이슈 번호와 새 `NEW` 티켓이 하나씩 생기고 기존 완료 건은 유지된다. 입력 오류(422)는 장애로 접수하지 않는다.
- [ ] PC에서도 `BUILDWISE_RECORDER=on`, `BUILDWISE_RECORDER_ISSUES=1`로 재시도 가능한 실패를 재현한다. 완료된 실행의 동일 이벤트를 다시 전달해도 새 티켓이 생기지 않아야 한다.
- [ ] 원본 저장 실패를 재현한 뒤 상태와 메모가 유지되는지 확인한다. SQLite와 원본은 별도 트랜잭션이므로 원본만 먼저 반영됐다면 같은 요청으로 재시도한다. 이전 버전에서 관리자만 완료된 건은 해당 티켓에 `{"status":"DONE"}`만 다시 PATCH하면 기존 완료 시각과 메모를 유지하면서 원본을 복구한다. 일괄 변경은 하지 않는다.

실행 기록에는 단계별 PASS·FAIL·미실행, HTTP 상태, 합성 세션·견적·요청·이슈·티켓 ID와 비교값만 남긴다. 고객 원문과 계정 비밀값은 기록할 필요가 없다.

**기준 코드** · [가구 원본 조회](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/blob/848f709/backend/app/admin/intake/sources/interior.py) · [VIEW 검사](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/blob/848f709/backend/app/admin/mysql_migrate.py) · [수집과 중복 방지](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/blob/848f709/backend/app/admin/intake/poller.py) · [고객 구매 이력](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/blob/848f709/backend/app/recorder/interior.py) · [가구 수집본 조회](https://github.com/SKNETWORKS-FAMILY-AICAMP/SKN35-FINAL-6TEAM/blob/848f709/backend/app/admin/interior_views.py#L23)
