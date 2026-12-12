"""Проверки запущенной связки FastAPI → Java → PostgreSQL на тестовых данных."""

import os
import re
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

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
    assert web.post(f"/models/{model_id}/approve").status_code == 303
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
