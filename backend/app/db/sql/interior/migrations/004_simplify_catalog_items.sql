-- Apply after 003. Export the original catalog sources before running this migration.
-- The data backfill covers the IKEA UK demo snapshot for company 2026113001.

ALTER TABLE buildwise_interior.catalog_items
    ADD COLUMN color VARCHAR(100) NULL AFTER name,
    ADD COLUMN stock INT UNSIGNED NOT NULL DEFAULT 0 AFTER price;

-- ECB 2026-11-30: EUR/KRW 1449.87 divided by EUR/GBP 0.83490.
-- The old currency guards the backfill against applying the rate twice.
UPDATE buildwise_interior.catalog_items
SET name = LEFT(name, CHAR_LENGTH(name) - CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(specs, '$.color'))) - 2),
    color = JSON_UNQUOTE(JSON_EXTRACT(specs, '$.color')),
    stock = 30,
    price = ROUND(price * CAST(14498700 AS DECIMAL(20,8)) / 8349, 0),
    currency = 'KRW',
    specs = JSON_REMOVE(specs, '$.color', '$._provenance')
WHERE company_id = 2026113001
    AND currency = 'GBP'
    AND source_ref = CONCAT('ikeahacker:gb:', sku)
    AND JSON_UNQUOTE(JSON_EXTRACT(specs, '$._provenance.source_blob')) = '4cffa3c2a64a2a3c14f0e50a93a667a858d7c5f5'
    AND JSON_TYPE(JSON_EXTRACT(specs, '$.color')) = 'STRING'
    AND CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(specs, '$.color'))) BETWEEN 1 AND 100
    AND RIGHT(name, CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(specs, '$.color'))) + 2)
        = CONCAT(', ', JSON_UNQUOTE(JSON_EXTRACT(specs, '$.color')));

-- Enforce the presence of color before removing any original fields.
ALTER TABLE buildwise_interior.catalog_items
    MODIFY COLUMN color VARCHAR(100) NOT NULL;

ALTER TABLE buildwise_interior.catalog_items
    MODIFY COLUMN price DECIMAL(15,0) NULL COMMENT 'Whole Korean won (KRW)';

ALTER TABLE buildwise_interior.catalog_items DROP CONSTRAINT ck_catalog_items_price_checked;
ALTER TABLE buildwise_interior.catalog_items DROP CONSTRAINT ck_catalog_items_price_status;
ALTER TABLE buildwise_interior.catalog_items DROP CONSTRAINT ck_catalog_items_data_status;

ALTER TABLE buildwise_interior.catalog_items
    DROP COLUMN currency,
    DROP COLUMN price_checked_at,
    DROP COLUMN price_status,
    DROP COLUMN data_status,
    DROP COLUMN source_ref,
    DROP COLUMN source_url;
