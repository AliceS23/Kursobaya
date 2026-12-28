"""Исключения ETL-контура."""
from __future__ import annotations


class TemporaryHTTPError(Exception):
    """Временный сбой источника: 429/5xx, после исчерпания retry считается сбоем цикла."""

    def __init__(self, status: int, retry_after: float | None = None, body: str = "") -> None:
        super().__init__(f"temporary HTTP {status} (Retry-After={retry_after}): {body[:160]}")
        self.status = status
        self.retry_after = retry_after
        self.body = body


class PermanentHTTPError(Exception):
    """Не повторяемая ошибка запроса: 400/401/403/404 — требует исправления запроса или доступа."""

    def __init__(self, status: int, body: str = "") -> None:
        super().__init__(f"permanent HTTP {status}: {body[:160]}")
        self.status = status
        self.body = body


class CircuitOpenError(RuntimeError):
    """Circuit Breaker разомкнут: вызов не выполняется до истечения recovery_timeout."""

    def __init__(self, name: str, retry_in: float) -> None:
        super().__init__(f"circuit breaker '{name}' is OPEN (retry in {retry_in:.1f}s)")
        self.name = name
        self.retry_in = retry_in
