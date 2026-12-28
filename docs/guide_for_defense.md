# Методичка: как устроен прототип и как его показывать преподавателю

Проект: ИАС цветочного онлайн-магазина, направление 1, вариант 2 (сервисно-ориентированный).
Всё, что описано ниже, развёрнуто на этой ВМ в каталоге
`/home/alya/Загрузки/Курсовая/prototype`. Команды — из этого каталога.

---

## 0. Короткая версия (что говорить в 30 секунд)

> Это работающий прототип второй части курсовой по варианту 2. Три операционных сервиса
> FastAPI — продажи, склад, исполнение — у каждого своя база PostgreSQL. Снаружи к ним
> ходят только через API-шлюз Nginx (hub-and-spoke). В операционные БД аналитика не лезет
> напрямую: отдельный ETL-контейнер на Python + pandas забирает данные через REST API
> постранично, с retry и Circuit Breaker, и складывает в звёздную схему ClickHouse.
> Поверх витрин — два дашборда Grafana: для руководителя и для склада/исполнения.
> Всё поднято в Docker Compose, проверяется демо-сценарием и 25 unit-тестами.

---

## 1. Что где лежит

| Путь | Что там |
|------|---------|
| `prototype/docker-compose.yml` | описание всех 8 контейнеров стенда |
| `prototype/db/sql/` | DDL (`*_schema.sql`) и тестовые данные (`*_seed.sql`) трёх БД |
| `prototype/db/init/01_init.sh` | создание 3 БД, 3 ролей, загрузка схем и seed |
| `prototype/services/app/sales/main.py` | сервис AC-01 «Продажи и клиенты» |
| `prototype/services/app/stock/main.py` | сервис AC-02 «Склад и закупки» |
| `prototype/services/app/fulfillment/main.py` | сервис AC-03 «Сборка и доставка» |
| `prototype/services/app/common/` | общие модули: настройки, пул БД, пагинация, токен, псевдонимизация |
| `prototype/gateway/nginx.conf` | API-шлюз (маршрутизация по префиксам) |
| `prototype/etl/` | ETL: `http.py`, `circuit_breaker.py`, `transform.py`, `pipeline.py`, `schema.py` |
| `prototype/etl/tests/` | 25 unit-тестов (Circuit Breaker, retry/пагинация, трансформации) |
| `prototype/grafana/` | provisioning datasource + два дашборда |
| `prototype/scripts/` | генератор данных, демо-сценарий, CB-проверка, выгрузка OpenAPI, генераторы схем |
| `prototype/docs/test_results.md` | результаты всех проверок с цифрами (материал для раздела 8 ПЗ) |
| `prototype/docs/dashboard_spec.md` | спецификация дашбордов: панели, метрики, фильтры, RLS |
| `prototype/docs/figures/` | 11 схем для ПЗ (ER, DFD, звёздная схема, deployment, BPMN, sequence…) |
| `prototype/docs/screenshots/` | 10 скриншотов (Grafana, Swagger, выводы команд) |
| `prototype/docs/checklist_vs_methodichka.md` | сверка с методичкой и что ещё не сделано в ПЗ |

---

## 2. Состав стенда (8 контейнеров, Docker Compose)

| Контейнер | Образ | Роль | Порт на хосте |
|-----------|-------|------|----------------|
| `flower-postgres` | postgres:16-alpine | 3 БД: `sales_db`, `stock_db`, `fulfillment_db`; роли `sales_user`, `stock_user`, `fulfillment_user` | 127.0.0.1:5432 |
| `flower-clickhouse` | clickhouse-server:24.8-alpine | БД `ias`: звёздная схема, витрины; `etl_user` (чтение/запись), `grafana_ro` (только чтение) | 127.0.0.1:8123, :9000 |
| `flower-sales` | flower-ias-sales | AC-01 Продажи и клиенты, FastAPI :8001 | через шлюз |
| `flower-stock` | flower-ias-stock | AC-02 Склад и закупки, FastAPI :8002 | через шлюз |
| `flower-fulfillment` | flower-ias-fulfillment | AC-03 Сборка и доставка, FastAPI :8003 | через шлюз |
| `flower-gateway` | nginx:1.27-alpine | API-шлюз, единая точка входа | 127.0.0.1:8080 |
| `flower-etl` | flower-ias-etl | ETL Python+pandas → ClickHouse, цикл каждые 180 с | — |
| `flower-grafana` | grafana/grafana:11.4.0 | 2 дашборда, datasource ClickHouse | 127.0.0.1:3000 |

