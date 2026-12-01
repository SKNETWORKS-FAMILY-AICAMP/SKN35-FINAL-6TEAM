-- Add common operations to buildwise_interior after 001_create_workflow_events.sql.
-- Verify TiDB CHECK and FOREIGN KEY enforcement before applying.
-- DDL commits per statement. IF NOT EXISTS does not repair existing definitions.
SET time_zone = '+00:00';

CREATE TABLE IF NOT EXISTS buildwise_interior.consultation_messages (
    message_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    role VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    channel VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    content TEXT NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (message_id),
    KEY ix_consultation_messages_session (company_id, session_id, created_at, message_id),
    CONSTRAINT ck_consultation_messages_role
        CHECK (CAST(role AS BINARY) IN ('user', 'assistant', 'system', 'tool')),
    CONSTRAINT ck_consultation_messages_channel CHECK (CAST(channel AS BINARY) IN ('text', 'voice')),
    CONSTRAINT fk_consultation_messages_session FOREIGN KEY (company_id, session_id)
        REFERENCES buildwise_interior.consultation_sessions (company_id, session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.issues (
    issue_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    assignee_id BIGINT UNSIGNED NULL,
    kind VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    status VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'received',
    reason TEXT NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (issue_id),
    KEY ix_issues_session (company_id, session_id),
    KEY ix_issues_assignee (company_id, assignee_id),
    CONSTRAINT ck_issues_kind CHECK (CHAR_LENGTH(TRIM(kind)) > 0),
    CONSTRAINT ck_issues_status
        CHECK (CAST(status AS BINARY) IN ('received', 'classified', 'working', 'done')),
    CONSTRAINT fk_issues_session FOREIGN KEY (company_id, session_id)
        REFERENCES buildwise_interior.consultation_sessions (company_id, session_id),
    CONSTRAINT fk_issues_assignee FOREIGN KEY (company_id, assignee_id)
        REFERENCES buildwise_interior.accounts (company_id, account_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.feedback (
    feedback_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    rating TINYINT UNSIGNED NOT NULL,
    comment TEXT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (feedback_id),
    KEY ix_feedback_session (company_id, session_id, created_at),
    CONSTRAINT ck_feedback_rating CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT fk_feedback_session FOREIGN KEY (company_id, session_id)
        REFERENCES buildwise_interior.consultation_sessions (company_id, session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.policies (
    policy_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    version INT UNSIGNED NOT NULL,
    fees JSON NOT NULL,
    effective_at DATETIME(6) NOT NULL,
    PRIMARY KEY (policy_id),
    UNIQUE KEY uq_policies_scope (company_id, policy_id),
    UNIQUE KEY uq_policies_version (company_id, version),
    KEY ix_policies_effective (company_id, effective_at),
    CONSTRAINT ck_policies_version CHECK (version > 0),
    CONSTRAINT ck_policies_fees CHECK (JSON_TYPE(fees) = 'OBJECT'),
    CONSTRAINT fk_policies_company FOREIGN KEY (company_id)
        REFERENCES buildwise_interior.companies (company_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.documents (
    document_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    file_ref VARCHAR(512) COLLATE utf8mb4_0900_bin NOT NULL,
    kind VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    index_status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'pending',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (document_id),
    KEY ix_documents_index_status (company_id, index_status),
    CONSTRAINT ck_documents_file_ref CHECK (CHAR_LENGTH(TRIM(file_ref)) > 0),
    CONSTRAINT ck_documents_kind CHECK (CHAR_LENGTH(TRIM(kind)) > 0),
    CONSTRAINT ck_documents_index_status
        CHECK (CAST(index_status AS BINARY) IN ('pending', 'indexing', 'indexed', 'failed')),
    CONSTRAINT fk_documents_company FOREIGN KEY (company_id)
        REFERENCES buildwise_interior.companies (company_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.reference_quotes (
    quote_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    policy_id BIGINT UNSIGNED NOT NULL,
    quote_version INT UNSIGNED NOT NULL,
    status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'DRAFT',
    currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'KRW',
    subtotal DECIMAL(15,2) NOT NULL,
    fee_breakdown JSON NOT NULL,
    total_amount DECIMAL(15,2) NOT NULL,
    policy_snapshot JSON NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (company_id, quote_id),
    UNIQUE KEY uq_reference_quotes_session_scope (company_id, session_id, quote_id),
    UNIQUE KEY uq_reference_quotes_version (company_id, session_id, quote_version),
    KEY ix_reference_quotes_policy (company_id, policy_id),
    CONSTRAINT ck_reference_quotes_version CHECK (quote_version > 0),
    CONSTRAINT ck_reference_quotes_status CHECK (CAST(status AS BINARY) IN ('DRAFT', 'CONFIRMED')),
    CONSTRAINT ck_reference_quotes_currency CHECK (CAST(currency AS BINARY) = 'KRW'),
    CONSTRAINT ck_reference_quotes_amounts CHECK (subtotal >= 0 AND total_amount >= 0),
    CONSTRAINT ck_reference_quotes_fee_breakdown CHECK (JSON_TYPE(fee_breakdown) = 'OBJECT'),
    CONSTRAINT ck_reference_quotes_policy_snapshot CHECK (JSON_TYPE(policy_snapshot) = 'OBJECT'),
    CONSTRAINT fk_reference_quotes_session FOREIGN KEY (company_id, session_id)
        REFERENCES buildwise_interior.consultation_sessions (company_id, session_id),
    CONSTRAINT fk_reference_quotes_policy FOREIGN KEY (company_id, policy_id)
        REFERENCES buildwise_interior.policies (company_id, policy_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.reference_quote_items (
    quote_item_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    quote_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_ref VARCHAR(255) COLLATE utf8mb4_0900_bin NOT NULL,
    name_snapshot VARCHAR(255) NOT NULL,
    quantity INT UNSIGNED NOT NULL,
    unit_price DECIMAL(15,2) NOT NULL,
    PRIMARY KEY (quote_item_id),
    KEY ix_reference_quote_items_quote (company_id, quote_id, quote_item_id),
    CONSTRAINT ck_reference_quote_items_source CHECK (CHAR_LENGTH(TRIM(source_ref)) > 0),
    CONSTRAINT ck_reference_quote_items_quantity CHECK (quantity > 0),
    CONSTRAINT ck_reference_quote_items_price CHECK (unit_price >= 0),
    CONSTRAINT fk_reference_quote_items_quote FOREIGN KEY (company_id, quote_id)
        REFERENCES buildwise_interior.reference_quotes (company_id, quote_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.validation_results (
    validation_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    quote_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    scope VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    check_type VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    verdict VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    severity VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    targets JSON NOT NULL,
    inputs JSON NOT NULL,
    evidence JSON NOT NULL,
    reason TEXT NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (validation_id),
    KEY ix_validation_results_run (company_id, session_id, run_id),
    KEY ix_validation_results_quote (company_id, session_id, quote_id),
    CONSTRAINT ck_validation_results_scope
        CHECK (CAST(scope AS BINARY) IN ('item', 'item_pair', 'space', 'configuration')),
    CONSTRAINT ck_validation_results_check_type CHECK (CHAR_LENGTH(TRIM(check_type)) > 0),
    CONSTRAINT ck_validation_results_verdict
        CHECK (CAST(verdict AS BINARY) IN ('PASS', 'FAIL', 'CONDITIONAL', 'UNKNOWN')),
    CONSTRAINT ck_validation_results_severity CHECK (CAST(severity AS BINARY) IN ('info', 'warn', 'block')),
    CONSTRAINT ck_validation_results_targets CHECK (JSON_TYPE(targets) = 'ARRAY'),
    CONSTRAINT ck_validation_results_inputs CHECK (JSON_TYPE(inputs) = 'OBJECT'),
    CONSTRAINT ck_validation_results_evidence CHECK (JSON_TYPE(evidence) IN ('OBJECT', 'ARRAY')),
    CONSTRAINT fk_validation_results_run FOREIGN KEY (company_id, session_id, run_id)
        REFERENCES buildwise_interior.workflow_runs (company_id, session_id, run_id),
    CONSTRAINT fk_validation_results_quote FOREIGN KEY (company_id, session_id, quote_id)
        REFERENCES buildwise_interior.reference_quotes (company_id, session_id, quote_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.purchase_requests (
    request_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    quote_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'requested',
    idempotency_key VARCHAR(80) COLLATE utf8mb4_0900_bin NOT NULL,
    requested_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (request_id),
    UNIQUE KEY uq_purchase_requests_idempotency (company_id, idempotency_key),
    KEY ix_purchase_requests_quote (company_id, quote_id),
    CONSTRAINT ck_purchase_requests_status
        CHECK (CAST(status AS BINARY) IN ('requested', 'accepted', 'declined', 'cancelled')),
    CONSTRAINT ck_purchase_requests_idempotency CHECK (
        CHAR_LENGTH(idempotency_key) BETWEEN 8 AND 80 AND idempotency_key = TRIM(idempotency_key)
    ),
    CONSTRAINT fk_purchase_requests_quote FOREIGN KEY (company_id, quote_id)
        REFERENCES buildwise_interior.reference_quotes (company_id, quote_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
