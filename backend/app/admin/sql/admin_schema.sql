-- BUILDWISE 어드민 전용 테이블 ("추가만" 방식, 2026-11-24)
-- 계획: docs/admin/추가방식_계획.md 4장
--
-- 원칙
-- - 팀 테이블(users·consultations·messages·parts·quotes·quote_items …)은 여기서 만들거나 바꾸지 않는다.
-- - 어드민이 더하는 정보는 모두 admin_ 접두사 테이블에 둔다.
-- - 팀 테이블을 가리키는 칸(user_id·consultation_id·message_id)은 ID만 저장하고 인덱스만 건다.
--   팀 테이블에 외래키 제약을 걸지 않는다(팀 마이그레이션과 얽히지 않게). 존재 확인은 어드민 코드에서 한다.
-- - 회사는 빌드와이즈 하나라 company_id 칸이 없다.
-- - SQLite 문법으로 적는다. MySQL/TiDB 에 올릴 때는 app/admin/migrate.py 가 AUTOINCREMENT 등을 바꿔 실행한다.
-- - 타입은 단순하게 쓴다(JSON 은 TEXT 로 저장, 시간은 UTC ISO 문자열).

CREATE TABLE IF NOT EXISTS admin_departments (
  code         VARCHAR(20) PRIMARY KEY,             -- INTAKE, HANDOFF, SUPPORT, TECH, AS, CLAIM, SALES
  name         VARCHAR(50) NOT NULL,
  parent_code  VARCHAR(20),
  agent_name   VARCHAR(50),                         -- 이 부서에서 일하는 AI 에이전트
  sort_order   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS admin_staff (
  staff_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  login_id         VARCHAR(50) NOT NULL UNIQUE,
  password_hash    VARCHAR(200) NOT NULL,
  display_name     VARCHAR(100) NOT NULL,
  role             VARCHAR(10) NOT NULL CHECK (role IN ('ADMIN', 'AGENT')),
  department_code  VARCHAR(20) REFERENCES admin_departments(code),
  status           VARCHAR(10) NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'INACTIVE')),
  created_at       VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_invite_codes (
  code             VARCHAR(30) PRIMARY KEY,
  role             VARCHAR(10) NOT NULL CHECK (role IN ('ADMIN', 'AGENT')),
  department_code  VARCHAR(20) REFERENCES admin_departments(code),
  created_by       INTEGER REFERENCES admin_staff(staff_id),
  used_by          INTEGER REFERENCES admin_staff(staff_id),
  used_at          VARCHAR(30),
  expires_at       VARCHAR(30),
  created_at       VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
  token_hash  VARCHAR(64) PRIMARY KEY,               -- 쿠키 토큰의 SHA-256 (원문은 저장하지 않음)
  staff_id    INTEGER NOT NULL REFERENCES admin_staff(staff_id),
  created_at  VARCHAR(30) NOT NULL,
  expires_at  VARCHAR(30) NOT NULL
);

