-- 어드민 업무 실행 표 7개 (추가만). admin_schema.sql 은 그대로 두고, 팀 표에는 외래키를 걸지 않는다.

CREATE TABLE IF NOT EXISTS admin_work_runs (
  run_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  company_id     INTEGER NOT NULL,
  procedure      VARCHAR(20) NOT NULL,
  entry          VARCHAR(10) NOT NULL CHECK (entry IN ('EVENT', 'CUSTOMER')),
  source_ref     VARCHAR(100) NOT NULL,
  status         VARCHAR(20) NOT NULL CHECK (status IN
                 ('RUNNING', 'WAITING_APPROVAL', 'ESCALATED', 'COMPLETED', 'REJECTED', 'FAILED')),
  parent_run_id  INTEGER REFERENCES admin_work_runs(run_id),
  created_at     VARCHAR(30) NOT NULL,
  updated_at     VARCHAR(30) NOT NULL,
  UNIQUE (procedure, source_ref)
);

CREATE TABLE IF NOT EXISTS admin_work_steps (
  step_id            INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id             INTEGER NOT NULL REFERENCES admin_work_runs(run_id),
  seq                INTEGER NOT NULL,
  role               VARCHAR(20) NOT NULL,
  kind               VARCHAR(10) NOT NULL CHECK (kind IN ('COLLECT', 'DRAFT', 'REVIEW', 'ACTION', 'APPROVAL')),
  status             VARCHAR(10) NOT NULL CHECK (status IN ('OK', 'REJECTED', 'ERROR', 'WAITING')),
  attempt            INTEGER NOT NULL DEFAULT 1,
  input              TEXT,
  output             TEXT,
  check_result       TEXT,
  reason             TEXT NOT NULL DEFAULT '',
  rule_version       VARCHAR(30) NOT NULL,
  model_version      VARCHAR(80),
  prompt_version     VARCHAR(30),
  approval_required  INTEGER NOT NULL DEFAULT 0,
  approved_by        INTEGER REFERENCES admin_staff(staff_id),
  created_at         VARCHAR(30) NOT NULL,
  UNIQUE (run_id, seq)
);

