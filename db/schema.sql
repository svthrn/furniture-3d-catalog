-- =============================================================================
-- 3D-каталог мебели для электронной коммерции
-- Часть 3. Физическая модель данных (PostgreSQL 16)
-- Файл: db/schema.sql
--
-- Схема реализует 11 сущностей логической модели (подраздел 2.3):
--   1. categories                7. profile_required_formats
--   2. products                  8. validation_reports
--   3. product_variants          9. validation_check_results
--   4. models_3d                10. marketplace_submissions
--   5. model_files              11. marketplace_profiles
--   6. profile_revisions
--
-- Скрипт идемпотентен: повторный запуск полностью пересоздаёт схему.
-- =============================================================================

-- Полная пересборка схемы (DROP идёт в обратном порядке зависимостей).
DROP TABLE IF EXISTS marketplace_submissions    CASCADE;
DROP TABLE IF EXISTS validation_check_results   CASCADE;
DROP TABLE IF EXISTS validation_reports         CASCADE;
DROP TABLE IF EXISTS profile_required_formats   CASCADE;
DROP TABLE IF EXISTS profile_revisions          CASCADE;
DROP TABLE IF EXISTS marketplace_profiles       CASCADE;
DROP TABLE IF EXISTS model_files                CASCADE;
DROP TABLE IF EXISTS models_3d                  CASCADE;
DROP TABLE IF EXISTS product_variants           CASCADE;
DROP TABLE IF EXISTS products                   CASCADE;
DROP TABLE IF EXISTS categories                 CASCADE;

-- -----------------------------------------------------------------------------
-- 1. categories — категории каталога мебели
-- -----------------------------------------------------------------------------
CREATE TABLE categories (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       VARCHAR(255) NOT NULL,
    slug       VARCHAR(255) NOT NULL,
    created_at TIMESTAMP    NOT NULL DEFAULT now(),
    CONSTRAINT uq_categories_name UNIQUE (name),
    CONSTRAINT uq_categories_slug UNIQUE (slug)
);

-- -----------------------------------------------------------------------------
-- 2. products — товары (мебельные изделия)
-- Габариты заданы в миллиметрах и должны быть строго положительными.
-- -----------------------------------------------------------------------------
CREATE TABLE products (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_id BIGINT        NOT NULL,
    name        VARCHAR(255)  NOT NULL,
    width_mm    NUMERIC(12,2) NOT NULL,
    height_mm   NUMERIC(12,2) NOT NULL,
    depth_mm    NUMERIC(12,2) NOT NULL,
    created_at  TIMESTAMP     NOT NULL DEFAULT now(),
    CONSTRAINT fk_products_category
        FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE RESTRICT,
    CONSTRAINT chk_products_dimensions_positive
        CHECK (width_mm > 0 AND height_mm > 0 AND depth_mm > 0)
);

-- -----------------------------------------------------------------------------
-- 3. product_variants — варианты товара (SKU)
-- Цвет хранится в формате #RRGGBB, цена не может быть отрицательной.
-- -----------------------------------------------------------------------------
CREATE TABLE product_variants (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id BIGINT        NOT NULL,
    sku        VARCHAR(64)   NOT NULL,
    color_hex  VARCHAR(7)    NOT NULL,
    price      NUMERIC(12,2) NOT NULL,
    created_at TIMESTAMP     NOT NULL DEFAULT now(),
    CONSTRAINT fk_product_variants_product
        FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE,
    CONSTRAINT uq_product_variants_sku UNIQUE (sku),
    CONSTRAINT chk_product_variants_price_non_negative CHECK (price >= 0),
    CONSTRAINT chk_product_variants_color_hex CHECK (color_hex ~ '^#[0-9A-Fa-f]{6}$')
);

-- -----------------------------------------------------------------------------
-- 4. models_3d — версии 3D-модели, привязанные к варианту товара
-- Версия нумеруется с 1; на один вариант SKU допускается строго не более
-- одной текущей версии (частичный уникальный индекс ниже).
-- -----------------------------------------------------------------------------
CREATE TABLE models_3d (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    variant_id     BIGINT      NOT NULL,
    version        INTEGER     NOT NULL,
    overall_status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    is_current     BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at     TIMESTAMP   NOT NULL DEFAULT now(),
    CONSTRAINT fk_models_3d_variant
        FOREIGN KEY (variant_id) REFERENCES product_variants (id) ON DELETE CASCADE,
    CONSTRAINT uq_models_3d_variant_version UNIQUE (variant_id, version),
    CONSTRAINT chk_models_3d_current_not_draft CHECK (NOT is_current OR overall_status <> 'DRAFT'),
    CONSTRAINT chk_models_3d_version_positive CHECK (version > 0),
    CONSTRAINT chk_models_3d_overall_status
        CHECK (overall_status IN ('DRAFT', 'VALIDATED', 'REJECTED', 'PUBLISHED'))
);

