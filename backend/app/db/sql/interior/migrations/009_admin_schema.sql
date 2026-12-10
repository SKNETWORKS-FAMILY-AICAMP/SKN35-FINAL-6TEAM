-- Admin-only additive migration for buildwise_interior. Do not run automatically.
USE buildwise_interior;

CREATE TABLE IF NOT EXISTS admin_departments (

  code         VARCHAR(20) PRIMARY KEY,             -- INTAKE, HANDOFF, SUPPORT, TECH, AS, CLAIM, SALES
  name         VARCHAR(50) NOT NULL,
  parent_code  VARCHAR(20),
  agent_name   VARCHAR(50),                         -- 이 부서에서 일하는 AI 에이전트
  sort_order   BIGINT NOT NULL DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_consultation_status (

  consultation_id  BIGINT UNSIGNED PRIMARY KEY,              -- 팀 consultations.consultation_id
  status           VARCHAR(20) NOT NULL CHECK (status IN ('IN_PROGRESS', 'COMPLETED', 'HANDED_OFF')),
  ended_at         VARCHAR(30),
  updated_at       VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_handoffs (

  handoff_id        BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  consultation_id   BIGINT NOT NULL,                -- 팀 consultations.consultation_id
  user_id           BIGINT NOT NULL,                -- 팀 users.user_id (손님)
  summary           TEXT NOT NULL,
  customer_request  TEXT NOT NULL,
  result_snapshot   TEXT NOT NULL,                   -- JSON: 결제 견적·감정·사람 연결 필요 여부
  check_points      TEXT NOT NULL,                   -- JSON 배열: 사람이 확인할 점
  created_by_agent  VARCHAR(80) NOT NULL,            -- 'openai:gpt-5-mini…' / 'local-rules'
  created_at        VARCHAR(30) NOT NULL,
  KEY ix_admin_handoffs_consultation (consultation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_events (

  seq              BIGINT UNSIGNED PRIMARY KEY,
  type             VARCHAR(30) NOT NULL,
  actor            VARCHAR(100) NOT NULL,
  department_code  VARCHAR(20),                      -- 2D 오피스 방
  ref_kind         VARCHAR(20),
  ref_id           BIGINT,
  message          TEXT NOT NULL,
  occurred_at      VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_work_runs (

  run_id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id     BIGINT NOT NULL,
  `procedure`      VARCHAR(20) NOT NULL,
  entry          VARCHAR(10) NOT NULL CHECK (entry IN ('EVENT', 'CUSTOMER')),
  source_ref     VARCHAR(100) NOT NULL,
  status         VARCHAR(20) NOT NULL CHECK (status IN
                 ('RUNNING', 'WAITING_APPROVAL', 'ESCALATED', 'COMPLETED', 'REJECTED', 'FAILED')),
  parent_run_id  BIGINT UNSIGNED REFERENCES admin_work_runs(run_id),
  created_at     VARCHAR(30) NOT NULL,
  updated_at     VARCHAR(30) NOT NULL,
  UNIQUE (`procedure`, source_ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_stock_items (

  part_id       BIGINT UNSIGNED PRIMARY KEY,                -- 팀 parts.part_id
  safety_stock  BIGINT NOT NULL CHECK (safety_stock >= 0),
  order_qty     BIGINT NOT NULL CHECK (order_qty > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_intake_events (
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  seq BIGINT UNSIGNED NOT NULL,
  payload JSON NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (storefront, company_id, session_id, seq),
  CHECK (storefront IN ('pc','interior')),
  CHECK (JSON_TYPE(payload) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_tasks (
  task_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  from_role VARCHAR(32) NOT NULL,
  to_role VARCHAR(32) NOT NULL,
  kind VARCHAR(40) NOT NULL,
  dedupe_key VARCHAR(160) NOT NULL,
  payload JSON NOT NULL,
  status VARCHAR(24) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  UNIQUE KEY uq_admin_tasks_dedupe (company_id, storefront, dedupe_key),
  CHECK (JSON_TYPE(payload) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_briefings (
  briefing_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  kind VARCHAR(40) NOT NULL,
  content LONGTEXT NOT NULL,
  created_at DATETIME(6) NOT NULL,
  KEY ix_admin_briefings_recent (company_id, storefront, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_abuse_hits (
  hit_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
  customer_id BIGINT UNSIGNED NOT NULL,
  words JSON NOT NULL,
  score DOUBLE NULL,
  status VARCHAR(24) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  CHECK (JSON_TYPE(words) = 'ARRAY'),
  KEY ix_admin_abuse_customer (company_id, storefront, customer_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_new_products (
  new_product_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  product_ref VARCHAR(100) NOT NULL,
  target_qty INT UNSIGNED NOT NULL,
  boosted BOOLEAN NOT NULL DEFAULT FALSE,
  ends_at DATETIME(6) NULL,
  status VARCHAR(24) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  KEY ix_admin_new_products_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_papers (
  paper_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  category VARCHAR(40) NOT NULL,
  file_key VARCHAR(512) NULL,
  extracted JSON NULL,
  status VARCHAR(24) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  CHECK (extracted IS NULL OR JSON_TYPE(extracted) = 'OBJECT'),
  KEY ix_admin_papers_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_rule_proposals (
  proposal_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  content LONGTEXT NOT NULL,
  status VARCHAR(24) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  KEY ix_admin_rule_proposals_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_intake_cursor (
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  last_seen JSON NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront),
  CHECK (JSON_TYPE(last_seen) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_users (
  company_id BIGINT UNSIGNED NOT NULL DEFAULT 2026113001,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  user_id BIGINT NOT NULL,
  display_name VARCHAR(100) NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront, user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_parts (
  company_id BIGINT UNSIGNED NOT NULL DEFAULT 2026113001,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  part_id BIGINT UNSIGNED NOT NULL,
  category VARCHAR(30) CHARACTER SET ascii NOT NULL CHECK (category IN ('cpu','motherboard','ram','gpu','storage','psu','case','cooler')),
  brand VARCHAR(80) NOT NULL,
  name VARCHAR(255) NOT NULL,
  model_number VARCHAR(150) NULL,
  specs JSON NOT NULL,
  current_price DECIMAL(14,2) NULL,
  stock_quantity INT NOT NULL DEFAULT 0,
  power_draw_w DECIMAL(8,2) NULL,
  image_url TEXT NULL,
  PRIMARY KEY (company_id, storefront, part_id),
  CHECK (storefront = 'pc'),
  CHECK (JSON_TYPE(specs) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_session_map (
  company_id BIGINT UNSIGNED NOT NULL,
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  consultation_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (company_id, session_id),
  KEY ix_admin_team_session_map_consultation (consultation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_interior_records (
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  kind VARCHAR(40) NOT NULL,
  source_id VARCHAR(128) NOT NULL,
  payload JSON NOT NULL,
  PRIMARY KEY (company_id, kind, source_id),
  CHECK (storefront = 'interior'),
  CHECK (JSON_TYPE(payload) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_staff (

  staff_id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  login_id         VARCHAR(50) NOT NULL UNIQUE,
  password_hash    VARCHAR(200) NOT NULL,
  display_name     VARCHAR(100) NOT NULL,
  role             VARCHAR(10) NOT NULL CHECK (role IN ('ADMIN', 'AGENT')),
  department_code  VARCHAR(20) REFERENCES admin_departments(code),
  status           VARCHAR(10) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'INACTIVE')),
  created_at       VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_tool_runs (

  tool_run_id  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id       BIGINT UNSIGNED NOT NULL REFERENCES admin_work_runs(run_id),
  tool         VARCHAR(40) NOT NULL,
  params       TEXT NOT NULL,
  ok           BIGINT NOT NULL,
  result       TEXT NOT NULL,
  error        TEXT,
  created_at   VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_requests (

  request_id    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id        BIGINT UNSIGNED NOT NULL REFERENCES admin_work_runs(run_id),
  from_role     VARCHAR(20) NOT NULL,
  to_role       VARCHAR(20) NOT NULL,
  form_id       VARCHAR(30) NOT NULL,
  form_version  BIGINT NOT NULL,
  request       TEXT NOT NULL,
  response      TEXT,
  status        VARCHAR(10) NOT NULL CHECK (status IN ('OK', 'REJECTED', 'ERROR')),
  attempt       BIGINT NOT NULL,
  created_at    VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_outputs (

  output_id   BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id      BIGINT UNSIGNED NOT NULL REFERENCES admin_work_runs(run_id),
  kind        VARCHAR(20) NOT NULL,
  path        TEXT NOT NULL,
  version     BIGINT NOT NULL,
  status      VARCHAR(10) NOT NULL CHECK (status IN ('DRAFT', 'CONFIRMED', 'REJECTED')),
  `lines`       TEXT NOT NULL,
  created_at  VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_runs (
  run_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  task_id BIGINT UNSIGNED NOT NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  role VARCHAR(32) NOT NULL,
  status VARCHAR(24) NOT NULL,
  attempt INT UNSIGNED NOT NULL DEFAULT 1,
  result JSON NULL,
  started_at DATETIME(6) NULL,
  ended_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_runs_task FOREIGN KEY (task_id) REFERENCES admin_tasks(task_id),
  KEY ix_admin_runs_company_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_approvals (
  approval_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  task_id BIGINT UNSIGNED NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  kind VARCHAR(40) NOT NULL,
  status VARCHAR(24) NOT NULL,
  entity_type VARCHAR(40) NULL,
  entity_id BIGINT UNSIGNED NULL,
  decided_by VARCHAR(100) NULL,
  decided_at DATETIME(6) NULL,
  payload JSON NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_approvals_task FOREIGN KEY (task_id) REFERENCES admin_tasks(task_id),
  KEY ix_admin_approvals_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_notifications (
  notification_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  task_id BIGINT UNSIGNED NOT NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  role VARCHAR(32) NOT NULL,
  agent VARCHAR(100) NULL,
  content JSON NOT NULL,
  read_at DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_notifications_task FOREIGN KEY (task_id) REFERENCES admin_tasks(task_id),
  CHECK (JSON_TYPE(content) = 'OBJECT'),
  KEY ix_admin_notifications_unread (company_id, storefront, role, read_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_sanctions (
  sanction_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  customer_id BIGINT UNSIGNED NOT NULL,
  source_hit_id BIGINT UNSIGNED NULL,
  level VARCHAR(24) NOT NULL,
  until_at DATETIME(6) NULL,
  status VARCHAR(24) NOT NULL,
  appeal LONGTEXT NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_sanctions_hit FOREIGN KEY (source_hit_id) REFERENCES admin_abuse_hits(hit_id),
  KEY ix_admin_sanctions_customer (company_id, storefront, customer_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_claims (
  claim_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  task_id BIGINT UNSIGNED NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
  type VARCHAR(32) NOT NULL,
  status VARCHAR(24) NOT NULL,
  customer_id BIGINT UNSIGNED NULL,
  content JSON NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_claims_task FOREIGN KEY (task_id) REFERENCES admin_tasks(task_id),
  KEY ix_admin_claims_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_purchase_orders (
  order_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  task_id BIGINT UNSIGNED NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  status VARCHAR(24) NOT NULL,
  items JSON NOT NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_purchase_orders_task FOREIGN KEY (task_id) REFERENCES admin_tasks(task_id),
  CHECK (JSON_TYPE(items) = 'ARRAY'),
  KEY ix_admin_purchase_orders_status (company_id, storefront, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_consultations (
  company_id BIGINT UNSIGNED NOT NULL DEFAULT 2026113001,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  consultation_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT NOT NULL,
  purpose VARCHAR(100) NOT NULL,
  requirements JSON NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront, consultation_id),
  CONSTRAINT fk_admin_team_consults_user FOREIGN KEY (company_id, storefront, user_id)
    REFERENCES admin_team_users(company_id, storefront, user_id),
  KEY ix_admin_team_consults_user (company_id, storefront, user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_quotes (
  company_id BIGINT UNSIGNED NOT NULL DEFAULT 2026113001,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  quote_id BIGINT UNSIGNED NOT NULL,
  user_id BIGINT NOT NULL,
  consultation_type VARCHAR(20) CHARACTER SET ascii NOT NULL CHECK (consultation_type IN ('UPGRADE','NEW_BUILD')),
  payment_reference VARCHAR(191) NOT NULL,
  paid_at DATETIME(6) NOT NULL,
  currency CHAR(3) CHARACTER SET ascii NOT NULL DEFAULT 'KRW',
  total_amount DECIMAL(14,2) NOT NULL,
  performance_goal_snapshot JSON NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront, quote_id),
  UNIQUE KEY uq_admin_team_quotes_payment (company_id, storefront, payment_reference),
  CONSTRAINT fk_admin_team_quotes_user FOREIGN KEY (company_id, storefront, user_id)
    REFERENCES admin_team_users(company_id, storefront, user_id),
  CHECK (storefront = 'pc'),
  CHECK (JSON_TYPE(performance_goal_snapshot) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_invite_codes (

  code             VARCHAR(30) PRIMARY KEY,
  role             VARCHAR(10) NOT NULL CHECK (role IN ('ADMIN', 'AGENT')),
  department_code  VARCHAR(20) REFERENCES admin_departments(code),
  created_by       BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  used_by          BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  used_at          VARCHAR(30),
  expires_at       VARCHAR(30),
  created_at       VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_sessions (

  token_hash  VARCHAR(64) PRIMARY KEY,               -- 쿠키 토큰의 SHA-256 (원문은 저장하지 않음)
  staff_id    BIGINT UNSIGNED NOT NULL REFERENCES admin_staff(staff_id),
  created_at  VARCHAR(30) NOT NULL,
  expires_at  VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_tickets (

  ticket_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  handoff_id         BIGINT UNSIGNED REFERENCES admin_handoffs(handoff_id),
  consultation_id    BIGINT,                        -- 팀 consultations.consultation_id
  user_id            BIGINT,                        -- 팀 users.user_id (손님)
  type               VARCHAR(10) NOT NULL CHECK (type IN ('INQUIRY', 'ISSUE', 'CLAIM', 'ERROR', 'SALES')),
  status             VARCHAR(12) NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW', 'CLASSIFIED', 'IN_PROGRESS', 'DONE')),
  priority           VARCHAR(8) NOT NULL DEFAULT 'NORMAL' CHECK (priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')),
  department_code    VARCHAR(20) REFERENCES admin_departments(code),
  assignee_staff_id  BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  title              VARCHAR(200) NOT NULL,
  suggestion         TEXT,                           -- 업무 보조 에이전트 처리 제안
  evidence           TEXT NOT NULL,                  -- JSON: RAG 근거
  classified_by      VARCHAR(80),
  created_at         VARCHAR(30) NOT NULL,
  closed_at          VARCHAR(30),
  KEY ix_admin_tickets_status (status, priority),
  KEY ix_admin_tickets_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_abuse_flags (

  flag_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id          BIGINT NOT NULL,                 -- 팀 users.user_id (손님)
  consultation_id  BIGINT,                          -- 팀 consultations.consultation_id
  message_id       BIGINT,                          -- 팀 messages.message_id (원문은 팀 테이블에만)
  kind             VARCHAR(10) NOT NULL CHECK (kind IN ('PROFANITY', 'MANUAL')),
  matched_text     TEXT NOT NULL,                    -- 가림 처리된 문장만 저장
  score            DOUBLE,
  status           VARCHAR(10) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'REQUESTED', 'BLOCKED', 'DISMISSED')),
  requested_by     BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  reviewed_by      BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  created_at       VARCHAR(30) NOT NULL,
  KEY ix_admin_abuse_user (user_id, status),
  KEY ix_admin_abuse_message (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_user_blocks (

  block_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id       BIGINT NOT NULL,                    -- 팀 users.user_id (손님)
  reason        TEXT NOT NULL,
  blocked_by    BIGINT UNSIGNED NOT NULL REFERENCES admin_staff(staff_id),
  blocked_at    VARCHAR(30) NOT NULL,
  unblocked_by  BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  unblocked_at  VARCHAR(30),
  KEY ix_admin_blocks_user (user_id, unblocked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_documents (

  doc_id       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  title        VARCHAR(200) NOT NULL,
  kind         VARCHAR(10) NOT NULL CHECK (kind IN ('MANUAL', 'POLICY', 'FAQ')),
  content      TEXT NOT NULL,
  version      BIGINT NOT NULL DEFAULT 1,
  status       VARCHAR(10) NOT NULL DEFAULT 'UPLOADED' CHECK (status IN ('UPLOADED', 'INDEXED', 'FAILED')),
  chunk_count  BIGINT NOT NULL DEFAULT 0,
  uploaded_by  BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  updated_at   VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_work_steps (

  step_id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id             BIGINT UNSIGNED NOT NULL REFERENCES admin_work_runs(run_id),
  seq                BIGINT NOT NULL,
  role               VARCHAR(20) NOT NULL,
  kind               VARCHAR(10) NOT NULL CHECK (kind IN ('COLLECT', 'DRAFT', 'REVIEW', 'ACTION', 'APPROVAL')),
  status             VARCHAR(10) NOT NULL CHECK (status IN ('OK', 'REJECTED', 'ERROR', 'WAITING')),
  attempt            BIGINT NOT NULL DEFAULT 1,
  input              TEXT,
  output             TEXT,
  check_result       TEXT,
  reason             VARCHAR(255) NOT NULL DEFAULT '',
  rule_version       VARCHAR(30) NOT NULL,
  model_version      VARCHAR(80),
  prompt_version     VARCHAR(30),
  approval_required  BIGINT NOT NULL DEFAULT 0,
  approved_by        BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  created_at         VARCHAR(30) NOT NULL,
  UNIQUE (run_id, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_stock_moves (

  move_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  part_id      BIGINT UNSIGNED NOT NULL REFERENCES admin_stock_items(part_id),
  delta        BIGINT NOT NULL CHECK (delta <> 0),
  reason       VARCHAR(100) NOT NULL,
  source_ref   VARCHAR(100) NOT NULL,
  approved_by  BIGINT UNSIGNED REFERENCES admin_staff(staff_id),
  run_id       BIGINT UNSIGNED REFERENCES admin_work_runs(run_id),
  created_at   VARCHAR(30) NOT NULL,
  UNIQUE (source_ref, part_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_stock_ledger (
  move_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  product_ref VARCHAR(100) NOT NULL,
  qty_change INT NOT NULL,
  reason VARCHAR(160) NOT NULL,
  approved_by BIGINT UNSIGNED NULL,
  run_id BIGINT UNSIGNED NULL,
  paper_id BIGINT UNSIGNED NULL,
  created_at DATETIME(6) NOT NULL,
  CONSTRAINT fk_admin_stock_ledger_staff FOREIGN KEY (approved_by) REFERENCES admin_staff(staff_id),
  CONSTRAINT fk_admin_stock_ledger_run FOREIGN KEY (run_id) REFERENCES admin_runs(run_id),
  CONSTRAINT fk_admin_stock_ledger_paper FOREIGN KEY (paper_id) REFERENCES admin_papers(paper_id),
  KEY ix_admin_stock_ledger_product (company_id, storefront, product_ref, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_settings (
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  setting_key VARCHAR(50) NOT NULL,
  value JSON NOT NULL,
  updated_by BIGINT UNSIGNED NULL,
  updated_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront, setting_key),
  CONSTRAINT fk_admin_settings_staff FOREIGN KEY (updated_by) REFERENCES admin_staff(staff_id),
  CHECK (JSON_TYPE(value) IN ('OBJECT','ARRAY','STRING','INTEGER','DOUBLE','BOOLEAN','NULL'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_messages (
  company_id BIGINT UNSIGNED NOT NULL DEFAULT 2026113001,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  message_id BIGINT UNSIGNED NOT NULL,
  consultation_id BIGINT UNSIGNED NOT NULL,
  role VARCHAR(20) CHARACTER SET ascii NOT NULL CHECK (role IN ('user','assistant','system','tool')),
  content LONGTEXT NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront, message_id),
  CONSTRAINT fk_admin_team_messages_consult FOREIGN KEY (company_id, storefront, consultation_id)
    REFERENCES admin_team_consultations(company_id, storefront, consultation_id),
  KEY ix_admin_team_messages_consult (company_id, storefront, consultation_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_team_quote_items (
  company_id BIGINT UNSIGNED NOT NULL DEFAULT 2026113001,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  quote_item_id BIGINT UNSIGNED NOT NULL,
  quote_id BIGINT UNSIGNED NOT NULL,
  part_id BIGINT UNSIGNED NOT NULL,
  part_name_snapshot VARCHAR(255) NOT NULL,
  quantity INT UNSIGNED NOT NULL,
  unit_price DECIMAL(14,2) NOT NULL,
  price_source_url TEXT NULL,
  price_checked_at DATETIME(6) NULL,
  configuration JSON NOT NULL,
  selection_basis JSON NOT NULL,
  PRIMARY KEY (company_id, storefront, quote_item_id),
  CONSTRAINT fk_admin_team_quote_items_quote FOREIGN KEY (company_id, storefront, quote_id)
    REFERENCES admin_team_quotes(company_id, storefront, quote_id),
  CONSTRAINT fk_admin_team_quote_items_part FOREIGN KEY (company_id, storefront, part_id)
    REFERENCES admin_team_parts(company_id, storefront, part_id),
  CHECK (JSON_TYPE(configuration) = 'OBJECT'),
  CHECK (JSON_TYPE(selection_basis) = 'OBJECT'),
  KEY ix_admin_team_quote_items_part (company_id, storefront, part_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_ticket_logs (

  log_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  ticket_id   BIGINT UNSIGNED NOT NULL REFERENCES admin_tickets(ticket_id),
  actor_type  VARCHAR(10) NOT NULL CHECK (actor_type IN ('AGENT', 'STAFF', 'SYSTEM')),
  actor_id    BIGINT,                               -- 직원이면 admin_staff.staff_id
  actor_name  VARCHAR(100) NOT NULL,
  action      VARCHAR(20) NOT NULL,
  memo        TEXT,
  created_at  VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_intake_issues (
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  issue_id BIGINT UNSIGNED NOT NULL,
  ticket_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (storefront, company_id, issue_id),
  CONSTRAINT fk_admin_intake_issues_ticket FOREIGN KEY (ticket_id) REFERENCES admin_tickets(ticket_id),
  CHECK (storefront IN ('pc','interior'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
