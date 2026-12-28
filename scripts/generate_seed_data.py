#!/usr/bin/env python3
"""Детерминированный генератор тестовых данных прототипа ИАС цветочного онлайн-магазина.

Генерирует три SQL-файла с INSERT-ами для sales_db, stock_db, fulfillment_db.
Используется только стандартная библиотека Python; seed случайности фиксирован,
поэтому результат воспроизводим.

Запуск:  python3 scripts/generate_seed_data.py [--out-dir DIR]
"""
from __future__ import annotations

import argparse
import calendar
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

# Фиксированная точка отсчёта «сейчас» для генерации (UTC).
NOW = datetime(2026, 12, 27, 8, 0, 0)
rng = random.Random(20261227)

# ---------------------------------------------------------------------------
# Справочники
# ---------------------------------------------------------------------------

PRODUCTS = [
    # (name, category, season, price, template_id, sale_weight)
    ("Букет «Нежность»", "Букеты", "круглый год", 3490, 1, 3.0),
    ("Букет «Весенний рассвет»", "Букеты", "весна", 2990, 2, 2.5),
    ("Букет «Праздничный»", "Букеты", "8 марта", 4590, 3, 2.2),
    ("Букет «Романтика»", "Букеты", "14 февраля", 5990, 4, 2.0),
    ("Букет «Солнечный день»", "Букеты", "лето", 2790, 5, 1.6),
    ("Букет «Осенний вальс»", "Букеты", "осень", 3290, 6, 1.4),
    ("Букет «Прованс»", "Букеты", "круглый год", 3890, 1, 2.2),
    ("Букет «Императорский»", "Букеты", "круглый год", 8990, 7, 1.2),
    ("Букет «Мамина радость»", "Букеты", "8 марта", 3690, 2, 2.5),
    ("Букет «Лавандовый сон»", "Букеты", "лето", 3190, 5, 1.3),
    ("Монобукет «101 роза»", "Монобукеты", "14 февраля", 12990, 8, 0.7),
    ("Монобукет «25 роз классика»", "Монобукеты", "круглый год", 4290, 9, 3.0),
    ("Монобукет «15 пионов»", "Монобукеты", "лето", 5490, 10, 0.9),
    ("Монобукет «11 тюльпанов»", "Монобукеты", "весна", 2390, 11, 2.4),
    ("Монобукет «9 хризантем»", "Монобукеты", "осень", 1890, 12, 1.8),
    ("Монобукет «7 гербер»", "Монобукеты", "круглый год", 1590, 5, 1.5),
    ("Композиция «Цветы в шляпной коробке»", "Композиции", "круглый год", 4990, 7, 1.3),
    ("Композиция «Сладкий букет»", "Композиции", "круглый год", 3790, 3, 1.2),
    ("Композиция «Фруктовая корзина»", "Композиции", "круглый год", 4490, 6, 0.9),
    ("Композиция «Мини-сад»", "Композиции", "весна", 3290, 4, 0.9),
    ("Роза красная 60 см", "Цветы поштучно", "круглый год", 290, 12, 2.5),
    ("Роза белая 50 см", "Цветы поштучно", "круглый год", 250, 12, 2.0),
    ("Тюльпан микс", "Цветы поштучно", "весна", 150, 11, 1.8),
    ("Пион коралловый", "Цветы поштучно", "лето", 550, 10, 1.2),
    ("Хризантема кустовая", "Цветы поштучно", "осень", 190, 12, 1.4),
    ("Эустома белая", "Цветы поштучно", "круглый год", 320, 12, 1.2),
    ("Орхидея фаленопсис", "Растения", "круглый год", 3990, 4, 1.0),
    ("Фикус в кашпо", "Растения", "круглый год", 2490, 6, 0.7),
    ("Суккулент в декоративном горшке", "Растения", "круглый год", 990, 4, 1.2),
    ("Букет «Первый звонок»", "Букеты", "осень", 2890, 6, 1.6),
]

# (name, category, base_unit_cost)
MATERIALS = [
    ("Роза красная 60 см", "Цветы", 180),
    ("Роза белая 50 см", "Цветы", 160),
    ("Роза розовая 50 см", "Цветы", 160),
    ("Роза пионовидная", "Цветы", 220),
    ("Тюльпан красный", "Цветы", 65),
    ("Тюльпан белый", "Цветы", 65),
    ("Тюльпан розовый", "Цветы", 65),
    ("Пион коралловый", "Цветы", 320),
    ("Хризантема кустовая белая", "Цветы", 110),
    ("Хризантема кустовая жёлтая", "Цветы", 110),
    ("Эустома белая", "Цветы", 140),
    ("Эустома розовая", "Цветы", 140),
    ("Гербера оранжевая", "Цветы", 95),
    ("Гербера красная", "Цветы", 95),
    ("Альстромерия", "Цветы", 120),
    ("Лилиум", "Цветы", 260),
    ("Ирис", "Цветы", 85),
    ("Гортензия", "Цветы", 380),
    ("Ранункулюс", "Цветы", 170),
    ("Орхидея фаленопсис", "Цветы", 650),
    ("Эвкалипт (ветка)", "Зелень", 70),
    ("Рускус (ветка)", "Зелень", 45),
    ("Салал (лист)", "Зелень", 35),
    ("Фисташка (ветка)", "Зелень", 60),
    ("Гипсофила (пучок)", "Зелень", 90),
    ("Крафт-бумага", "Упаковка", 25),
    ("Упаковочная бумага матовая", "Упаковка", 45),
    ("Плёнка для букетов", "Упаковка", 30),
    ("Лента атласная", "Упаковка", 35),
    ("Шпагат джутовый", "Упаковка", 20),
    ("Открытка", "Упаковка", 15),
    ("Коробка шляпная", "Упаковка", 280),
    ("Корзина плетёная", "Упаковка", 420),
    ("Кашпо декоративное", "Упаковка", 310),
    ("Коробка конфет", "Декор", 390),
    ("Мягкая игрушка", "Декор", 450),
    ("Воздушный шарик", "Декор", 40),
    ("Свеча декоративная", "Декор", 210),
    ("Шоколад молочный", "Декор", 120),
    ("Грунт для растений", "Декор", 85),
]

