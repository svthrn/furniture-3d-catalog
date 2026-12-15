-- Для уже инициализированной демонстрационной БД. Новые версии не затрагиваются.
WITH files(model_id, sku, file_name, format, bytes, digest) AS (VALUES
    (1, 'CHAIR-SK-01-GREY', 'chair.glb', 'GLB', 867420, '2a2b64559e5c0afbd25444024af143f96572911768467fec6facb1947961039b'),
    (1, 'CHAIR-SK-01-GREY', 'chair.usdz', 'USDZ', 2200975, '232b130faa55c7d147f3b8eed161b23fd85f16a1d05fa1387841bad2fc9e44d5'),
    (2, 'CHAIR-SK-01-BEIGE', 'chair.glb', 'GLB', 954280, '0fefeadfc2dff5692ab0f2bedf51379be0adf5437ae0a5af8fda148f2cac368c'),
    (2, 'CHAIR-SK-01-BEIGE', 'chair.usdz', 'USDZ', 2397453, '309335f98b482674c7beb4d03dc8762fce2b6b5c0ef0623e89095808a1455ea6')
)
INSERT INTO model_files (model_id, file_name, format, file_size_bytes, sha256)
SELECT f.model_id, f.file_name, f.format, f.bytes, f.digest
FROM files f
JOIN models_3d m ON m.id = f.model_id AND m.version = 1
JOIN product_variants v ON v.id = m.variant_id AND v.sku = f.sku
WHERE NOT EXISTS (
    SELECT FROM model_files existing
    WHERE existing.model_id = f.model_id AND existing.format = f.format
      AND existing.sha256 = f.digest
)
ON CONFLICT (model_id, format) DO UPDATE
SET file_size_bytes = EXCLUDED.file_size_bytes, sha256 = EXCLUDED.sha256
WHERE model_files.file_name = EXCLUDED.file_name AND model_files.sha256 IN (
    'd52ea15ab28b6a8dbc5a7623dd23c044eaa0f6460322c22030cc6b976e365637',
    'fa10bba7599d7ebb5d795f84a7e6d96aba2afe91583f1042b994a6be2f4d7e13'
);
