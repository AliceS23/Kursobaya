#!/usr/bin/env python3
"""Генератор недостающих схем для пояснительной записки (SVG -> PNG).

Схемы:
  er_sales_db.png, er_stock_db.png, er_fulfillment_db.png — ER-диаграммы трёх БД
  er_overview.png            — обзор трёх БД и внешних ссылок (database per service)
  dfd_operational.png        — DFD операционного слоя (Д2.1)
  dfd_analytics.png          — DFD аналитического слоя (Д2.1а)
  star_schema.png            — звёздная схема витрин ClickHouse
  deployment.png             — схема развёртывания прототипа (Docker Compose)
  circuit_breaker.png        — автомат состояний Circuit Breaker
  sequence_scenario.png      — sequence-диаграмма ключевого сценария
  bpmn_order_process.png     — BPMN-схема сквозного процесса заказа

Запуск:
    python3 scripts/build_figures.py [--only NAME[,NAME...]]
Результат: docs/figures/*.png и docs/figures/src/*.svg (+ .html для рендера).
"""
from __future__ import annotations

import argparse
import html
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "figures"
SRC_DIR = OUT_DIR / "src"

FONT = "Liberation Sans, Arial, DejaVu Sans, sans-serif"

# Палитра согласована с рисунками отчёта (image1–image5 .docx)
C = {
    "stroke": "#596A78",
    "text": "#1F2937",
    "muted": "#52606D",
    "blue_fill": "#D9EAF7",
    "blue_line": "#3D6B99",
    "purple_fill": "#E5E0F2",
    "purple_line": "#6B5B95",
    "green_fill": "#DFF0EA",
    "green_line": "#4A8A73",
    "gray_fill": "#F3F4F6",
    "gray_line": "#7B8794",
    "group_fill": "#F8FAFC",
    "white": "#FFFFFF",
    "orange_fill": "#FFF1D6",
    "orange_line": "#B7791F",
    "red_fill": "#FBE3E3",
    "red_line": "#B4463F",
    "yellow_fill": "#FFF3D6",
    "yellow_line": "#9A7B1F",
    "header_blue": "#BCD7EE",
    "header_green": "#B7DDCE",
    "header_purple": "#CFC5E6",
    "header_gray": "#DDE1E6",
    "header_orange": "#F5D9A8",
    "header_red": "#F1C4C0",
}


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def text_width(s: str, size: float) -> float:
    """Оценка ширины строки в пикселях (консервативно для кириллицы)."""
    return len(s) * size * 0.56