-- 팀 consultations 에 없는 진행 상태·종료 시각 (상담 ID 하나에 한 줄)
CREATE TABLE IF NOT EXISTS admin_consultation_status (
  consultation_id  INTEGER PRIMARY KEY,              -- 팀 consultations.consultation_id
  status           VARCHAR(20) NOT NULL CHECK (status IN ('IN_PROGRESS', 'COMPLETED', 'HANDED_OFF')),
  ended_at         VARCHAR(30),
  updated_at       VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_handoffs (
  handoff_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  consultation_id   INTEGER NOT NULL,                -- 팀 consultations.consultation_id
  user_id           INTEGER NOT NULL,                -- 팀 users.user_id (손님)
  summary           TEXT NOT NULL,
  customer_request  TEXT NOT NULL,
  result_snapshot   TEXT NOT NULL,                   -- JSON: 결제 견적·감정·사람 연결 필요 여부
  check_points      TEXT NOT NULL,                   -- JSON 배열: 사람이 확인할 점
  created_by_agent  VARCHAR(80) NOT NULL,            -- 'openai:gpt-5-mini…' / 'local-rules'
  created_at        VARCHAR(30) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_admin_handoffs_consultation ON admin_handoffs (consultation_id);

CREATE TABLE IF NOT EXISTS admin_tickets (
  ticket_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  handoff_id         INTEGER REFERENCES admin_handoffs(handoff_id),
  consultation_id    INTEGER,                        -- 팀 consultations.consultation_id
  user_id            INTEGER,                        -- 팀 users.user_id (손님)
  type               VARCHAR(10) NOT NULL CHECK (type IN ('INQUIRY', 'ISSUE', 'CLAIM', 'ERROR', 'SALES')),
  status             VARCHAR(12) NOT NULL DEFAULT 'NEW' CHECK (status IN ('NEW', 'CLASSIFIED', 'IN_PROGRESS', 'DONE')),
  priority           VARCHAR(8) NOT NULL DEFAULT 'NORMAL' CHECK (priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')),
  department_code    VARCHAR(20) REFERENCES admin_departments(code),
  assignee_staff_id  INTEGER REFERENCES admin_staff(staff_id),
  title              VARCHAR(200) NOT NULL,
  suggestion         TEXT,                           -- 업무 보조 에이전트 처리 제안
  evidence           TEXT NOT NULL,                  -- JSON: RAG 근거
  classified_by      VARCHAR(80),
  created_at         VARCHAR(30) NOT NULL,
  closed_at          VARCHAR(30)
);
CREATE INDEX IF NOT EXISTS ix_admin_tickets_status ON admin_tickets (status, priority);
CREATE INDEX IF NOT EXISTS ix_admin_tickets_user ON admin_tickets (user_id);

CREATE TABLE IF NOT EXISTS admin_ticket_logs (
  log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id   INTEGER NOT NULL REFERENCES admin_tickets(ticket_id),
  actor_type  VARCHAR(10) NOT NULL CHECK (actor_type IN ('AGENT', 'STAFF', 'SYSTEM')),
  actor_id    INTEGER,                               -- 직원이면 admin_staff.staff_id
  actor_name  VARCHAR(100) NOT NULL,
  action      VARCHAR(20) NOT NULL,
  memo        TEXT,
  created_at  VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_abuse_flags (
  flag_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id          INTEGER NOT NULL,                 -- 팀 users.user_id (손님)
  consultation_id  INTEGER,                          -- 팀 consultations.consultation_id
  message_id       INTEGER,                          -- 팀 messages.message_id (원문은 팀 테이블에만)
  kind             VARCHAR(10) NOT NULL CHECK (kind IN ('PROFANITY', 'MANUAL')),
  matched_text     TEXT NOT NULL,                    -- 가림 처리된 문장만 저장
  score            REAL,
  status           VARCHAR(10) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'REQUESTED', 'BLOCKED', 'DISMISSED')),
  requested_by     INTEGER REFERENCES admin_staff(staff_id),
  reviewed_by      INTEGER REFERENCES admin_staff(staff_id),
  created_at       VARCHAR(30) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_admin_abuse_user ON admin_abuse_flags (user_id, status);
CREATE INDEX IF NOT EXISTS ix_admin_abuse_message ON admin_abuse_flags (message_id);

-- 손님 차단 이력. 해제되지 않은 줄(unblocked_at IS NULL)이 있으면 차단 상태로 본다.
CREATE TABLE IF NOT EXISTS admin_user_blocks (
  block_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id       INTEGER NOT NULL,                    -- 팀 users.user_id (손님)
  reason        TEXT NOT NULL,
  blocked_by    INTEGER NOT NULL REFERENCES admin_staff(staff_id),
  blocked_at    VARCHAR(30) NOT NULL,
  unblocked_by  INTEGER REFERENCES admin_staff(staff_id),
  unblocked_at  VARCHAR(30)
);
CREATE INDEX IF NOT EXISTS ix_admin_blocks_user ON admin_user_blocks (user_id, unblocked_at);

CREATE TABLE IF NOT EXISTS admin_documents (
  doc_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  title        VARCHAR(200) NOT NULL,
  kind         VARCHAR(10) NOT NULL CHECK (kind IN ('MANUAL', 'POLICY', 'FAQ')),
  content      TEXT NOT NULL,
  version      INTEGER NOT NULL DEFAULT 1,
  status       VARCHAR(10) NOT NULL DEFAULT 'UPLOADED' CHECK (status IN ('UPLOADED', 'INDEXED', 'FAILED')),
  chunk_count  INTEGER NOT NULL DEFAULT 0,
  uploaded_by  INTEGER REFERENCES admin_staff(staff_id),
  updated_at   VARCHAR(30) NOT NULL
);

-- 판매 정책 등 설정값 (반품 기간·배송비·견적 유효기간 …)
CREATE TABLE IF NOT EXISTS admin_settings (
  setting_key  VARCHAR(50) PRIMARY KEY,
  value        TEXT NOT NULL,                        -- JSON
  updated_by   INTEGER REFERENCES admin_staff(staff_id),
  updated_at   VARCHAR(30) NOT NULL
);

-- 실시간 화면(SSE)용 이벤트. seq 가 빈틈없이 1씩 늘어난다.
CREATE TABLE IF NOT EXISTS admin_events (
  seq              INTEGER PRIMARY KEY,
  type             VARCHAR(30) NOT NULL,
  actor            VARCHAR(100) NOT NULL,
  department_code  VARCHAR(20),                      -- 2D 오피스 방
  ref_kind         VARCHAR(20),
  ref_id           INTEGER,
  message          TEXT NOT NULL,
  occurred_at      VARCHAR(30) NOT NULL
);