Все наружные порты опубликованы только на `127.0.0.1` (loopback ВМ).
Сеть контейнеров — `flower-ias_default`. Данные лежат в томах `pgdata`, `chdata`, `grafanadata`.

---

## 3. Как всё работает по слоям

### 3.1 Операционный слой: три сервиса и три БД (database per service)

**Принцип:** каждый сервис владеет только своей БД и не имеет доступа к чужим.
Межсервисные ссылки — только по идентификаторам через API, сквозных FK между БД нет.

| Сервис | БД | Таблицы (4 шт.) | Зона ответственности |
|--------|----|-----------------|----------------------|
| sales (AC-01) | `sales_db` | `customers`, `products`, `orders`, `order_items` | каталог, заказы, оплата, NPS |
| stock (AC-02) | `stock_db` | `materials`, `batches`, `inventory_movements`, `reservations` | партии, движения, FIFO-резервы |
| fulfillment (AC-03) | `fulfillment_db` | `bouquet_templates`, `template_components`, `fulfillment_jobs`, `fulfillment_status_history` | шаблоны, задания сборки/доставки |

**Единый формат списков (курсорная пагинация):**
`GET ...?limit=100&cursor=...&updated_since=...&until=...` →
`{"items": [...], "next_cursor": "..."}`. Сортировка `(updated_at, id)`, строгий фильтр
`updated_at > updated_since`. По этому контракту ETL забирает изменения.

**Ключевые операции:**

| Метод | Маршрут (через шлюз) | Что делает |
|-------|----------------------|------------|
| POST | `/api/v1/sales/orders` | создать заказ; сумма считается на сервере |
| POST | `/api/v1/sales/orders/{id}/reserve` | попросить склад зарезервировать материалы (внутренний вызов, `X-Internal-Token`) |
| POST | `/api/v1/sales/webhooks/payment` | вебхук оплаты: проверка HMAC-подписи `X-Signature`, суммы и `payment_id` |
| POST | `/api/v1/sales/orders/{id}/dispatch` | повторно передать оплаченный заказ в исполнение |
| PUT | `/api/v1/stock/reservations/{order_id}` | идемпотентный FIFO-резерв (повтор → `created=false`) |
| POST | `/api/v1/stock/reservations/{order_id}/confirm` | подтвердить резерв после оплаты |
| DELETE | `/api/v1/stock/reservations/{order_id}` | освободить резерв |
| PUT | `/api/v1/fulfillment/jobs/{order_id}` | идемпотентно создать задание (201 первый раз, 200 повтор) |
| PATCH | `/api/v1/fulfillment/jobs/{order_id}/status` | сменить статус задания с записью в историю |

**Идемпотентность (частый вопрос):**
- резерв: `UNIQUE(order_id, batch_id)` в `reservations` + повторный PUT возвращает существующие
  резервы с `created=false`;
- вебхук оплаты: повтор с тем же `payment_id` → `duplicate=true`, ничего не меняет;
- задание: `UNIQUE(order_id)` в `fulfillment_jobs` → на заказ всегда одно задание;
- смена статуса заказа: переходы ограничены допустимыми состояниями, иначе 409.

**Состояния заказа:** `new → reserved → paid_pending_fulfillment → in_fulfillment → completed`,
ветки `payment_failed`, `cancelled`, `refunded`.

**Безопасность на этом слое:**
- мутирующие внутренние вызовы требуют `X-Internal-Token` (без него 401);
- вебхук оплаты проверяет HMAC-SHA256 (`PAYMENT_WEBHOOK_SECRET`);
- ПДн клиентов не отдаются: в API только `customer_key` (HMAC-SHA256 от `customer_id`
  с солью `CUSTOMER_HMAC_SECRET`), `customer_id` в ответах нет;
