# -*- coding: utf-8 -*-
"""Слой доступа к данным (PostgreSQL 16) для веб-каталога 3D-моделей мебели.

Модуль инкапсулирует все SQL-запросы приложения:

* выборку каталога с многокритериальной фильтрацией (Алгоритм 3 отчёта);
* детали товара и версий 3D-моделей вместе с протоколами валидации;
* выбор действующей редакции площадки на текущую дату;
* транзакционное создание новой версии модели и её файлов;
* запись протоколов валидации и отправок на площадки.

Параметры подключения берутся из переменных окружения (значения по умолчанию
соответствуют :file:`docker-compose.yml`: PostgreSQL на порту 5433).
"""

from __future__ import annotations

import hashlib
import os
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Iterable, Optional, Sequence

import psycopg2
import psycopg2.extras

# ---------------------------------------------------------------------------
# Параметры подключения (переменные окружения с дефолтами)
# ---------------------------------------------------------------------------
DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = int(os.environ.get("DB_PORT", "5433"))
DB_NAME = os.environ.get("DB_NAME", "furniture_catalog")
DB_USER = os.environ.get("DB_USER", "postgres")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "postgres")

# Допустимые значения перечислений (совпадают с CHECK-ограничениями schema.sql).
MODEL_STATUSES = ("DRAFT", "VALIDATED", "REJECTED", "PUBLISHED")
RULE_CODES = ("FORMATS_COMPLETE", "FILE_SIZE", "GLB_CONTENT", "GLB_HEADER")
VALIDATION_STATUSES = ("PASSED", "FAILED", "ERROR")
SUBMISSION_RESULTS = ("ACCEPTED", "REJECTED")
FILE_FORMATS = ("GLB", "USDZ")

_REASON_MAX = 1000  # validation_check_results.reason VARCHAR(1000)


# ---------------------------------------------------------------------------
# Низкоуровневые помощники подключения
# ---------------------------------------------------------------------------
def _connect():
    """Открывает новое соединение с курсором, отдающим строки как словари."""
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        cursor_factory=psycopg2.extras.RealDictCursor,
    )


@contextmanager
def connection():
    """Контекстный менеджер транзакции: commit при успехе, rollback при ошибке."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _fetch_all(sql: str, params: Sequence[Any] = ()) -> list:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            return [dict(row) for row in cur.fetchall()]


def _fetch_one(sql: str, params: Sequence[Any] = ()) -> Optional[dict]:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            row = cur.fetchone()
            return dict(row) if row else None


def _as_float(value: Any) -> Optional[float]:
    """NUMERIC (Decimal) -> float для удобства шаблонов и JSON; None остаётся None."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return value


def _normalize_product(row: dict) -> dict:
    for key in ("width_mm", "height_mm", "depth_mm"):
        if key in row:
            row[key] = _as_float(row[key])
    return row


def _normalize_variant(row: dict) -> dict:
    if "price" in row:
        row["price"] = _as_float(row["price"])
    return row


def _normalize_file(row: dict) -> dict:
    if "file_size_bytes" in row:
        row["file_size_bytes"] = int(row["file_size_bytes"])
    return row


# ---------------------------------------------------------------------------
# Справочники
# ---------------------------------------------------------------------------
def get_categories() -> list:
    """Список категорий каталога, отсортированный по названию."""
    return _fetch_all("SELECT id, name, slug FROM categories ORDER BY name;")


def list_profiles() -> list:
    """Активные площадки каталога (для форм валидации и модерации)."""
    return _fetch_all(
        "SELECT id, code, name FROM marketplace_profiles WHERE active = TRUE ORDER BY id;"
    )


# ---------------------------------------------------------------------------
# Каталог (Алгоритм 3)
# ---------------------------------------------------------------------------
_BASE_CATALOG_SQL = """
SELECT
    p.id             AS product_id,
    p.name           AS product_name,
    p.width_mm,
    p.height_mm,
    p.depth_mm,
    c.id             AS category_id,
    c.name           AS category_name,
    c.slug           AS category_slug,
    v.id             AS variant_id,
    v.sku,
    v.color_hex,
    v.price,
    m.id             AS model_id,
    m.version        AS model_version,
    m.overall_status AS model_status,
    m.is_current     AS model_is_current
FROM products AS p
JOIN categories       AS c ON c.id = p.category_id
JOIN product_variants AS v ON v.product_id = p.id
LEFT JOIN models_3d   AS m ON m.variant_id = v.id AND m.is_current = TRUE
"""

