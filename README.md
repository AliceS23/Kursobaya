# Прототип ИАС цветочного онлайн-магазина (направление 1, вариант 2)

Работающий прототип к пояснительной записке `flower_shop_coursework.docx`:
три операционных mock-сервиса FastAPI с собственными БД PostgreSQL, API-шлюз Nginx
(hub-and-spoke), пакетный ETL на Python + pandas через REST API в звёздную схему ClickHouse,
панели Grafana поверх витрин. Всё разворачивается на одной Linux-ВМ через Docker Compose.

## Состав

| Каталог | Содержимое |
|---------|------------|
| `db/sql/` | DDL `sales_db`, `stock_db`, `fulfillment_db` (12 таблиц) и детерминированные seed-данные |
| `db/init/` | Инициализация PostgreSQL: 3 базы, 3 роли, схемы, данные, права |
| `services/app/sales` | AC-01 «Продажи и клиенты»: заказы, товары, клиенты (псевдоним), вебхук оплаты, резерв, передача задания |
| `services/app/stock` | AC-02 «Склад и закупки»: материалы, партии, движения, FIFO-резервы |
| `services/app/fulfillment` | AC-03 «Сборка и доставка»: шаблоны, задания, история статусов |
| `services/app/common` | Общие модули: настройки, пул БД, курсорная пагинация, проверка внутреннего токена, псевдонимизация |
| `gateway/nginx.conf` | Маршрутизация `/api/v1/sales/`, `/api/v1/stock/`, `/api/v1/fulfillment/` |
| `etl/` | ETL: `http.py` (retry, пагинация), `circuit_breaker.py`, `transform.py`, `schema.py`, `pipeline.py`, `main.py` |
| `etl/tests/` | Unit-тесты Circuit Breaker, retry/пагинации, трансформаций |
| `clickhouse/` | Низкопотребное конфигурирование (`config.d/zz-lowmem.xml`) и init-скрипт пользователей |
| `grafana/` | Provisioning datasource ClickHouse и 2 дашборда (`executive.json`, `operations.json`) |
| `scripts/` | Генератор данных, генератор дашбордов, демо-сценарий, выгрузка OpenAPI, живая проверка Circuit Breaker (`cb_live_check.py`) |
| `docs/` | `guide_for_defense.md` (методичка: как всё устроено и как показывать), `terminal_screenshot_commands.md` (команды для скриншотов), `dashboard_spec.md` (спецификация дашбордов), `test_results.md` (результаты развёртывания и проверок), `checklist_vs_methodichka.md` (сверка с методичкой), `figures/` (11 схем для ПЗ), `openapi/` (OpenAPI трёх сервисов), `screenshots/` (скриншоты дашбордов, Swagger UI, выводов команд) |

## Требования

- Linux с Docker Engine и Docker Compose v2 (проверено: Debian 13, Docker 26.1.5, Compose 2.26.1)
- ~2 ГБ свободной оперативной памяти под контейнеры (лимиты выставлены в `docker-compose.yml`)
- Порты на localhost: `8080` (шлюз), `3000` (Grafana), `8123`/`9000` (ClickHouse), `5432` (PostgreSQL)

## Запуск

```bash
cd prototype
cp .env.example .env          # или используйте уже сгенерированный локальный .env
# при первом запуске отредактируйте пароли в .env
sudo docker compose up -d --build
sudo docker compose ps
```

Первый запуск: PostgreSQL выполняет `db/init/01_init.sh` (схемы + seed), ClickHouse —
`clickhouse/init/01_init.sh` (база `ias`, пользователи `etl_user` и `grafana_ro`), ETL-контейнер
запускает первый цикл загрузки и далее повторяет его каждые `ETL_INTERVAL_SECONDS` секунд.

### Проверка работоспособности

```bash
# health шлюза и сервисов
curl -s http://127.0.0.1:8080/healthz
sudo docker compose ps                                        # все сервисы healthy/running

# OpenAPI через шлюз
curl -s http://127.0.0.1:8080/api/v1/sales/openapi.json | jq '.info.title'
curl -s http://127.0.0.1:8080/api/v1/stock/docs            # Swagger UI
curl -s http://127.0.0.1:8080/api/v1/fulfillment/docs

# демо-сценарий (создание заказа → резерв → оплата → задание → дедупликация)
python3 scripts/demo_scenario.py
python3 scripts/export_openapi.py

# ETL вручную (один цикл)
sudo docker compose exec etl python -m etl.main --once --json

# unit-тесты ETL
sudo docker compose exec -T etl python -m pytest etl/tests -q
```

