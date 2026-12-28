# Результаты развёртывания и проверки прототипа

Дата проверки: 2026-12-27. ВМ: Debian GNU/Linux 13 (trixie), 1 vCPU, 3,9 ГБ RAM
(swap 1,7 ГБ), Docker 26.1.5, Docker Compose 2.26.1.

## 1. Стенд

Все компоненты подняты через `docker compose up -d` из каталога `prototype/`.

| Сервис | Образ | Назначение | Порт (localhost) |
|--------|-------|------------|------------------|
| postgres | postgres:16-alpine | 3 БД: `sales_db`, `stock_db`, `fulfillment_db`; роли `sales_user`, `stock_user`, `fulfillment_user` | 5432 |
| clickhouse | clickhouse/clickhouse-server:24.8-alpine | БД `ias`: звёздная схема, витрины; пользователи `etl_user` (RW), `grafana_ro` (RO) | 8123, 9000 |
| sales | flower-ias-sales (python:3.12-slim + FastAPI) | AC-01 «Продажи и клиенты», порт 8001 | через шлюз |
| stock | flower-ias-stock | AC-02 «Склад и закупки», порт 8002 | через шлюз |
| fulfillment | flower-ias-fulfillment | AC-03 «Сборка и доставка», порт 8003 | через шлюз |
| gateway | nginx:1.27-alpine | Единая точка входа (hub-and-spoke, ADR-01) | 8080 |
| etl | flower-ias-etl | Python+pandas+tenacity+clickhouse-connect; цикл раз в 180 с | — |
| grafana | grafana/grafana:11.4.0 | 2 дашборда, datasource ClickHouse (плагин 4.26.0) | 3000 |

Статус после запуска: postgres, clickhouse, sales, stock, fulfillment, gateway — `healthy`;
etl, grafana — `running`.

Веб-доступ: шлюз `http://127.0.0.1:8080`, Grafana `http://127.0.0.1:3000` (admin / пароль из `.env`),
ClickHouse HTTP `http://127.0.0.1:8123`. Наружу опубликованы только loopback-адреса.

## 2. Исходные данные и проверка согласованности

Генератор `scripts/generate_seed_data.py` (детерминированный: seed 20261227, точка отсчёта
`NOW = 2026-12-27 08:00 UTC` — заведомо раньше момента запуска) и его встроенные проверки:

| БД | Таблица | Строк (после seed) |
|----|---------|--------------------|
| sales_db | customers | 150 |
| sales_db | products | 30 |
| sales_db | orders | 647 |
| sales_db | order_items | 1107 |
| stock_db | materials | 40 |
| stock_db | batches | 130 (60 исторических, 55 текущих, 15 ожидаемых) |
| stock_db | inventory_movements | 540 |
| stock_db | reservations | 697 |
| fulfillment_db | bouquet_templates | 12 |
| fulfillment_db | template_components | 64 |
| fulfillment_db | fulfillment_jobs | 597 |
| fulfillment_db | fulfillment_status_history | 2863 |

Проверки генератора (выполняются автоматически при запуске): уникальность ключей; сумма
`order_items` с учётом скидок равна `orders.total_amount`; остаток каждой партии = сумме её
движений и не отрицателен; сумма активных/подтверждённых резервов не превышает остаток партии;
заказы со статусом, требующим оплаты, имеют `paid_at`; даты доставки не раньше передачи курьеру;
все временные метки не позже `NOW`. После генерации дополнительно проверено: у каждого из
40 материалов есть годная принятая партия с положительным остатком; есть партии с истекающим
сроком (≤ 3 дн.) и просроченные — для содержательности витрин.

После демо-сценария (раздел 5) в БД появились дополнительные заказы (651), резервы (751),
задания (599) и записи истории (2865) — это штатный результат прохождения сценария.

## 3. Unit-тесты

Запуск в контейнере: `docker compose exec etl python -m pytest etl/tests -q`

```
25 passed in 2.05s
```

