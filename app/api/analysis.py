"""
Роутер для запуска SEO-анализа.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import DBSession, CacheBackend, Registry
from core.services.subscription_service import SubscriptionService
from core.registry.analyzer_registry import AnalyzerRegistry
from core.cache import AbstractCacheBackend
from pydantic import BaseModel, HttpUrl
from typing import List, Optional

router = APIRouter(prefix="/analysis", tags=["analysis"])

class AnalyzeRequest(BaseModel):
    url: HttpUrl
    analyzers: List[str]  # список названий анализаторов, например ["seo_title", "neuro_alice"]
    use_cache: bool = True

class AnalyzeResponse(BaseModel):
    task_id: Optional[str] = None
    results: dict
    cached: bool = False

@router.post("/", response_model=AnalyzeResponse)
async def run_analysis(
    payload: AnalyzeRequest,
    db: DBSession,
    cache: CacheBackend,
    registry: Registry,
    # user: User = Depends(get_current_user)  # добавим после auth
):
    """
    Запускает указанные анализаторы для URL.
    Пока без авторизации (заглушка), но проверка лимитов закомментирована.
    """
    # Временно без пользователя, чтобы не блокировать тесты.
    # Когда появится auth, мы получим user из токена и передадим в сервис.

    # Проверка подписки (пока пропускаем, т.к. нет пользователя)
    # can, reason = await SubscriptionService.can_analyze(db, user)
    # if not can:
    #     raise HTTPException(status_code=402, detail=reason)

    # Проверяем, что все запрошенные анализаторы существуют
    available = registry.list_names()
    unknown = [a for a in payload.analyzers if a not in available]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Неизвестные анализаторы: {', '.join(unknown)}")

    # Проверяем кэш
    cache_key = f"analysis:{payload.url}:{','.join(sorted(payload.analyzers))}"
    if payload.use_cache:
        cached_result = await cache.get(cache_key)
        if cached_result:
            return AnalyzeResponse(results=cached_result, cached=True)

    # Запускаем анализаторы (синхронно, в будущем – через arq)
    results = {}
    for name in payload.analyzers:
        analyzer = registry.get(name)
        if analyzer:
            # Здесь должен быть асинхронный вызов анализатора
            # Пока заглушка: просто записываем название
            results[name] = {"status": "ok", "message": f"Анализатор {name} выполнен (заглушка)"}

    # Сохраняем в кэш
    await cache.set(cache_key, results, ttl=1800)

    # Записываем использование (пока без пользователя)
    # await SubscriptionService.register_usage(db, user, str(payload.url), ", ".join(payload.analyzers))

    return AnalyzeResponse(results=results, cached=False)