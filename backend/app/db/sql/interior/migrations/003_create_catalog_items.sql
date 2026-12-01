-- Apply after 001 and 002 on the approved buildwise_interior connection.
-- On TiDB, verify that CHECK and FOREIGN KEY enforcement are enabled.
SET time_zone = '+00:00';

CREATE TABLE IF NOT EXISTS buildwise_interior.catalog_items (
    catalog_item_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    company_id BIGINT UNSIGNED NOT NULL,
    sku VARCHAR(191) COLLATE utf8mb4_0900_bin NOT NULL,
    category VARCHAR(64) COLLATE utf8mb4_0900_bin NOT NULL,
    name VARCHAR(255) NOT NULL,
    price DECIMAL(15,2) NULL,
    currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'KRW',
    price_status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'unconfirmed',
    data_status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'unverified',
    specs JSON NOT NULL,
    source_ref VARCHAR(191) COLLATE utf8mb4_0900_bin NOT NULL,
    source_url TEXT NULL,
    price_checked_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (catalog_item_id),
    UNIQUE KEY uq_catalog_items_sku (company_id, sku),
    KEY ix_catalog_items_category (company_id, category, catalog_item_id),
    CONSTRAINT ck_catalog_items_price_positive CHECK (price IS NULL OR price > 0),
    CONSTRAINT ck_catalog_items_price_status CHECK (
        (CAST(price_status AS BINARY) = 'unconfirmed' AND price IS NULL)
        OR (CAST(price_status AS BINARY) IN ('confirmed', 'test') AND price IS NOT NULL)
    ),
    CONSTRAINT ck_catalog_items_price_checked CHECK (
        CAST(price_status AS BINARY) <> 'confirmed' OR price_checked_at IS NOT NULL
    ),
    CONSTRAINT ck_catalog_items_data_status CHECK (
        CAST(data_status AS BINARY) IN ('verified', 'unverified', 'test')
    ),
    CONSTRAINT ck_catalog_items_specs CHECK (JSON_TYPE(specs) = 'OBJECT'),
    CONSTRAINT fk_catalog_items_company FOREIGN KEY (company_id)
        REFERENCES buildwise_interior.companies (company_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