# В выдаче учитывается последний протокол по действующей редакции площадки.
_PLATFORM_READY_SQL = """
(
    SELECT report.validation_status
    FROM validation_reports AS report
    WHERE report.model_id = m.id
      AND report.revision_id = (
          SELECT revision.id
          FROM profile_revisions AS revision
          JOIN marketplace_profiles AS profile ON profile.id = revision.profile_id
          WHERE profile.code = %s AND profile.active
            AND revision.valid_from <= CURRENT_DATE
            AND (revision.valid_to IS NULL OR revision.valid_to >= CURRENT_DATE)
          ORDER BY revision.revision_no DESC
          LIMIT 1
      )
    ORDER BY report.performed_at DESC, report.id DESC
    LIMIT 1
) = 'PASSED'
"""


def get_catalog(
    search_query: Optional[str] = None,
    category: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    platform_readiness: Optional[str] = None,
) -> list:
    """Многокритериальная фильтрация каталога (Алгоритм 3).

    :param search_query: подстрока названия товара или SKU (без учёта регистра);
    :param category: slug, название или идентификатор категории;
    :param min_price / max_price: границы цены варианта (включительно);
    :param platform_readiness: код площадки; товар остаётся, только если у текущей
        версии модели есть прошедший проверку протокол этой площадки.

    Возвращает список товаров, у каждого — только подходящие варианты SKU.
    """
    conditions: list = []
    params: list = []

    if search_query and search_query.strip():
        like = f"%{search_query.strip().lower()}%"
        conditions.append("(lower(p.name) LIKE %s OR lower(v.sku) LIKE %s)")
        params.extend([like, like])

    if category and str(category).strip():
        cat = str(category).strip()
        conditions.append(
            "(lower(c.slug) = lower(%s) OR lower(c.name) = lower(%s) OR CAST(c.id AS TEXT) = %s)"
        )
        params.extend([cat, cat, cat])

    if min_price is not None:
        conditions.append("v.price >= %s")
        params.append(min_price)

    if max_price is not None:
        conditions.append("v.price <= %s")
        params.append(max_price)

    if platform_readiness and platform_readiness.strip():
        conditions.append(_PLATFORM_READY_SQL)
        params.append(platform_readiness.strip())

    sql = _BASE_CATALOG_SQL
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY p.id, v.price, v.id;"

    rows = _fetch_all(sql, params)
    if not rows:
        return []

    model_ids = sorted({row["model_id"] for row in rows if row["model_id"] is not None})
    files_by_model = _files_for_models(model_ids)
    reports_by_model = _latest_reports_for_models(model_ids)

    products: dict = {}
    for row in rows:
        pid = row["product_id"]
        product = products.get(pid)
        if product is None:
            product = {
                "id": pid,
                "name": row["product_name"],
                "width_mm": _as_float(row["width_mm"]),
                "height_mm": _as_float(row["height_mm"]),
                "depth_mm": _as_float(row["depth_mm"]),
                "category": {
                    "id": row["category_id"],
                    "name": row["category_name"],
                    "slug": row["category_slug"],
                },
                "variants": [],
            }
            products[pid] = product

        model = None
        if row["model_id"] is not None:
            mid = row["model_id"]
            model = {
                "id": mid,
                "version": row["model_version"],
                "overall_status": row["model_status"],
                "is_current": row["model_is_current"],
                "files": files_by_model.get(mid, []),
                "last_report": reports_by_model.get(mid),
            }

        product["variants"].append(
            {
                "id": row["variant_id"],
                "sku": row["sku"],
                "color_hex": row["color_hex"],
                "price": _as_float(row["price"]),
                "model": model,
            }
        )

    return list(products.values())


