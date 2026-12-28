#!/usr/bin/env python3
"""Выгрузить OpenAPI-спецификации трёх сервисов через шлюз в docs/openapi/*.json.

Запуск (на хосте, при поднятом docker compose):
    python3 scripts/export_openapi.py
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATEWAY = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8080").rstrip("/")
OUT = ROOT / "docs" / "openapi"

SERVICES = {
    "sales": "/api/v1/sales/openapi.json",
    "stock": "/api/v1/stock/openapi.json",
    "fulfillment": "/api/v1/fulfillment/openapi.json",
}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, path in SERVICES.items():
        with urllib.request.urlopen(GATEWAY + path, timeout=10) as resp:
            spec = json.loads(resp.read().decode("utf-8"))
        target = OUT / f"{name}_openapi.json"
        target.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{name}: {len(spec.get('paths', {}))} paths -> {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
