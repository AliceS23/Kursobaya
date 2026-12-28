"""Общие настройки сервисов (переменные окружения)."""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://postgres:postgres@postgres:5432/postgres"

    # Межсервисное взаимодействие (приватный REST API)
    stock_url: str = "http://stock:8002"
    fulfillment_url: str = "http://fulfillment:8003"
    internal_token: str = "flower-internal-token"
    http_timeout: float = 3.0

    # Секреты
    payment_webhook_secret: str = "flower-webhook-secret"
    customer_hmac_secret: str = "flower-customer-salt"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
