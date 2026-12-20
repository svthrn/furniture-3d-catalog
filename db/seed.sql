-- =============================================================================
-- 3D-каталог мебели для электронной коммерции
-- Часть 3. Демонстрационные данные (seed)
-- Файл: db/seed.sql
--
-- Идентификаторы заданы явно (OVERRIDING SYSTEM VALUE), чтобы гарантированно
-- воспроизвести сценарии логической модели и Таблицу 2.12 отчёта:
--   * версия 2 кресла имеет models_3d.id = 5;
--   * отклонённый протокол имеет validation_reports.id = 17.
-- После вставки последовательности identity синхронизируются через setval().
-- =============================================================================

BEGIN;

-- -----------------------------------------------------------------------------
-- Категории
-- -----------------------------------------------------------------------------
INSERT INTO categories (id, name, slug) OVERRIDING SYSTEM VALUE VALUES
    (1, 'Мягкая мебель',    'soft-furniture'),
    (2, 'Кресла',           'armchairs'),
    (3, 'Диваны',           'sofas'),
    (4, 'Корпусная мебель', 'case-furniture');

-- -----------------------------------------------------------------------------
-- Товары (габариты в миллиметрах)
-- -----------------------------------------------------------------------------
INSERT INTO products (id, category_id, name, width_mm, height_mm, depth_mm)
OVERRIDING SYSTEM VALUE VALUES
    (1, 2, 'Мягкое кресло «Осло»', 740.00,  820.00, 780.00),
    (2, 3, 'Трёхместный диван «Нордик»',     2100.00, 850.00, 920.00),
    (3, 4, 'Овальный журнальный стол «Берген»',    900.00,  420.00, 500.00);

-- -----------------------------------------------------------------------------
-- Варианты товаров (SKU)
-- -----------------------------------------------------------------------------
INSERT INTO product_variants (id, product_id, sku, color_hex, price)
OVERRIDING SYSTEM VALUE VALUES
    (1, 1, 'CHAIR-SK-01-GREY',  '#808080', 18900.00),
    (2, 1, 'CHAIR-SK-01-BEIGE', '#D8C3A5', 18900.00),
    (3, 2, 'SOFA-NR-02-BLUE',   '#1E3A8A', 34900.00),
    (4, 3, 'TBL-BG-03-OAK',     '#B8894A', 12900.00);

-- -----------------------------------------------------------------------------
-- Версии 3D-моделей
-- id = 5 — воспроизведение отклонённой версии 2 кресла (Таблица 2.12).
-- На вариант CHAIR-SK-01-GREY приходится одна актуальная версия (id = 1),
-- поэтому частичный уникальный индекс «не более 1 is_current на вариант»
-- не нарушается.
-- -----------------------------------------------------------------------------
INSERT INTO models_3d (id, variant_id, version, overall_status, is_current)
OVERRIDING SYSTEM VALUE VALUES
    (1, 1, 1, 'PUBLISHED', TRUE),   -- кресло, версия 1 — актуальная, прошла проверку
    (2, 2, 1, 'VALIDATED', TRUE),   -- кресло бежевое, версия 1
    (3, 3, 1, 'VALIDATED', TRUE),   -- диван, версия 1
    (4, 4, 1, 'VALIDATED', TRUE),   -- стол, версия 1
    (5, 1, 2, 'REJECTED',  FALSE);  -- кресло, версия 2 — отклонена (ID = 5)