def _files_for_models(model_ids: Iterable[int]) -> dict:
    model_ids = list(model_ids)
    if not model_ids:
        return {}
    rows = _fetch_all(
        """
        SELECT id, model_id, file_name, format, file_size_bytes, sha256
        FROM model_files
        WHERE model_id = ANY(%s)
        ORDER BY model_id, format;
        """,
        [model_ids],
    )
    result: dict = {}
    for row in rows:
        result.setdefault(row["model_id"], []).append(_normalize_file(row))
    return result


def _latest_reports_for_models(model_ids: Iterable[int]) -> dict:
    """Последний по времени протокол валидации для каждой версии модели."""
    model_ids = list(model_ids)
    if not model_ids:
        return {}
    rows = _fetch_all(
        """
        SELECT DISTINCT ON (vr.model_id)
               vr.model_id,
               vr.id                AS report_id,
               vr.validation_status,
               vr.first_failure_rule,
               vr.performed_at
        FROM validation_reports AS vr
        WHERE vr.model_id = ANY(%s)
        ORDER BY vr.model_id, vr.performed_at DESC, vr.id DESC;
        """,
        [model_ids],
    )
    return {row["model_id"]: dict(row) for row in rows}


# ---------------------------------------------------------------------------
# Детали товара
# ---------------------------------------------------------------------------
def get_product_details(product_id: int) -> Optional[dict]:
    """Товар со всеми вариантами SKU, версиями моделей, протоколами и отправками."""
    product = _fetch_one(
        """
        SELECT p.id, p.name, p.width_mm, p.height_mm, p.depth_mm, p.created_at,
               c.id AS category_id, c.name AS category_name, c.slug AS category_slug
        FROM products AS p
        JOIN categories AS c ON c.id = p.category_id
        WHERE p.id = %s;
        """,
        [product_id],
    )
    if product is None:
        return None

    _normalize_product(product)
    product["category"] = {
        "id": product.pop("category_id"),
        "name": product.pop("category_name"),
        "slug": product.pop("category_slug"),
    }

    variants = _fetch_all(
        """
        SELECT id, product_id, sku, color_hex, price, created_at
        FROM product_variants
        WHERE product_id = %s
        ORDER BY id;
        """,
        [product_id],
    )
    for variant in variants:
        _normalize_variant(variant)
        variant["models"] = _variant_models(variant["id"])

    product["variants"] = variants
    return product


def _variant_models(variant_id: int) -> list:
    models = _fetch_all(
        """
        SELECT id, variant_id, version, overall_status, is_current, created_at
        FROM models_3d
        WHERE variant_id = %s
        ORDER BY version DESC;
        """,
        [variant_id],
    )
    for model in models:
        model["files"] = [
            _normalize_file(row)
            for row in _fetch_all(
                """
                SELECT id, model_id, file_name, format, file_size_bytes, sha256, created_at
                FROM model_files
                WHERE model_id = %s
                ORDER BY format;
                """,
                [model["id"]],
            )
        ]
        model["last_report"] = get_last_report(model["id"])
        model["submissions"] = _model_submissions(model["id"])
    return models


def get_last_report(model_id: int) -> Optional[dict]:
    """Последний протокол валидации версии модели вместе со строками проверок."""
    report = _fetch_one(
        """
        SELECT vr.id, vr.model_id, vr.revision_id, vr.validation_status,
               vr.first_failure_rule, vr.performed_at,
               pr.revision_no,
               mp.code AS profile_code, mp.name AS profile_name
        FROM validation_reports AS vr
        LEFT JOIN profile_revisions    AS pr ON pr.id = vr.revision_id
        LEFT JOIN marketplace_profiles AS mp ON mp.id = pr.profile_id
        WHERE vr.model_id = %s
        ORDER BY vr.performed_at DESC, vr.id DESC
        LIMIT 1;
        """,
        [model_id],
    )
    if report is None:
        return None
    report["checks"] = _fetch_all(
        """
        SELECT vcr.id, vcr.rule_code, vcr.outcome, vcr.reason,
               vcr.model_file_id, mf.file_name
        FROM validation_check_results AS vcr
        LEFT JOIN model_files AS mf ON mf.id = vcr.model_file_id
        WHERE vcr.report_id = %s
        ORDER BY vcr.id;
        """,
        [report["id"]],
    )
    return report


