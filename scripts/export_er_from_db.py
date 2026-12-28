#!/usr/bin/env python3
"""ER-диаграммы, извлечённые прямо из PostgreSQL (information_schema + pg_constraint).

В отличие от build_figures.py (схемы рисуются по DDL-файлам), этот скрипт читает
структуру из работающего контейнера flower-postgres: таблицы, колонки, типы,
первичные и внешние ключи, UNIQUE/CHECK. Для каждой из трёх БД создаются:

    docs/figures/er_from_db/er_<db>.png   — ER-диаграмма (SVG → PNG, headless Firefox)
    docs/figures/er_from_db/er_<db>.mmd   — та же схема в текстовом формате Mermaid
    docs/figures/er_from_db/schema_snapshot.md — снимок схемы (все колонки и ключи)

Внешние ссылки между БД (products.template_id, reservations.order_id, ...) —
не FK в PostgreSQL; они добавлены справочно из EXTERNAL_REFS и помечены «внеш».

Запуск (из каталога prototype):
    python3 scripts/export_er_from_db.py
    python3 scripts/export_er_from_db.py --no-render    # только .mmd и снимок
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_figures import C, Svg, er_link  # noqa: E402  (переиспользуем стиль схем)

OUT_DIR = ROOT / "docs" / "figures" / "er_from_db"
SRC_DIR = OUT_DIR / "src"
PG_CONTAINER = "flower-postgres"
DBS = ["sales_db", "stock_db", "fulfillment_db"]

# Внешние ссылки (не FK PostgreSQL): заданы проектом, проверяются через REST API.
EXTERNAL_REFS: dict[str, dict[str, dict[str, str]]] = {
    "sales_db": {"products": {"template_id": "fulfillment_db.bouquet_templates.template_id"}},
    "stock_db": {"reservations": {"order_id": "sales_db.orders.order_id"}},
    "fulfillment_db": {
        "fulfillment_jobs": {"order_id": "sales_db.orders.order_id"},
        "template_components": {"material_id": "stock_db.materials.material_id"},
    },
}


# ---------------------------------------------------------------------------
# Чтение метаданных из PostgreSQL
# ---------------------------------------------------------------------------

def psql(db: str, sql: str) -> list[list[str]]:
    cmd = ["sudo", "docker", "exec", PG_CONTAINER, "psql", "-U", "postgres", "-d", db,
           "-tA", "-F", "|", "-c", sql]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"psql failed for {db}: {res.stderr.strip()}")
    rows = []
    for line in res.stdout.splitlines():
        if line.strip():
            rows.append(line.split("|"))
    return rows


def canonical_type(data_type: str, char_len: str, num_prec: str, num_scale: str) -> str:
    dt = data_type.strip().lower()
    if dt == "timestamp with time zone":
        return "timestamptz"
    if dt == "timestamp without time zone":
        return "timestamp"
    if dt == "character varying":
        return f"varchar({char_len})" if char_len not in ("", "0") else "varchar"
    if dt == "numeric":
        if num_prec not in ("", "0"):
            return f"numeric({num_prec},{num_scale})"
        return "numeric"
    if dt == "double precision":
        return "double"
    return dt


def base_type(typ: str) -> str:
    """Тип без параметров — для Mermaid."""
    return typ.split("(", 1)[0]


def load_schema(db: str) -> dict:
    cols_rows = psql(db, """
        SELECT c.table_name, c.column_name, c.data_type,
               COALESCE(c.character_maximum_length, 0)::text,
               COALESCE(c.numeric_precision, 0)::text,
               COALESCE(c.numeric_scale, 0)::text,
               c.is_nullable, c.ordinal_position::text
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
        ORDER BY c.table_name, c.ordinal_position
    """)
    pk_rows = psql(db, """
        SELECT tc.table_name, kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON kcu.constraint_name = tc.constraint_name
         AND kcu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public'
        ORDER BY tc.table_name, kcu.ordinal_position
    """)
    fk_rows = psql(db, """
        SELECT tc.table_name, kcu.column_name,
               ccu.table_name AS ref_table, ccu.column_name AS ref_column
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON kcu.constraint_name = tc.constraint_name
         AND kcu.table_schema = tc.table_schema
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name
         AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public'
        ORDER BY tc.table_name, kcu.ordinal_position
    """)
    con_rows = psql(db, """
        SELECT c.contype, count(*)::text
        FROM pg_constraint c
        JOIN pg_class r ON r.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = r.relnamespace
        WHERE n.nspname = 'public'
        GROUP BY c.contype
    """)

    tables: dict[str, dict] = {}
    for tname, cname, dtype, clen, prec, scale, nullable, pos in cols_rows:
        t = tables.setdefault(tname, {"columns": [], "pk": set(), "fks": []})
        t["columns"].append({
            "name": cname, "type": canonical_type(dtype, clen, prec, scale),
            "nullable": nullable == "YES", "position": int(pos),
        })
    for tname, cname in pk_rows:
        tables[tname]["pk"].add(cname)
    for tname, cname, ref_table, ref_col in fk_rows:
        tables[tname]["fks"].append({"column": cname, "ref_table": ref_table, "ref_column": ref_col})
    constraints = {k: int(v) for k, v in con_rows}
    return {"tables": tables, "constraints": constraints}


# ---------------------------------------------------------------------------
# XML-безопасный Mermaid и снимок схемы
# ---------------------------------------------------------------------------

def mermaid_for(db: str, schema: dict) -> str:
    tables = schema["tables"]
    lines = ["erDiagram"]
    for tname in sorted(tables):
        t = tables[tname]
        lines.append(f"    {tname} {{")
        for c in t["columns"]:
            key = " PK" if c["name"] in t["pk"] else ""
            if not key:
                for fk in t["fks"]:
                    if fk["column"] == c["name"]:
                        key = " FK"
            lines.append(f"        {base_type(c['type'])} {c['name']}{key}")
        lines.append("    }")
    for tname in sorted(tables):
        for fk in tables[tname]["fks"]:
            lines.append(f"    {fk['ref_table']} ||--o{{ {tname} : \"{fk['column']}\"")
    lines.append("    %% Внешние ссылки (не FK PostgreSQL, проверяются через API):")
    for tname, mapping in EXTERNAL_REFS.get(db, {}).items():
        for col, target in mapping.items():
            lines.append(f"    %% {tname}.{col} -> {target}")
    return "\n".join(lines) + "\n"


def snapshot_md(all_schemas: dict[str, dict], taken_at: str) -> str:
    out = [
        "# Снимок схемы PostgreSQL (извлечено из системного каталога)",
        "",
        f"Дата снятия: {taken_at} UTC. Контейнер: `{PG_CONTAINER}` (postgres:16-alpine).",
        "Источник: `information_schema.columns`, `information_schema.table_constraints`, "
        "`pg_constraint`. Скрипт: `scripts/export_er_from_db.py`.",
        "",
    ]
    for db in DBS:
        schema = all_schemas[db]
        tables = schema["tables"]
        con = schema["constraints"]
        ncols = sum(len(t["columns"]) for t in tables.values())
        out.append(f"## {db}")
        out.append("")
        out.append(f"Таблиц: {len(tables)} · колонок: {ncols} · PK: {con.get('p', 0)} · "
                   f"FK (внутри БД): {con.get('f', 0)} · UNIQUE: {con.get('u', 0)} · CHECK: {con.get('c', 0)}")
        out.append("")
        for tname in sorted(tables):
            t = tables[tname]
            out.append(f"### `{tname}` ({len(t['columns'])} колонок)")
            out.append("")
            out.append("| # | Колонка | Тип | Ключ |")
            out.append("|---|---------|-----|------|")
            for i, c in enumerate(t["columns"], 1):
                mark = ""
                if c["name"] in t["pk"]:
                    mark = "PK"
                for fk in t["fks"]:
                    if fk["column"] == c["name"]:
                        mark = f"FK → `{fk['ref_table']}.{fk['ref_column']}`"
                ext = EXTERNAL_REFS.get(db, {}).get(tname, {}).get(c["name"])
                if ext and not mark:
                    mark = f"внешняя ссылка → `{ext}`"
                out.append(f"| {i} | `{c['name']}` | `{c['type']}` | {mark} |")
            out.append("")
        fks = [(t, fk) for t in sorted(tables) for fk in tables[t]["fks"]]
        if fks:
            out.append("Внешние ключи (FK PostgreSQL, 1:N):")
            out.append("")
            for t, fk in fks:
                out.append(f"- `{t}.{fk['column']}` → `{fk['ref_table']}.{fk['ref_column']}`")
            out.append("")
        ext = EXTERNAL_REFS.get(db, {})
        if ext:
            out.append("Внешние ссылки между БД (не FK; проверяются через REST API):")
            out.append("")
            for t, mapping in ext.items():
                for col, target in mapping.items():
                    out.append(f"- `{t}.{col}` → `{target}`")
            out.append("")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# Отрисовка ER-диаграммы по данным из БД
# ---------------------------------------------------------------------------

ROW_H = 23
HEADER_H = 32
NAME_SIZE = 18
COL_SIZE = 15
TYPE_SIZE = 11.5
KEY_SIZE = 11.5


class ERTableCompact:
    """Компактная таблица ER-диаграммы: крупный шрифт, узкий блок (для печати в ПЗ)."""

    def __init__(self, name: str, columns: list[tuple[str, str, str]], x: int, y: int, w: int,
                 fill: str = C["blue_fill"], header: str = C["header_blue"]):
        self.name = name
        self.columns = columns  # (column, key, type)
        self.x, self.y, self.w = x, y, w
        self.h = HEADER_H + len(columns) * ROW_H + 8
        self.fill, self.header = fill, header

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
        svg.text(x + w / 2, y + HEADER_H / 2 + 1, self.name, size=NAME_SIZE, weight="bold",
                 fill=C["text"])
        for i, (col, key, typ) in enumerate(self.columns):
            cy = y + HEADER_H + i * ROW_H + ROW_H / 2
            if i > 0:
                svg.line(x + 1, y + HEADER_H + i * ROW_H, x + w - 1, y + HEADER_H + i * ROW_H,
                         color="#C5D3DE", sw=0.6)
            key_color = {"PK": "#1F4E79", "FK": "#6B4FA0", "внеш": "#9C5A12"}.get(key, C["text"])
            if key:
                svg.text(x + 7, cy, key, size=KEY_SIZE, anchor="start", weight="bold", fill=key_color)
            svg.text(x + 44, cy, col, size=COL_SIZE, anchor="start",
                     weight="bold" if key == "PK" else "normal",
                     fill="#111827" if key == "PK" else C["text"])
            svg.text(x + w - 7, cy, typ, size=TYPE_SIZE, anchor="end", fill=C["muted"])


def _width_for(rows: list[tuple[str, str, str]], title: str) -> int:
    name_w = max(len(c) for c, _, _ in rows)
    type_w = max(len(t) for _, _, t in rows)
    w_body = 44 + name_w * COL_SIZE * 0.58 + 6 + type_w * TYPE_SIZE * 0.58 + 12
    w_title = len(title) * NAME_SIZE * 0.58 + 24
    return int(max(200, min(320, max(w_body, w_title))))


def build_svg(db: str, schema: dict, taken_at: str) -> Svg:
    tables = schema["tables"]
    con = schema["constraints"]
    ext = EXTERNAL_REFS.get(db, {})

    # уровни по FK: уровень = 1 + max(уровень родителя)
    level_cache: dict[str, int] = {}

    def level_of(name: str, stack: tuple[str, ...] = ()) -> int:
        if name in level_cache:
            return level_cache[name]
        if name in stack:
            return 0
        parents = [fk["ref_table"] for fk in tables[name]["fks"]
                   if fk["ref_table"] in tables and fk["ref_table"] != name]
        lv = 0 if not parents else 1 + max(level_of(p, stack + (name,)) for p in parents)
        level_cache[name] = lv
        return lv

    for name in tables:
        level_of(name)

    by_level: dict[int, list[str]] = defaultdict(list)
    for name in sorted(tables, key=lambda n: (level_cache[n], n)):
        by_level[level_cache[name]].append(name)
    max_level = max(by_level)
    columns = [by_level[i] for i in range(max_level + 1)]

    # строки таблиц (ключи: PK / FK / внеш)
    table_rows: dict[str, list[tuple[str, str, str]]] = {}
    for name, t in tables.items():
        rows: list[tuple[str, str, str]] = []
        for c in t["columns"]:
            key = ""
            if c["name"] in t["pk"]:
                key = "PK"
            else:
                for fk in t["fks"]:
                    if fk["column"] == c["name"]:
                        key = "FK"
                if not key and c["name"] in ext.get(name, {}):
                    key = "внеш"
            rows.append((c["name"], key, c["type"]))
        table_rows[name] = rows

    col_w = []
    for names in columns:
        col_w.append(max(_width_for(table_rows[n], n) for n in names))

    margin, top, lane_y = 26, 62, 24
    gap_x, gap_y = 86, 40
    xs = []
    cur = margin
    for w in col_w:
        xs.append(cur)
        cur += w + gap_x
    width = cur - gap_x + margin

    box_h = {name: HEADER_H + len(table_rows[name]) * ROW_H + 8 for name in tables}
    totals = []
    for names in columns:
        totals.append(sum(box_h[n] for n in names) + gap_y * (len(names) - 1))
    max_total = max(totals)

    boxes: dict[str, ERTableCompact] = {}
    for li, names in enumerate(columns):
        y = top + (max_total - totals[li]) // 2
        for name in names:
            box = ERTableCompact(name, table_rows[name], xs[li], y, col_w[li])
            boxes[name] = box
            y += box_h[name] + gap_y

    # примечания
    ncols = sum(len(t["columns"]) for t in tables.values())
    note_lines = [
        f"Источник: системный каталог PostgreSQL (information_schema, pg_constraint), БД {db}; "
        f"снято {taken_at} UTC.",
        f"Таблиц: {len(tables)} · колонок: {ncols} · PK: {con.get('p', 0)} · "
        f"FK: {con.get('f', 0)} · UNIQUE: {con.get('u', 0)} · CHECK: {con.get('c', 0)}.",
    ]
    ext_items = [f"{t}.{c} → {target}" for t, m in ext.items() for c, target in m.items()]
    if ext_items:
        note_lines.append("Внешние ссылки (не FK PostgreSQL, через API): " + "; ".join(ext_items) + ".")
    NOTE_SIZE = 12.5
    max_chars = max(40, int((width - 2 * margin - 30) / (NOTE_SIZE * 0.58)))
    wrapped: list[str] = []
    for line in note_lines:
        cur_line = line
        while len(cur_line) > max_chars:
            cut = cur_line.rfind(" ", 0, max_chars)
            if cut < 20:
                cut = max_chars
            wrapped.append(cur_line[:cut].rstrip())
            cur_line = "    " + cur_line[cut:].lstrip()
        wrapped.append(cur_line)
    notes_h = 34 + 19 * len(wrapped) + 10
    notes_y = top + max_total + 22
    height = notes_y + notes_h + 18

    s = Svg(width, height)
    s.text(margin, 24, f"{db} — ER-диаграмма из PostgreSQL",
           size=17, anchor="start", weight="bold", fill=C["text"])
    for b in boxes.values():
        b.draw(s)

    col_of = {name: li for li, names in enumerate(columns) for name in names}

    def pk_of(name: str, ref_col: str) -> str:
        cols = [c["name"] for c in tables[name]["columns"]]
        return ref_col if ref_col in cols else next(iter(tables[name]["pk"]))

    # собираем связи и разводим точки прикрепления, если из одной колонки их несколько
    conns = []
    for child in sorted(tables):
        for fk in tables[child]["fks"]:
            parent = fk["ref_table"]
            if parent not in boxes:
                continue
            cp, cc = col_of[parent], col_of[child]
            if cp >= cc:
                continue  # в наших схемах таких связей нет
            conns.append((parent, pk_of(parent, fk["ref_column"]), child, fk["column"]))

    p_anchor: dict[tuple[str, str], list[int]] = defaultdict(list)
    c_anchor: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, (parent, pcol, child, ccol) in enumerate(conns):
        p_anchor[(parent, pcol)].append(i)
        c_anchor[(child, ccol)].append(i)
    off_p: dict[int, float] = {}
    off_c: dict[int, float] = {}
    for idxs in p_anchor.values():
        n = len(idxs)
        for k, i in enumerate(idxs):
            off_p[i] = (k - (n - 1) / 2) * 16
    for idxs in c_anchor.values():
        n = len(idxs)
        for k, i in enumerate(idxs):
            off_c[i] = (k - (n - 1) / 2) * 16

    gap_use: dict[int, int] = defaultdict(int)
    for ci, (parent, pcol, child, ccol) in enumerate(conns):
        cp, cc = col_of[parent], col_of[child]
        px, py = boxes[parent].right(pcol)
        cx, cy = boxes[child].left(ccol)
        p = (px, py + off_p[ci])
        c = (cx, cy + off_c[ci])
        # переносим блок if/else в цикл
        if True:
            if cc == cp + 1:
                left_edge = xs[cp] + col_w[cp]
                right_edge = xs[cc]
                n = gap_use[cp]
                gap_use[cp] += 1
                gx = (left_edge + right_edge) / 2 + (-18 if n % 2 == 0 else 18)
                pts = [p, (gx, p[1]), (gx, c[1]), c]
            else:
                g1 = (xs[cp] + col_w[cp] + xs[cp + 1]) / 2
                g2 = (xs[cc - 1] + col_w[cc - 1] + xs[cc]) / 2
                n1 = gap_use[cp]
                gap_use[cp] += 1
                n2 = gap_use[cc - 1]
                gap_use[cc - 1] += 1
                gx1 = g1 + (-18 if n1 % 2 == 0 else 18)
                gx2 = g2 + (-18 if n2 % 2 == 0 else 18)
                pts = [p, (gx1, p[1]), (gx1, lane_y), (gx2, lane_y), (gx2, c[1]), c]
            er_link(s, pts)

    s.group_box(margin, notes_y, width - 2 * margin, notes_h, "Примечания",
                fill="#FFFFFF", dash="4 3", title_size=13)
    for i, line in enumerate(wrapped):
        s.text(margin + 12, notes_y + 36 + i * 19, line, size=NOTE_SIZE, anchor="start")
    return s


def render_png(svg_obj: Svg, png_path: Path) -> None:
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = SRC_DIR / f"{png_path.stem}.svg"
    html_path = SRC_DIR / f"{png_path.stem}.html"
    svg_path.write_text(svg_obj.svg(), encoding="utf-8")
    html_path.write_text(
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        "<style>html,body{margin:0;padding:0;background:#fff}svg{display:block}</style>"
        f"</head><body>{svg_obj.svg()}</body></html>",
        encoding="utf-8",
    )
    res = subprocess.run(
        ["firefox", "--headless", "--screenshot", str(png_path),
         f"--window-size={svg_obj.w},{svg_obj.h}", html_path.as_uri()],
        capture_output=True, text=True, timeout=120,
    )
    if not png_path.exists():
        raise RuntimeError(f"firefox failed for {png_path.name}: {res.stderr[-400:]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-render", action="store_true", help="не запускать Firefox (только .mmd/.md)")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    taken_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    schemas = {db: load_schema(db) for db in DBS}

    for db in DBS:
        schema = schemas[db]
        (OUT_DIR / f"er_{db}.mmd").write_text(mermaid_for(db, schema), encoding="utf-8")
        if args.no_render:
            print(f"{db}: tables={len(schema['tables'])} → er_{db}.mmd (render skipped)")
            continue
        svg_obj = build_svg(db, schema, taken_at)
        png_path = OUT_DIR / f"er_{db}.png"
        render_png(svg_obj, png_path)
        print(f"{db}: tables={len(schema['tables'])}  {svg_obj.w}x{svg_obj.h}  "
              f"→ {png_path.relative_to(ROOT)} ({png_path.stat().st_size // 1024} KB)")

    (OUT_DIR / "schema_snapshot.md").write_text(snapshot_md(schemas, taken_at), encoding="utf-8")
    print(f"snapshot: {OUT_DIR.relative_to(ROOT)}/schema_snapshot.md, mermaid: *.mmd")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
