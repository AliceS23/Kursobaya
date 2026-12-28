# Снимок схемы PostgreSQL (извлечено из системного каталога)

Дата снятия: 2026-12-28 05:45 UTC. Контейнер: `flower-postgres` (postgres:16-alpine).
Источник: `information_schema.columns`, `information_schema.table_constraints`, `pg_constraint`. Скрипт: `scripts/export_er_from_db.py`.

## sales_db

Таблиц: 4 · колонок: 35 · PK: 4 · FK (внутри БД): 3 · UNIQUE: 1 · CHECK: 16

### `customers` (4 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `customer_id` | `integer` | PK |
| 2 | `segment` | `text` |  |
| 3 | `created_at` | `timestamptz` |  |
| 4 | `updated_at` | `timestamptz` |  |

### `order_items` (8 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `order_item_id` | `integer` | PK |
| 2 | `order_id` | `integer` | FK → `orders.order_id` |
| 3 | `product_id` | `integer` | FK → `products.product_id` |
| 4 | `quantity` | `integer` |  |
| 5 | `unit_price` | `numeric(10,2)` |  |
| 6 | `discount_amount` | `numeric(12,2)` |  |
| 7 | `custom_note` | `text` |  |
| 8 | `updated_at` | `timestamptz` |  |

### `orders` (14 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `order_id` | `integer` | PK |
| 2 | `customer_id` | `integer` | FK → `customers.customer_id` |
| 3 | `channel` | `text` |  |
| 4 | `status` | `text` |  |
| 5 | `payment_id` | `text` |  |
| 6 | `paid_at` | `timestamptz` |  |
| 7 | `refund_at` | `timestamptz` |  |
| 8 | `total_amount` | `numeric(12,2)` |  |
| 9 | `promised_from` | `timestamptz` |  |
| 10 | `promised_to` | `timestamptz` |  |
| 11 | `nps_score` | `smallint` |  |
| 12 | `feedback_at` | `timestamptz` |  |
| 13 | `created_at` | `timestamptz` |  |
| 14 | `updated_at` | `timestamptz` |  |

### `products` (9 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `product_id` | `integer` | PK |
| 2 | `name` | `text` |  |
| 3 | `category` | `text` |  |
| 4 | `season` | `text` |  |
| 5 | `price` | `numeric(10,2)` |  |
| 6 | `published_qty` | `integer` |  |
| 7 | `published_at` | `timestamptz` |  |
| 8 | `template_id` | `integer` | внешняя ссылка → `fulfillment_db.bouquet_templates.template_id` |
| 9 | `updated_at` | `timestamptz` |  |

Внешние ключи (FK PostgreSQL, 1:N):

- `order_items.order_id` → `orders.order_id`
- `order_items.product_id` → `products.product_id`
- `orders.customer_id` → `customers.customer_id`

Внешние ссылки между БД (не FK; проверяются через REST API):

- `products.template_id` → `fulfillment_db.bouquet_templates.template_id`

## stock_db

Таблиц: 4 · колонок: 34 · PK: 4 · FK (внутри БД): 3 · UNIQUE: 1 · CHECK: 10

### `batches` (15 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `batch_id` | `integer` | PK |
| 2 | `material_id` | `integer` | FK → `materials.material_id` |
| 3 | `supplier_ref` | `text` |  |
| 4 | `purchase_ref` | `text` |  |
| 5 | `planned_qty` | `numeric(12,3)` |  |
| 6 | `planned_at` | `date` |  |
| 7 | `unit_cost` | `numeric(10,2)` |  |
| 8 | `received_at` | `timestamptz` |  |
| 9 | `expires_at` | `timestamptz` |  |
| 10 | `quality_status` | `text` |  |
| 11 | `location` | `text` |  |
| 12 | `last_temperature` | `numeric(5,2)` |  |
| 13 | `last_humidity` | `numeric(5,2)` |  |
| 14 | `inspected_at` | `timestamptz` |  |
| 15 | `updated_at` | `timestamptz` |  |