-- -----------------------------------------------------------------------------
-- Файлы 3D-моделей
-- Кресла «Осло» (model_id = 1 и 2): серый и бежевый варианты в GLB и USDZ.
-- Версия 2 кресла (model_id = 5): chair.glb с повреждённым заголовком
-- (chunk length 4000 при длине файла 48 байт) и корректный chair.usdz.
-- -----------------------------------------------------------------------------
INSERT INTO model_files (id, model_id, file_name, format, file_size_bytes, sha256)
OVERRIDING SYSTEM VALUE VALUES
    (1, 1, 'chair.glb', 'GLB', 867420, '2a2b64559e5c0afbd25444024af143f96572911768467fec6facb1947961039b'),
    (2, 1, 'chair.usdz', 'USDZ', 2200975, '232b130faa55c7d147f3b8eed161b23fd85f16a1d05fa1387841bad2fc9e44d5'),
    (3, 5, 'chair.glb', 'GLB', 48, '81a3775431c4fd27f995fca56cf0e92f24d3ea53839078a542ecf95c4a2d12be'),
    (4, 5, 'chair.usdz', 'USDZ', 229, 'fa10bba7599d7ebb5d795f84a7e6d96aba2afe91583f1042b994a6be2f4d7e13'),
    (5, 3, 'sofa.glb', 'GLB', 3566308, '22f4e56889ed7c3aae6f7453a7f9b5144b7daa945a5f05fedb2e6a1270a4e278'),
    (6, 3, 'sofa.usdz', 'USDZ', 5260059, 'a0693c6f9576bb60a10af1942006e532bc9ad4d136995dac7067f26ce25cde71'),
    (7, 2, 'chair.glb', 'GLB', 954280, '0fefeadfc2dff5692ab0f2bedf51379be0adf5437ae0a5af8fda148f2cac368c'),
    (8, 2, 'chair.usdz', 'USDZ', 2397453, '309335f98b482674c7beb4d03dc8762fce2b6b5c0ef0623e89095808a1455ea6'),
    (9, 4, 'table.glb', 'GLB', 564876, '2a1dbf971a7754fe3b7bf8ec5c3a08e11c7cb68a704932f0c07158a790905dea'),
    (10, 4, 'table.usdz', 'USDZ', 2759517, 'bd95b823d979d8ffd6362b905243db18718d593f045a9ccae80c46aacc751c5d');

-- -----------------------------------------------------------------------------
-- Площадки
-- -----------------------------------------------------------------------------
INSERT INTO marketplace_profiles (id, code, name, active) OVERRIDING SYSTEM VALUE VALUES
    (1, 'wildberries',   'Wildberries (Раздел «Мебель»)',              TRUE),
    (2, 'yandex_market', 'Яндекс Маркет',                               TRUE),
    (3, 'own_web_store', 'Собственный интернет-магазин (<model-viewer>)', TRUE);

-- -----------------------------------------------------------------------------
-- Редакции профилей
-- Wildberries: редакции 1, 2 (только GLB) и редакция 3 (GLB + USDZ).
-- Яндекс Маркет и собственный магазин: по одной редакции (GLB).
-- -----------------------------------------------------------------------------
INSERT INTO profile_revisions
    (id, profile_id, revision_no, max_file_size_bytes, strict_glb_version, valid_from, valid_to)
OVERRIDING SYSTEM VALUE VALUES
    (1, 1, 1, 26214400, 2, DATE '2023-01-01', DATE '2023-05-31'),  -- WB ред. 1 (25 МБ, GLB)
    (2, 1, 2, 26214400, 2, DATE '2023-06-01', DATE '2024-02-29'),  -- WB ред. 2 (25 МБ, GLB)
    (3, 1, 3, 26214400, 2, DATE '2024-03-01', NULL),               -- WB ред. 3 (25 МБ, GLB + USDZ)
    (4, 2, 1, 52428800, 2, DATE '2023-01-01', NULL),               -- Яндекс Маркет ред. 1 (50 МБ, GLB)
    (5, 3, 1, 31457280, 2, DATE '2023-01-01', NULL);               -- Свой магазин ред. 1 (30 МБ, GLB)

-- -----------------------------------------------------------------------------
-- Обязательные форматы редакций
-- -----------------------------------------------------------------------------
INSERT INTO profile_required_formats (id, revision_id, format) OVERRIDING SYSTEM VALUE VALUES
    (1, 1, 'GLB'),   -- WB ред. 1
    (2, 2, 'GLB'),   -- WB ред. 2
    (3, 3, 'GLB'),   -- WB ред. 3
    (4, 3, 'USDZ'),  -- WB ред. 3
    (5, 4, 'GLB'),   -- Яндекс Маркет ред. 1
    (6, 5, 'GLB');   -- Свой магазин ред. 1

-- -----------------------------------------------------------------------------
-- Протоколы валидации
-- id = 1  — успешный протокол версии 1 кресла (PASSED), редакция 3 Wildberries.
-- id = 17 — отклонённый протокол версии 2 кресла (FAILED), редакция 3 Wildberries.
-- -----------------------------------------------------------------------------
INSERT INTO validation_reports (id, model_id, revision_id, validation_status, first_failure_rule)
OVERRIDING SYSTEM VALUE VALUES
    (1,  1, 3, 'PASSED', NULL),
    (17, 5, 3, 'FAILED', 'GLB_HEADER');

