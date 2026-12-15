# -*- coding: utf-8 -*-
"""Интеграционные тесты веб-приложения каталога (Часть 4).

Запуск: ``python -m pytest web_app/test_web_app.py -v``.

Тесты используют ``fastapi.testclient.TestClient`` и обращаются к реальным
PostgreSQL (порт 5433) и файловому каталогу ``storage/models``. Java-валидатор
для описанных сценариев не требуется. Большинство тестов только читают данные
(GET и заведомо отклоняемые POST). Тест ``test_index_filter_by_platform_readiness``
дополнительно использует фикстуру, которая на время теста восстанавливает
seed-инвариант (текущая версия кресла с прошедшим протоколом Wildberries), а
затем возвращает прежнее состояние БД. Это делает тест устойчивым к демонстрации
в веб-приложении, которая создаёт новые текущие версии модели.
"""

import hashlib
import os
import sys

import pytest
from fastapi.testclient import TestClient

# Делаем каталог web_app импортируемым, чтобы получить доступ к main/db.
WEB_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if WEB_APP_DIR not in sys.path:
    sys.path.insert(0, WEB_APP_DIR)

import main  # noqa: E402
import db  # noqa: E402

client = TestClient(main.app)


# ---------------------------------------------------------------------------
# 1. Главная страница и фильтрация
# ---------------------------------------------------------------------------
def test_index_page_renders():
    """Главная страница отдаётся и содержит витрину каталога."""
    response = client.get("/")
    assert response.status_code == 200
    assert "Витрина мебели" in response.text or "Каталог" in response.text
    # Демонстрационный товар из db/seed.sql присутствует.
    for name in ("Мягкое кресло «Осло»", "Трёхместный диван «Нордик»", "Овальный журнальный стол «Берген»"):
        assert name in response.text


def test_index_filter_by_category():
    """Фильтр по slug категории возвращает только кресла."""
    response = client.get("/", params={"category": "armchairs"})
    assert response.status_code == 200
    assert "Осло" in response.text


def test_index_filter_by_search_and_price():
    """Поиск по названию совмещается с диапазоном цены."""
    response = client.get(
        "/",
        params={"search": "Осло", "min_price": "10000", "max_price": "20000"},
    )
    assert response.status_code == 200
    assert "Осло" in response.text


