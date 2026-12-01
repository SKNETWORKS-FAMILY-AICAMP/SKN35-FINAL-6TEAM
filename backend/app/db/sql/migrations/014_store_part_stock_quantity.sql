-- Apply through app.db.schema --migrate-part-stock-quantity for checks and retries.
ALTER TABLE parts DROP CONSTRAINT ck_parts_currency;
ALTER TABLE parts MODIFY COLUMN currency CHAR(3) NULL DEFAULT 'KRW';
UPDATE parts SET currency = NULL WHERE currency = 'KRW';
ALTER TABLE parts CHANGE COLUMN currency stock_quantity INT UNSIGNED NULL DEFAULT NULL;
