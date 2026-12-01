-- Apply after 004. Move the demo company's representative image URLs into a column.

ALTER TABLE buildwise_interior.catalog_items
    ADD COLUMN image_url TEXT NULL AFTER stock;

UPDATE buildwise_interior.catalog_items
SET image_url = JSON_UNQUOTE(JSON_EXTRACT(specs, '$.image_url')),
    specs = JSON_REMOVE(specs, '$.image_url')
WHERE company_id = 2026113001
    AND image_url IS NULL
    AND JSON_TYPE(JSON_EXTRACT(specs, '$.image_url')) = 'STRING'
    AND CHAR_LENGTH(TRIM(JSON_UNQUOTE(JSON_EXTRACT(specs, '$.image_url')))) > 0;
