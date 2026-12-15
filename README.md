# 3D-каталог мебели для электронной коммерции

Учебная практика. Информационная система публикации мебели в электронной
коммерции: каталог товаров с интерактивным 3D/AR-просмотром и автоматической
проверкой 3D-моделей по требованиям торговых площадок.

## Назначение

Система охватывает полный цикл работы с 3D-моделью мебельного изделия — от
загрузки файлов модели до её публикации на маркетплейсе:

* ведение каталога товаров, вариантов (SKU) и версий 3D-моделей;
* проверка 3D-моделей по правилам площадки (обязательные форматы, весовой лимит,
  корректность бинарного заголовка GLB 2.0) — Алгоритмы 1–3;
* ручное утверждение соответствия модели товару и фиксация отправок на площадку;
* интерактивный просмотр модели в браузере с поддержкой AR и генерацией готового
  HTML-кода встраивания (`<model-viewer>`).

## Архитектура решения

Решение состоит из четырёх взаимодействующих компонентов.

| Компонент | Технологии | Назначение |
|-----------|------------|------------|
| Веб-приложение каталога | FastAPI + Jinja2 + `<model-viewer>` | Витрина, карточка товара, 3D/AR-просмотр, загрузка и модерация моделей |
| База данных | PostgreSQL 16 (Docker) | Хранение каталога, версий моделей, редакций площадок и протоколов проверок (11 таблиц) |
| Java-валидатор | Java 21 + JUnit 5 | Независимый сервис проверки моделей по правилам площадок (HTTP API) |
| Процедурный прототип | Python 3 | Эталонная процедурная реализация Алгоритмов 1–3 (референс для сверки) |

Схема взаимодействия:

```text
        Браузер (покупатель / менеджер)
                    │  HTTP
                    ▼
        ┌───────────────────────────┐     POST /api/validate     ┌────────────────────────────┐
        │  Веб-приложение каталога  │ ─────────────────────────► │  Java 21 Validator         │
        │  FastAPI + Jinja2 +       │ ◄───────────────────────── │  HTTP :8081 (Алгоритмы 1–3) │
        │  <model-viewer>           │     ValidationResponseDto  └────────────────────────────┘
        └───────────────┬───────────┘
                        │  SQL (psycopg2)
                        ▼
        ┌───────────────────────────┐
        │  PostgreSQL 16 (Docker)   │  каталог · версии моделей · редакции площадок ·
        │  порт 5433                │  протоколы проверок и отправок (11 таблиц)
        └───────────────────────────┘
```

## Системные требования

| Компонент | Версия |
|-----------|--------|
| Python | 3.11+ |
| OpenJDK | 21 |
| Apache Maven | 3.9+ |
| Docker Desktop | с Docker Compose v2 |
| Git | с поддержкой Git LFS (для 3D-моделей) |

## Структура репозитория

```text
furniture-3d-catalog/
├── db/                        # Часть 3: физическая модель данных
│   ├── schema.sql             # DDL: 11 таблиц, ограничения, индексы
│   ├── seed.sql               # демонстрационные данные
│   └── verify_db.py           # проверка подключения и состава схемы
├── src/
│   ├── analytical/            # Часть 2: процедурный прототип алгоритмов 1–3
│   │   └── procedural_validator.py
│   ├── main/java/...          # Часть 3–5: Java-валидатор (ООП-реализация)
│   └── test/java/...          # JUnit 5-тесты валидатора и фильтра
├── web_app/                   # Часть 4: веб-приложение каталога (FastAPI)
│   ├── main.py                # маршруты и 3D/AR-просмотр
│   ├── db.py                  # слой доступа к данным
│   ├── validator_client.py    # HTTP-клиент Java-валидатора
│   ├── generate_sample_models.py
│   ├── test_web_app.py        # интеграционные тесты (pytest)
│   ├── templates/  static/
│   └── requirements.txt
├── tests/
│   └── test_procedural_validator.py   # 19 тестов unittest
├── scripts/
│   └── run_all_tests.py       # Часть 5: сквозной прогон всех проверок
├── storage/models/            # 3D-модели (Git LFS: *.glb, *.usdz)
├── docker-compose.yml         # PostgreSQL 16 (порт 5433)
├── pom.xml                    # сборка Java-валидатора
└── README.md
```

