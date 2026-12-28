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

-- 상담 하나를 두고 직원이 남기는 것 (2026-12-28).
-- 센터장 화면은 승인·반려·차단 같은 결재를 맡고, 상담 관리는 상담 하나를 깊게 본다.

-- 언제 다시 연락할지. 상담 하나에 한 줄.
CREATE TABLE IF NOT EXISTS admin_consultation_followup (
  consultation_id  INTEGER PRIMARY KEY,              -- 팀 consultations.consultation_id
  due_on           VARCHAR(10) NOT NULL,             -- 'YYYY-MM-DD'
  reason           TEXT NOT NULL DEFAULT '',         -- 왜 다시 연락하는지
  done_at          VARCHAR(30),                      -- 연락을 마친 시각. 비어 있으면 아직 남은 것
  updated_by       VARCHAR(50) NOT NULL DEFAULT '',
  updated_at       VARCHAR(30) NOT NULL
);

-- 처리 메모를 덮어쓰지 않고 쌓는다. 누가 언제 적었는지 남는다.
CREATE TABLE IF NOT EXISTS admin_consultation_notes (
  note_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  consultation_id  INTEGER NOT NULL,                 -- 팀 consultations.consultation_id
  body             TEXT NOT NULL,
  written_by       VARCHAR(50) NOT NULL DEFAULT '',
  written_at       VARCHAR(30) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_admin_notes_consultation
  ON admin_consultation_notes (consultation_id, note_id);
CREATE INDEX IF NOT EXISTS idx_admin_followup_due
  ON admin_consultation_followup (due_on);

-- 상담 하나를 두고 직원과 AI 가 주고받은 말 (2026-12-28).
-- 직원이 보내기를 누를 때마다 한 번 부른다. 그 말과 답이 여기 쌓인다.
CREATE TABLE IF NOT EXISTS admin_consultation_chat (
  chat_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  consultation_id  INTEGER NOT NULL,                 -- 팀 consultations.consultation_id
  role             VARCHAR(10) NOT NULL CHECK (role IN ('staff', 'ai')),
  body             TEXT NOT NULL,
  said_by          VARCHAR(50) NOT NULL DEFAULT '',  -- 직원 이름, AI 면 모델 이름
  said_at          VARCHAR(30) NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_admin_chat_consultation
  ON admin_consultation_chat (consultation_id, chat_id);

-- 상담 하나를 AI 로 분석한 결과 (2026-12-28).
-- 한 번 분석한 것은 여기 남겨, 같은 상담을 다시 부르지 않는다(요금이 든다).
CREATE TABLE IF NOT EXISTS admin_consultation_analysis (
  consultation_id  INTEGER PRIMARY KEY,              -- 팀 consultations.consultation_id
  verdict          TEXT NOT NULL,                    -- 한 줄 결론
  reasons          TEXT NOT NULL,                    -- JSON 배열: 그렇게 본 근거
  next_steps       TEXT NOT NULL,                    -- JSON 배열: 다음에 할 일
  model            VARCHAR(80) NOT NULL DEFAULT '',  -- 어떤 모델이 냈는지
  made_at          VARCHAR(30) NOT NULL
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
  -- 언제까지 제한할지 (2026-12-28 사용자 요청). 비어 있으면 풀 때까지다.
  blocked_until VARCHAR(30),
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

-- 고객 한 사람에 대한 쪽지 (2026-12-28 사용자 요청).
-- 다음 상담 때 바로 보이도록, 상담이 아니라 고객에 붙인다.
CREATE TABLE IF NOT EXISTS admin_customer_notes (
  note_id     INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     INTEGER NOT NULL,                      -- 팀 users.user_id
  body        TEXT NOT NULL,
  written_by  VARCHAR(50) NOT NULL DEFAULT '',
  written_at  VARCHAR(30) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_admin_cunotes_user
  ON admin_customer_notes (user_id, note_id);

-- 중점 관리 품목 (2026-12-28 사용자 요청).
-- 에이전트가 추천하고 관리자가 확정한 것만 여기 들어온다. 추천 자체는 저장하지 않는다.
CREATE TABLE IF NOT EXISTS admin_focus_parts (
  focus_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  part_id     INTEGER NOT NULL,                     -- 팀 parts.part_id
  reason      VARCHAR(200) NOT NULL DEFAULT '',     -- 왜 중점 관리인가
  plan        VARCHAR(50) NOT NULL DEFAULT '',      -- 무엇을 할 것인가: 재고 늘림/줄임/값 내림/취급 중단
  added_by    VARCHAR(50) NOT NULL DEFAULT '',
  added_at    VARCHAR(30) NOT NULL,
  removed_at  VARCHAR(30)
);

CREATE INDEX IF NOT EXISTS idx_admin_focus_part
  ON admin_focus_parts (part_id, focus_id);

-- 고객을 다른 자리로 넘긴 기록 (2026-12-28 사용자 요청).
-- 판매 관리·센터장에 "이 고객들 봐 주세요" 하고 넘길 때 한 줄이 쌓인다.
-- 넘긴 쪽에서 처리하면 done_at 이 찍힌다.
CREATE TABLE IF NOT EXISTS admin_customer_handoffs (
  handoff_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  target      VARCHAR(20) NOT NULL,                 -- SALES(판매 관리) | CENTER(센터장)
  group_key   VARCHAR(20) NOT NULL DEFAULT '',      -- 어느 명단인지 (vip·warm·watch…)
  title       VARCHAR(120) NOT NULL,
  note        TEXT NOT NULL DEFAULT '',
  user_ids    TEXT NOT NULL DEFAULT '[]',           -- 넘긴 고객 번호 묶음
  how_many    INTEGER NOT NULL DEFAULT 0,
  sent_by     VARCHAR(50) NOT NULL DEFAULT '',
  sent_at     VARCHAR(30) NOT NULL,
  done_by     VARCHAR(50),
  done_at     VARCHAR(30),
  done_note   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_admin_cuhandoff_sent
  ON admin_customer_handoffs (target, handoff_id);