- у каждой БД своя роль PostgreSQL; `REVOKE ALL ON DATABASE ... FROM PUBLIC`, `GRANT CONNECT`
  только своей роли — чужая БД даёт `permission denied for database`.

### 3.2 API-шлюз (Nginx, hub-and-spoke, ADR-01)

- Один вход: `http://127.0.0.1:8080`.
- Маршруты: `/api/v1/sales/` → sales:8001, `/api/v1/stock/` → stock:8002,
  `/api/v1/fulfillment/` → fulfillment:8003.
- `GET /` шлюза — страница-навигация со ссылками на Swagger UI и Grafana; `GET /healthz` → `ok`.
- Зачем: потребители (сайт, АРМ, ETL) подключаются к одному адресу, а не к каждому сервису
  напрямую; в одном месте — маршрутизация, журналирование, будущая аутентификация.
  Альтернатива point-to-point проще для одного вызова, но число связей растёт как
  «потребители × источники» (обоснование в ПЗ, раздел 6.3 и ADR-01).

### 3.3 ETL-контур

Код: `prototype/etl/`. Образ `flower-ias-etl` (Python 3.12 + pandas + httpx + tenacity +
clickhouse-connect).

**Что делает цикл (раз в 180 с, `ETL_INTERVAL_SECONDS`):**
1. Забирает через шлюз 9 сущностей: `sales.customers/products/orders`,
   `stock.materials/batches/movements/reservations`, `fulfillment.status-history/jobs`.
2. Пишет данные в звёздную схему ClickHouse (таблицы `dim_*`, `fact_*`).
3. Обновляет служебные таблицы: `etl_state` (чекпоинты), `etl_run_log` (журнал),
   `etl_cb_events` (события Circuit Breaker).

**Инкрементальность:** для каждой сущности в `ias.etl_state` хранится чекпоинт
`(source, entity) → checkpoint DateTime64(6)` = максимальный `updated_at`, который уже загружен.
Следующий запрос: `updated_since=checkpoint`, граница `until` фиксируется на старт цикла.
Чекпоинт двигается только после успешной загрузки всех таблиц сущности.

**Retry (tenacity, `etl/http.py`):**
- тайм-аут запроса 3 с;
- временные сбои (timeout, 429, 5xx) — до 3 попыток с задержкой 0.5 → 1 → 2 с;
- для 429 учитывается заголовок `Retry-After`;
- 400/401/403/404 не повторяются (`PermanentHTTPError`).

**Circuit Breaker (свой, `etl/circuit_breaker.py`):**
- состояния `closed → open → half_open → closed`;
- 3 последовательных исчерпанных retry-цикла → `open` на 30 с (`recovery_timeout`);
- затем `half-open`: пропускается один пробный запрос; успех → `closed`, сбой → снова `open`;
- считается отдельно по каждому источнику (sales / stock / fulfillment);
- 4xx не считается сбоем связности (сервис жив);
- события пишутся в `ias.etl_cb_events`;
- недоступный источник не блокирует остальные: его сущности получают статус
  `skipped_circuit_open` / `failed`, успешные источники грузятся дальше.

**Идемпотентность загрузки:** таблицы измерений и фактов — движок
`ReplacingMergeTree(updated_at)` с бизнес-ключом в `ORDER BY`; витрины читают через `FINAL`.
Повторная загрузка не удваивает строки, а более свежая версия заменяет старую
(например, заказ поменял статус → строка факта обновилась).

**Наблюдаемость ETL:** `ias.v_etl_freshness` (последний статус, время последнего цикла,
время последней загрузки с данными, число строк, флаг `is_stale`). Показана на дашборде
«Склад, закупки и исполнение», последняя панель «Свежесть ETL».

### 3.4 ClickHouse: звёздная схема и витрины

База `ias`. **8 измерений:**
`dim_date`, `dim_channel`, `dim_product`, `dim_customer`, `dim_material`, `dim_supplier`,
`dim_batch`, `dim_order`.

**7 фактов:**
- `fact_sales` — строка = позиция заказа (гранулярность «позиция заказа»);
- `fact_inventory_movements` — одно движение партии;
- `fact_reservations` — резерв;
- `fact_purchases` — партия как объект закупки (план/факт, списания);
- `fact_fulfillment` — задание на заказ (один заказ = одна строка);
- `fact_fulfillment_status_history` — переходы статусов задания;
- `fact_nps` — один ответ NPS на заказ.

