#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Анализатор индексации страниц в Яндексе (публичный поиск)."""

import asyncio
import re
from urllib.parse import quote

import httpx
from analyzers.base_analyzer import BaseAnalyzer


class IndexingAnalyzerAsync(BaseAnalyzer):
    """Проверяет индексацию через Яндекс.Поиск без API."""

    def __init__(self, client: httpx.AsyncClient = None, logger=None):
        super().__init__(client=client, logger=logger)
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7'
        }

    async def analyze(self, url: str, urls_to_check: list[str] = None) -> dict:
        if urls_to_check and len(urls_to_check) > 0:
            return await self._check_bulk_indexing(urls_to_check)
        else:
            return await self._check_single_page(url)

    async def _check_single_page(self, url: str) -> dict:
        try:
            status = await self._check_page_status(url)
            return {
                'total': 1,
                'indexed': 1 if status['status'] == 'indexed' else 0,
                'not_indexed': 1 if status['status'] == 'not_indexed' else 0,
                'excluded': 1 if status['status'] == 'excluded' else 0,
                'blocked': 1 if status['status'] == 'blocked' else 0,
                'indexed_percent': 100 if status['status'] == 'indexed' else 0,
                'details': [status]
            }
        except Exception as e:
            return {
                'error': str(e),
                'total': 1,
                'indexed': 0,
                'not_indexed': 1,
                'excluded': 0,
                'blocked': 0,
                'indexed_percent': 0,
                'details': [{'url': url, 'status': 'error', 'description': str(e)}]
            }

    async def _check_bulk_indexing(self, urls: list[str]) -> dict:
        results = {
            'total': len(urls),
            'indexed': 0,
            'not_indexed': 0,
            'excluded': 0,
            'blocked': 0,
            'unknown': 0,
            'details': []
        }

        sem = asyncio.Semaphore(3)

        async def check_one(url):
            async with sem:
                return await self._check_page_status(url)

        tasks = [check_one(url) for url in urls]
        statuses = await asyncio.gather(*tasks)

        for status in statuses:
            if status['status'] == 'indexed':
                results['indexed'] += 1
            elif status['status'] == 'not_indexed':
                results['not_indexed'] += 1
            elif status['status'] == 'excluded':
                results['excluded'] += 1
            elif status['status'] == 'blocked':
                results['blocked'] += 1
            else:
                results['unknown'] += 1
            results['details'].append(status)

        results['indexed_percent'] = round(results['indexed'] / results['total'] * 100, 1) if results['total'] > 0 else 0
        results['recommendations'] = self._get_recommendations(results)

        return results

    async def _check_page_status(self, url: str) -> dict:
        try:
            encoded_url = quote(url, safe='')
            yandex_url = f"https://yandex.ru/search/?text=url%3A{encoded_url}&lr=213"

            if self._client:
                response = await self._client.get(yandex_url, headers=self.headers)
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.get(yandex_url, headers=self.headers)

            if response.status_code != 200:
                return {
                    'url': url,
                    'status': 'error',
                    'description': f'HTTP {response.status_code} при запросе'
                }

            html = response.text

            if 'captcha' in html.lower():
                return {
                    'url': url,
                    'status': 'error',
                    'description': '⚠️ Яндекс запросил капчу. Попробуйте позже'
                }

            if url in html:
                return {
                    'url': url,
                    'status': 'indexed',
                    'description': '✅ Страница в индексе Яндекса'
                }

            if 'Исключено из поиска' in html or 'excluded' in html.lower():
                return {
                    'url': url,
                    'status': 'excluded',
                    'description': '❌ Страница исключена из поиска',
                    'recommendation': 'Проверьте качество контента'
                }

            if 'заблокирована' in html or 'blocked' in html.lower():
                return {
                    'url': url,
                    'status': 'blocked',
                    'description': '🚫 Страница заблокирована',
                    'recommendation': 'Проверьте robots.txt'
                }

            return {
                'url': url,
                'status': 'not_indexed',
                'description': '❓ Страница не проиндексирована',
                'recommendation': 'Добавьте в sitemap.xml и проверьте robots.txt'
            }

        except Exception as e:
            return {
                'url': url,
                'status': 'error',
                'description': f'❌ Ошибка: {str(e)}'
            }

    def _get_recommendations(self, results: dict) -> list:
        recommendations = []

        if results['indexed_percent'] < 50:
            recommendations.append('⚠️ Низкий процент индексации. Проверьте robots.txt и sitemap.xml')

        if results['excluded'] > 0:
            recommendations.append(f'📋 {results["excluded"]} страниц исключены из поиска. Проверьте качество контента')

        if results['blocked'] > 0:
            recommendations.append(f'🚫 {results["blocked"]} страниц заблокированы. Проверьте robots.txt')

        if results['not_indexed'] > 0:
            recommendations.append(f'❓ {results["not_indexed"]} страниц не проиндексированы. Добавьте их в sitemap.xml')

        return recommendations[:5]