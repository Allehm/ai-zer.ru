"""
Системные эндпоинты: healthcheck, версия, статус.
"""
from fastapi import APIRouter
from datetime import datetime, timezone
from config.settings import settings

router = APIRouter(tags=["system"])

@router.get("/health")
async def health():
    """Проверка жизнеспособности сервера."""
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "environment": settings.app_env,
        "debug": settings.debug,
    }

@router.get("/version")
async def version():
    """Информация о версии API."""
    return {
        "version": "0.2.0",
        "stage": "alpha",
        "build": "002",
    }