**19 представлений (`v_*`), главные:**

| Витрина | Формула / смысл |
|---------|-----------------|
| `v_sales_daily`, `v_sales_monthly`, `v_sales_by_channel`, `v_top_products` | выручка = `sum(line_amount)` по `order_status='completed'`; средний чек = выручка / число заказов |
| `v_order_statuses` | число и сумма заказов по статусам |
| `v_rfm` | RFM: recency (дней с последнего заказа), frequency (число заказов), monetary (сумма); оценки 1–5 через `ntile(5)`; сегменты: Чемпионы, Лояльные, Обычные, Перспективные, Под риском, Спящие |
| `v_nps_summary`, `v_nps_scores` | NPS = 100 × (сторонники 9–10 − критики 0–6) / число ответов |
| `v_utilization_monthly` | утилизация = списания (`write_off`) / (приход + возвраты) в единицах |
| `v_stock_balance`, `v_stock_by_material`, `v_expiring_batches` | остаток = Σ движений − активные/подтверждённые резервы; истекающие партии с `days_left` |
| `v_writeoff_reasons` | списания по причинам (`expired`, `damaged`, `quality`) |
| `v_purchase_plan_fact`, `v_purchase_monthly` | план = `planned_qty × unit_cost`, факт = `received_qty × unit_cost` |
| `v_fulfillment_sla`, `v_sla_monthly`, `v_fulfillment_funnel` | SLA 2 ч: `handover_at − paid_at ≤ 120 мин` |
| `v_etl_freshness` | свежесть ETL по сущностям |

### 3.5 Grafana: два дашборда

- Provisioning из репозитория (`grafana/provisioning/`), datasource ClickHouse
  `ClickHouse IAS` (uid `clickhouse-ias`), пользователь `grafana_ro` — только `SELECT`.
- Папка «Цветочный магазин — ИАС»:
  - **«Руководитель — продажи и клиенты»** (`/d/ias-executive`): 10 панелей — выручка,
    заказы, средний чек, NPS, динамика по месяцам (вторая ось — заказы), каналы,
    ТОП-10 товаров, NPS по месяцам, RFM-сегменты, заказы по статусам;
    фильтры: период (30/90/180/365/1095 дней), канал;
  - **«Склад, закупки и исполнение»** (`/d/ias-operations`): 13 панелей — утилизация,
    стоимость остатков, истекающие партии, SLA 2 ч, задания в работе, помесячные графики,
    план-факт закупок, статусы заданий, причины списаний, таблица истекающих партий,
    топ материалов по остатку, свежесть ETL; фильтры: период, категория.
- Все подписи данных на русском (серии, категории, статусы, причины, источники).
  Служебные надписи самой Grafana («Value / Percent», кнопки меню) — английские:
  русской локали в Grafana 11.4 нет (есть en/de/es/fr/pt/zh).
- Спецификация панелей/метрик/RLS — `docs/dashboard_spec.md`.

---

## 4. Быстрые команды управления стендом

Все команды — из `cd "/home/alya/Загрузки/Курсовая/prototype"`.

```bash
# статус
sudo docker compose ps
# запустить (если остановлено)
sudo docker compose start
# остановить (данные сохраняются)
sudo docker compose stop
# пересобрать образ приложения и перезапустить сервисы
sudo docker compose build && sudo docker compose up -d
# полностью сбросить данные и поднять заново (init БД + seed + первый ETL)
sudo docker compose down -v && sudo docker compose up -d
# логи конкретного контейнера
sudo docker logs --tail 30 flower-etl
# один цикл ETL вручную (с выводом по сущностям)
sudo docker compose exec -T etl python -m etl.main --once
# unit-тесты ETL
sudo docker compose exec -T etl python -m pytest etl/tests -q
# демо-сценарий через шлюз
python3 scripts/demo_scenario.py
```

---

## 5. Сценарий демонстрации преподавателю (10–12 минут)

Ниже — порядок шагов, команды и что при этом сказать.

