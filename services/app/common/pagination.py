"""Курсорная пагинация: (updated_at, id) с параметрами limit, cursor, updated_since, until."""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Any, Sequence

from fastapi import HTTPException


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def encode_cursor(updated_at: datetime, id_value: int) -> str:
    payload = {"u": ensure_utc(updated_at).isoformat(), "id": int(id_value)}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        updated_at = ensure_utc(datetime.fromisoformat(data["u"]))
        return updated_at, int(data["id"])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Invalid cursor: {exc}") from exc


def fetch_page(
    conn,
    *,
    table: str,
    id_column: str,
    columns: Sequence[str],
    limit: int,
    cursor: str | None = None,
    updated_since: datetime | None = None,
    until: datetime | None = None,
    where_sql: str | None = None,
    where_params: Sequence[Any] = (),
) -> tuple[list[dict[str, Any]], str | None]:
    """Вернуть страницу строк, упорядоченную по (updated_at, id_column).

    next_cursor возвращается только если страница заполнена целиком (возможно, есть ещё).
    """
    cols = ", ".join(columns)
    conditions: list[str] = []
    params: list[Any] = []

    if where_sql:
        conditions.append(f"({where_sql})")
        params.extend(where_params)
    if updated_since is not None:
        conditions.append("updated_at > %s")
        params.append(ensure_utc(updated_since))
    if until is not None:
        conditions.append("updated_at <= %s")
        params.append(ensure_utc(until))
    if cursor:
        cur_updated_at, cur_id = decode_cursor(cursor)
        conditions.append(f"(updated_at > %s OR (updated_at = %s AND {id_column} > %s))")
        params.extend([cur_updated_at, cur_updated_at, cur_id])

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    sql = (
        f"SELECT {cols} FROM {table} {where} "
        f"ORDER BY updated_at, {id_column} LIMIT %s"
    )
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    next_cursor = None
    if len(rows) == limit:
        last = rows[-1]
        next_cursor = encode_cursor(last["updated_at"], last[id_column])
    return rows, next_cursor
