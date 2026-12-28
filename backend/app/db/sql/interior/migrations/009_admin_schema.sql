-- MySQL 8.4. BUILDWISE admin tables for buildwise_interior (additive only).
-- Every object is qualified with its schema, so the connection's default schema is never used.
-- Not run automatically. Apply with: python -m app.admin.mysql_migrate --storefront interior --apply
-- Existing team tables are never altered. admin_team_* are read-only views over team tables.
-- Rollback lives outside this folder: backend/app/admin/sql/mysql/rollback/.

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_departments (

  code         VARCHAR(20) PRIMARY KEY,             -- INTAKE, HANDOFF, SUPPORT, TECH, AS, CLAIM, SALES
  name         VARCHAR(50) NOT NULL,
  parent_code  VARCHAR(20),
  agent_name   VARCHAR(50),                         -- 이 부서에서 일하는 AI 에이전트
  sort_order   BIGINT NOT NULL DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_consultation_status (

  consultation_id  BIGINT UNSIGNED PRIMARY KEY,              -- 팀 consultations.consultation_id
  status           VARCHAR(20) NOT NULL CHECK (status IN ('IN_PROGRESS', 'COMPLETED', 'HANDED_OFF')),
  ended_at         VARCHAR(30),
  updated_at       VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_handoffs (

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

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_events (

  seq              BIGINT UNSIGNED PRIMARY KEY,
  type             VARCHAR(30) NOT NULL,
  actor            VARCHAR(100) NOT NULL,
  department_code  VARCHAR(20),                      -- 2D 오피스 방
  ref_kind         VARCHAR(20),
  ref_id           BIGINT,
  message          TEXT NOT NULL,
  occurred_at      VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_work_runs (

  run_id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  company_id     BIGINT NOT NULL,
  `procedure`      VARCHAR(20) NOT NULL,
  entry          VARCHAR(10) NOT NULL CHECK (entry IN ('EVENT', 'CUSTOMER')),
  source_ref     VARCHAR(100) NOT NULL,
  status         VARCHAR(20) NOT NULL CHECK (status IN
                 ('RUNNING', 'WAITING_APPROVAL', 'ESCALATED', 'COMPLETED', 'REJECTED', 'FAILED')),
  parent_run_id  BIGINT UNSIGNED REFERENCES buildwise_interior.admin_work_runs(run_id),
  created_at     VARCHAR(30) NOT NULL,
  updated_at     VARCHAR(30) NOT NULL,
  UNIQUE (`procedure`, source_ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_stock_items (

  part_id       BIGINT UNSIGNED PRIMARY KEY,                -- 팀 parts.part_id
  safety_stock  BIGINT NOT NULL CHECK (safety_stock >= 0),
  order_qty     BIGINT NOT NULL CHECK (order_qty > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_intake_events (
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

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_intake_cursor (
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  last_seen JSON NOT NULL,
  created_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront),
  CHECK (JSON_TYPE(last_seen) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 구매 확정(reference_quotes)의 UUID ↔ 어드민 숫자 번호 (2026-12-23)
CREATE TABLE IF NOT EXISTS buildwise_interior.admin_team_quote_map (
  company_id BIGINT UNSIGNED NOT NULL,
  quote_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  quote_no BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (company_id, quote_id),
  UNIQUE KEY uq_admin_team_quote_map_number (company_id, quote_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_team_session_map (
  company_id BIGINT UNSIGNED NOT NULL,
  session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  consultation_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (company_id, session_id),
  UNIQUE KEY uq_admin_team_session_map_number (company_id, consultation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_interior_records (
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL DEFAULT 'interior',
  kind VARCHAR(40) NOT NULL,
  source_id VARCHAR(128) NOT NULL,
  payload JSON NOT NULL,
  PRIMARY KEY (company_id, kind, source_id),
  CHECK (storefront = 'interior'),
  CHECK (JSON_TYPE(payload) = 'OBJECT')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_staff (

  staff_id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  login_id         VARCHAR(50) NOT NULL UNIQUE,
  password_hash    VARCHAR(200) NOT NULL,
  display_name     VARCHAR(100) NOT NULL,
  role             VARCHAR(10) NOT NULL CHECK (role IN ('ADMIN', 'AGENT')),
  department_code  VARCHAR(20) REFERENCES buildwise_interior.admin_departments(code),
  status           VARCHAR(10) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'INACTIVE')),
  created_at       VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_tool_runs (

  tool_run_id  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id       BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_work_runs(run_id),
  tool         VARCHAR(40) NOT NULL,
  params       TEXT NOT NULL,
  ok           BIGINT NOT NULL,
  result       TEXT NOT NULL,
  error        TEXT,
  created_at   VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_team_requests (

  request_id    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id        BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_work_runs(run_id),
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

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_outputs (

  output_id   BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id      BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_work_runs(run_id),
  kind        VARCHAR(20) NOT NULL,
  path        TEXT NOT NULL,
  version     BIGINT NOT NULL,
  status      VARCHAR(10) NOT NULL CHECK (status IN ('DRAFT', 'CONFIRMED', 'REJECTED')),
  `lines`       TEXT NOT NULL,
  created_at  VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_invite_codes (

  code             VARCHAR(30) PRIMARY KEY,
  role             VARCHAR(10) NOT NULL CHECK (role IN ('ADMIN', 'AGENT')),
  department_code  VARCHAR(20) REFERENCES buildwise_interior.admin_departments(code),
  created_by       BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  used_by          BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  used_at          VARCHAR(30),
  expires_at       VARCHAR(30),
  created_at       VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_sessions (

  token_hash  VARCHAR(64) PRIMARY KEY,               -- 쿠키 토큰의 SHA-256 (원문은 저장하지 않음)
  staff_id    BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_staff(staff_id),
  created_at  VARCHAR(30) NOT NULL,
  expires_at  VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_tickets (

  ticket_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  handoff_id         BIGINT UNSIGNED REFERENCES buildwise_interior.admin_handoffs(handoff_id),
  consultation_id    BIGINT,                        -- 팀 consultations.consultation_id
  user_id            BIGINT,                        -- 팀 users.user_id (손님)
  type               VARCHAR(10) NOT NULL CHECK (type IN ('INQUIRY', 'ISSUE', 'CLAIM', 'ERROR', 'SALES')),
  status             VARCHAR(12) NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW', 'CLASSIFIED', 'IN_PROGRESS', 'DONE')),
  priority           VARCHAR(8) NOT NULL DEFAULT 'NORMAL' CHECK (priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')),
  department_code    VARCHAR(20) REFERENCES buildwise_interior.admin_departments(code),
  assignee_staff_id  BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  title              VARCHAR(200) NOT NULL,
  suggestion         TEXT,                           -- 업무 보조 에이전트 처리 제안
  evidence           TEXT NOT NULL,                  -- JSON: RAG 근거
  classified_by      VARCHAR(80),
  created_at         VARCHAR(30) NOT NULL,
  closed_at          VARCHAR(30),
  KEY ix_admin_tickets_status (status, priority),
  KEY ix_admin_tickets_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_abuse_flags (

  flag_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id          BIGINT NOT NULL,                 -- 팀 users.user_id (손님)
  consultation_id  BIGINT,                          -- 팀 consultations.consultation_id
  message_id       BIGINT,                          -- 팀 messages.message_id (원문은 팀 테이블에만)
  kind             VARCHAR(10) NOT NULL CHECK (kind IN ('PROFANITY', 'MANUAL')),
  matched_text     TEXT NOT NULL,                    -- 가림 처리된 문장만 저장
  score            DOUBLE,
  status           VARCHAR(10) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'REQUESTED', 'BLOCKED', 'DISMISSED')),
  requested_by     BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  reviewed_by      BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  created_at       VARCHAR(30) NOT NULL,
  KEY ix_admin_abuse_user (user_id, status),
  KEY ix_admin_abuse_message (message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_user_blocks (

  block_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id       BIGINT NOT NULL,                    -- 팀 users.user_id (손님)
  reason        TEXT NOT NULL,
  blocked_by    BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_staff(staff_id),
  blocked_at    VARCHAR(30) NOT NULL,
  unblocked_by  BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  unblocked_at  VARCHAR(30),
  KEY ix_admin_blocks_user (user_id, unblocked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_documents (

  doc_id       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  title        VARCHAR(200) NOT NULL,
  kind         VARCHAR(10) NOT NULL CHECK (kind IN ('MANUAL', 'POLICY', 'FAQ')),
  content      TEXT NOT NULL,
  version      BIGINT NOT NULL DEFAULT 1,
  status       VARCHAR(10) NOT NULL DEFAULT 'UPLOADED' CHECK (status IN ('UPLOADED', 'INDEXED', 'FAILED')),
  chunk_count  BIGINT NOT NULL DEFAULT 0,
  uploaded_by  BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  updated_at   VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_work_steps (

  step_id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  run_id             BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_work_runs(run_id),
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
  approved_by        BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  created_at         VARCHAR(30) NOT NULL,
  UNIQUE (run_id, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_stock_moves (

  move_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  part_id      BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_stock_items(part_id),
  delta        BIGINT NOT NULL CHECK (delta <> 0),
  reason       VARCHAR(100) NOT NULL,
  source_ref   VARCHAR(100) NOT NULL,
  approved_by  BIGINT UNSIGNED REFERENCES buildwise_interior.admin_staff(staff_id),
  run_id       BIGINT UNSIGNED REFERENCES buildwise_interior.admin_work_runs(run_id),
  created_at   VARCHAR(30) NOT NULL,
  UNIQUE (source_ref, part_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_settings (
  company_id BIGINT UNSIGNED NOT NULL,
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL CHECK (storefront IN ('pc','interior')),
  setting_key VARCHAR(50) NOT NULL,
  value JSON NOT NULL,
  updated_by BIGINT UNSIGNED NULL,
  updated_at DATETIME(6) NOT NULL,
  PRIMARY KEY (company_id, storefront, setting_key),
  CONSTRAINT fk_admin_settings_staff FOREIGN KEY (updated_by) REFERENCES buildwise_interior.admin_staff(staff_id),
  CHECK (JSON_TYPE(value) IN ('OBJECT','ARRAY','STRING','INTEGER','DOUBLE','BOOLEAN','NULL'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_ticket_logs (

  log_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  ticket_id   BIGINT UNSIGNED NOT NULL REFERENCES buildwise_interior.admin_tickets(ticket_id),
  actor_type  VARCHAR(10) NOT NULL CHECK (actor_type IN ('AGENT', 'STAFF', 'SYSTEM')),
  actor_id    BIGINT,                               -- 직원이면 admin_staff.staff_id
  actor_name  VARCHAR(100) NOT NULL,
  action      VARCHAR(20) NOT NULL,
  memo        TEXT,
  created_at  VARCHAR(30) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_intake_issues (
  storefront VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id BIGINT UNSIGNED NOT NULL,
  issue_id BIGINT UNSIGNED NOT NULL,
  ticket_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (storefront, company_id, issue_id),
  CONSTRAINT fk_admin_intake_issues_ticket FOREIGN KEY (ticket_id) REFERENCES buildwise_interior.admin_tickets(ticket_id),
  CHECK (storefront IN ('pc','interior'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW buildwise_interior.admin_team_users AS
SELECT a.company_id, CAST('interior' AS CHAR(16) CHARACTER SET ascii) AS storefront, CAST(a.account_id AS SIGNED) AS user_id,
       CAST(COALESCE(NULLIF(a.login_id, ''), CONCAT('고객 #', a.account_id)) AS CHAR(191))
         AS display_name, a.created_at
FROM buildwise_interior.accounts a
WHERE a.company_id = 2026113001 AND a.role = 'customer';

CREATE OR REPLACE SQL SECURITY INVOKER VIEW buildwise_interior.admin_team_consultations AS
SELECT m.company_id, CAST('interior' AS CHAR(16) CHARACTER SET ascii) AS storefront, m.consultation_id, CAST(s.customer_id AS SIGNED) AS user_id,
       '가구 상담' AS purpose, COALESCE(s.requirements, JSON_OBJECT()) AS requirements, s.created_at,
       CAST(COALESCE(s.status, 'active') AS CHAR(30)) AS team_status
FROM buildwise_interior.admin_team_session_map m
JOIN buildwise_interior.consultation_sessions s ON s.company_id = m.company_id AND s.session_id = m.session_id
WHERE m.company_id = 2026113001;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW buildwise_interior.admin_team_messages AS
SELECT cm.company_id, CAST('interior' AS CHAR(16) CHARACTER SET ascii) AS storefront, cm.message_id, m.consultation_id, cm.role, cm.content, cm.created_at
FROM buildwise_interior.consultation_messages cm
JOIN buildwise_interior.admin_team_session_map m ON m.company_id = cm.company_id AND m.session_id = cm.session_id
WHERE cm.company_id = 2026113001;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW buildwise_interior.admin_team_parts AS
SELECT CAST(NULL AS UNSIGNED) AS company_id, CAST('interior' AS CHAR(16) CHARACTER SET ascii) AS storefront, CAST(NULL AS UNSIGNED) AS part_id,
       CAST(NULL AS CHAR(30)) AS category, CAST(NULL AS CHAR(80)) AS brand, CAST(NULL AS CHAR(255)) AS name,
       CAST(NULL AS CHAR(150)) AS model_number, CAST(NULL AS JSON) AS specs, CAST(NULL AS DECIMAL(14,2)) AS current_price,
       CAST(NULL AS SIGNED) AS stock_quantity, CAST(NULL AS DECIMAL(8,2)) AS power_draw_w, CAST(NULL AS CHAR(2048)) AS image_url
FROM DUAL WHERE FALSE;

-- 2026-12-23: 가구도 구매를 확정하면 reference_quotes 에 남는다. 전에는 빈 VIEW 였다.
-- 품목의 상품 식별값(source_ref)은 가구 상품의 sku 다. 번호는 admin_team_quote_map 이 짝지어 준다.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW buildwise_interior.admin_team_quotes AS
SELECT r.company_id, CAST('interior' AS CHAR(16) CHARACTER SET ascii) AS storefront,
       CAST(m.quote_no AS UNSIGNED) AS quote_id, CAST(s.customer_id AS SIGNED) AS user_id,
       CAST('FURNITURE' AS CHAR(20)) AS consultation_type,
       CAST(r.quote_id AS CHAR(191)) AS payment_reference, r.created_at AS paid_at, r.currency, r.total_amount,
       CAST(COALESCE(r.consent_snapshot->'$.survey', JSON_OBJECT()) AS JSON) AS performance_goal_snapshot, r.created_at
FROM buildwise_interior.reference_quotes r
JOIN buildwise_interior.consultation_sessions s ON s.company_id = r.company_id AND s.session_id = r.session_id
JOIN buildwise_interior.admin_team_quote_map m ON m.company_id = r.company_id AND m.quote_id = r.quote_id
WHERE r.status = 'CONFIRMED' AND r.consent_snapshot IS NOT NULL;

CREATE OR REPLACE SQL SECURITY INVOKER VIEW buildwise_interior.admin_team_quote_items AS
SELECT i.company_id, CAST('interior' AS CHAR(16) CHARACTER SET ascii) AS storefront, i.quote_item_id,
       CAST(m.quote_no AS UNSIGNED) AS quote_id, CAST(c.catalog_item_id AS UNSIGNED) AS part_id,
       i.name_snapshot AS part_name_snapshot, i.quantity, i.unit_price,
       CAST(NULL AS CHAR(2048)) AS price_source_url, CAST(NULL AS DATETIME(6)) AS price_checked_at,
       CAST(JSON_OBJECT() AS JSON) AS configuration, CAST(JSON_OBJECT() AS JSON) AS selection_basis
FROM buildwise_interior.reference_quote_items i
JOIN buildwise_interior.reference_quotes r ON r.company_id = i.company_id AND r.quote_id = i.quote_id
JOIN buildwise_interior.admin_team_quote_map m ON m.company_id = i.company_id AND m.quote_id = i.quote_id
LEFT JOIN buildwise_interior.catalog_items c
  ON c.company_id = i.company_id AND c.sku COLLATE utf8mb4_0900_bin = i.source_ref
WHERE r.status = 'CONFIRMED' AND r.consent_snapshot IS NOT NULL;
