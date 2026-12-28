"""Обёртка над ClickHouse для ETL: схема, вставки, чекпоинты, журнал запусков."""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Sequence

import clickhouse_connect
import pandas as pd

from etl import schema

logger = logging.getLogger("etl.ch")


def _normalize(value: Any) -> Any:
    if value is None:
        return None
    if value is pd.NaT or value is pd.NA:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.to_pydatetime()
    if isinstance(value, pd.Timedelta):
        return None
    if hasattr(value, "item"):  # numpy scalar
        try:
            return value.item()
        except (ValueError, AttributeError):
            return value
    return value


def df_to_rows(df: pd.DataFrame, columns: Sequence[str]) -> list[tuple]:
    if df.empty:
        return []
    rows = []
    for rec in df[list(columns)].itertuples(index=False, name=None):
        rows.append(tuple(_normalize(v) for v in rec))
    return rows


class ClickHouseStore:
    def __init__(self, host: str, port: int, user: str, password: str, database: str) -> None:
        self.database = database
        self._client = clickhouse_connect.get_client(
            host=host, port=port, username=user, password=password, database=database,
            connect_timeout=10, send_receive_timeout=60,
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:  # noqa: BLE001
            pass

    # -- DDL ---------------------------------------------------------------------
    def ensure_schema(self) -> None:
        for ddl in schema.ALL_TABLES:
            self._client.command(ddl)
        for ddl in schema.VIEWS:
            self._client.command(ddl)

    # -- вставка -----------------------------------------------------------------
    def insert_df(self, table: str, df: pd.DataFrame, columns: Sequence[str]) -> int:
        rows = df_to_rows(df, columns)
        if not rows:
            return 0
        self._client.insert(f"{self.database}.{table}", rows, column_names=list(columns))
        return len(rows)

    # -- запросы -----------------------------------------------------------------
    def query_rows(self, sql: str, parameters: dict[str, Any] | None = None) -> list[tuple]:
        return list(self._client.query(sql, parameters=parameters or {}).result_rows)

    def scalar(self, sql: str, parameters: dict[str, Any] | None = None) -> Any:
        rows = self.query_rows(sql, parameters)
        if not rows:
            return None
        return rows[0][0]

    # -- чекпоинты ---------------------------------------------------------------
    def get_checkpoint(self, source: str, entity: str) -> datetime | None:
        value = self.scalar(
            f"SELECT checkpoint FROM {self.database}.etl_state FINAL "
            "WHERE source = {source:String} AND entity = {entity:String}",
            {"source": source, "entity": entity},
        )
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def set_checkpoint(self, source: str, entity: str, checkpoint: datetime) -> None:
        now = datetime.now(timezone.utc)
        self._client.insert(
            f"{self.database}.etl_state",
            [(source, entity, checkpoint, now)],
            column_names=["source", "entity", "checkpoint", "updated_at"],
        )

    # -- журнал ------------------------------------------------------------------
    def log_run(
        self,
        *,
        run_id: str,
        source: str,
        entity: str,
        started_at: datetime,
        finished_at: datetime,
        status: str,
        rows_fetched: int,
        rows_loaded: int,
        detail: str | None = None,
    ) -> None:
        self._client.insert(
            f"{self.database}.etl_run_log",
            [(run_id, source, entity, started_at, finished_at, status, rows_fetched, rows_loaded, detail)],
            column_names=["run_id", "source", "entity", "started_at", "finished_at", "status",
                          "rows_fetched", "rows_loaded", "detail"],
        )

    def log_cb_event(self, source: str, event: str, detail: str) -> None:
        self._client.insert(
            f"{self.database}.etl_cb_events",
            [(datetime.now(timezone.utc), source, event, detail)],
            column_names=["ts", "source", "event", "detail"],
        )
