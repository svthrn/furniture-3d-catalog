#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сквозное тестирование системы «3D-каталог мебели» (Часть 5).

Скрипт автономно запускает и проверяет все компоненты решения:

1. База данных — подключение к PostgreSQL 16 (порт 5433) и наличие 11 таблиц
   (запуск ``db/verify_db.py``);
2. Процедурный прототип — 19 тестов ``unittest`` из
   ``tests/test_procedural_validator.py``;
3. Веб-приложение FastAPI — 12 тестов ``pytest`` из ``web_app/test_web_app.py``;
4. Java-валидатор — ``GET /health`` на ``http://127.0.0.1:8081`` (если сервер
   запущен); иначе выводится информационное сообщение о проверке контракта.

В завершение печатается сводная таблица со статусом каждого блока и общим
числом пройденных проверок (для фиксации в отчёте по практике).

Запуск:        python scripts/run_all_tests.py
Код возврата:  0 — если ни один обязательный блок не завершился ошибкой, иначе 1.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# Корень репозитория (на уровень выше каталога scripts/).
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Корректный вывод кириллицы независимо от кодовой страницы консоли Windows.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

# Ожидаемые параметры проверок (синхронизированы с компонентами системы).
DB_PORT = int(os.environ.get("DB_PORT", "5433"))
EXPECTED_TABLE_COUNT = 11
PROCEDURAL_TESTS = 19
WEB_APP_TESTS = 12
VALIDATOR_HEALTH_URL = os.environ.get("VALIDATOR_HEALTH_URL", "http://127.0.0.1:8081/health")

STATUS_OK = "OK"
STATUS_FAIL = "FAIL"
STATUS_SKIP = "SKIP"