def _model_submissions(model_id: int) -> list:
    return _fetch_all(
        """
        SELECT ms.id, ms.model_id, ms.profile_id, ms.report_id, ms.result,
               ms.rejection_reason, ms.submitted_at,
               mp.code AS profile_code, mp.name AS profile_name
        FROM marketplace_submissions AS ms
        JOIN marketplace_profiles AS mp ON mp.id = ms.profile_id
        WHERE ms.model_id = %s
        ORDER BY ms.submitted_at DESC, ms.id DESC;
        """,
        [model_id],
    )


# ---------------------------------------------------------------------------
# Детальная информация о версии модели
# ---------------------------------------------------------------------------
def get_model_version(model_id: int) -> Optional[dict]:
    """Версия модели: файлы, габариты и SKU товара, протокол, история отправок."""
    row = _fetch_one(
        """
        SELECT m.id, m.variant_id, m.version, m.overall_status, m.is_current, m.created_at,
               v.sku, v.color_hex, v.price,
               p.id AS product_id, p.name AS product_name,
               p.width_mm, p.height_mm, p.depth_mm,
               c.id AS category_id, c.name AS category_name, c.slug AS category_slug
        FROM models_3d AS m
        JOIN product_variants AS v ON v.id = m.variant_id
        JOIN products         AS p ON p.id = v.product_id
        JOIN categories       AS c ON c.id = p.category_id
        WHERE m.id = %s;
        """,
        [model_id],
    )
    if row is None:
        return None

    model = {
        "id": row["id"],
        "variant_id": row["variant_id"],
        "version": row["version"],
        "overall_status": row["overall_status"],
        "is_current": row["is_current"],
        "created_at": row["created_at"],
        "variant": {
            "id": row["variant_id"],
            "sku": row["sku"],
            "color_hex": row["color_hex"],
            "price": _as_float(row["price"]),
        },
        "product": {
            "id": row["product_id"],
            "name": row["product_name"],
            "width_mm": _as_float(row["width_mm"]),
            "height_mm": _as_float(row["height_mm"]),
            "depth_mm": _as_float(row["depth_mm"]),
            "category": {
                "id": row["category_id"],
                "name": row["category_name"],
                "slug": row["category_slug"],
            },
        },
        "files": [
            _normalize_file(f)
            for f in _fetch_all(
                """
                SELECT id, model_id, file_name, format, file_size_bytes, sha256, created_at
                FROM model_files
                WHERE model_id = %s
                ORDER BY format;
                """,
                [model_id],
            )
        ],
        "last_report": get_last_report(model_id),
        "submissions": _model_submissions(model_id),
    }
    return model


# ---------------------------------------------------------------------------
# Действующая редакция площадки
# ---------------------------------------------------------------------------
def get_active_profile_revision(profile_code: str) -> Optional[dict]:
    """Редакция площадки, действующая на текущую дату (наибольший revision_no).

    Условия: профиль активен (``active=TRUE``), включительные границы
    ``valid_from <= today <= valid_to``. Возвращает профиль, редакцию и
    обязательные форматы одной структурой.
    """
    revision = _fetch_one(
        """
        SELECT mp.id   AS profile_id, mp.code, mp.name, mp.active,
               pr.id   AS revision_id, pr.revision_no, pr.max_file_size_bytes,
               pr.strict_glb_version, pr.valid_from, pr.valid_to
        FROM marketplace_profiles AS mp
        JOIN profile_revisions    AS pr ON pr.profile_id = mp.id
        WHERE mp.code = %s
          AND mp.active = TRUE
          AND pr.valid_from <= CURRENT_DATE
          AND (pr.valid_to IS NULL OR pr.valid_to >= CURRENT_DATE)
        ORDER BY pr.revision_no DESC
        LIMIT 1;
        """,
        [profile_code],
    )
    if revision is None:
        return None

    formats = _fetch_all(
        "SELECT format FROM profile_required_formats WHERE revision_id = %s ORDER BY format;",
        [revision["revision_id"]],
    )
    revision["required_formats"] = [row["format"] for row in formats]
    revision["max_file_size_bytes"] = int(revision["max_file_size_bytes"])
    revision["strict_glb_version"] = int(revision["strict_glb_version"])
    return revision


