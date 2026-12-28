#!/usr/bin/env python3
"""Скриншот экрана на GNOME/Wayland через xdg-desktop-portal (org.freedesktop.portal.Screenshot).

Использование:
    python3 scripts/term_shoot.py docs/screenshots/term_demo_scenario.png

Что происходит: GNOME показывает системный запрос «Разрешить сделать скриншот экрана?» —
нажмите «Разрешить». После этого снимок всего экрана сохраняется в ~/Изображения
и копируется в указанный файл. Терминал перед съёмкой лучше развернуть на весь экран
(или сделать окно достаточного размера), чтобы в кадр попал весь вывод команды.

Зависимости: только python3-gi (уже установлен в системе), без внешних пакетов.
"""
from __future__ import annotations

import os
import shutil
import sys
import time
import urllib.parse
from pathlib import Path

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402

try:
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio  # noqa: E402
except Exception as exc:  # pragma: no cover
    print(f"Не удалось загрузить Gio: {exc}", file=sys.stderr)
    raise SystemExit(1)


def take_screenshot(timeout_sec: int = 90) -> str | None:
    """Вызвать портал скриншотов; вернуть путь к файлу снимка или None."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    unique = bus.get_unique_name()          # например ':1.123'
    sender = unique[1:].replace(".", "_")
    token = f"term_shoot_{os.getpid()}"
    req_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

    result: dict = {"done": False, "code": None, "uri": None}

    def on_response(_conn, _sender, _path, _iface, _signal, params):
        code, results = params.unpack()
        result["done"] = True
        result["code"] = code
        result["uri"] = results.get("uri") if isinstance(results, dict) else None

    bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.Request",
        "Response",
        req_path,
        None,
        Gio.DBusSignalFlags.NONE,
        on_response,
    )

    options = {
        "handle_token": GLib.Variant("s", token),
        "interactive": GLib.Variant("b", False),
        "modal": GLib.Variant("b", False),
    }
    reply = bus.call_sync(
        "org.freedesktop.portal.Desktop",
        "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.Screenshot",
        "Screenshot",
        GLib.Variant("(sa{sv})", ("", options)),
        GLib.VariantType.new("(o)"),
        Gio.DBusCallFlags.NONE,
        -1,
        None,
    )
    handle = reply.unpack()[0]
    if handle != req_path:
        # портал вернул свой путь — переподписываемся
        bus.signal_subscribe(
            "org.freedesktop.portal.Desktop",
            "org.freedesktop.portal.Request",
            "Response",
            handle,
            None,
            Gio.DBusSignalFlags.NONE,
            on_response,
        )

    loop = GLib.MainLoop()
    deadline = time.monotonic() + timeout_sec

    def on_timeout():
        if not result["done"]:
            loop.quit()
        return False

    GLib.timeout_add_seconds(max(1, int(timeout_sec)), on_timeout)
    # ждём ответа
    while not result["done"] and time.monotonic() < deadline:
        ctx = GLib.MainContext.default()
        while ctx.iteration(False):
            pass
        time.sleep(0.05)

    if not result["done"]:
        print("Портал не ответил (запрос на скриншот не подтверждён вовремя).", file=sys.stderr)
        return None
    if result["code"] != 0 or not result["uri"]:
        print(f"Скриншот отклонён (код {result['code']}).", file=sys.stderr)
        return None
    parsed = urllib.parse.urlparse(result["uri"])
    return urllib.parse.unquote(parsed.path)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        print("Использование: python3 scripts/term_shoot.py <куда_сохранить.png>")
        return 2
    dest = Path(sys.argv[1])
    if dest.suffix.lower() != ".png":
        print("Расширение файла должно быть .png", file=sys.stderr)
        return 2
    src = take_screenshot()
    if not src:
        return 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    print(f"Скриншот сохранён: {dest}  (источник: {src})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
