-- Run on the approved PC dev_database after 013_add_common_operations.sql.
-- Verify SHOW CREATE TABLE before applying or resuming a partial migration.
-- Each DDL statement commits independently. Existing rows keep version scope 0.
ALTER TABLE dev_database.reference_quotes
    ADD COLUMN requirement_version INT UNSIGNED NOT NULL DEFAULT 0 AFTER session_id;

ALTER TABLE dev_database.reference_quotes
    ADD UNIQUE INDEX uq_reference_quotes_requirement_version
        (company_id, session_id, requirement_version, quote_version);

ALTER TABLE dev_database.reference_quotes
    DROP INDEX uq_reference_quotes_version;