## Установка и первый запуск

### Шаг 1. Клонирование и переключение на релизную ветку

```bash
git clone https://github.com/svthrn/furniture-3d-catalog.git
cd furniture-3d-catalog
git checkout feat/stage5-system
```

Рабочая ветка веб-системы — `feat/stage5-system`. Для демонстрации используйте свежую тестовую БД с актуальным seed. 3D-модели хранятся через Git LFS: если файлы не
подтянулись автоматически, выполните `git lfs install` и `git lfs pull`, чтобы
получить содержимое `storage/models/`.

### Шаг 2. Запуск СУБД PostgreSQL 16

```bash
python -m pip install -r web_app/requirements.txt
docker compose up -d
python db/verify_db.py
```

Контейнер `furniture_catalog_postgres` слушает порт `5433`. При первом старте
автоматически применяются `db/schema.sql` и `db/seed.sql`. Скрипт
`db/verify_db.py` подтверждает подключение, наличие 11 таблиц и печатает причину
отказа по протоколу №17.

### Шаг 3. Сборка и запуск Java-валидатора

```bash
mvn test                                   # JUnit 5
mvn package                                # сборка fat-jar
java -jar target/java-validator-1.0.0.jar  # запуск на 127.0.0.1:8081
```

Валидатор поднимает HTTP-сервер на `127.0.0.1:8081`:

* `GET /health` — проверка доступности;
* `POST /api/validate` — проверка модели (`ValidationRequestDto` → `ValidationResponseDto`).

В PowerShell проверьте, что `mvn -v` использует JDK 21. Если команда `java`
открывает другую версию, запустите JAR через `JAVA_HOME`, настроенный на JDK 21.

```powershell
& "$env:JAVA_HOME\bin\java.exe" -jar target/java-validator-1.0.0.jar
```

### Шаг 4. Запуск веб-приложения каталога

```bash
python -m uvicorn web_app.main:app --port 8000
```

Откройте в браузере `http://127.0.0.1:8000`. При недоступности Java-валидатора
приложение продолжает работу: протокол сохраняется со статусом `ERROR`.

## Выполнение тестов

| Вид тестов | Команда | Что проверяет |
|-----------|---------|---------------|
| JUnit 5 | `mvn test` | ООП-валидатор, фильтр каталога, HTTP-контракт |
| pytest | `python -m pytest web_app/test_web_app.py -v` | Интеграция веб-приложения с БД и шаблонами |
| unittest | `python -m unittest discover -s tests -p "test_procedural_validator.py" -v` | Процедурный прототип Алгоритмов 1–3 |
| Сводная проверка | `python scripts/run_all_tests.py` | БД, unittest, pytest и доступность Java-валидатора |
| Сквозные сценарии | `python -m pytest web_app/test_stage5_e2e.py -v` | HTTP-запросы к FastAPI, вызов Java и записи PostgreSQL |

### Изолированный сквозной прогон

Пример для PowerShell. Сначала подготовьте отдельный контейнер PostgreSQL и
копию каталога моделей. Используйте новый каталог файлов для каждого чистого прогона.