### Шаг 0. Стенд поднят (30 с)

```bash
cd "/home/alya/Загрузки/Курсовая/prototype"
sudo docker compose ps
```
Ожидаемо: 8 контейнеров; postgres, clickhouse, sales, stock, fulfillment, gateway — `healthy`;
etl, grafana — `Up`. Сказать: «Восемь контейнеров: три сервиса, шлюз, PostgreSQL,
ClickHouse, ETL и Grafana; наружу открыт только loopback».

### Шаг 1. Шлюз и Swagger (1 мин)

```bash
python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz').read().decode())"
```
Открыть в браузере: `http://127.0.0.1:8080/` — страница-навигация; далее
`http://127.0.0.1:8080/api/v1/sales/docs` (и `/stock/docs`, `/fulfillment/docs`) — Swagger UI.
Сказать: «Все внешние вызовы идут через один шлюз Nginx по префиксам `/api/v1/<service>/`;
контракты описаны OpenAPI».

### Шаг 2. Показать базы PostgreSQL (2 мин)

```bash
# список таблиц во всех трёх БД
for db in sales_db stock_db fulfillment_db; do
  echo "=== $db ==="
  sudo docker exec flower-postgres psql -U postgres -d $db -c '\dt'
done
```
Ожидаемо: по 4 таблицы в каждой БД (см. таблицу в п. 3.1).

```bash
# пример данных: заказы, партии, задания
sudo docker exec flower-postgres psql -U postgres -d sales_db \
  -c "SELECT order_id, customer_id, channel, status, total_amount FROM orders ORDER BY order_id DESC LIMIT 5;"
sudo docker exec flower-postgres psql -U postgres -d stock_db \
  -c "SELECT batch_id, material_id, quality_status, planned_qty, unit_cost FROM batches ORDER BY batch_id DESC LIMIT 5;"
sudo docker exec flower-postgres psql -U postgres -d fulfillment_db \
  -c "SELECT job_id, order_id, status, courier_type FROM fulfillment_jobs ORDER BY job_id DESC LIMIT 5;"
```
Сказать: «Таблицы соответствуют ER-диаграммам из ПЗ; `updated_at` используется ETL для
инкрементальной выгрузки».

```bash
# изоляция ролей: своя БД — можно, чужая — permission denied
sudo docker exec flower-postgres psql -U sales_user -d sales_db -tAc "SELECT count(*) FROM orders;"
sudo docker exec flower-postgres psql -U sales_user -d stock_db -c "SELECT 1;"
```
Второй вызов упадёт с `permission denied for database "stock_db"` — это правильно:
«Каждый сервис имеет доступ только к своей БД (database per service)».

### Шаг 2а (опционально). ER-схема прямо из базы (30 с)

Если спросят «а ER-диаграмма точно соответствует БД?» — показать выгрузку из каталога PostgreSQL:

```bash
python3 scripts/export_er_from_db.py
ls docs/figures/er_from_db/
```
Скрипт читает `information_schema`/`pg_constraint` из контейнера `flower-postgres` и строит
`docs/figures/er_from_db/er_<db>.png`, снимок схемы `schema_snapshot.md` и Mermaid-файлы.
Сказать: «ER построена не по DDL-файлу, а по системному каталогу работающей БД: таблицы,
типы колонок, PK, FK, UNIQUE/CHECK; внешние ссылки между БД помечены отдельно».

### Шаг 3. Ключевой сценарий (1,5 мин)

```bash
python3 scripts/demo_scenario.py
```
Ожидаемо: 27 строк `[OK ]` и `ДЕМО-СЦЕНАРИЙ ПРОЙДЕН`.
Что сказать по шагам: создание заказа (сумма считается сервером) → идемпотентный резерв
(повтор `created=false`) → без токена 401 → вебхук с неверной подписью 401 → отказ оплаты
(`payment_failed`, резерв освобождён) → успешная оплата → задание создано один раз →
повтор вебхука `duplicate=true` → повторный PUT задания возвращает 200 с тем же `job_id` →
резерв по оплаченному заказу 409.

### Шаг 4. Что изменилось в БД после сценария (30 с)

