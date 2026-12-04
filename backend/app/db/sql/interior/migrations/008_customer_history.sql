-- Apply to the interior store before deploying customer consultation and checkout.
ALTER TABLE buildwise_interior.consultation_messages
    ADD COLUMN turn_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN reply_metadata JSON NULL,
    ADD UNIQUE KEY uq_interior_message_turn (company_id, session_id, turn_id, role);
ALTER TABLE buildwise_interior.reference_quotes
    MODIFY policy_id BIGINT UNSIGNED NULL,
    ADD COLUMN consent_snapshot JSON NULL,
    ADD CONSTRAINT ck_interior_consent_policy CHECK (
        policy_id IS NOT NULL OR (consent_snapshot IS NOT NULL AND status='CONFIRMED')
    );
