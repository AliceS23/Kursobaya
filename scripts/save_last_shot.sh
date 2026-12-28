#!/usr/bin/env bash
# Берёт самый свежий PNG-скриншот из ~/Изображения и сохраняет его под нужным именем
# в prototype/docs/screenshots/.
#
# Использование:
#   bash scripts/save_last_shot.sh term_demo_scenario.png
# (после того как вы нажали Alt+Print и снимок окна терминала появился в ~/Изображения)
set -euo pipefail

name="${1:-}"
if [ -z "$name" ]; then
  echo "Использование: bash scripts/save_last_shot.sh <имя_файла.png>"
  echo "Например:       bash scripts/save_last_shot.sh term_demo_scenario.png"
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST_DIR="$ROOT/docs/screenshots"
SRC_DIR="${XDG_PICTURES_DIR:-$HOME/Изображения}"
[ -d "$SRC_DIR" ] || SRC_DIR="$HOME/Pictures"

src="$(ls -t "$SRC_DIR"/*.png 2>/dev/null | head -n 1 || true)"
if [ -z "$src" ]; then
  echo "В $SRC_DIR нет PNG-скриншотов. Сделайте снимок окна (Alt+Print) и повторите."
  exit 1
fi

mkdir -p "$DEST_DIR"
cp "$src" "$DEST_DIR/$name"
echo "OK: $DEST_DIR/$name"
echo "    из: $src ($(stat -c '%s' "$src") байт)"