| Файл | Тестов | Что проверяется |
|------|--------|-----------------|
| `etl/tests/test_circuit_breaker.py` | 8 | Автомат closed → open (3 исчерпанных цикла) → half-open → closed/open; сброс счётчика при успехе; 4xx не считается сбоем связности; в half-open ответ 4xx трактуется как восстановление связности; таймаут — сбой связности |
| `etl/tests/test_http_retry.py` | 6 | 3 попытки с экспоненциальной задержкой 0,5/1/2 с при 503; учёт `Retry-After` для 429; 400/401/403 без повтора (`PermanentHTTPError`); открытие breaker после 3 циклов таймаутов; курсорная пагинация (`limit`, `cursor`, `updated_since`, `until`) |
| `etl/tests/test_transform.py` | 11 | Развёртка позиций заказа в `fact_sales` и расчёт `line_amount = qty × price − discount`; дедупликация по `updated_at` (побеждает более поздняя версия независимо от порядка входа); NPS только по заказам с `feedback_at`; план-факт закупок по движениям партии; маппинг партия → материал/категория; `dim_date` (сезоны, выходные); дедупликация поставщиков; 4 канала в `dim_channel`; пустые входы |

## 4. ETL

### 4.1 Первичная загрузка

Первый цикл после чистой инициализации: 9 сущностей `ok`, 0 ошибок; загружено:

- `dim_customer` 150, `dim_product` 30, `dim_order` 647, `fact_sales` 1107, `fact_nps` 201;
- `dim_material` 40, `dim_batch` 130, `dim_supplier` 6, `fact_inventory_movements` 540,
  `fact_reservations` 668 (на момент первого цикла), `fact_purchases` 130;
- `fact_fulfillment_status_history` 2863, `fact_fulfillment` 597;
- `dim_channel` 4, `dim_date` 1120 (2024-01-03 … 2027-01-26).

Создано 19 таблиц (8 измерений, 7 фактов, 4 служебные ETL) и 19 представлений (`v_*`).

### 4.2 Инкрементальная загрузка и идемпотентность

| Шаг | sales.orders | stock.reservations | fulfillment.jobs | fact_sales FINAL |
|-----|--------------|--------------------|------------------|------------------|
| после seed | — | — | — | 1107 |
| после демо-сценария (4 новых/изменённых заказа) | fetched=4 | fetched=16 | fetched=2 | 1111 |
| повторный цикл без изменений | fetched=0 | fetched=0 | fetched=0 | 1111 |

- Чекпоинт хранится в `ias.etl_state` с точностью `DateTime64(6)`, граница `until` фиксируется
  на запуск, выборка строгая `updated_at > checkpoint` — повторный цикл без изменений возвращает
  0 строк (проверено после исправления точности).
- Повторная загрузка не удваивает строки: `ReplacingMergeTree(updated_at)` + бизнес-ключи,
  чтение витрин через `FINAL`; при смене статуса заказа (new → payment_failed → in_fulfillment)
  строка факта подменяется новой версией.
- `fact_purchases` пересчитывается из `dim_batch` + `fact_inventory_movements` при обновлении
  партий и движений (раньше было 245 строк без `FINAL`, после пересчёта — 130 уникальных).

### 4.3 Живая проверка Circuit Breaker

Запуск одной командой: `sudo bash scripts/demo_circuit_breaker.sh`. Скрипт останавливает
`sales`, запускает 8 циклов ETL в одном процессе (`scripts/cb_live_check.py`,
`CB_FAILURE_THRESHOLD=3`, `CB_RECOVERY_TIMEOUT=8`, шаг 3 с), ждёт прохождения первых
двух циклов с недоступным источником, возвращает `sales`, затем печатает таблицу
и журнал `ias.etl_cb_events`.

Фактический прогон (2026-12-27 19:07–19:08):

```
цикл breaker   sales                             stock     fulfillment   ok/не ok
-------------------------------------------------------------------------------
1    open      failed x3                         ok x4     ok x2         6/3
2    open      failed x3                         ok x4     ok x2         6/3
3    open      failed, skipped_circuit_open x2   ok x4     ok x2         6/3
4    open      skipped_circuit_open x3           ok x4     ok x2         6/3
5    closed    ok x3                             ok x4     ok x2         9/0
6    closed    ok x3                             ok x4     ok x2         9/0
7    closed    ok x3                             ok x4     ok x2         9/0
8    closed    ok x3                             ok x4     ok x2         9/0
```

