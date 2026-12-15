BEGIN;
UPDATE products SET name = 'Мягкое кресло «Осло»' WHERE id = 1 AND name = 'Кресло скандинавское «Осло»';
UPDATE products SET name = 'Трёхместный диван «Нордик»' WHERE id = 2 AND name = 'Диван прямой «Нордик 3»';
UPDATE products SET name = 'Овальный журнальный стол «Берген»' WHERE id = 3 AND name = 'Стол журнальный «Берген»';
COMMIT;