SUPPLIERS = [
    ("ООО «Флора-Опт»", ("Цветы",)),
    ("ИП Смирнова (розы)", ("Цветы",)),
    ("ООО «ГринЛайн»", ("Цветы", "Зелень")),
    ("ООО «Сезон-Трейд»", ("Цветы", "Зелень")),
    ("ООО «ПакМастер»", ("Упаковка",)),
    ("ООО «Деко-Плюс»", ("Декор",)),
]

# Рецептуры шаблонов: template_id -> [(material_id, quantity)]
TEMPLATE_RECIPES = {
    1: [(1, 7), (15, 3), (21, 2), (27, 1), (29, 1)],
    2: [(5, 9), (7, 5), (11, 4), (25, 1), (27, 1), (29, 1)],
    3: [(3, 9), (9, 5), (25, 1), (28, 1), (31, 1), (29, 1)],
    4: [(4, 7), (1, 5), (25, 1), (28, 1), (30, 1), (31, 1)],
    5: [(13, 5), (14, 3), (10, 3), (22, 2), (27, 1), (29, 1)],
    6: [(9, 5), (14, 4), (16, 2), (23, 2), (28, 1), (29, 1)],
    7: [(4, 9), (8, 3), (16, 2), (18, 2), (21, 3), (32, 1), (29, 1)],
    8: [(1, 101), (25, 2), (28, 2)],
    9: [(1, 15), (3, 10), (25, 1), (28, 1), (29, 1)],
    10: [(8, 10), (11, 5), (21, 2), (28, 1), (29, 1)],
    11: [(5, 7), (7, 4), (25, 1), (27, 1), (29, 1)],
    12: [(9, 5), (15, 3), (22, 1), (27, 1)],
}
TEMPLATE_NAMES = {
    1: "Классический микс",
    2: "Нежный весенний",
    3: "Праздничный",
    4: "Романтичный",
    5: "Солнечный",
    6: "Осенний",
    7: "Премиум",
    8: "101 роза",
    9: "25 роз классика",
    10: "Пионы",
    11: "Тюльпаны",
    12: "Мини-микс",
}

CHANNELS = [("site", 0.48), ("mobile_app", 0.27), ("messenger", 0.16), ("phone", 0.09)]
CUSTOM_NOTES = [
    "Добавить открытку",
    "Без упаковки",
    "Нужна доставка к 12:00",
    "Подписать: «С любовью»",
    "Добавить шоколад",
    "Позвонить получателю за 30 минут",
]

MONTH_MULT = {
    1: 0.85, 2: 1.30, 3: 1.55, 4: 0.95, 5: 1.10, 6: 0.90,
    7: 0.85, 8: 0.90, 9: 1.15, 10: 0.95, 11: 0.95, 12: 1.45,
}


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------