Журнал `ias.etl_cb_events` (последние 3 события):

```
2026-12-27 19:08:08  sales  half_open->closed  probe succeeded
2026-12-27 19:08:08  sales  open->half_open    recovery_timeout=8.0s elapsed, probe allowed
2026-12-27 19:08:00  sales  half_open->open    probe failed: TemporaryHTTPError
```

Наблюдения:
- `closed->open` происходит после 3 исчерпанных retry-циклов (в логе `etl_run_log` —
  три подряд `failed` по сущностям sales: `customers`, `products`, `orders`);
- пока `sales` недоступен, его сущности получают `failed` (пробный запрос half-open,
  пока сервис ещё не поднят) или `skipped_circuit_open` (breaker открыт);
  `stock` и `fulfillment` при этом продолжают грузиться (`ok x4`, `ok x2`);
- после возврата `sales` пробный запрос в half-open успешен → `half_open->closed`,
  все сущности `ok`;
- точные номера циклов, на которых происходят переходы, зависят от длительности
  сбойных циклов (до ~35 с из-за таймаутов retry), поэтому в таблице выше они
  приведены для конкретного прогона;
- витрина `ias.v_etl_freshness` после восстановления: все 9 сущностей
  `last_status='ok'`, `is_stale=0`.

## 5. Демо-сценарий (ключевой сценарий раздела 8 ПЗ)

Запуск: `python3 scripts/demo_scenario.py` через шлюз `http://127.0.0.1:8080`.
Все 27 проверок пройдены (`ДЕМО-СЦЕНАРИЙ ПРОЙДЕН`):

1. `GET /healthz` шлюза → 200; `GET /api/v1/sales/products` → 200.
2. `POST /api/v1/sales/orders` → 201; статус `new`; сумма рассчитана сервером (2 × 290 = 580,00 ₽);
   в ответе клиент только в виде `customer_key` (HMAC), без `customer_id` и ПДн.
3. `POST /orders/{id}/reserve` → 200, `created=true` (FIFO-резерв по годным партиям);
   повторный вызов → 200, `created=false`, число резервных строк не изменилось (идемпотентность).
4. Резерв без `X-Internal-Token` → 401.
5. Вебхук оплаты с неверной HMAC-подписью → 401.
6. Вебхук `failed` (подпись верна) → 200, заказ `payment_failed`, резерв освобождён
   (`reservation_released=true`), статус в БД подтверждён.
7. Второй заказ: создание → резерв → вебхук `succeeded` → 200, заказ `in_fulfillment`,
   `dispatched=true`.
8. Повторная доставка того же вебхука → 200, `duplicate=true` (идемпотентность по `payment_id`).
9. В `fulfillment_db` создано задание сборки (`created`); повторный `PUT /fulfillment/jobs/{order_id}`
   → 200 с тем же `job_id` (первый раз был 201), в БД ровно одно задание на заказ.
10. Резерв по уже оплаченному заказу → 409 (`invalid_state`).
11. В истории статусов задания ровно одно событие `created`.

## 6. Проверка витрин и дашбордов Grafana

- `GET /api/datasources/uid/clickhouse-ias/health` → `{"status":"OK","message":"Data source is working"}`.
- Provisioning: папка «Цветочный магазин — ИАС», 2 дашборда: `ias-executive` (10 панелей),
  `ias-operations` (13 панелей).
- **Все 23 SQL-запроса панелей выполнены через `/api/ds/query` Grafana без ошибок** (таблица,
  временные ряды, круговые и столбчатые диаграммы). Исправлены по ходу проверки:
  - модель запроса плагина 4.26: `queryType` = `table`/`timeseries` (не `sql`);
  - custom-переменные Grafana: формат `подпись : значение` (иначе в SQL уходила подпись «Все каналы»);
  - в табличных панелях даты форматируются в строки (`formatDateTime`), чтобы плагин не пытался
    сортировать их как временной ряд.
