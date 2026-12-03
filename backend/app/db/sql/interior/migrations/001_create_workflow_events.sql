-- MySQL 8.4. Apply on the approved interior connection with a migration account.
-- All objects are qualified so the connection's default schema is never used.
-- DDL commits per statement. Reapplying creates missing objects; inspect existing
-- definitions before resuming a partial application. IF NOT EXISTS does not fix drift.
CREATE SCHEMA IF NOT EXISTS buildwise_interior
    DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

SET time_zone = '+00:00';

-- Binary comparisons reject trailing spaces in fixed values under PAD SPACE collations.
CREATE TABLE IF NOT EXISTS buildwise_interior.companies (
    company_id BIGINT UNSIGNED NOT NULL,
    domain_id VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'interior',
    name VARCHAR(100) NOT NULL,
    PRIMARY KEY (company_id),
    CONSTRAINT ck_companies_id CHECK (company_id > 0),
    CONSTRAINT ck_companies_domain CHECK (CAST(domain_id AS BINARY) = 'interior')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.accounts (
    account_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    login_id VARCHAR(191) COLLATE utf8mb4_0900_bin NOT NULL,
    role VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    password_hash VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (account_id),
    UNIQUE KEY uq_accounts_scope (company_id, account_id),
    UNIQUE KEY uq_accounts_login (company_id, login_id),
    CONSTRAINT ck_accounts_role CHECK (CAST(role AS BINARY) IN ('customer', 'staff', 'admin')),
    CONSTRAINT fk_accounts_company FOREIGN KEY (company_id)
        REFERENCES buildwise_interior.companies (company_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.consultation_sessions (
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_id BIGINT UNSIGNED NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'active',
    current_requirement_version INT UNSIGNED NOT NULL DEFAULT 0,
    requirements JSON NULL,
    last_event_seq BIGINT UNSIGNED NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (company_id, session_id),
    KEY ix_consultation_sessions_customer (company_id, customer_id),
    CONSTRAINT ck_consultation_sessions_requirements
        CHECK (requirements IS NULL OR JSON_TYPE(requirements) = 'OBJECT'),
    CONSTRAINT fk_consultation_sessions_customer FOREIGN KEY (company_id, customer_id)
        REFERENCES buildwise_interior.accounts (company_id, account_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS buildwise_interior.workflow_runs (
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    requirement_version INT UNSIGNED NOT NULL,
    status VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'pending',
    started_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    finished_at DATETIME(6) NULL,
    PRIMARY KEY (company_id, session_id, run_id),
    UNIQUE KEY uq_workflow_runs_event_scope (company_id, session_id, run_id, requirement_version),
    CONSTRAINT ck_workflow_runs_status CHECK (CAST(status AS BINARY) IN (
        'pending', 'running', 'needs_input', 'needs_revision',
        'completed', 'failed', 'cancelled', 'superseded'
    )),
    CONSTRAINT ck_workflow_runs_time CHECK (finished_at IS NULL OR finished_at >= started_at),
    CONSTRAINT fk_workflow_runs_session FOREIGN KEY (company_id, session_id)
        REFERENCES buildwise_interior.consultation_sessions (company_id, session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Append events in the same transaction as the session cursor update, with the
-- session row locked. The primary key prevents duplicate sequence numbers.
CREATE TABLE IF NOT EXISTS buildwise_interior.agent_events (
    company_id BIGINT UNSIGNED NOT NULL,
    session_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    seq BIGINT UNSIGNED NOT NULL,
    run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    requirement_version INT UNSIGNED NOT NULL,
    team VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NULL,
    type VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    status VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    occurred_at DATETIME(6) NOT NULL,
    message VARCHAR(500) NOT NULL,
    error JSON NULL,
    artifact JSON NULL,
    metrics JSON NULL,
    PRIMARY KEY (company_id, session_id, seq),
    KEY ix_agent_events_run (company_id, session_id, run_id, requirement_version),
    CONSTRAINT ck_agent_events_seq CHECK (seq > 0),
    CONSTRAINT ck_agent_events_team CHECK (
        team IS NULL OR CAST(team AS BINARY) IN ('consultation', 'design', 'validation', 'quotation')
    ),
    CONSTRAINT ck_agent_events_task_team CHECK (type NOT LIKE 'task.%' OR team IS NOT NULL),
    CONSTRAINT ck_agent_events_type CHECK (CAST(type AS BINARY) IN (
        'requirements.updated', 'run.started', 'run.completed', 'run.failed',
        'run.needs_input', 'run.needs_revision', 'run.superseded', 'task.started',
        'task.progress', 'task.retrying', 'task.completed', 'task.failed',
        'task.needs_input', 'order.created'
    )),
    CONSTRAINT ck_agent_events_status CHECK (CAST(status AS BINARY) IN (
        'pending', 'running', 'needs_input', 'needs_revision',
        'completed', 'failed', 'cancelled', 'superseded'
    )),
    CONSTRAINT ck_agent_events_error CHECK (error IS NULL OR JSON_TYPE(error) = 'OBJECT'),
    CONSTRAINT ck_agent_events_artifact CHECK (artifact IS NULL OR JSON_TYPE(artifact) = 'OBJECT'),
    CONSTRAINT ck_agent_events_metrics CHECK (metrics IS NULL OR JSON_TYPE(metrics) = 'OBJECT'),
    CONSTRAINT fk_agent_events_session FOREIGN KEY (company_id, session_id)
        REFERENCES buildwise_interior.consultation_sessions (company_id, session_id),
    CONSTRAINT fk_agent_events_run FOREIGN KEY (company_id, session_id, run_id, requirement_version)
        REFERENCES buildwise_interior.workflow_runs (company_id, session_id, run_id, requirement_version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