### `inventory_movements` (7 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `movement_id` | `integer` | PK |
| 2 | `batch_id` | `integer` | FK → `batches.batch_id` |
| 3 | `type` | `text` |  |
| 4 | `quantity` | `numeric(12,3)` |  |
| 5 | `reason_code` | `text` |  |
| 6 | `occurred_at` | `timestamptz` |  |
| 7 | `updated_at` | `timestamptz` |  |

### `materials` (5 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `material_id` | `integer` | PK |
| 2 | `name` | `text` |  |
| 3 | `unit` | `text` |  |
| 4 | `category` | `text` |  |
| 5 | `updated_at` | `timestamptz` |  |

### `reservations` (7 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `reservation_id` | `integer` | PK |
| 2 | `batch_id` | `integer` | FK → `batches.batch_id` |
| 3 | `order_id` | `integer` | внешняя ссылка → `sales_db.orders.order_id` |
| 4 | `quantity` | `numeric(12,3)` |  |
| 5 | `status` | `text` |  |
| 6 | `expires_at` | `timestamptz` |  |
| 7 | `updated_at` | `timestamptz` |  |

Внешние ключи (FK PostgreSQL, 1:N):

- `batches.material_id` → `materials.material_id`
- `inventory_movements.batch_id` → `batches.batch_id`
- `reservations.batch_id` → `batches.batch_id`

Внешние ссылки между БД (не FK; проверяются через REST API):

- `reservations.order_id` → `sales_db.orders.order_id`

## fulfillment_db

Таблиц: 4 · колонок: 27 · PK: 4 · FK (внутри БД): 2 · UNIQUE: 2 · CHECK: 5

### `bouquet_templates` (4 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `template_id` | `integer` | PK |
| 2 | `name` | `text` |  |
| 3 | `version` | `text` |  |
| 4 | `updated_at` | `timestamptz` |  |

### `fulfillment_jobs` (13 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `job_id` | `integer` | PK |
| 2 | `order_id` | `integer` | внешняя ссылка → `sales_db.orders.order_id` |
| 3 | `status` | `text` |  |
| 4 | `custom_note` | `text` |  |
| 5 | `assembled_at` | `timestamptz` |  |
| 6 | `packed_at` | `timestamptz` |  |
| 7 | `handover_at` | `timestamptz` |  |
| 8 | `delivered_at` | `timestamptz` |  |
| 9 | `courier_ref` | `text` |  |
| 10 | `courier_type` | `text` |  |
| 11 | `route_ref` | `text` |  |
| 12 | `tracking_ref` | `text` |  |
| 13 | `updated_at` | `timestamptz` |  |

### `fulfillment_status_history` (5 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `history_id` | `integer` | PK |
| 2 | `job_id` | `integer` | FK → `fulfillment_jobs.job_id` |
| 3 | `status` | `text` |  |
| 4 | `changed_at` | `timestamptz` |  |
| 5 | `updated_at` | `timestamptz` |  |

### `template_components` (5 колонок)

| # | Колонка | Тип | Ключ |
|---|---------|-----|------|
| 1 | `component_id` | `integer` | PK |
| 2 | `template_id` | `integer` | FK → `bouquet_templates.template_id` |
| 3 | `material_id` | `integer` | внешняя ссылка → `stock_db.materials.material_id` |
| 4 | `quantity` | `numeric(12,3)` |  |
| 5 | `updated_at` | `timestamptz` |  |

Внешние ключи (FK PostgreSQL, 1:N):

- `fulfillment_status_history.job_id` → `fulfillment_jobs.job_id`
- `template_components.template_id` → `bouquet_templates.template_id`

Внешние ссылки между БД (не FK; проверяются через REST API):

- `fulfillment_jobs.order_id` → `sales_db.orders.order_id`
- `template_components.material_id` → `stock_db.materials.material_id`