-- Строго не более одной текущей версии на вариант SKU.
CREATE UNIQUE INDEX uq_models_3d_single_current_per_variant
    ON models_3d (variant_id)
    WHERE is_current = TRUE;

-- -----------------------------------------------------------------------------
-- 5. model_files — файлы 3D-модели (GLB / USDZ) с контрольной суммой sha256
-- -----------------------------------------------------------------------------
CREATE TABLE model_files (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_id        BIGINT       NOT NULL,
    file_name       VARCHAR(255) NOT NULL,
    format          VARCHAR(10)  NOT NULL,
    file_size_bytes BIGINT       NOT NULL,
    sha256          CHAR(64)     NOT NULL,
    created_at      TIMESTAMP    NOT NULL DEFAULT now(),
    CONSTRAINT fk_model_files_model
        FOREIGN KEY (model_id) REFERENCES models_3d (id) ON DELETE CASCADE,
    CONSTRAINT uq_model_files_model_format UNIQUE (model_id, format),
    CONSTRAINT chk_model_files_format CHECK (format IN ('GLB', 'USDZ')),
    CONSTRAINT chk_model_files_size_non_negative CHECK (file_size_bytes >= 0),
    CONSTRAINT chk_model_files_sha256_hex CHECK (sha256 ~ '^[0-9A-Fa-f]{64}$')
);

-- -----------------------------------------------------------------------------
-- 6. marketplace_profiles — профили торговых площадок
-- -----------------------------------------------------------------------------
CREATE TABLE marketplace_profiles (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code       VARCHAR(50)  NOT NULL,
    name       VARCHAR(255) NOT NULL,
    active     BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP    NOT NULL DEFAULT now(),
    CONSTRAINT uq_marketplace_profiles_code UNIQUE (code)
);

