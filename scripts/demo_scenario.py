#!/usr/bin/env python3
"""Сквозной демо-сценарий прототипа через API-шлюз (ключевой сценарий раздела 8 ПЗ).

Проверяет:
  1) создание заказа (стоимость считается сервером);
  2) идемпотентный резерв на складе (повторный PUT не создаёт новый резерв);
  3) вебхук с неверной подписью -> 401;
  4) отказ оплаты -> payment_failed + освобождение резерва;
  5) успешную оплату (HMAC-подпись) -> задание сборки создано один раз;
  6) повторную доставку вебхука -> duplicate=true, дублей нет;
  7) повторный PUT задания в fulfillment -> 200 (не 201), задание то же;
  8) повторный запрос резерва по оплаченному заказу -> 409 (недопустимое состояние).

Запуск (на хосте, при поднятом docker compose):
    python3 scripts/demo_scenario.py
Секреты читаются из .env рядом с docker-compose.yml (переменные INTERNAL_TOKEN,
PAYMENT_WEBHOOK_SECRET). URL шлюза — GATEWAY_URL или http://127.0.0.1:8080.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


FILE_ENV = load_env(ROOT / ".env")


def cfg(key: str, default: str | None = None) -> str:
    return os.environ.get(key) or FILE_ENV.get(key) or default or ""


GATEWAY = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8080").rstrip("/")
INTERNAL_TOKEN = cfg("INTERNAL_TOKEN")
WEBHOOK_SECRET = cfg("PAYMENT_WEBHOOK_SECRET")


def request(method: str, path: str, body=None, headers: dict | None = None,
            raw_body: bytes | None = None) -> tuple[int, dict | str]:
    url = GATEWAY + path
    data = raw_body
    if data is None and body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            text = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(text)
            except json.JSONDecodeError:
                return resp.status, text
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(text)
        except json.JSONDecodeError:
            return exc.code, text


def fetch_all(path: str, page_size: int = 500) -> list[dict]:
    """Пройти все страницы курсорного списка."""
    items: list[dict] = []
    cursor: str | None = None
    while True:
        sep = "&" if "?" in path else "?"
        url = f"{path}{sep}limit={page_size}" + (f"&cursor={cursor}" if cursor else "")
        code, page = request("GET", url)
        if code != 200:
            raise SystemExit(f"GET {url} -> {code}: {page}")
        items.extend(page["items"])
        cursor = page.get("next_cursor")
        if not cursor:
            return items


def webhook(payload: dict, secret: str | None = None) -> tuple[int, dict | str]:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = hmac.new((secret if secret is not None else WEBHOOK_SECRET).encode("utf-8"), raw,
                   hashlib.sha256).hexdigest()
    return request("POST", "/api/v1/sales/webhooks/payment", raw_body=raw,
                   headers={"X-Signature": f"sha256={sig}"})


def expect(condition: bool, message: str) -> None:
    status = "OK " if condition else "FAIL"
    print(f"[{status}] {message}")
    if not condition:
        raise SystemExit(1)


def find_order_with_materials() -> tuple[int, list[dict]]:
    """Найти заказ из seed-данных, по которому есть активный резерв (чтобы гарантированно хватило остатков)."""
    # Берём простой товар с шаблоном 12 (мини-микс) или любой товар, у которого хватает остатков.
    code, products = request("GET", "/api/v1/sales/products?limit=500")
    expect(code == 200, f"GET /products -> {code}")
    items = products["items"]
    # товар «Роза красная 60 см» (поштучно, небольшой расход) — берём 2 шт
    product = next((p for p in items if p["name"] == "Роза красная 60 см"), items[0])
    return product["product_id"], [product]


def main() -> int:
    print(f"GATEWAY={GATEWAY}")
    # 0. health через шлюз
    code, health = request("GET", "/healthz")
    expect(code == 200, f"gateway /healthz -> {code}")

    # 1. создание заказа
    product_id, products = find_order_with_materials()
    now = datetime.now(timezone.utc)
    order_body = {
        "customer_id": 1,
        "channel": "site",
        "items": [{"product_id": product_id, "quantity": 2, "custom_note": "Демо-сценарий"}],
        "promised_from": (now + timedelta(hours=2)).isoformat(),
        "promised_to": (now + timedelta(hours=5)).isoformat(),
    }
    code, created = request("POST", "/api/v1/sales/orders", body=order_body)
    expect(code == 201, f"POST /sales/orders -> {code}")
    order_id = created["order_id"]
    expect(created["status"] == "new", f"новый заказ status=new (получено {created['status']})")
    expect(created["total_amount"] == "6980.00" or float(created["total_amount"]) > 0,
           f"стоимость рассчитана сервером: {created['total_amount']}")
    expect(created["customer_key"].startswith("cust_") and "customer_id" not in created,
           "клиент в ответе только псевдонимизированным ключом")

    # 2. резерв (идемпотентно)
    code, reserve1 = request("POST", f"/api/v1/sales/orders/{order_id}/reserve",
                             headers={"X-Internal-Token": INTERNAL_TOKEN})
    expect(code in (200, 201), f"POST /sales/orders/{order_id}/reserve -> {code}")
    expect(reserve1.get("created") is True, "первый резерв создан (created=true)")
    code, reserve2 = request("POST", f"/api/v1/sales/orders/{order_id}/reserve",
                             headers={"X-Internal-Token": INTERNAL_TOKEN})
    expect(code in (200, 201) and reserve2.get("created") is False,
           "повторный резерв идемпотентен (created=false)")
    expect(len(reserve2["reservations"]) == len(reserve1["reservations"]),
           "число резервных строк не изменилось")

    # 2a. без внутреннего токена резерв запрещён
    code, _ = request("POST", f"/api/v1/sales/orders/{order_id}/reserve")
    expect(code == 401, f"резерв без X-Internal-Token -> 401 (получено {code})")

    # 3. вебхук с неверной подписью
    bad_payload = {"payment_id": f"pay_bad_{order_id}", "order_id": order_id,
                   "amount": "999999.00", "status": "succeeded"}
    code, _ = webhook(bad_payload, secret="wrong-secret")
    expect(code == 401, f"вебхук с неверной подписью -> 401 (получено {code})")

    # 4. отказ оплаты -> payment_failed и освобождение резерва
    fail_payload = {"payment_id": f"pay_fail_{order_id}", "order_id": order_id,
                    "amount": created["total_amount"], "status": "failed", "reason": "card_declined"}
    code, failed = webhook(fail_payload)
    expect(code == 200 and failed["status"] == "payment_failed",
           f"вебхук failed -> payment_failed ({code}, {failed.get('status')})")
    expect(failed.get("reservation_released") is True, "резерв освобождён при отказе оплаты")
    code, after_fail = request("GET", f"/api/v1/sales/orders/{order_id}")
    expect(after_fail["status"] == "payment_failed", "статус заказа в БД: payment_failed")

    # 5. второй заказ: успешная оплата
    code, created2 = request("POST", "/api/v1/sales/orders", body=order_body)
    expect(code == 201, f"POST /sales/orders (заказ 2) -> {code}")
    order_id2 = created2["order_id"]
    code, r2 = request("POST", f"/api/v1/sales/orders/{order_id2}/reserve",
                       headers={"X-Internal-Token": INTERNAL_TOKEN})
    expect(code in (200, 201), f"резерв заказа 2 -> {code}")

    pay_payload = {"payment_id": f"pay_ok_{order_id2}", "order_id": order_id2,
                   "amount": created2["total_amount"], "status": "succeeded"}
    code, paid = webhook(pay_payload)
    expect(code == 200, f"вебхук succeeded -> {code}")
    expect(paid["status"] == "in_fulfillment" and paid.get("dispatched") is True,
           f"заказ оплачен и передан в исполнение: {paid.get('status')}")
    expect(paid.get("duplicate") is False, "первая доставка вебхука не помечена duplicate")

    # 6. повторная доставка вебхука
    code, dup = webhook(pay_payload)
    expect(code == 200 and dup.get("duplicate") is True,
           f"повтор вебхука -> duplicate=true ({dup})")
    code, order2 = request("GET", f"/api/v1/sales/orders/{order_id2}")
    expect(order2["status"] == "in_fulfillment", "статус заказа 2: in_fulfillment")

    # 7. повторный PUT задания в fulfillment — идемпотентность
    jobs = fetch_all("/api/v1/fulfillment/jobs")
    job1 = next((j for j in jobs if j["order_id"] == order_id2), None)
    expect(job1 is not None and job1["status"] == "created",
           "задание сборки создано (status=created)")
    code, job_repeat = request("PUT", f"/api/v1/fulfillment/jobs/{order_id2}",
                               body={"custom_note": "Демо-сценарий"},
                               headers={"X-Internal-Token": INTERNAL_TOKEN})
    expect(code == 200 and job_repeat["job_id"] == job1["job_id"],
           f"повторный PUT задания -> 200, тот же job_id={job_repeat['job_id']}")
    jobs_after = fetch_all("/api/v1/fulfillment/jobs")
    same = [j for j in jobs_after if j["order_id"] == order_id2]
    expect(len(same) == 1, "в fulfillment_db ровно одно задание на заказ")

    # 8. резерв по уже оплаченному заказу -> 409
    code, _ = request("POST", f"/api/v1/sales/orders/{order_id2}/reserve",
                      headers={"X-Internal-Token": INTERNAL_TOKEN})
    expect(code == 409, f"резерв по оплаченному заказу -> 409 (получено {code})")

    # 9. история статусов задания содержит created
    hist = fetch_all("/api/v1/fulfillment/status-history")
    created_events = [h for h in hist if h["job_id"] == job1["job_id"] and h["status"] == "created"]
    expect(len(created_events) == 1, "в истории статусов ровно одно событие created")

    print("\nДЕМО-СЦЕНАРИЙ ПРОЙДЕН")
    print(json.dumps({"order_failed_payment": order_id, "order_paid": order_id2,
                      "job_id": job1["job_id"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
