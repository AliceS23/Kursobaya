"""Unit-тесты трансформаций ETL (без сети и ClickHouse)."""
from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from etl import transform as tr  # noqa: E402


def order(oid, status="completed", updated="2026-12-01T10:00:00+00:00", nps=None, feedback=None):
    return {
        "order_id": oid,
        "customer_key": "cust_abc",
        "channel": "site",
        "status": status,
        "payment_id": f"pay_{oid}",
        "paid_at": "2026-12-01T09:00:00+00:00" if status not in ("new", "cancelled", "payment_failed") else None,
        "refund_at": None,
        "total_amount": "1000.00",
        "promised_from": "2026-12-01T12:00:00+00:00",
        "promised_to": "2026-12-01T15:00:00+00:00",
        "nps_score": nps,
        "feedback_at": feedback,
        "created_at": "2026-12-01T08:00:00+00:00",
        "updated_at": updated,
        "items": [
            {"order_item_id": oid * 10 + 1, "order_id": oid, "product_id": 1, "quantity": 2,
             "unit_price": "300.00", "discount_amount": "50.00", "custom_note": None,
             "updated_at": updated},
            {"order_item_id": oid * 10 + 2, "order_id": oid, "product_id": 2, "quantity": 1,
             "unit_price": "450.00", "discount_amount": "0.00", "custom_note": "open", "updated_at": updated},
        ],
    }


def test_build_fact_sales_explodes_items_and_calculates_line_amount():
    df = tr.build_fact_sales([order(1)])
    assert len(df) == 2
    row = df.set_index("order_item_id").loc[11]
    assert row["line_amount"] == Decimal("550.00")  # 2*300 - 50
    assert row["quantity"] == 2
    row2 = df.set_index("order_item_id").loc[12]
    assert row2["line_amount"] == Decimal("450.00")
    assert str(row["order_date"]) == "2026-12-01"


def test_dedupe_keeps_latest_version_by_updated_at():
    newer = order(1, status="delivered", updated="2026-12-02T10:00:00+00:00")
    older = order(1, status="new", updated="2026-12-01T10:00:00+00:00")
    df = tr.build_fact_sales([newer, older])
    assert len(df) == 2  # 2 позиции одного заказа, без дублей
    assert set(df["order_status"]) == {"delivered"}


def test_dedupe_prefers_later_regardless_of_input_order():
    older = order(5, status="new", updated="2026-12-01T10:00:00+00:00")
    newer = order(5, status="completed", updated="2026-12-05T10:00:00+00:00")
    df = tr.build_fact_sales([older, newer])
    assert set(df["order_status"]) == {"completed"}


def test_build_dim_order_maps_status_and_nps():
    df = tr.build_dim_order([order(1, nps=9, feedback="2026-12-03T10:00:00+00:00")])
    assert len(df) == 1
    r = df.iloc[0]
    assert r["order_status"] == "completed"
    assert r["nps_score"] == 9
    assert str(r["order_date"]) == "2026-12-01"


def test_build_fact_nps_only_orders_with_feedback():
    rows = [
        order(1, nps=10, feedback="2026-12-03T10:00:00+00:00"),
        order(2, nps=None),
        order(3, nps=5, feedback="2026-12-04T10:00:00+00:00"),
    ]
    df = tr.build_fact_nps(rows)
    assert sorted(df["order_id"].tolist()) == [1, 3]
    assert sorted(df["nps_score"].tolist()) == [5, 10]


def test_build_fact_purchases_uses_movement_stats():
    batches = [{
        "batch_id": 7, "material_id": 3, "supplier_ref": "S", "purchase_ref": "PO-1",
        "planned_qty": "120.000", "planned_at": "2026-12-20", "unit_cost": "65.00",
        "received_at": "2026-12-21T10:00:00+00:00", "expires_at": "2027-01-02T10:00:00+00:00",
        "quality_status": "accepted", "updated_at": "2026-12-21T10:00:00+00:00",
    }]
    stats = {7: (Decimal("100.000"), Decimal("4.000"))}
    df = tr.build_fact_purchases(batches, stats)
    r = df.iloc[0]
    assert r["planned_qty"] == Decimal("120.000")
    assert r["received_qty"] == Decimal("100.000")
    assert r["written_off_qty"] == Decimal("4.000")
    assert r["planned_at"] == date(2026, 12, 20)


def test_build_fact_inventory_movements_maps_batch_to_material_category():
    movements = [
        {"movement_id": 1, "batch_id": 7, "type": "receipt", "quantity": "100.000",
         "reason_code": None, "occurred_at": "2026-12-21T10:00:00+00:00",
         "updated_at": "2026-12-21T10:00:00+00:00"},
        {"movement_id": 2, "batch_id": 7, "type": "write_off", "quantity": "-4.000",
         "reason_code": "expired", "occurred_at": "2026-12-25T10:00:00+00:00",
         "updated_at": "2026-12-25T10:00:00+00:00"},
    ]
    df = tr.build_fact_inventory_movements(movements, {7: (3, "Цветы")})
    assert len(df) == 2
    assert set(df["category"]) == {"Цветы"}
    assert set(df["material_id"]) == {3}
    assert df.set_index("movement_id").loc[2, "quantity"] == Decimal("-4.000")


def test_build_dim_date_covers_range_with_correct_attributes():
    df = tr.build_dim_date(date(2026, 2, 27), date(2026, 3, 2))
    assert len(df) == 4
    assert df.iloc[0]["season"] == "зима"   # 27.02
    assert df.iloc[1]["season"] == "зима"   # 28.02
    assert df.iloc[2]["season"] == "весна"  # 01.03
    assert df.set_index("date").loc[date(2026, 2, 28), "is_weekend"] == 1
    assert df.set_index("date").loc[date(2026, 3, 2), "weekday"] == 1


def test_build_dim_supplier_dedupes():
    batches = [
        {"supplier_ref": "A", "updated_at": "2026-12-01T00:00:00+00:00"},
        {"supplier_ref": "A", "updated_at": "2026-12-02T00:00:00+00:00"},
        {"supplier_ref": "B", "updated_at": "2026-12-01T00:00:00+00:00"},
    ]
    df = tr.build_dim_supplier(batches)
    assert len(df) == 2
    assert set(df["supplier_name"]) == {"A", "B"}


def test_build_dim_channel_has_all_channels():
    df = tr.build_dim_channel()
    assert set(df["channel"]) == {"site", "mobile_app", "messenger", "phone"}
    assert df.set_index("channel").loc["site", "channel_title"] == "Сайт"


def test_empty_inputs_return_empty_frames():
    assert tr.build_fact_sales([]).empty
    assert tr.build_dim_order([]).empty
    assert tr.build_fact_nps([]).empty
    assert tr.build_dim_customer([]).empty
