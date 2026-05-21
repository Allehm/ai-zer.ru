#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Централизованные настройки приложения.
Загружает .env, переменные окружения и валидирует типы.
"""

from typing import List, Optional
from pydantic import Field, field_validator, validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ============================================
    # ОКРУЖЕНИЕ
    # ============================================
    app_env: str = Field("development", alias="APP_ENV")
    debug: bool = Field(False, alias="DEBUG")

    # ============================================
    # БЕЗОПАСНОСТЬ
    # ============================================
    secret_key: str = Field(..., alias="SECRET_KEY")
    jwt_algorithm: str = Field("HS256", alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(1440, alias="JWT_EXPIRE_MINUTES")
    api_key_required: bool = Field(False, alias="API_KEY_REQUIRED")
    api_keys: Optional[List[str]] = Field(default_factory=list, alias="API_KEYS")
    verify_ssl: bool = Field(False, alias="VERIFY_SSL")

    # ============================================
    # СЕРВЕР
    # ============================================
    host: str = Field("0.0.0.0", alias="HOST")
    port: int = Field(8000, alias="PORT")
    api_base_url: str = Field("http://localhost:8000", alias="API_BASE_URL")
    max_request_size_mb: int = Field(10, alias="MAX_REQUEST_SIZE_MB")
    max_workers: int = Field(4, alias="MAX_WORKERS")

    # ============================================
    # БАЗА ДАННЫХ
    # ============================================
    database_url: str = Field(..., alias="DATABASE_URL")
    database_pool_size: int = Field(20, alias="DATABASE_POOL_SIZE")
    database_max_overflow: int = Field(10, alias="DATABASE_MAX_OVERFLOW")

    # ============================================
    # REDIS
    # ============================================
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")
    redis_password: Optional[str] = Field(None, alias="REDIS_PASSWORD")

    # ============================================
    # API КЛЮЧИ
    # ============================================
    google_crux_api_keys: Optional[List[str]] = Field(default_factory=list, alias="GOOGLE_CRUX_API_KEYS")
    pagespeed_api_key: Optional[str] = Field(None, alias="PAGESPEED_API_KEY")
    yandex_oauth_token: Optional[str] = Field(None, alias="YANDEX_OAUTH_TOKEN")
    yandex_webmaster_token: Optional[str] = Field(None, alias="YANDEX_WEBMASTER_TOKEN")

    # ============================================
    # OAuth Яндекс
    # ============================================
    yandex_client_id: Optional[str] = Field(None, alias="YANDEX_CLIENT_ID")
    yandex_client_secret: Optional[str] = Field(None, alias="YANDEX_CLIENT_SECRET")
    yandex_redirect_uri: Optional[str] = Field(None, alias="YANDEX_REDIRECT_URI")

    # ============================================
    # OAuth Google
    # ============================================
    google_client_id: Optional[str] = Field(None, alias="GOOGLE_CLIENT_ID")
    google_client_secret: Optional[str] = Field(None, alias="GOOGLE_CLIENT_SECRET")
    google_redirect_uri: Optional[str] = Field(None, alias="GOOGLE_REDIRECT_URI")

    # ============================================
    # ПЛАТЕЖИ
    # ============================================
    yoo_kassa_shop_id: Optional[str] = Field(None, alias="YOO_KASSA_SHOP_ID")
    yoo_kassa_secret_key: Optional[str] = Field(None, alias="YOO_KASSA_SECRET_KEY")
    stripe_secret_key: Optional[str] = Field(None, alias="STRIPE_SECRET_KEY")
    stripe_webhook_secret: Optional[str] = Field(None, alias="STRIPE_WEBHOOK_SECRET")

    # ============================================
    # ЛИМИТЫ ТАРИФОВ
    # ============================================
    guest_daily_limit: int = Field(1, alias="GUEST_DAILY_LIMIT")
    free_monthly_limit: int = Field(3, alias="FREE_MONTHLY_LIMIT")
    freelancer_monthly_limit: int = Field(15, alias="FREELANCER_MONTHLY_LIMIT")
    pro_monthly_limit: int = Field(50, alias="PRO_MONTHLY_LIMIT")
    agency_monthly_limit: int = Field(200, alias="AGENCY_MONTHLY_LIMIT")

    # ============================================
    # КЭШ
    # ============================================
    analysis_cache_ttl: int = Field(1800, alias="ANALYSIS_CACHE_TTL")
    crux_cache_ttl: int = Field(86400, alias="CRUX_CACHE_TTL")
    whois_cache_ttl: int = Field(21600, alias="WHOIS_CACHE_TTL")
    robots_cache_ttl: int = Field(3600, alias="ROBOTS_CACHE_TTL")
    guest_result_ttl: int = Field(86400, alias="GUEST_RESULT_TTL")

    # ============================================
    # АНАЛИЗ
    # ============================================
    analyzer_timeout: float = Field(10.0, alias="ANALYZER_TIMEOUT")
    global_timeout: float = Field(90.0, alias="GLOBAL_TIMEOUT")
    max_pages_per_site: int = Field(200, alias="MAX_PAGES_PER_SITE")
    max_sitemap_urls: int = Field(1000, alias="MAX_SITEMAP_URLS")
    max_sitemaps: int = Field(50, alias="MAX_SITEMAPS")

    # ============================================
    # МОНИТОРИНГ
    # ============================================
    sentry_dsn: Optional[str] = Field(None, alias="SENTRY_DSN")
    prometheus_enabled: bool = Field(False, alias="PROMETHEUS_ENABLED")
    prometheus_port: int = Field(9090, alias="PROMETHEUS_PORT")

    # ============================================
    # ЛОГИ
    # ============================================
    log_level: str = Field("INFO", alias="LOG_LEVEL")
    log_format: str = Field("text", alias="LOG_FORMAT")
    log_dir: str = Field("logs", alias="LOG_DIR")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("api_keys", "google_crux_api_keys", mode="before")
    @classmethod
    def parse_list_fields(cls, v):
        if isinstance(v, str):
            if not v.strip():
                return []
            return [item.strip() for item in v.split(",") if item.strip()]
        if isinstance(v, list):
            return v
        return []

    @validator("database_url")
    def validate_database_url(cls, v):
        if not v.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL должен начинаться с postgresql+asyncpg://")
        return v

    @validator("secret_key")
    def validate_secret_key(cls, v):
        if len(v) < 32:
            raise ValueError("SECRET_KEY должен быть минимум 32 символа")
        return v


# Глобальный экземпляр
settings = Settings()