Живая проверка Circuit Breaker одной командой (сам останавливает и возвращает `sales`):
```bash
sudo bash scripts/demo_circuit_breaker.sh
```

Результаты выполненных проверок и ключевые значения витрин — в `docs/test_results.md`.

Grafana: <http://127.0.0.1:3000>, логин `admin`, пароль — `GRAFANA_ADMIN_PASSWORD` из `.env`.
Дашборды: «Руководитель — продажи и клиенты» и «Склад, закупки и исполнение».
ClickHouse HTTP: <http://127.0.0.1:8123> (пользователь `etl_user` / `grafana_ro`).

### Остановка и сброс

```bash
sudo docker compose down            # остановить (данные томов сохраняются)
sudo docker compose down -v         # остановить и удалить тома (пересоздать БД и seed)
sudo docker compose up -d --build   # пересборка после изменений кода
```

## Контракты API (кратко)

Все списки поддерживают курсорную пагинацию: `limit`, `cursor`, `updated_since`, `until`,
ответ `{"items": [...], "next_cursor": "..."}`, сортировка `(updated_at, id)`.
Мутирующие вызовы между сервисами требуют заголовок `X-Internal-Token`.

| Метод | Маршрут (через шлюз) | Назначение |
|-------|----------------------|------------|
| GET | `/api/v1/sales/orders` | Заказы с вложенными позициями (для ETL) |
| GET | `/api/v1/sales/orders/{id}` | Заказ по id |
| GET | `/api/v1/sales/products`, `/customers` | Товары; клиенты только с псевдонимом `customer_key` |
| POST | `/api/v1/sales/orders` | Создать заказ, сумма считается сервером |
| POST | `/api/v1/sales/orders/{id}/reserve` | Запросить резерв (идемпотентно) |
| POST | `/api/v1/sales/webhooks/payment` | Вебхук оплаты: HMAC-подпись `X-Signature`, идемпотентность по `payment_id` |
| POST | `/api/v1/sales/orders/{id}/dispatch` | Повторная передача оплаченного заказа в исполнение |
| GET | `/api/v1/stock/materials`, `/batches`, `/movements`, `/reservations` | Чтения склада |
| PUT | `/api/v1/stock/reservations/{order_id}` | Идемпотентный FIFO-резерв по заказу |
| POST | `/api/v1/stock/reservations/{order_id}/confirm` | Подтвердить резерв после оплаты |
| DELETE | `/api/v1/stock/reservations/{order_id}` | Освободить резерв |
| GET | `/api/v1/fulfillment/jobs`, `/status-history`, `/templates`, `/templates/{id}` | Чтения исполнения |
| PUT | `/api/v1/fulfillment/jobs/{order_id}` | Идемпотентное создание задания (201 первый раз, 200 повтор) |
| PATCH | `/api/v1/fulfillment/jobs/{order_id}/status` | Переход статуса с записью в историю |

## ETL: отказоустойчивость и идемпотентность

- **Инкрементальная загрузка**: чекпоинт `(source, entity)` в `ias.etl_state`; граница `until`
  фиксируется на запуск; курсор `(updated_at, id)`.
- **Retry** (tenacity): timeout 3 с, 3 попытки с экспоненциальной задержкой 0.5/1/2 с;
  для 429 учитывается `Retry-After`; 400/401/403/404 не повторяются.
- **Circuit Breaker** (собственная реализация, `etl/circuit_breaker.py`): 3 последовательных
  исчерпанных цикла → `open` на 30 с → `half-open` (один пробный запрос) → `closed`/`open`.
  Состояния пишутся в `ias.etl_cb_events`; недоступный источник не блокирует остальные.
- **Идемпотентность витрин**: `ReplacingMergeTree(updated_at)` + бизнес-ключи, чтение через `FINAL`;
  повторный цикл не удваивает строки, обновления (например, смена статуса заказа) подменяют версию.
- **Журнал**: `ias.etl_run_log` и витрина `ias.v_etl_freshness` (`is_stale=1` — последний запуск
  сущности завершился ошибкой или был пропущен из-за разомкнутого breaker).

## Витрины и дашборды

Звёздная схема (`ias`): измерения `dim_date`, `dim_channel`, `dim_product`, `dim_customer`,
`dim_material`, `dim_supplier`, `dim_batch`, `dim_order`; факты `fact_sales`,
`fact_inventory_movements`, `fact_reservations`, `fact_purchases`, `fact_fulfillment`,
`fact_fulfillment_status_history`, `fact_nps`. Аналитические представления — `v_*`.
Подробное описание панелей, метрик, фильтров и RLS — в `docs/dashboard_spec.md`.
