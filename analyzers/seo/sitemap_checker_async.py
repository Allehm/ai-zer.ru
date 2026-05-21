#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import re
import xml.etree.ElementTree as ET
from typing import List, Set, Dict, Any
from urllib.parse import urljoin

from analyzers.base_analyzer import BaseAnalyzer


class SitemapCheckerAsync(BaseAnalyzer):
    """Асинхронная проверка robots.txt и sitemap.xml с рекурсивным обходом."""

    def __init__(
        self,
        timeout: float = 10.0,
        max_urls: int = 1000,
        max_sitemaps: int = 50,
        client=None,
        logger=None,
    ):
        super().__init__(client=client, logger=logger)
        self.timeout = timeout
        self.max_urls = max_urls
        self.max_sitemaps = max_sitemaps
        self.all_urls: List[str] = []
        self.parsed_sitemaps: Set[str] = set()

    async def analyze(self, url: str) -> Dict[str, Any]:
        """Совместимость с BaseAnalyzer: выполняет полную проверку sitemap."""
        return await self.check(url)

    async def check(self, url: str) -> Dict[str, Any]:
        """Главный метод: проверяет robots.txt и рекурсивно собирает URL из sitemap."""
        try:
            base_url = url.rstrip('/')

            # 1. Проверяем robots.txt
            robots = await self._check_robots(base_url)

            # 2. Собираем все возможные sitemap URL
            sitemap_urls_to_check = [
                urljoin(base_url, '/sitemap.xml'),
                urljoin(base_url, '/sitemap_index.xml'),
                urljoin(base_url, '/sitemap/index.xml'),
            ]
            if robots.get('sitemaps'):
                sitemap_urls_to_check.extend(robots['sitemaps'])

            # 3. Очищаем ранее собранные данные
            self.all_urls = []
            self.parsed_sitemaps = set()

            # 4. Рекурсивно парсим все sitemap (индексные и обычные)
            sitemap_found = False
            for sitemap_url in sitemap_urls_to_check:
                if await self._parse_sitemap(sitemap_url, depth=0):
                    sitemap_found = True

            # Убираем дубликаты
            self.all_urls = list(set(self.all_urls))

            total_url_count = len(self.all_urls)
            limit_reached = (
                total_url_count >= self.max_urls
                or len(self.parsed_sitemaps) >= self.max_sitemaps
            )

            sitemap_result = {
                'exists': sitemap_found or total_url_count > 0,
                'url_count': total_url_count,
                'urls': self.all_urls[:20],
                'issues': [],
                'limit_reached': limit_reached,
                'max_urls': self.max_urls,
                'max_sitemaps': self.max_sitemaps,
                'actual_urls': total_url_count,
                'actual_sitemaps': len(self.parsed_sitemaps),
            }

            score = 50
            if robots.get('exists'):
                score += 20
            if sitemap_result['exists']:
                score += 20
            if total_url_count > 0:
                score += 10

            return {
                'success': True,
                'async': True,
                'robots': robots,
                'sitemap': sitemap_result,
                'score': score,
            }

        except Exception as e:
            self.logger.error(f"Ошибка проверки sitemap: {e}")
            return {
                'success': False,
                'async': True,
                'error': str(e),
                'robots': {'exists': False, 'sitemaps': [], 'content': ''},
                'sitemap': {
                    'exists': False,
                    'url_count': 0,
                    'urls': [],
                    'issues': [str(e)],
                },
                'score': 0,
            }

    # ------------------------------------------------------------------
    # robots.txt
    # ------------------------------------------------------------------
    async def _check_robots(self, base_url: str) -> Dict[str, Any]:
        """Загружает и парсит robots.txt."""
        robots_url = urljoin(base_url, '/robots.txt')
        content = await self.fetch_page(robots_url, timeout=5.0, max_retries=1)

        if content is None:
            return {
                'exists': False,
                'content': '',
                'sitemaps': [],
                'disallowed': [],
                'content_length': 0,
            }

        sitemaps = []
        disallowed = []
        for line in content.splitlines():
            line_stripped = line.strip()
            if line_stripped.lower().startswith('sitemap:'):
                sitemap_url = line_stripped.split(':', 1)[1].strip()
                sitemaps.append(sitemap_url)
            elif line_stripped.lower().startswith('disallow:'):
                path = line_stripped.split(':', 1)[1].strip()
                if path:
                    disallowed.append(path)

        return {
            'exists': True,
            'content': content,
            'sitemaps': sitemaps,
            'disallowed': disallowed,
            'content_length': len(content),
        }

    # ------------------------------------------------------------------
    # Рекурсивный парсинг sitemap
    # ------------------------------------------------------------------
    async def _parse_sitemap(self, sitemap_url: str, depth: int = 0) -> bool:
        """
        Рекурсивно загружает sitemap. Поддерживает sitemapindex и urlset.
        Ограничения по глубине, количеству sitemap и URL.
        """
        MAX_DEPTH = 5

        if depth > MAX_DEPTH:
            self.logger.warning(f"Достигнут лимит глубины ({MAX_DEPTH}) для {sitemap_url}")
            return False

        if len(self.parsed_sitemaps) >= self.max_sitemaps:
            self.logger.warning(f"Достигнут лимит обработанных sitemap ({self.max_sitemaps})")
            return False

        if sitemap_url in self.parsed_sitemaps:
            return False

        self.parsed_sitemaps.add(sitemap_url)

        content = await self.fetch_page(sitemap_url, timeout=self.timeout, max_retries=1)
        if content is None:
            return False

        try:
            root = ET.fromstring(content)
            # Определяем namespace, если есть
            ns_match = re.match(r'\{([^}]+)\}', root.tag)
            ns = {'ns': ns_match.group(1)} if ns_match else {}

            # --- Sitemap Index ---
            if ns:
                sitemap_elements = root.findall('.//ns:sitemap/ns:loc', ns)
            else:
                sitemap_elements = root.findall('.//sitemap/loc')

            if sitemap_elements:
                tasks = []
                for elem in sitemap_elements:
                    loc = elem.text.strip() if elem.text else ''
                    if loc:
                        tasks.append(self._parse_sitemap(loc, depth + 1))
                if tasks:
                    await asyncio.gather(*tasks)
                return True

            # --- Обычный Sitemap (urlset) ---
            if ns:
                url_elements = root.findall('.//ns:url/ns:loc', ns)
            else:
                url_elements = root.findall('.//url/loc')

            for elem in url_elements:
                if len(self.all_urls) >= self.max_urls:
                    self.logger.warning(f"Достигнут лимит URL ({self.max_urls})")
                    break
                loc = elem.text.strip() if elem.text else ''
                if loc:
                    self.all_urls.append(loc)
            return len(url_elements) > 0

        except ET.ParseError:
            # Пробуем найти все URL в тексте как fallback
            urls = re.findall(r'https?://[^\s<>"\']+', content)
            for u in urls:
                if len(self.all_urls) >= self.max_urls:
                    break
                self.all_urls.append(u)
            return bool(urls)
        except Exception as e:
            self.logger.error(f"Ошибка парсинга {sitemap_url}: {e}")
            return False