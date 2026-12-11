-- 로컬 어드민 전용. 원격 DB에는 실행하지 않는다.
CREATE TABLE IF NOT EXISTS admin_intake_cursor (
 storefront TEXT PRIMARY KEY CHECK(storefront IN ('pc','interior')),
 company_id INTEGER NOT NULL, last_seen TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_intake_events (
 storefront TEXT NOT NULL, company_id INTEGER NOT NULL, session_id TEXT NOT NULL,
 seq INTEGER NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(storefront,company_id,session_id,seq)
);
CREATE TABLE IF NOT EXISTS admin_intake_issues (
 storefront TEXT NOT NULL, company_id INTEGER NOT NULL, issue_id INTEGER NOT NULL,
 ticket_id INTEGER NOT NULL, PRIMARY KEY(storefront,company_id,issue_id)
);