```powershell
$env:DB_HOST = '127.0.0.1'
$env:DB_PORT = '55433'
$env:DB_NAME = 'furniture_stage5_test'
$env:DB_CONTAINER_NAME = 'furniture_stage5_test_pg'
docker compose -p furniture-stage5-test up -d --wait
python db/verify_db.py

$trial = New-Item -ItemType Directory -Path ("local_storage/e2e-" + (Get-Date -Format yyyyMMdd-HHmmss))
Copy-Item -LiteralPath storage/models -Destination $trial.FullName -Recurse
$env:STORAGE_MODELS_DIR = Join-Path $trial.FullName 'models'
$env:VALIDATOR_URL = 'http://127.0.0.1:58081/api/validate'
$env:E2E_BASE_URL = 'http://127.0.0.1:58000'
$validator = Start-Process -FilePath "$env:JAVA_HOME\bin\java.exe" -ArgumentList '-jar','target/java-validator-1.0.0.jar','58081' -PassThru -WindowStyle Hidden
$web = Start-Process -FilePath (Get-Command python).Source -ArgumentList '-m','uvicorn','web_app.main:app','--port','58000' -PassThru -WindowStyle Hidden
# После запуска обоих сервисов выполните проверки.
python -m pytest web_app/test_web_app.py web_app/test_stage5_e2e.py -v
Stop-Process -Id $web.Id,$validator.Id
docker compose -p furniture-stage5-test down
```

Сценарии записывают новые версии и протоколы в тестовый том. Для повторной
инициализации с исходным seed используйте новый проект Compose либо удалите
только выделенный тестовый том после завершения работы.

Для кресла «Осло» (740 × 820 × 780 мм) подготовлены две модели с текстурами
и превью. Серый вариант находится в `storage/models/model_1`, бежевый в
`storage/models/model_2`. При первом запуске их подключает `db/seed.sql`.
Для существующей демобазы один раз выполните в PowerShell
`Get-Content -Raw db/update_oslo.sql | docker compose exec -T postgres psql -U postgres -d furniture_catalog -v ON_ERROR_STOP=1`.
Скрипт обновляет записи исходных версий и сохраняет более поздние загрузки.

Журнальный стол «Берген» (дуб, 900 × 420 × 500 мм, `TBL-BG-03-OAK`)
хранится в `storage/models/model_4`. Для новой базы достаточно `db/seed.sql`.
В существующую демобазу добавьте файлы стола из PowerShell командой
`Get-Content -Raw db/update_bergen.sql | docker compose exec -T postgres psql -U postgres -d furniture_catalog -v ON_ERROR_STOP=1`.

Синтетические GLB и USDZ можно сгенерировать командой
`python web_app/generate_sample_models.py`. Она пишет в
`local_storage/sample_models`. Демонстрационный SKU `SOFA-NR-02-BLUE` связан
с GLB, USDZ и превью одной модели. Актуальная версия в реестре означает
последнюю загруженную версию SKU. Её техническая проверка и решение площадки
отображаются отдельно.