-- -----------------------------------------------------------------------------
-- 7. profile_revisions — редакции профиля площадки (правила проверки)
-- -----------------------------------------------------------------------------
CREATE TABLE profile_revisions (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile_id          BIGINT    NOT NULL,
    revision_no         INTEGER   NOT NULL,
    max_file_size_bytes BIGINT    NOT NULL,
    strict_glb_version  INTEGER   NOT NULL,
    valid_from          DATE      NOT NULL,
    valid_to            DATE,
    created_at          TIMESTAMP NOT NULL DEFAULT now(),
    CONSTRAINT fk_profile_revisions_profile
        FOREIGN KEY (profile_id) REFERENCES marketplace_profiles (id) ON DELETE CASCADE,
    CONSTRAINT uq_profile_revisions_profile_no UNIQUE (profile_id, revision_no),
    CONSTRAINT chk_profile_revisions_no_positive CHECK (revision_no > 0),
    CONSTRAINT chk_profile_revisions_max_size_positive CHECK (max_file_size_bytes > 0),
    CONSTRAINT chk_profile_revisions_glb_version_positive CHECK (strict_glb_version > 0),
    CONSTRAINT chk_profile_revisions_valid_range
        CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

-- -----------------------------------------------------------------------------
-- 8. profile_required_formats — обязательные форматы файлов в редакции профиля
-- -----------------------------------------------------------------------------
CREATE TABLE profile_required_formats (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id BIGINT      NOT NULL,
    format      VARCHAR(10) NOT NULL,
    CONSTRAINT fk_profile_required_formats_revision
        FOREIGN KEY (revision_id) REFERENCES profile_revisions (id) ON DELETE CASCADE,
    CONSTRAINT uq_profile_required_formats_revision_format UNIQUE (revision_id, format),
    CONSTRAINT chk_profile_required_formats_format CHECK (format IN ('GLB', 'USDZ'))
);

-- -----------------------------------------------------------------------------
-- 9. validation_reports — протоколы валидации модели
-- Протокол может ссылаться на редакцию профиля (ON DELETE SET NULL — история
-- сохраняется, если редакция удалена).
-- -----------------------------------------------------------------------------
CREATE TABLE validation_reports (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_id           BIGINT      NOT NULL,
    revision_id        BIGINT,
    validation_status  VARCHAR(10) NOT NULL,
    first_failure_rule VARCHAR(30),
    performed_at       TIMESTAMP   NOT NULL DEFAULT now(),
    CONSTRAINT fk_validation_reports_model
        FOREIGN KEY (model_id) REFERENCES models_3d (id) ON DELETE CASCADE,
    CONSTRAINT fk_validation_reports_revision
        FOREIGN KEY (revision_id) REFERENCES profile_revisions (id) ON DELETE SET NULL,
    CONSTRAINT chk_validation_reports_status
        CHECK (validation_status IN ('PASSED', 'FAILED', 'ERROR')),
    CONSTRAINT chk_validation_reports_first_failure_rule
        CHECK (first_failure_rule IS NULL
               OR first_failure_rule IN ('FORMATS_COMPLETE', 'FILE_SIZE', 'GLB_CONTENT', 'GLB_HEADER'))
);

-- -----------------------------------------------------------------------------
-- 10. validation_check_results — результаты отдельных проверок протокола
-- Правило может быть привязано к конкретному файлу (ON DELETE SET NULL).
-- -----------------------------------------------------------------------------
CREATE TABLE validation_check_results (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id     BIGINT        NOT NULL,
    model_file_id BIGINT,
    rule_code     VARCHAR(30)   NOT NULL,
    outcome       VARCHAR(10)   NOT NULL,
    reason        VARCHAR(1000),
    created_at    TIMESTAMP     NOT NULL DEFAULT now(),
    CONSTRAINT fk_validation_check_results_report
        FOREIGN KEY (report_id) REFERENCES validation_reports (id) ON DELETE CASCADE,
    CONSTRAINT fk_validation_check_results_file
        FOREIGN KEY (model_file_id) REFERENCES model_files (id) ON DELETE SET NULL,
    CONSTRAINT chk_validation_check_results_rule_code
        CHECK (rule_code IN ('FORMATS_COMPLETE', 'FILE_SIZE', 'GLB_CONTENT', 'GLB_HEADER')),
    CONSTRAINT chk_validation_check_results_outcome
        CHECK (outcome IN ('PASSED', 'FAILED'))
);

-- -----------------------------------------------------------------------------
-- 11. marketplace_submissions — отправки моделей на площадки
-- При результате REJECTED причина отказа обязательна и не может быть пустой.
-- -----------------------------------------------------------------------------
CREATE TABLE marketplace_submissions (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_id         BIGINT      NOT NULL,
    profile_id       BIGINT      NOT NULL,
    report_id        BIGINT,
    result           VARCHAR(10) NOT NULL,
    rejection_reason VARCHAR(1000),
    submitted_at     TIMESTAMP   NOT NULL DEFAULT now(),
    CONSTRAINT fk_marketplace_submissions_model
        FOREIGN KEY (model_id) REFERENCES models_3d (id) ON DELETE CASCADE,
    CONSTRAINT fk_marketplace_submissions_profile
        FOREIGN KEY (profile_id) REFERENCES marketplace_profiles (id) ON DELETE RESTRICT,
    CONSTRAINT fk_marketplace_submissions_report
        FOREIGN KEY (report_id) REFERENCES validation_reports (id) ON DELETE SET NULL,
    CONSTRAINT chk_marketplace_submissions_result
        CHECK (result IN ('ACCEPTED', 'REJECTED')),
    CONSTRAINT chk_marketplace_submissions_rejection_reason
        CHECK (result <> 'REJECTED'
               OR (rejection_reason IS NOT NULL AND btrim(rejection_reason) <> ''))
);

-- =============================================================================
-- ИНДЕКСЫ
--  * индексы по внешним ключам — ускоряют JOIN и каскадные операции;
--  * индексы по часто фильтруемым столбцам — ускоряют выборки каталога.
-- =============================================================================

-- Внешние ключи
CREATE INDEX idx_products_category_id          ON products (category_id);
CREATE INDEX idx_product_variants_product_id   ON product_variants (product_id);
CREATE INDEX idx_models_3d_variant_id          ON models_3d (variant_id);
CREATE INDEX idx_model_files_model_id          ON model_files (model_id);
CREATE INDEX idx_profile_revisions_profile_id  ON profile_revisions (profile_id);
CREATE INDEX idx_profile_req_formats_revision  ON profile_required_formats (revision_id);
CREATE INDEX idx_validation_reports_model_id   ON validation_reports (model_id);
CREATE INDEX idx_validation_reports_revision   ON validation_reports (revision_id);
CREATE INDEX idx_val_check_results_report_id   ON validation_check_results (report_id);
CREATE INDEX idx_val_check_results_file_id     ON validation_check_results (model_file_id);
CREATE INDEX idx_mkt_submissions_model_id      ON marketplace_submissions (model_id);
CREATE INDEX idx_mkt_submissions_profile_id    ON marketplace_submissions (profile_id);
CREATE INDEX idx_mkt_submissions_report_id     ON marketplace_submissions (report_id);

-- Частые выборки и фильтрация каталога
CREATE INDEX idx_products_name_lower           ON products (lower(name));
CREATE INDEX idx_product_variants_price        ON product_variants (price);
CREATE INDEX idx_models_3d_overall_status      ON models_3d (overall_status);
CREATE INDEX idx_models_3d_variant_current     ON models_3d (variant_id, is_current);
CREATE INDEX idx_model_files_format            ON model_files (format);
CREATE INDEX idx_validation_reports_status     ON validation_reports (validation_status);
CREATE INDEX idx_val_check_results_rule_code   ON validation_check_results (rule_code);
CREATE INDEX idx_marketplace_profiles_active   ON marketplace_profiles (active);
CREATE INDEX idx_mkt_submissions_result        ON marketplace_submissions (result);

-- =============================================================================
-- Конец файла db/schema.sql
-- =============================================================================
