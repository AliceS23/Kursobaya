"""fulfillment-service (AC-03 «Сборка и доставка»).

Контракт: /api/v1/fulfillment/*. Владелец fulfillment_db.
Ключевая операция: PUT /jobs/{order_id} — идемпотентное создание единственного
задания сборки на заказ (UNIQUE order_id).
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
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

logger = logging.getLogger("fulfillment")
settings = get_settings()
PREFIX = "/api/v1/fulfillment"

db = Database(settings.database_url)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open()
    yield
    db.close()


app = FastAPI(
    title="fulfillment-service — AC-03 Сборка и доставка",
    version="1.0.0",
    description="Mock-сервис операционной ИС: шаблоны букетов, задания сборки и доставки, история статусов.",
    lifespan=lifespan,
    docs_url=f"{PREFIX}/docs",
    redoc_url=None,
    openapi_url=f"{PREFIX}/openapi.json",
    swagger_ui_parameters={"url": f"{PREFIX}/openapi.json"},
)

JOB_STATUSES = ["created", "assembling", "packed", "handed_over", "delivered", "cancelled"]
ALLOWED_TRANSITIONS = {
    "created": {"assembling", "cancelled"},
    "assembling": {"packed", "cancelled"},
    "packed": {"handed_over", "cancelled"},
    "handed_over": {"delivered", "cancelled"},
    "delivered": set(),
    "cancelled": set(),
}


# ---------------------------------------------------------------------------
# Pydantic-схемы
# ---------------------------------------------------------------------------

class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: int
    order_id: int
    status: str
    custom_note: str | None = None
    assembled_at: datetime | None = None
    packed_at: datetime | None = None
    handover_at: datetime | None = None
    delivered_at: datetime | None = None
    courier_ref: str | None = None
    courier_type: str | None = None
    route_ref: str | None = None
    tracking_ref: str | None = None
    updated_at: datetime


class JobPage(BaseModel):
    items: list[JobOut]
    next_cursor: str | None = None


class StatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    history_id: int
    job_id: int
    status: str
    changed_at: datetime
    updated_at: datetime


class StatusHistoryPage(BaseModel):
    items: list[StatusHistoryOut]
    next_cursor: str | None = None


class TemplateComponentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    component_id: int
    template_id: int
    material_id: int
    quantity: Decimal
    updated_at: datetime


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    template_id: int
    name: str
    version: str
    components: list[TemplateComponentOut] = Field(default_factory=list)


class TemplateListPage(BaseModel):
    items: list[TemplateOut]
    next_cursor: str | None = None


class JobUpsert(BaseModel):
    custom_note: str | None = Field(default=None, max_length=500)
    courier_type: str | None = None


class JobStatusUpdate(BaseModel):
    status: str
    courier_ref: str | None = None
    courier_type: str | None = None
    route_ref: str | None = None
    tracking_ref: str | None = None


# ---------------------------------------------------------------------------
# Health и чтения
# ---------------------------------------------------------------------------

@app.get("/health", include_in_schema=False)
def health():
    ok = db.ping()
    payload = {"status": "ok" if ok else "degraded", "service": "fulfillment", "database": ok}
    return JSONResponse(status_code=200 if ok else 503, content=payload)


@app.get(f"{PREFIX}/jobs", response_model=JobPage, tags=["fulfillment"])
def list_jobs(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["job_id", "order_id", "status", "custom_note", "assembled_at", "packed_at", "handover_at",
            "delivered_at", "courier_ref", "courier_type", "route_ref", "tracking_ref", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="fulfillment_jobs", id_column="job_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    return JobPage(items=rows, next_cursor=next_cursor)


@app.get(f"{PREFIX}/status-history", response_model=StatusHistoryPage, tags=["fulfillment"])
def list_status_history(
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
):
    cols = ["history_id", "job_id", "status", "changed_at", "updated_at"]
    with db.connection() as conn:
        rows, next_cursor = fetch_page(
            conn, table="fulfillment_status_history", id_column="history_id", columns=cols,
            limit=limit, cursor=cursor, updated_since=updated_since, until=until,
        )
    return StatusHistoryPage(items=rows, next_cursor=next_cursor)


@app.get(f"{PREFIX}/templates", response_model=TemplateListPage, tags=["fulfillment"])
def list_templates(limit: Annotated[int, Query(ge=1, le=500)] = 100):
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT template_id, name, version, updated_at FROM bouquet_templates ORDER BY template_id LIMIT %s",
            (limit,),
        ).fetchall()
        comps = conn.execute(
            "SELECT component_id, template_id, material_id, quantity, updated_at FROM template_components "
            "ORDER BY template_id, component_id"
        ).fetchall()
    by_tpl: dict[int, list[dict]] = {}
    for c in comps:
        by_tpl.setdefault(c["template_id"], []).append(dict(c))
    items = [{**dict(t), "components": by_tpl.get(t["template_id"], [])} for t in rows]
    return TemplateListPage(items=items, next_cursor=None)


@app.get(f"{PREFIX}/templates/{{template_id}}", response_model=TemplateOut, tags=["fulfillment"])
def get_template(template_id: int):
    with db.connection() as conn:
        tpl = conn.execute(
            "SELECT template_id, name, version, updated_at FROM bouquet_templates WHERE template_id = %s",
            (template_id,),
        ).fetchone()
        if tpl is None:
            raise HTTPException(status_code=404, detail={"code": "template_not_found"})
        comps = conn.execute(
            "SELECT component_id, template_id, material_id, quantity, updated_at "
            "FROM template_components WHERE template_id = %s ORDER BY component_id",
            (template_id,),
        ).fetchall()
    return {**dict(tpl), "components": [dict(c) for c in comps]}


# ---------------------------------------------------------------------------
# Идемпотентное создание задания и переходы статусов
# ---------------------------------------------------------------------------

@app.put(f"{PREFIX}/jobs/{{order_id}}", response_model=JobOut, tags=["fulfillment"],
         dependencies=[Depends(require_internal_token)],
         summary="Создать или получить единственное задание сборки по заказу (идемпотентно)")
def upsert_job(order_id: int, payload: JobUpsert | None = None):
    payload = payload or JobUpsert()
    now = datetime.now(timezone.utc)
    with db.transaction() as conn:
        inserted = conn.execute(
            """
            INSERT INTO fulfillment_jobs (order_id, status, custom_note, courier_type, updated_at)
            VALUES (%s, 'created', %s, %s, %s)
            ON CONFLICT (order_id) DO NOTHING
            RETURNING job_id, order_id, status, custom_note, assembled_at, packed_at, handover_at,
                      delivered_at, courier_ref, courier_type, route_ref, tracking_ref, updated_at
            """,
            (order_id, payload.custom_note, payload.courier_type, now),
        ).fetchone()
        if inserted is not None:
            conn.execute(
                "INSERT INTO fulfillment_status_history (job_id, status, changed_at, updated_at) "
                "VALUES (%s, 'created', %s, %s)", (inserted["job_id"], now, now)
            )
            return JSONResponse(status_code=201, content=JobOut(**inserted).model_dump(mode="json"))

        existing = conn.execute(
            "SELECT job_id, order_id, status, custom_note, assembled_at, packed_at, handover_at, "
            "delivered_at, courier_ref, courier_type, route_ref, tracking_ref, updated_at "
            "FROM fulfillment_jobs WHERE order_id = %s", (order_id,)
        ).fetchone()
    return JobOut(**existing)


@app.patch(f"{PREFIX}/jobs/{{order_id}}/status", response_model=JobOut, tags=["fulfillment"],
           dependencies=[Depends(require_internal_token)],
           summary="Переход статуса задания с записью в историю")
def update_job_status(order_id: int, payload: JobStatusUpdate):
    if payload.status not in JOB_STATUSES:
        raise HTTPException(status_code=422, detail={"code": "invalid_status", "allowed": JOB_STATUSES})
    now = datetime.now(timezone.utc)
    with db.transaction() as conn:
        job = conn.execute(
            "SELECT job_id, status FROM fulfillment_jobs WHERE order_id = %s FOR UPDATE", (order_id,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail={"code": "job_not_found"})
        if payload.status not in ALLOWED_TRANSITIONS.get(job["status"], set()):
            raise HTTPException(status_code=409, detail={"code": "invalid_transition",
                                                         "from": job["status"], "to": payload.status})
        sets = ["status = %s", "updated_at = %s"]
        params: list = [payload.status, now]
        ts_column = {"assembling": "assembled_at", "packed": "packed_at",
                     "handed_over": "handover_at", "delivered": "delivered_at"}.get(payload.status)
        if ts_column:
            sets.append(f"{ts_column} = COALESCE({ts_column}, %s)")
            params.append(now)
        for field in ("courier_ref", "courier_type", "route_ref", "tracking_ref"):
            val = getattr(payload, field)
            if val is not None:
                sets.append(f"{field} = %s")
                params.append(val)
        params.append(job["job_id"])
        row = conn.execute(
            f"UPDATE fulfillment_jobs SET {', '.join(sets)} WHERE job_id = %s RETURNING *", params
        ).fetchone()
        conn.execute(
            "INSERT INTO fulfillment_status_history (job_id, status, changed_at, updated_at) "
            "VALUES (%s, %s, %s, %s)", (job["job_id"], payload.status, now, now)
        )
    return JobOut(**row)


# ---------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------

def _use_route_names_as_operation_ids() -> None:
    for route in app.routes:
        if isinstance(route, APIRoute):
            route.operation_id = route.name


_use_route_names_as_operation_ids()