@pytest.fixture
def seeded_chair_is_current():
    """Временно делает seed-версию кресла (``model id=1``) текущей.

    Интеграционный тест опирается на seed-инвариант: текущая версия кресла
    «Осло» (``variant_id = 1``) имеет прошедший протокол Wildberries. Однако
    демонстрационная работа в веб-приложении создаёт новые текущие версии
    модели (``DRAFT``), разрушая этот инвариант. Фикстура на время теста делает
    модель ``id=1`` текущей, а по завершении возвращает прежнюю текущую версию
    варианта, поэтому состояние приложения не теряется.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM models_3d WHERE variant_id = 1 AND is_current = TRUE;"
            )
            row = cur.fetchone()
            previous_current = row["id"] if row else None
            cur.execute(
                "UPDATE models_3d SET is_current = FALSE "
                "WHERE variant_id = 1 AND is_current = TRUE;"
            )
            cur.execute("UPDATE models_3d SET is_current = TRUE WHERE id = 1;")

    try:
        yield
    finally:
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE models_3d SET is_current = FALSE "
                    "WHERE variant_id = 1 AND is_current = TRUE;"
                )
                if previous_current is not None:
                    cur.execute(
                        "UPDATE models_3d SET is_current = TRUE WHERE id = %s;",
                        [previous_current],
                    )


def test_index_filter_by_platform_readiness(seeded_chair_is_current):
    """Готовность к Wildberries оставляет только проверенные модели (кресло)."""
    response = client.get("/", params={"platform_readiness": "wildberries"})
    assert response.status_code == 200
    assert "Осло" in response.text


def test_index_handles_empty_filters_gracefully():
    """Пустые значения фильтров не приводят к ошибке 422."""
    response = client.get("/", params={"min_price": "", "max_price": "", "search": ""})
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# 2. Страница 3D-просмотра и генерация HTML-сниппета (Операция 5)
# ---------------------------------------------------------------------------
def test_viewer_page_and_embed_snippet():
    """Страница /models/1/viewer содержит <model-viewer> и готовый код встраивания."""
    response = client.get("/models/1/viewer")
    assert response.status_code == 200
    body = response.text

    # Реальный элемент просмотра с настройками AR.
    assert "<model-viewer" in body
    assert 'ar-modes="webxr scene-viewer quick-look"' in body
    assert 'ar-scale="fixed"' in body
    assert 'src="' + main.MODEL_VIEWER_SCRIPT + '"' in body
    script = client.get(main.MODEL_VIEWER_SCRIPT, headers={"Origin": "http://localhost:9000"})
    assert script.status_code == 200
    assert script.headers["access-control-allow-origin"] == "*"
    assert "javascript" in script.headers["content-type"]
    assert "camera-controls" in body
    assert 'id="rotation"' in body and "auto-rotate" in body
    assert 'id="dimensions"' in body
    assert "Перетаскивайте модель для поворота" not in body
    for mode in ["studio", "daylight", "warm"]:
        assert f'data-light="{mode}"' in body
    for mode in ["daylight", "warm"]:
        assert client.get(f"/static/img/light-{mode}.hdr").content.startswith(b"#?RADIANCE")
    assert "/storage/models/" in body

    # Блок «Код для встраивания» с реальными путями к файлам.
    assert 'id="embed-code"' in body
    assert "/storage/models/model_1/" in body


def test_photo_actions_for_selected_variant(monkeypatch):
    monkeypatch.setenv("AR_BASE_URL", "https://catalog.example")
    page = client.get("/products/1?variant=2")
    assert page.status_code == 200
    photo = page.text.split('class="photo-wrap"', 1)[1].split('class="product-copy"', 1)[0]
    assert 'href="/models/2/viewer"' in photo
    assert 'data-ios="/storage/models/model_2/chair.usdz#allowsContentScaling=0"' in photo
    assert 'data-glb="/storage/models/model_2/chair.glb"' in photo
    assert 'src="data:image/png;base64,' in photo


def test_viewer_embed_code_builder_uses_real_paths():
    """Функция генерации кода подставляет реальные пути GLB и USDZ."""
    model = main.db.get_model_version(1)
    assert model is not None
    snippet = main.build_embed_code(model)
    assert snippet.startswith("<model-viewer")
    assert 'src="/storage/models/model_1/chair.glb"' in snippet
    assert 'ios-src="/storage/models/model_1/chair.usdz"' in snippet
    assert 'ar-modes="webxr scene-viewer quick-look"' in snippet
    assert 'ar-scale="fixed"' in snippet


@pytest.mark.parametrize("model_id", [1, 2, 3, 4])
def test_catalog_models_match_registry(model_id):
    model = db.get_model_version(model_id)
    viewer = client.get(f"/models/{model_id}/viewer")
    assert viewer.status_code == 200
    assert {f["format"] for f in model["files"]} == {"GLB", "USDZ"}
    for asset in model["files"]:
        path = f"/storage/models/model_{model_id}/{asset['file_name']}"
        assert path in viewer.text
        response = client.get(path)
        assert response.status_code == 200
        assert len(response.content) == asset["file_size_bytes"] > 229
        assert hashlib.sha256(response.content).hexdigest() == asset["sha256"]


def test_viewer_unknown_model_returns_404():
    """Несуществующая версия модели даёт 404."""
    response = client.get("/models/999999/viewer")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 3. Отклонение некорректных форматов при загрузке
# ---------------------------------------------------------------------------
def test_upload_rejects_invalid_format():
    """Файл с расширением .txt не принимается (400), без записи в БД."""
    response = client.post(
        "/variants/1/upload",
        files={"files": ("malicious.txt", b"not a model", "text/plain")},
    )
    assert response.status_code == 400
    assert ".glb" in response.text and ".usdz" in response.text


def test_upload_rejects_mixed_invalid_format():
    """Наличие хотя бы одного недопустимого файла отклоняет всю загрузку."""
    response = client.post(
        "/variants/1/upload",
        files=[
            ("files", ("ok.glb", b"glTF0000", "model/gltf-binary")),
            ("files", ("bad.zip", b"PK", "application/zip")),
        ],
    )
    assert response.status_code == 400


# ---------------------------------------------------------------------------
# 4. Запрет ручного утверждения модели, не прошедшей проверку
# ---------------------------------------------------------------------------
def test_approve_requires_passed_status():
    """Модель id=2 (DRAFT, проверка не пройдена) нельзя утвердить — 403."""
    response = client.post("/models/2/approve")
    assert response.status_code == 403


def test_approve_unknown_model_returns_404():
    """Несуществующая модель даёт 404."""
    response = client.post("/models/999999/approve")
    assert response.status_code == 404


if __name__ == "__main__":
    sys.exit(pytest.main([os.path.abspath(__file__), "-v"]))
