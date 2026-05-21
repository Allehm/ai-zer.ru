"""
Зависимости FastAPI: БД, кэш, реестр анализаторов, настройки.
"""
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.cache import AbstractCacheBackend
from core.database import get_async_session
from core.registry.analyzer_registry import AnalyzerRegistry
from config.settings import Settings


# ---------- База данных ----------
async def get_db() -> AsyncSession:
    """
    Возвращает асинхронную сессию БД.
    Использовать в роутерах: db: AsyncSession = Depends(get_db).
    """
    async for session in get_async_session():
        yield session


# ---------- Кэш ----------
def get_cache(request: Request) -> AbstractCacheBackend:
    """
    Возвращает активный бэкенд кэша, сохранённый в app.state при старте.
    """
    cache: AbstractCacheBackend | None = getattr(request.app.state, "cache", None)
    if cache is None:
        raise RuntimeError("Кэш не инициализирован в lifespan")
    return cache


# ---------- Реестр анализаторов ----------
def get_registry(request: Request) -> AnalyzerRegistry:
    """
    Возвращает реестр анализаторов, заполненный при старте.
    """
    registry: AnalyzerRegistry | None = getattr(request.app.state, "registry", None)
    if registry is None:
        raise RuntimeError("Реестр анализаторов не инициализирован в lifespan")
    return registry


# ---------- Настройки (опционально) ----------
def get_settings(request: Request) -> Settings:
    """
    Возвращает глобальный объект настроек.
    Может быть сохранён в app.state.settings.
    """
    settings_obj: Settings | None = getattr(request.app.state, "settings", None)
    if settings_obj is None:
        # fallback на импортированный экземпляр
        from config.settings import settings as global_settings
        return global_settings
    return settings_obj


# Типизированные аннотации для удобства использования в роутерах (FastAPI + Annotated)
DBSession = Annotated[AsyncSession, Depends(get_db)]
CacheBackend = Annotated[AbstractCacheBackend, Depends(get_cache)]
Registry = Annotated[AnalyzerRegistry, Depends(get_registry)]
AppSettings = Annotated[Settings, Depends(get_settings)]