CREATE TABLE IF NOT EXISTS admin_tool_runs (
  tool_run_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id       INTEGER NOT NULL REFERENCES admin_work_runs(run_id),
  tool         VARCHAR(40) NOT NULL,
  params       TEXT NOT NULL,
  ok           INTEGER NOT NULL,
  result       TEXT NOT NULL,
  error        TEXT,
  created_at   VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_team_requests (
  request_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id        INTEGER NOT NULL REFERENCES admin_work_runs(run_id),
  from_role     VARCHAR(20) NOT NULL,
  to_role       VARCHAR(20) NOT NULL,
  form_id       VARCHAR(30) NOT NULL,
  form_version  INTEGER NOT NULL,
  request       TEXT NOT NULL,
  response      TEXT,
  status        VARCHAR(10) NOT NULL CHECK (status IN ('OK', 'REJECTED', 'ERROR')),
  attempt       INTEGER NOT NULL,
  created_at    VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_stock_items (
  part_id       INTEGER PRIMARY KEY,                -- 팀 parts.part_id
  safety_stock  INTEGER NOT NULL CHECK (safety_stock >= 0),
  order_qty     INTEGER NOT NULL CHECK (order_qty > 0)
);

CREATE TABLE IF NOT EXISTS admin_stock_moves (
  move_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  part_id      INTEGER NOT NULL REFERENCES admin_stock_items(part_id),
  delta        INTEGER NOT NULL CHECK (delta <> 0),
  reason       VARCHAR(100) NOT NULL,
  source_ref   VARCHAR(100) NOT NULL,
  approved_by  INTEGER REFERENCES admin_staff(staff_id),
  run_id       INTEGER REFERENCES admin_work_runs(run_id),
  created_at   VARCHAR(30) NOT NULL,
  UNIQUE (source_ref, part_id)
);

CREATE TABLE IF NOT EXISTS admin_outputs (
  output_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      INTEGER NOT NULL REFERENCES admin_work_runs(run_id),
  kind        VARCHAR(20) NOT NULL,
  path        TEXT NOT NULL,
  version     INTEGER NOT NULL,
  status      VARCHAR(10) NOT NULL CHECK (status IN ('DRAFT', 'CONFIRMED', 'REJECTED')),
  lines       TEXT NOT NULL,
  created_at  VARCHAR(30) NOT NULL
);

-- 입고 업무 (2026-12-30 사용자 지시: 서류로 돌아가는 입고).
-- 한 발주에 여러 차례 입고가 올 수 있으므로 거래 번호에 UNIQUE 를 두지 않는다.
CREATE TABLE IF NOT EXISTS admin_inbound (
  inbound_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  transaction_id  VARCHAR(60) NOT NULL,              -- 서류의 공통 거래 번호
  storefront      VARCHAR(10) NOT NULL,              -- pc | interior
  supplier        VARCHAR(100) NOT NULL DEFAULT '',
  order_no        VARCHAR(60) NOT NULL DEFAULT '',
  memo            VARCHAR(300) NOT NULL DEFAULT '',
  -- DRAFT 올림 → REVIEWED 에이전트가 봄 → CONFIRMED 사람이 '이상없음'
  -- → LINKED 재고에 연동함. REJECTED 는 서류를 다시 봐야 하는 건.
  status          VARCHAR(10) NOT NULL DEFAULT 'DRAFT'
                  CHECK (status IN ('DRAFT', 'REVIEWED', 'CONFIRMED', 'LINKED', 'REJECTED')),
  run_id          INTEGER REFERENCES admin_work_runs(run_id),
  created_by      INTEGER REFERENCES admin_staff(staff_id),
  created_at      VARCHAR(30) NOT NULL,
  decided_at      VARCHAR(30)
);

-- 품목 줄. 봇이 읽은 값(read_*)과 사람이 고친 값(fixed_*)을 함께 둔다.
-- 확정 값 = fixed_* 가 있으면 그것, 없으면 read_*.
CREATE TABLE IF NOT EXISTS admin_inbound_lines (
  line_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  inbound_id      INTEGER NOT NULL REFERENCES admin_inbound(inbound_id),
  item_key        VARCHAR(60) NOT NULL DEFAULT '',   -- 서류에 적힌 품목 키 (PC=part_id, 가구=SKU)
  part_id         INTEGER,                           -- 맞춘 팀 parts.part_id. 못 맞추면 NULL
  name            VARCHAR(200) NOT NULL DEFAULT '',
  spec            VARCHAR(100) NOT NULL DEFAULT '',
  read_ordered    INTEGER NOT NULL DEFAULT 0,
  read_received   INTEGER NOT NULL DEFAULT 0,
  read_accepted   INTEGER NOT NULL DEFAULT 0,
  read_rejected   INTEGER NOT NULL DEFAULT 0,
  read_unit       INTEGER NOT NULL DEFAULT 0,
  fixed_accepted  INTEGER,
  fixed_rejected  INTEGER,
  invoiced        INTEGER NOT NULL DEFAULT 0,        -- 거래명세서가 청구한 수량
  invoice_unit    INTEGER NOT NULL DEFAULT 0,
  UNIQUE (inbound_id, item_key)
);

-- 올린 서류 한 장. 같은 파일을 두 번 올리면 해시로 알아본다.
CREATE TABLE IF NOT EXISTS admin_inbound_files (
  file_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  inbound_id  INTEGER NOT NULL REFERENCES admin_inbound(inbound_id),
  kind        VARCHAR(10) NOT NULL,                  -- PO | RECEIPT | INVOICE | PAYMENT | UNKNOWN
  filename    VARCHAR(200) NOT NULL,
  sha256      VARCHAR(64) NOT NULL,
  path        TEXT NOT NULL,
  result      VARCHAR(10) NOT NULL DEFAULT 'ok',     -- ok | partial | failed
  detail      TEXT NOT NULL DEFAULT '{}',            -- 읽은 자리(시트·셀, 표·행)와 거친 글자
  created_at  VARCHAR(30) NOT NULL,
  UNIQUE (inbound_id, sha256)
);

-- 거래처 (2026-12-30 사용자 지시: 늘 같은 회사에 보내니 양식을 저장해 둔다).
CREATE TABLE IF NOT EXISTS admin_suppliers (
  supplier_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  storefront   VARCHAR(10) NOT NULL,                  -- pc | interior
  name         VARCHAR(100) NOT NULL,
  biz_no       VARCHAR(20) NOT NULL DEFAULT '',       -- 사업자 번호
  person       VARCHAR(50) NOT NULL DEFAULT '',       -- 담당자
  contact      VARCHAR(100) NOT NULL DEFAULT '',      -- 전화·메일
  address      VARCHAR(200) NOT NULL DEFAULT '',
  place        VARCHAR(100) NOT NULL DEFAULT '',      -- 늘 받는 납품 장소
  terms        VARCHAR(100) NOT NULL DEFAULT '',      -- 결제 조건
  memo         VARCHAR(300) NOT NULL DEFAULT '',
  created_at   VARCHAR(30) NOT NULL,
  UNIQUE (storefront, name)
);

-- 서류에서 알게 된 품목 (2026-12-30). 가구 쪽은 팀 상품 자료가 비어 있어
-- SKU 로만 오므로 여기에 적어 두고 재고를 붙인다. 팀 parts 는 건드리지 않는다.
CREATE TABLE IF NOT EXISTS admin_catalog (
  part_id     INTEGER PRIMARY KEY,                    -- SKU 숫자. DB 가 회사별로 갈려 있어 겹치지 않는다
  sku         VARCHAR(60) NOT NULL,                   -- 서류에 적힌 그대로
  name        VARCHAR(200) NOT NULL DEFAULT '',
  spec        VARCHAR(100) NOT NULL DEFAULT '',
  unit_price  INTEGER NOT NULL DEFAULT 0,
  source      VARCHAR(30) NOT NULL DEFAULT '서류',
  created_at  VARCHAR(30) NOT NULL,
  UNIQUE (sku)
);

-- 발주 작업함: 발주서·지출결의서를 만드는 자리 (2026-12-30 사용자 지시).
CREATE TABLE IF NOT EXISTS admin_purchase (
  purchase_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  storefront   VARCHAR(10) NOT NULL,
  kind         VARCHAR(10) NOT NULL CHECK (kind IN ('PO', 'PAYMENT')),
  supplier_id  INTEGER REFERENCES admin_suppliers(supplier_id),
  doc_no       VARCHAR(60) NOT NULL DEFAULT '',
  due_on       VARCHAR(20) NOT NULL DEFAULT '',       -- 납기일
  period       VARCHAR(60) NOT NULL DEFAULT '',       -- 대상 기간
  memo         VARCHAR(300) NOT NULL DEFAULT '',
  -- 재고가 모자란 품목을 자동으로 채웠는가
  from_stock   INTEGER NOT NULL DEFAULT 0,
  -- DRAFT 작성 중 → REVIEWED 에이전트가 봄 → DONE 출력까지 끝남
  status       VARCHAR(10) NOT NULL DEFAULT 'DRAFT'
               CHECK (status IN ('DRAFT', 'REVIEWED', 'DONE', 'CANCELLED')),
  run_id       INTEGER REFERENCES admin_work_runs(run_id),
  created_by   INTEGER REFERENCES admin_staff(staff_id),
  created_at   VARCHAR(30) NOT NULL,
  decided_at   VARCHAR(30)
);

CREATE TABLE IF NOT EXISTS admin_purchase_lines (
  line_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  purchase_id  INTEGER NOT NULL REFERENCES admin_purchase(purchase_id),
  part_id      INTEGER,
  item_key     VARCHAR(60) NOT NULL DEFAULT '',
  name         VARCHAR(200) NOT NULL DEFAULT '',
  spec         VARCHAR(100) NOT NULL DEFAULT '',
  quantity     INTEGER NOT NULL DEFAULT 0,
  unit         INTEGER NOT NULL DEFAULT 0,
  memo         VARCHAR(200) NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_admin_purchase_lines
  ON admin_purchase_lines (purchase_id, line_id);
