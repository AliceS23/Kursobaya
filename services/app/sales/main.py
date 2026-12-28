"""sales-service (AC-01 «Продажи и клиенты»).

Контракт: /api/v1/sales/*. Владелец sales_db.
Клиентские (публичные) операции: создание заказа, вебхук оплаты.
Внутренние (X-Internal-Token): резерв, повторная передача задания в исполнение.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from app.common.config import get_settings
from app.common.db import Database
from app.common.pagination import fetch_page
from app.common.security import pseudonymize_customer, require_internal_token

logger = logging.getLogger("sales")
settings = get_settings()
PREFIX = "/api/v1/sales"

db = Database(settings.database_url)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open()
    yield
    db.close()


app = FastAPI(
    title="sales-service — AC-01 Продажи и клиенты",
    version="1.0.0",
    description="Mock-сервис операционной ИС: заказы, товары, клиенты, вебхук оплаты.",
    lifespan=lifespan,
    docs_url=f"{PREFIX}/docs",
    redoc_url=None,
    openapi_url=f"{PREFIX}/openapi.json",
    swagger_ui_parameters={"url": f"{PREFIX}/openapi.json"},
)


# ---------------------------------------------------------------------------
# Pydantic-схемы
# ---------------------------------------------------------------------------

class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_item_id: int
    order_id: int
    product_id: int
    quantity: int
    unit_price: Decimal
    discount_amount: Decimal
    custom_note: str | None = None
    updated_at: datetime


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: int
    customer_key: str
    channel: str
    status: str
    payment_id: str | None = None
    paid_at: datetime | None = None
    refund_at: datetime | None = None
    total_amount: Decimal
    promised_from: datetime | None = None
    promised_to: datetime | None = None
    nps_score: int | None = None
    feedback_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemOut] = Field(default_factory=list)


class OrderPage(BaseModel):
    items: list[OrderOut]
    next_cursor: str | None = None


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: int
    name: str
    category: str
    season: str
    price: Decimal
    published_qty: int
    published_at: datetime | None = None
    template_id: int | None = None
    updated_at: datetime


class ProductPage(BaseModel):
    items: list[ProductOut]
    next_cursor: str | None = None


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_key: str
    segment: str
    created_at: datetime
    updated_at: datetime


class CustomerPage(BaseModel):
    items: list[CustomerOut]
    next_cursor: str | None = None


class OrderItemIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=1000)
    custom_note: str | None = Field(default=None, max_length=500)


class OrderCreate(BaseModel):
    customer_id: int = Field(gt=0)
    channel: Literal["site", "mobile_app", "messenger", "phone"] = "site"
    items: list[OrderItemIn] = Field(min_length=1, max_length=50)
    promised_from: datetime | None = None
    promised_to: datetime | None = None


class PaymentWebhook(BaseModel):
    payment_id: str = Field(min_length=1, max_length=128)
    order_id: int = Field(gt=0)
    amount: Decimal = Field(ge=0)
    status: Literal["succeeded", "failed"]
    reason: str | None = None


class ReserveResult(BaseModel):
    order_id: int
    status: str
    created: bool
    reservations: list[dict]


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------

def _pseudonym(customer_id: int) -> str:
    return pseudonymize_customer(customer_id, settings.customer_hmac_secret)


def _http() -> httpx.Client:
    return httpx.Client(timeout=settings.http_timeout)


def _internal_headers() -> dict[str, str]:
    return {"X-Internal-Token": settings.internal_token}


def _load_orders(conn, order_rows: list[dict]) -> list[dict]:
    """Дополнить заказы позициями и псевдонимизированным ключом клиента."""
    if not order_rows:
        return []
    order_ids = [r["order_id"] for r in order_rows]
    items = conn.execute(
        "SELECT order_item_id, order_id, product_id, quantity, unit_price, discount_amount, "
        "custom_note, updated_at FROM order_items WHERE order_id = ANY(%s) ORDER BY order_item_id",
        (order_ids,),
    ).fetchall()
    by_order: dict[int, list[dict]] = {}
    for it in items:
        by_order.setdefault(it["order_id"], []).append(it)
    result = []
    for row in order_rows:
        row = dict(row)
        row["customer_key"] = _pseudonym(row.pop("customer_id"))
        row["items"] = by_order.get(row["order_id"], [])
        result.append(row)
    return result


def _get_order_or_404(conn, order_id: int) -> dict:
    row = conn.execute("SELECT * FROM orders WHERE order_id = %s", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "order_not_found", "order_id": order_id})
    return dict(row)


def _dispatch_job_to_fulfillment(order: dict) -> tuple[bool, str | None]:
    """Идемпотентно передать оплаченный заказ в сервис исполнения.

    Возвращает (dispatched, detail). При недоступности исполнения заказ остаётся
    в paid_pending_fulfillment для повторной передачи через /dispatch.
    """
    custom_note = next((it.get("custom_note") for it in order.get("items", []) if it.get("custom_note")), None)
    url = f"{settings.fulfillment_url}/api/v1/fulfillment/jobs/{order['order_id']}"
    try:
        with _http() as client:
            resp = client.put(url, json={"custom_note": custom_note}, headers=_internal_headers())
        if resp.status_code in (200, 201):
            return True, None
        logger.warning("fulfillment PUT %s -> HTTP %s: %s", url, resp.status_code, resp.text[:300])
        return False, f"HTTP {resp.status_code}"
    except httpx.HTTPError as exc:
        logger.warning("fulfillment unavailable: %s", exc)
        return False, "unavailable"


def _confirm_reservations(order_id: int) -> None:
    url = f"{settings.stock_url}/api/v1/stock/reservations/{order_id}/confirm"
    try:
        with _http() as client:
            client.post(url, headers=_internal_headers())
    except httpx.HTTPError as exc:  # резерв можно подтвердить и позже — не блокируем оплату
        logger.warning("stock confirm failed for order %s: %s", order_id, exc)


def _release_reservations(order_id: int) -> None:
    url = f"{settings.stock_url}/api/v1/stock/reservations/{order_id}"
    try:
        with _http() as client:
            client.delete(url, headers=_internal_headers())
    except httpx.HTTPError as exc:
        logger.warning("stock release failed for order %s: %s", order_id, exc)


# ---------------------------------------------------------------------------
# Служебные и публичные чтения
# ---------------------------------------------------------------------------

@app.get("/health", include_in_schema=False)
def health():
    ok = db.ping()
    payload = {"status": "ok" if ok else "degraded", "service": "sales", "database": ok}
    return JSONResponse(status_code=200 if ok else 503, content=payload)


@app.get(f"{PREFIX}/orders", response_model=OrderPage, tags=["sales"], summary="Заказы с позициями (курсорная пагинация)")
def list_orders(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
    status: str | None = None,
):
    cols = ["order_id", "customer_id", "channel", "status", "payment_id", "paid_at", "refund_at",
            "total_amount", "promised_from", "promised_to", "nps_score", "feedback_at",
            "created_at", "updated_at"]
    where_sql = "status = %s" if status else None
    where_params = (status,) if status else ()
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="orders", id_column="order_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
            where_sql=where_sql, where_params=where_params,
        )
        orders = _load_orders(conn, rows)
    return OrderPage(items=orders, next_cursor=next_cursor)


@app.get(f"{PREFIX}/orders/{{order_id}}", response_model=OrderOut, tags=["sales"])
def get_order(order_id: int):
    with db.connection() as conn:
        order = _get_order_or_404(conn, order_id)
        return _load_orders(conn, [order])[0]


@app.get(f"{PREFIX}/products", response_model=ProductPage, tags=["sales"])
def list_products(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["product_id", "name", "category", "season", "price", "published_qty",
            "published_at", "template_id", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="products", id_column="product_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    return ProductPage(items=rows, next_cursor=next_cursor)


@app.get(f"{PREFIX}/customers", response_model=CustomerPage, tags=["sales"],
         summary="Клиенты (только псевдонимизированный ключ, без ПДн)")
def list_customers(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["customer_id", "segment", "created_at", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="customers", id_column="customer_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    items = [
        {"customer_key": _pseudonym(r["customer_id"]), "segment": r["segment"],
         "created_at": r["created_at"], "updated_at": r["updated_at"]}
        for r in rows
    ]
    return CustomerPage(items=items, next_cursor=next_cursor)


# ---------------------------------------------------------------------------
# Создание заказа и резерв
# ---------------------------------------------------------------------------

@app.post(f"{PREFIX}/orders", response_model=OrderOut, status_code=201, tags=["sales"],
          summary="Создать заказ; стоимость рассчитывается сервером")
def create_order(payload: OrderCreate):
    with db.transaction() as conn:
        customer = conn.execute(
            "SELECT customer_id FROM customers WHERE customer_id = %s", (payload.customer_id,)
        ).fetchone()
        if customer is None:
            raise HTTPException(status_code=404, detail={"code": "customer_not_found"})

        product_ids = list({it.product_id for it in payload.items})
        products = conn.execute(
            "SELECT product_id, name, price FROM products WHERE product_id = ANY(%s)", (product_ids,)
        ).fetchall()
        price_by_id = {p["product_id"]: p["price"] for p in products}
        missing = [pid for pid in product_ids if pid not in price_by_id]
        if missing:
            raise HTTPException(status_code=422, detail={"code": "product_not_found", "product_ids": missing})

        now = datetime.now(timezone.utc)
        promised_from = payload.promised_from or (now + timedelta(hours=2))
        promised_to = payload.promised_to or (promised_from + timedelta(hours=3))
        if promised_to <= promised_from:
            raise HTTPException(status_code=422, detail={"code": "invalid_promised_window"})

        total = sum(Decimal(price_by_id[it.product_id]) * it.quantity for it in payload.items)
        order_row = conn.execute(
            "INSERT INTO orders (customer_id, channel, status, total_amount, promised_from, promised_to, "
            "created_at, updated_at) VALUES (%s, %s, 'new', %s, %s, %s, %s, %s) RETURNING *",
            (payload.customer_id, payload.channel, total, promised_from, promised_to, now, now),
        ).fetchone()

        for it in payload.items:
            conn.execute(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price, discount_amount, "
                "custom_note, updated_at) VALUES (%s, %s, %s, %s, 0, %s, %s)",
                (order_row["order_id"], it.product_id, it.quantity, price_by_id[it.product_id],
                 it.custom_note, now),
            )
        order = _get_order_or_404(conn, order_row["order_id"])
        return _load_orders(conn, [order])[0]


def _compute_material_demand(order: dict) -> dict[int, Decimal]:
    """Потребность в материалах: позиции заказа -> шаблоны букетов -> компоненты."""
    items = order["items"]
    if not items:
        return {}
    product_ids = list({it["product_id"] for it in items})
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT product_id, template_id FROM products WHERE product_id = ANY(%s)", (product_ids,)
        ).fetchall()
    template_by_product = {r["product_id"]: r["template_id"] for r in rows}

    templates_cache: dict[int, list[dict]] = {}
    demand: dict[int, Decimal] = {}
    with _http() as client:
        for item in items:
            template_id = template_by_product.get(item["product_id"])
            if template_id is None:
                continue
            if template_id not in templates_cache:
                url = f"{settings.fulfillment_url}/api/v1/fulfillment/templates/{template_id}"
                resp = client.get(url)
                if resp.status_code != 200:
                    raise HTTPException(
                        status_code=502,
                        detail={"code": "template_unavailable", "template_id": template_id,
                                "status": resp.status_code},
                    )
                templates_cache[template_id] = resp.json()["components"]
            for comp in templates_cache[template_id]:
                demand[comp["material_id"]] = (
                    demand.get(comp["material_id"], Decimal("0"))
                    + Decimal(str(comp["quantity"])) * item["quantity"]
                )
    return demand


@app.post(f"{PREFIX}/orders/{{order_id}}/reserve", response_model=ReserveResult, tags=["sales"],
          dependencies=[Depends(require_internal_token)],
          summary="Запросить резерв материалов на складе (идемпотентно)")
def reserve_order(order_id: int):
    with db.connection() as conn:
        order = _get_order_or_404(conn, order_id)
        order = _load_orders(conn, [order])[0]

    if order["status"] not in ("new", "reserved"):
        raise HTTPException(status_code=409, detail={"code": "invalid_state", "status": order["status"]})

    demand = _compute_material_demand(order)
    if not demand:
        raise HTTPException(status_code=422, detail={"code": "no_materials_in_order"})
    body = {
        "items": [{"material_id": mid, "quantity": float(qty)} for mid, qty in sorted(demand.items())],
        "expires_in_minutes": 120,
    }
    url = f"{settings.stock_url}/api/v1/stock/reservations/{order_id}"
    try:
        with _http() as client:
            resp = client.put(url, json=body, headers=_internal_headers())
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail={"code": "stock_unavailable", "message": str(exc)}) from exc

    if resp.status_code == 409:
        raise HTTPException(status_code=409, detail=resp.json().get("detail", {"code": "insufficient_stock"}))
    if resp.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail={"code": "stock_error", "status": resp.status_code,
                                                     "body": resp.text[:300]})

    stock_payload = resp.json()
    now = datetime.now(timezone.utc)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE orders SET status = CASE WHEN status = 'new' THEN 'reserved' ELSE status END, "
            "updated_at = %s WHERE order_id = %s",
            (now, order_id),
        )
    return ReserveResult(order_id=order_id, status="reserved", created=bool(stock_payload.get("created")),
                         reservations=stock_payload.get("reservations", []))


# ---------------------------------------------------------------------------
# Вебхук оплаты и повторная передача задания
# ---------------------------------------------------------------------------

def _verify_signature(raw_body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    sig = signature.strip()
    if sig.startswith("sha256="):
        sig = sig[len("sha256="):]
    expected = hmac.new(settings.payment_webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


@app.post(f"{PREFIX}/webhooks/payment", tags=["sales"],
          summary="Вебхук платёжного провайдера (HMAC-подпись, идемпотентность)")
async def payment_webhook(request: Request):
    raw_body = await request.body()
    if not _verify_signature(raw_body, request.headers.get("X-Signature")):
        raise HTTPException(status_code=401, detail={"code": "invalid_signature"})
    try:
        payload = PaymentWebhook(**json.loads(raw_body))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail={"code": "invalid_payload", "message": str(exc)}) from exc

    now = datetime.now(timezone.utc)
    duplicate_response: dict | None = None
    order: dict | None = None

    # Шаг 1. Проверка и смена состояния в БД (короткая транзакция, без внешних вызовов).
    with db.transaction() as conn:
        order_row = _get_order_or_404(conn, payload.order_id)

        # Повторная доставка того же события — идемпотентный ответ
        if order_row["payment_id"] == payload.payment_id:
            if order_row["status"] in ("paid_pending_fulfillment", "in_fulfillment", "completed"):
                duplicate_response = {"order_id": order_row["order_id"], "status": order_row["status"],
                                      "duplicate": True}
            elif order_row["status"] == "payment_failed" and payload.status == "failed":
                duplicate_response = {"order_id": order_row["order_id"], "status": "payment_failed",
                                      "duplicate": True}

        if duplicate_response is None:
            if payload.status == "succeeded":
                if order_row["status"] not in ("new", "reserved"):
                    raise HTTPException(status_code=409, detail={"code": "invalid_state",
                                                                 "status": order_row["status"]})
                if Decimal(payload.amount) != Decimal(order_row["total_amount"]):
                    raise HTTPException(status_code=400, detail={"code": "amount_mismatch",
                                                                 "expected": str(order_row["total_amount"]),
                                                                 "got": str(payload.amount)})
                conn.execute(
                    "UPDATE orders SET status = 'paid_pending_fulfillment', payment_id = %s, paid_at = %s, "
                    "updated_at = %s WHERE order_id = %s",
                    (payload.payment_id, now, now, payload.order_id),
                )
            else:  # failed
                if order_row["status"] not in ("new", "reserved"):
                    raise HTTPException(status_code=409, detail={"code": "invalid_state",
                                                                 "status": order_row["status"]})
                conn.execute(
                    "UPDATE orders SET status = 'payment_failed', payment_id = %s, updated_at = %s "
                    "WHERE order_id = %s",
                    (payload.payment_id, now, payload.order_id),
                )

    if duplicate_response is not None:
        return duplicate_response

    if payload.status == "failed":
        _release_reservations(payload.order_id)
        return {"order_id": payload.order_id, "status": "payment_failed",
                "reservation_released": True, "duplicate": False}

    # Шаг 2. Внешние вызовы вне транзакции: подтверждение резерва и передача задания.
    with db.connection() as conn:
        order = _load_orders(conn, [_get_order_or_404(conn, payload.order_id)])[0]
    _confirm_reservations(payload.order_id)
    dispatched, detail = _dispatch_job_to_fulfillment(order)

    # Шаг 3. Фиксация результата передачи задания.
    if dispatched:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE orders SET status = 'in_fulfillment', updated_at = %s WHERE order_id = %s",
                (datetime.now(timezone.utc), payload.order_id),
            )
        final_status = "in_fulfillment"
    else:
        final_status = "paid_pending_fulfillment"
    return {"order_id": payload.order_id, "status": final_status, "dispatched": dispatched,
            "dispatch_detail": detail, "duplicate": False}


@app.post(f"{PREFIX}/orders/{{order_id}}/dispatch", tags=["sales"],
          dependencies=[Depends(require_internal_token)],
          summary="Повторная передача оплаченного заказа в исполнение (сверка)")
def dispatch_order(order_id: int):
    with db.connection() as conn:
        order = _get_order_or_404(conn, order_id)
        order = _load_orders(conn, [order])[0]
    if order["status"] not in ("paid_pending_fulfillment", "in_fulfillment"):
        raise HTTPException(status_code=409, detail={"code": "invalid_state", "status": order["status"]})

    dispatched, detail = _dispatch_job_to_fulfillment(order)
    if not dispatched:
        raise HTTPException(status_code=503, detail={"code": "fulfillment_unavailable", "message": detail})

    now = datetime.now(timezone.utc)
    if order["status"] == "paid_pending_fulfillment":
        with db.transaction() as conn:
            conn.execute(
                "UPDATE orders SET status = 'in_fulfillment', updated_at = %s WHERE order_id = %s", (now, order_id)
            )
    return {"order_id": order_id, "status": "in_fulfillment", "dispatched": True}


# ---------------------------------------------------------------------------
# OpenAPI: корректный operation_id для читаемых спецификаций
# ---------------------------------------------------------------------------

def _use_route_names_as_operation_ids() -> None:
    for route in app.routes:
        if isinstance(route, APIRoute):
            route.operation_id = route.name


_use_route_names_as_operation_ids()
