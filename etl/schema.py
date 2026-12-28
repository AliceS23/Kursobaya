"""DDL аналитического хранилища ClickHouse (база ias): звёздная схема, ETL-служебные таблицы, витрины.

Движки:
- измерения и факты — ReplacingMergeTree(updated_at) по бизнес-ключу (идемпотентная загрузка,
  дедупликация по версии updated_at; витрины читают через FINAL);
- журнальные таблицы ETL (etl_run_log, etl_cb_events) — MergeTree.
"""
from __future__ import annotations

DATABASE = "ias"

# ---------------------------------------------------------------------------
# Служебные таблицы ETL
# ---------------------------------------------------------------------------
SERVICE_TABLES: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS ias.etl_state (
        source LowCardinality(String),
        entity LowCardinality(String),
        checkpoint Nullable(DateTime64(6, 'UTC')),
        updated_at DateTime64(3, 'UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY (source, entity)
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.etl_run_log (
        run_id String,
        source LowCardinality(String),
        entity LowCardinality(String),
        started_at DateTime64(3, 'UTC'),
        finished_at Nullable(DateTime64(3, 'UTC')),
        status LowCardinality(String),
        rows_fetched UInt32,
        rows_loaded UInt32,
        detail Nullable(String)
    ) ENGINE = MergeTree ORDER BY (started_at, source, entity)
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.etl_cb_events (
        ts DateTime64(3, 'UTC'),
        source LowCardinality(String),
        event LowCardinality(String),
        detail String
    ) ENGINE = MergeTree ORDER BY (ts, source)
    """,
]

# ---------------------------------------------------------------------------
# Звёздная схема
# ---------------------------------------------------------------------------
DIMENSION_TABLES: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS ias.dim_date (
        date Date,
        year UInt16,
        month UInt8,
        day UInt8,
        weekday UInt8,
        is_weekend UInt8,
        season LowCardinality(String),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY date
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_channel (
        channel LowCardinality(String),
        channel_title String,
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY channel
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_product (
        product_id UInt32,
        name String,
        category LowCardinality(String),
        season LowCardinality(String),
        price Decimal(10, 2),
        template_id Nullable(UInt32),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY product_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_customer (
        customer_key String,
        segment LowCardinality(String),
        created_at DateTime('UTC'),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY customer_key
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_material (
        material_id UInt32,
        name String,
        unit LowCardinality(String),
        category LowCardinality(String),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY material_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_supplier (
        supplier_name String,
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY supplier_name
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_batch (
        batch_id UInt32,
        material_id UInt32,
        supplier_ref String,
        purchase_ref String,
        planned_qty Decimal(12, 3),
        planned_at Nullable(Date),
        unit_cost Decimal(10, 2),
        received_at Nullable(DateTime('UTC')),
        expires_at Nullable(DateTime('UTC')),
        quality_status Nullable(String),
        location Nullable(String),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY batch_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.dim_order (
        order_id UInt32,
        customer_key String,
        channel LowCardinality(String),
        order_date Date,
        order_status LowCardinality(String),
        paid_at Nullable(DateTime('UTC')),
        refund_at Nullable(DateTime('UTC')),
        total_amount Decimal(12, 2),
        created_at DateTime('UTC'),
        nps_score Nullable(UInt8),
        feedback_at Nullable(DateTime('UTC')),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY order_id
    """,
]

FACT_TABLES: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS ias.fact_sales (
        order_item_id UInt32,
        order_id UInt32,
        product_id UInt32,
        customer_key String,
        channel LowCardinality(String),
        order_date Date,
        created_at DateTime('UTC'),
        paid_at Nullable(DateTime('UTC')),
        refund_at Nullable(DateTime('UTC')),
        order_status LowCardinality(String),
        quantity UInt16,
        unit_price Decimal(10, 2),
        discount_amount Decimal(12, 2),
        line_amount Decimal(12, 2),
        order_total_amount Decimal(12, 2),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY order_item_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.fact_inventory_movements (
        movement_id UInt32,
        batch_id UInt32,
        material_id UInt32,
        category LowCardinality(String),
        type LowCardinality(String),
        quantity Decimal(12, 3),
        reason_code Nullable(String),
        occurred_at DateTime('UTC'),
        occurred_date Date,
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY movement_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.fact_reservations (
        reservation_id UInt32,
        batch_id UInt32,
        order_id UInt32,
        quantity Decimal(12, 3),
        status LowCardinality(String),
        expires_at Nullable(DateTime('UTC')),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY reservation_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.fact_purchases (
        batch_id UInt32,
        material_id UInt32,
        supplier_ref String,
        purchase_ref String,
        planned_qty Decimal(12, 3),
        planned_at Nullable(Date),
        unit_cost Decimal(10, 2),
        received_at Nullable(DateTime('UTC')),
        expires_at Nullable(DateTime('UTC')),
        quality_status Nullable(String),
        received_qty Decimal(12, 3),
        written_off_qty Decimal(12, 3),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY batch_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.fact_fulfillment (
        order_id UInt32,
        job_id UInt32,
        job_status LowCardinality(String),
        job_created_at DateTime('UTC'),
        assembled_at Nullable(DateTime('UTC')),
        packed_at Nullable(DateTime('UTC')),
        handover_at Nullable(DateTime('UTC')),
        delivered_at Nullable(DateTime('UTC')),
        courier_type Nullable(String),
        courier_ref Nullable(String),
        route_ref Nullable(String),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY order_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.fact_fulfillment_status_history (
        history_id UInt32,
        job_id UInt32,
        status LowCardinality(String),
        changed_at DateTime('UTC'),
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY history_id
    """,
    """
    CREATE TABLE IF NOT EXISTS ias.fact_nps (
        order_id UInt32,
        nps_score UInt8,
        feedback_at DateTime('UTC'),
        channel LowCardinality(String),
        customer_key String,
        order_date Date,
        updated_at DateTime('UTC')
    ) ENGINE = ReplacingMergeTree(updated_at) ORDER BY order_id
    """,
]

# ---------------------------------------------------------------------------
# Аналитические витрины (представления)
# ---------------------------------------------------------------------------
VIEWS: list[str] = [
    # --- Продажи -----------------------------------------------------------
    """
    CREATE OR REPLACE VIEW ias.v_sales_daily AS
    SELECT order_date AS date,
           uniqExact(order_id) AS orders,
           sum(line_amount) AS revenue,
           sum(quantity) AS items_quantity,
           sum(line_amount) / nullIf(uniqExact(order_id), 0) AS avg_order_value
    FROM ias.fact_sales FINAL
    WHERE order_status = 'completed'
    GROUP BY order_date
    """,
    """
    CREATE OR REPLACE VIEW ias.v_sales_monthly AS
    SELECT toStartOfMonth(order_date) AS month,
           uniqExact(order_id) AS orders,
           sum(line_amount) AS revenue,
           sum(quantity) AS items_quantity,
           sum(line_amount) / nullIf(uniqExact(order_id), 0) AS avg_order_value
    FROM ias.fact_sales FINAL
    WHERE order_status = 'completed'
    GROUP BY month
    """,
    """
    CREATE OR REPLACE VIEW ias.v_sales_by_channel AS
    SELECT f.channel AS channel,
           any(c.channel_title) AS channel_title,
           uniqExact(f.order_id) AS orders,
           sum(f.line_amount) AS revenue,
           sum(f.quantity) AS items_quantity,
           sum(f.line_amount) / nullIf(uniqExact(f.order_id), 0) AS avg_order_value
    FROM (SELECT * FROM ias.fact_sales FINAL) AS f
    LEFT JOIN (SELECT * FROM ias.dim_channel FINAL) AS c ON c.channel = f.channel
    WHERE f.order_status = 'completed'
    GROUP BY f.channel
    """,
    """
    CREATE OR REPLACE VIEW ias.v_top_products AS
    SELECT f.product_id AS product_id,
           any(p.name) AS product_name,
           any(p.category) AS category,
           uniqExact(f.order_id) AS orders,
           sum(f.quantity) AS quantity_sold,
           sum(f.line_amount) AS revenue
    FROM (SELECT * FROM ias.fact_sales FINAL) AS f
    LEFT JOIN (SELECT * FROM ias.dim_product FINAL) AS p ON p.product_id = f.product_id
    WHERE f.order_status = 'completed'
    GROUP BY f.product_id
    """,
    """
    CREATE OR REPLACE VIEW ias.v_order_statuses AS
    SELECT order_status,
           count() AS orders,
           sum(total_amount) AS total_amount
    FROM ias.dim_order FINAL
    GROUP BY order_status
    """,
    # --- NPS и RFM ---------------------------------------------------------
    """
    CREATE OR REPLACE VIEW ias.v_nps_summary AS
    SELECT toStartOfMonth(order_date) AS month,
           count() AS responses,
           countIf(nps_score >= 9) AS promoters,
           countIf(nps_score BETWEEN 7 AND 8) AS passives,
           countIf(nps_score <= 6) AS detractors,
           round(100.0 * (toInt64(countIf(nps_score >= 9)) - toInt64(countIf(nps_score <= 6)))
                 / nullIf(count(), 0), 1) AS nps
    FROM ias.fact_nps FINAL
    GROUP BY month
    """,
    """
    CREATE OR REPLACE VIEW ias.v_nps_scores AS
    SELECT nps_score, count() AS responses
    FROM ias.fact_nps FINAL
    GROUP BY nps_score
    """,
    """
    CREATE OR REPLACE VIEW ias.v_rfm AS
    SELECT customer_key, last_order_date, recency_days, frequency, monetary,
           avg_order_value, r_score, f_score, m_score,
           multiIf(
               r_score >= 4 AND f_score >= 4 AND m_score >= 4, 'Чемпионы',
               r_score <= 2 AND f_score <= 2, 'Спящие',
               r_score <= 2 AND f_score >= 3, 'Под риском',
               r_score >= 4 AND f_score <= 2, 'Перспективные',
               r_score >= 3 AND f_score >= 3, 'Лояльные',
               'Обычные'
           ) AS segment
    FROM (
        SELECT customer_key, last_order_date, recency_days, frequency, monetary, avg_order_value,
               6 - ntile(5) OVER (ORDER BY recency_days ASC) AS r_score,
               6 - ntile(5) OVER (ORDER BY frequency DESC) AS f_score,
               6 - ntile(5) OVER (ORDER BY monetary DESC) AS m_score
        FROM (
            SELECT f.customer_key AS customer_key,
                   max(f.order_date) AS last_order_date,
                   dateDiff('day', max(f.order_date), any(ref.max_date)) AS recency_days,
                   count(DISTINCT f.order_id) AS frequency,
                   sum(f.line_amount) AS monetary,
                   sum(f.line_amount) / nullIf(count(DISTINCT f.order_id), 0) AS avg_order_value
            FROM ias.fact_sales AS f FINAL
            CROSS JOIN (
                SELECT max(order_date) AS max_date
                FROM ias.fact_sales FINAL
                WHERE order_status = 'completed'
            ) AS ref
            WHERE f.order_status = 'completed'
            GROUP BY f.customer_key
        )
    )
    """,
    # --- Склад и утилизация ------------------------------------------------
    """
    CREATE OR REPLACE VIEW ias.v_stock_balance AS
    SELECT b.batch_id AS batch_id,
           b.material_id AS material_id,
           any(m.name) AS material_name,
           any(m.category) AS category,
           any(b.expires_at) AS expires_at,
           any(b.quality_status) AS quality_status,
           any(b.unit_cost) AS unit_cost,
           any(oh.qty) AS on_hand_qty,
           any(coalesce(h.qty, 0)) AS reserved_qty,
           any(oh.qty) - any(coalesce(h.qty, 0)) AS available_qty
    FROM (SELECT * FROM ias.dim_batch FINAL WHERE received_at IS NOT NULL) AS b
    LEFT JOIN (
        SELECT batch_id, sum(quantity) AS qty FROM ias.fact_inventory_movements FINAL GROUP BY batch_id
    ) AS oh ON oh.batch_id = b.batch_id
    LEFT JOIN (
        SELECT batch_id, sum(quantity) AS qty FROM ias.fact_reservations FINAL
        WHERE status IN ('active', 'confirmed') GROUP BY batch_id
    ) AS h ON h.batch_id = b.batch_id
    LEFT JOIN (SELECT * FROM ias.dim_material FINAL) AS m ON m.material_id = b.material_id
    GROUP BY b.batch_id, b.material_id
    """,
    """
    CREATE OR REPLACE VIEW ias.v_expiring_batches AS
    SELECT batch_id, material_id, material_name, category, expires_at, quality_status,
           on_hand_qty, reserved_qty, available_qty,
           dateDiff('day', now(), expires_at) AS days_left
    FROM ias.v_stock_balance
    WHERE on_hand_qty > 0 AND expires_at IS NOT NULL
    """,
    """
    CREATE OR REPLACE VIEW ias.v_stock_by_material AS
    SELECT material_id,
           material_name,
           category,
           on_hand_qty_total AS on_hand_qty,
           reserved_qty_total AS reserved_qty,
           available_qty_total AS available_qty,
           nearest_expiry
    FROM (
        SELECT material_id,
               any(material_name) AS material_name,
               any(category) AS category,
               sum(on_hand_qty) AS on_hand_qty_total,
               sum(reserved_qty) AS reserved_qty_total,
               sum(available_qty) AS available_qty_total,
               min(expires_at) AS nearest_expiry
        FROM ias.v_stock_balance
        GROUP BY material_id
    )
    """,
    """
    CREATE OR REPLACE VIEW ias.v_utilization_monthly AS
    SELECT toStartOfMonth(occurred_date) AS month,
           category,
           sumIf(quantity, type IN ('receipt', 'return')) AS received_qty,
           abs(sumIf(quantity, type = 'write_off')) AS written_off_qty,
           abs(sumIf(quantity, type = 'write_off')) / nullIf(sumIf(quantity, type IN ('receipt', 'return')), 0)
               AS utilization_rate
    FROM ias.fact_inventory_movements FINAL
    GROUP BY month, category
    """,
    """
    CREATE OR REPLACE VIEW ias.v_writeoff_reasons AS
    SELECT toStartOfMonth(occurred_date) AS month,
           coalesce(reason_code, 'unknown') AS reason_code,
           abs(sum(quantity)) AS written_off_qty
    FROM ias.fact_inventory_movements FINAL
    WHERE type = 'write_off'
    GROUP BY month, reason_code
    """,
    # --- Закупки: план-факт -------------------------------------------------
    """
    CREATE OR REPLACE VIEW ias.v_purchase_plan_fact AS
    SELECT month,
           supplier_ref,
           material_id,
           material_name,
           category,
           planned_qty_total,
           received_qty_total,
           received_qty_total - planned_qty_total AS variance_qty,
           plan_cost,
           fact_cost,
           if(planned_qty_total = 0, NULL, received_qty_total / planned_qty_total) AS fulfillment_pct
    FROM (
        SELECT toStartOfMonth(p.planned_at) AS month,
               p.supplier_ref AS supplier_ref,
               p.material_id AS material_id,
               any(m.name) AS material_name,
               any(m.category) AS category,
               sum(p.planned_qty) AS planned_qty_total,
               sum(p.received_qty) AS received_qty_total,
               sum(p.planned_qty * p.unit_cost) AS plan_cost,
               sum(p.received_qty * p.unit_cost) AS fact_cost
        FROM (SELECT * FROM ias.fact_purchases FINAL WHERE planned_at IS NOT NULL) AS p
        LEFT JOIN (SELECT * FROM ias.dim_material FINAL) AS m ON m.material_id = p.material_id
        GROUP BY month, p.supplier_ref, p.material_id
    )
    """,
    """
    CREATE OR REPLACE VIEW ias.v_purchase_monthly AS
    SELECT toStartOfMonth(planned_at) AS month,
           count() AS batches,
           countIf(received_at IS NOT NULL) AS received_batches,
           sum(planned_qty) AS planned_qty_total,
           sum(received_qty) AS received_qty_total,
           sum(planned_qty * unit_cost) AS plan_cost,
           sum(received_qty * unit_cost) AS fact_cost
    FROM ias.fact_purchases FINAL
    WHERE planned_at IS NOT NULL
    GROUP BY month
    """,
    # --- Исполнение заказов и SLA -------------------------------------------
    """
    CREATE OR REPLACE VIEW ias.v_fulfillment_sla AS
    SELECT j.order_id AS order_id,
           j.job_id AS job_id,
           j.job_status AS job_status,
           o.channel AS channel,
           o.paid_at AS paid_at,
           j.handover_at AS handover_at,
           j.delivered_at AS delivered_at,
           dateDiff('minute', o.paid_at, j.handover_at) AS handover_minutes,
           dateDiff('minute', o.paid_at, j.delivered_at) AS delivery_minutes,
           if(j.handover_at IS NULL, NULL,
              if(dateDiff('minute', o.paid_at, j.handover_at) <= 120, 1, 0)) AS sla_2h_met
    FROM (SELECT * FROM ias.fact_fulfillment FINAL) AS j
    LEFT JOIN (SELECT * FROM ias.dim_order FINAL) AS o ON o.order_id = j.order_id
    """,
    """
    CREATE OR REPLACE VIEW ias.v_sla_monthly AS
    SELECT toStartOfMonth(paid_at) AS month,
           count() AS jobs,
           countIf(handover_at IS NOT NULL) AS handover_jobs,
           round(avg(handover_minutes), 1) AS avg_handover_minutes,
           quantile(0.95)(handover_minutes) AS p95_handover_minutes,
           round(100.0 * avg(sla_2h_met), 1) AS sla_2h_share_pct
    FROM ias.v_fulfillment_sla
    WHERE paid_at IS NOT NULL AND handover_at IS NOT NULL
    GROUP BY month
    """,
    """
    CREATE OR REPLACE VIEW ias.v_fulfillment_funnel AS
    SELECT job_status, count() AS jobs
    FROM ias.fact_fulfillment FINAL
    GROUP BY job_status
    """,
    # --- Служебная витрина: свежесть ETL и признаки устаревших витрин ---------
    """
    CREATE OR REPLACE VIEW ias.v_etl_freshness AS
    SELECT source,
           entity,
           last_started_at,
           last_finished_at,
           last_status,
           if(last_status = 'ok', 0, 1) AS is_stale,
           last_rows_loaded,
           last_data_load_at,
           last_data_rows,
           last_detail
    FROM (
        SELECT source,
               entity,
               argMax(started_at, started_at) AS last_started_at,
               argMax(finished_at, started_at) AS last_finished_at,
               argMax(status, started_at) AS last_status,
               argMax(rows_loaded, started_at) AS last_rows_loaded,
               maxIf(started_at, rows_loaded > 0) AS last_data_load_at,
               argMaxIf(rows_loaded, started_at, rows_loaded > 0) AS last_data_rows,
               argMax(detail, started_at) AS last_detail
        FROM ias.etl_run_log
        GROUP BY source, entity
    )
    """,
]

ALL_TABLES: list[str] = SERVICE_TABLES + DIMENSION_TABLES + FACT_TABLES