- Визуальная проверка в браузере (Grafana UI): оба дашборда отображают данные и фильтры
  (`days`, `channel`, `category`); скриншоты — `docs/screenshots/grafana_executive.png`,
  `docs/screenshots/grafana_operations.png`.
- `grafana_ro` читает `ias.*`, запись запрещена (`ACCESS_DENIED` на `INSERT`).

Ключевые значения витрин на момент проверки (вся история, completed):

| Показатель | Значение |
|------------|----------|
| Выручка | 4 640 645,50 ₽ |
| Завершённых заказов | 557 |
| Средний чек | 8 331,50 ₽ |
| NPS (201 ответ) | 49,8 |
| Утилизация (все категории) | 1,82 % |
| SLA передачи 2 ч | 93,4 % |
| План закупок декабрь 2026 / факт | 6 362 744 ₽ / 5 518 055 ₽ |
| Стоимость остатков | ≈ 4,2 млн ₽ |

## 7. Проверка API и разграничения доступа

- Курсорная пагинация `/api/v1/sales/orders`: 651 заказ, 7 страниц по 100, без пропусков и дублей;
  невалидный курсор → 400; `limit=1000` → 422 (валидация); `status=in_fulfillment` → 13;
  `updated_since` в будущем → 0 строк.
- OpenAPI: `/api/v1/sales/openapi.json` (7 путей), `/api/v1/stock/openapi.json` (6),
  `/api/v1/fulfillment/openapi.json` (6); Swagger UI `/api/v1/<service>/docs` доступен через шлюз;
  спецификации выгружены в `docs/openapi/*.json`.
- Границы БД: `sales_user` подключается к `sales_db`, но получает
  `permission denied for database "stock_db"` при попытке подключиться к чужой БД
  (аналогично для остальных ролей: `REVOKE ALL ON DATABASE ... FROM PUBLIC`, `GRANT CONNECT` только своей роли).
- Ответы API не содержат ПДн: `/api/v1/sales/customers` возвращает `customer_key` (HMAC-SHA256
  с солью из окружения), `segment`, `created_at`, `updated_at`; в `/orders` нет `customer_id`.

## 8. Ограничения и замечания для ПЗ

1. Значения KPI в дашбордах — расчёт по синтетическим данным генератора; это проектные
   ориентиры, а не результаты измерений реального бизнеса.
2. Всплеск «Утилизации» на графике (август 2026 ≈ 40 %) — следствие малого знаменателя
   (в том месяце мало партий в seed): метрика корректна, но показательна на интервалах
   с достаточным объёмом поступлений.
3. Стоимость остатков в дашборде — сумма `on_hand × unit_cost` по всем партиям, включая
   просроченные; при необходимости ввести фильтр по сроку годности.
4. RLS (построчная фильтрация) реализована на уровне ролей ClickHouse и фильтров Grafana;
   ClickHouse Row Policies по `channel`/`category` — возможное развитие, зафиксировано в
   `docs/dashboard_spec.md`.
5. Прототип использует mock-сервисы и синтетические данные; внешние интеграции (платёжный
   провайдер, SMS/push, курьерские API) эмулируются вебхуком оплаты и полями заданий.
6. Для переноса в ПЗ: результаты этого файла и скриншоты — материал для раздела 8
   «Прототип»; сам текст ПЗ и оформление не изменялись.

## 9. Быстрый повтор проверок

```bash
cd prototype
sudo docker compose ps
python3 scripts/demo_scenario.py
sudo docker compose exec -T etl python -m pytest etl/tests -q
python3 scripts/export_openapi.py
sudo docker compose exec -T etl python -m etl.main --once --json
```

## 10. Схемы и скриншоты для ПЗ

Сгенерированы по результатам развёртывания и добавлены в `docs/figures/` (11 схем)
и `docs/screenshots/` (10 скриншотов). Перечень «что куда вставлять» — в
`docs/figures/README.md`; сверка с методичкой — в `docs/checklist_vs_methodichka.md`.
