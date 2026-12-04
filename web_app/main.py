# -*- coding: utf-8 -*-
"""FastAPI-приложение каталога мебели с 3D/AR-просмотром ``<model-viewer>``.

Реализованы следующие возможности:

* витрина каталога с многокритериальными фильтрами (Алгоритм 3);
* страница товара с выбором SKU, историей версий и протоколами валидации;
* интерактивный 3D-просмотр версии модели и генерация кода встраивания
  (Операция 5 отчёта);
* загрузка новых версий (``.glb`` / ``.usdz``) с вычислением размера и ``sha256``;
* запуск проверки по площадке через Java-валидатор (``127.0.0.1:8081``);
* ручное утверждение соответствия товару (шаг 5б BPMN);
* отправка на площадку и скачивание проверенных файлов.

Запуск (без вечного процесса): ``uvicorn main:app --reload`` из каталога ``web_app``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

# Локальные модули соседнего уровня: делаем каталог web_app импортируемым.
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import db  # noqa: E402
import validator_client  # noqa: E402

# ---------------------------------------------------------------------------
# Пути
# ---------------------------------------------------------------------------
PROJECT_ROOT = BASE_DIR.parent
STORAGE_MODELS_DIR = PROJECT_ROOT / "storage" / "models"
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

STORAGE_MODELS_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Приложение
# ---------------------------------------------------------------------------
app = FastAPI(title="3D-каталог мебели", description="Каталог мебели с 3D/AR-просмотром")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/storage/models", StaticFiles(directory=str(STORAGE_MODELS_DIR)), name="models")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Площадки для форм (модерация, валидация). Дублируют справочник из БД для шаблонов.
PLATFORM_CHOICES = [
    {"code": "wildberries", "name": "Wildberries"},
    {"code": "yandex_market", "name": "Яндекс Маркет"},
    {"code": "own_web_store", "name": "Собственный интернет-магазин"},
]

ALLOWED_EXTENSIONS = {".glb": "GLB", ".usdz": "USDZ"}


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------
def _parse_float(value: Optional[str]) -> Optional[float]:
    """Мягкий разбор необязательного числового query-параметра."""
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None


def format_price(value: Optional[float]) -> str:
    """Форматирует цену в рублях с пробелами между разрядами."""
    if value is None:
        return "—"
    return f"{value:,.0f}".replace(",", " ") + " ₽"


def format_dims(product: dict) -> str:
    """Строка габаритов (Ш × В × Г, мм)."""
    return (
        f"{product['width_mm']:.0f} × {product['height_mm']:.0f} × "
        f"{product['depth_mm']:.0f} мм"
    )


def resolve_model_file_path(model_id: int, file_name: str) -> Path:
    """Физический путь к файлу модели.

    Сначала ищется файл в каталоге ``model_<id>/``, затем — напрямую в
    ``storage/models`` (совместимость с синтетическими образцами).
    """
    name = Path(file_name).name
    candidates = [
        STORAGE_MODELS_DIR / f"model_{model_id}" / name,
        STORAGE_MODELS_DIR / name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def web_path(model_id: int, file_name: str) -> str:
    """Публичный URL файла модели для ``<model-viewer>`` и ссылок на скачивание."""
    return f"/storage/models/model_{model_id}/{quote(Path(file_name).name)}"


def _find_file(files: list, fmt: str) -> Optional[dict]:
    for item in files:
        if str(item.get("format")).upper() == fmt:
            return item
    return None


def build_embed_code(model: dict) -> str:
    """Операция 5: генерация готового HTML-кода тега ``<model-viewer>``.

    Используются реальные веб-пути к файлам версии модели; ``ios-src`` (USDZ)
    добавляется только при наличии соответствующего файла.
    """
    files = model.get("files") or []
    glb = _find_file(files, "GLB")
    usdz = _find_file(files, "USDZ")
    if not glb and not usdz:
        return "<!-- У версии модели нет файлов GLB/USDZ для встраивания -->"

    primary = glb or usdz
    src = web_path(model["id"], primary["file_name"])
    alt = f"{model['product']['name']} — {model['variant']['sku']}"

    lines = ["<model-viewer"]
    lines.append(f'  src="{src}"')
    if glb and usdz:
        lines.append(f'  ios-src="{web_path(model["id"], usdz["file_name"])}"')
    lines.append(f'  alt="{alt}"')
    lines.append("  camera-controls")
    lines.append("  auto-rotate")
    lines.append("  ar")
    lines.append('  ar-modes="webxr scene-viewer quick-look"')
    lines.append('  shadow-intensity="1"')
    lines.append('  exposure="1"')
    lines.append('  style="width: 100%; height: 520px; background-color: #f4f5f7;">')
    lines.append("</model-viewer>")
    return "\n".join(lines)


templates.env.globals["format_price"] = format_price
templates.env.globals["format_dims"] = format_dims


# ---------------------------------------------------------------------------
# Витрина каталога
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    search: str = "",
    category: str = "",
    min_price: str = "",
    max_price: str = "",
    platform_readiness: str = "",
):
    """Главная витрина с фильтрами: поиск, категория, цена, готовность к площадке."""
    min_value = _parse_float(min_price)
    max_value = _parse_float(max_price)

    products = db.get_catalog(
        search_query=search or None,
        category=category or None,
        min_price=min_value,
        max_price=max_value,
        platform_readiness=platform_readiness or None,
    )
    categories = db.get_categories()

    return templates.TemplateResponse(
        request,
        "catalog.html",
        {
            "products": products,
            "categories": categories,
            "platforms": PLATFORM_CHOICES,
            "filters": {
                "search": search,
                "category": category,
                "min_price": min_price,
                "max_price": max_price,
                "platform_readiness": platform_readiness,
            },
        },
    )


# ---------------------------------------------------------------------------
# Страница товара
# ---------------------------------------------------------------------------
@app.get("/products/{product_id}", response_class=HTMLResponse)
def product_detail(request: Request, product_id: int, msg: str = ""):
    """Карточка товара: SKU-варианты, версии моделей, протоколы, модерация."""
    product = db.get_product_details(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")

    return templates.TemplateResponse(
        request,
        "product_detail.html",
        {
            "product": product,
            "platforms": PLATFORM_CHOICES,
            "message": msg,
        },
    )


# ---------------------------------------------------------------------------
# 3D-просмотр версии модели (Операция 5 — код встраивания)
# ---------------------------------------------------------------------------
@app.get("/models/{model_id}/viewer", response_class=HTMLResponse)
def model_viewer(request: Request, model_id: int):
    """Интерактивный просмотр версии модели в ``<model-viewer>`` + код встраивания."""
    model = db.get_model_version(model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Версия модели не найдена")

    files = model["files"]
    glb = _find_file(files, "GLB")
    usdz = _find_file(files, "USDZ")
    embed_code = build_embed_code(model)

    context = {
        "model": model,
        "glb": glb,
        "usdz": usdz,
        "embed_code": embed_code,
        "primary_src": web_path(model["id"], (glb or usdz)["file_name"]) if (glb or usdz) else None,
        "ios_src": web_path(model["id"], usdz["file_name"]) if usdz else None,
        "alt_text": f"{model['product']['name']} — {model['variant']['sku']}",
    }
    return templates.TemplateResponse(request, "viewer.html", context)


# ---------------------------------------------------------------------------
# Загрузка новой версии модели
# ---------------------------------------------------------------------------
@app.post("/variants/{variant_id}/upload")
async def upload_variant(
    variant_id: int,
    files: list[UploadFile] = File(...),
    created_by: str = Form("web-app"),
):
    """Загрузка ``.glb`` / ``.usdz`` и создание версии N+1 (``DRAFT``).

    Файлы сохраняются в ``storage/models/model_<id>/``; реальный размер и
    ``sha256`` вычисляются при записи в ``model_files``.
    """
    if not files:
        raise HTTPException(status_code=400, detail="Не передан ни один файл")

    # Валидация форматов выполняется до обращения к БД.
    parsed: list = []
    seen_formats: set = set()
    for upload in files:
        original = Path(upload.filename or "").name
        ext = Path(original).suffix.lower()
        fmt = ALLOWED_EXTENSIONS.get(ext)
        if fmt is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Недопустимый формат файла '{upload.filename}'. "
                    "Разрешены только .glb и .usdz"
                ),
            )
        if fmt in seen_formats:
            raise HTTPException(status_code=400, detail=f"Формат {fmt} передан более одного раза")
        seen_formats.add(fmt)
        content = await upload.read()
        parsed.append({"file_name": original or f"model.{ext.lstrip('.')}", "format": fmt, "content": content})

    variant = db.get_variant(variant_id)
    if variant is None:
        raise HTTPException(status_code=404, detail="Вариант товара не найден")

    version = db.next_version_for_variant(variant_id)
    model_id = db.save_new_model_version(
        variant_id=variant_id,
        version=version,
        files_data=parsed,
        created_by=created_by,
    )

    # Сохранение физических файлов на диск (каталог версии модели).
    target_dir = STORAGE_MODELS_DIR / f"model_{model_id}"
    target_dir.mkdir(parents=True, exist_ok=True)
    for entry in parsed:
        with open(target_dir / entry["file_name"], "wb") as handle:
            handle.write(entry["content"])

    message = f"Загружена версия {version} модели (id={model_id})."
    return RedirectResponse(
        url=f"/products/{variant['product_id']}?msg={quote(message)}",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# Запуск проверки модели по площадке (Алгоритм 2, через Java-валидатор)
# ---------------------------------------------------------------------------
@app.post("/models/{model_id}/validate")
def validate_model(model_id: int, profile_code: str = Form(...)):
    """Запускает проверку модели и сохраняет протокол в БД."""
    model = db.get_model_version(model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Версия модели не найдена")

    profile = db.get_active_profile_revision(profile_code)
    if profile is None:
        raise HTTPException(
            status_code=400,
            detail=f"Для площадки '{profile_code}' нет действующей редакции требований",
        )

    files_list = [
        {
            "id": item["id"],
            "file_name": item["file_name"],
            "format": item["format"],
            "path": str(resolve_model_file_path(model_id, item["file_name"])),
            "sha256": item.get("sha256"),
        }
        for item in model["files"]
    ]
    model_dict = {
        "id": model["id"],
        "variant_id": model["variant_id"],
        "sku": model["variant"]["sku"],
        "version": model["version"],
        "current": model["is_current"],
        "lifecycle_status": model["overall_status"],
    }
    profile_dict = {
        "code": profile["code"],
        "name": profile["name"],
        "active": profile["active"],
        "revision": {
            "id": profile["revision_id"],
            "revision_no": profile["revision_no"],
            "max_file_size_bytes": profile["max_file_size_bytes"],
            "strict_glb_version": profile["strict_glb_version"],
            "required_formats": profile["required_formats"],
            "valid_from": profile["valid_from"],
            "valid_to": profile["valid_to"],
        },
    }

    result = validator_client.default_client.validate_model(model_dict, files_list, profile_dict)

    check_results = []
    for item in result.get("results", []) or []:
        check_results.append(
            {
                "rule_code": item.get("ruleCode"),
                "outcome": item.get("outcome"),
                "reason": item.get("details"),
                "model_file_id": item.get("fileId"),
            }
        )

    report_id = db.save_validation_report(
        model_id=model_id,
        revision_id=profile["revision_id"],
        status=result.get("status", "ERROR"),
        check_results=check_results,
    )

    verdict = result.get("status", "ERROR")
    message = f"Протокол №{report_id}: {verdict} ({profile['name']})."
    return RedirectResponse(
        url=f"/products/{model['product']['id']}?msg={quote(message)}",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# Ручное утверждение соответствия товару (шаг 5б BPMN)
# ---------------------------------------------------------------------------
@app.post("/models/{model_id}/approve")
def approve_model(model_id: int):
    """Переводит модель в ``VALIDATED`` только при статусе проверки ``PASSED``."""
    model = db.get_model_version(model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Версия модели не найдена")

    report = model.get("last_report")
    if not report or report["validation_status"] != "PASSED":
        raise HTTPException(
            status_code=403,
            detail=(
                "Ручное утверждение доступно только для модели со статусом "
                "проверки PASSED"
            ),
        )

    db.update_model_status(model_id, "VALIDATED")
    message = f"Модель id={model_id} утверждена вручную (VALIDATED)."
    return RedirectResponse(
        url=f"/products/{model['product']['id']}?msg={quote(message)}",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# Отправка на площадку
# ---------------------------------------------------------------------------
@app.post("/models/{model_id}/submit")
def submit_model(
    model_id: int,
    profile_code: str = Form(...),
    result: str = Form(...),
    rejection_reason: str = Form(""),
):
    """Фиксирует отправку на площадку: ``ACCEPTED`` -> ``PUBLISHED``, иначе ``REJECTED``."""
    model = db.get_model_version(model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Версия модели не найдена")

    result = result.strip().upper()
    if result not in ("ACCEPTED", "REJECTED"):
        raise HTTPException(status_code=400, detail="Результат должен быть ACCEPTED или REJECTED")
    if result == "REJECTED" and not rejection_reason.strip():
        raise HTTPException(status_code=400, detail="Для отказа укажите причину")

    try:
        new_status = db.record_submission(model_id, profile_code, result, rejection_reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    message = f"Отправка на '{profile_code}' зафиксирована: {result}. Статус модели: {new_status}."
    return RedirectResponse(
        url=f"/products/{model['product']['id']}?msg={quote(message)}",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# Скачивание проверенного файла модели
# ---------------------------------------------------------------------------
_MEDIA_TYPES = {
    "GLB": "model/gltf-binary",
    "USDZ": "model/vnd.usdz+zip",
}


@app.get("/models/{model_id}/download/{fmt}")
def download_model_file(model_id: int, fmt: str):
    """Отдаёт файл модели указанного формата (``glb`` / ``usdz``)."""
    fmt = fmt.upper()
    if fmt not in _MEDIA_TYPES:
        raise HTTPException(status_code=400, detail="Поддерживаются форматы GLB и USDZ")

    model = db.get_model_version(model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Версия модели не найдена")

    file_row = _find_file(model["files"], fmt)
    if file_row is None:
        raise HTTPException(status_code=404, detail=f"У модели нет файла формата {fmt}")

    path = resolve_model_file_path(model_id, file_row["file_name"])
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail=(
                "Файл модели отсутствует на диске. "
                "Запустите web_app/generate_sample_models.py или загрузите файлы заново."
            ),
        )

    return FileResponse(
        path=str(path),
        media_type=_MEDIA_TYPES[fmt],
        filename=file_row["file_name"],
    )





