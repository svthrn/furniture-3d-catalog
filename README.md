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
