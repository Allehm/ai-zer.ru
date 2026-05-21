from typing import Optional
from redis.asyncio import Redis
from .base import AbstractCacheBackend


class RedisCache(AbstractCacheBackend):
    def __init__(self, redis: Redis, default_ttl: int = 1800):
        self.redis = redis
        self.default_ttl = default_ttl

    async def get(self, key: str):
        return await self.redis.get(key)

    async def set(self, key: str, value, ttl: Optional[int] = None):
        await self.redis.set(key, value, ex=ttl or self.default_ttl)

    async def delete(self, key: str):
        await self.redis.delete(key)

    async def exists(self, key: str) -> bool:
        return await self.redis.exists(key) > 0