def q(v) -> str:
    """SQL-литерал."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float, Decimal)):
        return str(v)
    if isinstance(v, datetime):
        return "'" + v.strftime("%Y-%m-%d %H:%M:%S") + "+00'"
    if isinstance(v, date):
        return "'" + v.isoformat() + "'"
    s = str(v).replace("'", "''")
    return "'" + s + "'"


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def sql_insert(table: str, columns: list[str], rows: list[tuple], chunk: int = 150) -> str:
    if not rows:
        return ""
    cols = ", ".join(columns)
    out = []
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        values = ",\n  ".join("(" + ", ".join(q(v) for v in r) + ")" for r in part)
        out.append(f"INSERT INTO {table} ({cols}) VALUES\n  {values};")
    return "\n".join(out) + "\n\n"


def sql_reset_sequence(table: str, pk: str) -> str:
    return (
        f"SELECT setval(pg_get_serial_sequence('{table}', '{pk}'), "
        f"COALESCE((SELECT MAX({pk}) FROM {table}), 0) + 1, false);\n"
    )


def weighted_choice(options):
    values = [o[0] for o in options]
    weights = [o[1] for o in options]
    return rng.choices(values, weights=weights, k=1)[0]


def clamp(dt: datetime) -> datetime:
    return min(dt, NOW - timedelta(minutes=2))


# ---------------------------------------------------------------------------
# 1. Customers / products / orders
# ---------------------------------------------------------------------------

def gen_customers():
    customers = []
    segments = ["new", "regular", "vip", "sleeping"]
    seg_weights = [0.20, 0.42, 0.14, 0.24]
    for cid in range(1, 151):
        if cid <= 10:
            seg = "vip"
        elif cid <= 45:
            seg = "regular"
        else:
            seg = rng.choices(segments, weights=seg_weights, k=1)[0]
        if seg == "new":
            created = datetime(2026, 10, 1) + timedelta(days=rng.randint(0, 70), hours=rng.randint(8, 20))
            created = min(created, NOW - timedelta(days=2))
        elif seg == "sleeping":
            created = datetime(2024, 1, 1) + timedelta(days=rng.randint(0, 500), hours=rng.randint(8, 20))
        else:
            created = datetime(2024, 1, 1) + timedelta(days=rng.randint(0, 700), hours=rng.randint(8, 20))
        max_shift = max(1, int((NOW - created).total_seconds() // 86400))
        updated = created + timedelta(days=rng.randint(0, min(60, max_shift)), hours=rng.randint(0, 12))
        updated = min(updated, NOW - timedelta(minutes=5))
        customers.append({
            "customer_id": cid,
            "segment": seg,
            "created_at": created,
            "updated_at": updated,
        })
    return customers


def gen_products():
    products = []
    for i, (name, category, season, price, template_id, _w) in enumerate(PRODUCTS, start=1):
        published = NOW - timedelta(minutes=rng.randint(8, 600))
        products.append({
            "product_id": i,
            "name": name,
            "category": category,
            "season": season,
            "price": money(price),
            "published_qty": rng.randint(0, 80),
            "published_at": published,
            "template_id": template_id,
            "updated_at": published,
        })
    return products


def pick_day(year: int, month: int) -> int:
    days = calendar.monthrange(year, month)[1]
    if year == 2026 and month == 12:
        days = 26
        # большая часть декабрьских заказов 2026 — в последние дни, чтобы
        # в срезе были «свежие» статусы (new, reserved, paid_pending_fulfillment, in_fulfillment)
        if rng.random() < 0.72:
            return rng.choice([24, 25, 26, 26, 26])
    special = {(2, 14): 0.30, (3, 8): 0.35, (12, 25): 0.25, (12, 30): 0.10, (12, 26): 0.08}
    r = rng.random()
    acc = 0.0
    for (m, d), p in special.items():
        if m == month and d <= days:
            acc += p
            if r < acc:
                return d
    return rng.randint(1, days)


def pick_status(created_at: datetime):
    age = NOW - created_at
    if age < timedelta(hours=8):
        options = [
            ("in_fulfillment", 0.28), ("paid_pending_fulfillment", 0.15),
            ("reserved", 0.15), ("new", 0.10),
            ("payment_failed", 0.16), ("cancelled", 0.16),
        ]
    elif age < timedelta(days=3):
        options = [
            ("completed", 0.35), ("in_fulfillment", 0.18),
            ("paid_pending_fulfillment", 0.10), ("reserved", 0.10),
            ("new", 0.07), ("payment_failed", 0.10), ("cancelled", 0.10),
        ]
    elif age < timedelta(days=30):
        options = [
            ("completed", 0.70), ("in_fulfillment", 0.08), ("refunded", 0.03),
            ("cancelled", 0.08), ("payment_failed", 0.06),
            ("paid_pending_fulfillment", 0.02), ("reserved", 0.02), ("new", 0.01),
        ]
    else:
        options = [
            ("completed", 0.88), ("refunded", 0.04),
            ("cancelled", 0.05), ("payment_failed", 0.03),
        ]
    return weighted_choice(options)


def nps_score():
    scores = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    weights = [0.005, 0.005, 0.01, 0.01, 0.01, 0.03, 0.05, 0.08, 0.15, 0.30, 0.35]
    return rng.choices(scores, weights=weights, k=1)[0]


def gen_orders(customers, products):
    orders = []
    items = []
    product_by_id = {p["product_id"]: p for p in products}
    product_weights = [p[5] for p in PRODUCTS]
    customer_ids = [c["customer_id"] for c in customers]
    customer_weights = [5 if i <= 10 else (2 if i <= 45 else 1) for i in range(1, 151)]

    order_id = 0
    item_id = 0
    for year in range(2024, 2027):
        for month in range(1, 13):
            if year == 2026 and month > 12:
                break
            base = 16 * MONTH_MULT[month]
            count = max(3, int(round(base * rng.uniform(0.85, 1.15))))
            if year == 2026 and month == 12:
                count = 46
            for _ in range(count):
                order_id += 1
                day = pick_day(year, month)
                hour = rng.randint(8, 21)
                minute = rng.randint(0, 59)
                created = datetime(year, month, day, hour, minute, rng.randint(0, 59))
                # для 26 декабря 2026 не позволяем времени уйти в будущее
                if created > NOW - timedelta(hours=1):
                    created = NOW - timedelta(hours=rng.randint(1, 6), minutes=rng.randint(1, 50))

                status = pick_status(created)
                paid_at = None
                refund_at = None
                payment_id = None

                if status in ("paid_pending_fulfillment", "in_fulfillment", "completed", "refunded"):
                    paid_at = created + timedelta(minutes=rng.randint(2, 25))
                    payment_id = f"pay_{order_id:06d}"
                elif status == "payment_failed":
                    payment_id = f"pay_{order_id:06d}"

                if status == "refunded":
                    delta_hours = rng.randint(6, max(7, min(72, int((NOW - paid_at).total_seconds() // 3600) - 1)))
                    refund_at = min(paid_at + timedelta(hours=delta_hours), NOW - timedelta(minutes=30))

                channel = weighted_choice(CHANNELS)
                customer_id = rng.choices(customer_ids, weights=customer_weights, k=1)[0]

                # состав заказа: 1..4 уникальных товара
                n_items = rng.choices([1, 2, 3, 4], weights=[0.55, 0.27, 0.12, 0.06], k=1)[0]
                chosen = []
                attempts = 0
                while len(chosen) < n_items and attempts < 30:
                    attempts += 1
                    pid = rng.choices(range(1, 31), weights=product_weights, k=1)[0]
                    if pid not in chosen:
                        chosen.append(pid)

                order_items = []
                total = Decimal("0.00")
                for pid in chosen:
                    prod = product_by_id[pid]
                    if prod["category"] == "Цветы поштучно":
                        qty = rng.choice([3, 5, 7, 9, 11, 15])
                    else:
                        qty = rng.choices([1, 2, 3], weights=[0.65, 0.25, 0.10], k=1)[0]
                    line = prod["price"] * qty
                    if rng.random() < 0.15:
                        disc = (line * Decimal(str(round(rng.uniform(0.05, 0.15), 2)))).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP)
                    else:
                        disc = Decimal("0.00")
                    note = rng.choice(CUSTOM_NOTES) if rng.random() < 0.12 else None
                    item_id += 1
                    it = {
                        "order_item_id": item_id,
                        "order_id": order_id,
                        "product_id": pid,
                        "quantity": qty,
                        "unit_price": prod["price"],
                        "discount_amount": disc,
                        "custom_note": note,
                        "updated_at": created,
                    }
                    order_items.append(it)
                    total += line - disc

                promised_from = created + timedelta(hours=rng.randint(2, 5))
                promised_to = promised_from + timedelta(hours=rng.randint(2, 4))

                paid_updated = [created]
                if paid_at:
                    paid_updated.append(paid_at)
                if refund_at:
                    paid_updated.append(refund_at)

                order = {
                    "order_id": order_id,
                    "customer_id": customer_id,
                    "channel": channel,
                    "status": status,
                    "payment_id": payment_id,
                    "paid_at": paid_at,
                    "refund_at": refund_at,
                    "total_amount": money(total),
                    "promised_from": promised_from,
                    "promised_to": promised_to,
                    "nps_score": None,
                    "feedback_at": None,
                    "created_at": created,
                    "updated_at": max(paid_updated),
                    "_items": order_items,
                }

                if status == "completed" and paid_at is not None and rng.random() < 0.35:
                    max_feedback = NOW - timedelta(minutes=10)
                    earliest = paid_at + timedelta(hours=6)
                    if earliest < max_feedback:
                        span = int((max_feedback - earliest).total_seconds() // 60)
                        fb = earliest + timedelta(minutes=rng.randint(0, max(0, span)))
                        order["nps_score"] = nps_score()
                        order["feedback_at"] = fb
                        order["updated_at"] = max(order["updated_at"], fb)

                for it in order_items:
                    it["updated_at"] = order["updated_at"]
                    items.append(it)
                orders.append(order)

    return orders, items


# ---------------------------------------------------------------------------
# 2. Stock: materials, batches, movements
# ---------------------------------------------------------------------------

def supplier_for(category: str) -> str:
    candidates = [name for name, cats in SUPPLIERS if category in cats]
    return rng.choice(candidates)


def shelf_life_days(category: str) -> int:
    if category == "Цветы":
        return rng.randint(5, 12)
    if category == "Зелень":
        return rng.randint(7, 14)
    return rng.randint(365, 730)


def gen_stock():
    materials = []
    for mid, (name, category, cost) in enumerate(MATERIALS, start=1):
        materials.append({
            "material_id": mid,
            "name": name,
            "unit": "шт",
            "category": category,
            "updated_at": NOW - timedelta(days=rng.randint(0, 20), minutes=rng.randint(1, 600)),
        })

    batches = []
    batches_meta = []  # служебные поля для генерации движений
    purchase_seq = defaultdict(int)
    batch_id = 0

    def add_received(material_id: int, received_at: datetime, *, kind: str,
                     qty_override=None, force_status=None):
        nonlocal batch_id
        batch_id += 1
        _name, category, cost = MATERIALS[material_id - 1]
        shelf = shelf_life_days(category)
        expires_override = None
        if kind == "current":
            # Текущие партии должны быть пригодны к обороту; часть намеренно
            # с истекающим сроком (1-3 дня) и небольшой долей просроченных —
            # чтобы дашборд «Истекающие партии» и утилизация были содержательными.
            days_old = max(0, (NOW - received_at).days)
            r = rng.random()
            if r < 0.10:
                expires_override = NOW + timedelta(hours=rng.randint(24, 70))
            elif r < 0.15 and not force_status:
                # просроченной может стать только «дополнительная» партия,
                # базовая принятая партия каждого материала остаётся годной
                expires_override = NOW - timedelta(hours=rng.randint(12, 48))
            if expires_override is not None:
                shelf = max(1, (expires_override - received_at).days)
            elif category in ("Цветы", "Зелень"):
                shelf = days_old + rng.randint(3, 7)
        if qty_override is not None:
            received_qty = qty_override
        elif category == "Цветы":
            received_qty = rng.randint(400, 900)
        elif category == "Зелень":
            received_qty = rng.randint(100, 300)
        elif category == "Упаковка":
            received_qty = rng.randint(200, 700)
        else:
            received_qty = rng.randint(80, 300)

        planned_qty = max(1, int(round(received_qty / rng.uniform(0.85, 1.15))))
        planned_at = (received_at - timedelta(days=rng.randint(0, 2))).date()
        year = received_at.year
        purchase_seq[year] += 1
        purchase_ref = f"PO-{year}-{purchase_seq[year]:04d}"

        if force_status:
            quality = force_status
        elif kind == "current":
            quality = "accepted" if rng.random() < 0.93 else rng.choice(["quarantine", "on_inspection"])
        elif kind == "historical":
            quality = "accepted"
        else:
            quality = None

        is_flower_like = category in ("Цветы", "Зелень")
        if is_flower_like:
            last_t = round(rng.uniform(2.0, 6.0), 2)
            last_h = round(rng.uniform(60.0, 90.0), 2)
        else:
            last_t = round(rng.uniform(16.0, 22.0), 2)
            last_h = round(rng.uniform(40.0, 60.0), 2)
        location = rng.choice(["Холодильник A1", "Холодильник A2", "Склад B1", "Склад B2", "Витрина C1"])
        inspected_at = min(received_at + timedelta(hours=rng.randint(1, 24)), NOW - timedelta(minutes=5))
        expires_at = expires_override if expires_override is not None else received_at + timedelta(days=shelf)

        batch = {
            "batch_id": batch_id,
            "material_id": material_id,
            "supplier_ref": supplier_for(category),
            "purchase_ref": purchase_ref,
            "planned_qty": Decimal(planned_qty),
            "planned_at": planned_at,
            "unit_cost": money(cost * rng.uniform(0.9, 1.1)),
            "received_at": received_at,
            "expires_at": expires_at,
            "quality_status": quality,
            "location": location,
            "last_temperature": Decimal(str(last_t)),
            "last_humidity": Decimal(str(last_h)),
            "inspected_at": inspected_at,
            "updated_at": received_at,
        }
        batches.append(batch)
        batches_meta.append({
            "batch": batch, "kind": kind, "received_qty": received_qty,
            "on_hand": 0,
        })
        return batch

    # --- исторические партии: 60 штук, по 1-2 на каждый месяц 2024-01..2026-10 ---
    hist_months = []
    y, m = 2024, 1
    while (y, m) <= (2026, 10):
        hist_months.append((y, m))
        m += 1
        if m == 13:
            m, y = 1, y + 1
    for i in range(60):
        hy, hm = hist_months[i % len(hist_months)]
        day = rng.randint(1, calendar.monthrange(hy, hm)[1])
        received_at = datetime(hy, hm, day, rng.randint(8, 18), rng.randint(0, 59))
        mid = rng.choices(range(1, 41), weights=[3 if j <= 20 else 1 for j in range(1, 41)], k=1)[0]
        add_received(mid, received_at, kind="historical",
                     qty_override=None)

    # --- текущие партии: по одной на каждый материал + 15 дополнительных ---
    current_receipts = {}
    for mid in range(1, 41):
        _name, category, _cost = MATERIALS[mid - 1]
        if category in ("Цветы", "Зелень"):
            # срок годности 5-14 дней: часть партий уже просрочена или истекает
            received_at = NOW - timedelta(days=rng.randint(1, 8), hours=rng.randint(0, 12))
        else:
            received_at = NOW - timedelta(days=rng.randint(3, 25), hours=rng.randint(0, 12))
        if received_at > NOW - timedelta(hours=2):
            received_at = NOW - timedelta(hours=5)
        b = add_received(mid, received_at, kind="current", force_status="accepted")
        current_receipts[mid] = b

    for _ in range(15):
        mid = rng.randint(1, 40)
        _name, category, _cost = MATERIALS[mid - 1]
        if category in ("Цветы", "Зелень"):
            received_at = NOW - timedelta(days=rng.randint(1, 7), hours=rng.randint(0, 10))
        else:
            received_at = NOW - timedelta(days=rng.randint(2, 20), hours=rng.randint(0, 12))
        if received_at > NOW - timedelta(hours=2):
            received_at = NOW - timedelta(hours=4)
        status = "accepted" if rng.random() < 0.75 else rng.choice(["quarantine", "on_inspection"])
        add_received(mid, received_at, kind="current", force_status=status)

    # --- ожидаемые (запланированные) партии: 15 штук, приёмки ещё не было ---
    for _ in range(15):
        batch_id += 1
        mid = rng.randint(1, 40)
        _name, category, cost = MATERIALS[mid - 1]
        planned_at = date(2026, 12, 29) + timedelta(days=rng.randint(0, 17))
        planned_qty = rng.randint(150, 700) if category == "Цветы" else rng.randint(80, 400)
        batches.append({
            "batch_id": batch_id,
            "material_id": mid,
            "supplier_ref": supplier_for(category),
            "purchase_ref": f"PO-{planned_at.year}-{purchase_seq[planned_at.year] + len([b for b in batches if b['purchase_ref'].startswith(f'PO-{planned_at.year}-') and b['received_at'] is None]) + 1:04d}",
            "planned_qty": Decimal(planned_qty),
            "planned_at": planned_at,
            "unit_cost": money(cost * rng.uniform(0.9, 1.1)),
            "received_at": None,
            "expires_at": None,
            "quality_status": None,
            "location": None,
            "last_temperature": None,
            "last_humidity": None,
            "inspected_at": None,
            "updated_at": NOW - timedelta(days=rng.randint(1, 6), hours=rng.randint(1, 10)),
        })

    # --- движения ---
    movements = []
    movement_id = 0

    def add_movement(batch_id_, type_, quantity, reason, occurred_at):
        nonlocal movement_id
        occurred_at = clamp(occurred_at)
        movement_id += 1
        movements.append({
            "movement_id": movement_id,
            "batch_id": batch_id_,
            "type": type_,
            "quantity": Decimal(quantity),
            "reason_code": reason,
            "occurred_at": occurred_at,
            "updated_at": occurred_at,
        })
        return occurred_at

    def hist_event_time(received_at, max_days):
        max_days = max(1, max_days)
        d = rng.randint(1, max_days)
        t = received_at + timedelta(days=d, hours=rng.randint(1, 10), minutes=rng.randint(0, 59))
        if t >= NOW - timedelta(minutes=10):
            t = NOW - timedelta(minutes=rng.randint(10, 120))
        if t <= received_at + timedelta(minutes=30):
            t = received_at + timedelta(minutes=45)
        return min(t, NOW - timedelta(minutes=2))

    for meta in batches_meta:
        b = meta["batch"]
        kind = meta["kind"]
        qty_in = meta["received_qty"]
        received_at = b["received_at"]
        quality = b["quality_status"]
        balance = qty_in

        receipt_time = clamp(received_at + timedelta(minutes=rng.randint(15, 90)))
        add_movement(b["batch_id"], "receipt", qty_in, None, receipt_time)

        if quality == "rejected":
            t = clamp(receipt_time + timedelta(hours=rng.randint(2, 20)))
            add_movement(b["batch_id"], "write_off", -qty_in, "quality", t)
            balance = 0
        elif quality in ("quarantine", "on_inspection"):
            # приход есть, но партия не принята — расход не оформляется
            balance = qty_in
        elif kind == "historical":
            wo_total = int(qty_in * rng.uniform(0.015, 0.06)) if rng.random() < 0.85 else 0
            wo_total = min(wo_total, qty_in - 1)
            issue_total = qty_in - wo_total
            days_span = max(1, (NOW - received_at).days)
            events = []
            if wo_total > 0:
                events.append(("write_off", -wo_total, rng.choice(["expired", "damaged", "quality"]),
                               hist_event_time(received_at, min(12, days_span))))
            k = rng.randint(2, 6)
            weights = [rng.uniform(0.5, 1.5) for _ in range(k)]
            wsum = sum(weights)
            parts = [int(round(issue_total * w / wsum)) for w in weights]
            parts[-1] = issue_total - sum(parts[:-1])
            for part in parts:
                if part <= 0:
                    continue
                events.append(("issue", -part, "order", hist_event_time(received_at, min(20, days_span))))
            events.sort(key=lambda e: e[3])
            for type_, delta, reason, t in events:
                add_movement(b["batch_id"], type_, delta, reason, t)
            balance = 0
        else:  # current, accepted
            days_span = max(1, (NOW - received_at).days)
            events = []
            issue_total = int(qty_in * rng.uniform(0.10, 0.30))
            k = rng.randint(1, min(4, max(1, days_span)))
            weights = [rng.uniform(0.5, 1.5) for _ in range(k)]
            wsum = sum(weights)
            parts = [int(round(issue_total * w / wsum)) for w in weights]
            for part in parts:
                if part <= 0:
                    continue
                events.append(("issue", -part, "order", hist_event_time(received_at, min(18, days_span))))
            if rng.random() < 0.22:
                wo = max(1, int(qty_in * rng.uniform(0.005, 0.03)))
                reason = "expired" if b["expires_at"] and b["expires_at"] <= NOW + timedelta(days=3) else rng.choice(["damaged", "quality"])
                events.append(("write_off", -wo, reason, hist_event_time(received_at, min(18, days_span))))
            if rng.random() < 0.06:
                events.append(("return", max(1, int(qty_in * rng.uniform(0.005, 0.015))), "order_return",
                               hist_event_time(received_at, min(18, days_span))))
            if rng.random() < 0.06:
                events.append(("adjustment", rng.choice([-2, -1, 1, 2]), "inventory",
                               hist_event_time(received_at, min(18, days_span))))
            events.sort(key=lambda e: e[3])
            for type_, delta, reason, t in events:
                if balance + delta < 0:
                    continue
                add_movement(b["batch_id"], type_, delta, reason, t)
                balance += delta
        meta["on_hand"] = balance
        # updated_at партии = максимум из приёмки, осмотра и последнего движения
        last_t = max([received_at, b["inspected_at"] or received_at] +
                     [m["occurred_at"] for m in movements if m["batch_id"] == b["batch_id"]])
        b["updated_at"] = min(last_t, NOW - timedelta(minutes=1))

    return materials, batches, movements, batches_meta


# ---------------------------------------------------------------------------
# 3. Fulfillment: templates, components, jobs, history
# ---------------------------------------------------------------------------

def gen_templates():
    templates = []
    components = []
    comp_id = 0
    for tid in range(1, 13):
        templates.append({
            "template_id": tid,
            "name": TEMPLATE_NAMES[tid],
            "version": "v2" if tid in (1, 7) else "v1",
            "updated_at": NOW - timedelta(days=rng.randint(5, 90), hours=rng.randint(1, 20)),
        })
        for material_id, qty in TEMPLATE_RECIPES[tid]:
            comp_id += 1
            components.append({
                "component_id": comp_id,
                "template_id": tid,
                "material_id": material_id,
                "quantity": Decimal(qty),
                "updated_at": NOW - timedelta(days=rng.randint(1, 30), hours=rng.randint(1, 20)),
            })
    return templates, components


def gen_jobs_and_history(orders):
    jobs = []
    history = []
    history_id = 0
    job_id = 0
    route_seq = 0

    def add_history(job_id_, status, changed_at):
        nonlocal history_id
        changed_at = min(changed_at, NOW - timedelta(minutes=2))
        history_id += 1
        history.append({
            "history_id": history_id,
            "job_id": job_id_,
            "status": status,
            "changed_at": changed_at,
            "updated_at": changed_at,
        })

    for order in orders:
        if order["status"] not in ("completed", "in_fulfillment", "refunded"):
            continue
        paid_at = order["paid_at"]
        assert paid_at is not None, order
        job_id += 1
        created = clamp(paid_at + timedelta(minutes=rng.randint(1, 3)))
        note = next((it["custom_note"] for it in order["_items"] if it["custom_note"]), None)

        courier_type = "own" if rng.random() < 0.8 else "contractor"
        courier_ref = f"CR-{rng.randint(1, 15):02d}" if courier_type == "own" else f"EXT-{rng.randint(1, 4):02d}"

        job = {
            "job_id": job_id,
            "order_id": order["order_id"],
            "status": "created",
            "custom_note": note,
            "assembled_at": None,
            "packed_at": None,
            "handover_at": None,
            "delivered_at": None,
            "courier_ref": None,
            "courier_type": courier_type,
            "route_ref": None,
            "tracking_ref": None,
            "updated_at": created,
        }

        if order["status"] == "completed":
            t_assembled = created + timedelta(minutes=rng.randint(8, 35))
            t_packed = t_assembled + timedelta(minutes=rng.randint(8, 25))
            if rng.random() < 0.06:
                t_handover = paid_at + timedelta(minutes=rng.randint(125, 220))
                if t_handover <= t_packed:
                    t_handover = t_packed + timedelta(minutes=rng.randint(10, 30))
            else:
                t_handover = t_packed + timedelta(minutes=rng.randint(8, 35))
            t_delivered = t_handover + timedelta(minutes=rng.randint(15, 85))
            # укладываем всю цепочку в прошлое
            if t_delivered > NOW - timedelta(minutes=5):
                shift = t_delivered - (NOW - timedelta(minutes=5))
                t_assembled -= shift
                t_packed -= shift
                t_handover -= shift
                t_delivered -= shift
                if t_assembled < created:
                    t_assembled = created
                if t_packed < t_assembled:
                    t_packed = t_assembled
                if t_handover < t_packed:
                    t_handover = t_packed
                if t_delivered < t_handover:
                    t_delivered = t_handover
            route_seq += 1
            job.update({
                "status": "delivered",
                "assembled_at": t_assembled,
                "packed_at": t_packed,
                "handover_at": t_handover,
                "delivered_at": t_delivered,
                "courier_ref": courier_ref,
                "route_ref": f"RT-{t_handover.year}-{route_seq:04d}",
                "tracking_ref": f"TRK-{order['order_id']:06d}",
                "updated_at": t_delivered,
            })
            add_history(job_id, "created", created)
            add_history(job_id, "assembling", t_assembled)
            add_history(job_id, "packed", t_packed)
            add_history(job_id, "handed_over", t_handover)
            add_history(job_id, "delivered", t_delivered)

        elif order["status"] == "in_fulfillment":
            age_hours = (NOW - created).total_seconds() / 3600.0
            if age_hours < 2:
                stage = "created"
            else:
                stage = rng.choices(["created", "assembling", "packed"], weights=[0.35, 0.35, 0.30], k=1)[0]
            t_last = created
            add_history(job_id, "created", created)
            if stage in ("assembling", "packed"):
                t_assembled = min(created + timedelta(minutes=rng.randint(5, 30)), NOW - timedelta(minutes=3))
                t_assembled = max(t_assembled, created)
                job["assembled_at"] = t_assembled
                job["status"] = "assembling"
                t_last = t_assembled
                add_history(job_id, "assembling", t_assembled)
                if stage == "packed":
                    t_packed = min(t_assembled + timedelta(minutes=rng.randint(5, 20)), NOW - timedelta(minutes=2))
                    t_packed = max(t_packed, t_assembled)
                    job["packed_at"] = t_packed
                    job["status"] = "packed"
                    t_last = t_packed
                    add_history(job_id, "packed", t_packed)
            job["updated_at"] = t_last

        else:  # refunded
            cancelled_at = order["refund_at"]
            job["status"] = "cancelled"
            job["updated_at"] = cancelled_at
            add_history(job_id, "created", created)
            add_history(job_id, "cancelled", cancelled_at)

        jobs.append(job)
        order["updated_at"] = max(order["updated_at"], job["updated_at"])
        for it in order["_items"]:
            it["updated_at"] = order["updated_at"]

    return jobs, history


# ---------------------------------------------------------------------------
# 4. Reservations
# ---------------------------------------------------------------------------

def gen_reservations(orders, batches_meta):
    reservations = []
    reservation_id = 0
    active_by_batch = defaultdict(int)

    # индексы текущих принятых партий для FIFO-распределения
    current_batches = [
        meta for meta in batches_meta
        if meta["kind"] == "current" and meta["batch"]["quality_status"] == "accepted"
        and meta["on_hand"] > 0
    ]
    current_batches.sort(key=lambda m: (m["batch"]["expires_at"] or NOW, m["batch"]["batch_id"]))

    def add_reservation(batch_id, order_id, qty, status, expires_at, updated_at):
        nonlocal reservation_id
        reservation_id += 1
        reservations.append({
            "reservation_id": reservation_id,
            "batch_id": batch_id,
            "order_id": order_id,
            "quantity": Decimal(qty),
            "status": status,
            "expires_at": expires_at,
            "updated_at": min(updated_at, NOW - timedelta(minutes=1)),
        })

    recipe = {tid: [(mid, int(qty)) for mid, qty in comps] for tid, comps in TEMPLATE_RECIPES.items()}
    product_template = {i: p[4] for i, p in enumerate(PRODUCTS, start=1)}

    used_pairs = set()

    # исторические consumed-резервы для завершённых/возвращённых заказов
    all_batch_ids = [m["batch"]["batch_id"] for m in batches_meta]
    for order in orders:
        if order["status"] in ("completed", "refunded") and rng.random() < 0.6:
            n = rng.randint(1, 2)
            chosen = rng.sample(all_batch_ids, k=n)
            for bid in chosen:
                if (order["order_id"], bid) in used_pairs:
                    continue
                used_pairs.add((order["order_id"], bid))
                qty = rng.randint(1, 5)
                add_reservation(bid, order["order_id"], qty, "consumed",
                                order["created_at"] + timedelta(minutes=30),
                                order["updated_at"])

    # released-резервы для отменённых/неоплаченных
    for order in orders:
        if order["status"] in ("payment_failed", "cancelled") and rng.random() < 0.7:
            n = rng.randint(1, 2)
            chosen = rng.sample(all_batch_ids, k=n)
            for bid in chosen:
                if (order["order_id"], bid) in used_pairs:
                    continue
                used_pairs.add((order["order_id"], bid))
                qty = rng.randint(1, 5)
                add_reservation(bid, order["order_id"], qty, "released",
                                order["created_at"] + timedelta(minutes=30),
                                order["updated_at"])

    # активные/подтверждённые резервы для recent-заказов, ожидающих сборки.
    # Заказ получает резервы только если его потребность полностью покрывается
    # доступными (не просроченными и не занятыми) партиями — как в реальном PUT /reservations.
    pending_orders = [o for o in orders if o["status"] in (
        "reserved", "paid_pending_fulfillment", "in_fulfillment")]
    for order in pending_orders:
        demand = defaultdict(int)
        for it in order["_items"]:
            tid = product_template[it["product_id"]]
            for mid, q in recipe[tid]:
                demand[mid] += q * it["quantity"]

        plan = defaultdict(list)  # batch_id -> qty
        shortage = False
        for mid, need in sorted(demand.items()):
            candidates = [m for m in current_batches if m["batch"]["material_id"] == mid]
            for meta in candidates:
                if need <= 0:
                    break
                if meta["batch"]["expires_at"] and meta["batch"]["expires_at"] <= NOW:
                    continue
                bid = meta["batch"]["batch_id"]
                if (order["order_id"], bid) in used_pairs:
                    continue
                avail = meta["on_hand"] - active_by_batch[bid]
                if avail <= 0:
                    continue
                take = min(need, avail)
                plan[bid].append(take)
                need -= take
            if need > 0:
                shortage = True
                break
        if shortage:
            continue

        for mid in demand:
            for meta in current_batches:
                if meta["batch"]["material_id"] != mid:
                    continue
                bid = meta["batch"]["batch_id"]
                for take in plan.get(bid, []):
                    used_pairs.add((order["order_id"], bid))
                    status = "active" if order["status"] == "reserved" else "confirmed"
                    expires_at = NOW + timedelta(hours=rng.randint(2, 12))
                    add_reservation(bid, order["order_id"], take, status, expires_at, order["updated_at"])
                    active_by_batch[bid] += take

    return reservations


# ---------------------------------------------------------------------------
# 5. Запись SQL
# ---------------------------------------------------------------------------

def write_sales_sql(out_dir: Path, customers, products, orders, items):
    parts = ["-- sales_db seed data (generated by scripts/generate_seed_data.py, deterministic)\nBEGIN;\n\n"]
    parts.append(sql_insert("customers", ["customer_id", "segment", "created_at", "updated_at"],
                            [(c["customer_id"], c["segment"], c["created_at"], c["updated_at"]) for c in customers]))
    parts.append(sql_insert("products", ["product_id", "name", "category", "season", "price",
                                         "published_qty", "published_at", "template_id", "updated_at"],
                            [(p["product_id"], p["name"], p["category"], p["season"], p["price"],
                              p["published_qty"], p["published_at"], p["template_id"], p["updated_at"])
                             for p in products]))
    parts.append(sql_insert("orders", ["order_id", "customer_id", "channel", "status", "payment_id",
                                       "paid_at", "refund_at", "total_amount", "promised_from", "promised_to",
                                       "nps_score", "feedback_at", "created_at", "updated_at"],
                            [(o["order_id"], o["customer_id"], o["channel"], o["status"], o["payment_id"],
                              o["paid_at"], o["refund_at"], o["total_amount"], o["promised_from"],
                              o["promised_to"], o["nps_score"], o["feedback_at"], o["created_at"],
                              o["updated_at"]) for o in orders]))
    parts.append(sql_insert("order_items", ["order_item_id", "order_id", "product_id", "quantity",
                                            "unit_price", "discount_amount", "custom_note", "updated_at"],
                            [(i["order_item_id"], i["order_id"], i["product_id"], i["quantity"],
                              i["unit_price"], i["discount_amount"], i["custom_note"], i["updated_at"])
                             for i in items]))
    parts.append(sql_reset_sequence("customers", "customer_id"))
    parts.append(sql_reset_sequence("products", "product_id"))
    parts.append(sql_reset_sequence("orders", "order_id"))
    parts.append(sql_reset_sequence("order_items", "order_item_id"))
    parts.append("COMMIT;\n")
    (out_dir / "sales_seed.sql").write_text("".join(parts), encoding="utf-8")


def write_stock_sql(out_dir: Path, materials, batches, movements, reservations):
    parts = ["-- stock_db seed data (generated by scripts/generate_seed_data.py, deterministic)\nBEGIN;\n\n"]
    parts.append(sql_insert("materials", ["material_id", "name", "unit", "category", "updated_at"],
                            [(m["material_id"], m["name"], m["unit"], m["category"], m["updated_at"])
                             for m in materials]))
    parts.append(sql_insert("batches", ["batch_id", "material_id", "supplier_ref", "purchase_ref",
                                        "planned_qty", "planned_at", "unit_cost", "received_at", "expires_at",
                                        "quality_status", "location", "last_temperature", "last_humidity",
                                        "inspected_at", "updated_at"],
                            [(b["batch_id"], b["material_id"], b["supplier_ref"], b["purchase_ref"],
                              b["planned_qty"], b["planned_at"], b["unit_cost"], b["received_at"],
                              b["expires_at"], b["quality_status"], b["location"], b["last_temperature"],
                              b["last_humidity"], b["inspected_at"], b["updated_at"]) for b in batches]))
    parts.append(sql_insert("inventory_movements", ["movement_id", "batch_id", "type", "quantity",
                                                    "reason_code", "occurred_at", "updated_at"],
                            [(m["movement_id"], m["batch_id"], m["type"], m["quantity"],
                              m["reason_code"], m["occurred_at"], m["updated_at"]) for m in movements]))
    parts.append(sql_insert("reservations", ["reservation_id", "batch_id", "order_id", "quantity",
                                             "status", "expires_at", "updated_at"],
                            [(r["reservation_id"], r["batch_id"], r["order_id"], r["quantity"],
                              r["status"], r["expires_at"], r["updated_at"]) for r in reservations]))
    parts.append(sql_reset_sequence("materials", "material_id"))
    parts.append(sql_reset_sequence("batches", "batch_id"))
    parts.append(sql_reset_sequence("inventory_movements", "movement_id"))
    parts.append(sql_reset_sequence("reservations", "reservation_id"))
    parts.append("COMMIT;\n")
    (out_dir / "stock_seed.sql").write_text("".join(parts), encoding="utf-8")


def write_fulfillment_sql(out_dir: Path, templates, components, jobs, history):
    parts = ["-- fulfillment_db seed data (generated by scripts/generate_seed_data.py, deterministic)\nBEGIN;\n\n"]
    parts.append(sql_insert("bouquet_templates", ["template_id", "name", "version", "updated_at"],
                            [(t["template_id"], t["name"], t["version"], t["updated_at"]) for t in templates]))
    parts.append(sql_insert("template_components", ["component_id", "template_id", "material_id",
                                                    "quantity", "updated_at"],
                            [(c["component_id"], c["template_id"], c["material_id"], c["quantity"],
                              c["updated_at"]) for c in components]))
    parts.append(sql_insert("fulfillment_jobs", ["job_id", "order_id", "status", "custom_note",
                                                 "assembled_at", "packed_at", "handover_at", "delivered_at",
                                                 "courier_ref", "courier_type", "route_ref", "tracking_ref",
                                                 "updated_at"],
                            [(j["job_id"], j["order_id"], j["status"], j["custom_note"], j["assembled_at"],
                              j["packed_at"], j["handover_at"], j["delivered_at"], j["courier_ref"],
                              j["courier_type"], j["route_ref"], j["tracking_ref"], j["updated_at"])
                             for j in jobs]))
    parts.append(sql_insert("fulfillment_status_history", ["history_id", "job_id", "status",
                                                           "changed_at", "updated_at"],
                            [(h["history_id"], h["job_id"], h["status"], h["changed_at"], h["updated_at"])
                             for h in history]))
    parts.append(sql_reset_sequence("bouquet_templates", "template_id"))
    parts.append(sql_reset_sequence("template_components", "component_id"))
    parts.append(sql_reset_sequence("fulfillment_jobs", "job_id"))
    parts.append(sql_reset_sequence("fulfillment_status_history", "history_id"))
    parts.append("COMMIT;\n")
    (out_dir / "fulfillment_seed.sql").write_text("".join(parts), encoding="utf-8")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_out = Path(__file__).resolve().parent.parent / "db" / "sql"
    parser.add_argument("--out-dir", default=str(default_out), help="каталог для seed SQL-файлов")
    args = parser.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    customers = gen_customers()
    products = gen_products()
    orders, items = gen_orders(customers, products)
    materials, batches, movements, batches_meta = gen_stock()
    templates, components = gen_templates()
    jobs, history = gen_jobs_and_history(orders)
    reservations = gen_reservations(orders, batches_meta)

    write_sales_sql(out_dir, customers, products, orders, items)
    write_stock_sql(out_dir, materials, batches, movements, reservations)
    write_fulfillment_sql(out_dir, templates, components, jobs, history)

    # --- сводка и проверки согласованности ---
    from collections import Counter
    status_counts = Counter(o["status"] for o in orders)
    print(f"sales:       customers={len(customers)} products={len(products)} orders={len(orders)} "
          f"order_items={len(items)}")
    print("  order statuses:", dict(sorted(status_counts.items())))
    print(f"stock:       materials={len(materials)} batches={len(batches)} movements={len(movements)} "
          f"reservations={len(reservations)}")
    kinds = Counter(m["kind"] for m in batches_meta)
    print(f"  batches meta: {dict(kinds)}, expected={len(batches) - len(batches_meta)}")
    print(f"  reservations by status: {dict(Counter(r['status'] for r in reservations))}")
    print(f"fulfillment: templates={len(templates)} components={len(components)} jobs={len(jobs)} "
          f"history={len(history)}")
    print("  job statuses:", dict(Counter(j["status"] for j in jobs)))

    # Проверки
    assert len({o["order_id"] for o in orders}) == len(orders)
    assert len({j["order_id"] for j in jobs}) == len(jobs)
    assert len({b["batch_id"] for b in batches}) == len(batches)
    for o in orders:
        assert o["total_amount"] == sum(
            (it["quantity"] * it["unit_price"] - it["discount_amount"] for it in o["_items"]),
            Decimal("0.00")), o["order_id"]
        if o["status"] in ("completed", "in_fulfillment", "paid_pending_fulfillment", "refunded"):
            assert o["paid_at"] is not None
        assert o["updated_at"] <= NOW
    for meta in batches_meta:
        bal = sum(m["quantity"] for m in movements if m["batch_id"] == meta["batch"]["batch_id"])
        assert bal == meta["on_hand"] >= 0, (meta["batch"]["batch_id"], bal, meta["on_hand"])
    active = Counter()
    for r in reservations:
        if r["status"] in ("active", "confirmed"):
            active[r["batch_id"]] += int(r["quantity"])
    for meta in batches_meta:
        bid = meta["batch"]["batch_id"]
        assert active[bid] <= meta["on_hand"], (bid, active[bid], meta["on_hand"])
    for j in jobs:
        if j["status"] == "delivered":
            assert j["delivered_at"] is not None and j["handover_at"] is not None
            assert j["delivered_at"] >= j["handover_at"]
    print("consistency checks: OK")


if __name__ == "__main__":
    main()
