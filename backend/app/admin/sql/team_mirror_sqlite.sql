-- 로컬 시연용 팀 테이블 사본 (SQLite)
--
-- 팀 원본: backend/app/db/sql/parts_catalog.sql (MySQL) · docs/database/erd/schema.mmd
-- 칼럼 이름·순서는 팀 원본과 똑같이 둔다. 칼럼을 더하거나 바꾸지 않는다.
-- 어드민이 읽는 6개만 만든다(part_compatibility·quote_validations 는 어드민이 쓰지 않음).
-- quotes·quote_items 는 팀의 구매 확정(reference_quotes)을 담는 사본이다. 아래 머리말을 본다.
-- 실제 팀 DB 에 연결할 때는 이 파일을 쓰지 않고 팀 테이블을 그대로 읽는다.
-- 시간은 팀 DATETIME(6)(UTC) 대신 ISO 문자열(UTC, 끝에 Z)로 저장한다.

CREATE TABLE IF NOT EXISTS users (
  user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  display_name  VARCHAR(100) NOT NULL,
  created_at    VARCHAR(30) NOT NULL
);

CREATE TABLE IF NOT EXISTS consultations (
  consultation_id  INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id          INTEGER NOT NULL REFERENCES users(user_id),
  purpose          VARCHAR(100) NOT NULL,
  requirements     TEXT NOT NULL,                    -- JSON
  created_at       VARCHAR(30) NOT NULL,
  -- 팀이 매긴 상담 상태: active / quote_confirmed / completed (2026-12-27)
  team_status      VARCHAR(30) NOT NULL DEFAULT 'active'
);
CREATE INDEX IF NOT EXISTS ix_consultations_user_created ON consultations (user_id, created_at);

CREATE TABLE IF NOT EXISTS messages (
  message_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  consultation_id  INTEGER NOT NULL REFERENCES consultations(consultation_id),
  role             VARCHAR(20) NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
  content          TEXT NOT NULL,
  created_at       VARCHAR(30) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_messages_consultation_created ON messages (consultation_id, created_at);

CREATE TABLE IF NOT EXISTS parts (
  part_id           INTEGER PRIMARY KEY,
  category          VARCHAR(30) NOT NULL CHECK (category IN ('cpu', 'motherboard', 'ram', 'gpu', 'storage', 'psu', 'case', 'cooler')),
  brand             VARCHAR(80) NOT NULL,
  name              VARCHAR(255) NOT NULL,
  model_number      VARCHAR(150),
  specs             TEXT NOT NULL,                   -- JSON
  current_price     REAL,
  stock_quantity    INTEGER NOT NULL DEFAULT 0,
  power_draw_w      REAL,
  image_url         TEXT
);

-- 구매 확정 사본 (2026-12-23)
-- 팀 고객 도메인은 구매를 reference_quotes(status='CONFIRMED', consent_snapshot)에 저장한다.
-- 어드민은 그 영수증을 읽어 이 두 표에 담는다. 그래서 다음 두 곳이 팀 원본과 다르다.
--   consultation_type: 가구 구매는 'FURNITURE'
--   quote_items.part_id: 영수증의 상품 식별값(source_ref)을 못 찾으면 비어 있을 수 있어 외래키를 걸지 않는다
CREATE TABLE IF NOT EXISTS quotes (
  quote_id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id                    INTEGER NOT NULL REFERENCES users(user_id),
  consultation_type          VARCHAR(20) NOT NULL CHECK (consultation_type IN ('UPGRADE', 'NEW_BUILD', 'FURNITURE')),
  payment_reference          VARCHAR(191) NOT NULL UNIQUE,
  paid_at                    VARCHAR(30) NOT NULL,
  currency                   CHAR(3) NOT NULL DEFAULT 'KRW',
  total_amount               REAL NOT NULL,
  performance_goal_snapshot  TEXT NOT NULL,          -- JSON 객체
  created_at                 VARCHAR(30) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_quotes_user_paid ON quotes (user_id, paid_at);

CREATE TABLE IF NOT EXISTS quote_items (
  quote_item_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  quote_id            INTEGER NOT NULL REFERENCES quotes(quote_id),
  part_id             INTEGER,
  part_name_snapshot  VARCHAR(255) NOT NULL,
  quantity            INTEGER NOT NULL,
  unit_price          REAL NOT NULL,
  price_source_url    TEXT,
  price_checked_at    VARCHAR(30),
  configuration       TEXT NOT NULL,                 -- JSON
  selection_basis     TEXT NOT NULL                  -- JSON 객체
);
CREATE INDEX IF NOT EXISTS ix_quote_items_part ON quote_items (part_id);
