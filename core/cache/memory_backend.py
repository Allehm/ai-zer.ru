import asyncio
import time
from typing import Any, Dict
from .base import AbstractCacheBackend


class MemoryCache(AbstractCacheBackend):
    def __init__(self, default_ttl: int = 1800):
        self._store: Dict[str, Any] = {}
        self._expires: Dict[str, float] = {}
        self.default_ttl = default_ttl

    async def get(self, key: str):
        if key in self._expires and time.time() > self._expires[key]:
            await self.delete(key)
            return None
        return self._store.get(key)

    async def set(self, key: str, value, ttl: int = None):
        self._store[key] = value
        self._expires[key] = time.time() + (ttl or self.default_ttl)

    async def delete(self, key: str):
        self._store.pop(key, None)
        self._expires.pop(key, None)

    async def exists(self, key: str) -> bool:
        return await self.get(key) is not None