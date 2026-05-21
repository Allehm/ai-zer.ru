from abc import ABC, abstractmethod


class AbstractCacheBackend(ABC):
    @abstractmethod
    async def get(self, key: str):
        ...

    @abstractmethod
    async def set(self, key: str, value, ttl: int = None):
        ...

    @abstractmethod
    async def delete(self, key: str):
        ...

    @abstractmethod
    async def exists(self, key: str) -> bool:
        ...