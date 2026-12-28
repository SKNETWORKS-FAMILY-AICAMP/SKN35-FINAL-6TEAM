-- MySQL 8.4. BUILDWISE 5역할 실행기 표 for buildwise_interior (추가만, 초안 2026-12-14).
-- 칸 이름·순서는 실행기 SQLite 표와 같다. 표 이름 대응은 agent_runtime/store.py MYSQL_TABLES
--   (abuse_sessions=admin_consult_pauses, sanctions=admin_customer_suspensions,
--    sanction_history=admin_suspension_history, sales=admin_agent_sales_requests, 그 밖은 admin_agent_ 접두사).
-- 적용 전: 일회용 MySQL 8.4 검증 -> 사용자 승인 -> mysql_migrate 대상 목록에 이 파일 추가.
-- 기존 팀 표와 admin_user_blocks는 고치지 않는다(R4). admin_user_blocks에는 끝나는 시각 칸이 없어
-- 관리자가 정한 이용 정지 기간은 admin_customer_suspensions.until_at에 둔다.

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_processed_events (
  storefront   VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id   BIGINT UNSIGNED NOT NULL,
  event_id     VARCHAR(160) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kind         VARCHAR(64) NOT NULL,
  payload_hash CHAR(64) CHARACTER SET ascii NOT NULL,
  result_json  JSON NOT NULL,
  processed_at VARCHAR(30) NOT NULL,
  PRIMARY KEY (storefront, company_id, event_id),
  CHECK (storefront IN ('pc','interior'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_tasks (
  task_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  storefront       VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id       BIGINT UNSIGNED NOT NULL,
  source_event_id  VARCHAR(160) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  role             VARCHAR(16) NOT NULL CHECK (role IN ('center','consult','sales','stock','docs')),
  kind             VARCHAR(64) NOT NULL,
  status           VARCHAR(20) NOT NULL,
  payload_json     JSON NOT NULL,
  created_at       VARCHAR(30) NOT NULL,
  KEY ix_admin_agent_tasks_scope (storefront, company_id, role, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_approvals (
  approval_id  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  storefront   VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id   BIGINT UNSIGNED NOT NULL,
  task_id      BIGINT UNSIGNED NOT NULL,
  action       VARCHAR(40) NOT NULL,
  status       VARCHAR(20) NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
  decision_by  VARCHAR(64),                       -- 'staff:' + admin_staff.staff_id
  decided_at   VARCHAR(30),
  KEY ix_admin_agent_approvals_scope (storefront, company_id, status),
  CONSTRAINT fk_admin_agent_approvals_task FOREIGN KEY (task_id) REFERENCES buildwise_interior.admin_agent_tasks(task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_consult_pauses (
  storefront    VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id    BIGINT UNSIGNED NOT NULL,
  customer_ref  VARCHAR(64) NOT NULL,              -- 팀 users.user_id 문자열
  session_ref   VARCHAR(64) NOT NULL,              -- 고객 도메인 상담 번호(원본 번호)
  event_id      VARCHAR(160) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  revision      INT UNSIGNED NOT NULL DEFAULT 1,
  active        TINYINT(1) NOT NULL DEFAULT 1,
  cycle         INT UNSIGNED NOT NULL DEFAULT 0,   -- 이용 정지 승인 때마다 +1 (횟수 0부터)
  PRIMARY KEY (storefront, company_id, session_ref),
  KEY ix_admin_consult_pauses_count (storefront, company_id, customer_ref, cycle, active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_customer_suspensions (
  storefront       VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id       BIGINT UNSIGNED NOT NULL,
  customer_ref     VARCHAR(64) NOT NULL,
  warnings         INT UNSIGNED NOT NULL DEFAULT 0,  -- 이번 주기의 상담 일시정지 수
  temporary_count  INT UNSIGNED NOT NULL DEFAULT 0,  -- 지금까지 이용 정지 승인 수
  long_count       INT UNSIGNED NOT NULL DEFAULT 0 CHECK (long_count = 0),  -- 폐기(12-11), 칸 순서 맞춤용
  current_level    VARCHAR(16) NOT NULL DEFAULT 'NONE' CHECK (current_level IN ('NONE','TEMPORARY')),
  until_at         VARCHAR(30),                      -- 관리자가 정한 기간이 끝나는 시각
  appeal           VARCHAR(1000),                    -- 고객 재심 요청 글(최대 1000자)
  cycle            INT UNSIGNED NOT NULL DEFAULT 0,  -- 이용 정지 승인 때마다 +1 (횟수 0부터)
  PRIMARY KEY (storefront, company_id, customer_ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_suspension_history (
  history_id    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  storefront    VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id    BIGINT UNSIGNED NOT NULL,
  customer_ref  VARCHAR(64) NOT NULL,
  action        VARCHAR(48) NOT NULL,              -- TEMPORARY_SUSPENSION_APPROVED 등
  actor         VARCHAR(64) NOT NULL,              -- 'staff:' + staff_id
  detail_json   JSON NOT NULL,                     -- duration_minutes, until_at, approval_id
  at            VARCHAR(30) NOT NULL,
  KEY ix_admin_suspension_history_customer (storefront, company_id, customer_ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_intake_progress (
  storefront    VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id    BIGINT UNSIGNED NOT NULL,
  session_id    CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  seq           BIGINT UNSIGNED NOT NULL,
  status        VARCHAR(16) NOT NULL CHECK (status IN ('DONE','SKIPPED','FAILED')),
  attempts      INT UNSIGNED NOT NULL DEFAULT 1,
  error_code    VARCHAR(200),
  updated_at    VARCHAR(30) NOT NULL,
  PRIMARY KEY (storefront, company_id, session_id, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_sales_requests (
  storefront   VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id   BIGINT UNSIGNED NOT NULL,
  order_ref    VARCHAR(64) NOT NULL,               -- 구매 요청 원본 번호(재고 불변)
  customer_ref VARCHAR(64) NOT NULL,
  product_ref  VARCHAR(64) NOT NULL,
  quantity     INT UNSIGNED NOT NULL,
  amount       BIGINT UNSIGNED NOT NULL,
  occurred_at  VARCHAR(30) NOT NULL,
  PRIMARY KEY (storefront, company_id, order_ref, product_ref),
  KEY ix_admin_agent_sales_time (storefront, company_id, occurred_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_new_products (
  storefront         VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id         BIGINT UNSIGNED NOT NULL,
  product_ref        VARCHAR(64) NOT NULL,
  launched_at        VARCHAR(30) NOT NULL,
  target_quantity    INT UNSIGNED,
  target_approval_id BIGINT UNSIGNED,
  PRIMARY KEY (storefront, company_id, product_ref)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_documents (
  storefront   VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id   BIGINT UNSIGNED NOT NULL,
  doc_id       VARCHAR(64) NOT NULL,
  title        VARCHAR(300) NOT NULL,
  body         MEDIUMTEXT NOT NULL,
  source_url   VARCHAR(500),
  source_page  VARCHAR(32),
  effective_at VARCHAR(30),
  reviewed     TINYINT(1) NOT NULL DEFAULT 0,      -- DOCUMENT_REVIEW 승인 뒤에만 1
  created_at   VARCHAR(30) NOT NULL,
  PRIMARY KEY (storefront, company_id, doc_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS buildwise_interior.admin_agent_document_chunks (
  storefront   VARCHAR(16) CHARACTER SET ascii NOT NULL,
  company_id   BIGINT UNSIGNED NOT NULL,
  doc_id       VARCHAR(64) NOT NULL,
  chunk_index  INT UNSIGNED NOT NULL,
  content      TEXT NOT NULL,
  PRIMARY KEY (storefront, company_id, doc_id, chunk_index),
  CONSTRAINT fk_admin_agent_chunks_doc FOREIGN KEY (storefront, company_id, doc_id)
    REFERENCES buildwise_interior.admin_agent_documents(storefront, company_id, doc_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
