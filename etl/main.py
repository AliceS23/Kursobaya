"""Точка входа ETL-контура.

Запуск:
    python -m etl.main --once      # один цикл загрузки и выход
    python -m etl.main             # цикл каждые ETL_INTERVAL_SECONDS секунд
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from etl.config import EtlSettings
from etl.pipeline import Pipeline


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    # httpx логирует каждый HTTP-запрос на уровне INFO — оставляем только предупреждения
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ETL: REST API шлюза -> ClickHouse")
    parser.add_argument("--once", action="store_true", help="выполнить один цикл и завершиться")
    parser.add_argument("--json", action="store_true", help="напечатать итог цикла в JSON")
    args = parser.parse_args(argv)

    setup_logging()
    log = logging.getLogger("etl.main")
    settings = EtlSettings.from_env()
    log.info("ETL starting: gateway=%s clickhouse=%s:%s db=%s interval=%ss",
             settings.gateway_url, settings.clickhouse_host, settings.clickhouse_port,
             settings.clickhouse_database, settings.interval_seconds)

    exit_code = 0
    while True:
        pipeline: Pipeline | None = None
        try:
            pipeline = Pipeline(settings)
            summary = pipeline.run_cycle()
            if args.json:
                print(json.dumps(summary, ensure_ascii=False))
            if summary["failed"] and args.once:
                exit_code = 2
        except Exception as exc:  # noqa: BLE001 - цикл не должен падать навсегда
            log.exception("ETL cycle crashed: %s", exc)
            exit_code = 1
        finally:
            if pipeline is not None:
                pipeline.close()
        if args.once:
            return exit_code
        time.sleep(settings.interval_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