class Svg:
    def __init__(self, width: int, height: int) -> None:
        self.w = width
        self.h = height
        self.parts: list[str] = []
        self.defs: list[str] = []
        self._marker_id = 0

    # --- примитивы ---------------------------------------------------------
    def add(self, raw: str) -> None:
        self.parts.append(raw)

    def rect(self, x, y, w, h, fill=C["white"], stroke=C["stroke"], sw=1.5, rx=10,
             dash: str | None = None, opacity: float = 1.0) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" ry="{rx}" '
            f'fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )

    def text(self, x, y, s, size=13, anchor="middle", weight="normal", fill=C["text"],
             style="normal") -> None:
        self.add(
            f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="{weight}" font-style="{style}" fill="{fill}" '
            f'text-anchor="{anchor}" dominant-baseline="middle">{esc(s)}</text>'
        )

    def mtext(self, cx, cy, lines: Iterable[str], size=13, lh=1.25, anchor="middle",
              weight="normal", fill=C["text"], style="normal") -> None:
        lines = list(lines)
        total = lh * size * (len(lines) - 1)
        y0 = cy - total / 2
        for i, line in enumerate(lines):
            if line is None:
                continue
            self.text(cx, y0 + i * lh * size, line, size=size, anchor=anchor,
                      weight=weight, fill=fill, style=style)

    def line(self, x1, y1, x2, y2, color=C["stroke"], sw=1.5, dash: str | None = None) -> None:
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" '
                 f'stroke-width="{sw}"{d}/>')

    def path(self, pts: list[tuple[float, float]], color=C["stroke"], sw=1.6,
             dash: str | None = None, fill="none", radius: float = 8) -> None:
        """Ломаная с прямыми углами и скруглениями (или прямая, если 2 точки)."""
        pts = [(float(x), float(y)) for x, y in pts]
        if len(pts) == 2:
            d = f"M {pts[0][0]:.1f} {pts[0][1]:.1f} L {pts[1][0]:.1f} {pts[1][1]:.1f}"
        else:
            segs = []
            segs.append(f"M {pts[0][0]:.1f} {pts[0][1]:.1f}")
            for i in range(1, len(pts) - 1):
                p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
                v1 = (p1[0] - p0[0], p1[1] - p0[1])
                v2 = (p2[0] - p1[0], p2[1] - p1[1])
                l1 = max(1e-6, (v1[0] ** 2 + v1[1] ** 2) ** 0.5)
                l2 = max(1e-6, (v2[0] ** 2 + v2[1] ** 2) ** 0.5)
                r = min(radius, l1 / 2, l2 / 2)
                a = (p1[0] - v1[0] / l1 * r, p1[1] - v1[1] / l1 * r)
                b = (p1[0] + v2[0] / l2 * r, p1[1] + v2[1] / l2 * r)
                segs.append(f"L {a[0]:.1f} {a[1]:.1f}")
                segs.append(f"Q {p1[0]:.1f} {p1[1]:.1f} {b[0]:.1f} {b[1]:.1f}")
            segs.append(f"L {pts[-1][0]:.1f} {pts[-1][1]:.1f}")
            d = " ".join(segs)
        dd = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<path d="{d}" fill="{fill}" stroke="{color}" stroke-width="{sw}" '
                 f'stroke-linecap="round" stroke-linejoin="round"{dd}/>')

    def _arrowhead(self, p_from, p_to, color, size=10) -> None:
        x1, y1 = p_from
        x2, y2 = p_to
        dx, dy = x2 - x1, y2 - y1
        length = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        base = (x2 - ux * size, y2 - uy * size)
        left = (base[0] + px * size * 0.45, base[1] + py * size * 0.45)
        right = (base[0] - px * size * 0.45, base[1] - py * size * 0.45)
        self.add(f'<polygon points="{x2:.1f},{y2:.1f} {left[0]:.1f},{left[1]:.1f} '
                 f'{right[0]:.1f},{right[1]:.1f}" fill="{color}"/>')

    def arrow(self, pts: list[tuple[float, float]], *, color=C["stroke"], sw=1.6,
              dash: str | None = None, head_end=True, head_start=False,
              size=10) -> None:
        pts = [(float(x), float(y)) for x, y in pts]
        # укорачиваем конечные сегменты под наконечник
        draw_pts = list(pts)
        if head_end and len(draw_pts) >= 2:
            p1, p2 = draw_pts[-2], draw_pts[-1]
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            l = max(1e-6, (dx * dx + dy * dy) ** 0.5)
            draw_pts[-1] = (p2[0] - dx / l * (size * 0.8), p2[1] - dy / l * (size * 0.8))
        if head_start and len(draw_pts) >= 2:
            p1, p2 = draw_pts[1], draw_pts[0]
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            l = max(1e-6, (dx * dx + dy * dy) ** 0.5)
            draw_pts[0] = (p2[0] - dx / l * (size * 0.8), p2[1] - dy / l * (size * 0.8))
        self.path(draw_pts, color=color, sw=sw, dash=dash)
        if head_end:
            self._arrowhead(pts[-2], pts[-1], color, size)
        if head_start:
            self._arrowhead(pts[1], pts[0], color, size)

    def label(self, x, y, s, size=11, color=C["text"], anchor="middle", bg=True,
              weight="normal", pad=3, opacity=0.92) -> None:
        w = text_width(s, size) + pad * 2
        h = size * 1.35
        if anchor == "middle":
            bx = x - w / 2
        elif anchor == "start":
            bx = x - pad
        else:  # end
            bx = x - w + pad
        if bg:
            self.add(f'<rect x="{bx:.1f}" y="{y - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" '
                     f'rx="3" fill="#ffffff" fill-opacity="{opacity}"/>')
        tx = x if anchor == "middle" else (x if anchor == "start" else x)
        self.text(tx, y, s, size=size, anchor=anchor, fill=color, weight=weight)

    def label_lines(self, cx, cy, lines, size=11, color=C["text"], lh=1.25,
                    weight="normal") -> None:
        lines = list(lines)
        widths = [text_width(s, size) for s in lines]
        w = max(widths) + 8
        h = len(lines) * size * lh + 4
        self.add(f'<rect x="{cx - w / 2:.1f}" y="{cy - h / 2:.1f}" width="{w:.1f}" '
                 f'height="{h:.1f}" rx="3" fill="#ffffff" fill-opacity="0.92"/>')
        self.mtext(cx, cy, lines, size=size, lh=lh, fill=color, weight=weight)

    def group_box(self, x, y, w, h, title: str, *, fill=C["group_fill"],
                  stroke=C["stroke"], dash="6 4", title_size=12, title_color=C["muted"]) -> None:
        self.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.2, rx=8, dash=dash)
        self.text(x + 12, y + 16, title, size=title_size, anchor="start", fill=title_color,
                  weight="bold")

    def svg(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}">\n'
            f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#ffffff"/>\n'
            + "\n".join(self.parts) + "\n</svg>\n"
        )

    def save(self, name: str) -> Path:
        SRC_DIR.mkdir(parents=True, exist_ok=True)
        svg_path = SRC_DIR / f"{name}.svg"
        svg_path.write_text(self.svg(), encoding="utf-8")
        html_path = SRC_DIR / f"{name}.html"
        html_path.write_text(
            "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
            "<style>html,body{margin:0;padding:0;background:#fff}svg{display:block}</style>"
            f"</head><body>{self.svg()}</body></html>",
            encoding="utf-8",
        )
        png_path = OUT_DIR / f"{name}.png"
        cmd = [
            "firefox", "--headless", "--screenshot", str(png_path),
            f"--window-size={self.w},{self.h}", html_path.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if not png_path.exists():
            raise RuntimeError(f"firefox failed for {name}: {res.stderr[-500:]}")
        print(f"  {name}.png  {self.w}x{self.h}  ({png_path.stat().st_size // 1024} KB)")
        return png_path


# ===========================================================================
# 1. ER-диаграммы
# ===========================================================================

ROW_H = 22
HEADER_H = 34


class ERTable:
    def __init__(self, name: str, columns: list[tuple[str, str, str]], x: int, y: int,
                 w: int = 330, fill: str = C["blue_fill"], header: str = C["header_blue"]):
        self.name = name
        self.columns = columns  # (column, key, type)
        self.x, self.y, self.w = x, y, w
        self.h = HEADER_H + len(columns) * ROW_H + 10
        self.fill = fill
        self.header = header

    def row_cy(self, col_name: str) -> float:
        for i, (col, _k, _t) in enumerate(self.columns):
            if col == col_name:
                return self.y + HEADER_H + i * ROW_H + ROW_H / 2
        raise KeyError(f"{self.name}.{col_name}")

    def left(self, col_name: str) -> tuple[float, float]:
        return (self.x, self.row_cy(col_name))

    def right(self, col_name: str) -> tuple[float, float]:
        return (self.x + self.w, self.row_cy(col_name))

    def top_at(self, x: float) -> tuple[float, float]:
        return (x, self.y)

    def bottom_at(self, x: float) -> tuple[float, float]:
        return (x, self.y + self.h)

    def draw(self, svg: Svg) -> None:
        x, y, w, h = self.x, self.y, self.w, self.h
        svg.rect(x, y, w, h, fill=self.fill, stroke=C["stroke"], sw=1.6, rx=8)
        svg.add(
            f'<path d="M {x+8} {y} L {x+w-8} {y} Q {x+w} {y} {x+w} {y+8} '
            f'L {x+w} {y+HEADER_H} L {x} {y+HEADER_H} L {x} {y+8} Q {x} {y} {x+8} {y} Z" '
            f'fill="{self.header}" stroke="{C["stroke"]}" stroke-width="1.2"/>'
        )
        svg.text(x + w / 2, y + HEADER_H / 2, self.name, size=14, weight="bold",
                 fill=C["text"])
        for i, (col, key, typ) in enumerate(self.columns):
            cy = y + HEADER_H + i * ROW_H + ROW_H / 2
            if i > 0:
                svg.line(x + 1, y + HEADER_H + i * ROW_H, x + w - 1, y + HEADER_H + i * ROW_H,
                         color="#C5D3DE", sw=0.6)
            key_color = {"PK": "#1F4E79", "FK": "#6B4FA0", "внеш": "#9C5A12"}.get(key, C["text"])
            if key:
                svg.text(x + 8, cy, key, size=9.5, anchor="start", weight="bold", fill=key_color)
            svg.text(x + 54, cy, col, size=12, anchor="start",
                     weight="bold" if key == "PK" else "normal",
                     fill="#111827" if key == "PK" else C["text"])
            svg.text(x + w - 8, cy, typ, size=10.5, anchor="end", fill=C["muted"])


def er_link(svg: Svg, points: list[tuple[float, float]], *, parent_label="1",
            child_label="N", color=C["stroke"], dash: str | None = None) -> None:
    """Линия связи 1:N; подписи «1» (родитель, начало) и «N» (потомок, конец).

    Направление смещения подписи считается от соответствующего конца внутрь
    первого/последнего сегмента (а не по первому сегменту для обоих концов).
    """
    svg.path(points, color=color, sw=1.5, dash=dash)
    p0, p1 = points[0], points[-1]

    def unit(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        return dx / ln, dy / ln

    ux0, uy0 = unit(p0, points[1])
    ux1, uy1 = unit(p1, points[-2])
    lx0 = p0[0] + ux0 * 16 - uy0 * 13
    ly0 = p0[1] + uy0 * 16 + ux0 * 13
    lx1 = p1[0] + ux1 * 16 - uy1 * 13
    ly1 = p1[1] + uy1 * 16 + ux1 * 13
    svg.text(lx0, ly0, parent_label, size=12.5, weight="bold", fill=color)
    svg.text(lx1, ly1, child_label, size=12.5, weight="bold", fill=color)


def col(name, key="", typ="") -> tuple[str, str, str]:
    return (name, key, typ)


def build_er_sales() -> Svg:
    s = Svg(1400, 900)
    customers = ERTable("customers (sales_db)", [
        col("customer_id", "PK", "INTEGER"),
        col("segment", "", "TEXT"),
        col("created_at", "", "TIMESTAMPTZ"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=50, y=50, w=370)
    orders = ERTable("orders (sales_db)", [
        col("order_id", "PK", "INTEGER"),
        col("customer_id", "FK", "INTEGER"),
        col("channel", "", "TEXT"),
        col("status", "", "TEXT"),
        col("payment_id", "", "TEXT"),
        col("paid_at", "", "TIMESTAMPTZ"),
        col("refund_at", "", "TIMESTAMPTZ"),
        col("total_amount", "", "NUMERIC(12,2)"),
        col("promised_from", "", "TIMESTAMPTZ"),
        col("promised_to", "", "TIMESTAMPTZ"),
        col("nps_score", "", "SMALLINT"),
        col("feedback_at", "", "TIMESTAMPTZ"),
        col("created_at", "", "TIMESTAMPTZ"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=50, y=300, w=440)
    products = ERTable("products (sales_db)", [
        col("product_id", "PK", "INTEGER"),
        col("name", "", "TEXT"),
        col("category", "", "TEXT"),
        col("season", "", "TEXT"),
        col("price", "", "NUMERIC(10,2)"),
        col("published_qty", "", "INTEGER"),
        col("published_at", "", "TIMESTAMPTZ"),
        col("template_id", "внеш", "INTEGER"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=940, y=50, w=420)
    order_items = ERTable("order_items (sales_db)", [
        col("order_item_id", "PK", "INTEGER"),
        col("order_id", "FK", "INTEGER"),
        col("product_id", "FK", "INTEGER"),
        col("quantity", "", "INTEGER"),
        col("unit_price", "", "NUMERIC(10,2)"),
        col("discount_amount", "", "NUMERIC(12,2)"),
        col("custom_note", "", "TEXT"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=940, y=420, w=420)

    for t in (customers, products, orders, order_items):
        t.draw(s)

    # customers 1:N orders — вертикально по x=250
    er_link(s, [customers.bottom_at(250), orders.top_at(250)])

    # orders 1:N order_items — из правого края orders в левый край order_items
    y_ord = orders.row_cy("order_id")
    y_item = order_items.row_cy("order_id")
    er_link(s, [(orders.x + orders.w, y_ord), (690, y_ord), (690, y_item),
                (order_items.x, y_item)])

    # products 1:N order_items — вертикально по x=1320
    er_link(s, [products.bottom_at(1320), order_items.top_at(1320)])

    # внешняя ссылка template_id (пометка под таблицей)
    s.text(products.x, products.y + products.h + 18,
           "▲ template_id → fulfillment_db.bouquet_templates (внешняя ссылка)",
           size=10.5, anchor="start", fill="#9C5A12")

    s.group_box(50, 790, 1310, 82, "Примечания", fill="#FFFFFF", dash="4 3")
    s.text(64, 818, "• FK действуют только внутри sales_db; template_id — внешняя ссылка на fulfillment_db "
                    "(проверяется через API, сквозных FK между БД нет).", size=12, anchor="start")
    s.text(64, 844, "• Поля updated_at используются для инкрементальной выгрузки ETL "
                    "(курсор (updated_at, id)); ограничения CHECK/UNIQUE — в db/sql/sales_schema.sql.",
           size=12, anchor="start")
    return s


def build_er_stock() -> Svg:
    s = Svg(1400, 900)
    materials = ERTable("materials (stock_db)", [
        col("material_id", "PK", "INTEGER"),
        col("name", "", "TEXT"),
        col("unit", "", "TEXT"),
        col("category", "", "TEXT"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=50, y=60, w=370)
    batches = ERTable("batches (stock_db)", [
        col("batch_id", "PK", "INTEGER"),
        col("material_id", "FK", "INTEGER"),
        col("supplier_ref", "", "TEXT"),
        col("purchase_ref", "", "TEXT"),
        col("planned_qty", "", "NUMERIC(12,3)"),
        col("planned_at", "", "DATE"),
        col("unit_cost", "", "NUMERIC(10,2)"),
        col("received_at", "", "TIMESTAMPTZ"),
        col("expires_at", "", "TIMESTAMPTZ"),
        col("quality_status", "", "TEXT"),
        col("location", "", "TEXT"),
        col("last_temperature", "", "NUMERIC(5,2)"),
        col("last_humidity", "", "NUMERIC(5,2)"),
        col("inspected_at", "", "TIMESTAMPTZ"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=940, y=50, w=420)
    movements = ERTable("inventory_movements (stock_db)", [
        col("movement_id", "PK", "INTEGER"),
        col("batch_id", "FK", "INTEGER"),
        col("type", "", "TEXT"),
        col("quantity", "", "NUMERIC(12,3)"),
        col("reason_code", "", "TEXT"),
        col("occurred_at", "", "TIMESTAMPTZ"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=50, y=520, w=420)
    reservations = ERTable("reservations (stock_db)", [
        col("reservation_id", "PK", "INTEGER"),
        col("batch_id", "FK", "INTEGER"),
        col("order_id", "внеш", "INTEGER"),
        col("quantity", "", "NUMERIC(12,3)"),
        col("status", "", "TEXT"),
        col("expires_at", "", "TIMESTAMPTZ"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=940, y=500, w=420)

    for t in (materials, batches, movements, reservations):
        t.draw(s)

    # materials 1:N batches: справа из materials, влево в batches
    ym = materials.row_cy("material_id")
    yb = batches.row_cy("material_id")
    er_link(s, [(materials.x + materials.w, ym), (700, ym), (700, yb),
                (batches.x, yb)])

    # batches 1:N inventory_movements: сверху вниз по коридору x=740 -> в верх движения
    x_mv = movements.x + movements.w - 70  # 400
    er_link(s, [(batches.x + 60, batches.y + batches.h), (batches.x + 60, 500),
                (x_mv, 500), movements.top_at(x_mv)])

    # batches 1:N reservations: вертикально по x=1150
    er_link(s, [batches.bottom_at(1150), reservations.top_at(1150)])

    # внешняя ссылка order_id
    s.text(reservations.x, reservations.y + reservations.h + 16,
           "▲ order_id → sales_db.orders.order_id",
           size=10.5, anchor="start", fill="#9C5A12")
    s.text(reservations.x, reservations.y + reservations.h + 32,
           "   (внешняя ссылка, через API; UNIQUE(order_id, batch_id))",
           size=10.5, anchor="start", fill="#9C5A12")
    s.text(700, 486, "UNIQUE(order_id, batch_id) — идемпотентный резерв", size=10.5,
           anchor="middle", fill=C["muted"])

    s.group_box(50, 800, 1310, 84, "Примечания", fill="#FFFFFF", dash="4 3")
    s.text(64, 828, "• quantity в inventory_movements знаковое: приход (receipt/return) > 0, "
                    "расход (issue/write_off) < 0, adjustment — любой знак (CHECK в DDL).",
           size=12, anchor="start")
    s.text(64, 854, "• order_id в reservations — внешняя ссылка на sales_db.orders (через API). "
                    "Ротация партий при резерве — FIFO по expires_at.", size=12, anchor="start")
    return s


def build_er_fulfillment() -> Svg:
    s = Svg(1400, 860)
    templates = ERTable("bouquet_templates (fulfillment_db)", [
        col("template_id", "PK", "INTEGER"),
        col("name", "", "TEXT"),
        col("version", "", "TEXT"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=50, y=90, w=440)
    components = ERTable("template_components (fulfillment_db)", [
        col("component_id", "PK", "INTEGER"),
        col("template_id", "FK", "INTEGER"),
        col("material_id", "внеш", "INTEGER"),
        col("quantity", "", "NUMERIC(12,3)"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=900, y=90, w=440)
    jobs = ERTable("fulfillment_jobs (fulfillment_db)", [
        col("job_id", "PK", "INTEGER"),
        col("order_id", "внеш", "INTEGER"),
        col("status", "", "TEXT"),
        col("custom_note", "", "TEXT"),
        col("assembled_at", "", "TIMESTAMPTZ"),
        col("packed_at", "", "TIMESTAMPTZ"),
        col("handover_at", "", "TIMESTAMPTZ"),
        col("delivered_at", "", "TIMESTAMPTZ"),
        col("courier_ref", "", "TEXT"),
        col("courier_type", "", "TEXT"),
        col("route_ref", "", "TEXT"),
        col("tracking_ref", "", "TEXT"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=50, y=330, w=460)
    history = ERTable("fulfillment_status_history (fulfillment_db)", [
        col("history_id", "PK", "INTEGER"),
        col("job_id", "FK", "INTEGER"),
        col("status", "", "TEXT"),
        col("changed_at", "", "TIMESTAMPTZ"),
        col("updated_at", "", "TIMESTAMPTZ"),
    ], x=900, y=520, w=440)

    for t in (templates, components, jobs, history):
        t.draw(s)

    # templates 1:N components — дугой сверху
    y_t = templates.row_cy("template_id")
    x_c = components.x + 230
    er_link(s, [(templates.x + templates.w, y_t), (620, y_t), (620, 45),
                (x_c, 45), components.top_at(x_c)])

    # jobs 1:N history — справа от jobs вниз и в верх history
    y_j = jobs.row_cy("job_id")
    x_h = history.x + 230
    er_link(s, [(jobs.x + jobs.w, y_j), (720, y_j), (720, 470),
                (x_h, 470), history.top_at(x_h)])

    # внешние ссылки (пометки)
    s.text(jobs.x + 10, jobs.y + jobs.h + 18,
           "▲ order_id → sales_db.orders.order_id (внешняя ссылка; UNIQUE(order_id) — одно задание на заказ)",
           size=10.5, anchor="start", fill="#9C5A12")
    s.text(components.x + 10, components.y + components.h + 18,
           "▲ material_id → stock_db.materials.material_id (внешняя ссылка, через API)",
           size=10.5, anchor="start", fill="#9C5A12")

    s.group_box(50, 750, 1290, 92, "Примечания", fill="#FFFFFF", dash="4 3")
    s.text(64, 778, "• order_id в fulfillment_jobs (UNIQUE) и material_id в template_components — "
                    "внешние ссылки на sales_db и stock_db (через API).", size=12, anchor="start")
    s.text(64, 804, "• fulfillment_status_history хранит переходы статусов задания "
                    "(created → assembling → packed → handed_over → delivered / cancelled).",
           size=12, anchor="start")
    s.text(64, 828, "• CHECK-ограничения и индексы — в db/sql/fulfillment_schema.sql.",
           size=12, anchor="start")
    return s


def build_er_overview() -> Svg:
    """Обзор трёх БД (database per service): полный список колонок, ключи и внешние ссылки.

    Состав колонок взят из работающей PostgreSQL (information_schema): полный перечень
    с пометками PK / FK / внеш. Холст ~970 px, шрифт 16–18 px — при вставке в ПЗ
    (ширина 16,7 см) текст остаётся читаемым (~7,8 pt); высота растёт за счёт строк.
    """
    BT, HD = 16, 18          # тело / заголовок таблицы
    LH, HEAD = 22, 30
    tables = {
        "sales_db": ("sales_db (PostgreSQL)", C["blue_line"], "#F4F9FD", C["blue_fill"],
                     C["header_blue"], [
            ("customers", ["customer_id PK", "segment", "created_at", "updated_at"]),
            ("products", ["product_id PK", "name", "category", "season", "price",
                          "published_qty", "published_at", "template_id ① внеш", "updated_at"]),
            ("orders", ["order_id PK", "customer_id FK", "channel", "status", "payment_id",
                        "paid_at", "refund_at", "total_amount", "promised_from", "promised_to",
                        "nps_score", "feedback_at", "created_at", "updated_at"]),
            ("order_items", ["order_item_id PK", "order_id FK", "product_id FK", "quantity",
                             "unit_price", "discount_amount", "custom_note", "updated_at"]),
        ]),
        "stock_db": ("stock_db (PostgreSQL)", C["green_line"], "#F4FAF7", C["green_fill"],
                     C["header_green"], [
            ("materials", ["material_id PK", "name", "unit", "category", "updated_at"]),
            ("batches", ["batch_id PK", "material_id FK", "supplier_ref", "purchase_ref",
                         "planned_qty", "planned_at", "unit_cost", "received_at", "expires_at",
                         "quality_status", "location", "last_temperature", "last_humidity",
                         "inspected_at", "updated_at"]),
            ("inventory_movements", ["movement_id PK", "batch_id FK", "type", "quantity",
                                     "reason_code", "occurred_at", "updated_at"]),
            ("reservations", ["reservation_id PK", "batch_id FK", "order_id ② внеш", "quantity",
                              "status", "expires_at", "updated_at"]),
        ]),
        "fulfillment_db": ("fulfillment_db (PostgreSQL)", C["purple_line"], "#F7F5FC",
                           C["purple_fill"], C["header_purple"], [
            ("bouquet_templates", ["template_id PK", "name", "version", "updated_at"]),
            ("template_components", ["component_id PK", "template_id FK",
                                     "material_id ④ внеш", "quantity", "updated_at"]),
            ("fulfillment_jobs", ["job_id PK", "order_id ② внеш", "status", "custom_note",
                                  "assembled_at", "packed_at", "handover_at", "delivered_at",
                                  "courier_ref", "courier_type", "route_ref", "tracking_ref",
                                  "updated_at"]),
            ("fulfillment_status_history", ["history_id PK", "job_id FK", "status",
                                            "changed_at", "updated_at"]),
        ]),
    }
    REFS = [
        ("1", "products.template_id → bouquet_templates.template_id", "шаблон букета"),
        ("2", "orders.order_id → reservations.order_id", "резерв (UNIQUE по заказу)"),
        ("2", "orders.order_id → fulfillment_jobs.order_id", "задание (UNIQUE)"),
        ("4", "materials.material_id → template_components.material_id", "состав шаблона"),
    ]

    COL_W, GAP, M = 310, 14, 12
    W = M * 2 + COL_W * 3 + GAP * 2                 # ~ 974
    TOP = 44
    max_chars = int((COL_W - 24) / (BT * 0.60))

    for key, (_t, _lc, _bf, _cf, _hf, tlist) in tables.items():
        for name, cols in tlist:
            for c in cols:
                assert len(c) <= max_chars, (key, name, c, len(c), max_chars)

    def box_h(nlines: int) -> int:
        return HEAD + nlines * LH + 6

    col_heights = []
    for key in tables:
        tlist = tables[key][5]
        hs = sum(box_h(len(cols)) for _n, cols in tlist) + 8 * (len(tlist) - 1)
        col_heights.append(hs)
    body_h = max(col_heights)
    container_top = TOP - 26
    container_bottom = container_top + 24 + body_h + 12

    ref_line_h = 22
    refs_h = 30 + len(REFS) * ref_line_h + 28
    H = container_bottom + 16 + refs_h + 52

    s = Svg(W, H)

    for ci, (key, (title, line, bg, fill, header, tlist)) in enumerate(tables.items()):
        cx = M + ci * (COL_W + GAP)
        s.rect(cx, container_top, COL_W, container_bottom - container_top, fill=bg,
               stroke=line, sw=1.6, rx=10)
        s.text(cx + COL_W / 2, container_top + 17, title, size=17.5, weight="bold", fill=line)
        y = container_top + 29
        for name, cols in tlist:
            h = box_h(len(cols))
            s.rect(cx + 10, y, COL_W - 20, h, fill=fill, stroke=C["stroke"], sw=1.3, rx=6)
            s.add(f'<path d="M {cx+10+6} {y} L {cx+10+COL_W-26} {y} Q {cx+10+COL_W-20} {y} '
                  f'{cx+10+COL_W-20} {y+6} L {cx+10+COL_W-20} {y+HEAD} L {cx+10} {y+HEAD} '
                  f'L {cx+10} {y+6} Q {cx+10} {y} {cx+10+6} {y} Z" fill="{header}" '
                  f'stroke="{C["stroke"]}" stroke-width="1.0"/>')
            s.text(cx + COL_W / 2, y + HEAD / 2 + 1, name, size=HD, weight="bold")
            for i, c in enumerate(cols):
                cy = y + HEAD + i * LH + LH / 2 + 1
                is_pk = c.endswith(" PK")
                is_fk = c.endswith(" FK")
                is_ext = " внеш" in c
                col = C["text"]
                if is_pk:
                    col = "#1F4E79"
                elif is_fk:
                    col = "#6B4FA0"
                elif is_ext:
                    col = "#9C5A12"
                s.text(cx + 20, cy, c, size=BT, anchor="start", fill=col,
                       weight="bold" if is_pk else "normal")
            y += h + 8

    # --- блок «Внешние ссылки» ---
    by = container_bottom + 16
    s.rect(M, by, W - 2 * M, refs_h, fill="#FFF9F0", stroke="#9C5A12", sw=1.4, rx=10)
    s.text(M + 14, by + 20,
           "Внешние ссылки между БД (не FK; проверяются через REST API)",
           size=15.5, anchor="start", weight="bold", fill="#7A4409")
    for i, (num, txt, comment) in enumerate(REFS):
        yy = by + 44 + i * ref_line_h
        s.add(f'<circle cx="{M + 26}" cy="{yy}" r="10" fill="#9C5A12"/>')
        s.text(M + 26, yy + 1, num, size=12, weight="bold", fill="#FFFFFF")
        s.text(M + 44, yy + 1, txt, size=14.5, anchor="start", fill=C["text"])
        s.text(W - M - 12, yy + 1, "— " + comment, size=13.5, anchor="end", fill=C["muted"])
    s.text(M + 4, H - 26,
           "Сплошная рамка — отдельная БД со своим владельцем (роль PostgreSQL); "
           "цифры в кружках — внешние ссылки по идентификатору через REST API.",
           size=13, anchor="start", fill=C["muted"])
    s.text(M + 4, H - 9,
           "Показаны все колонки (PK — первичный ключ, FK — внешний ключ внутри БД, "
           "внеш — ссылка на другую БД). Типы данных — на ER-диаграммах 12–14.",
           size=13, anchor="start", fill=C["muted"])
    return s


# ===========================================================================
# 2. DFD операционного слоя
# ===========================================================================

def build_dfd_operational() -> Svg:
    """DFD операционного слоя — компактный холст 980 px, шрифт 11–15 px."""
    W, H = 980, 668
    s = Svg(W, H)

    # ---------- границы доверия: TB-A/TB-D и TB-E ----------
    s.group_box(10, 14, 240, 106, "TB-A / TB-D · пользователи и каналы", fill="#F7F9FC",
                dash="6 4", title_size=11.5)
    s.group_box(258, 14, 712, 106, "TB-E · внешние сервисы", fill="#F7F9FC", dash="6 4",
                title_size=11.5)

    def chip(x, y, w, h, lines):
        s.rect(x, y, w, h, fill=C["gray_fill"], stroke=C["stroke"], sw=1.4, rx=7)
        s.mtext(x + w / 2, y + h / 2, lines, size=12, lh=1.15)

    chip(20, 42, 220, 32, ["Веб-витрина и личный кабинет"])
    chip(20, 80, 220, 32, ["АРМ сотрудников"])

    ext = [
        ["Мессенджер-бот"],
        ["Платёжный", "провайдер"],
        ["Поставщики цветов", "и материалов"],
        ["Курьерский", "подрядчик в пик"],
        ["Провайдер уведомлений", "(SMS/push)"],
        ["Источник обратной", "связи (NPS)"],
    ]
    ext_x = [268, 496, 724]
    for i, lines in enumerate(ext):
        row, col = divmod(i, 3)
        chip(ext_x[col], 40 + row * 37, 226, 31, lines)

    # ---------- API-шлюз ----------
    gw_y, gw_h = 172, 56
    s.rect(10, gw_y, W - 20, gw_h, fill=C["purple_fill"], stroke=C["purple_line"], sw=1.8, rx=10)
    s.text(W / 2, gw_y + 19, "AC-04. API-шлюз (Nginx, hub-and-spoke)", size=16.5, weight="bold")
    s.text(W / 2, gw_y + 41, "единая точка входа /api/v1/* · маршрутизация · журналирование",
           size=12, fill=C["muted"])

    s.arrow([(130, 120), (130, gw_y)], sw=1.5)
    s.arrow([(130, gw_y), (130, 120)], sw=1.5)
    s.label(140, 146, "HTTPS: каталог, заказ, АРМ", size=12, anchor="start")
    s.arrow([(600, 120), (600, gw_y)], sw=1.5)
    s.arrow([(600, gw_y), (600, 120)], sw=1.5)
    s.label(610, 146, "HTTPS: вебхук оплаты, заявки, статусы, NPS", size=12, anchor="start")

    # ---------- операционный контур TB-B ----------
    s.group_box(10, 248, W - 20, 328, "TB-B · операционный контур: database per service",
                fill="#FBFDFC", dash="6 4", title_size=11.5)

    svc_y, svc_h, svc_w = 278, 76, 280
    svc_x = [20, 360, 700]
    svcs = [
        ("AC-01. Продажи и клиенты", "/api/v1/sales/*", "sales_db"),
        ("AC-02. Склад и закупки", "/api/v1/stock/*", "stock_db"),
        ("AC-03. Сборка и доставка", "/api/v1/fulfillment/*", "fulfillment_db"),
    ]
    for x, (t, path, db) in zip(svc_x, svcs):
        s.rect(x, svc_y, svc_w, svc_h, fill=C["blue_fill"], stroke=C["blue_line"], sw=1.6, rx=10)
        s.text(x + svc_w / 2, svc_y + 18, t, size=14.5, weight="bold")
        s.text(x + svc_w / 2, svc_y + 41, f"REST {path}", size=12, fill=C["muted"])
        s.text(x + svc_w / 2, svc_y + 60, f"владелец {db}", size=12, fill=C["muted"])

    for x, label in zip(svc_x, ["/api/v1/sales/*", "/api/v1/stock/*", "/api/v1/fulfillment/*"]):
        cx = x + svc_w / 2
        s.arrow([(cx, gw_y + gw_h), (cx, svc_y)], sw=1.5)
        s.label(cx, 240, label, size=12)

    # потоки между сервисами
    s.arrow([(302, 306), (358, 306)], sw=1.5, size=8)
    s.label(330, 292, "резерв", size=12)
    s.arrow([(698, 342), (642, 342)], sw=1.5, size=8)
    s.label(670, 328, "списание", size=12)
    # AC-01 -> AC-03 по нижнему каналу (задание сборки)
    s.arrow([(60, svc_y + svc_h), (60, 376), (880, 376), (880, svc_y + svc_h)], sw=1.4, size=8)
    s.label(780, 376, "PUT /api/v1/fulfillment/jobs/{order_id}", size=11.5)

    # ---------- хранилища ----------
    db_y, db_h = 444, 60
    for x, (t, _p, db) in zip(svc_x, svcs):
        s.rect(x, db_y, svc_w, db_h, fill=C["green_fill"], stroke=C["green_line"], sw=1.5, rx=9)
        s.text(x + svc_w / 2, db_y + 20, f"БД {db}", size=14.5, weight="bold")
        s.text(x + svc_w / 2, db_y + 43, "PostgreSQL · только владелец сервиса", size=11.5,
               fill=C["muted"])
        ax = x + svc_w - 40
        s.arrow([(ax, svc_y + svc_h), (ax, db_y)], sw=1.4, size=8)
        s.label(ax + 6, 410, "SQL", size=10.5, anchor="start")

    # ---------- примечания ----------
    ny = 588
    s.rect(10, ny, W - 20, 66, fill="#FFFFFF", stroke=C["stroke"], sw=1.2, rx=8, dash="4 3")
    s.text(22, ny + 16, "TB-A — публичные клиенты, TB-D — администрирование, TB-E — внешние сервисы, "
                        "TB-B — операционный контур.", size=12, anchor="start")
    s.text(22, ny + 35, "Внешние вызовы — только через API-шлюз; между сервисами — приватный REST API "
                        "с X-Internal-Token.", size=12, anchor="start")
    s.text(22, ny + 54, "Межбазовых FK нет: ссылки между БД — по идентификаторам через API.",
           size=12, anchor="start", fill=C["muted"])
    return s


def build_dfd_analytics() -> Svg:
    """DFD аналитического слоя — компактный холст 900 px, шрифт 11–16 px."""
    W, H = 900, 760
    s = Svg(W, H)

    # --- источники ---
    src_y, src_h = 20, 74
    srcs = [
        (20, 270, "AC-01. Продажи", "и клиенты · sales_db"),
        (315, 270, "AC-02. Склад", "и закупки · stock_db"),
        (610, 270, "AC-03. Сборка", "и доставка · fulfillment_db"),
    ]
    for x, w, t1, t2 in srcs:
        s.rect(x, src_y, w, src_h, fill=C["blue_fill"], stroke=C["blue_line"], sw=1.6, rx=10)
        s.text(x + w / 2, src_y + 24, t1, size=15.5, weight="bold")
        s.text(x + w / 2, src_y + 49, t2, size=12, fill=C["muted"])

    # --- шлюз ---
    gw_y, gw_h = 140, 62
    s.rect(20, gw_y, W - 40, gw_h, fill=C["purple_fill"], stroke=C["purple_line"], sw=1.8, rx=10)
    s.text(W / 2, gw_y + 21, "AC-04. API-шлюз (hub-and-spoke)", size=16.5, weight="bold")
    s.text(W / 2, gw_y + 44, "/api/v1/sales/*  ·  /api/v1/stock/*  ·  /api/v1/fulfillment/*",
           size=12, fill=C["muted"])

    labels = ["заказы, клиенты, каталог", "партии, остатки, движения", "задания, статусы, сроки"]
    for (x, w, _t1, _t2), label in zip(srcs, labels):
        cx = x + w / 2
        s.arrow([(cx, src_y + src_h), (cx, gw_y)], sw=1.5)
        s.label(cx, 112, label, size=12)

    # --- ETL ---
    etl_x, etl_y, etl_w, etl_h = 290, 262, 320, 90
    s.rect(etl_x, etl_y, etl_w, etl_h, fill=C["blue_fill"], stroke=C["blue_line"], sw=1.8, rx=10)
    s.text(etl_x + etl_w / 2, etl_y + 23, "Пакетный ETL", size=16, weight="bold")
    s.text(etl_x + etl_w / 2, etl_y + 44, "Python + pandas", size=12.5, fill=C["muted"])
    s.text(etl_x + etl_w / 2, etl_y + 63, "cursor · updated_since · until", size=11.5, fill=C["muted"])
    s.text(etl_x + etl_w / 2, etl_y + 79, "чекпоинт в ias.etl_state", size=11.5, fill=C["muted"])

    # шлюз <-> ETL
    s.arrow([(350, gw_y + gw_h), (350, etl_y)], sw=1.5)
    s.label(342, 236, "JSON-страницы", size=11.5, anchor="end")
    s.arrow([(550, etl_y), (550, gw_y + gw_h)], sw=1.5, dash="6 4")
    s.label(558, 236, "GET + cursor", size=11.5, anchor="start")

    # --- retry / breaker ---
    retry_x, retry_y, rw, rh = 20, 262, 230, 90
    cb_x = W - 20 - rw
    s.rect(retry_x, retry_y, rw, rh, fill=C["gray_fill"], stroke=C["gray_line"], sw=1.4, rx=10, dash="5 3")
    s.text(retry_x + rw / 2, retry_y + 21, "Retry (tenacity)", size=13.5, weight="bold")
    s.text(retry_x + rw / 2, retry_y + 43, "3 попытки, 0.5 → 1 → 2 с", size=11, fill=C["muted"])
    s.text(retry_x + rw / 2, retry_y + 61, "Retry-After для 429;", size=11, fill=C["muted"])
    s.text(retry_x + rw / 2, retry_y + 78, "4xx — без повтора", size=11, fill=C["muted"])

    s.rect(cb_x, retry_y, rw, rh, fill=C["gray_fill"], stroke=C["gray_line"], sw=1.4, rx=10, dash="5 3")
    s.text(cb_x + rw / 2, retry_y + 21, "Circuit Breaker", size=13.5, weight="bold")
    s.text(cb_x + rw / 2, retry_y + 43, "3 сбоя → open 30 с →", size=11, fill=C["muted"])
    s.text(cb_x + rw / 2, retry_y + 61, "half-open → closed;", size=11, fill=C["muted"])
    s.text(cb_x + rw / 2, retry_y + 78, "по каждому источнику", size=11, fill=C["muted"])

    s.arrow([(retry_x + rw, 307), (etl_x, 307)], sw=1.3, dash="4 3", color=C["gray_line"])
    s.arrow([(etl_x + etl_w, 307), (cb_x, 307)], sw=1.3, dash="4 3", color=C["gray_line"])
    s.label((retry_x + rw + etl_x) / 2, 294, "использует", size=10, color=C["muted"])
    s.label((etl_x + etl_w + cb_x) / 2, 294, "использует", size=10, color=C["muted"])

    # --- DWH ---
    dwh_x, dwh_y, dwh_w, dwh_h = 290, 432, 320, 92
    s.rect(dwh_x, dwh_y, dwh_w, dwh_h, fill=C["green_fill"], stroke=C["green_line"], sw=1.8, rx=10)
    s.text(dwh_x + dwh_w / 2, dwh_y + 23, "DWH / витрины", size=16, weight="bold")
    s.text(dwh_x + dwh_w / 2, dwh_y + 44, "ClickHouse, БД ias", size=12.5, fill=C["muted"])
    s.text(dwh_x + dwh_w / 2, dwh_y + 63, "8 измерений · 7 фактов · v_*", size=11.5, fill=C["muted"])
    s.text(dwh_x + dwh_w / 2, dwh_y + 79, "ReplacingMergeTree · FINAL", size=11.5, fill=C["muted"])

    s.arrow([(450, etl_y + etl_h), (450, dwh_y)], sw=1.7)
    s.label(458, 400, "идемпотентная загрузка (upsert)", size=11.5, anchor="start")

    # --- AC-05 ---
    ac5_x, ac5_y, ac5_w, ac5_h = 290, 590, 320, 90
    s.rect(ac5_x, ac5_y, ac5_w, ac5_h, fill=C["blue_fill"], stroke=C["blue_line"], sw=1.8, rx=10)
    s.text(ac5_x + ac5_w / 2, ac5_y + 23, "AC-05. ИАС", size=16, weight="bold")
    s.text(ac5_x + ac5_w / 2, ac5_y + 44, "аналитика и прогноз", size=12.5, fill=C["muted"])
    s.text(ac5_x + ac5_w / 2, ac5_y + 63, "2 дашборда Grafana, grafana_ro", size=11.5, fill=C["muted"])
    s.text(ac5_x + ac5_w / 2, ac5_y + 79, "RFM · NPS · утилизация · SLA · план-факт", size=11,
           fill=C["muted"])

    s.arrow([(370, dwh_y + dwh_h), (370, ac5_y)], sw=1.5)
    s.label(362, 562, "SELECT", size=11, anchor="end")
    s.arrow([(530, ac5_y), (530, dwh_y + dwh_h)], sw=1.3, dash="5 3", color=C["gray_line"])
    s.label(538, 562, "FINAL-запросы", size=10.5, anchor="start", color=C["muted"])

    # --- примечание (низ, во всю ширину) ---
    ny = 696
    s.rect(20, ny, W - 40, 52, fill="#FFFFFF", stroke=C["stroke"], sw=1.2, rx=8, dash="4 3")
    s.text(34, ny + 18, "Прямой SQL к операционным БД исключён — только REST API через шлюз; "
                        "контракты версионированы (/api/v1, /api/v2).", size=11.5, anchor="start")
    s.text(34, ny + 37, "Сбой одного источника не блокирует остальные: breaker + is_stale в v_etl_freshness.",
           size=11.5, anchor="start", fill=C["muted"])
    return s


# ===========================================================================
# 4. Звёздная схема
# ===========================================================================

class SchemaBox:
    def __init__(self, name, cols, x, y, w, fill, header, row_h=20, header_h=30, size=11.5,
                 name_size=13):
        self.name = name
        self.cols = cols  # list of (name, key)
        self.x, self.y, self.w = x, y, w
        self.row_h, self.header_h = row_h, header_h
        self.h = header_h + len(cols) * row_h + 8
        self.fill, self.header = fill, header
        self.size, self.name_size = size, name_size

    def row_cy(self, col):
        for i, (nm, _k) in enumerate(self.cols):
            if nm == col:
                return self.y + self.header_h + i * self.row_h + self.row_h / 2
        raise KeyError(f"{self.name}.{col}")

    def left(self, col):
        return (self.x, self.row_cy(col))

    def right(self, col):
        return (self.x + self.w, self.row_cy(col))

    def bottom(self):
        return (self.x + self.w / 2, self.y + self.h)

    def draw(self, svg: Svg):
        x, y, w, h = self.x, self.y, self.w, self.h
        svg.rect(x, y, w, h, fill=self.fill, stroke=C["stroke"], sw=1.5, rx=8)
        svg.add(
            f'<path d="M {x+8} {y} L {x+w-8} {y} Q {x+w} {y} {x+w} {y+8} '
            f'L {x+w} {y+self.header_h} L {x} {y+self.header_h} L {x} {y+8} Q {x} {y} {x+8} {y} Z" '
            f'fill="{self.header}" stroke="{C["stroke"]}" stroke-width="1.1"/>'
        )
        svg.text(x + w / 2, y + self.header_h / 2, self.name, size=self.name_size, weight="bold")
        for i, (nm, key) in enumerate(self.cols):
            cy = y + self.header_h + i * self.row_h + self.row_h / 2
            kc = {"PK": "#1F4E79", "FK": "#6B4FA0"}.get(key, C["text"])
            if key:
                svg.text(x + 8, cy, key, size=9.5, anchor="start", weight="bold", fill=kc)
            svg.text(x + 34, cy, nm, size=self.size, anchor="start",
                     weight="bold" if key == "PK" else "normal")
        return self.h


def build_star_schema() -> Svg:
    """Звёздная схема ClickHouse — компактный холст (940 px) и крупный шрифт.

    При вставке в ПЗ (ширина 16,7 см) шрифт 16 px даёт ~8 pt на странице: текст
    читается без увеличения. В блоках — только ключи (ссылки на измерения) и меры.
    """
    NAME, TXT = 20, 16
    LH, HEAD = 23, 33
    dims_left = [
        ("dim_date", ["PK date", "year · month · day", "season · is_weekend"]),
        ("dim_product", ["PK product_id", "name · category", "season · price"]),
        ("dim_customer", ["PK customer_key", "segment · created_at"]),
        ("dim_channel", ["PK channel", "channel_title"]),
    ]
    dims_right = [
        ("dim_order", ["PK order_id", "customer_key · channel", "status · order_date",
                       "total_amount · nps"]),
        ("dim_material", ["PK material_id", "name · unit · category"]),
        ("dim_batch", ["PK batch_id", "material_id · supplier", "unit_cost · expires_at",
                       "quality_status"]),
        ("dim_supplier", ["PK supplier_name"]),
    ]
    facts_def = [
        ("fact_sales",
         ["order_id", "product_id", "customer_key", "channel", "order_date"],
         ["quantity", "unit_price", "discount_amount", "line_amount"]),
        ("fact_nps",
         ["order_id", "channel", "customer_key", "order_date"],
         ["nps_score", "feedback_at"]),
        ("fact_fulfillment",
         ["order_id"],
         ["job_status", "handover_at", "delivered_at", "courier_type"]),
        ("fact_fulfillment_status_history",
         ["job_id"],
         ["status", "changed_at"]),
        ("fact_reservations",
         ["order_id", "batch_id"],
         ["quantity", "status", "expires_at"]),
        ("fact_inventory_movements",
         ["batch_id", "material_id", "occurred_date"],
         ["type", "quantity", "reason_code"]),
        ("fact_purchases",
         ["batch_id", "material_id", "supplier_ref"],
         ["planned_qty", "received_qty", "written_off_qty"]),
    ]

    LEFT_W, CENTER_W, RIGHT_W = 205, 470, 205
    M, G = 10, 20
    LEFT_X = M
    CENTER_X = LEFT_X + LEFT_W + G
    RIGHT_X = CENTER_X + CENTER_W + G
    W = RIGHT_X + RIGHT_W + M                     # 940
    inner = CENTER_W - 20
    max_chars = int(inner / (TXT * 0.60))
    CONT = "\u21aa "

    def wrap_line(label: str, items: list[str]) -> list[str]:
        prefix = label + ": "
        out: list[str] = []
        cur = prefix
        for it in items:
            sep = "" if cur.endswith(": ") else " · "
            if len(cur) + len(sep) + len(it) > max_chars and not cur.endswith(": "):
                out.append(cur)
                cur = CONT + it
            else:
                cur += sep + it
        out.append(cur)
        return out

    fact_lines: dict[str, list[str]] = {}
    for name, keys, meas in facts_def:
        lines = wrap_line("ключи", keys) + wrap_line("меры", meas)
        fact_lines[name] = lines
        for ln in lines:
            assert len(ln) <= max_chars + 2, (name, ln, len(ln), max_chars)

    def box_h(nlines: int) -> int:
        return HEAD + nlines * LH + 8

    top, gaps = 18, 12
    total_facts_h = sum(box_h(len(fact_lines[n])) for n, _, _ in facts_def) + gaps * (len(facts_def) - 1)
    LEG_H = 70
    H = top + total_facts_h + 16 + LEG_H + 10
    s = Svg(W, H)

    def draw_block(x, y, w, h, name, lines, fill, header, stroke, name_size=NAME):
        s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.6, rx=8)
        s.add(
            f'<path d="M {x+8} {y} L {x+w-8} {y} Q {x+w} {y} {x+w} {y+8} '
            f'L {x+w} {y+HEAD} L {x} {y+HEAD} L {x} {y+8} Q {x} {y} {x+8} {y} Z" '
            f'fill="{header}" stroke="{stroke}" stroke-width="1.2"/>'
        )
        s.text(x + w / 2, y + HEAD / 2 + 1, name, size=name_size, weight="bold", fill=C["text"])
        for i, ln in enumerate(lines):
            cont = ln.startswith(CONT)
            s.text(x + (10 if not cont else 28), y + HEAD + i * LH + LH / 2 + 1,
                   ln[2:] if cont else ln, size=TXT, anchor="start", fill=C["text"])

    # --- факты (центр) ---
    fact_boxes: dict[str, tuple[int, int, int, int]] = {}
    y = top
    for name, _k, _m in facts_def:
        lines = fact_lines[name]
        h = box_h(len(lines))
        fact_boxes[name] = (CENTER_X, y, CENTER_W, h)
        draw_block(CENTER_X, y, CENTER_W, h, name, lines, C["green_fill"], C["header_green"],
                   C["green_line"])
        y += h + gaps

    # --- измерения (по краям, распределены по высоте фактов) ---
    def dim_col(spec, x, w):
        result = {}
        hs = [box_h(len(lines)) for _, lines in spec]
        total = sum(hs)
        gap = (total_facts_h - total) / max(1, len(spec) - 1)
        yy = float(top)
        for (name, lines), h in zip(spec, hs):
            result[name] = (x, int(yy), w, h)
            draw_block(x, int(yy), w, h, name, lines, C["blue_fill"], C["header_blue"],
                       C["blue_line"])
            yy += h + gap
        return result

    dl = dim_col(dims_left, LEFT_X, LEFT_W)
    dr = dim_col(dims_right, RIGHT_X, RIGHT_W)
    all_dims = {**dl, **dr}

    # --- связи ---
    left_edges = [
        ("dim_date", "fact_sales"), ("dim_date", "fact_nps"),
        ("dim_date", "fact_inventory_movements"),
        ("dim_product", "fact_sales"),
        ("dim_customer", "fact_sales"), ("dim_customer", "fact_nps"),
        ("dim_channel", "fact_sales"), ("dim_channel", "fact_nps"),
    ]
    right_edges = [
        ("dim_order", "fact_sales"), ("dim_order", "fact_nps"),
        ("dim_order", "fact_fulfillment"), ("dim_order", "fact_reservations"),
        ("dim_material", "fact_inventory_movements"), ("dim_material", "fact_purchases"),
        ("dim_batch", "fact_reservations"), ("dim_batch", "fact_inventory_movements"),
        ("dim_batch", "fact_purchases"),
        ("dim_supplier", "fact_purchases"),
    ]
    LINE = "#4A6572"

    def draw_edges(edges, dim_boxes, side):
        by_dim: dict[str, list[str]] = {}
        for d, f in edges:
            by_dim.setdefault(d, []).append(f)
        dim_anchor = {}
        for d, fl in by_dim.items():
            x, yy, w, h = dim_boxes[d]
            cy = yy + h / 2
            fl_sorted = sorted(fl, key=lambda f: fact_boxes[f][1] + fact_boxes[f][3] / 2)
            for i, f in enumerate(fl_sorted):
                dim_anchor[(d, f)] = cy + (i - (len(fl_sorted) - 1) / 2) * 14

        by_fact: dict[str, list[str]] = {}
        for d, f in edges:
            by_fact.setdefault(f, []).append(d)
        fact_anchor = {}
        for f, dlist in by_fact.items():
            x, yy, w, h = fact_boxes[f]
            cy = yy + h / 2
            dl_sorted = sorted(dlist, key=lambda d: dim_boxes[d][1] + dim_boxes[d][3] / 2)
            for i, d in enumerate(dl_sorted):
                fact_anchor[(d, f)] = cy + (i - (len(dl_sorted) - 1) / 2) * 14

        ordered = sorted(edges, key=lambda e: (dim_anchor[e], fact_anchor[e]))
        n = len(ordered)
        for i, (d, f) in enumerate(ordered):
            dx, dy, dw, dh = dim_boxes[d]
            fx, fy, fw, fh = fact_boxes[f]
            ay_d, ay_f = dim_anchor[(d, f)], fact_anchor[(d, f)]
            if side == "left":
                x0, x1 = dx + dw, fx
                lane = x0 + 6 + (i + 0.5) * (x1 - x0 - 12) / n
            else:
                x0, x1 = dx, fx + fw
                lane = x0 - 6 - (i + 0.5) * (x0 - x1 - 12) / n
            s.path([(x0, ay_d), (lane, ay_d), (lane, ay_f), (x1, ay_f)], color=LINE, sw=1.2)
            s.add(f'<circle cx="{x0}" cy="{ay_d}" r="2.8" fill="{LINE}"/>')
            s.add(f'<circle cx="{x1}" cy="{ay_f}" r="2.8" fill="{LINE}"/>')

    draw_edges(left_edges, dl, "left")
    draw_edges(right_edges, dr, "right")

    # --- внутренняя связь job_id ---
    ff, fh = fact_boxes["fact_fulfillment"], fact_boxes["fact_fulfillment_status_history"]
    cx = CENTER_X + CENTER_W / 2 + 120
    s.arrow([(cx, ff[1] + ff[3]), (cx, fh[1])], color=LINE, sw=1.4, size=8)
    s.label(cx + 6, (ff[1] + ff[3] + fh[1]) / 2, "job_id", size=13, anchor="start",
            color=C["muted"], bg=False)

    # --- легенда ---
    ly = top + total_facts_h + 16
    s.group_box(M, ly, W - 2 * M, LEG_H, "Обозначения", fill="#FFFFFF", dash="4 3", title_size=13)
    s.text(M + 12, ly + 36,
           "Факты (fact_*) — в центре, измерения (dim_*) — по краям. Линия — соединение по ключу "
           "(JOIN; к ReplacingMergeTree — через FINAL).", size=13.5, anchor="start")
    s.text(M + 12, ly + 57,
           "В факте указаны ключи измерений и меры. Версии строк обновляются по updated_at; "
           "витрины v_* строятся поверх фактов и измерений.", size=13.5, anchor="start")
    return s


# ===========================================================================
# 5. Схема развёртывания прототипа
# ===========================================================================

def build_deployment() -> Svg:
    """Схема развёртывания прототипа — компактный холст 900 px, шрифт 11–15 px."""
    W, H = 900, 860
    s = Svg(W, H)

    # внешний пользователь
    s.rect(10, 120, 96, 66, fill=C["gray_fill"], stroke=C["gray_line"], sw=1.5, rx=9)
    s.mtext(58, 153, ["Пользователь", "(браузер)"], size=12, lh=1.2, weight="bold")

    # рамка ВМ
    VM_X, VM_Y, VM_W, VM_H = 116, 26, 774, 748
    s.rect(VM_X, VM_Y, VM_W, VM_H, fill="#FBFCFD", stroke=C["stroke"], sw=1.8, rx=14, dash="8 5")
    s.text(VM_X + 12, VM_Y + 18, "ВМ Linux (Debian 13) · Docker Compose 2.26.1 · проект flower-ias",
           size=13, anchor="start", weight="bold")

    def cbox(x, y, w, h, title, lines, fill, stroke, tag=None, tag_left=False):
        s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.6, rx=10)
        s.text(x + w / 2, y + 20, title, size=14.5, weight="bold")
        s.mtext(x + w / 2, y + 20 + (h - 20) / 2 + 4, lines, size=12, lh=1.28, fill=C["muted"])
        if tag:
            tw = text_width(tag, 10) + 12
            tx = (x + 5) if tag_left else (x + w - tw - 5)
            s.rect(tx, y - 10, tw, 19, fill="#FFFFFF", stroke=stroke, sw=1.0, rx=9)
            s.text(tx + tw / 2, y, tag, size=10, fill=stroke, weight="bold")

    # шлюз
    cbox(280, 104, 440, 72, "API-шлюз · nginx:1.27-alpine",
         ["hub-and-spoke: /api/v1/sales/* · /api/v1/stock/* · /api/v1/fulfillment/*"],
         C["purple_fill"], C["purple_line"], tag="127.0.0.1:8080")
    # сервисы
    cbox(132, 250, 176, 92, "sales-service", ["FastAPI :8001", "AC-01 · sales_db", "sales_user"],
         C["blue_fill"], C["blue_line"])
    cbox(322, 250, 176, 92, "stock-service", ["FastAPI :8002", "AC-02 · stock_db", "stock_user"],
         C["blue_fill"], C["blue_line"])
    cbox(512, 250, 176, 92, "fulfillment-svc", ["FastAPI :8003", "AC-03 · fulfillment_db",
                                                 "fulfillment_user"],
         C["blue_fill"], C["blue_line"])
    # БД
    cbox(132, 430, 280, 106, "postgres:16-alpine",
         ["3 БД: sales_db · stock_db · fulfillment_db",
          "роли: sales_user / stock_user / fulfillment_user",
          "volume pgdata · pg_isready"],
         C["green_fill"], C["green_line"], tag="127.0.0.1:5432", tag_left=True)
    cbox(492, 430, 288, 106, "clickhouse-server:24.8-alpine",
         ["БД ias: 8 измерений · 7 фактов · 19 витрин",
          "etl_user (RW) · grafana_ro (RO)",
          "volume chdata · лимит 1 ГБ"],
         C["green_fill"], C["green_line"], tag="127.0.0.1:8123")
    # ETL и Grafana
    cbox(132, 610, 280, 120, "flower-ias-etl",
         ["Python 3.12 · pandas · httpx · tenacity",
          "clickhouse-connect",
          "цикл 180 с · retry 3× · Circuit Breaker"],
         C["blue_fill"], C["blue_line"])
    cbox(492, 610, 288, 120, "grafana/grafana:11.4.0",
         ["provisioning: ClickHouse + 2 дашборда",
          "плагин grafana-clickhouse-datasource 4.26.0",
          "volume grafanadata"],
         C["purple_fill"], C["purple_line"], tag="127.0.0.1:3000")

    # --- стрелки ---
    # пользователь -> шлюз
    s.arrow([(106, 140), (280, 140)], sw=1.5)
    s.label(190, 128, "HTTP :8080", size=11.5)
    # пользователь -> grafana (по верхней и правой кромке, вне блоков)
    s.arrow([(58, 120), (58, 76), (884, 76), (884, 670), (780, 670)], sw=1.3, dash="6 4",
            color=C["gray_line"])
    s.label(345, 68, "браузер: HTTP :3000", size=11, color=C["muted"])

    # шлюз -> сервисы
    s.arrow([(350, 176), (350, 210), (220, 210), (220, 250)], sw=1.5)
    s.label(214, 204, "/api/v1/sales/*", size=11, anchor="end")
    s.arrow([(410, 176), (410, 250)], sw=1.5)
    s.label(418, 214, "/api/v1/stock/*", size=11, anchor="start")
    s.arrow([(560, 176), (560, 210), (600, 210), (600, 250)], sw=1.5)
    s.label(606, 204, "/api/v1/fulfillment/*", size=11, anchor="start")

    # сервисы -> postgres
    s.arrow([(220, 342), (220, 430)], sw=1.4)
    s.label(228, 388, "SQL 5432", size=11, anchor="start")
    s.arrow([(410, 342), (410, 430)], sw=1.4)
    s.label(418, 388, "SQL", size=11, anchor="start")
    s.arrow([(600, 342), (600, 412), (452, 412), (452, 430)], sw=1.4)
    s.label(526, 404, "SQL (своя БД)", size=11)

    # ETL -> шлюз (слева по внутренней кромке)
    s.arrow([(132, 670), (122, 670), (122, 210), (280, 210), (280, 176)], sw=1.4, dash="6 4")
    s.label(118, 520, "REST /api/v1", size=11, anchor="end")
    # ETL -> clickhouse
    s.arrow([(412, 670), (440, 670), (440, 568), (520, 568), (520, 536)], sw=1.4)
    s.label(440, 600, "INSERT 8123", size=11, anchor="start")
    # grafana -> clickhouse
    s.arrow([(650, 610), (650, 536)], sw=1.4)
    s.label(658, 574, "SELECT", size=11, anchor="start")

    # легенда
    s.text(12, 800, "Порты опубликованы только на 127.0.0.1 (loopback ВМ); внутренняя сеть Docker flower-ias_default.",
           size=12, anchor="start", fill=C["muted"])
    s.text(12, 820, "Сплошная стрелка — синхронный запрос, штриховая — периодическая выгрузка ETL.",
           size=12, anchor="start", fill=C["muted"])
    s.text(12, 840, "Изменения — только в рабочей области prototype/, системные службы ВМ не затрагиваются.",
           size=12, anchor="start", fill=C["muted"])
    return s


# ===========================================================================
# 6. Автомат Circuit Breaker
# ===========================================================================

def build_circuit_breaker() -> Svg:
    """Автомат состояний Circuit Breaker — компактный холст 900 px, шрифт 13–18 px."""
    W, H = 900, 600
    s = Svg(W, H)
    BW, BH = 210, 112

    def state(x, y, title, lines, fill, stroke):
        s.rect(x, y, BW, BH, fill=fill, stroke=stroke, sw=2.0, rx=14)
        s.text(x + BW / 2, y + 30, title, size=18, weight="bold", fill=stroke)
        s.mtext(x + BW / 2, y + 74, lines, size=13, lh=1.28, fill=C["text"])

    CL, CL_Y = 30, 235
    OP, OP_Y = 560, 40
    HO, HO_Y = 560, 400
    state(CL, CL_Y, "CLOSED", ["вызовы выполняются;", "успех сбрасывает счётчик"],
          C["green_fill"], C["green_line"])
    state(OP, OP_Y, "OPEN", ["вызовы не выполняются:", "CircuitOpenError"],
          C["red_fill"], C["red_line"])
    state(HO, HO_Y, "HALF-OPEN", ["пропускается один", "пробный запрос"],
          C["yellow_fill"], C["yellow_line"])

    # CLOSED -> OPEN
    s.arrow([(CL + BW, CL_Y + 56), (420, CL_Y + 56), (420, OP_Y + 56), (OP, OP_Y + 56)],
            sw=1.8, color=C["red_line"])
    s.label(330, CL_Y + 42, "3 исчерпанных цикла", size=13)
    s.label(330, CL_Y + 70, "failure_threshold = 3", size=11.5, color=C["muted"], bg=False)

    # CLOSED self loop
    s.path([(CL + 40, CL_Y), (CL + 40, CL_Y - 42), (CL + 180, CL_Y - 42),
            (CL + 180, CL_Y)], color=C["green_line"], sw=1.6)
    s._arrowhead((CL + 180, CL_Y - 22), (CL + 180, CL_Y), C["green_line"])
    s.label(CL + 110, CL_Y - 58, "успех → failures = 0", size=12.5, color=C["green_line"])

    # OPEN -> HALF-OPEN
    s.arrow([(OP + BW / 2, OP_Y + BH), (OP + BW / 2, HO_Y)], sw=1.8, color=C["yellow_line"])
    s.label(OP + BW / 2 - 10, (OP_Y + BH + HO_Y) / 2 - 12, "recovery_timeout = 30 с",
            size=13, anchor="end")
    s.label(OP + BW / 2 - 10, (OP_Y + BH + HO_Y) / 2 + 10, "(пробный запрос разрешён)",
            size=11.5, anchor="end", color=C["muted"], bg=False)

    # HALF-OPEN -> CLOSED
    s.arrow([(HO, HO_Y + 56), (CL + BW / 2, HO_Y + 56), (CL + BW / 2, CL_Y + BH)],
            sw=1.8, color=C["green_line"])
    s.label(360, HO_Y + 42, "пробный запрос успешен", size=13)

    # HALF-OPEN -> OPEN (обход справа)
    RL = OP + BW + 35
    s.arrow([(HO + BW, HO_Y + 56), (RL, HO_Y + 56), (RL, OP_Y + 56), (OP + BW, OP_Y + 56)],
            sw=1.8, color=C["red_line"])
    s.label(RL - 8, (HO_Y + OP_Y) / 2 - 20, "пробный запрос", size=12.5, anchor="end")
    s.label(RL - 8, (HO_Y + OP_Y) / 2 + 2, "не успешен", size=12.5, anchor="end")

    # примечание
    ny = 530
    s.rect(30, ny, W - 60, 58, fill="#FFFFFF", stroke=C["stroke"], sw=1.2, rx=8, dash="5 3")
    s.text(44, ny + 20, "Учитываются только ошибки связности: timeout, HTTP 429/5xx (retry исчерпан). "
                        "4xx — не сбой связности.", size=12.5, anchor="start")
    s.text(44, ny + 41, "Breaker — отдельно по каждому источнику (sales, stock, fulfillment); "
                        "переходы пишутся в ias.etl_cb_events.", size=12.5, anchor="start",
           fill=C["muted"])
    return s


# ===========================================================================
# 7. Sequence-диаграмма ключевого сценария
# ===========================================================================

def build_sequence() -> Svg:
    """Sequence-диаграмма ключевого сценария — компактный холст 900 px, шрифт 12–14 px."""
    W, H = 900, 730
    s = Svg(W, H)
    cx = [70, 222, 372, 522, 672, 826]
    parts = [
        ("Клиент", C["gray_fill"], C["gray_line"]),
        ("API-шлюз", C["purple_fill"], C["purple_line"]),
        ("sales", C["blue_fill"], C["blue_line"]),
        ("stock", C["blue_fill"], C["blue_line"]),
        ("Платёжный", C["gray_fill"], C["gray_line"]),
        ("fulfillment", C["blue_fill"], C["blue_line"]),
    ]
    top, bh, bw = 12, 46, 132
    for x, (title, fill, stroke) in zip(cx, parts):
        s.rect(x - bw / 2, top, bw, bh, fill=fill, stroke=stroke, sw=1.5, rx=8)
        s.text(x, top + bh / 2 + 1, title, size=14.5, weight="bold")
        s.line(x, top + bh, x, H - 78, color=C["gray_line"], sw=1.1, dash="5 5")

    def msg(y, x1, x2, label, *, dashed=False, color=C["stroke"], size=11.5, note=None):
        s.arrow([(x1, y), (x2, y)], sw=1.4, color=color, dash="6 4" if dashed else None, size=8)
        s.label((x1 + x2) / 2, y - 11, label, size=size)
        if note:
            s.label((x1 + x2) / 2, y + 11, note, size=10, color=C["muted"], bg=False)

    def self_msg(y, x, label):
        s.path([(x + 5, y - 12), (x + 55, y - 12), (x + 55, y + 10), (x + 5, y + 10)],
               color=C["stroke"], sw=1.3)
        s._arrowhead((x + 28, y + 10), (x + 5, y + 10), C["stroke"], size=7)
        s.label(x + 64, y - 2, label, size=11, anchor="start")

    y = 92
    msg(y, cx[0], cx[1], "POST /api/v1/sales/orders")                       # 1
    y += 46; msg(y, cx[1], cx[2], "POST /sales/orders")                    # 2
    y += 46; msg(y, cx[2], cx[0], "201 Created: status=new", dashed=True, note="сумма — на сервере, customer_key")   # 3
    y += 46; msg(y, cx[0], cx[2], "POST /sales/orders/{id}/reserve")       # 4
    y += 46; msg(y, cx[2], cx[3], "PUT /stock/reservations/{order_id}")    # 5
    y += 46; msg(y, cx[3], cx[2], "201: created=true, FIFO", dashed=True)  # 6
    y += 46; msg(y, cx[4], cx[2], "вебхук payment (HMAC)", note="status=succeeded, payment_id, amount")  # 7
    y += 54; msg(y, cx[2], cx[3], "POST /stock/reservations/{id}/confirm")  # 8
    y += 46; msg(y, cx[2], cx[5], "PUT /fulfillment/jobs/{order_id}")      # 9
    y += 46; msg(y, cx[5], cx[2], "201: job created", dashed=True)         # 10
    y += 46; self_msg(y, cx[2], "status = in_fulfillment")                 # 11
    y += 52; msg(y, cx[2], cx[5], "повторный PUT (сверка)", note="200: тот же job_id (UNIQUE order_id)")   # 12

    # примечание
    by = H - 74
    s.rect(10, by, W - 20, 62, fill="#FFFFFF", stroke=C["stroke"], sw=1.2, rx=8, dash="5 3")
    s.text(22, by + 16, "Отказ оплаты: вебхук status=failed → payment_failed, DELETE /stock/reservations/{id} — "
                        "резерв освобождён.", size=11, anchor="start")
    s.text(22, by + 34, "Сплошная стрелка — запрос, штриховая — ответ (через шлюз). Внутренние вызовы — "
                        "приватный REST API с X-Internal-Token.", size=11, anchor="start")
    s.text(22, by + 52, "Идемпотентность: резерв — created=false; вебхук — duplicate=true; задание — "
                        "UNIQUE(order_id).", size=11, anchor="start", fill=C["muted"])
    return s


# ===========================================================================
# 8. BPMN сквозного процесса заказа
# ===========================================================================

def build_bpmn() -> Svg:
    """BPMN сквозного процесса — компактный холст 960 px, шрифт 11–15 px."""
    W, H = 960, 660
    s = Svg(W, H)

    pool_y, lane_h = 16, 104
    px, pw = 10, W - 20
    label_w = 110
    pool_h = lane_h * 4
    s.rect(px, pool_y, pw, pool_h, fill="#FFFFFF", stroke=C["stroke"], sw=1.8, rx=6)
    s.rect(px, pool_y, label_w, pool_h, fill=C["group_fill"], stroke=C["stroke"], sw=1.2, rx=4)
    s.add(f'<text x="{px + 18}" y="{pool_y + pool_h / 2}" transform="rotate(-90 {px + 18} {pool_y + pool_h / 2})" '
          f'font-family="{FONT}" font-size="14" font-weight="bold" text-anchor="middle" '
          f'dominant-baseline="middle" fill="{C["text"]}">Цветочный онлайн-магазин</text>')
    lanes = [("Клиент", None), ("Продажи", "AC-01"), ("Склад", "AC-02"),
             ("Сборка и", "доставка · AC-03")]
    lane_x = px + label_w
    for i, (l1, l2) in enumerate(lanes):
        ly = pool_y + i * lane_h
        if i > 0:
            s.line(lane_x, ly, px + pw, ly, color=C["stroke"], sw=1.0, dash="4 3")
        cy = ly + lane_h / 2
        if l2:
            s.text(px + label_w / 2, cy - 8, l1, size=12.5, weight="bold")
            s.text(px + label_w / 2, cy + 10, f"({l2})" if l2 != "доставка · AC-03" else l2,
                   size=10, fill=C["muted"])
        else:
            s.text(px + label_w / 2, cy, l1, size=12, weight="bold")

    prov_y, prov_h = pool_y + pool_h + 16, 80
    s.rect(px, prov_y, pw, prov_h, fill="#FFFFFF", stroke=C["stroke"], sw=1.8, rx=6)
    s.rect(px, prov_y, label_w, prov_h, fill=C["group_fill"], stroke=C["stroke"], sw=1.2, rx=4)
    s.mtext(px + label_w / 2, prov_y + prov_h / 2, ["Платёжный", "провайдер"], size=12,
            weight="bold", lh=1.2)

    def task(cx, cy, w, h, lines, fill=C["blue_fill"], stroke=C["blue_line"]):
        s.rect(cx - w / 2, cy - h / 2, w, h, fill=fill, stroke=stroke, sw=1.5, rx=10)
        s.mtext(cx, cy, lines, size=12.5, lh=1.2)

    def event(cx, cy, kind="start", label=None, label_dy=1):
        r = 13
        sw = 2.4 if kind == "end" else 1.8
        s.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#FFFFFF" stroke="{C["stroke"]}" '
              f'stroke-width="{sw}"/>')
        if label:
            yy = cy + r + 14 if label_dy > 0 else cy - r - 10
            s.text(cx, yy, label, size=11, fill=C["muted"])

    def gateway(cx, cy, size=24):
        s.add(f'<polygon points="{cx},{cy-size} {cx+size},{cy} {cx},{cy+size} {cx-size},{cy}" '
              f'fill="{C["orange_fill"]}" stroke="{C["orange_line"]}" stroke-width="1.6"/>')
        s.text(cx, cy, "X", size=15, weight="bold", fill=C["orange_line"])

    def flow(pts, label=None, lx=None, ly=None, dashed=False, color=C["stroke"], anchor="middle",
             size=11):
        s.arrow(pts, sw=1.4, color=color, dash="6 4" if dashed else None, size=8)
        if label:
            if lx is None:
                lx = (pts[0][0] + pts[-1][0]) / 2
            if ly is None:
                ly = (pts[0][1] + pts[-1][1]) / 2 - 9
            s.label(lx, ly, label, size=size + 0.5, anchor=anchor)

    cy1 = pool_y + lane_h * 0.5
    cy2 = pool_y + lane_h * 1.5
    cy3 = pool_y + lane_h * 2.5
    cy4 = pool_y + lane_h * 3.5

    # --- объекты ---
    event(150, cy1, "start", "Старт", label_dy=-1)
    task(275, cy1, 120, 44, ["Оформить", "заказ"])
    task(275, cy2, 120, 44, ["Создать заказ", "(new)"])
    task(430, cy2, 120, 44, ["Запросить", "резерв"])
    task(430, cy3, 120, 44, ["Резерв FIFO"])
    task(560, cy2, 120, 44, ["Запросить", "оплату"])
    task(560, cy1, 120, 44, ["Оплатить", "заказ"])
    pc = prov_y + prov_h / 2
    task(560, pc, 130, 44, ["Провести платёж,", "вебхук"])
    gateway(660, cy2)
    task(785, cy2, 120, 44, ["Зафиксировать", "оплату"])
    task(785, cy3, 120, 44, ["Освободить", "резерв"], fill=C["red_fill"], stroke=C["red_line"])
    event(905, cy3, "end", "Отказ", label_dy=1)
    task(790, cy4, 130, 44, ["Собрать, доставить"])
    task(835, cy1, 110, 44, ["Получить букет,", "NPS"])
    event(915, cy1, "end", None)

    # --- потоки ---
    flow([(163, cy1), (215, cy1)])
    flow([(335, cy1), (335, cy2 - 22), (215, cy2 - 22), (215, cy2)])
    flow([(335, cy2), (370, cy2)])
    flow([(430, cy2 + 22), (430, cy3 - 22)])
    flow([(490, cy3), (505, cy3), (505, cy2 + 22)])
    flow([(560, cy2 - 22), (560, cy1 + 22)])
    flow([(620, cy1), (640, cy1), (640, prov_y - 6), (560, prov_y - 6), (560, pc - 22)],
         label="платёж", lx=600, ly=prov_y - 16)
    # вебхук: провайдер -> шлюз (пунктир), обходит «Зафиксировать оплату» слева
    flow([(625, pc), (700, pc), (700, cy2 + 17), (677, cy2 + 17)],
         dashed=True, color=C["purple_line"], label="вебхук (HMAC)", lx=705, ly=pc + 28, anchor="start")
    flow([(684, cy2), (725, cy2)], label="да", lx=704, ly=cy2 - 12)
    flow([(660, cy2 + 24), (660, cy3), (725, cy3)], label="нет", lx=668, ly=cy2 + 56, anchor="start")
    flow([(845, cy3), (892, cy3)])
    flow([(785, cy2 + 22), (785, cy4 - 22)])
    flow([(855, cy4), (895, cy4), (895, cy1 + 22)])
    flow([(890, cy1), (902, cy1)])

    # --- легенда ---
    ly = prov_y + prov_h + 22
    s.text(10, ly + 8, "Обозначения BPMN:", size=11.5, anchor="start", weight="bold")
    s.add(f'<circle cx="165" cy="{ly + 8}" r="8" fill="#FFFFFF" stroke="{C["stroke"]}" stroke-width="1.6"/>')
    s.text(179, ly + 8, "событие", size=11, anchor="start")
    s.rect(250, ly - 2, 30, 20, fill=C["blue_fill"], stroke=C["blue_line"], sw=1.3, rx=5)
    s.text(288, ly + 8, "задача", size=11, anchor="start")
    s.add(f'<polygon points="380,{ly-2} 390,{ly+8} 380,{ly+18} 370,{ly+8}" fill="{C["orange_fill"]}" '
          f'stroke="{C["orange_line"]}" stroke-width="1.4"/>')
    s.text(398, ly + 8, "XOR-шлюз", size=11, anchor="start")
    s.arrow([(490, ly + 8), (540, ly + 8)], sw=1.3, size=7)
    s.text(548, ly + 8, "поток управления", size=11, anchor="start")
    s.arrow([(700, ly + 8), (750, ly + 8)], sw=1.3, size=7, dash="6 4", color=C["purple_line"])
    s.text(758, ly + 8, "поток сообщений", size=11, anchor="start")
    return s


# ===========================================================================
# main
# ===========================================================================

FIGURES = {
    "er_sales_db": build_er_sales,
    "er_stock_db": build_er_stock,
    "er_fulfillment_db": build_er_fulfillment,
    "er_overview": build_er_overview,
    "dfd_operational": build_dfd_operational,
    "dfd_analytics": build_dfd_analytics,
    "star_schema": build_star_schema,
    "deployment": build_deployment,
    "circuit_breaker": build_circuit_breaker,
    "sequence_scenario": build_sequence,
    "bpmn_order_process": build_bpmn,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="", help="имена фигур через запятую")
    args = parser.parse_args()
    names = [n.strip() for n in args.only.split(",") if n.strip()] or list(FIGURES)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    for name in names:
        if name not in FIGURES:
            print(f"unknown figure: {name}", file=sys.stderr)
            return 2
        print(f"building {name} ...")
        FIGURES[name]().save(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
