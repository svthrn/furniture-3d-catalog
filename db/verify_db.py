#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Автономный проверочный скрипт физической модели PostgreSQL 16
для системы «3D-каталог мебели» (Часть 3).

Что делает:
  1. Подключается к базе данных, используя первый доступный механизм из
     приоритетного списка: psycopg2 -> asyncpg -> клиент psql (subprocess).
  2. Подсчитывает количество созданных таблиц в схеме public
     (ожидается 11 — по числу сущностей логической модели).
  3. Выполняет SQL-запрос выборки причины отказа по протоколу №17
     (воспроизведение отклонённой версии из Таблицы 2.12 отчёта) и печатает
     результат в консоль.

Параметры подключения берутся из переменных окружения (значения по умолчанию):
  DB_HOST=localhost  DB_PORT=5433  DB_NAME=furniture_catalog
  DB_USER=postgres   DB_PASSWORD=postgres

Пример запуска:
  python db/verify_db.py
"""

import csv
import io
import os
import shutil
import subprocess
import sys


# Гарантируем корректный вывод кириллицы независимо от кодовой страницы консоли.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass


EXPECTED_TABLE_COUNT = 11

DB_HOST = os.environ.get("DB_HOST", os.environ.get("PGHOST", "localhost"))
DB_PORT = int(os.getenv("DB_PORT", 5433))
DB_NAME = os.environ.get("DB_NAME", os.environ.get("PGDATABASE", "furniture_catalog"))
DB_USER = os.environ.get("DB_USER", os.environ.get("PGUSER", "postgres"))
DB_PASSWORD = os.environ.get("DB_PASSWORD", os.environ.get("PGPASSWORD", "postgres"))

# Подсчёт базовых таблиц в схеме public.
TABLE_COUNT_SQL = (
    "SELECT count(*) "
    "FROM information_schema.tables "
    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE';"
)

# Выборка причины отказа по протоколу №17 (Таблица 2.12 отчёта):
# протокол -> модель -> вариант товара -> редакция площадки -> результат проверки.
REJECTION_REASON_SQL = (
    "SELECT vr.id AS report_id, "
    "       mp.code AS platform, "
    "       pr.revision_no AS revision_no, "
    "       vr.model_id AS model_id, "
    "       m.variant_id AS variant_id, "
    "       pv.sku AS sku, "
    "       vcr.rule_code AS rule_code, "
    "       vcr.outcome AS outcome, "
    "       vcr.reason AS rejection_reason "
    "FROM validation_reports AS vr "
    "JOIN models_3d AS m ON m.id = vr.model_id "
    "JOIN product_variants AS pv ON pv.id = m.variant_id "
    "LEFT JOIN profile_revisions AS pr ON pr.id = vr.revision_id "
    "LEFT JOIN marketplace_profiles AS mp ON mp.id = pr.profile_id "
    "JOIN validation_check_results AS vcr ON vcr.report_id = vr.id "
    "WHERE vr.id = 17 AND vcr.outcome = 'FAILED' "
    "ORDER BY vcr.id;"
)


def query_with_psycopg2():
    """Результат через psycopg2 или None, если библиотека не установлена."""
    try:
        import psycopg2  # опциональная зависимость
    except ImportError:
        return None

    conn = psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(TABLE_COUNT_SQL)
            table_count = cur.fetchone()[0]
            cur.execute(REJECTION_REASON_SQL)
            columns = [desc[0] for desc in cur.description]
            rows = [tuple(row) for row in cur.fetchall()]
    finally:
        conn.close()
    return "psycopg2", int(table_count), columns, rows


def query_with_asyncpg():
    """Результат через asyncpg или None, если библиотека не установлена."""
    try:
        import asyncpg  # опциональная зависимость
    except ImportError:
        return None

    import asyncio

    async def _run():
        conn = await asyncpg.connect(
            host=DB_HOST, port=DB_PORT, database=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
        try:
            table_count = await conn.fetchval(TABLE_COUNT_SQL)
            records = await conn.fetch(REJECTION_REASON_SQL)
        finally:
            await conn.close()
        columns = list(records[0].keys()) if records else []
        rows = [tuple(record.values()) for record in records]
        return int(table_count), columns, rows

    table_count, columns, rows = asyncio.run(_run())
    return "asyncpg", table_count, columns, rows


def query_with_psql():
    """Результат через CLI psql или None, если утилита не найдена."""
    psql = shutil.which("psql")
    if not psql:
        return None

    env = dict(os.environ)
    env["PGPASSWORD"] = DB_PASSWORD
    env["PGCLIENTENCODING"] = "UTF8"

    base = [psql, "-X", "-v", "ON_ERROR_STOP=1",
            "-h", DB_HOST, "-p", str(DB_PORT), "-U", DB_USER, "-d", DB_NAME]

    count_proc = subprocess.run(
        base + ["-t", "-A", "-c", TABLE_COUNT_SQL],
        env=env, capture_output=True, text=True, encoding="utf-8",
    )
    if count_proc.returncode != 0:
        raise RuntimeError(count_proc.stderr.strip() or "psql: не удалось выполнить запрос")
    table_count = int(count_proc.stdout.strip().splitlines()[0])

    reason_proc = subprocess.run(
        base + ["--csv", "-c", REJECTION_REASON_SQL],
        env=env, capture_output=True, text=True, encoding="utf-8",
    )
    if reason_proc.returncode != 0:
        raise RuntimeError(reason_proc.stderr.strip() or "psql: не удалось выполнить запрос")

    parsed = [row for row in csv.reader(io.StringIO(reason_proc.stdout)) if row]
    columns = parsed[0] if parsed else []
    rows = [tuple(row) for row in parsed[1:]]
    return "psql", table_count, columns, rows


def _has_module(name):
    import importlib.util

    return importlib.util.find_spec(name) is not None


def collect_results():
    """Пробует доступные механизмы подключения по приоритету."""
    errors = []
    for probe in (query_with_psycopg2, query_with_asyncpg, query_with_psql):
        try:
            result = probe()
        except Exception as exc:  # noqa: BLE001 (диагностика любого драйвера)
            errors.append(f"{probe.__name__}: {exc}")
            continue
        if result is not None:
            return result, errors
    return None, errors


def _fmt(value):
    return "" if value is None else str(value)


def main():
    print("=" * 74)
    print(" Проверка физической модели PostgreSQL: 3D-каталог мебели (Часть 3)")
    print(f" Подключение: {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}")
    print("=" * 74)

    result, errors = collect_results()
    if result is None:
        print("[X] Не удалось подключиться к базе данных.")
        print("    Приоритет механизмов: psycopg2 -> asyncpg -> psql (CLI).")
        if not any((_has_module("psycopg2"), _has_module("asyncpg"), shutil.which("psql"))):
            print("    Драйвер не установлен и psql не найден в PATH.")
            print("    Установите:  pip install psycopg2-binary")
        for err in errors:
            print(f"    Ошибка подключения — {err}")
        return 1

    driver, table_count, columns, rows = result
    print(f"[i] Использованный механизм подключения: {driver}")

    ok = True
    if table_count == EXPECTED_TABLE_COUNT:
        print(f"[OK] Таблиц в схеме public: {table_count} (ожидалось {EXPECTED_TABLE_COUNT}).")
    else:
        ok = False
        print(f"[X]  Таблиц в схеме public: {table_count} (ожидалось {EXPECTED_TABLE_COUNT}).")

    print("-" * 74)
    print(" Причина отказа по протоколу №17 (Таблица 2.12):")
    if not rows:
        ok = False
        print("    [X] Строки с outcome = 'FAILED' для протокола 17 не найдены.")
    else:
        print("    " + " | ".join(columns))
        for row in rows:
            print("    " + " | ".join(_fmt(value) for value in row))
    print("-" * 74)

    if ok:
        print("[OK] Проверка завершена успешно.")
        return 0
    print("[X] Проверка завершена с замечаниями.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
