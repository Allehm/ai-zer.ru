#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import re
import json
from urllib.parse import urlparse
import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class GeoAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор готовности к AI-поиску (Generative Engine Optimization)"""

    def __init__(self, client=None, logger=None):
        super().__init__(client=client, logger=logger)

    async def analyze(self, url: str, robots_content: str = None, soup: BeautifulSoup = None) -> dict:
        try:
            if soup is None:
                html = await self.fetch_page(url, timeout=10.0, max_retries=2)
                if html is None:
                    return {
                        'error': 'Не удалось загрузить страницу',
                        'score': 0,
                        'score_interpretation': 'Ошибка загрузки',
                        'structure': {'score': 0, 'issues': [], 'metrics': {}},
                        'ai_bots': {'allowed': [], 'blocked': [], 'score': 0, 'total': 5, 'allowed_count': 0},
                        'hsts': {'enabled': False, 'score': 0},
                        'http_version': {'version': 'unknown', 'is_modern': False, 'score': 0},
                        'compression': {'enabled': False, 'type': None, 'score': 0},
                        'schema': {'has_org': False, 'has_sameAs': False, 'score': 0}
                    }
                soup = BeautifulSoup(html, 'lxml')

            # Параллельный запуск проверок
            structure = self.check_content_structure(soup)
            ai_bots = self.check_ai_bots(robots_content)
            hsts_task = self._check_hsts(url)
            http_task = self._check_http_version(url)
            compression_task = self._check_compression(url)
            schema_task = self._check_schema(soup, url)

            hsts, http_version, compression, schema = await asyncio.gather(
                hsts_task, http_task, compression_task, schema_task
            )

            results = {
                'structure': structure,
                'ai_bots': ai_bots,
                'hsts': hsts,
                'http_version': http_version,
                'compression': compression,
                'schema': schema,
                'score': 0
            }
            results['score'] = self.calculate_score(results)
            results['score_interpretation'] = self.interpret_score(results['score'])
            return results

        except Exception as e:
            self.logger.error(f"GeoAnalyzer error: {e}")
            return {
                'error': str(e),
                'score': 0,
                'score_interpretation': 'Ошибка анализа',
                'structure': {'score': 0, 'issues': [], 'metrics': {}},
                'ai_bots': {'allowed': [], 'blocked': [], 'score': 0, 'total': 5, 'allowed_count': 0},
                'hsts': {'enabled': False, 'score': 0},
                'http_version': {'version': 'unknown', 'is_modern': False, 'score': 0},
                'compression': {'enabled': False, 'type': None, 'score': 0},
                'schema': {'has_org': False, 'has_sameAs': False, 'score': 0}
            }

    def check_content_structure(self, soup: BeautifulSoup) -> dict:
        issues = []
        score = 0

        first_paragraph = soup.find('p')
        if first_paragraph and len(first_paragraph.text) > 50:
            score += 15
        else:
            issues.append('❌ Нет развернутого первого абзаца')

        h2_count = len(soup.find_all('h2'))
        h3_count = len(soup.find_all('h3'))
        if h2_count >= 3:
            score += 15
        elif h2_count >= 1:
            score += 8
            issues.append(f'⚠️ Только {h2_count} H2 заголовков')
        else:
            issues.append('❌ Нет H2 заголовков')

        if h3_count >= 3:
            score += 10
        elif h3_count >= 1:
            score += 5
            issues.append(f'⚠️ Только {h3_count} H3 заголовков')

        lists = soup.find_all(['ul', 'ol'])
        if len(lists) >= 2:
            score += 10
        elif len(lists) >= 1:
            score += 5

        text = soup.get_text().lower()
        words = len(re.findall(r'\b\w+\b', text))
        if words > 1000:
            score += 20
        elif words > 600:
            score += 15
        elif words > 300:
            score += 8
        else:
            issues.append(f'❌ Мало текста ({words} слов)')

        return {
            'score': min(score, 100),
            'issues': issues,
            'metrics': {
                'h2_count': h2_count,
                'h3_count': h3_count,
                'lists_count': len(lists),
                'word_count': words
            }
        }

    def check_ai_bots(self, robots_content: str | None) -> dict:
        allowed_bots = []
        blocked_bots = []

        if not robots_content:
            return {
                'allowed': [],
                'blocked': [],
                'score': 0,
                'total': 5,
                'allowed_count': 0,
                'warning': 'Не удалось проверить robots.txt'
            }

        ai_bots = {
            'GPTBot': 'ChatGPT',
            'ClaudeBot': 'Claude AI',
            'PerplexityBot': 'Perplexity AI',
            'Google-Extended': 'Google AI Overviews',
            'YandexAdditional': 'Яндекс.Нейро'
        }

        lines = robots_content.lower().split('\n')
        for bot, name in ai_bots.items():
            bot_lower = bot.lower()
            is_blocked = False
            for i, line in enumerate(lines):
                if f'user-agent: {bot_lower}' in line:
                    for j in range(i+1, min(i+5, len(lines))):
                        if 'disallow: /' in lines[j]:
                            is_blocked = True
                            break
                    break

            if is_blocked:
                blocked_bots.append({'bot': bot, 'name': name})
            else:
                allowed_bots.append({'bot': bot, 'name': name})

        total = len(ai_bots)
        allowed_count = len(allowed_bots)
        score = round((allowed_count / total) * 100)

        return {
            'allowed': allowed_bots,
            'blocked': blocked_bots,
            'score': score,
            'total': total,
            'allowed_count': allowed_count
        }

    async def _check_hsts(self, url: str) -> dict:
        try:
            parsed = urlparse(url)
            domain = parsed.netloc
            https_url = f"https://{domain}"

            # Используем общий клиент или временный
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as c:
                    response = await c.get(https_url)
                    headers = response.headers
            else:
                response = await client.get(https_url)
                headers = response.headers

            hsts = headers.get('Strict-Transport-Security')
            if hsts:
                match = re.search(r'max-age=(\d+)', hsts)
                max_age = int(match.group(1)) if match else 0
                days = max_age // 86400
                score = 100 if days >= 365 else 70 if days >= 180 else 40
                return {
                    'enabled': True,
                    'header': hsts,
                    'max_age_days': days,
                    'score': score
                }
            return {
                'enabled': False,
                'score': 0,
                'recommendation': 'Добавьте HSTS'
            }
        except Exception as e:
            return {
                'enabled': False,
                'error': str(e),
                'score': 0
            }

    async def _check_http_version(self, url: str) -> dict:
        try:
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=5.0, verify=False) as c:
                    response = await c.get(url)
                    http_ver = response.http_version
                    alt_svc = response.headers.get('alt-svc', '')
                    server = response.headers.get('server', '')
            else:
                response = await client.get(url)
                http_ver = response.http_version
                alt_svc = response.headers.get('alt-svc', '')
                server = response.headers.get('server', '')

            if 'h2' in alt_svc or 'h2' in server.lower():
                return {
                    'version': 'HTTP/2',
                    'is_modern': True,
                    'score': 100,
                    'recommendation': None
                }

            is_modern = http_ver in ('HTTP/2', 'HTTP/3', 'h2', 'h3')
            return {
                'version': http_ver,
                'is_modern': is_modern,
                'score': 100 if is_modern else 0,
                'recommendation': None if is_modern else 'Перейдите на HTTP/2'
            }
        except Exception as e:
            return {
                'version': 'unknown',
                'is_modern': False,
                'error': str(e),
                'score': 0
            }

    async def _check_compression(self, url: str) -> dict:
        try:
            headers = {'Accept-Encoding': 'gzip, deflate, br'}
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=5.0) as c:
                    response = await c.get(url, headers=headers)
                    content_encoding = response.headers.get('Content-Encoding', '')
            else:
                response = await client.get(url, headers=headers)
                content_encoding = response.headers.get('Content-Encoding', '')

            if 'br' in content_encoding:
                return {'enabled': True, 'type': 'Brotli', 'score': 100}
            elif 'gzip' in content_encoding:
                return {'enabled': True, 'type': 'Gzip', 'score': 70}
            else:
                return {'enabled': False, 'type': None, 'score': 0,
                        'recommendation': 'Включите сжатие'}
        except Exception as e:
            return {'enabled': False, 'error': str(e), 'score': 0}

    async def _check_schema(self, soup: BeautifulSoup, url: str) -> dict:
        results = {
            'has_org': False,
            'org_name': None,
            'has_sameAs': False,
            'sameAs_links': [],
            'has_author': False,
            'has_faq': False,
            'score': 0
        }
        json_ld_scripts = soup.find_all('script', type='application/ld+json')
        for script in json_ld_scripts:
            if script.string:
                try:
                    data = json.loads(script.string)
                    if isinstance(data, list):
                        for item in data:
                            self._parse_schema_item(item, results)
                    elif isinstance(data, dict):
                        self._parse_schema_item(data, results)
                except Exception:
                    pass

        score = 0
        if results['has_org']:
            score += 30
        if results['has_sameAs']:
            score += 30
        if results['has_author']:
            score += 20
        if results['has_faq']:
            score += 20
        results['score'] = min(score, 100)
        return results

    def _parse_schema_item(self, data: dict, results: dict):
        item_type = data.get('@type', '')
        if item_type in ['Organization', 'LocalBusiness']:
            results['has_org'] = True
            results['org_name'] = data.get('name')
            if data.get('sameAs'):
                results['has_sameAs'] = True
                results['sameAs_links'] = data.get('sameAs', [])
        if item_type in ['Person', 'Author']:
            results['has_author'] = True
        if item_type in ['FAQPage', 'Question']:
            results['has_faq'] = True
        for key, value in data.items():
            if isinstance(value, dict):
                self._parse_schema_item(value, results)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        self._parse_schema_item(item, results)

    def interpret_score(self, score: int) -> str:
        if score >= 90:
            return '🌟 Отлично! Сайт полностью готов к AI-поиску'
        elif score >= 70:
            return '🟢 Хорошо! Небольшие доработки'
        elif score >= 50:
            return '🟡 Средний уровень. Требуется улучшение'
        elif score >= 30:
            return '🔴 Низкий уровень'
        else:
            return '❌ Критически низкий уровень'

    def calculate_score(self, results: dict) -> int:
        weights = {
            'structure': 0.30,
            'ai_bots': 0.20,
            'hsts': 0.15,
            'http_version': 0.15,
            'compression': 0.10,
            'schema': 0.10
        }
        score = 0
        for key, weight in weights.items():
            if key in results and isinstance(results[key], dict):
                score += results[key].get('score', 0) * weight
        return round(min(score, 100))