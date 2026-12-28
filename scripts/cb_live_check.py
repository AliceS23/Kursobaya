#!/usr/bin/env python3
"""Живая проверка Circuit Breaker: несколько циклов ETL в одном процессе.

Запускается внутри контейнера etl (там есть network к gateway/clickhouse):
    docker exec -e CB_FAILURE_THRESHOLD=3 -e CB_RECOVERY_TIMEOUT=8 -e CB_N_CYCLES=8 \
        -e CB_CYCLE_SLEEP=3 flower-etl python /app/scripts/cb_live_check.py

Пока скрипт идёт, на хосте останавливается один источник (например, sales):
    docker stop flower-sales
    docker exec ... python /app/scripts/cb_live_check.py &
    sleep 12          # источник должен быть недоступен весь первый цикл (~6.5 с),
                      # иначе успешный запрос сбросит счётчик сбоев
    docker start flower-sales
    wait

Дополнительно: CB_PRINT=table (по умолчанию) печатает компактную таблицу по циклам,
CB_PRINT=json — построчный JSON (для машинной обработки).

Ожидаемое поведение по циклам:
  1) первые 3 цикла: sales падает (retry исчерпан) -> breaker closed -> open;
  2) следующие циклы, пока sales остановлен: sales пропускается (skipped_circuit_open),
     stock и fulfillment продолжают загружаться;
  3) после recovery_timeout и возврата sales: half-open -> пробный запрос успешен -> closed.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time

from etl.config import EtlSettings
from etl.pipeline import Pipeline


def _compress(statuses: list[str]) -> str:
    """['ok','ok','failed'] -> 'ok x2, failed' (в порядке появления)."""
    out: list[str] = []
    for st in statuses:
        if out and out[-1][0] == st:
            out[-1] = (st, out[-1][1] + 1)
        else:
            out.append((st, 1))
    return ", ".join(f"{s} x{n}" if n > 1 else s for s, n in out)


def _print_table_header() -> None:
    print()
    print(f"{'цикл':<5}{'breaker':<10}{'sales':<33}{'stock':<8}{'fulfill':<10}{'ok/не ok'}")
    print("-" * 70)


def _print_table_row(c: dict) -> None:
    print(f"{c['cycle']:<5}{c['breakers']['sales']:<10}{_compress(c['sales']):<33}"
          f"{_compress(c['stock']):<8}"
          f"{_compress(c['fulfillment']):<10}{c['ok']}/{c['not_ok']}")


def main() -> int:
    base = EtlSettings.from_env()
    n_cycles = int(os.getenv("CB_N_CYCLES", "8"))
    sleep_s = float(os.getenv("CB_CYCLE_SLEEP", "3"))
    mode = os.getenv("CB_PRINT", "table").lower()
    if mode != "json":
        # в табличном режиме не печатаем traceback каждого сбоя — все статусы уже в таблице
        logging.disable(logging.CRITICAL)
    settings = EtlSettings(
        **{**base.__dict__,
           "cb_failure_threshold": int(os.getenv("CB_FAILURE_THRESHOLD", "3")),
           "cb_recovery_timeout": float(os.getenv("CB_RECOVERY_TIMEOUT", "8"))}
    )
    pipeline = Pipeline(settings)
    states_history = []
    if mode != "json":
        _print_table_header()
    try:
        for i in range(1, n_cycles + 1):
            summary = pipeline.run_cycle()
            states = {src: cb.state for src, cb in pipeline.breakers.items()}
            states_history.append(states)
            per_source = {}
            for r in summary["results"]:
                per_source.setdefault(r["source"], []).append(r["status"])
            line = {
                "cycle": i,
                "breakers": states,
                "ok": summary["ok"],
                "not_ok": summary["failed"],
                "sales": per_source.get("sales"),
                "stock": per_source.get("stock"),
                "fulfillment": per_source.get("fulfillment"),
            }
            if mode == "json":
                print("CB_CYCLE " + json.dumps(line, ensure_ascii=False), flush=True)
            else:
                _print_table_row(line)
                sys.stdout.flush()
            if i < n_cycles:
                time.sleep(sleep_s)
    finally:
        pipeline.close()
    if mode == "json":
        print("CB_HISTORY " + json.dumps(states_history, ensure_ascii=False), flush=True)
    else:
        print()
        print("История состояний breaker-а по циклам: " +
              " -> ".join(f"{i}:{st['sales']}" for i, st in enumerate(states_history, 1)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
