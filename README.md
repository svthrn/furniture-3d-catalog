# 3D-каталог мебели для электронной коммерции

Учебная практика

## Запуск процедурного валидатора
```bash
python3 src/analytical/procedural_validator.py
```

## Запуск HTTP-сервера валидатора

Сервер `ru.furniture.validator.http.ValidatorHttpServer` слушает `127.0.0.1:8081` и всегда проверяет файлы в строгом режиме (`MarketplaceValidatorService.forRealFiles()`).

Сборка и запуск fat-jar:

```bash
mvn -DskipTests package
java -jar target/java-validator-1.0.0.jar
```

Либо запустите класс `ValidatorHttpServer` (Run) прямо в IntelliJ IDEA.

Эндпоинты:
- `GET /health` — проверка доступности;
- `POST /api/validate` — проверка модели (лимит тела по умолчанию 80 МиБ, иначе `413`).

### Пример запроса (режим `platformKey`)

Содержимое файлов передаётся только как `contentBase64`; пути к файлам (`filePath`) запрещены. Файл `request.json`:

```json
{
  "platformKey": "wildberries",
  "model": {
    "id": 5,
    "sku": "CHAIR-SK-01-GREY",
    "files": [
      { "id": 10, "fileName": "chair.glb", "format": "GLB", "sizeBytes": 48, "contentBase64": "Z2xURg==" },
      { "id": 11, "fileName": "chair.usdz", "format": "USDZ", "sizeBytes": 1000 }
    ]
  }
}
```

```bash
curl -X POST http://127.0.0.1:8081/api/validate \
  -H "Content-Type: application/json" \
  --data-binary @request.json
```

Пример ответа:

```json
{
  "modelId": 5,
  "sku": "CHAIR-SK-01-GREY",
  "platformKey": "wildberries",
  "status": "PASSED",
  "firstFailureRule": null,
  "results": [ { "ruleCode": "FORMATS_COMPLETE", "fileId": null, "outcome": "PASSED" } ]
}
```

### Второй режим — явная редакция

Вместо `platformKey` передайте `profile` с полями `code`, `name`, `active` и обязательным `revision`
(`maxFileSizeBytes` > 0, непустой `requiredFormats` из известных форматов `GLB`/`USDZ`). В режиме
`platformKey` верхнеуровневый `requiredFormats` может только ужесточить проверку — форматы редакции
остаются обязательными.

## Часть 4. Веб-приложение каталога (FastAPI + Jinja2 + `<model-viewer>`)

Каталог веб-приложения: `web_app/`.

```bash
# 1. Зависимости
python -m pip install -r web_app/requirements.txt

# 2. PostgreSQL 16 (порт 5433) с данными Части 3
docker compose up -d

# 3. Тестовые 3D-модели в storage/models/
python web_app/generate_sample_models.py

# 4. Запуск приложения (без вечного процесса — только для ручной проверки)
python -m uvicorn web_app.main:app --reload --app-dir .
# либо из каталога web_app: python -m uvicorn main:app --reload

# 5. Интеграционные тесты
python -m pytest web_app/test_web_app.py -v
```

Маршруты: `GET /` (витрина и фильтры), `GET /products/{id}` (карточка товара),
`GET /models/{id}/viewer` (3D/AR-просмотр и код встраивания — Операция 5),
`POST /variants/{id}/upload`, `POST /models/{id}/validate`,
`POST /models/{id}/approve`, `POST /models/{id}/submit`,
`GET /models/{id}/download/{glb|usdz}`.

Параметры подключения к БД и адрес валидатора задаются переменными окружения:
`DB_HOST`, `DB_PORT` (5433), `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `VALIDATOR_URL`
(`http://127.0.0.1:8081/api/validate`). При недоступности Java-валидатора
приложение сохраняет протокол со статусом `ERROR` и продолжает работу.
