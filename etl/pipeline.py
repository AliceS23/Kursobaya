"""Оркестратор ETL: источник (REST API шлюза) -> pandas -> ClickHouse.

Каждая сущность источника синхронизируется инкрементально по updated_at:
чекпоинт хранится в ias.etl_state, граница выгрузки `until` фиксируется на запуск.
При недоступности источника сохраняется прежний чекпоинт, сбой пишется в
ias.etl_run_log (витрина ias.v_etl_freshness показывает is_stale=1).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

import pandas as pd

from etl import transform as tr
from etl.ch import ClickHouseStore
from etl.circuit_breaker import CircuitBreaker
from etl.config import EtlSettings
from etl.errors import CircuitOpenError
from etl.http import ApiClient

logger = logging.getLogger("etl.pipeline")

DIM_DATE_COLS = ["date", "year", "month", "day", "weekday", "is_weekend", "season", "updated_at"]
DIM_CHANNEL_COLS = ["channel", "channel_title", "updated_at"]
DIM_CUSTOMER_COLS = ["customer_key", "segment", "created_at", "updated_at"]
DIM_PRODUCT_COLS = ["product_id", "name", "category", "season", "price", "template_id", "updated_at"]
DIM_MATERIAL_COLS = ["material_id", "name", "unit", "category", "updated_at"]
DIM_SUPPLIER_COLS = ["supplier_name", "updated_at"]
DIM_BATCH_COLS = ["batch_id", "material_id", "supplier_ref", "purchase_ref", "planned_qty", "planned_at",
                  "unit_cost", "received_at", "expires_at", "quality_status", "location", "updated_at"]
DIM_ORDER_COLS = ["order_id", "customer_key", "channel", "order_date", "order_status", "paid_at",
                  "refund_at", "total_amount", "created_at", "nps_score", "feedback_at", "updated_at"]
FACT_SALES_COLS = ["order_item_id", "order_id", "product_id", "customer_key", "channel", "order_date",
                   "created_at", "paid_at", "refund_at", "order_status", "quantity", "unit_price",
                   "discount_amount", "line_amount", "order_total_amount", "updated_at"]
FACT_MOVEMENTS_COLS = ["movement_id", "batch_id", "material_id", "category", "type", "quantity",
                       "reason_code", "occurred_at", "occurred_date", "updated_at"]
FACT_RESERVATIONS_COLS = ["reservation_id", "batch_id", "order_id", "quantity", "status",
                          "expires_at", "updated_at"]
FACT_PURCHASES_COLS = ["batch_id", "material_id", "supplier_ref", "purchase_ref", "planned_qty",
                       "planned_at", "unit_cost", "received_at", "expires_at", "quality_status",
                       "received_qty", "written_off_qty", "updated_at"]
FACT_FULFILLMENT_COLS = ["order_id", "job_id", "job_status", "job_created_at", "assembled_at",
                         "packed_at", "handover_at", "delivered_at", "courier_type", "courier_ref",
                         "route_ref", "updated_at"]
FACT_HISTORY_COLS = ["history_id", "job_id", "status", "changed_at", "updated_at"]
FACT_NPS_COLS = ["order_id", "nps_score", "feedback_at", "channel", "customer_key", "order_date",
                 "updated_at"]

BATCH_ROW_FIELDS = ["batch_id", "material_id", "supplier_ref", "purchase_ref", "planned_qty",
                    "planned_at", "unit_cost", "received_at", "expires_at", "quality_status",
                    "updated_at"]


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


class Pipeline:
    def __init__(
        self,
        settings: EtlSettings,
        store: ClickHouseStore | None = None,
        api: ApiClient | None = None,
    ) -> None:
        self.settings = settings
        self.store = store or ClickHouseStore(
            settings.clickhouse_host, settings.clickhouse_port, settings.clickhouse_user,
            settings.clickhouse_password, settings.clickhouse_database,
        )
        self.breakers: dict[str, CircuitBreaker] = {
            source: CircuitBreaker(
                source,
                failure_threshold=settings.cb_failure_threshold,
                recovery_timeout=settings.cb_recovery_timeout,
                on_state_change=self._on_cb_state_change,
            )
            for source in ("sales", "stock", "fulfillment")
        }
        self.api = api or ApiClient(
            settings.gateway_url,
            breakers=self.breakers,
            timeout=settings.request_timeout,
            page_size=settings.page_size,
            max_attempts=settings.max_attempts,
        )
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.api.close()
        finally:
            self.store.close()

    # -- Circuit Breaker ---------------------------------------------------------
    def _on_cb_state_change(self, old: str, new: str, detail: str) -> None:
        logger.warning("circuit breaker: %s -> %s (%s)", old, new, detail)
        try:
            self.store.log_cb_event(self._current_source or "unknown", f"{old}->{new}", detail)
        except Exception:  # noqa: BLE001 - журнал не должен ронять ETL
            logger.exception("failed to log breaker event")

    _current_source: str | None = None

    # -- запуск сущности -----------------------------------------------------------
    def _run_entity(
        self,
        source: str,
        entity: str,
        path: str,
        until: datetime,
        run_id: str,
        loader: Callable[[list[dict]], tuple[int, str | None]],
    ) -> dict[str, Any]:
        started = datetime.now(timezone.utc)
        self._entity = entity
        self._current_source = source
        status = "ok"
        fetched = 0
        loaded = 0
        detail: str | None = None
        try:
            cp = self.store.get_checkpoint(source, entity)
            rows = self.api.fetch_paginated(
                source, path,
                updated_since=cp.isoformat() if cp else None,
                until=until.isoformat(),
            )
            fetched = len(rows)
            loaded, detail = loader(rows)
            # чекпоинт двигаем только после успешной загрузки ВСЕХ целевых таблиц сущности
            if rows:
                max_updated = max(_parse_iso(r["updated_at"]) for r in rows)
                new_cp = max(cp, max_updated) if cp else max_updated
                self.store.set_checkpoint(source, entity, new_cp)
            elif cp is None:
                self.store.set_checkpoint(source, entity, until)
        except CircuitOpenError as exc:
            status = "skipped_circuit_open"
            detail = str(exc)
            logger.warning("%s.%s skipped: %s", source, entity, detail)
        except Exception as exc:  # noqa: BLE001 - фиксируем сбой и идём дальше
            status = "failed"
            detail = f"{type(exc).__name__}: {exc}"
            logger.exception("%s.%s FAILED: %s", source, entity, detail)
        finished = datetime.now(timezone.utc)
        try:
            self.store.log_run(
                run_id=run_id, source=source, entity=entity, started_at=started,
                finished_at=finished, status=status, rows_fetched=fetched,
                rows_loaded=loaded, detail=detail,
            )
        except Exception:  # noqa: BLE001
            logger.exception("failed to write etl_run_log")
        result = {"source": source, "entity": entity, "status": status,
                  "rows_fetched": fetched, "rows_loaded": loaded, "detail": detail}
        log = logger.info if status == "ok" else logger.warning
        log("etl %s.%s: %s (fetched=%d loaded=%d) %s", source, entity, status, fetched, loaded,
            detail or "")
        return result

    # -- загрузчики сущностей ----------------------------------------------------------
    def _load_customers(self, rows: list[dict]) -> tuple[int, str | None]:
        df = tr.build_dim_customer(rows)
        return self.store.insert_df("dim_customer", df, DIM_CUSTOMER_COLS), None

    def _load_products(self, rows: list[dict]) -> tuple[int, str | None]:
        df = tr.build_dim_product(rows)
        return self.store.insert_df("dim_product", df, DIM_PRODUCT_COLS), None

    def _load_orders(self, rows: list[dict]) -> tuple[int, str | None]:
        dim = tr.build_dim_order(rows)
        fact = tr.build_fact_sales(rows)
        nps = tr.build_fact_nps(rows)
        n1 = self.store.insert_df("dim_order", dim, DIM_ORDER_COLS)
        n2 = self.store.insert_df("fact_sales", fact, FACT_SALES_COLS)
        n3 = self.store.insert_df("fact_nps", nps, FACT_NPS_COLS)
        return n1 + n2 + n3, f"dim_order={n1}, fact_sales={n2}, fact_nps={n3}"

    def _load_materials(self, rows: list[dict]) -> tuple[int, str | None]:
        df = tr.build_dim_material(rows)
        return self.store.insert_df("dim_material", df, DIM_MATERIAL_COLS), None

    def _load_batches(self, rows: list[dict]) -> tuple[int, str | None]:
        dim_batch = tr.build_dim_batch(rows)
        dim_supplier = tr.build_dim_supplier(rows)
        n1 = self.store.insert_df("dim_batch", dim_batch, DIM_BATCH_COLS)
        n2 = self.store.insert_df("dim_supplier", dim_supplier, DIM_SUPPLIER_COLS)
        batch_ids = [int(b["batch_id"]) for b in rows]
        n3 = self._refresh_purchases(batch_ids)
        return n1 + n2 + n3, f"dim_batch={n1}, dim_supplier={n2}, fact_purchases={n3}"

    def _load_movements(self, rows: list[dict]) -> tuple[int, str | None]:
        batch_ids = sorted({int(m["batch_id"]) for m in rows})
        batch_material: dict[int, tuple[int, str]] = {}
        if batch_ids:
            mapping = self.store.query_rows(
                """
                SELECT b.batch_id AS batch_id, b.material_id AS material_id,
                       if(m.category = '', 'unknown', m.category) AS category
                FROM (SELECT batch_id, material_id FROM ias.dim_batch FINAL
                      WHERE batch_id IN {ids:Array(UInt32)}) AS b
                LEFT JOIN (SELECT material_id, category FROM ias.dim_material FINAL) AS m
                       ON m.material_id = b.material_id
                """,
                {"ids": batch_ids},
            )
            for bid, mid, cat in mapping:
                batch_material[int(bid)] = (int(mid), str(cat))
        df = tr.build_fact_inventory_movements(rows, batch_material)
        n = self.store.insert_df("fact_inventory_movements", df, FACT_MOVEMENTS_COLS)
        n2 = self._refresh_purchases(batch_ids)
        return n + n2, f"fact_inventory_movements={n}, fact_purchases_refresh={n2}"

    def _refresh_purchases(self, batch_ids: list[int]) -> int:
        """Пересчитать план-факт закупок по партиям из актуальных dim_batch + движений."""
        if not batch_ids:
            return 0
        ids = sorted(set(int(b) for b in batch_ids))
        batch_rows = self.store.query_rows(
            """
            SELECT batch_id, material_id, supplier_ref, purchase_ref, planned_qty, planned_at,
                   unit_cost, received_at, expires_at, quality_status, updated_at
            FROM ias.dim_batch FINAL
            WHERE batch_id IN {ids:Array(UInt32)}
            """,
            {"ids": ids},
        )
        batches = [dict(zip(BATCH_ROW_FIELDS, row)) for row in batch_rows]
        if not batches:
            return 0
        stats_rows = self.store.query_rows(
            """
            SELECT batch_id,
                   sumIf(quantity, type = 'receipt') AS received_qty,
                   abs(sumIf(quantity, type = 'write_off')) AS written_off_qty
            FROM ias.fact_inventory_movements FINAL
            WHERE batch_id IN {ids:Array(UInt32)}
            GROUP BY batch_id
            """,
            {"ids": ids},
        )
        stats: dict[int, tuple[Decimal, Decimal]] = {
            int(bid): (Decimal(str(rq)), Decimal(str(wo)))
            for bid, rq, wo in stats_rows
        }
        df = tr.build_fact_purchases(batches, stats)
        return self.store.insert_df("fact_purchases", df, FACT_PURCHASES_COLS)

    def _load_reservations(self, rows: list[dict]) -> tuple[int, str | None]:
        df = tr.build_fact_reservations(rows)
        return self.store.insert_df("fact_reservations", df, FACT_RESERVATIONS_COLS), None

    def _load_status_history(self, rows: list[dict]) -> tuple[int, str | None]:
        df = tr.build_fact_status_history(rows)
        return self.store.insert_df("fact_fulfillment_status_history", df, FACT_HISTORY_COLS), None

    def _load_jobs(self, rows: list[dict]) -> tuple[int, str | None]:
        job_ids = sorted({int(j["job_id"]) for j in rows})
        created_map: dict[int, Any] = {}
        if job_ids:
            lookup = self.store.query_rows(
                """
                SELECT job_id, min(changed_at) AS first_changed
                FROM ias.fact_fulfillment_status_history FINAL
                WHERE job_id IN {ids:Array(UInt32)}
                GROUP BY job_id
                """,
                {"ids": job_ids},
            )
            created_map = {int(jid): first for jid, first in lookup}
        df = tr.build_fact_fulfillment(rows, created_map)
        return self.store.insert_df("fact_fulfillment", df, FACT_FULFILLMENT_COLS), None

    # -- измерения, не зависящие от API -------------------------------------------------
    def _refresh_dim_date(self) -> None:
        min_date = self.store.scalar("SELECT min(order_date) FROM ias.dim_order FINAL")
        if min_date is None:
            return
        if isinstance(min_date, datetime):
            min_date = min_date.date()
        end = datetime.now(timezone.utc).date() + timedelta(days=30)
        expected = (end - min_date).days + 1
        current = int(self.store.scalar("SELECT count() FROM ias.dim_date FINAL") or 0)
        if current >= expected:
            return
        df = tr.build_dim_date(min_date, end)
        n = self.store.insert_df("dim_date", df, DIM_DATE_COLS)
        logger.info("dim_date refreshed: %d rows (%s..%s)", n, min_date, end)

    def _refresh_dim_channel(self) -> None:
        current = int(self.store.scalar("SELECT count() FROM ias.dim_channel FINAL") or 0)
        if current >= len(tr.CHANNEL_TITLES):
            return
        df = tr.build_dim_channel()
        self.store.insert_df("dim_channel", df, DIM_CHANNEL_COLS)

    # -- полный цикл -----------------------------------------------------------------
    def run_cycle(self) -> dict[str, Any]:
        self.store.ensure_schema()
        until = datetime.now(timezone.utc)
        run_id = until.strftime("%Y%m%dT%H%M%S%fZ")
        results: list[dict[str, Any]] = []

        # sales
        results.append(self._run_entity("sales", "customers", "/api/v1/sales/customers", until, run_id,
                                        self._load_customers))
        results.append(self._run_entity("sales", "products", "/api/v1/sales/products", until, run_id,
                                        self._load_products))
        results.append(self._run_entity("sales", "orders", "/api/v1/sales/orders", until, run_id,
                                        self._load_orders))
        # stock
        results.append(self._run_entity("stock", "materials", "/api/v1/stock/materials", until, run_id,
                                        self._load_materials))
        results.append(self._run_entity("stock", "batches", "/api/v1/stock/batches", until, run_id,
                                        self._load_batches))
        results.append(self._run_entity("stock", "movements", "/api/v1/stock/movements", until, run_id,
                                        self._load_movements))
        results.append(self._run_entity("stock", "reservations", "/api/v1/stock/reservations", until, run_id,
                                        self._load_reservations))
        # fulfillment (сначала история статусов — из неё берётся job_created_at)
        results.append(self._run_entity("fulfillment", "status-history",
                                        "/api/v1/fulfillment/status-history", until, run_id,
                                        self._load_status_history))
        results.append(self._run_entity("fulfillment", "jobs", "/api/v1/fulfillment/jobs", until, run_id,
                                        self._load_jobs))

        self._refresh_dim_channel()
        self._refresh_dim_date()

        summary = {
            "run_id": run_id,
            "until": until.isoformat(),
            "results": results,
            "ok": sum(1 for r in results if r["status"] == "ok"),
            "failed": sum(1 for r in results if r["status"] not in ("ok",)),
        }
        logger.info("run %s finished: %d ok, %d not ok", run_id, summary["ok"], summary["failed"])
        return summary