@dataclass
class BlockResult:
    """Результат одного тестового блока: статус и счётчик проверок."""

    name: str
    status: str = STATUS_SKIP
    passed: int = 0
    total: int = 0
    details: List[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.status == STATUS_FAIL


def run_command(command: List[str], timeout: int = 600) -> subprocess.CompletedProcess:
    """Запускает дочерний процесс из корня проекта с корректной кодировкой."""
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(
        command,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


def split_output(process: subprocess.CompletedProcess) -> List[str]:
    """Собирает stdout и stderr процесса в список непустых строк."""
    merged = (process.stdout or "") + (process.stderr or "")
    return [line.rstrip() for line in merged.splitlines() if line.strip()]


def check_database() -> BlockResult:
    """Блок 1: подключение к PostgreSQL 16 и наличие 11 таблиц."""
    result = BlockResult(
        name=f"База данных PostgreSQL 16 (порт {DB_PORT}, {EXPECTED_TABLE_COUNT} таблиц)"
    )
    script = PROJECT_ROOT / "db" / "verify_db.py"
    if not script.exists():
        result.status = STATUS_FAIL
        result.details.append(f"Не найден скрипт проверки: {script}")
        return result

    try:
        process = run_command([sys.executable, str(script)], timeout=120)
    except Exception as exc:  # noqa: BLE001 (диагностика любого сбоя запуска)
        result.status = STATUS_FAIL
        result.details.append(f"Ошибка запуска db/verify_db.py: {exc}")
        return result

    output = (process.stdout or "") + (process.stderr or "")
    result.details.extend(split_output(process))
    ok_marks = len(re.findall(r"\[OK\]", output))
    fail_marks = len(re.findall(r"\[X\]", output))

    if process.returncode == 0 and fail_marks == 0:
        result.status = STATUS_OK
        result.total = max(ok_marks, 1)
        result.passed = result.total
    else:
        result.status = STATUS_FAIL
        result.total = max(ok_marks + fail_marks, 1)
        result.passed = ok_marks
    return result


def check_procedural_tests() -> BlockResult:
    """Блок 2: 19 тестов unittest процедурного валидатора."""
    result = BlockResult(name=f"Процедурный прототип (unittest, {PROCEDURAL_TESTS} тестов)")
    command = [
        sys.executable, "-m", "unittest", "discover",
        "-s", "tests", "-p", "test_procedural_validator.py", "-v",
    ]
    try:
        process = run_command(command, timeout=300)
    except Exception as exc:  # noqa: BLE001
        result.status = STATUS_FAIL
        result.details.append(f"Ошибка запуска unittest: {exc}")
        return result

    output = (process.stdout or "") + (process.stderr or "")
    result.details.extend(split_output(process))

    ran = re.search(r"Ran (\d+) tests?", output)
    result.total = int(ran.group(1)) if ran else PROCEDURAL_TESTS
    if process.returncode == 0:
        result.status = STATUS_OK
        result.passed = result.total
    else:
        result.status = STATUS_FAIL
        broken = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", output))
        result.passed = max(result.total - broken, 0)
    return result


def check_web_app_tests() -> BlockResult:
    """Блок 3: 12 тестов pytest веб-приложения FastAPI."""
    result = BlockResult(name=f"Веб-приложение FastAPI (pytest, {WEB_APP_TESTS} тестов)")
    command = [
        sys.executable, "-m", "pytest", "web_app/test_web_app.py",
        "-v", "-p", "no:cacheprovider",
    ]
    try:
        process = run_command(command, timeout=600)
    except Exception as exc:  # noqa: BLE001
        result.status = STATUS_FAIL
        result.details.append(f"Ошибка запуска pytest: {exc}")
        return result

    output = (process.stdout or "") + (process.stderr or "")
    result.details.extend(split_output(process))

    def metric(label: str) -> int:
        found = re.search(r"(\d+) " + label, output)
        return int(found.group(1)) if found else 0

    passed = metric("passed")
    broken = metric("failed") + metric("error")
    result.passed = passed
    result.total = max(passed + broken + metric("skipped"), WEB_APP_TESTS)
    if process.returncode == 0 and broken == 0:
        result.status = STATUS_OK
    else:
        result.status = STATUS_FAIL
    return result


def check_java_validator() -> BlockResult:
    """Блок 4: доступность Java-валидатора (GET /health на 127.0.0.1:8081)."""
    result = BlockResult(name="Java-валидатор (GET /health)")

    status_code: Optional[int] = None
    body = ""
    try:
        import httpx

        response = httpx.get(VALIDATOR_HEALTH_URL, timeout=3.0)
        status_code = response.status_code
        body = response.text
    except ImportError:
        from urllib.request import urlopen

        try:
            with urlopen(VALIDATOR_HEALTH_URL, timeout=3) as response:  # noqa: S310
                status_code = int(response.status)
                body = response.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            return _java_validator_offline(result, exc)
    except Exception as exc:  # noqa: BLE001  (ConnectError, TimeoutException, ...)
        return _java_validator_offline(result, exc)

    result.total = 1
    if status_code == 200:
        result.status = STATUS_OK
        result.passed = 1
        result.details.append(f"HTTP {status_code}: {body.strip()}")
    else:
        result.status = STATUS_FAIL
        result.details.append(f"Неожиданный ответ валидатора: HTTP {status_code}: {body.strip()}")
    return result


def _java_validator_offline(result: BlockResult, exc: Exception) -> BlockResult:
    """Информационное сообщение о проверке контракта, если сервер не запущен."""
    result.status = STATUS_SKIP
    result.total = 0
    result.passed = 0
    result.details.append(f"Java-валидатор не запущен ({type(exc).__name__}); пропуск живой проверки.")
    result.details.append('Контракт (статически): GET /health -> 200 {"status":"ok", ...};')
    result.details.append("POST /api/validate принимает ValidationRequestDto и возвращает ValidationResponseDto.")
    result.details.append("Запуск сервера: java -jar target/java-validator-1.0.0.jar")
    return result


def render_summary_table(results: List[BlockResult]) -> str:
    """Формирует текстовую таблицу со статусом каждого блока проверок."""
    headers = ("№", "Блок проверки", "Статус", "Проверки")
    rows = []
    for index, item in enumerate(results, start=1):
        checks = f"{item.passed}/{item.total}" if item.total else "—"
        rows.append((str(index), item.name, item.status, checks))

    widths = [len(header) for header in headers]
    for row in rows:
        for column, cell in enumerate(row):
            widths[column] = max(widths[column], len(cell))

    def border() -> str:
        return "+" + "+".join("-" * (width + 2) for width in widths) + "+"

    def format_row(cells) -> str:
        return "| " + " | ".join(cells[i].ljust(widths[i]) for i in range(len(cells))) + " |"

    lines = [border(), format_row(headers), border()]
    for row in rows:
        lines.append(format_row(row))
    lines.append(border())
    return "\n".join(lines)


def main() -> int:
    print("=" * 74)
    print(" Сквозное тестирование: 3D-каталог мебели (Часть 5)")
    print(f" Каталог проекта: {PROJECT_ROOT}")
    print("=" * 74)

    checks = [
        ("1/4 База данных PostgreSQL", check_database),
        ("2/4 Процедурный прототип (unittest)", check_procedural_tests),
        ("3/4 Веб-приложение FastAPI (pytest)", check_web_app_tests),
        ("4/4 Java-валидатор (HTTP /health)", check_java_validator),
    ]

    results: List[BlockResult] = []
    for title, func in checks:
        print(f"\n>>> {title}")
        block = func()
        results.append(block)
        for detail in block.details:
            print("    " + detail)

    total_passed = sum(item.passed for item in results)
    total_checks = sum(item.total for item in results)
    failed_blocks = [item for item in results if item.failed]
    skipped_blocks = [item for item in results if item.status == STATUS_SKIP]

    print("\n" + "=" * 74)
    print(" ИТОГОВАЯ ТАБЛИЦА ПРОВЕРОК")
    print("=" * 74)
    print(render_summary_table(results))
    print(f"\n Всего пройдено проверок: {total_passed} из {total_checks}.")
    for item in skipped_blocks:
        print(f" [SKIP] {item.name} — пропущен (сервис не запущен).")

    if failed_blocks:
        print(" [FAIL] Блоки с ошибками: " + "; ".join(item.name for item in failed_blocks))
        return 1
    print(" [OK] Все обязательные проверки пройдены успешно.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
