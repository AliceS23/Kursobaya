"""Аутентификация межсервисных вызовов и псевдонимизация клиентов."""
from __future__ import annotations

import hashlib
import hmac

from fastapi import Header, HTTPException

from app.common.config import get_settings


def require_internal_token(
    x_internal_token: str | None = Header(default=None, alias="X-Internal-Token"),
) -> None:
    """Проверка общего токена для внутренних (мутирующих) вызовов между сервисами."""
    expected = get_settings().internal_token
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_internal_token", "message": "Invalid or missing X-Internal-Token"},
        )


def pseudonymize_customer(customer_id: int, secret: str) -> str:
    """Псевдонимизированный ключ клиента для аналитического контура (HMAC-SHA256)."""
    digest = hmac.new(secret.encode("utf-8"), str(customer_id).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"cust_{digest[:16]}"
