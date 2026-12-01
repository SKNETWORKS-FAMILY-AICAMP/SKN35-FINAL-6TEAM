-- Add PC issue history to the approved TiDB dev_database connection after 013.
-- Verify CHECK and FOREIGN KEY enforcement before applying. DDL commits per
-- statement. IF NOT EXISTS does not repair existing definitions.

CREATE UNIQUE INDEX IF NOT EXISTS uq_issues_scope ON dev_database.issues (company_id, issue_id);

CREATE TABLE IF NOT EXISTS dev_database.issue_history (
    company_id BIGINT UNSIGNED NOT NULL,
    issue_id BIGINT UNSIGNED NOT NULL,
    seq BIGINT UNSIGNED NOT NULL,
    actor_id BIGINT UNSIGNED NOT NULL,
    previous_status VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    status VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    previous_assignee_id BIGINT UNSIGNED NULL,
    assignee_id BIGINT UNSIGNED NULL,
    note VARCHAR(2000) NULL,
    idempotency_key VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    request_hash BINARY(32) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (company_id, issue_id, seq),
    UNIQUE KEY uq_issue_history_idempotency (company_id, issue_id, idempotency_key),
    KEY ix_issue_history_actor (company_id, actor_id),
    KEY ix_issue_history_previous_assignee (company_id, previous_assignee_id),
    KEY ix_issue_history_assignee (company_id, assignee_id),
    CONSTRAINT ck_issue_history_seq CHECK (seq > 0),
    CONSTRAINT ck_issue_history_status CHECK (
        CAST(previous_status AS BINARY) IN ('received', 'classified', 'working', 'done')
        AND CAST(status AS BINARY) IN ('received', 'classified', 'working', 'done')
    ),
    CONSTRAINT ck_issue_history_note CHECK (note IS NULL OR CHAR_LENGTH(TRIM(note)) > 0),
    CONSTRAINT ck_issue_history_change CHECK (
        note IS NOT NULL OR previous_status <> status OR NOT (previous_assignee_id <=> assignee_id)
    ),
    CONSTRAINT ck_issue_history_idempotency CHECK (
        CHAR_LENGTH(idempotency_key) BETWEEN 8 AND 80 AND idempotency_key = TRIM(idempotency_key)
    ),
    CONSTRAINT fk_issue_history_issue FOREIGN KEY (company_id, issue_id)
        REFERENCES dev_database.issues (company_id, issue_id),
    CONSTRAINT fk_issue_history_actor FOREIGN KEY (company_id, actor_id)
        REFERENCES dev_database.accounts (company_id, account_id),
    CONSTRAINT fk_issue_history_previous_assignee FOREIGN KEY (company_id, previous_assignee_id)
        REFERENCES dev_database.accounts (company_id, account_id),
    CONSTRAINT fk_issue_history_assignee FOREIGN KEY (company_id, assignee_id)
        REFERENCES dev_database.accounts (company_id, account_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
