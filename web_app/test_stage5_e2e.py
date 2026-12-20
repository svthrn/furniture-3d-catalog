"""Проверки запущенной связки FastAPI → Java → PostgreSQL на тестовых данных."""

import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from web_app import main

BASE_URL = os.getenv("E2E_BASE_URL")
pytestmark = pytest.mark.skipif(not BASE_URL, reason="Задайте E2E_BASE_URL тестового сайта")
MODELS = main.PROJECT_ROOT / "storage" / "models"


@pytest.fixture
def web():
    if main.db.DB_NAME == "furniture_catalog" or main.STORAGE_MODELS_DIR.resolve() == MODELS:
        pytest.fail("Для прогона нужны отдельные DB_NAME и STORAGE_MODELS_DIR")
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        yield client


def upload(web, glb=None, usdz=None, variant_id=1):
    files = []
    if glb:
        files.append(("files", ("chair.glb", glb.read_bytes())))
    if usdz:
        files.append(("files", ("chair.usdz", usdz.read_bytes())))
    response = web.post(f"/variants/{variant_id}/upload", files=files)
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    query = parse_qs(urlsplit(location).query)
    assert query["variant"] == [str(variant_id)]
    return int(query["model"][0])


def validate(web, model_id, profile, expected_status):
    response = web.post(f"/models/{model_id}/validate", data={"profile_code": profile})
    assert response.status_code == 303, response.text
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["model"] == [str(model_id)]
    report = main.db.get_last_report(model_id)
    assert report["validation_status"] == expected_status, report
    return report


def submit(web, model_id, profile, result, reason=""):
    return web.post(
        f"/models/{model_id}/submit",
        data={"profile_code": profile, "result": result, "rejection_reason": reason},
    )


