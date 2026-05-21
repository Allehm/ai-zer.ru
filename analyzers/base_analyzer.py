#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Базовый класс для всех асинхронных анализаторов."""

from abc import ABC, abstractmethod
import logging
from typing import Optional

import httpx


class BaseAnalyzer(ABC):
    """Абстрактный анализатор с общими утилитами."""

    def __init__(
        self,
        client: Optional[httpx.AsyncClient] = None,
        logger: Optional[logging.Logger] = None,
    ):
        self._client = client
        self.logger = logger or logging.getLogger(self.__class__.__name__)

    @abstractmethod
    async def analyze(self, url: str) -> dict:
        """Асинхронный анализ URL, возвращает словарь с результатами."""
        ...

    async def fetch_page(
        self,
        url: str,
        client: Optional[httpx.AsyncClient] = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        headers: Optional[dict] = None,
    ) -> Optional[str]:
        """
        Загружает HTML-страницу с повторными попытками.
        Использует переданный клиент или self._client.
        При отсутствии клиента создаёт временный, который будет закрыт после вызова.
        """
        client = client or self._client
        own_client = False
        if client is None:
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout),
                verify=False,
                follow_redirects=True,
                headers=headers or {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    )
                },
            )
            own_client = True

        try:
            last_exc = None
            for attempt in range(1, max_retries + 1):
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    return resp.text
                except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError) as e:
                    last_exc = e
                    if attempt < max_retries:
                        await httpx.sleep(1)
                    continue
            self.logger.warning(f"Не удалось загрузить {url} после {max_retries} попыток: {last_exc}")
            return None
        finally:
            if own_client:
                await client.aclose()