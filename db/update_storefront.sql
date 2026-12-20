-- Однократное обновление демонстрационной БД без повторного запуска schema.sql.
-- Восстанавливаем статус только известных исходных комплектов из seed.sql.
BEGIN;
LOCK TABLE models_3d IN SHARE ROW EXCLUSIVE MODE;

WITH demo(id, sku, glb, usdz) AS (VALUES
    (2, 'CHAIR-SK-01-BEIGE',
     '0fefeadfc2dff5692ab0f2bedf51379be0adf5437ae0a5af8fda148f2cac368c',
     '309335f98b482674c7beb4d03dc8762fce2b6b5c0ef0623e89095808a1455ea6'),
    (3, 'SOFA-NR-02-BLUE',
     '22f4e56889ed7c3aae6f7453a7f9b5144b7daa945a5f05fedb2e6a1270a4e278',
     'a0693c6f9576bb60a10af1942006e532bc9ad4d136995dac7067f26ce25cde71'),
    (4, 'TBL-BG-03-OAK',
     '2a1dbf971a7754fe3b7bf8ec5c3a08e11c7cb68a704932f0c07158a790905dea',
     'bd95b823d979d8ffd6362b905243db18718d593f045a9ccae80c46aacc751c5d')
)
UPDATE models_3d AS m SET overall_status = 'VALIDATED'
FROM demo AS d JOIN product_variants AS v ON v.sku = d.sku
WHERE m.id = d.id AND m.variant_id = v.id AND m.version = 1 AND m.overall_status = 'DRAFT'
  AND EXISTS (SELECT 1 FROM model_files WHERE model_id = m.id AND format = 'GLB' AND sha256 = d.glb)
  AND EXISTS (SELECT 1 FROM model_files WHERE model_id = m.id AND format = 'USDZ' AND sha256 = d.usdz);

-- Не трогаем артикулы с уже выбранной рабочей версией.
UPDATE models_3d SET is_current = FALSE WHERE is_current AND overall_status = 'DRAFT';
WITH fallback AS (
    SELECT DISTINCT ON (m.variant_id) m.id
    FROM models_3d m
    WHERE m.overall_status IN ('VALIDATED', 'PUBLISHED')
      AND NOT EXISTS (SELECT 1 FROM models_3d x WHERE x.variant_id = m.variant_id AND x.is_current)
    ORDER BY m.variant_id, m.version DESC
)
UPDATE models_3d SET is_current = TRUE WHERE id IN (SELECT id FROM fallback);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'models_3d'::regclass
                   AND conname = 'chk_models_3d_current_not_draft') THEN
        ALTER TABLE models_3d ADD CONSTRAINT chk_models_3d_current_not_draft
            CHECK (NOT is_current OR overall_status <> 'DRAFT');
    END IF;
END $$;
COMMIT;