```bash
sudo docker exec flower-postgres psql -U postgres -d sales_db \
  -c "SELECT order_id, status, payment_id, paid_at FROM orders ORDER BY order_id DESC LIMIT 4;"
sudo docker exec flower-postgres psql -U postgres -d stock_db \
  -c "SELECT order_id, batch_id, quantity, status FROM reservations ORDER BY reservation_id DESC LIMIT 6;"
sudo docker exec flower-postgres psql -U postgres -d fulfillment_db \
  -c "SELECT job_id, order_id, status FROM fulfillment_jobs ORDER BY job_id DESC LIMIT 4;"
```
Сказать: «Оплаченный заказ в статусе `in_fulfillment`, у него одно задание; по отказному
заказу резерв в статусе `released`».

### Шаг 5. ETL и витрины ClickHouse (2 мин)

```bash
# один цикл ETL вручную
sudo docker compose exec -T etl python -m etl.main --once
# таблицы и витрины в ClickHouse (пароль берём из .env)
cd "/home/alya/Загрузки/Курсовая/prototype"
set -a; source .env; set +a
ch() { sudo docker exec flower-clickhouse clickhouse-client --user etl_user --password "$CLICKHOUSE_ETL_PASSWORD" --database ias -q "$1"; }
ch "SHOW TABLES"
ch "SELECT name, total_rows FROM system.tables WHERE database='ias' AND engine LIKE '%MergeTree%' ORDER BY name FORMAT PrettyCompact"
ch "SELECT month, orders, revenue FROM ias.v_sales_monthly ORDER BY month DESC LIMIT 6 FORMAT PrettyCompact"
ch "SELECT * FROM ias.v_nps_summary ORDER BY month DESC LIMIT 4 FORMAT PrettyCompact"
ch "SELECT segment, count() AS customers FROM ias.v_rfm GROUP BY segment ORDER BY customers DESC FORMAT PrettyCompact"
ch "SELECT source, entity, last_status, last_data_load_at, last_data_rows FROM ias.v_etl_freshness ORDER BY source, entity FORMAT PrettyCompact"
```
Сказать: «ETL ходит только через REST API шлюза. Загрузка инкрементальная: чекпоинт в
`etl_state`, повторный цикл без изменений даёт 0 строк. Таблицы — `ReplacingMergeTree(updated_at)`,
витрины читаются через `FINAL`».

Также можно открыть `http://127.0.0.1:8123/play` (Play UI ClickHouse) и выполнить там пару
запросов `SELECT ... FROM ias.v_sales_monthly`.

### Шаг 6. Circuit Breaker вживую (1,5 мин)

Одна команда (скрипт сам управляет остановкой/возвратом `sales` и печатает результат):

```bash
sudo bash scripts/demo_circuit_breaker.sh
```
Ожидаемо: таблица по 8 циклам, где в начале цикла 1 breaker `open`, у `sales` —
`failed x3` и затем `skipped_circuit_open`, при этом `stock` и `fulfillment` всё время `ok`;
после возврата `sales` — `closed` и все `ok`. В конце — журнал `ias.etl_cb_events`
(`closed->open`, `open->half_open`, `half_open->closed`).
Сказать: «3 исчерпанных retry-цикла → `closed->open`; через 8 секунд (в проде 30) —
`open->half_open`; пробный запрос успешен → `half_open->closed`. Недоступность одного
источника не блокирует остальные».

Если показываете вручную из двух терминалов — пауза перед `docker start flower-sales`
должна быть не меньше 12 с: цикл с недоступным источником может идти до ~35 с из-за
таймаутов, и если поднять сервис раньше, успешный запрос сбросит счётчик сбоев.

### Шаг 7. Дашборды Grafana (2 мин)

- http://127.0.0.1:3000/d/ias-executive — «Руководитель — продажи и клиенты»
- http://127.0.0.1:3000/d/ias-operations — «Склад, закупки и исполнение»
- Логин `admin`, пароль — из `.env` (`GRAFANA_ADMIN_PASSWORD`).
Сказать: «Дашборды читают витрины ClickHouse под пользователем только для чтения
`grafana_ro`. Фильтры — период и канал/категория; обновление раз в минуту.
На втором дашборде последняя панель — свежесть ETL, там видно статус последнего цикла
по каждой сущности».

