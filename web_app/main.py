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

import hashlib
import logging
import mimetypes
import shutil
from tempfile import TemporaryDirectory
import os
import sys
from html import escape
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlencode

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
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
STORAGE_MODELS_DIR = Path(os.environ.get("STORAGE_MODELS_DIR", PROJECT_ROOT / "storage" / "models"))
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"

STORAGE_MODELS_DIR.mkdir(parents=True, exist_ok=True)
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("model/vnd.usdz+zip", ".usdz")

# ---------------------------------------------------------------------------
# Приложение
# ---------------------------------------------------------------------------
app = FastAPI(title="3D-каталог мебели", description="Каталог мебели с 3D/AR-просмотром")
app.mount(
    "/static/vendor",
    CORSMiddleware(StaticFiles(directory=str(STATIC_DIR / "vendor")),
                   allow_origins=["*"], allow_methods=["GET", "HEAD"]),
    name="vendor",
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount(
    "/storage/models",
    CORSMiddleware(
        StaticFiles(directory=str(STORAGE_MODELS_DIR)),
        allow_origins=["*"],
        allow_methods=["GET", "HEAD"],
    ),
    name="models",
)

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Площадки для форм (модерация, валидация). Дублируют справочник из БД для шаблонов.
PLATFORM_CHOICES = [
    {"code": "wildberries", "name": "Wildberries"},
    {"code": "yandex_market", "name": "Яндекс Маркет"},
    {"code": "own_web_store", "name": "Собственный интернет-магазин"},
]

MODEL_VIEWER_SCRIPT = "/static/vendor/model-viewer/model-viewer.min.js"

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


def build_embed_code(model: dict, base_url: str = "") -> str:
    """Операция 5: генерация готового HTML-кода тега ``<model-viewer>``.

    Используются реальные веб-пути к файлам версии модели; ``ios-src`` (USDZ)
    добавляется только при наличии соответствующего файла.
    """
    files = model.get("files") or []
    glb = _find_file(files, "GLB")
    usdz = _find_file(files, "USDZ")
    if not glb:
        return "<!-- Для встраивания в браузер требуется GLB -->"

    src = escape(base_url + web_path(model["id"], glb["file_name"]), quote=True)
    alt = escape(f"{model['product']['name']} ({model['variant']['sku']})", quote=True)

    lines = []
    if base_url:
        lines.append('<script type="module" src="' + escape(base_url + MODEL_VIEWER_SCRIPT, quote=True) + '"></script>')
    lines.extend(["<model-viewer", f'  src="{src}"'])
    if usdz:
        ios_src = escape(base_url + web_path(model["id"], usdz["file_name"]), quote=True)
        lines.append(f'  ios-src="{ios_src}"')
    lines.append(f'  alt="{alt}"')
    lines.append("  camera-controls")
    lines.append("  auto-rotate")
    lines.append("  ar")
    lines.append('  ar-scale="fixed"')
    lines.append('  ar-modes="webxr scene-viewer quick-look"')
    lines.append('  shadow-intensity="1"')
    lines.append('  exposure="1"')
    lines.append('  style="width: 100%; height: 520px; background-color: #f4f5f7;">')
    lines.append("</model-viewer>")
    return "\n".join(lines)


def color_name(variant: dict) -> str:
    colors = {"GREY": "Серый", "BEIGE": "Бежевый", "BLUE": "Синий", "OAK": "Дуб"}
    return colors.get(variant["sku"].rsplit("-", 1)[-1], variant["sku"])


_STATUS_NAMES = {
    "DRAFT": "Черновик", "VALIDATED": "Утверждена", "PUBLISHED": "Опубликована",
    "REJECTED": "Отклонена", "PASSED": "Проверка пройдена",
    "FAILED": "Проверка не пройдена", "ERROR": "Ошибка проверки", "ACCEPTED": "Принято",
}


def status_name(status: str) -> str:
    return _STATUS_NAMES.get(status, status)


def management_url(product_id: int, variant_id: int, model_id: int, message: str) -> str:
    query = urlencode({"variant": variant_id, "manage": "true", "model": model_id, "msg": message})
    return f"/products/{product_id}?{query}#models"


def ar_qr(request: Request, model_id: int) -> str:
    """QR для телефона, если у каталога есть доступный с него адрес."""
    base = os.getenv("AR_BASE_URL") or str(request.base_url)
    if not os.getenv("AR_BASE_URL") and request.url.hostname in ("127.0.0.1", "localhost", "::1"):
        return ""
    import segno
    url = f"{base.rstrip('/')}/models/{model_id}/viewer"
    if getattr(request.state, "preview_key", None):
        url += "?" + urlencode({"demo": request.state.preview_key})
    return segno.make_qr(url).png_data_uri(scale=6)


templates.env.globals.update(color_name=color_name, status_name=status_name,
                             web_path=web_path, ar_qr=ar_qr)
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
def product_detail(
    request: Request, product_id: int, msg: str = "",
    variant: Optional[int] = None, manage: bool = False, model: Optional[int] = None,
):
    """Карточка товара: SKU-варианты, версии моделей, протоколы, модерация."""
    product = db.get_product_details(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")

    selected = next(
        (item for item in product["variants"] if item["id"] == variant),
        next(iter(product["variants"]), None),
    )
    return templates.TemplateResponse(
        request,
        "product_detail.html",
        {
            "product": product,
            "selected": selected,
            "managing": manage,
            "focus_model": model,
            "platforms": PLATFORM_CHOICES,
            "message": msg,
        },
    )


# ---------------------------------------------------------------------------
# 3D-просмотр версии модели (Операция 5 — код встраивания)
# ---------------------------------------------------------------------------
@app.get("/models/{model_id}/viewer", response_class=HTMLResponse)
def model_viewer(request: Request, model_id: int, manage: bool = False):
    """Интерактивный просмотр версии модели в ``<model-viewer>`` + код встраивания."""
    model = db.get_model_version(model_id)
    if model is None or (model["overall_status"] == "DRAFT" and not manage):
        raise HTTPException(status_code=404, detail="Версия модели не найдена")

    files = model["files"]
    glb = _find_file(files, "GLB")
    usdz = _find_file(files, "USDZ")
    embed_code = build_embed_code(model, str(request.base_url).rstrip("/"))

    context = {
        "model": model,
        "viewer_script": MODEL_VIEWER_SCRIPT,
        "glb": glb,
        "usdz": usdz,
        "embed_code": embed_code,
        "primary_src": web_path(model["id"], glb["file_name"]) if glb else None,
        "ios_src": web_path(model["id"], usdz["file_name"]) if usdz else None,
        "alt_text": f"{model['product']['name']} — {model['variant']['sku']}",
    }
    return templates.TemplateResponse(request, "viewer.html", context)


# ---------------------------------------------------------------------------
# Загрузка новой версии модели
# ---------------------------------------------------------------------------
def store_draft(variant_id: int, files: list) -> tuple[int, int]:
    """Записывает комплект до фиксации транзакции, очищает его при откате."""
    published_dir = None
    try:
        with TemporaryDirectory(dir=STORAGE_MODELS_DIR, prefix=".upload-") as tmp:
            stage = Path(tmp)
            for entry in files:
                content = entry["content"]
                if (stage / entry["file_name"]).write_bytes(content) != len(content):
                    raise OSError("Неполная запись файла")
                entry["size"] = len(content)
                entry["sha256"] = hashlib.sha256(content).hexdigest()
            with db.connection() as conn, conn.cursor() as cur:
                model_id, version = db.insert_draft(cur, variant_id, files, STORAGE_MODELS_DIR)
                target = STORAGE_MODELS_DIR / f"model_{model_id}"
                stage.rename(target)
                published_dir = target
            published_dir = None  # COMMIT выполнен
            return model_id, version
    except Exception:
        if published_dir is not None:
            shutil.rmtree(published_dir)
        raise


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

    try:
        model_id, version = store_draft(variant_id, parsed)
    except OSError as exc:
        logging.getLogger(__name__).exception("Ошибка сохранения файлов SKU %s", variant_id)
        raise HTTPException(
            status_code=500,
            detail="Не удалось сохранить комплект файлов. Витрина не изменена. Повторите загрузку.",
        ) from exc

    message = (f"Загружен черновик версии {version} (id={model_id}). "
               "На витрине он появится после проверки и утверждения.")
    return RedirectResponse(
        url=management_url(variant["product_id"], variant_id, model_id, message),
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
    message = f"Протокол №{report_id}: {status_name(verdict)} ({profile['name']})."
    return RedirectResponse(
        url=management_url(model["product"]["id"], model["variant_id"], model_id, message),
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

    if not db.approve_version(model_id, model["variant_id"]):
        raise HTTPException(status_code=403, detail="Для утверждения нужна проверка PASSED.")
    message = (f"Менеджер подтвердил соответствие модели № {model_id} товару. "
               "Версия показана на витрине. Ответ маркетплейса учитывается отдельно.")
    return RedirectResponse(
        url=management_url(model["product"]["id"], model["variant_id"], model_id, message),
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
        db.record_submission(model_id, profile_code, result, rejection_reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    decision = "Принято" if result == "ACCEPTED" else "Отклонено"
    message = f"Решение площадки {profile_code} сохранено: {decision}."
    return RedirectResponse(
        url=management_url(model["product"]["id"], model["variant_id"], model_id, message),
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
                "Восстановите файл из Git LFS или загрузите новую версию модели."
            ),
        )

    return FileResponse(
        path=str(path),
        media_type=_MEDIA_TYPES[fmt],
        filename=file_row["file_name"],
    )





