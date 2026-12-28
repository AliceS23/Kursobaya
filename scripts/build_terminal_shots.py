#!/usr/bin/env python3
"""Рендер текстовых логов команд в PNG-скриншоты терминального вида (docs/screenshots/term_*.png).

Берёт файлы из docs/screenshots/logs/*.txt (реальные выводы команд, снятые на стенде)
и оформляет их как окно терминала через headless Firefox.
"""
from __future__ import annotations

import html
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "docs" / "screenshots" / "logs"
OUT = ROOT / "docs" / "screenshots"
SRC = OUT / "src"

SHOTS = {
    "demo_scenario": ("term_demo_scenario.png", "Демо-сценарий: ключевой сценарий раздела 8 ПЗ"),
    "pytest": ("term_pytest.png", "Unit-тесты ETL (pytest)"),
    "docker_compose_ps": ("term_docker_compose_ps.png", "Состав стенда: docker compose ps"),
    "etl_once": ("term_etl_once.png", "Цикл ETL: python -m etl.main --once"),
    "cb_live": ("term_cb_live.png", "Живая проверка Circuit Breaker"),
}


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def render(log_name: str, png_name: str, title: str) -> None:
    txt = (LOGS / f"{log_name}.txt").read_text(encoding="utf-8")
    lines = txt.rstrip("\n").split("\n")
    # ширина окна по самой длинной строке (с ограничением)
    max_len = max((len(l) for l in lines), default=60)
    font = 13 if max_len > 100 else 14
    line_h = 20
    pad = 22
    width = int(min(1800, max(760, max_len * font * 0.62 + pad * 2 + 20)))
    height = pad * 2 + 34 + len(lines) * line_h + 16

    body_lines = []
    for line in lines:
        low = line.lower()
        if line.startswith("$ ") or line.startswith("      ") and "flower-etl" in line or line.startswith("      -e "):
            cls = "cmd"
        elif line.startswith("[OK") or " passed" in low or line.startswith("ДЕМО") or "ДЕМО-СЦЕНАРИЙ ПРОЙДЕН" in line:
            cls = "ok"
        elif "FAIL" in line or "ERROR" in line or line.startswith("Traceback") or "Exception" in line:
            cls = "err"
        elif line.startswith("цикл") or line.startswith("ts ") or line.startswith("ias.etl_cb") or line.startswith("--- Журнал"):
            cls = "cb"
        elif line.startswith("История состояний"):
            cls = "ok"
        elif set(line.strip()) <= {"-", " "} and line.strip():
            cls = "sep"
        else:
            cls = "out"
        # wrap long lines instead of clipping
        chunks = []
        limit = max(40, int((width - pad * 2 - 20) / (font * 0.62)))
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        chunks.append(line)
        for c in chunks:
            body_lines.append(f'<div class="line {cls}">{esc(c) if c else "&nbsp;"}</div>')

    doc = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;background:#0d1117}}
body{{width:{width}px}}
.win{{width:{width}px;background:#0d1117;border-radius:10px;overflow:hidden;
      box-shadow:0 0 0 1px #30363d;font-family:'DejaVu Sans Mono','Liberation Mono',monospace;font-size:{font}px;line-height:1.42}}
.bar{{height:34px;background:#161b22;border-bottom:1px solid #30363d;display:flex;align-items:center;padding:0 14px;gap:8px}}
.dot{{width:11px;height:11px;border-radius:50%}}
.d1{{background:#ff5f56}} .d2{{background:#ffbd2e}} .d3{{background:#27c93f}}
.ttl{{margin-left:12px;color:#8b949e;font-size:12px;font-family:'Liberation Sans',Arial,sans-serif}}
.body{{padding:{pad - 6}px {pad}px {pad}px {pad}px}}
.line{{white-space:pre;color:#c9d1d9;min-height:{line_h}px}}
.cmd{{color:#7ee787;font-weight:bold}}
.ok{{color:#3fb950}}
.err{{color:#f85149}}
.cb{{color:#d2a8ff}}
.sep{{color:#8b949e}}
.out{{color:#c9d1d9}}
</style></head><body>
<div class="win">
  <div class="bar"><span class="dot d1"></span><span class="dot d2"></span><span class="dot d3"></span>
  <span class="ttl">{esc(title)}</span></div>
  <div class="body">{''.join(body_lines)}</div>
</div>
</body></html>"""
    SRC.mkdir(parents=True, exist_ok=True)
    html_path = SRC / f"{png_name}.html"
    html_path.write_text(doc, encoding="utf-8")
    png_path = OUT / png_name
    res = subprocess.run(["firefox", "--headless", "--screenshot", str(png_path),
                          f"--window-size={width},{height}", html_path.as_uri()],
                         capture_output=True, text=True, timeout=120)
    if not png_path.exists():
        raise RuntimeError(f"firefox failed: {res.stderr[-400:]}")
    print(f"  {png_name}  {width}x{height}  ({png_path.stat().st_size // 1024} KB)")


def main() -> int:
    for log_name, (png_name, title) in SHOTS.items():
        if not (LOGS / f"{log_name}.txt").exists():
            print(f"skip {log_name}: log not found", file=sys.stderr)
            continue
        render(log_name, png_name, title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
