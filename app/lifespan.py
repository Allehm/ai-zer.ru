"""
Управление жизненным циклом приложения:
- подключение к БД и Redis
- инициализация кэша, реестра анализаторов
- корректное освобождение ресурсов
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config.settings import settings
from core.cache.memory_backend import MemoryCache
from core.cache.redis_backend import RedisCache
from core.registry.analyzer_registry import AnalyzerRegistry

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ============== Startup ==============
    logger.info("Инициализация сервисов...")

    # 1. База данных
    engine = create_async_engine(
        settings.database_url,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        echo=settings.debug,
    )
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    app.state.db_engine = engine
    app.state.db_session_factory = session_factory
    logger.info("Подключение к PostgreSQL готово")

    # 2. Redis (опционально, с fallback на MemoryCache)
    redis: Redis | None = None
    if settings.redis_url:
        try:
            redis = Redis.from_url(
                settings.redis_url,
                password=settings.redis_password,
                decode_responses=True,
            )
            await redis.ping()
            app.state.redis = redis
            logger.info("Подключение к Redis успешно")
        except Exception as e:
            logger.error(f"Ошибка подключения к Redis: {e}. Работаем без кэша Redis.")
            redis = None

    # 3. Кэш (выбираем backend)
    if redis:
        cache = RedisCache(redis, default_ttl=settings.analysis_cache_ttl)
    else:
        cache = MemoryCache(default_ttl=settings.analysis_cache_ttl)
    app.state.cache = cache

    # 4. Реестр анализаторов с автозагрузкой
    registry = AnalyzerRegistry()
    await registry.discover_analyzers()
    app.state.registry = registry
    logger.info(f"Загружено анализаторов: {sum(len(v) for v in registry._analyzers.values())}")

    # Сохраняем настройки (для DI)
    app.state.settings = settings

    logger.info("Приложение готово к работе")
    yield

    # ============== Shutdown ==============
    logger.info("Остановка приложения...")
    if redis:
        await redis.close()
    await engine.dispose()
    logger.info("Ресурсы освобождены")