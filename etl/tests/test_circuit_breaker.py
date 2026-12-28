"""Unit-тесты Circuit Breaker: closed -> open -> half-open -> closed/open."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from etl.circuit_breaker import CLOSED, HALF_OPEN, OPEN, CircuitBreaker  # noqa: E402
from etl.errors import CircuitOpenError, PermanentHTTPError, TemporaryHTTPError  # noqa: E402


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_breaker(clock=None, **kwargs):
    events: list[tuple[str, str, str]] = []
    cb = CircuitBreaker(
        "test",
        failure_threshold=3,
        recovery_timeout=30.0,
        clock=clock or FakeClock(),
        on_state_change=lambda old, new, detail: events.append((old, new, detail)),
    )
    return cb, events


def fail(exc_type=TemporaryHTTPError):
    def _inner():
        if exc_type is TemporaryHTTPError:
            raise TemporaryHTTPError(503, body="unavailable")
        if exc_type is PermanentHTTPError:
            raise PermanentHTTPError(400, body="bad request")
        raise exc_type("boom")
    return _inner


def test_stays_closed_on_success():
    cb, events = make_breaker()
    assert cb.call(lambda: 42) == 42
    assert cb.state == CLOSED
    assert events == []


def test_opens_after_threshold_exhausted_cycles():
    clock = FakeClock()
    cb, events = make_breaker(clock)
    for i in range(3):
        with pytest.raises(TemporaryHTTPError):
            cb.call(fail())
        assert cb.state == (CLOSED if i < 2 else OPEN)
    assert cb.state == OPEN
    assert events[-1][:2] == (CLOSED, OPEN)

    # пока open — вызов не выполняется
    called = {"n": 0}

    def should_not_run():
        called["n"] += 1

    with pytest.raises(CircuitOpenError):
        cb.call(should_not_run)
    assert called["n"] == 0


def test_half_open_probe_success_closes():
    clock = FakeClock()
    cb, events = make_breaker(clock)
    for _ in range(3):
        with pytest.raises(TemporaryHTTPError):
            cb.call(fail())
    assert cb.state == OPEN

    clock.advance(30.0)
    assert cb.call(lambda: "ok") == "ok"
    assert cb.state == CLOSED
    assert cb.failures == 0
    assert (OPEN, HALF_OPEN) in [e[:2] for e in events]
    assert (HALF_OPEN, CLOSED) in [e[:2] for e in events]
    # после закрытия снова работает
    assert cb.call(lambda: 7) == 7


def test_half_open_probe_failure_reopens():
    clock = FakeClock()
    cb, events = make_breaker(clock)
    for _ in range(3):
        with pytest.raises(TemporaryHTTPError):
            cb.call(fail())
    clock.advance(30.0)
    with pytest.raises(TemporaryHTTPError):
        cb.call(fail())
    assert cb.state == OPEN
    assert events[-1][:2] == (HALF_OPEN, OPEN)

    # до истечения нового recovery_timeout снова отказ без вызова
    with pytest.raises(CircuitOpenError):
        cb.call(lambda: "nope")
    clock.advance(30.0)
    assert cb.call(lambda: "recovered") == "recovered"
    assert cb.state == CLOSED


def test_success_resets_failure_counter():
    cb, _ = make_breaker()
    with pytest.raises(TemporaryHTTPError):
        cb.call(fail())
    with pytest.raises(TemporaryHTTPError):
        cb.call(fail())
    assert cb.failures == 2
    assert cb.call(lambda: "ok") == "ok"
    assert cb.failures == 0
    assert cb.state == CLOSED
    for _ in range(2):
        with pytest.raises(TemporaryHTTPError):
            cb.call(fail())
    assert cb.state == CLOSED  # порог ещё не достигнут


def test_permanent_http_error_is_not_connectivity_failure():
    cb, _ = make_breaker()
    for _ in range(5):
        with pytest.raises(PermanentHTTPError):
            cb.call(fail(PermanentHTTPError))
    assert cb.state == CLOSED
    assert cb.failures == 0


def test_timeout_errors_count_as_connectivity_failure():
    cb, _ = make_breaker()
    for _ in range(3):
        with pytest.raises(httpx.ReadTimeout):
            cb.call(fail(httpx.ReadTimeout))
    assert cb.state == OPEN


def test_permanent_error_in_half_open_closes_breaker():
    """Ответ 4xx в half-open означает, что сервис жив (связность восстановлена)."""
    clock = FakeClock()
    cb, _ = make_breaker(clock)
    for _ in range(3):
        with pytest.raises(TemporaryHTTPError):
            cb.call(fail())
    clock.advance(30.0)
    with pytest.raises(PermanentHTTPError):
        cb.call(fail(PermanentHTTPError))
    assert cb.state == CLOSED
