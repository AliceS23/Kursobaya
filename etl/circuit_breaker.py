"""Собственная реализация Circuit Breaker (closed -> open -> half-open -> closed).

Считает «исчерпанные циклы»: один цикл — это вызов обёрнутой операции (в ETL это
полная последовательность retry из tenacity для одного HTTP-запроса). После
failure_threshold последовательных сбоев связности переходит в open на
recovery_timeout секунд, затем пропускает один пробный запрос (half-open):
успех -> closed, сбой -> снова open.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import httpx

from etl.errors import CircuitOpenError, PermanentHTTPError, TemporaryHTTPError

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half_open"


def is_connectivity_error(exc: BaseException) -> bool:
    """Ошибки связности, учитываемые breaker-ом. PermanentHTTPError — ответ получен, сервис жив."""
    if isinstance(exc, PermanentHTTPError):
        return False
    return isinstance(exc, (TemporaryHTTPError, httpx.TimeoutException, httpx.TransportError,
                            TimeoutError, ConnectionError))


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        on_state_change: Callable[[str, str, str], None] | None = None,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._clock = clock
        self._on_state_change = on_state_change
        self._state = CLOSED
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    @property
    def state(self) -> str:
        return self._state

    @property
    def failures(self) -> int:
        return self._failures

    def _set_state(self, new_state: str, detail: str) -> None:
        if new_state != self._state:
            old = self._state
            self._state = new_state
            if self._on_state_change is not None:
                self._on_state_change(old, new_state, detail)

    def _open(self, now: float, detail: str) -> None:
        self._opened_at = now
        self._probe_in_flight = False
        self._set_state(OPEN, detail)

    def _close(self, detail: str) -> None:
        self._failures = 0
        self._opened_at = None
        self._probe_in_flight = False
        self._set_state(CLOSED, detail)

    def call(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        now = self._clock()
        if self._state == OPEN:
            elapsed = now - (self._opened_at or now)
            if elapsed < self.recovery_timeout:
                raise CircuitOpenError(self.name, self.recovery_timeout - elapsed)
            self._set_state(HALF_OPEN, f"recovery_timeout={self.recovery_timeout}s elapsed, probe allowed")
            self._probe_in_flight = False

        if self._state == HALF_OPEN:
            if self._probe_in_flight:
                raise CircuitOpenError(self.name, self.recovery_timeout)
            self._probe_in_flight = True

        try:
            result = func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - классифицируем ниже
            if is_connectivity_error(exc):
                # окно recovery_timeout отсчитываем от момента фиксации сбоя (конец вызова),
                # а не от его начала — иначе на время retry окно «убегает»
                failed_at = self._clock()
                if self._state == HALF_OPEN:
                    self._open(failed_at, f"probe failed: {type(exc).__name__}")
                else:
                    self._failures += 1
                    if self._failures >= self.failure_threshold:
                        self._open(failed_at, f"{self._failures} consecutive exhausted cycles")
            else:
                # сервис ответил (например, 400/401/403) — связность есть
                if self._state == HALF_OPEN:
                    self._close("probe got HTTP response, considered reachable")
            raise
        else:
            if self._state == HALF_OPEN:
                self._close("probe succeeded")
            elif self._state == CLOSED:
                self._failures = 0
            return result
        finally:
            if self._state != HALF_OPEN:
                self._probe_in_flight = False
