"""
Фабрика FastAPI-приложения.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.middleware.rate_limit import RateLimitMiddleware
from app.lifespan import lifespan
from config.settings import Settings, settings


class CacheControlMiddleware(BaseHTTPMiddleware):
    """Добавляет Cache-Control для статических ресурсов."""

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif request.url.path in ("/health", "/version"):
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Яндекс AI SEO Анализатор",
        description="Коммерческий SaaS для SEO-анализа",
        version="0.2.0",
        lifespan=lifespan,
    )

    # CORS — на проде только конкретный домен
    cors_origins = (
        ["https://ai-zer.ru"]
        if settings.app_env == "production"
        else ["*"]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Gzip-сжатие ответов
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # Cache-Control для статики
    app.add_middleware(CacheControlMiddleware)

    # Рейт-лимитинг через Redis (добавим позже, когда будет Redis в app.state)
    # app.add_middleware(RateLimitMiddleware, redis=app.state.redis)

    # Подключаем роутеры
    from app.api import system, analysis, auth, billing, integrations

    app.include_router(system.router)
    app.include_router(analysis.router)
    app.include_router(auth.router)
    app.include_router(billing.router)
    app.include_router(integrations.router)

    return app