-- -----------------------------------------------------------------------------
-- Результаты проверок
-- Протокол 1 (PASSED): все правила пройдены.
-- -----------------------------------------------------------------------------
INSERT INTO validation_check_results (id, report_id, model_file_id, rule_code, outcome, reason)
OVERRIDING SYSTEM VALUE VALUES
    (1, 1, NULL, 'FORMATS_COMPLETE', 'PASSED', 'Обязательные форматы присутствуют: GLB, USDZ'),
    (2, 1, 1,    'FILE_SIZE',        'PASSED', 'Файл chair.glb укладывается в весовой лимит'),
    (3, 1, 2,    'FILE_SIZE',        'PASSED', 'Файл chair.usdz укладывается в весовой лимит'),
    (4, 1, 1,    'GLB_CONTENT',      'PASSED', NULL),
    (5, 1, 1,    'GLB_HEADER',       'PASSED', NULL);

-- Протокол 17 (FAILED): провалено правило GLB_HEADER — воспроизведение Таблицы 2.12.
INSERT INTO validation_check_results (id, report_id, model_file_id, rule_code, outcome, reason)
OVERRIDING SYSTEM VALUE VALUES
    (6,  17, NULL, 'FORMATS_COMPLETE', 'PASSED', 'Обязательные форматы присутствуют: GLB, USDZ'),
    (7,  17, 3,    'FILE_SIZE',        'PASSED', 'Файл chair.glb укладывается в весовой лимит'),
    (8,  17, 4,    'FILE_SIZE',        'PASSED', 'Файл chair.usdz укладывается в весовой лимит'),
    (9,  17, 3,    'GLB_CONTENT',      'PASSED', NULL),
    (10, 17, 3,    'GLB_HEADER',       'FAILED',
         'Длина первого чанка 4000 байт выходит за конец файла (конец чанка 4020 > длина файла 48)');

-- -----------------------------------------------------------------------------
-- Отправки на площадки
-- -----------------------------------------------------------------------------
INSERT INTO marketplace_submissions (id, model_id, profile_id, report_id, result, rejection_reason)
OVERRIDING SYSTEM VALUE VALUES
    (1, 1, 1, 1,  'ACCEPTED', NULL),
    (2, 5, 1, 17, 'REJECTED', 'Модель отклонена: нарушен заголовок GLB (правило GLB_HEADER).');

-- -----------------------------------------------------------------------------
-- Синхронизация последовательностей identity с явно вставленными ключами.
-- -----------------------------------------------------------------------------
SELECT setval(pg_get_serial_sequence('categories',               'id'), (SELECT MAX(id) FROM categories));
SELECT setval(pg_get_serial_sequence('products',                 'id'), (SELECT MAX(id) FROM products));
SELECT setval(pg_get_serial_sequence('product_variants',         'id'), (SELECT MAX(id) FROM product_variants));
SELECT setval(pg_get_serial_sequence('models_3d',                'id'), (SELECT MAX(id) FROM models_3d));
SELECT setval(pg_get_serial_sequence('model_files',              'id'), (SELECT MAX(id) FROM model_files));
SELECT setval(pg_get_serial_sequence('marketplace_profiles',     'id'), (SELECT MAX(id) FROM marketplace_profiles));
SELECT setval(pg_get_serial_sequence('profile_revisions',        'id'), (SELECT MAX(id) FROM profile_revisions));
SELECT setval(pg_get_serial_sequence('profile_required_formats', 'id'), (SELECT MAX(id) FROM profile_required_formats));
SELECT setval(pg_get_serial_sequence('validation_reports',       'id'), (SELECT MAX(id) FROM validation_reports));
SELECT setval(pg_get_serial_sequence('validation_check_results', 'id'), (SELECT MAX(id) FROM validation_check_results));
SELECT setval(pg_get_serial_sequence('marketplace_submissions',  'id'), (SELECT MAX(id) FROM marketplace_submissions));

COMMIT;

-- =============================================================================
-- Конец файла db/seed.sql
-- =============================================================================
