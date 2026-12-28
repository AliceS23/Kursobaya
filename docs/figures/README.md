# Иллюстрации для пояснительной записки (вторая часть / прототип)

Все PNG лежат в `docs/figures/`, скриншоты — в `docs/screenshots/`.
Исходники схем (SVG + HTML) — `docs/figures/src/`. Схемы пересобираются командой
`python3 scripts/build_figures.py` (рендер через headless Firefox), терминальные
скриншоты — `python3 scripts/build_terminal_shots.py`.

## Схемы (docs/figures/)

| Файл | Что показывает | Куда в ПЗ (предложение) |
|------|----------------|--------------------------|
| `er_overview.png` | Три БД (database per service), таблицы, внутренние FK и пронумерованные внешние ссылки | Раздел 3, после п. 3.3 (обзор владения данными) |
| `er_sales_db.png` | ER-диаграмма `sales_db`: customers, products, orders, order_items | Раздел 3.3, таблица «Предварительная логическая структура БД» |
| `er_stock_db.png` | ER-диаграмма `stock_db`: materials, batches, inventory_movements, reservations | Раздел 3.3 |
| `er_fulfillment_db.png` | ER-диаграмма `fulfillment_db`: bouquet_templates, template_components, fulfillment_jobs, fulfillment_status_history | Раздел 3.3 |
| `dfd_operational.png` | DFD операционного слоя (Д2.1): границы доверия TB-A/TB-D/TB-E/TB-B, потоки, хранилища D1–D3 | Раздел 5.1 (Границы сервисов и интеграция) |
| `dfd_analytics.png` | DFD аналитического слоя (Д2.1а): три API → шлюз → ETL (retry, Circuit Breaker) → ClickHouse → ИАС | Раздел 5.2 (Аналитический контур) |
| `star_schema.png` | Звёздная схема ClickHouse: 8 измерений, 7 фактов, связи по ключам | Раздел 5.2, таблица «Факт / гранулярность» |
| `deployment.png` | Схема развёртывания прототипа в Docker Compose на ВМ (контейнеры, порты, тома, связи) | Раздел 8 (Прототип), или приложение |
| `sequence_scenario.png` | Sequence-диаграмма ключевого сценария: заказ → резерв → оплата → задание → повторные вызовы | Раздел 5.3 / раздел 8 (ключевой сценарий) |
| `circuit_breaker.png` | Автомат состояний Circuit Breaker: closed → open → half-open → closed / open | Раздел 5.3 (Retry и Circuit Breaker) |
| `bpmn_order_process.png` | BPMN-схема сквозного процесса обработки интернет-заказа (4 дорожки + платёжный провайдер) | Раздел 2.3 (в тексте ПЗ отмечено «BPMN-диаграмму можно дополнить») |

## Скриншоты (docs/screenshots/)

| Файл | Что на нём | Куда в ПЗ |
|------|------------|-----------|
| `grafana_executive.png` | Дашборд Grafana «Руководитель — продажи и клиенты» (10 панелей, вся история) | Раздел 8 (Прототип; реализация дашбордов) |
| `grafana_operations.png` | Дашборд Grafana «Склад, закупки и исполнение» (13 панелей, включая свежесть ETL) | Раздел 8 |
| `swagger_sales.png` | Swagger UI sales-service (`/api/v1/sales/docs`), 8 операций | Приложение (OpenAPI) |
| `swagger_stock.png` | Swagger UI stock-service (`/api/v1/stock/docs`), 7 операций | Приложение (OpenAPI) |
| `swagger_fulfillment.png` | Swagger UI fulfillment-service (`/api/v1/fulfillment/docs`), 7 операций | Приложение (OpenAPI) |
| `term_demo_scenario.png` | Вывод `scripts/demo_scenario.py`: 27 проверок ключевого сценария | Раздел 8 (результаты испытаний) |
| `term_pytest.png` | Вывод `pytest etl/tests`: 25 passed | Раздел 8 / приложение (тесты ETL) |
| `term_etl_once.png` | Вывод цикла ETL (`python -m etl.main --once`): 9 сущностей ok | Раздел 8 (прототип ETL) |
| `term_cb_live.png` | Живая проверка Circuit Breaker: таблица циклов и события `ias.etl_cb_events` | Раздел 5.3 / 8 (отказоустойчивость) |
| `term_docker_compose_ps.png` | Статусы контейнеров стенда (`docker compose ps`) | Раздел 8 (развёртывание) |

Тексты исходных выводов команд — в `docs/screenshots/logs/*.txt`.
Скриншоты Grafana сняты в режиме kiosk (без бокового меню) на viewport 1920×1400/1900.

## Что уже было в черновике ПЗ (не дублировать)

- Рисунок 1 — границы сервисов и владельцы хранилищ (схематично по Д3.1а).
- Рисунок 2 — аналитический ETL через REST API (схематично по Д2.1а).
- Приложение А, рис. А.1–А.3 — IDEF0 (A-0, A0, A2).

Новые схемы дополняют их: ER-диаграммы и звёздная схема детализируют структуру данных;
DFD операционного слоя показывает границы доверия и потоки; deployment — физическое
размещение; sequence/state/BPMN — поведение и процесс.

## ER-диаграммы, извлечённые из работающей PostgreSQL (`docs/figures/er_from_db/`)

Скрипт `scripts/export_er_from_db.py` читает системный каталог контейнера `flower-postgres`
(`information_schema.columns`, `information_schema.table_constraints`, `pg_constraint`) и
строит ER-диаграммы **по фактической схеме БД**, без DDL-файлов и ручного перечисления
колонок; заодно снимает снимок схемы и файлы Mermaid.

| Файл | Что это |
|------|---------|
| `er_from_db/er_sales_db.png`, `er_stock_db.png`, `er_fulfillment_db.png` | ER-диаграммы, построенные из каталога PostgreSQL (таблицы, колонки, типы, PK, FK, UNIQUE/CHECK в примечании) |
| `er_from_db/er_*.mmd` | те же схемы в текстовом формате Mermaid (`erDiagram`) — можно вставить в Markdown/редактор |
| `er_from_db/schema_snapshot.md` | снимок схемы: все колонки с типами и ключами, счётчики PK/FK/UNIQUE/CHECK по каждой БД |
| `er_from_db/src/` | исходники SVG/HTML для пересборки PNG |

Запуск: `python3 scripts/export_er_from_db.py` (нужен поднятый контейнер `flower-postgres`).
Внешние ссылки между БД (не FK PostgreSQL: `products.template_id`, `reservations.order_id`,
`fulfillment_jobs.order_id`, `template_components.material_id`) помечены на схеме как
«внеш» и приведены в примечании — они проверяются через REST API, а не ограничением БД.

Прежние ER-схемы (`er_sales_db.png` и др. в `docs/figures/`) нарисованы генератором
`scripts/build_figures.py` по DDL; они совпадают с БД (сверено с `information_schema`),
но схемы в `er_from_db/` — именно выгрузка из базы, их удобно показывать как доказательство.
