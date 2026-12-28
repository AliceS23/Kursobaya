"""Трансформации ETL: сырые JSON-ответы API -> DataFrame'ы звёздной схемы.

Все функции чистые (без сети/БД), что позволяет покрыть их unit-тестами
(дедупликация, развёртка позиций заказа, расчёт мер, псевдонимизация ключей и т.д.).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd

CHANNEL_TITLES = {
    "site": "Сайт",
    "mobile_app": "Мобильное приложение",
    "messenger": "Мессенджер",
    "phone": "Телефон",
}

SWATCH = Decimal("0.001")


def dec(value, places: int = 2) -> Decimal | None:
    if value is None or (isinstance(value, float) and pd.isna(value)) or value is pd.NA:
        return None
    q = Decimal(1).scaleb(-places)
    return Decimal(str(value)).quantize(q, rounding=ROUND_HALF_UP)


def parse_dt(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True, errors="coerce")


def to_utc(value) -> pd.Timestamp:
    ts = pd.to_datetime(value, utc=True)
    return ts


def _df(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=columns)
    df = pd.DataFrame(rows)
    for c in columns:
        if c not in df.columns:
            df[c] = None
    return df[columns]


def dedupe(df: pd.DataFrame, key: str, version: str = "updated_at") -> pd.DataFrame:
    """Оставить последнюю версию записи по бизнес-ключу (по updated_at)."""
    if df.empty:
        return df
    out = df.copy()
    out["_ts"] = pd.to_datetime(out[version], utc=True)
    out = out.sort_values(["_ts"], kind="stable").drop_duplicates(subset=[key], keep="last")
    return out.drop(columns=["_ts"])


# ---------------------------------------------------------------------------
# Измерения
# ---------------------------------------------------------------------------

def build_dim_date(start: date, end: date) -> pd.DataFrame:
    rows = []
    d = start
    seasons = {12: "зима", 1: "зима", 2: "зима", 3: "весна", 4: "весна", 5: "весна",
               6: "лето", 7: "лето", 8: "лето", 9: "осень", 10: "осень", 11: "осень"}
    updated_at = pd.Timestamp("2026-01-01T00:00:00Z").to_pydatetime()
    while d <= end:
        rows.append({
            "date": d,
            "year": d.year,
            "month": d.month,
            "day": d.day,
            "weekday": d.isoweekday(),
            "is_weekend": 1 if d.isoweekday() >= 6 else 0,
            "season": seasons[d.month],
            "updated_at": updated_at,
        })
        d += timedelta(days=1)
    return pd.DataFrame(rows)


def build_dim_channel() -> pd.DataFrame:
    ts = pd.Timestamp("2026-01-01T00:00:00Z").to_pydatetime()
    return pd.DataFrame([
        {"channel": code, "channel_title": title, "updated_at": ts}
        for code, title in CHANNEL_TITLES.items()
    ])


def build_dim_customer(customers: list[dict]) -> pd.DataFrame:
    cols = ["customer_key", "segment", "created_at", "updated_at"]
    df = _df(customers, cols)
    df = dedupe(df, "customer_key")
    df["created_at"] = parse_dt(df["created_at"])
    df["updated_at"] = parse_dt(df["updated_at"])
    return df


def build_dim_product(products: list[dict]) -> pd.DataFrame:
    cols = ["product_id", "name", "category", "season", "price", "template_id", "updated_at"]
    df = _df(products, cols)
    df = dedupe(df, "product_id")
    df["product_id"] = df["product_id"].astype("int64")
    df["price"] = df["price"].map(lambda v: dec(v, 2))
    df["template_id"] = df["template_id"].map(lambda v: None if pd.isna(v) else int(v))
    df["updated_at"] = parse_dt(df["updated_at"])
    return df


def build_dim_material(materials: list[dict]) -> pd.DataFrame:
    cols = ["material_id", "name", "unit", "category", "updated_at"]
    df = _df(materials, cols)
    df = dedupe(df, "material_id")
    df["material_id"] = df["material_id"].astype("int64")
    df["updated_at"] = parse_dt(df["updated_at"])
    return df


def build_dim_supplier(batches: list[dict]) -> pd.DataFrame:
    cols = ["supplier_ref", "updated_at"]
    df = _df(batches, cols).rename(columns={"supplier_ref": "supplier_name"})
    if df.empty:
        return df
    df["updated_at"] = parse_dt(df["updated_at"])
    df = dedupe(df, "supplier_name")
    return df


def build_dim_batch(batches: list[dict]) -> pd.DataFrame:
    cols = ["batch_id", "material_id", "supplier_ref", "purchase_ref", "planned_qty", "planned_at",
            "unit_cost", "received_at", "expires_at", "quality_status", "location", "updated_at"]
    df = _df(batches, cols)
    df = dedupe(df, "batch_id")
    df["batch_id"] = df["batch_id"].astype("int64")
    df["material_id"] = df["material_id"].astype("int64")
    df["planned_qty"] = df["planned_qty"].map(lambda v: dec(v, 3))
    df["unit_cost"] = df["unit_cost"].map(lambda v: dec(v, 2))
    for c in ("planned_at",):
        df[c] = pd.to_datetime(df[c], errors="coerce").dt.date
    for c in ("received_at", "expires_at"):
        df[c] = parse_dt(df[c])
    df["updated_at"] = parse_dt(df["updated_at"])
    for c in ("quality_status", "location"):
        df[c] = df[c].map(lambda v: None if (v is None or (isinstance(v, float) and pd.isna(v))) else str(v))
    return df


def build_dim_order(orders: list[dict]) -> pd.DataFrame:
    cols = ["order_id", "customer_key", "channel", "order_date", "order_status", "paid_at", "refund_at",
            "total_amount", "created_at", "nps_score", "feedback_at", "updated_at"]
    rows = []
    for o in orders:
        rows.append({
            "order_id": int(o["order_id"]),
            "customer_key": o["customer_key"],
            "channel": o["channel"],
            "order_status": o["status"],
            "paid_at": o.get("paid_at"),
            "refund_at": o.get("refund_at"),
            "total_amount": dec(o["total_amount"], 2),
            "created_at": o["created_at"],
            "nps_score": o.get("nps_score"),
            "feedback_at": o.get("feedback_at"),
            "updated_at": o["updated_at"],
        })
    df = _df(rows, [c for c in cols if c != "order_date"])
    df = dedupe(df, "order_id")
    df["created_at"] = parse_dt(df["created_at"])
    df["paid_at"] = parse_dt(df["paid_at"])
    df["refund_at"] = parse_dt(df["refund_at"])
    df["feedback_at"] = parse_dt(df["feedback_at"])
    df["updated_at"] = parse_dt(df["updated_at"])
    df["order_date"] = df["created_at"].dt.date
    df["nps_score"] = df["nps_score"].map(lambda v: None if pd.isna(v) else int(v)).astype("Int64")
    return df[cols]


# ---------------------------------------------------------------------------
# Факты
# ---------------------------------------------------------------------------

def build_fact_sales(orders: list[dict]) -> pd.DataFrame:
    """Одна строка — одна позиция заказа (гранулярность «позиция заказа»)."""
    cols = ["order_item_id", "order_id", "product_id", "customer_key", "channel", "order_date",
            "created_at", "paid_at", "refund_at", "order_status", "quantity", "unit_price",
            "discount_amount", "line_amount", "order_total_amount", "updated_at"]
    rows = []
    for o in orders:
        order_updated = o["updated_at"]
        created = o["created_at"]
        for item in o.get("items") or []:
            qty = int(item["quantity"])
            unit_price = dec(item["unit_price"], 2)
            discount = dec(item.get("discount_amount") or 0, 2)
            line = (unit_price * qty - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rows.append({
                "order_item_id": int(item["order_item_id"]),
                "order_id": int(o["order_id"]),
                "product_id": int(item["product_id"]),
                "customer_key": o["customer_key"],
                "channel": o["channel"],
                "order_date": pd.Timestamp(created).date(),
                "created_at": created,
                "paid_at": o.get("paid_at"),
                "refund_at": o.get("refund_at"),
                "order_status": o["status"],
                "quantity": qty,
                "unit_price": unit_price,
                "discount_amount": discount,
                "line_amount": line,
                "order_total_amount": dec(o["total_amount"], 2),
                # версия строки факта = версия заказа: смена статуса обновляет факт
                "updated_at": order_updated,
            })
    df = _df(rows, cols)
    if df.empty:
        return df
    df = dedupe(df, "order_item_id")
    df["quantity"] = df["quantity"].astype("int64")
    for c in ("created_at", "paid_at", "refund_at", "updated_at"):
        df[c] = parse_dt(df[c])
    return df


def build_fact_inventory_movements(
    movements: list[dict], batch_material: dict[int, tuple[int, str]]
) -> pd.DataFrame:
    cols = ["movement_id", "batch_id", "material_id", "category", "type", "quantity", "reason_code",
            "occurred_at", "occurred_date", "updated_at"]
    rows = []
    for m in movements:
        bid = int(m["batch_id"])
        material_id, category = batch_material.get(bid, (0, "unknown"))
        occurred = m["occurred_at"]
        rows.append({
            "movement_id": int(m["movement_id"]),
            "batch_id": bid,
            "material_id": int(material_id),
            "category": category,
            "type": m["type"],
            "quantity": dec(m["quantity"], 3),
            "reason_code": m.get("reason_code"),
            "occurred_at": occurred,
            "occurred_date": pd.Timestamp(occurred).date(),
            "updated_at": m["updated_at"],
        })
    df = _df(rows, cols)
    if df.empty:
        return df
    df = dedupe(df, "movement_id")
    df["occurred_at"] = parse_dt(df["occurred_at"])
    df["updated_at"] = parse_dt(df["updated_at"])
    df["occurred_date"] = pd.to_datetime(df["occurred_date"])
    return df


def build_fact_reservations(reservations: list[dict]) -> pd.DataFrame:
    cols = ["reservation_id", "batch_id", "order_id", "quantity", "status", "expires_at", "updated_at"]
    df = _df(reservations, cols)
    df = dedupe(df, "reservation_id")
    df["reservation_id"] = df["reservation_id"].astype("int64")
    df["batch_id"] = df["batch_id"].astype("int64")
    df["order_id"] = df["order_id"].astype("int64")
    df["quantity"] = df["quantity"].map(lambda v: dec(v, 3))
    df["expires_at"] = parse_dt(df["expires_at"])
    df["updated_at"] = parse_dt(df["updated_at"])
    return df


def build_fact_purchases(batches: list[dict], movement_stats: dict[int, tuple[Decimal, Decimal]]) -> pd.DataFrame:
    """Партия как объект закупки: план/факт приёмки и объём списаний по движениям."""
    cols = ["batch_id", "material_id", "supplier_ref", "purchase_ref", "planned_qty", "planned_at",
            "unit_cost", "received_at", "expires_at", "quality_status", "received_qty",
            "written_off_qty", "updated_at"]
    rows = []
    for b in batches:
        bid = int(b["batch_id"])
        received_qty, written_off = movement_stats.get(bid, (Decimal("0"), Decimal("0")))
        rows.append({
            "batch_id": bid,
            "material_id": int(b["material_id"]),
            "supplier_ref": b["supplier_ref"],
            "purchase_ref": b["purchase_ref"],
            "planned_qty": dec(b["planned_qty"], 3),
            "planned_at": b.get("planned_at"),
            "unit_cost": dec(b["unit_cost"], 2),
            "received_at": b.get("received_at"),
            "expires_at": b.get("expires_at"),
            "quality_status": b.get("quality_status"),
            "received_qty": received_qty,
            "written_off_qty": written_off,
            "updated_at": b["updated_at"],
        })
    df = _df(rows, cols)
    if df.empty:
        return df
    df = dedupe(df, "batch_id")
    df["planned_at"] = pd.to_datetime(df["planned_at"], errors="coerce").dt.date
    for c in ("received_at", "expires_at", "updated_at"):
        df[c] = parse_dt(df[c])
    return df


def build_fact_fulfillment(jobs: list[dict], job_created_at: dict[int, object]) -> pd.DataFrame:
    cols = ["order_id", "job_id", "job_status", "job_created_at", "assembled_at", "packed_at",
            "handover_at", "delivered_at", "courier_type", "courier_ref", "route_ref", "updated_at"]
    rows = []
    for j in jobs:
        jid = int(j["job_id"])
        created = job_created_at.get(jid) or j["updated_at"]
        rows.append({
            "order_id": int(j["order_id"]),
            "job_id": jid,
            "job_status": j["status"],
            "job_created_at": created,
            "assembled_at": j.get("assembled_at"),
            "packed_at": j.get("packed_at"),
            "handover_at": j.get("handover_at"),
            "delivered_at": j.get("delivered_at"),
            "courier_type": j.get("courier_type"),
            "courier_ref": j.get("courier_ref"),
            "route_ref": j.get("route_ref"),
            "updated_at": j["updated_at"],
        })
    df = _df(rows, cols)
    if df.empty:
        return df
    df = dedupe(df, "order_id")
    for c in ("job_created_at", "assembled_at", "packed_at", "handover_at", "delivered_at", "updated_at"):
        df[c] = parse_dt(df[c])
    return df


def build_fact_status_history(history: list[dict]) -> pd.DataFrame:
    cols = ["history_id", "job_id", "status", "changed_at", "updated_at"]
    df = _df(history, cols)
    df = dedupe(df, "history_id")
    df["history_id"] = df["history_id"].astype("int64")
    df["job_id"] = df["job_id"].astype("int64")
    df["changed_at"] = parse_dt(df["changed_at"])
    df["updated_at"] = parse_dt(df["updated_at"])
    return df


def build_fact_nps(orders: list[dict]) -> pd.DataFrame:
    cols = ["order_id", "nps_score", "feedback_at", "channel", "customer_key", "order_date", "updated_at"]
    rows = []
    for o in orders:
        if o.get("nps_score") is None or o.get("feedback_at") is None:
            continue
        rows.append({
            "order_id": int(o["order_id"]),
            "nps_score": int(o["nps_score"]),
            "feedback_at": o["feedback_at"],
            "channel": o["channel"],
            "customer_key": o["customer_key"],
            "order_date": pd.Timestamp(o["created_at"]).date(),
            "updated_at": o["updated_at"],
        })
    df = _df(rows, cols)
    if df.empty:
        return df
    df = dedupe(df, "order_id")
    df["feedback_at"] = parse_dt(df["feedback_at"])
    df["updated_at"] = parse_dt(df["updated_at"])
    return df