# ---------------------------------------------------------------------------
# Варианты и версии
# ---------------------------------------------------------------------------
def get_variant(variant_id: int) -> Optional[dict]:
    """Вариант товара (SKU) вместе с идентификатором товара."""
    row = _fetch_one(
        """
        SELECT id, product_id, sku, color_hex, price
        FROM product_variants
        WHERE id = %s;
        """,
        [variant_id],
    )
    return _normalize_variant(row) if row else None


def next_version_for_variant(variant_id: int) -> int:
    """Следующий номер версии модели для варианта (max + 1)."""
    row = _fetch_one(
        "SELECT COALESCE(MAX(version), 0) AS max_version FROM models_3d WHERE variant_id = %s;",
        [variant_id],
    )
    return int(row["max_version"]) + 1


def save_new_model_version(
    variant_id: int,
    version: int,
    files_data: list,
    created_by: Optional[str] = None,
) -> int:
    """Создаёт новую версию модели (``DRAFT``, ``is_current=TRUE``) с файлами.

    :param files_data: список словарей ``{"file_name", "format", "content"|"path"}``;
    :param created_by: автор операции. В схеме Части 3 отдельного столбца нет,
        поэтому значение используется только для журналирования.

    Транзакционно: сначала у прежних версий варианта сбрасывается
    ``is_current=FALSE`` (соблюдение частичного уникального индекса), затем
    вставляется новая версия и её файлы. Для каждого файла вычисляются реальный
    размер и ``sha256``. Возвращает идентификатор созданной версии.
    """
    if version <= 0:
        raise ValueError("Номер версии должен быть положительным")
    if not files_data:
        raise ValueError("Нужен хотя бы один файл модели")

    prepared: list = []
    for item in files_data:
        fmt = str(item.get("format") or "").upper()
        if fmt not in FILE_FORMATS:
            raise ValueError(f"Недопустимый формат файла: '{item.get('format')}'")

        content = item.get("content")
        if content is None and item.get("path"):
            with open(item["path"], "rb") as handle:
                content = handle.read()
        if content is None:
            raise ValueError(f"Не удалось получить содержимое файла '{item.get('file_name')}'")

        prepared.append(
            {
                "file_name": item.get("file_name") or f"model.{fmt.lower()}",
                "format": fmt,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )

    with connection() as conn:
        with conn.cursor() as cur:
            # Сброс признака актуальности у прежних версий этого варианта.
            cur.execute(
                "UPDATE models_3d SET is_current = FALSE WHERE variant_id = %s AND is_current = TRUE;",
                [variant_id],
            )
            cur.execute(
                """
                INSERT INTO models_3d (variant_id, version, overall_status, is_current)
                VALUES (%s, %s, 'DRAFT', TRUE)
                RETURNING id;
                """,
                [variant_id, version],
            )
            model_id = cur.fetchone()["id"]
            for entry in prepared:
                cur.execute(
                    """
                    INSERT INTO model_files (model_id, file_name, format, file_size_bytes, sha256)
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    [model_id, entry["file_name"], entry["format"], entry["size"], entry["sha256"]],
                )

    if created_by:
        print(
            "[db] Создана версия модели id=%s (variant=%s, version=%s) автором %s"
            % (model_id, variant_id, version, created_by)
        )
    return model_id


# ---------------------------------------------------------------------------
# Протоколы валидации
# ---------------------------------------------------------------------------
def save_validation_report(
    model_id: int,
    revision_id: Optional[int],
    status: str,
    check_results: list,
) -> int:
    """Сохраняет протокол валидации и строки результатов отдельных правил.

    :param status: ``PASSED`` / ``FAILED`` / ``ERROR``;
    :param check_results: список ``{"rule_code", "outcome", "reason", "model_file_id"}``.
    Возвращает идентификатор созданного протокола.
    """
    status = str(status or "").upper()
    if status not in VALIDATION_STATUSES:
        raise ValueError(f"Недопустимый статус протокола: '{status}'")

    first_failure = None
    for check in check_results:
        rule = str(check.get("rule_code") or "").upper()
        outcome = str(check.get("outcome") or "").upper()
        if outcome == "FAILED" and rule in RULE_CODES:
            first_failure = rule
            break

    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO validation_reports (model_id, revision_id, validation_status, first_failure_rule)
                VALUES (%s, %s, %s, %s)
                RETURNING id;
                """,
                [model_id, revision_id, status, first_failure],
            )
            report_id = cur.fetchone()["id"]

            for check in check_results:
                rule = str(check.get("rule_code") or "").upper()
                outcome = str(check.get("outcome") or "").upper()
                if rule not in RULE_CODES or outcome not in ("PASSED", "FAILED"):
                    continue
                reason = check.get("reason")
                if reason is not None:
                    reason = str(reason)[:_REASON_MAX]
                cur.execute(
                    """
                    INSERT INTO validation_check_results
                        (report_id, model_file_id, rule_code, outcome, reason)
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    [report_id, check.get("model_file_id"), rule, outcome, reason],
                )

    return report_id


def update_model_status(model_id: int, new_status: str) -> bool:
    """Меняет ``models_3d.overall_status``; возвращает True, если строка обновлена."""
    new_status = str(new_status or "").upper()
    if new_status not in MODEL_STATUSES:
        raise ValueError(f"Недопустимый статус модели: '{new_status}'")
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE models_3d SET overall_status = %s WHERE id = %s;",
                [new_status, model_id],
            )
            return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Отправки на площадки
# ---------------------------------------------------------------------------
def record_submission(
    model_id: int,
    profile_code: str,
    result: str,
    rejection_reason: Optional[str] = None,
) -> str:
    """Фиксирует отправку модели на площадку и меняет итоговый статус модели.

    ``ACCEPTED`` -> ``PUBLISHED``; ``REJECTED`` -> ``REJECTED`` (причина обязательна).
    Возвращает новый статус модели.
    """
    result = str(result or "").upper()
    if result not in SUBMISSION_RESULTS:
        raise ValueError(f"Недопустимый результат отправки: '{result}'")
    reason = (rejection_reason or "").strip()
    if result == "REJECTED" and not reason:
        raise ValueError("Для результата REJECTED причина отказа обязательна")

    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT overall_status FROM models_3d WHERE id = %s FOR UPDATE;", [model_id])
            model = cur.fetchone()
            if model is None or model["overall_status"] == "DRAFT":
                raise ValueError("Перед фиксацией результата утвердите модель")

            if model["overall_status"] == "REJECTED":
                cur.execute(
                    """
                    SELECT 1 FROM marketplace_submissions AS submission
                    JOIN validation_reports AS report ON report.id = submission.report_id
                    WHERE submission.model_id = %s AND report.validation_status = 'PASSED'
                    LIMIT 1;
                    """,
                    [model_id],
                )
                if cur.fetchone() is None:
                    raise ValueError("Перед фиксацией результата утвердите модель")

            profile = get_active_profile_revision(profile_code)
            if profile is None:
                raise ValueError("Для выбранной площадки нет действующей редакции требований")

            cur.execute(
                """
                SELECT id, validation_status
                FROM validation_reports
                WHERE model_id = %s AND revision_id = %s
                ORDER BY performed_at DESC, id DESC
                LIMIT 1;
                """,
                [model_id, profile["revision_id"]],
            )
            report = cur.fetchone()
            if report is None or report["validation_status"] != "PASSED":
                raise ValueError("Сначала пройдите проверку по действующим требованиям этой площадки")
            report_id = report["id"]

            cur.execute(
                """
                INSERT INTO marketplace_submissions (model_id, profile_id, report_id, result, rejection_reason)
                VALUES (%s, %s, %s, %s, %s);
                """,
                [model_id, profile["profile_id"], report_id, result, reason or None],
            )

            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM (
                        SELECT DISTINCT ON (profile_id) result
                        FROM marketplace_submissions
                        WHERE model_id = %s
                        ORDER BY profile_id, submitted_at DESC, id DESC
                    ) AS latest WHERE result = 'ACCEPTED'
                ) AS published;
                """,
                [model_id],
            )
            new_status = "PUBLISHED" if cur.fetchone()["published"] else "REJECTED"
            cur.execute(
                "UPDATE models_3d SET overall_status = %s WHERE id = %s;",
                [new_status, model_id],
            )

    return new_status







