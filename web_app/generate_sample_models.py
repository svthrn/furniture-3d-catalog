#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Генерация тестовых 3D-моделей в каталоге ``storage/models``.

Скрипт гарантирует наличие файлов (идемпотентно, при каждом запуске
перезаписывает):

* ``chair_oslo_v1.glb`` — валидный GLB 2.0 (48 байт);
* ``chair_oslo_v2_broken.glb`` — GLB с повреждённым первым чанком (длина
  чанка 4000 байт — воспроизведение Таблицы 2.12 отчёта);
* ``dummy_sample.usdz`` — заглушка USDZ (неархивированный zip, как того
  требует формат USDZ).

Дополнительно файлы дублируются в каталоги ``model_1`` и ``model_5``, чтобы
демонстрационные данные из ``db/seed.sql`` (версии 1 и 2 кресла «Осло») были
полностью функциональны: 3D-просмотр, скачивание и генерация кода встраивания.

Запуск:  python web_app/generate_sample_models.py
"""

from __future__ import annotations

import hashlib
import io
import struct
import sys
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
STORAGE_DIR = PROJECT_ROOT / "storage" / "models"

# Константы формата GLB (ISO/IEC 12113:2022).
GLB_MAGIC = b"glTF"
GLB_HEADER_SIZE = 12
GLB_CHUNK_HEADER_SIZE = 8
GLB_CHUNK_TYPE_JSON = 0x4E4F534A

# Длина первого чанка, записываемая для «сломанного» файла (Таблица 2.12).
BROKEN_CHUNK_LENGTH = 4000


def make_valid_glb() -> bytes:
    """Корректный GLB 2.0: JSON-чанк 28 байт (кратно 4), итого 48 байт."""
    json_bytes = b'{"asset":{"version":"2.0"}}'.ljust(28, b" ")
    chunk_length = len(json_bytes)
    total_length = GLB_HEADER_SIZE + GLB_CHUNK_HEADER_SIZE + chunk_length
    header = struct.pack("<4sII", GLB_MAGIC, 2, total_length)
    chunk_header = struct.pack("<II", chunk_length, GLB_CHUNK_TYPE_JSON)
    return header + chunk_header + json_bytes


def make_broken_glb() -> bytes:
    """GLB с длиной первого чанка 4000 байт (заведомо больше длины файла)."""
    valid = make_valid_glb()
    return valid[:GLB_HEADER_SIZE] + struct.pack(
        "<II", BROKEN_CHUNK_LENGTH, GLB_CHUNK_TYPE_JSON
    ) + valid[GLB_HEADER_SIZE + GLB_CHUNK_HEADER_SIZE:]


def make_dummy_usdz() -> bytes:
    """Заглушка USDZ: неархивированный (ZIP_STORED) zip-контейнер."""
    payload = (
        "#usda 1.0\n"
        "# Заглушка 3D-модели для каталога мебели (USDZ).\n"
        "def Xform \"Dummy\" {}\n"
    ).encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("dummy.usda", payload)
    return buffer.getvalue()


def write_file(path: Path, data: bytes) -> tuple[int, str]:
    """Записывает файл и возвращает (размер, sha256)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(data), hashlib.sha256(data).hexdigest()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    valid = make_valid_glb()
    broken = make_broken_glb()
    usdz = make_dummy_usdz()

    # Явно требуемые файлы в storage/models/.
    targets = [
        (STORAGE_DIR / "chair_oslo_v1.glb", valid),
        (STORAGE_DIR / "chair_oslo_v2_broken.glb", broken),
        (STORAGE_DIR / "dummy_sample.usdz", usdz),
        # Дубли для демонстрационных данных db/seed.sql.
        (STORAGE_DIR / "model_1" / "chair.glb", valid),
        (STORAGE_DIR / "model_1" / "chair.usdz", usdz),
        (STORAGE_DIR / "model_5" / "chair.glb", broken),
        (STORAGE_DIR / "model_5" / "chair.usdz", usdz),
    ]

    print("=" * 74)
    print(" Генерация тестовых 3D-моделей: 3D-каталог мебели (Часть 4)")
    print(f" Каталог: {STORAGE_DIR}")
    print("=" * 74)
    for path, data in targets:
        size, digest = write_file(path, data)
        rel = path.relative_to(PROJECT_ROOT)
        print(f"[OK] {rel}  ({size} байт, sha256={digest[:16]}…)")

    print("-" * 74)
    print("[OK] Тестовые модели готовы.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
