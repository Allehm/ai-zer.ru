#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Анализатор заголовков title и h1."""

from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class TitleAnalyzerAsync(BaseAnalyzer):
    async def analyze(self, url: str) -> dict:
        try:
            html = await self.fetch_page(url, timeout=10.0, max_retries=2)
            if html is None:
                return {"success": False, "error": "Не удалось загрузить страницу"}

            soup = BeautifulSoup(html, "lxml")
            title_tag = soup.find("title")
            title_text = title_tag.text.strip() if title_tag else None
            h1_tag = soup.find("h1")
            h1_text = h1_tag.text.strip() if h1_tag else None

            return {
                "success": True,
                "title": title_text,
                "h1": h1_text,
            }
        except Exception as e:
            self.logger.error(f"Ошибка анализа title/h1: {e}")
            return {"success": False, "error": str(e)}