### Шаг 8. Тесты и OpenAPI (30 с)

```bash
sudo docker compose exec -T etl python -m pytest etl/tests -q
python3 scripts/export_openapi.py
```
Ожидаемо: `25 passed`, затем строки `sales: 7 paths`, `stock: 6 paths`, `fulfillment: 6 paths`.

---

## 6. Вероятные вопросы преподавателя и короткие ответы

**1. Почему три отдельные БД, а не одна?**
Вариант 2 — сервисно-ориентированная архитектура: у каждого сервиса своя БД и своя роль
PostgreSQL (`database per service`). Это даёт независимость изменений и изоляцию доступа:
компрометация одного сервиса не открывает чужие данные. Ссылки между БД — только по
идентификаторам через API; сквозных FK нет.

**2. Почему API-шлюз, а не прямые вызовы point-to-point?**
При point-to-point число связей растёт как «потребители × источники», а в hub-and-spoke
потребитель подключается к одному шлюзу. Шлюз — единая точка для маршрутизации,
журналирования и в будущем аутентификации (ADR-01, обоснование и матрица оценок в разделе 6.3 ПЗ).

**3. Почему ETL не ходит в БД напрямую по SQL?**
По условию варианта 2 аналитик не имеет прямого SQL-доступа — только HTTP API с контрактом.
Это защищает операционные БД от аналитической нагрузки и фиксирует ответственность за
формат данных на владельце сервиса. Прямой SQL в коде ETL отсутствует.

**4. Почему для аналитики ClickHouse, а не PostgreSQL?**
ClickHouse — колоночная OLAP-СУБД: быстрые агрегаты по большим выборкам, сжатие, движки
вроде `ReplacingMergeTree`. PostgreSQL остаётся для транзакций (OLTP). В учебном объёме
разница в скорости не критична, выбор обоснован в ADR-02.

**5. Что такое `ReplacingMergeTree` и зачем `FINAL`?**
`ReplacingMergeTree(updated_at)` хранит несколько версий строки с одним ключом и при
слиянии оставляет строку с максимальным `updated_at`. `FINAL` в запросе заставляет
применить дедупликацию на чтении. Поэтому повторная загрузка ETL идемпотентна: строки
не удваиваются, а обновления (например, смена статуса заказа) подменяют старую версию.

**6. Как обеспечивается идемпотентность?**
- резерв: `UNIQUE(order_id, batch_id)` + повторный PUT возвращает `created=false`;
- вебхук оплаты: проверка `payment_id` → `duplicate=true`;
- задание: `UNIQUE(order_id)` → на заказ одно задание, повторный PUT → 200 с тем же `job_id`;
- ETL: бизнес-ключи + `ReplacingMergeTree` + чекпоинты.

**7. Как работает Circuit Breaker?**
Своя реализация `etl/circuit_breaker.py`. По умолчанию: 3 последовательных исчерпанных
цикла retry → `open` на 30 с; затем `half-open` (один пробный запрос): успех → `closed`,
сбой → снова `open`. Считается отдельно по каждому источнику. 4xx не считается сбоем
связности (сервис ответил). События — в `ias.etl_cb_events`.

**8. Что происходит, если источник недоступен?**
Retry исчерпан → breaker открывается → сущности этого источника получают
`failed`/`skipped_circuit_open`, их чекпоинты не двигаются; витрина freshness показывает
`is_stale=1`. Остальные источники продолжают грузиться. После восстановления —
`half-open` → `closed`, догрузка с прежнего чекпоинта (данные не теряются).

**9. Как устроена инкрементальная загрузка?**
API отдаёт `updated_at` и поддерживает `updated_since`/`until`/`cursor`. ETL хранит
чекпоинт `(source, entity)` в `ias.etl_state` как `DateTime64(6)` (микросекунды — важно,
иначе граничные строки перечитывались бы), запрашивает `updated_at > checkpoint`.
`until` фиксируется на старт цикла, чтобы не «уплывать» во время выгрузки.

