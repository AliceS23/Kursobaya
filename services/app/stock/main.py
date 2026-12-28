"""stock-service (AC-02 «Склад и закупки»).

Контракт: /api/v1/stock/*. Владелец stock_db.
Чтения — для аналитического ETL; мутации резервов — по X-Internal-Token.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from app.common.config import get_settings
from app.common.db import Database
from app.common.pagination import fetch_page
from app.common.security import require_internal_token

logger = logging.getLogger("stock")
settings = get_settings()
PREFIX = "/api/v1/stock"

db = Database(settings.database_url)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open()
    yield
    db.close()


app = FastAPI(
    title="stock-service — AC-02 Склад и закупки",
    version="1.0.0",
    description="Mock-сервис операционной ИС: партии, движения, резервы (FIFO-ротация).",
    lifespan=lifespan,
    docs_url=f"{PREFIX}/docs",
    redoc_url=None,
    openapi_url=f"{PREFIX}/openapi.json",
    swagger_ui_parameters={"url": f"{PREFIX}/openapi.json"},
)


# ---------------------------------------------------------------------------
# Pydantic-схемы
# ---------------------------------------------------------------------------

class MaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    material_id: int
    name: str
    unit: str
    category: str
    updated_at: datetime


class MaterialPage(BaseModel):
    items: list[MaterialOut]
    next_cursor: str | None = None


class BatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    batch_id: int
    material_id: int
    supplier_ref: str
    purchase_ref: str
    planned_qty: Decimal
    planned_at: datetime | None = None
    unit_cost: Decimal
    received_at: datetime | None = None
    expires_at: datetime | None = None
    quality_status: str | None = None
    location: str | None = None
    last_temperature: Decimal | None = None
    last_humidity: Decimal | None = None
    inspected_at: datetime | None = None
    updated_at: datetime
    on_hand_qty: Decimal | None = None
    reserved_qty: Decimal | None = None
    available_qty: Decimal | None = None


class BatchPage(BaseModel):
    items: list[BatchOut]
    next_cursor: str | None = None


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    movement_id: int
    batch_id: int
    type: str
    quantity: Decimal
    reason_code: str | None = None
    occurred_at: datetime
    updated_at: datetime


class MovementPage(BaseModel):
    items: list[MovementOut]
    next_cursor: str | None = None


class ReservationRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reservation_id: int
    batch_id: int
    order_id: int
    quantity: Decimal
    status: str
    expires_at: datetime | None = None
    updated_at: datetime


class ReservationPage(BaseModel):
    items: list[ReservationRowOut]
    next_cursor: str | None = None


class ReserveItemIn(BaseModel):
    material_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0)


class ReserveRequest(BaseModel):
    items: list[ReserveItemIn] = Field(min_length=1, max_length=200)
    expires_in_minutes: int = Field(default=120, ge=1, le=1440)


class ReservationOut(BaseModel):
    reservation_id: int
    batch_id: int
    material_id: int
    quantity: Decimal
    status: str
    expires_at: datetime | None = None


class ReserveResponse(BaseModel):
    order_id: int
    status: str
    created: bool
    reservations: list[ReservationOut]


# ---------------------------------------------------------------------------
# Health и чтения
# ---------------------------------------------------------------------------

@app.get("/health", include_in_schema=False)
def health():
    ok = db.ping()
    payload = {"status": "ok" if ok else "degraded", "service": "stock", "database": ok}
    return JSONResponse(status_code=200 if ok else 503, content=payload)


@app.get(f"{PREFIX}/materials", response_model=MaterialPage, tags=["stock"])
def list_materials(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["material_id", "name", "unit", "category", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="materials", id_column="material_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    return MaterialPage(items=rows, next_cursor=next_cursor)


@app.get(f"{PREFIX}/batches", response_model=BatchPage, tags=["stock"],
         summary="Партии с расчётными остатками (on_hand, reserved, available)")
def list_batches(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["batch_id", "material_id", "supplier_ref", "purchase_ref", "planned_qty", "planned_at",
            "unit_cost", "received_at", "expires_at", "quality_status", "location",
            "last_temperature", "last_humidity", "inspected_at", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="batches", id_column="batch_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
        if rows:
            ids = [r["batch_id"] for r in rows]
            on_hand = {
                r["batch_id"]: r["qty"] for r in conn.execute(
                    "SELECT batch_id, COALESCE(SUM(quantity), 0) AS qty FROM inventory_movements "
                    "WHERE batch_id = ANY(%s) GROUP BY batch_id", (ids,)
                ).fetchall()
            }
            held = {
                r["batch_id"]: r["qty"] for r in conn.execute(
                    "SELECT batch_id, COALESCE(SUM(quantity), 0) AS qty FROM reservations "
                    "WHERE batch_id = ANY(%s) AND status IN ('active', 'confirmed') GROUP BY batch_id", (ids,)
                ).fetchall()
            }
            for r in rows:
                oh = Decimal(on_hand.get(r["batch_id"], 0))
                rq = Decimal(held.get(r["batch_id"], 0))
                r["on_hand_qty"] = oh
                r["reserved_qty"] = rq
                r["available_qty"] = oh - rq
    return BatchPage(items=rows, next_cursor=next_cursor)


@app.get(f"{PREFIX}/movements", response_model=MovementPage, tags=["stock"])
def list_movements(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["movement_id", "batch_id", "type", "quantity", "reason_code", "occurred_at", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="inventory_movements", id_column="movement_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    return MovementPage(items=rows, next_cursor=next_cursor)


@app.get(f"{PREFIX}/reservations", response_model=ReservationPage, tags=["stock"])
def list_reservations(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["reservation_id", "batch_id", "order_id", "quantity", "status", "expires_at", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="reservations", id_column="reservation_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    return ReservationPage(items=rows, next_cursor=next_cursor)


# ---------------------------------------------------------------------------
# Резервирование (FIFO-ротация более ранних годных партий)
# ---------------------------------------------------------------------------

def _reservation_rows(conn, order_id: int, statuses: tuple[str, ...] = ("active", "confirmed")) -> list[dict]:
    rows = conn.execute(
        """
        SELECT r.reservation_id, r.batch_id, b.material_id, r.quantity, r.status, r.expires_at
        FROM reservations r
        JOIN batches b ON b.batch_id = r.batch_id
        WHERE r.order_id = %s AND r.status = ANY(%s)
        ORDER BY r.reservation_id
        """,
        (order_id, list(statuses)),
    ).fetchall()
    return [dict(r) for r in rows]


@app.put(f"{PREFIX}/reservations/{{order_id}}", response_model=ReserveResponse, tags=["stock"],
         dependencies=[Depends(require_internal_token)],
         summary="Идемпотентный резерв материалов по заказу (FIFO по сроку годности)")
def put_reservation(order_id: int, payload: ReserveRequest):
    # агрегируем дублирующиеся строки по material_id
    need: dict[int, Decimal] = {}
    for it in payload.items:
        need[it.material_id] = need.get(it.material_id, Decimal("0")) + Decimal(it.quantity)

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=payload.expires_in_minutes)

    with db.transaction() as conn:
        # сериализуем параллельные резервы, чтобы не допустить двойного расхода остатка
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('stock.reservations'))")

        existing = _reservation_rows(conn, order_id)
        if existing:
            return ReserveResponse(order_id=order_id, status="reserved", created=False,
                                   reservations=existing)

        plan: list[tuple[int, int, Decimal]] = []  # (batch_id, material_id, quantity)
        shortages: list[dict] = []

        for material_id, required in need.items():
            material = conn.execute(
                "SELECT material_id FROM materials WHERE material_id = %s", (material_id,)
            ).fetchone()
            if material is None:
                raise HTTPException(status_code=422, detail={"code": "material_not_found",
                                                             "material_id": material_id})
            candidates = conn.execute(
                """
                WITH on_hand AS (
                    SELECT batch_id, COALESCE(SUM(quantity), 0) AS qty
                    FROM inventory_movements WHERE batch_id IN (
                        SELECT batch_id FROM batches WHERE material_id = %s
                    ) GROUP BY batch_id
                ),
                held AS (
                    SELECT batch_id, COALESCE(SUM(quantity), 0) AS qty
                    FROM reservations
                    WHERE status IN ('active', 'confirmed')
                      AND batch_id IN (SELECT batch_id FROM batches WHERE material_id = %s)
                    GROUP BY batch_id
                )
                SELECT b.batch_id,
                       COALESCE(oh.qty, 0) - COALESCE(h.qty, 0) AS available
                FROM batches b
                LEFT JOIN on_hand oh ON oh.batch_id = b.batch_id
                LEFT JOIN held h ON h.batch_id = b.batch_id
                WHERE b.material_id = %s
                  AND b.received_at IS NOT NULL
                  AND b.quality_status = 'accepted'
                  AND (b.expires_at IS NULL OR b.expires_at > %s)
                  AND COALESCE(oh.qty, 0) - COALESCE(h.qty, 0) > 0
                ORDER BY b.expires_at ASC NULLS LAST, b.batch_id ASC
                """,
                (material_id, material_id, material_id, now),
            ).fetchall()

            remaining = Decimal(required)
            available_total = Decimal("0")
            for c in candidates:
                avail = Decimal(c["available"])
                available_total += avail
                if remaining <= 0:
                    continue
                take = min(remaining, avail)
                if take > 0:
                    plan.append((c["batch_id"], material_id, take))
                    remaining -= take
            if remaining > 0:
                shortages.append({"material_id": material_id, "required": str(required),
                                  "available": str(available_total)})

        if shortages:
            # транзакция откатится при выходе с исключением — частичных резервов не будет
            raise HTTPException(status_code=409, detail={"code": "insufficient_stock", "shortages": shortages})

        created_rows = []
        for batch_id, material_id, quantity in plan:
            row = conn.execute(
                """
                INSERT INTO reservations (batch_id, order_id, quantity, status, expires_at, updated_at)
                VALUES (%s, %s, %s, 'active', %s, %s)
                ON CONFLICT (order_id, batch_id) DO UPDATE
                   SET quantity = EXCLUDED.quantity, status = 'active',
                       expires_at = EXCLUDED.expires_at, updated_at = EXCLUDED.updated_at
                RETURNING reservation_id, batch_id, quantity, status, expires_at
                """,
                (batch_id, order_id, quantity, expires_at, now),
            ).fetchone()
            created_rows.append({
                "reservation_id": row["reservation_id"], "batch_id": batch_id,
                "material_id": material_id, "quantity": row["quantity"],
                "status": row["status"], "expires_at": row["expires_at"],
            })

    return JSONResponse(status_code=201, content=ReserveResponse(
        order_id=order_id, status="reserved", created=True, reservations=created_rows
    ).model_dump(mode="json"))


@app.post(f"{PREFIX}/reservations/{{order_id}}/confirm", response_model=ReserveResponse, tags=["stock"],
          dependencies=[Depends(require_internal_token)],
          summary="Подтвердить резерв после успешной оплаты (active → confirmed)")
def confirm_reservation(order_id: int):
    now = datetime.now(timezone.utc)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE reservations SET status = 'confirmed', updated_at = %s "
            "WHERE order_id = %s AND status = 'active'", (now, order_id)
        )
        rows = _reservation_rows(conn, order_id)
    return ReserveResponse(order_id=order_id, status="confirmed" if rows else "none",
                           created=False, reservations=rows)


@app.delete(f"{PREFIX}/reservations/{{order_id}}", tags=["stock"],
            dependencies=[Depends(require_internal_token)],
            summary="Освободить резервы заказа (идемпотентно)")
def release_reservation(order_id: int):
    now = datetime.now(timezone.utc)
    with db.transaction() as conn:
        rows = conn.execute(
            "UPDATE reservations SET status = 'released', updated_at = %s "
            "WHERE order_id = %s AND status IN ('active', 'confirmed') "
            "RETURNING reservation_id, batch_id, quantity",
            (now, order_id),
        ).fetchall()
    return {"order_id": order_id, "released": len(rows),
            "reservations": [{"reservation_id": r["reservation_id"], "batch_id": r["batch_id"],
                              "quantity": r["quantity"]} for r in rows]}


# ---------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------

def _use_route_names_as_operation_ids() -> None:
    for route in app.routes:
        if isinstance(route, APIRoute):
            route.operation_id = route.name


_use_route_names_as_operation_ids()
