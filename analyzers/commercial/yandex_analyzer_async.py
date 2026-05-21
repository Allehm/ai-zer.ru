#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import re
import time
import random
from collections import defaultdict
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class YandexAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор Яндекс-специфичных метрик (публичные данные)"""

    _cache = {}
    _last_request_time = defaultdict(float)

    USER_AGENTS = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    ]

    def __init__(
        self,
        yandex_token: str = None,
        client: httpx.AsyncClient = None,
        logger=None,
    ):
        super().__init__(client=client, logger=logger)
        self.yandex_token = yandex_token
        self.use_api = yandex_token is not None

    async def analyze(self, url: str) -> dict:
        """Основной метод анализа"""
        parsed = urlparse(url)
        domain = parsed.netloc
        clean_domain = domain.replace('www.', '')

        iks_task = self.get_iks(clean_domain)
        indexed_task = self.get_indexed_pages(clean_domain)
        turbo_task = self.check_turbo(url)
        maps_task = self.check_yandex_maps_passive(clean_domain)
        regional_task = self.check_regional(url)

        iks, indexed, turbo, maps, regional = await asyncio.gather(
            iks_task, indexed_task, turbo_task, maps_task, regional_task
        )

        results = {
            'iks': iks,
            'indexed_pages': indexed,
            'turbo': turbo,
            'yandex_maps': maps,
            'regional': regional,
            'score': 0
        }
        results['score'] = self.calculate_score(results)
        return results

    async def get_iks(self, domain: str) -> dict:
        now = time.time()

        if domain in self._cache:
            cached_time, cached_value = self._cache[domain]
            if now - cached_time < 3600:
                return cached_value

        if now - self._last_request_time[domain] < 3:
            if domain in self._cache:
                return self._cache[domain][1]
            return {'value': 0, 'level': 'unknown', 'source': None}
        self._last_request_time[domain] = now

        if self.use_api:
            iks = await self._get_iks_via_official_api(domain)
            if iks > 0:
                result = {
                    'value': iks,
                    'level': self.get_iks_level(iks),
                    'source': 'yandex_api',
                    'date': time.strftime('%Y-%m-%d %H:%M:%S')
                }
                self._cache[domain] = (now, result)
                return result

        result = {
            'value': 0,
            'level': 'unknown',
            'source': None,
            'date': time.strftime('%Y-%m-%d %H:%M:%S'),
            'note': 'Для получения точного ИКС требуется авторизация в Яндекс.Вебмастере.',
            'recommendation': 'Добавьте сайт в Яндекс.Вебмастер и получите OAuth-токен для доступа к API'
        }
        self._cache[domain] = (now, result)
        return result

    async def _get_iks_via_official_api(self, domain: str) -> int:
        if not self.yandex_token:
            return 0

        try:
            headers = {'Authorization': f'OAuth {self.yandex_token}'}
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=10.0) as c:
                    response = await c.get(
                        'https://api.webmaster.yandex.net/v4/user/1/hosts',
                        headers=headers
                    )
                    if response.status_code != 200:
                        return 0
                    hosts = response.json().get('hosts', [])
            else:
                response = await client.get(
                    'https://api.webmaster.yandex.net/v4/user/1/hosts',
                    headers=headers
                )
                if response.status_code != 200:
                    return 0
                hosts = response.json().get('hosts', [])

            host_id = None
            for host in hosts:
                host_domain = host.get('host_id', '')
                if domain in host_domain or domain.replace('xn--', '') in host_domain:
                    host_id = host.get('host_id')
                    break

            if not host_id:
                return 0

            url = f"https://api.webmaster.yandex.net/v4/user/1/hosts/{host_id}/summary"
            if client is None:
                async with httpx.AsyncClient(timeout=10.0) as c:
                    response = await c.get(url, headers=headers)
                    if response.status_code != 200:
                        return 0
                    data = response.json()
            else:
                response = await client.get(url, headers=headers)
                if response.status_code != 200:
                    return 0
                data = response.json()

            iks = data.get('sqi', data.get('iks', 0))
            return iks if iks > 0 else 0

        except Exception as e:
            self.logger.warning(f"Official API error for {domain}: {e}")
            return 0

    def get_iks_level(self, iks: int) -> str:
        if iks >= 1000:
            return 'excellent'
        elif iks >= 500:
            return 'good'
        elif iks >= 100:
            return 'normal'
        elif iks >= 10:
            return 'low'
        else:
            return 'very_low'

    async def get_indexed_pages(self, domain: str) -> dict:
        now = time.time()
        cache_key = f"indexed_{domain}"

        if cache_key in self._cache:
            cached_time, cached_value = self._cache[cache_key]
            if now - cached_time < 3600:
                return cached_value

        if now - self._last_request_time[domain] < 5:
            if cache_key in self._cache:
                return self._cache[cache_key][1]
            return {'value': 0, 'source': None, 'note': 'Информация временно недоступна'}
        self._last_request_time[domain] = now

        try:
            user_agent = random.choice(self.USER_AGENTS)
            url = f"https://yandex.ru/search/?text=site:{domain}&lr=213"

            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=10.0) as c:
                    response = await c.get(url, headers={'User-Agent': user_agent})
                    html = response.text
            else:
                response = await client.get(url, headers={'User-Agent': user_agent})
                html = response.text

            if response.status_code != 200:
                return {'value': 0, 'source': None, 'note': 'Ошибка запроса'}

            if 'captcha' in html.lower() or 'Вы не робот' in html:
                result = {'value': 0, 'source': None, 'note': 'Требуется авторизация'}
                self._cache[cache_key] = (now, result)
                return result

            patterns = [
                r'нашлось\s+([\d\s]+)\s+результатов',
                r'найдено\s+([\d\s]+)\s+страниц',
                r'результатов:\s+([\d\s]+)',
                r'(\d+)\s+результатов'
            ]

            for pattern in patterns:
                match = re.search(pattern, html)
                if match:
                    count_str = match.group(1).replace(' ', '').replace('&nbsp;', '')
                    if count_str.isdigit():
                        count = int(count_str)
                        result = {'value': count, 'source': 'yandex'}
                        self._cache[cache_key] = (now, result)
                        return result

            if domain in html:
                result = {'value': 1, 'source': 'yandex_estimate', 'note': 'Сайт найден в индексе'}
                self._cache[cache_key] = (now, result)
                return result

            result = {'value': 0, 'source': None, 'note': 'Сайт не найден в индексе Яндекса'}
            self._cache[cache_key] = (now, result)
            return result

        except Exception as e:
            return {'value': 0, 'error': str(e), 'note': 'Ошибка получения данных'}

    async def check_turbo(self, url: str) -> dict:
        try:
            parsed = urlparse(url)
            base = f"{parsed.scheme}://{parsed.netloc}"

            turbo_urls = [
                f"{base}/turbo/rss",
                f"{base}/rss",
                f"{base}/feed",
                f"{base}/turbo/feed",
                f"{base}/turbo.xml"
            ]

            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=5.0, verify=False) as c:
                    tasks = [self._check_turbo_url(c, t_url) for t_url in turbo_urls]
                    results = await asyncio.gather(*tasks, return_exceptions=True)
            else:
                tasks = [self._check_turbo_url(client, t_url) for t_url in turbo_urls]
                results = await asyncio.gather(*tasks, return_exceptions=True)

            for r in results:
                if isinstance(r, dict):
                    return r

            return {
                'enabled': False,
                'score': 0,
                'recommendation': 'Подключите Яндекс.Турбо для улучшения мобильного ранжирования'
            }

        except Exception as e:
            return {'enabled': False, 'error': str(e), 'score': 0}

    async def _check_turbo_url(self, client: httpx.AsyncClient, turbo_url: str) -> dict | None:
        try:
            response = await client.get(turbo_url)
            if response.status_code == 200:
                content = response.text
                if 'yandexTurbo' in content or 'turbo:content' in content:
                    return {
                        'enabled': True,
                        'url': turbo_url,
                        'format': 'RSS (Turbo)',
                        'score': 100
                    }
                elif '<rss' in content or '<feed' in content:
                    return {
                        'enabled': True,
                        'url': turbo_url,
                        'format': 'RSS (стандартный)',
                        'score': 70
                    }
        except Exception:
            pass
        return None

    async def check_yandex_maps_passive(self, domain: str) -> dict:
        try:
            search_url = f"https://yandex.ru/search/?text={domain}+организация"
            user_agent = random.choice(self.USER_AGENTS)

            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=10.0) as c:
                    response = await c.get(search_url, headers={'User-Agent': user_agent})
                    html = response.text
            else:
                response = await client.get(search_url, headers={'User-Agent': user_agent})
                html = response.text

            if response.status_code != 200:
                return {'found': False, 'score': 0}

            has_organization = False
            indicators = [
                'yandex.com/maps/org',
                'maps.yandex.ru/org',
                'Яндекс.Карты',
                'organization'
            ]

            for indicator in indicators:
                if indicator in html:
                    has_organization = True
                    break

            return {
                'found': has_organization,
                'score': 100 if has_organization else 0,
                'recommendation': None if has_organization else 'Добавьте организацию в Яндекс.Справочник (бесплатно)'
            }

        except Exception as e:
            return {'found': False, 'score': 0, 'error': str(e)}

    async def check_regional(self, url: str) -> dict:
        try:
            html = await self.fetch_page(url, timeout=5.0, max_retries=1)
            if html is None:
                return {'has_regional': False, 'score': 0}

            soup = BeautifulSoup(html, 'lxml')
            indicators = 0
            recommendations = []

            if soup.find('meta', attrs={'name': 'geo.region'}):
                indicators += 1
            else:
                recommendations.append('Добавьте мета-тег geo.region')

            if soup.find('meta', attrs={'name': 'geo.placename'}):
                indicators += 1
            else:
                recommendations.append('Добавьте мета-тег geo.placename')

            cities_in_url = ['msk', 'spb', 'novosibirsk', 'ekb', 'kazan', 'nnov', 'rostov']
            for city in cities_in_url:
                if f'/{city}/' in url:
                    indicators += 1
                    break

            title = soup.find('title')
            if title:
                cities = ['москва', 'спб', 'санкт-петербург', 'новосибирск', 'екатеринбург', 'казань']
                for city in cities:
                    if city in title.text.lower():
                        indicators += 1
                        break

            score = indicators * 25

            return {
                'has_regional': indicators >= 2,
                'score': min(score, 100),
                'recommendations': recommendations,
                'indicator_count': indicators
            }

        except Exception as e:
            return {'has_regional': False, 'score': 0, 'error': str(e)}

    def calculate_score(self, results: dict) -> int:
        score = 0

        iks = results.get('iks', {}).get('value', 0)
        if iks >= 1000:
            score += 35
        elif iks >= 500:
            score += 28
        elif iks >= 100:
            score += 20
        elif iks >= 10:
            score += 10

        indexed = results.get('indexed_pages', {}).get('value', 0)
        if indexed > 1000:
            score += 20
        elif indexed > 500:
            score += 15
        elif indexed > 100:
            score += 10
        elif indexed > 0:
            score += 5

        if results.get('turbo', {}).get('enabled', False):
            score += 15

        if results.get('yandex_maps', {}).get('found', False):
            score += 15

        regional = results.get('regional', {})
        score += regional.get('score', 0) * 0.15

        return min(int(score), 100)