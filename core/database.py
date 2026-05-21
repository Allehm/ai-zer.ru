"""
Асинхронное подключение к PostgreSQL (asyncpg + SQLAlchemy 2.0).
"""
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import declarative_base

from config.settings import settings

# Асинхронный движок
engine = create_async_engine(
    settings.database_url,
    pool_size=settings.database_pool_size,
    max_overflow=settings.database_max_overflow,
    pool_timeout=30,            # секунд ожидания освобождения соединения
    pool_recycle=3600,          # переподключение через час
    echo=settings.debug,        # логирование SQL только в debug
    # connect_args={"server_settings": {"application_name": "seo_analyzer"}},
)

# Фабрика сессий
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,     # важно: объекты не истекают после коммита
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Генератор асинхронных сессий для использования в Depends.
    Гарантирует закрытие сессии при выходе из контекста.
    """
    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# Декларативная база для моделей
Base = declarative_base()