"""Unit-тесты HTTP-клиента ETL: retry, Retry-After, пагинация, постоянные ошибки."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from etl.circuit_breaker import CLOSED, OPEN, CircuitBreaker  # noqa: E402
from etl.errors import CircuitOpenError, PermanentHTTPError, TemporaryHTTPError  # noqa: E402
from etl.http import ApiClient  # noqa: E402


def make_client(handler, *, max_attempts=3, sleep=None):
    clock = {"t": 0.0}
    slept: list[float] = []

    def fake_sleep(x):
        slept.append(x)
        clock["t"] += x

    breakers = {
        "sales": CircuitBreaker("sales", failure_threshold=3, recovery_timeout=30.0,
                                clock=lambda: clock["t"]),
        "stock": CircuitBreaker("stock", failure_threshold=3, recovery_timeout=30.0,
                                clock=lambda: clock["t"]),
        "fulfillment": CircuitBreaker("fulfillment", failure_threshold=3, recovery_timeout=30.0,
                                      clock=lambda: clock["t"]),
    }
    api = ApiClient("http://gateway", breakers=breakers, timeout=3.0, page_size=2,
                    max_attempts=max_attempts, transport=httpx.MockTransport(handler),
                    sleep=sleep or fake_sleep)
    return api, breakers, slept, clock


def test_retry_on_503_then_success():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(200, json={"items": [{"x": 1}], "next_cursor": None})

    api, breakers, slept, _ = make_client(handler)
    page = api.fetch_page("sales", "/api/v1/sales/products", {"limit": 2})
    assert page["items"] == [{"x": 1}]
    assert calls["n"] == 3
    assert slept == [0.5, 1.0]  # экспоненциальная задержка
    assert breakers["sales"].state == CLOSED


def test_retry_after_header_is_respected_for_429():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, text="slow down")
        return httpx.Response(200, json={"items": [], "next_cursor": None})

    api, _, slept, _ = make_client(handler)
    api.fetch_page("sales", "/x", {})
    assert calls["n"] == 2
    assert slept == [2.0]


def test_400_is_not_retried_and_propagates():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(400, text="bad request")

    api, breakers, slept, _ = make_client(handler)
    with pytest.raises(PermanentHTTPError) as info:
        api.fetch_page("sales", "/x", {})
    assert info.value.status == 400
    assert calls["n"] == 1
    assert slept == []
    assert breakers["sales"].state == CLOSED


def test_401_and_403_not_retried():
    for status in (401, 403):
        calls = {"n": 0}

        def handler(request, status=status):
            calls["n"] += 1
            return httpx.Response(status, text="denied")

        api, _, slept, _ = make_client(handler)
        with pytest.raises(PermanentHTTPError) as info:
            api.fetch_page("sales", "/x", {})
        assert info.value.status == status
        assert calls["n"] == 1
        assert slept == []


def test_timeout_retried_three_times_then_breaker_opens():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ReadTimeout("timeout")

    api, breakers, slept, _ = make_client(handler)
    with pytest.raises(httpx.ReadTimeout):
        api.fetch_page("sales", "/x", {})
    assert calls["n"] == 3
    assert slept == [0.5, 1.0]

    # 3 исчерпанных цикла -> open
    for _ in range(2):
        api._sleep = lambda x: None
        with pytest.raises(httpx.ReadTimeout):
            api.fetch_page("sales", "/x", {})
    assert breakers["sales"].state == OPEN
    with pytest.raises(CircuitOpenError):
        api.fetch_page("sales", "/x", {})


def test_pagination_collects_all_pages_with_cursor():
    pages = {
        None: {"items": [{"id": 1}, {"id": 2}], "next_cursor": "c1"},
        "c1": {"items": [{"id": 3}, {"id": 4}], "next_cursor": "c2"},
        "c2": {"items": [{"id": 5}], "next_cursor": None},
    }
    seen_params = []

    def handler(request):
        c = request.url.params.get("cursor")
        seen_params.append(dict(request.url.params))
        return httpx.Response(200, json=pages[c])

    api, _, _, _ = make_client(handler)
    items = api.fetch_paginated("sales", "/api/v1/sales/orders", updated_since="2026-01-01T00:00:00+00:00",
                                until="2026-12-27T00:00:00+00:00", page_size=2)
    assert [i["id"] for i in items] == [1, 2, 3, 4, 5]
    assert len(seen_params) == 3
    assert seen_params[0]["limit"] == "2"
    assert seen_params[0]["updated_since"] == "2026-01-01T00:00:00+00:00"
    assert seen_params[0]["until"] == "2026-12-27T00:00:00+00:00"
    assert "cursor" not in seen_params[0]
    assert seen_params[1]["cursor"] == "c1"
    assert seen_params[2]["cursor"] == "c2"
