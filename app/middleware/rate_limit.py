"""
Рейт-лимитинг через Redis (sliding window).
"""
import time
import asyncio
from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from redis.asyncio import Redis
from config.settings import settings

class RedisRateLimiter:
    """Скользящее окно с использованием Redis."""
    def __init__(self, redis: Redis):
        self.redis = redis

    async def is_allowed(self, key: str, limit: int, window: int) -> bool:
        """
        Проверяет, не превышен ли лимит запросов.
        :param key: уникальный ключ (например, user_id или IP)
        :param limit: макс. кол-во запросов
        :param window: окно в секундах
        """
        now = time.time()
        window_start = now - window

        # Удаляем старые записи и добавляем текущий запрос
        async with self.redis.pipeline() as pipe:
            pipe.zremrangebyscore(key, 0, window_start)
            pipe.zadd(key, {str(now): now})
            pipe.expire(key, window + 1)
            _, _, _ = await pipe.execute()

        count = await self.redis.zcount(key, window_start, now)
        return count <= limit

class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, redis: Redis):
        super().__init__(app)
        self.limiter = RedisRateLimiter(redis)
        # Настройки лимитов: для гостей строже, для пользователей мягче
        self.guest_limit = 10   # 10 запросов в минуту
        self.user_limit = 60    # 60 запросов в минуту
        self.window = 60        # окно 60 секунд

    async def dispatch(self, request: Request, call_next):
        # Определяем ключ: если есть пользователь – его ID, иначе IP
        # В реальности пользователь ещё не аутентифицирован на этом этапе,
        # поэтому проще всего использовать IP + endpoint.
        client_ip = request.client.host
        path = request.url.path
        key = f"rate_limit:{client_ip}:{path}"

        # Гостевой лимит для всех по умолчанию
        limit = self.guest_limit
        # TODO: после реализации auth можно брать user_id из токена и применять self.user_limit

        if not await self.limiter.is_allowed(key, limit, self.window):
            raise HTTPException(status_code=429, detail="Слишком много запросов. Попробуйте позже.")

        return await call_next(request)