3D-модель [Sofa](https://sketchfab.com/3d-models/sofa-03550a3529c24611a12aa158747374e0)
создана [katjagricishina](https://sketchfab.com/katjagricishina) и распространяется
по лицензии [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Из GLB экспортирован USDZ для Apple Quick Look и получено изображение для карточки.
В обоих форматах габариты дивана адаптированы к карточке (2100 × 850 × 920 мм).
Для ранее созданной демобазы выполните `db/update_sofa_scale.sql` и
`db/update_names.sql` в UTF-8. Скрипты проверяют прежние контрольные суммы
или названия перед обновлением.

Просмотрщик [@google/model-viewer 3.4.0](https://www.npmjs.com/package/@google/model-viewer/v/3.4.0)
поставляется локально в `web_app/static/vendor/model-viewer` вместе с лицензией.
На странице просмотра и в коде встраивания атрибут `ar-scale="fixed"`
запрещает менять масштаб мебели в AR. В обычном 3D можно приближать камеру.
Кнопки 3D и AR находятся поверх фотографии товара. Для QR-кодов при открытии
витрины через localhost задайте `AR_BASE_URL` — адрес каталога, доступный
телефону. На внешнем адресе по умолчанию используется адрес из запроса.
Кнопка «Размеры» выводит габариты геометрии в сантиметрах. Автоповорот
включён по умолчанию и управляется отдельно. Дневное и тёплое освещение
используют локальные карты HDR.

Скрипт `scripts/run_all_tests.py` печатает сводную таблицу со статусом каждого
блока и общим числом пройденных проверок (фрагмент реального вывода):

```text
ИТОГОВАЯ ТАБЛИЦА ПРОВЕРОК
+---+--------------------------------------------------+--------+----------+
| № | Блок проверки                                    | Статус | Проверки |
+---+--------------------------------------------------+--------+----------+
| 1 | База данных PostgreSQL 16 (порт 5433, 11 таблиц) | OK     | 2/2      |
| 2 | Процедурный прототип (unittest, 19 тестов)       | OK     | 19/19    |
| 3 | Веб-приложение FastAPI (pytest, 12 тестов)       | OK     | 12/12    |
| 4 | Java-валидатор (GET /health)                     | SKIP   | —        |
+---+--------------------------------------------------+--------+----------+
 Всего пройдено проверок: 33 из 33.
```

## Маршруты системы (URL)

| Метод | Маршрут | Назначение |
|-------|---------|-----------|
| GET | `/` | Каталог (витрина + фильтры: поиск, категория, цена, готовность к площадке) |
| GET | `/products/{id}` | Карточка товара: SKU, версии моделей, протоколы, модерация |
| GET | `/models/{id}/viewer` | 3D/AR-просмотрщик `<model-viewer>` и код встраивания (Операция 5) |
| GET | `/models/{id}/download/{glb\|usdz}` | Скачивание проверенного файла модели |
| POST | `/variants/{id}/upload` | Загрузка новой версии модели (`.glb` / `.usdz`) |
| POST | `/models/{id}/validate` | Проверка модели по площадке (через Java-валидатор) |
| POST | `/models/{id}/approve` | Ручное утверждение соответствия товару |
| POST | `/models/{id}/submit` | Отправка на площадку и фиксация результата |
| GET | `http://127.0.0.1:8081/health` | Проверка доступности Java-валидатора |
| POST | `http://127.0.0.1:8081/api/validate` | API проверки модели (Java-валидатор) |

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|-----------|--------------|-----------|
| `DB_HOST` | `localhost` | Хост PostgreSQL |
| `DB_PORT` | `5433` | Порт PostgreSQL |
| `DB_NAME` | `furniture_catalog` | Имя базы данных |
| `DB_USER` | `postgres` | Пользователь БД |
| `DB_PASSWORD` | `postgres` | Пароль БД |
| `DB_CONTAINER_NAME` | `furniture_catalog_postgres` | Имя контейнера Compose |
| `STORAGE_MODELS_DIR` | `storage/models` | Каталог чтения и загрузки файлов моделей |
| `VALIDATOR_URL` | `http://127.0.0.1:8081/api/validate` | Адрес API Java-валидатора |
| `VALIDATOR_TIMEOUT` | `60` | Таймаут запроса к валидатору, с |
| `E2E_BASE_URL` | — | Адрес запущенного тестового FastAPI для сквозных сценариев |

## Границы проекта

Согласованные ограничения (вне объёма практики):

* **Нет автогенерации 3D-моделей.** Система только принимает и проверяет готовые
  файлы `.glb` / `.usdz`; создание моделей выполняется во внешних CAD-/3D-редакторах.
* **Нет прямой выгрузки по API маркетплейсов.** Отправка на площадку фиксируется
  вручную (модерация); интеграция с реальными API Wildberries/Яндекс Маркет не
  реализуется.
* Проверки валидатора ограничены форматами GLB/USDZ, весовым лимитом и бинарным
  заголовком GLB 2.0 (без полного разбора геометрии/материалов glTF).
* Аутентификация и разграничение прав пользователей не реализуются (учебный контур).

---

Проект выполнен в рамках учебной практики. Все компоненты предназначены для
демонстрации архитектуры и сквозного процесса публикации 3D-моделей мебели.