def test_upload_validate_approve_and_record_two_platforms(web):
    previous = current_id(3)
    model_id = upload(
        web,
        glb=MODELS / "model_3" / "sofa.glb",
        usdz=MODELS / "model_3" / "sofa.usdz",
        variant_id=3,
    )
    assert web.post(f"/models/{model_id}/approve").status_code == 403
    assert submit(web, model_id, "wildberries", "ACCEPTED").status_code == 400
    wb_report = validate(web, model_id, "wildberries", "PASSED")
    assert submit(web, model_id, "wildberries", "ACCEPTED").status_code == 400
    assert current_id(3) == previous
    assert f'href="/models/{previous}/viewer"' in web.get("/products/2?variant=3").text
    assert web.post(f"/models/{model_id}/approve").status_code == 303
    assert current_id(3) == model_id
    assert f'href="/models/{model_id}/viewer"' in web.get("/products/2?variant=3").text
    assert submit(web, model_id, "yandex_market", "ACCEPTED").status_code == 400
    ym_report = validate(web, model_id, "yandex_market", "PASSED")
    assert submit(web, model_id, "wildberries", "ACCEPTED").status_code == 303
    assert submit(web, model_id, "yandex_market", "REJECTED").status_code == 400
    reason = "Цвет на 3D-модели требует ручной сверки."
    assert submit(web, model_id, "yandex_market", "REJECTED", reason).status_code == 303
    model = main.db.get_model_version(model_id)
    assert model["is_current"] and model["overall_status"] == "PUBLISHED"
    assert {item["format"] for item in model["files"]} == {"GLB", "USDZ"}
    with main.db.connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT result, report_id, rejection_reason
               FROM marketplace_submissions WHERE model_id = %s ORDER BY id""",
            [model_id],
        )
        rows = cursor.fetchall()
    assert [(r["result"], r["report_id"], r["rejection_reason"]) for r in rows] == [
        ("ACCEPTED", wb_report["id"], None),
        ("REJECTED", ym_report["id"], reason),
    ]


@pytest.mark.parametrize(
    ("name", "rule"),
    [("chair_oslo_v2_broken.glb", "GLB_HEADER"), ("chair_oslo_v1.glb", "FORMATS_COMPLETE")],
)
def test_failed_validation_records_rule(web, name, rule):
    model_id = upload(web, glb=MODELS / name)
    profile = "yandex_market" if rule == "GLB_HEADER" else "wildberries"
    report = validate(web, model_id, profile, "FAILED")
    assert report["first_failure_rule"] == rule
    assert web.post(f"/models/{model_id}/approve").status_code == 403


def test_size_limit_is_applied_to_uploaded_bytes(web, tmp_path):
    limit = 25 * 1024 * 1024
    oversized = tmp_path / "oversized.usdz"
    with oversized.open("wb") as payload:
        payload.truncate(limit + 1)
    model_id = upload(web, MODELS / "chair_oslo_v1.glb", oversized)
    report = validate(web, model_id, "wildberries", "FAILED")
    assert report["first_failure_rule"] == "FILE_SIZE"
    assert any(
        check["rule_code"] == "FILE_SIZE" and check["outcome"] == "FAILED"
        for check in report["checks"]
    )


def test_embed_serves_glb_to_another_origin(web):
    response = web.get("/models/3/viewer")
    assert response.status_code == 200
    snippet = re.search(r'<textarea id="embed-code"[^>]*>(.*?)</textarea>', response.text, re.S)
    assert snippet is not None
    assert main.MODEL_VIEWER_SCRIPT in snippet[1]
    source = f"{BASE_URL.rstrip('/')}/storage/models/model_3/sofa.glb"
    assert source in snippet[1]
    glb = web.get(source, headers={"Origin": "http://127.0.0.1:58001"})
    assert glb.status_code == 200
    assert glb.headers["access-control-allow-origin"] == "*"
    assert glb.content == (MODELS / "model_3" / "sofa.glb").read_bytes()
    ios_source = f"{BASE_URL.rstrip('/')}/storage/models/model_3/sofa.usdz"
    assert ios_source in snippet[1]
    usdz = web.get(ios_source)
    assert usdz.status_code == 200
    assert usdz.headers["content-type"] == "model/vnd.usdz+zip"
    assert usdz.content == (MODELS / "model_3" / "sofa.usdz").read_bytes()

def current_id(variant_id):
    with main.db.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM models_3d WHERE variant_id = %s AND is_current", [variant_id])
        rows = cur.fetchall()
    assert len(rows) == 1
    return rows[0]["id"]


def test_broken_draft_keeps_customer_model(web):
    previous = current_id(1)
    glb = (MODELS / "model_1" / "chair.glb").read_bytes()

    def check_storefront():
        assert current_id(1) == previous
        for url in ("/", "/products/1?variant=1", "/?platform_readiness=wildberries"):
            page = web.get(url)
            assert page.status_code == 200
            assert f'href="/models/{previous}/viewer"' in page.text
            assert f'data-glb="/storage/models/model_{previous}/chair.glb"' in page.text
            assert f'data-ios="/storage/models/model_{previous}/chair.usdz#' in page.text
            assert f"/models/{draft}/" not in page.text
        viewer = web.get(f"/models/{previous}/viewer")
        path = f"/storage/models/model_{previous}/chair.glb"
        assert viewer.status_code == 200 and path in viewer.text
        assert web.get(path).content == glb

    draft = upload(web, glb=MODELS / "model_5" / "chair.glb")
    check_storefront()
    report = validate(web, draft, "yandex_market", "FAILED")
    assert report["first_failure_rule"] == "GLB_HEADER"
    assert web.post(f"/models/{draft}/approve").status_code == 403
    assert main.db.get_model_version(draft)["overall_status"] == "DRAFT"
    assert web.get(f"/models/{draft}/viewer").status_code == 404
    manager = web.get("/products/1?variant=1&manage=true")
    assert f"/models/{draft}/viewer?manage=true" in manager.text
    assert "GLB_HEADER" in manager.text and "Это ещё не отказ маркетплейса" in manager.text
    check_storefront()


@pytest.mark.parametrize("fault", ["second_write", "rename", "before_commit"])
def test_failed_upload_is_clean(web, monkeypatch, fault):
    # TestClient использует те же изолированные БД и каталог, что и сервер.
    # Исключение внедряется только в процесс теста, без отладочных маршрутов.
    from contextlib import contextmanager

    storage = main.STORAGE_MODELS_DIR

    def snapshot():
        with main.db.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM models_3d")
            versions = cur.fetchone()["n"]
            cur.execute("SELECT COUNT(*) AS n FROM model_files")
            files = cur.fetchone()["n"]
        return versions, files, current_id(1), set(storage.rglob("*"))

    before = snapshot()
    write = Path.write_bytes
    connection = main.db.connection
    injected = []

    def reject_second(path, data):
        if path.name == "denied.usdz":
            assert (path.parent / "first.glb").read_bytes() == b"glTF"
            injected.append(fault)
            raise PermissionError("simulated write failure")
        return write(path, data)

    def reject_rename(path, target):
        assert path.parent == storage and not target.exists()
        injected.append(fault)
        raise PermissionError("simulated rename failure")

    @contextmanager
    def reject_commit():
        with connection() as conn:
            yield conn
            assert any(p.name == "first.glb" for p in storage.glob("model_*/first.glb"))
            injected.append(fault)
            raise OSError("simulated failure before commit")

    with monkeypatch.context() as patch:
        if fault == "second_write":
            patch.setattr(Path, "write_bytes", reject_second)
        elif fault == "rename":
            patch.setattr(Path, "rename", reject_rename)
        else:
            # get_variant также читает БД. Подменяем только транзакцию записи.
            store = main.store_draft

            def failing_store(*args):
                patch.setattr(main.db, "connection", reject_commit)
                return store(*args)

            patch.setattr(main, "store_draft", failing_store)
        client = TestClient(main.app)
        response = client.post(
            "/variants/1/upload",
            files=[("files", ("first.glb", b"glTF")), ("files", ("denied.usdz", b"PK"))],
            follow_redirects=False,
        )
    assert injected == [fault]
    assert response.status_code == 500 and "Витрина не изменена" in response.json()["detail"]
    assert snapshot() == before
    assert f'href="/models/{before[2]}/viewer"' in web.get("/products/1?variant=1").text
    print(f"{fault}: versions={before[0]}, files={before[1]}, current={before[2]}, changes=0")
