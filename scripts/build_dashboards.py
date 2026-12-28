#!/usr/bin/env python3
"""Генератор JSON-дашбордов Grafana для provisioning (два дашборда ИАС).

Дашборд 1 (executive.json) — «Руководитель»: продажи, каналы, ТОП-товары, NPS, RFM.
Дашборд 2 (operations.json) — «Склад, закупки и исполнение»: утилизация, остатки,
истекающие партии, план-факт закупок, SLA передачи, свежесть ETL.

Запуск: python3 scripts/build_dashboards.py [--out-dir grafana/dashboards]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

DS = {"type": "grafana-clickhouse-datasource", "uid": "clickhouse-ias"}


def target(sql: str, ref_id: str = "A", fmt: int = 0) -> dict:
    """fmt: 0 = table, 1 = time series (модель плагина grafana-clickhouse-datasource v4)."""
    return {
        "refId": ref_id,
        "datasource": DS,
        "queryType": "timeseries" if fmt == 1 else "table",
        "editorType": "sql",
        "rawSql": sql.strip(),
        "intervalFactor": 1,
        "pluginVersion": "4.26.0",
    }


def var_days(default: str = "365") -> dict:
    return {
        "name": "days",
        "label": "Период, дней",
        "type": "custom",
        # формат custom-переменной Grafana: «подпись : значение»
        "query": "30 дней : 30, 90 дней : 90, 180 дней : 180, 365 дней : 365, "
                 "3 года (вся история) : 1095",
        "options": [
            {"text": "30 дней", "value": "30", "selected": default == "30"},
            {"text": "90 дней", "value": "90", "selected": default == "90"},
            {"text": "180 дней", "value": "180", "selected": default == "180"},
            {"text": "365 дней", "value": "365", "selected": default == "365"},
            {"text": "3 года (вся история)", "value": "1095", "selected": default == "1095"},
        ],
        "current": {"selected": True, "text": default, "value": default},
        "includeAll": False,
        "multi": False,
        "hide": 0,
        "skipUrlSync": False,
    }


def var_channel() -> dict:
    return {
        "name": "channel",
        "label": "Канал",
        "type": "custom",
        "query": "Все каналы : all, Сайт : site, Мобильное приложение : mobile_app, "
                 "Мессенджер : messenger, Телефон : phone",
        "options": [
            {"text": "Все каналы", "value": "all", "selected": True},
            {"text": "Сайт", "value": "site", "selected": False},
            {"text": "Мобильное приложение", "value": "mobile_app", "selected": False},
            {"text": "Мессенджер", "value": "messenger", "selected": False},
            {"text": "Телефон", "value": "phone", "selected": False},
        ],
        "current": {"selected": True, "text": "Все каналы", "value": "all"},
        "includeAll": False,
        "multi": False,
        "hide": 0,
        "skipUrlSync": False,
    }


def var_category() -> dict:
    return {
        "name": "category",
        "label": "Категория",
        "type": "custom",
        "query": "Все категории : all, Цветы : Цветы, Зелень : Зелень, "
                 "Упаковка : Упаковка, Декор : Декор",
        "options": [
            {"text": "Все категории", "value": "all", "selected": True},
            {"text": "Цветы", "value": "Цветы", "selected": False},
            {"text": "Зелень", "value": "Зелень", "selected": False},
            {"text": "Упаковка", "value": "Упаковка", "selected": False},
            {"text": "Декор", "value": "Декор", "selected": False},
        ],
        "current": {"selected": True, "text": "Все категории", "value": "all"},
        "includeAll": False,
        "multi": False,
        "hide": 0,
        "skipUrlSync": False,
    }


NEUTRAL = "#d4d7dc"


def stat_panel(pid, title, sql, grid, unit="none", decimals=0, description="", color=None,
               thresholds=None):
    defaults = {"unit": unit, "decimals": decimals}
    if thresholds:
        defaults["color"] = {"mode": "thresholds"}
        defaults["thresholds"] = {"mode": "absolute", "steps": thresholds}
    elif color:
        defaults["color"] = {"mode": "fixed", "fixedColor": color}
    else:
        defaults["color"] = {"mode": "fixed", "fixedColor": NEUTRAL}
    return {
        "id": pid,
        "type": "stat",
        "title": title,
        "description": description,
        "gridPos": grid,
        "datasource": DS,
        "targets": [target(sql, fmt=0)],
        "fieldConfig": {
            "defaults": defaults,
            "overrides": [],
        },
        "options": {
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
            "orientation": "auto",
            "textMode": "auto",
            "colorMode": "value",
            "graphMode": "none",
            "justifyMode": "auto",
        },
    }


def field_override(name: str, **props) -> dict:
    """Override поля по имени серии: unit, axis_placement, axis_label и т.п."""
    out = []
    if "unit" in props:
        out.append({"id": "unit", "value": props["unit"]})
    if "axis_placement" in props:
        out.append({"id": "custom.axisPlacement", "value": props["axis_placement"]})
    if "axis_label" in props:
        out.append({"id": "custom.axisLabel", "value": props["axis_label"]})
    return {"matcher": {"id": "byName", "options": name}, "properties": out}


def timeseries_panel(pid, title, sql, grid, unit="none", description="", stack=False, decimals=None,
                     overrides=None):
    return {
        "id": pid,
        "type": "timeseries",
        "title": title,
        "description": description,
        "gridPos": grid,
        "datasource": DS,
        "targets": [target(sql, fmt=1)],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                **({"decimals": decimals} if decimals is not None else {}),
                "custom": {
                    "drawStyle": "line",
                    "lineWidth": 1,
                    "fillOpacity": 15 if stack else 8,
                    "stacking": {"mode": "normal" if stack else "none", "group": "A"},
                    "showPoints": "auto",
                    "spanNulls": True,
                    "pointSize": 4,
                    "axisPlacement": "auto",
                    "scaleDistribution": {"type": "linear"},
                },
            },
            "overrides": overrides or [],
        },
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom", "calcs": []},
            "tooltip": {"mode": "multi", "sort": "none"},
        },
    }


def pie_panel(pid, title, sql, grid, unit="none", description="", donut=True):
    return {
        "id": pid,
        "type": "piechart",
        "title": title,
        "description": description,
        "gridPos": grid,
        "datasource": DS,
        "targets": [target(sql, fmt=0)],
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {
            "pieType": "donut" if donut else "pie",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": True},
            "tooltip": {"mode": "single", "sort": "none"},
            "legend": {"displayMode": "table", "placement": "right",
                       "values": ["value", "percent"]},
            "displayLabels": ["percent"],
        },
    }


def barchart_panel(pid, title, sql, grid, unit="none", description="", horizontal=True, decimals=None):
    return {
        "id": pid,
        "type": "barchart",
        "title": title,
        "description": description,
        "gridPos": grid,
        "datasource": DS,
        "targets": [target(sql, fmt=0)],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                **({"decimals": decimals} if decimals is not None else {}),
                "custom": {
                    "fillOpacity": 80,
                    "lineWidth": 1,
                    "axisPlacement": "auto",
                    "axisLabel": "",
                    "gradientMode": "none",
                },
            },
            "overrides": [],
        },
        "options": {
            "orientation": "horizontal" if horizontal else "vertical",
            "xTickLabelRotation": 0,
            "showValue": "auto",
            "legend": {"displayMode": "list", "placement": "bottom", "calcs": []},
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": True},
            "tooltip": {"mode": "single", "sort": "none"},
        },
    }


def table_panel(pid, title, sql, grid, description=""):
    return {
        "id": pid,
        "type": "table",
        "title": title,
        "description": description,
        "gridPos": grid,
        "datasource": DS,
        "targets": [target(sql, fmt=0)],
        "fieldConfig": {
            "defaults": {
                "custom": {"align": "auto", "displayMode": "auto"},
                "unit": "none",
            },
            "overrides": [],
        },
        "options": {
            "showHeader": True,
            "cellHeight": "sm",
            "footer": {"show": False, "reducer": ["sum"], "fields": ""},
        },
    }


# ---------------------------------------------------------------------------
# Общие фрагменты SQL
# ---------------------------------------------------------------------------
PERIOD_SALES = "order_date >= today() - INTERVAL ${days} DAY"
CHANNEL_FILTER = "('${channel}' = 'all' OR channel = '${channel}')"
PERIOD_STOCK = "occurred_date >= today() - INTERVAL ${days} DAY"
CATEGORY_FILTER = "('${category}' = 'all' OR category = '${category}')"


def build_executive() -> dict:
    panels = [
        stat_panel(1, "Выручка за период", f"""
            SELECT sum(line_amount) AS revenue
            FROM ias.fact_sales FINAL
            WHERE order_status = 'completed' AND {PERIOD_SALES} AND {CHANNEL_FILTER}
        """, {"h": 5, "w": 6, "x": 0, "y": 0}, unit="currencyRUB",
            description="Сумма line_amount по завершённым заказам за выбранный период."),
        stat_panel(2, "Заказы (завершённые)", f"""
            SELECT uniqExact(order_id) AS orders
            FROM ias.fact_sales FINAL
            WHERE order_status = 'completed' AND {PERIOD_SALES} AND {CHANNEL_FILTER}
        """, {"h": 5, "w": 6, "x": 6, "y": 0}, decimals=0,
            description="Число уникальных заказов в статусе completed."),
        stat_panel(3, "Средний чек", f"""
            SELECT sum(line_amount) / nullIf(uniqExact(order_id), 0) AS avg_order_value
            FROM ias.fact_sales FINAL
            WHERE order_status = 'completed' AND {PERIOD_SALES} AND {CHANNEL_FILTER}
        """, {"h": 5, "w": 6, "x": 12, "y": 0}, unit="currencyRUB"),
        stat_panel(4, "NPS за период", f"""
            SELECT round(100.0 * (toInt64(countIf(nps_score >= 9)) - toInt64(countIf(nps_score <= 6)))
                         / nullIf(count(), 0), 1) AS nps
            FROM ias.fact_nps FINAL
            WHERE order_date >= today() - INTERVAL ${{days}} DAY
              AND (nps_score IS NOT NULL)
        """, {"h": 5, "w": 6, "x": 18, "y": 0}, decimals=1,
            description="NPS = 100 × (доля сторонников 9–10 − доля критиков 0–6); по ответам за период (все каналы)."),

        timeseries_panel(5, "Выручка и заказы по месяцам", f"""
            SELECT toDateTime(toStartOfMonth(order_date)) AS time,
                   round(sum(line_amount), 2) AS "Выручка, ₽",
                   uniqExact(order_id) AS "Заказы, шт."
            FROM ias.fact_sales FINAL
            WHERE order_status = 'completed' AND {PERIOD_SALES} AND {CHANNEL_FILTER}
            GROUP BY time
            ORDER BY time
        """, {"h": 9, "w": 15, "x": 0, "y": 5}, unit="currencyRUB",
            description="Динамика выручки (line_amount) и числа заказов по месяцам; выручка — левая ось, заказы — правая.",
            overrides=[
                field_override("Выручка, ₽", axis_placement="left", axis_label="Выручка, ₽"),
                field_override("Заказы, шт.", unit="short", axis_placement="right", axis_label="Заказы, шт."),
            ]),
        pie_panel(6, "Доля каналов по выручке", f"""
            SELECT c.channel_title AS "Канал",
                   round(sum(f.line_amount), 2) AS "Выручка, ₽"
            FROM (SELECT * FROM ias.fact_sales FINAL
                  WHERE order_status = 'completed' AND {PERIOD_SALES} AND {CHANNEL_FILTER}) AS f
            LEFT JOIN (SELECT * FROM ias.dim_channel FINAL) AS c ON c.channel = f.channel
            GROUP BY c.channel_title
            ORDER BY sum(f.line_amount) DESC
        """, {"h": 9, "w": 9, "x": 15, "y": 5}, unit="currencyRUB",
            description="Распределение выручки по каналам продаж: Сайт, Мобильное приложение, Мессенджер, Телефон."),

        barchart_panel(7, "ТОП-10 товаров по выручке", f"""
            SELECT any(p.name) AS "Товар",
                   round(sum(f.line_amount), 2) AS "Выручка, ₽"
            FROM (SELECT * FROM ias.fact_sales FINAL
                  WHERE order_status = 'completed' AND {PERIOD_SALES} AND {CHANNEL_FILTER}) AS f
            LEFT JOIN (SELECT * FROM ias.dim_product FINAL) AS p ON p.product_id = f.product_id
            GROUP BY f.product_id
            ORDER BY sum(f.line_amount) DESC
            LIMIT 10
        """, {"h": 10, "w": 12, "x": 0, "y": 14}, unit="currencyRUB",
            description="Топ-10 товаров по сумме продаж за период."),
        timeseries_panel(8, "NPS по месяцам", f"""
            SELECT toDateTime(month) AS time,
                   nps AS "NPS",
                   responses AS "Ответов",
                   promoters AS "Сторонники (9–10)",
                   detractors AS "Критики (0–6)"
            FROM ias.v_nps_summary
            WHERE month >= toStartOfMonth(today() - INTERVAL ${{days}} DAY)
            ORDER BY month
        """, {"h": 10, "w": 12, "x": 12, "y": 14}, unit="none", decimals=1,
            description="NPS и число ответов по месяцам (все каналы)."),

        pie_panel(9, "RFM-сегменты клиентов", """
            SELECT segment AS "Сегмент", count() AS "Клиентов"
            FROM ias.v_rfm
            GROUP BY segment
            ORDER BY count() DESC
        """, {"h": 8, "w": 9, "x": 0, "y": 24},
            description="Текущий RFM-снимок за всю историю (5-балльная шкала R/F/M): Чемпионы, Лояльные, "
                        "Обычные, Перспективные, Под риском, Спящие."),
        table_panel(10, "Заказы по статусам", f"""
            SELECT multiIf(
                       order_status = 'new', 'Новый',
                       order_status = 'reserved', 'Зарезервирован',
                       order_status = 'payment_failed', 'Отказ оплаты',
                       order_status = 'paid_pending_fulfillment', 'Оплачен, ожидает сборки',
                       order_status = 'in_fulfillment', 'В сборке и доставке',
                       order_status = 'completed', 'Завершён',
                       order_status = 'cancelled', 'Отменён',
                       order_status = 'refunded', 'Возврат',
                       order_status) AS "Статус",
                   count() AS "Заказов",
                   round(sum(total_amount), 2) AS "Сумма, ₽"
            FROM ias.dim_order FINAL
            WHERE {PERIOD_SALES} AND {CHANNEL_FILTER}
            GROUP BY order_status
            ORDER BY count() DESC
        """, {"h": 8, "w": 15, "x": 9, "y": 24},
            description="Распределение заказов по статусам за период; суммы — на уровне заказа (total_amount)."),
    ]

    return {
        "uid": "ias-executive",
        "title": "Руководитель — продажи и клиенты",
        "description": "Дашборд 1 ИАС цветочного онлайн-магазина: выручка, заказы, каналы, ТОП-товары, NPS, RFM.",
        "tags": ["ias", "flower-shop", "executive"],
        "schemaVersion": 39,
        "version": 1,
        "editable": False,
        "timezone": "browser",
        "refresh": "1m",
        "time": {"from": "now-3y", "to": "now"},
        "templating": {"list": [var_days("1095"), var_channel()]},
        "panels": panels,
    }


def build_operations() -> dict:
    panels = [
        stat_panel(1, "Утилизация за период", f"""
            SELECT round(100.0 * abs(sumIf(quantity, type = 'write_off'))
                         / nullIf(sumIf(quantity, type IN ('receipt', 'return')), 0), 2) AS utilization_pct
            FROM ias.fact_inventory_movements FINAL
            WHERE {PERIOD_STOCK} AND {CATEGORY_FILTER}
        """, {"h": 5, "w": 5, "x": 0, "y": 0}, unit="percent", decimals=2,
            description="Списания / (приход + возвраты) × 100% в натуральных единицах; цель ≤ 5%.",
            thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 5},
                        {"color": "red", "value": 8}]),
        stat_panel(2, "Стоимость остатков, ₽", f"""
            SELECT round(sum(on_hand_qty * unit_cost), 0) AS stock_value
            FROM ias.v_stock_balance
            WHERE {CATEGORY_FILTER}
        """, {"h": 5, "w": 5, "x": 5, "y": 0}, unit="currencyRUB",
            description="Текущий остаток (on_hand) × закупочная цена партии."),
        stat_panel(3, "Партии, истекающие ≤ 3 дн.", f"""
            SELECT count() AS expiring_batches
            FROM ias.v_expiring_batches
            WHERE days_left BETWEEN 0 AND 3 AND {CATEGORY_FILTER}
        """, {"h": 5, "w": 5, "x": 10, "y": 0}, decimals=0, color="orange",
            description="Партии с положительным остатком, срок годности которых истекает в ближайшие 3 дня."),
        stat_panel(4, "SLA передачи 2 ч, %", f"""
            SELECT round(100.0 * avg(sla_2h_met), 1) AS sla_share
            FROM ias.v_fulfillment_sla
            WHERE paid_at >= now() - INTERVAL ${{days}} DAY AND handover_at IS NOT NULL
        """, {"h": 5, "w": 5, "x": 15, "y": 0}, unit="percent", decimals=1,
            description="Доля заказов, переданных курьеру не позднее 120 минут после оплаты; цель ≥ 95%.",
            thresholds=[{"color": "red", "value": None}, {"color": "green", "value": 95}]),
        stat_panel(5, "Заданий в работе", """
            SELECT count() AS active_jobs
            FROM ias.fact_fulfillment FINAL
            WHERE job_status IN ('created', 'assembling', 'packed')
        """, {"h": 5, "w": 4, "x": 20, "y": 0}, decimals=0,
            description="Задания сборки/доставки, ещё не переданные курьеру."),

        timeseries_panel(6, "Утилизация по месяцам, %", f"""
            SELECT toDateTime(toStartOfMonth(occurred_date)) AS time,
                   round(100.0 * abs(sumIf(quantity, type = 'write_off'))
                         / nullIf(sumIf(quantity, type IN ('receipt', 'return')), 0), 2) AS "Утилизация, %"
            FROM ias.fact_inventory_movements FINAL
            WHERE {PERIOD_STOCK} AND {CATEGORY_FILTER}
            GROUP BY time
            ORDER BY time
        """, {"h": 9, "w": 12, "x": 0, "y": 5}, unit="percent",
            description="Доля списаний в поступлениях по месяцам (в единицах); фильтр по категории."),
        timeseries_panel(7, "SLA передачи курьеру по месяцам", f"""
            SELECT toDateTime(toStartOfMonth(paid_at)) AS time,
                   round(100.0 * avg(sla_2h_met), 1) AS "Доля SLA 2 ч, %",
                   round(avg(handover_minutes), 1) AS "Среднее время передачи, мин"
            FROM ias.v_fulfillment_sla
            WHERE paid_at >= now() - INTERVAL ${{days}} DAY AND handover_at IS NOT NULL
            GROUP BY time
            ORDER BY time
        """, {"h": 9, "w": 12, "x": 12, "y": 5}, unit="percent", decimals=1,
            description="Доля передач в пределах 2 ч после оплаты (левая ось) и среднее время передачи в минутах (правая ось).",
            overrides=[
                field_override("Доля SLA 2 ч, %", axis_placement="left", axis_label="%"),
                field_override("Среднее время передачи, мин", unit="none", axis_placement="right", axis_label="мин"),
            ]),

        timeseries_panel(8, "Закупки: план и факт, ₽", f"""
            SELECT toDateTime(toStartOfMonth(p.planned_at)) AS time,
                   round(sum(p.planned_qty * p.unit_cost), 2) AS "План, ₽",
                   round(sum(p.received_qty * p.unit_cost), 2) AS "Факт, ₽"
            FROM (SELECT * FROM ias.fact_purchases FINAL WHERE planned_at IS NOT NULL) AS p
            LEFT JOIN (SELECT material_id, category FROM ias.dim_material FINAL) AS m
                   ON m.material_id = p.material_id
            WHERE p.planned_at >= toDate(today() - INTERVAL ${{days}} DAY)
              AND ('${{category}}' = 'all' OR m.category = '${{category}}')
            GROUP BY time
            ORDER BY time
        """, {"h": 9, "w": 12, "x": 0, "y": 14}, unit="currencyRUB",
            description="Плановая стоимость закупок (planned_qty × unit_cost) и факт принятых партий (received_qty × unit_cost)."),
        pie_panel(9, "Статусы заданий сборки", """
            SELECT multiIf(
                       job_status = 'created', 'Создано',
                       job_status = 'assembling', 'Сборка',
                       job_status = 'packed', 'Упаковано',
                       job_status = 'handed_over', 'Передан курьеру',
                       job_status = 'delivered', 'Доставлен',
                       job_status = 'cancelled', 'Отменено',
                       job_status) AS "Статус задания",
                   count() AS "Заданий"
            FROM ias.fact_fulfillment FINAL
            GROUP BY job_status
            ORDER BY count() DESC
        """, {"h": 9, "w": 6, "x": 12, "y": 14},
            description="Распределение заданий по текущему статусу (created → assembling → packed → handed_over → delivered / cancelled)."),
        barchart_panel(10, "Причины списаний, ед.", f"""
            SELECT multiIf(
                       reason_code = 'expired', 'Истёк срок',
                       reason_code = 'damaged', 'Повреждено',
                       reason_code = 'quality', 'Брак / качество',
                       reason_code IS NULL OR reason_code = '', 'Не указана',
                       reason_code) AS "Причина",
                   round(abs(sum(quantity)), 1) AS "Списано, ед."
            FROM ias.fact_inventory_movements FINAL
            WHERE type = 'write_off' AND {PERIOD_STOCK} AND {CATEGORY_FILTER}
            GROUP BY reason_code
            ORDER BY sum(quantity) ASC
        """, {"h": 9, "w": 6, "x": 18, "y": 14}, decimals=1,
            description="Объём списаний по причинам: истёк срок, повреждено, брак/качество."),

        table_panel(11, "Истекающие партии (≤ 14 дней)", f"""
            SELECT material_name AS "Материал",
                   category AS "Категория",
                   batch_id AS "Партия",
                   formatDateTime(expires_at, '%Y-%m-%d %H:%i') AS "Годен до",
                   days_left AS "Дней осталось",
                   round(on_hand_qty, 0) AS "Остаток",
                   round(available_qty, 0) AS "Доступно"
            FROM ias.v_expiring_batches
            WHERE days_left BETWEEN -1 AND 14 AND on_hand_qty > 0 AND {CATEGORY_FILTER}
            ORDER BY days_left ASC
            LIMIT 50
        """, {"h": 9, "w": 14, "x": 0, "y": 23},
            description="Партии с остатком и сроком годности в ближайшие 14 дней (или только что истёкшие)."),
        barchart_panel(12, "ТОП-10 материалов по доступному остатку", f"""
            SELECT material_name AS "Материал", round(sum(available_qty), 0) AS "Доступно, ед."
            FROM ias.v_stock_by_material
            WHERE {CATEGORY_FILTER}
            GROUP BY material_name
            ORDER BY sum(available_qty) DESC
            LIMIT 10
        """, {"h": 9, "w": 10, "x": 14, "y": 23}, decimals=0,
            description="Доступный остаток = приход − расход − активные и подтверждённые резервы."),

        table_panel(13, "Свежесть ETL (журнал запусков)", """
            SELECT multiIf(source = 'sales', 'Продажи (sales)',
                           source = 'stock', 'Склад (stock)',
                           source = 'fulfillment', 'Исполнение (fulfillment)',
                           source) AS "Источник",
                   multiIf(entity = 'customers', 'Клиенты',
                           entity = 'products', 'Товары',
                           entity = 'orders', 'Заказы',
                           entity = 'materials', 'Материалы',
                           entity = 'batches', 'Партии',
                           entity = 'movements', 'Движения',
                           entity = 'reservations', 'Резервы',
                           entity = 'status-history', 'История статусов',
                           entity = 'jobs', 'Задания',
                           entity) AS "Сущность",
                   multiIf(last_status = 'ok', 'Успешно',
                           last_status = 'failed', 'Ошибка',
                           last_status = 'skipped_circuit_open', 'Пропущено (Circuit Breaker)',
                           last_status) AS "Статус",
                   formatDateTime(last_finished_at, '%Y-%m-%d %H:%i:%s') AS "Проверено",
                   if(is_stale = 1, 'Да', 'Нет') AS "Устарело",
                   formatDateTime(last_data_load_at, '%Y-%m-%d %H:%i') AS "Последняя загрузка данных",
                   last_data_rows AS "Строк загружено"
            FROM ias.v_etl_freshness
            ORDER BY source, entity
        """, {"h": 9, "w": 24, "x": 0, "y": 32},
            description="По каждой сущности: статус последнего цикла, отметка времени последней загрузки с данными "
                        "(rows_loaded > 0) и число строк. is_stale=1 — последний цикл завершился ошибкой или пропущен "
                        "из-за разомкнутого Circuit Breaker."),
    ]

    return {
        "uid": "ias-operations",
        "title": "Склад, закупки и исполнение",
        "description": "Дашборд 2 ИАС: утилизация, остатки, истекающие партии, план-факт закупок, SLA, свежесть ETL.",
        "tags": ["ias", "flower-shop", "operations"],
        "schemaVersion": 39,
        "version": 1,
        "editable": False,
        "timezone": "browser",
        "refresh": "1m",
        "time": {"from": "now-3y", "to": "now"},
        "templating": {"list": [var_days("1095"), var_category()]},
        "panels": panels,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    default_out = Path(__file__).resolve().parent.parent / "grafana" / "dashboards"
    parser.add_argument("--out-dir", default=str(default_out))
    args = parser.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, dash in (("executive.json", build_executive()), ("operations.json", build_operations())):
        (out / name).write_text(json.dumps(dash, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"written {out / name}: {len(dash['panels'])} panels")


if __name__ == "__main__":
    main()