**10. Откуда берутся KPI?**
- выручка — `sum(line_amount)` в `fact_sales` по `completed` (line_amount = qty × price − discount);
- средний чек — выручка / число уникальных заказов;
- NPS — 100 × (доля 9–10 − доля 0–6) по `fact_nps`;
- утилизация — списания / (приход + возвраты) по `fact_inventory_movements`;
- SLA 2 ч — доля заданий с `handover_at − paid_at ≤ 120 мин` (`v_fulfillment_sla`);
- план-факт закупок — `fact_purchases` (план = `planned_qty × unit_cost`, факт = `received_qty × unit_cost`);
- RFM — `v_rfm` (recency/frequency/monetary, оценки 1–5 через `ntile(5)`).

**11. Где gap-анализ?**
В ПЗ раздел 6.2 (таблица разрывов) и в API-контрактах: без `handover_at` KPI 2 ч невычислим,
без `reason_code` и единиц — утилизация, без `channel`/`nps_score` — RFM и NPS, без
`planned_qty`/`unit_cost` — план-факт. Все эти поля включены в контракты `/api/v1`.

**12. Почему в API нет персональных данных?**
Клиент представлен `customer_key` — HMAC-SHA256 от `customer_id` с солью; `customer_id`
наружу не отдаётся. В витринах хранится только `customer_key`. Это принцип минимизации ПДн.

**13. Данные настоящие?**
Нет, это учебный прототип: детерминированный генератор `scripts/generate_seed_data.py`
(seed фиксирован) создаёт ~650 заказов за 3 года, 40 материалов, 130 партий, 12 шаблонов
и т.д. Цифры на дашбордах — расчёт по этим данным.

**14. Как обеспечена безопасность?**
- роли PostgreSQL, у каждой только своя БД (`permission denied` на чужую);
- `X-Internal-Token` на внутренних мутациях;
- HMAC-подпись вебхука оплаты;
- `grafana_ro` в ClickHouse — только `SELECT`;
- все порты опубликованы только на `127.0.0.1`.

**15. Как масштабируется?**
Сервисы stateless (кроме БД), за шлюзом можно поднять несколько экземпляров; NFR-01 —
пиковая нагрузка ≥ 100 запросов/с, NFR-05 — масштабирование ×5 (в ПЗ, раздел 4.1).
В прототипе — один экземпляр каждого сервиса на ВМ.

**16. Почему в `inventory_movements.quantity` отрицательные значения?**
Знаковое количество: приход (`receipt`/`return`) > 0, расход (`issue`/`write_off`) < 0,
`adjustment` — любой знак; это закреплено CHECK-ограничением. Остаток партии = сумма движений.

**17. Что произойдёт, если дважды отправить вебхук оплаты?**
Второй запрос с тем же `payment_id` вернёт `duplicate=true` и ничего не изменит
(проверено в демо-сценарии).

---

## 7. Если что-то пошло не так

| Симптом | Что сделать |
|---------|-------------|
| `docker: command not found` / permission denied | команды с `sudo`; проверить `sudo docker ps` |
| контейнер `unhealthy` | `sudo docker logs <container> --tail 50`; `sudo docker compose restart <service>` |
| ClickHouse не стартует / memory limit | проверить `free -m`; `sudo docker compose up -d --force-recreate clickhouse`; лимит 1 ГБ задан в `clickhouse/config.d/zz-lowmem.xml` |
| пересоздать всё с чистыми данными | `sudo docker compose down -v && sudo docker compose up -d` (seed применится заново, ETL загрузит первый цикл) |
| `scripts/demo_scenario.py` падает с 409 `insufficient_stock` | остатки могли разойтись после множества прогонов — сделать сброс данных (`down -v`) |
| Grafana не видит дашборды | `sudo docker restart flower-grafana`, подождать ~15 с (provisioning) |
| после смены `.env`/паролей | `sudo docker compose down -v && sudo docker compose up -d` (секреты применяются при init) |

---

## 8. Что ещё не сделано в самой пояснительной записке

Сверка с методичкой — `docs/checklist_vs_methodichka.md`. Кратко: нет титульного листа,
заключения, списка источников (≥ 15), приложений с кодом/SQL/OpenAPI/Archi, не заменены
пометки «дополнить» в разделе 8, не вставлены новые схемы и скриншоты, нет презентации.
