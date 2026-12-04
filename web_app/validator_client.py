# -*- coding: utf-8 -*-
"""HTTP-клиент Java-валидатора (``ValidatorHttpServer``, по умолчанию ``127.0.0.1:8081``).

Клиент формирует тело запроса ``POST /api/validate`` в строгом соответствии со
структурой ``ValidationRequestDto`` (режим ``profile`` с полной ``revision``):

* содержимое файлов передаётся только полем ``contentBase64``; пути к файлам на
  диске в теле запроса не используются;
* неизвестные поля запрещены — словарь собирается ровно из полей DTO;
* ``sizeBytes`` равен фактической длине переданных байт (строгий режим сервиса).

При недоступности Java-сервиса возвращается структурированная ошибка со статусом
``ERROR`` — исключение наружу не пробрасывается, приложение продолжает работу.
"""

from __future__ import annotations

import base64
import os
from typing import Any, Optional

import httpx

# Эндпоинт валидатора: переменная окружения VALIDATOR_URL или дефолт.
DEFAULT_VALIDATE_URL = os.environ.get("VALIDATOR_URL", "http://127.0.0.1:8081/api/validate")
DEFAULT_TIMEOUT = float(os.environ.get("VALIDATOR_TIMEOUT", "60"))


def _iso_date(value: Any) -> Optional[str]:
    """Приводит дату/строку к ISO-формату ``YYYY-MM-DD`` (или None)."""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


class ValidatorClient:
    """Тонкая обёртка над HTTP-API валидатора с устойчивостью к сбоям."""

    def __init__(self, url: str = DEFAULT_VALIDATE_URL, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.url = url
        self.timeout = timeout

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------
    def validate_model(self, model_dict: dict, files_list: list, profile_dict: dict) -> dict:
        """Отправляет модель на проверку и возвращает протокол.

        :param model_dict: ``{"id", "variant_id", "sku", "version", "current",
            "lifecycle_status"}``;
        :param files_list: список ``{"id", "file_name", "format", "path"|"content"}`` —
            физические файлы читаются с диска и кодируются в Base64;
        :param profile_dict: ``{"code", "name", "active", "revision": {...}}`` — полная
            редакция требований площадки.

        Успех: словарь протокола сервиса (ключи ``status``, ``results``, ...), в
        который добавлен булев ``ok``. Сбой: словарь ``{"ok": False, "status": "ERROR",
        "message": ..., "results": []}``.
        """
        payload = self.build_payload(model_dict, files_list, profile_dict)
        try:
            response = httpx.post(self.url, json=payload, timeout=self.timeout)
        except httpx.HTTPError as exc:  # ConnectError, TimeoutException, ...
            return self._error(f"Сервис валидатора недоступен по адресу {self.url}: {exc}")

        if response.status_code != 200:
            detail = self._extract_error(response)
            return self._error(f"Валидатор вернул HTTP {response.status_code}: {detail}")

        try:
            data = response.json()
        except ValueError:
            return self._error("Валидатор вернул некорректный JSON")

        if not isinstance(data, dict):
            return self._error("Валидатор вернул неожиданный формат ответа")

        data.setdefault("results", [])
        data["ok"] = data.get("status") != "ERROR"
        return data


    # ------------------------------------------------------------------
    # Формирование запроса
    # ------------------------------------------------------------------
    def build_payload(self, model_dict: dict, files_list: list, profile_dict: dict) -> dict:
        """Собирает строгий JSON-payload под ``ValidationRequestDto`` (режим profile)."""
        return {
            "profile": self._build_profile(profile_dict),
            "model": self._build_model(model_dict, files_list),
        }

    @staticmethod
    def _build_model(model_dict: dict, files_list: list) -> dict:
        model: dict = {"files": [ValidatorClient._build_file(f) for f in files_list]}
        if model_dict.get("id") is not None:
            model["id"] = model_dict["id"]
        if model_dict.get("variant_id") is not None:
            model["variantId"] = model_dict["variant_id"]
        if model_dict.get("sku") is not None:
            model["sku"] = model_dict["sku"]
        if model_dict.get("version") is not None:
            model["version"] = model_dict["version"]
        model["current"] = bool(model_dict.get("current", True))
        model["lifecycleStatus"] = model_dict.get("lifecycle_status") or "DRAFT"
        return model

    @staticmethod
    def _build_file(file_dict: dict) -> dict:
        content = file_dict.get("content")
        if content is None:
            path = file_dict.get("path")
            if path and os.path.exists(path):
                with open(path, "rb") as handle:
                    content = handle.read()
            else:
                content = b""
        if isinstance(content, str):
            content = content.encode("utf-8")

        dto: dict = {
            "fileName": file_dict.get("file_name") or "model_file",
            "format": str(file_dict.get("format") or "").upper(),
            "sizeBytes": len(content),
            "contentBase64": base64.b64encode(content).decode("ascii"),
        }
        if file_dict.get("id") is not None:
            dto["id"] = file_dict["id"]
        if file_dict.get("sha256"):
            dto["sha256Hash"] = file_dict["sha256"]
        return dto

    @staticmethod
    def _build_profile(profile_dict: dict) -> dict:
        revision_src = profile_dict.get("revision") or {}
        revision: dict = {
            "maxFileSizeBytes": int(revision_src.get("max_file_size_bytes") or 0),
            "requiredFormats": list(revision_src.get("required_formats") or []),
        }
        if revision_src.get("id") is not None:
            revision["id"] = revision_src["id"]
        if revision_src.get("revision_no") is not None:
            revision["revisionNo"] = revision_src["revision_no"]
        if revision_src.get("strict_glb_version") is not None:
            revision["strictGlbVersion"] = revision_src["strict_glb_version"]
        valid_from = _iso_date(revision_src.get("valid_from"))
        valid_to = _iso_date(revision_src.get("valid_to"))
        if valid_from is not None:
            revision["validFrom"] = valid_from
        if valid_to is not None:
            revision["validTo"] = valid_to

        return {
            "code": profile_dict.get("code") or "",
            "name": profile_dict.get("name") or profile_dict.get("code") or "",
            "active": bool(profile_dict.get("active", True)),
            "revision": revision,
        }

    # ------------------------------------------------------------------
    # Вспомогательное
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_error(response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return response.text[:500] if response.text else "нет тела ответа"
        if isinstance(data, dict):
            return str(data.get("error") or data.get("message") or data)
        return str(data)

    @staticmethod
    def _error(message: str) -> dict:
        return {
            "ok": False,
            "status": "ERROR",
            "message": message,
            "firstFailureRule": None,
            "results": [],
        }


# Клиент по умолчанию для использования из приложения.
default_client = ValidatorClient()

