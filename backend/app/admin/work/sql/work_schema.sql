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
