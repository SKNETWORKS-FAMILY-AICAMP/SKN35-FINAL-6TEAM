-- Purchase consent uses the exact displayed quote, including when no seller fee policy exists.
ALTER TABLE dev_database.reference_quotes
    MODIFY policy_id BIGINT UNSIGNED NULL,
    ADD COLUMN consent_snapshot JSON NULL,
    ADD CONSTRAINT ck_pc_consent_policy CHECK (
        policy_id IS NOT NULL OR (consent_snapshot IS NOT NULL AND status='CONFIRMED')
    );

-- Keep historical recorder snapshots visible alongside new, committed purchases.
CREATE SQL SECURITY INVOKER VIEW dev_database.pc_quote_records AS
SELECT company_id, session_id, run_id, occurred_at, artifact
FROM dev_database.agent_events
WHERE JSON_UNQUOTE(JSON_EXTRACT(artifact, '$.kind'))='quotation'
UNION ALL
SELECT company_id, session_id,
       CAST(JSON_UNQUOTE(JSON_EXTRACT(consent_snapshot, '$.run_id')) AS CHAR(36) CHARACTER SET ascii) COLLATE ascii_bin,
       created_at, JSON_OBJECT('kind', 'quotation', 'id', quote_id, 'snapshot', consent_snapshot)
FROM dev_database.reference_quotes WHERE consent_snapshot IS NOT NULL;
