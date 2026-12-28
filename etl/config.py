"""Настройки ETL-контура (переменные окружения)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class EtlSettings:
    gateway_url: str = "http://gateway"
    clickhouse_host: str = "clickhouse"
    clickhouse_port: int = 8123
    clickhouse_user: str = "etl_user"
    clickhouse_password: str = ""
    clickhouse_database: str = "ias"
    page_size: int = 100
    request_timeout: float = 3.0
    max_attempts: int = 3
    cb_failure_threshold: int = 3
    cb_recovery_timeout: float = 30.0
    interval_seconds: int = 120

    @classmethod
    def from_env(cls) -> "EtlSettings":
        return cls(
            gateway_url=os.getenv("GATEWAY_URL", cls.gateway_url),
            clickhouse_host=os.getenv("CLICKHOUSE_HOST", cls.clickhouse_host),
            clickhouse_port=int(os.getenv("CLICKHOUSE_PORT", str(cls.clickhouse_port))),
            clickhouse_user=os.getenv("CLICKHOUSE_USER", cls.clickhouse_user),
            clickhouse_password=os.getenv("CLICKHOUSE_PASSWORD", cls.clickhouse_password),
            clickhouse_database=os.getenv("CLICKHOUSE_DATABASE", cls.clickhouse_database),
            page_size=int(os.getenv("ETL_PAGE_SIZE", str(cls.page_size))),
            request_timeout=float(os.getenv("ETL_REQUEST_TIMEOUT", str(cls.request_timeout))),
            max_attempts=int(os.getenv("ETL_MAX_ATTEMPTS", str(cls.max_attempts))),
            cb_failure_threshold=int(os.getenv("CB_FAILURE_THRESHOLD", str(cls.cb_failure_threshold))),
            cb_recovery_timeout=float(os.getenv("CB_RECOVERY_TIMEOUT", str(cls.cb_recovery_timeout))),
            interval_seconds=int(os.getenv("ETL_INTERVAL_SECONDS", str(cls.interval_seconds))),
        )
