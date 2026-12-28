"""HTTP-клиент ETL: курсорная пагинация, retry через tenacity, интеграция с Circuit Breaker.

Правила отказоустойчивости (раздел 5.3 ПЗ):
- тайм-аут запроса 3 с;
- временные сбои: timeout, 429, 5xx — до 3 попыток с экспоненциальной задержкой,
  для 429 учитывается заголовок Retry-After;
- 400/401/403/404 не повторяются и не считаются сбоем связности;
- после 3 последовательных исчерпанных циклов Circuit Breaker размыкается на 30 с,
  затем half-open с одним пробным запросом.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt

from etl.circuit_breaker import CircuitBreaker
from etl.errors import CircuitOpenError, PermanentHTTPError, TemporaryHTTPError

logger = logging.getLogger("etl.http")

RETRYABLE = (TemporaryHTTPError, httpx.TimeoutException, httpx.TransportError)


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
        return max(0.0, min(seconds, 30.0))
    except ValueError:
        return None


def wait_strategy(retry_state) -> float:
    """Экспоненциальная задержка; для 429 с Retry-After — уважаем заголовок."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    if isinstance(exc, TemporaryHTTPError) and exc.retry_after is not None:
        return exc.retry_after
    return 0.5 * (2 ** (retry_state.attempt_number - 1))  # 0.5, 1.0, 2.0 с


def make_retrying(
    max_attempts: int = 3,
    *,
    sleep: Callable[[float], None] = time.sleep,
    wait: Callable[[Any], float] = wait_strategy,
) -> Retrying:
    return Retrying(
        sleep=sleep,
        stop=stop_after_attempt(max_attempts),
        wait=wait,
        retry=retry_if_exception_type(RETRYABLE),
        reraise=True,
    )


class ApiClient:
    """Клиент REST API через шлюз. Один breaker на источник (sales/stock/fulfillment)."""

    def __init__(
        self,
        base_url: str,
        *,
        breakers: dict[str, CircuitBreaker],
        timeout: float = 3.0,
        page_size: int = 100,
        max_attempts: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        self._breakers = breakers
        self.page_size = page_size
        self.max_attempts = max_attempts
        self._sleep = sleep
        self.max_pages = 2000

    def close(self) -> None:
        self._client.close()

    # -- один HTTP-запрос с классификацией ошибок -------------------------------
    def _request_once(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            resp = self._client.get(path, params=params)
        except httpx.TimeoutException:
            raise
        except httpx.TransportError:
            raise
        if resp.status_code == 429 or resp.status_code >= 500:
            raise TemporaryHTTPError(resp.status_code,
                                     _parse_retry_after(resp.headers.get("Retry-After")),
                                     resp.text)
        if resp.status_code >= 400:
            raise PermanentHTTPError(resp.status_code, resp.text)
        return resp.json()

    def _request_with_retry(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        retrying = make_retrying(self.max_attempts, sleep=self._sleep)
        return retrying(self._request_once, path, params)

    # -- страница списка ----------------------------------------------------------
    def fetch_page(self, source: str, path: str, params: dict[str, Any]) -> dict[str, Any]:
        breaker = self._breakers[source]
        return breaker.call(self._request_with_retry, path, params)

    # -- все страницы с курсором --------------------------------------------------
    def fetch_paginated(
        self,
        source: str,
        path: str,
        *,
        updated_since: str | None = None,
        until: str | None = None,
        page_size: int | None = None,
        on_page: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> list[dict[str, Any]]:
        limit = page_size or self.page_size
        params: dict[str, Any] = {"limit": limit}
        if updated_since:
            params["updated_since"] = updated_since
        if until:
            params["until"] = until

        items: list[dict[str, Any]] = []
        cursor: str | None = None
        pages = 0
        while True:
            page_params = dict(params)
            if cursor:
                page_params["cursor"] = cursor
            page = self.fetch_page(source, path, page_params)
            batch = page.get("items") or []
            items.extend(batch)
            if on_page is not None:
                on_page(batch)
            pages += 1
            cursor = page.get("next_cursor")
            if not cursor:
                break
            if pages >= self.max_pages:
                raise RuntimeError(f"pagination limit exceeded for {path}")
        logger.debug("fetched %s %s: %d rows in %d pages", source, path, len(items), pages)
        return items

    @staticmethod
    def is_circuit_open(exc: BaseException) -> bool:
        return isinstance(exc, CircuitOpenError)
