-- Добавляет отсутствующие файлы исходной версии «Берген» без замены загрузок.
WITH files(file_name, format, bytes, digest) AS (VALUES
    ('table.glb', 'GLB', 564876, '2a1dbf971a7754fe3b7bf8ec5c3a08e11c7cb68a704932f0c07158a790905dea'),
    ('table.usdz', 'USDZ', 2759517, 'bd95b823d979d8ffd6362b905243db18718d593f045a9ccae80c46aacc751c5d')
)
INSERT INTO model_files (model_id, file_name, format, file_size_bytes, sha256)
SELECT m.id, f.file_name, f.format, f.bytes, f.digest
FROM models_3d m
JOIN product_variants v ON v.id = m.variant_id
CROSS JOIN files f
WHERE m.id = 4 AND m.version = 1 AND v.sku = 'TBL-BG-03-OAK'
  AND NOT EXISTS (
      SELECT FROM model_files existing
      WHERE existing.model_id = m.id AND existing.format = f.format
  )
ON CONFLICT (model_id, format) DO NOTHING;
