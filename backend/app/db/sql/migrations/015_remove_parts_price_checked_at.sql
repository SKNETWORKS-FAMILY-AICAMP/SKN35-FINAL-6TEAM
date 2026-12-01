-- Apply through app.db.schema --migrate-part-price-checked-at.
ALTER TABLE parts DROP CONSTRAINT ck_parts_price_checked_at;
ALTER TABLE parts DROP COLUMN price_checked_at;
