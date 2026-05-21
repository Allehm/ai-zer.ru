#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import json
from datetime import datetime
from urllib.parse import urlparse

import httpx
from analyzers.base_analyzer import BaseAnalyzer


class CruxAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор Core Web Vitals через Chrome UX Report API"""

    API_URL = "https://chromeuxreport.googleapis.com/v1/records:queryRecord"

    def __init__(
        self,
        api_key: str = "",
        client: httpx.AsyncClient = None,
        logger=None,
    ):
        super().__init__(client=client, logger=logger)
        self.api_key = api_key

    async def analyze(self, url: str) -> dict:
        try:
            parsed = urlparse(url)
            clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
            if not clean_url.endswith('/'):
                clean_url = clean_url + '/'

            mobile_task = self._query_crux(clean_url, "PHONE")
            desktop_task = self._query_crux(clean_url, "DESKTOP")
            mobile, desktop = await asyncio.gather(mobile_task, desktop_task)

            result = {
                'url': clean_url,
                'mobile': mobile,
                'desktop': desktop,
                'timestamp': datetime.now().isoformat()
            }
            result['score'] = self._calculate_overall_score(result)
            result['interpretation'] = self._interpret_score(result['score'])
            return result

        except Exception as e:
            return {
                'url': url,
                'error': str(e),
                'mobile': {'success': False, 'error': str(e)},
                'desktop': {'success': False, 'error': str(e)},
                'score': 0,
                'interpretation': 'Ошибка получения данных'
            }

    async def _query_crux(self, url: str, form_factor: str) -> dict:
        client = self._client
        own_client = False
        if client is None:
            client = httpx.AsyncClient(timeout=30.0)
            own_client = True

        try:
            headers = {'Content-Type': 'application/json'}
            payload = {
                'url': url,
                'formFactor': form_factor,
                'metrics': [
                    'largest_contentful_paint',
                    'interaction_to_next_paint',
                    'cumulative_layout_shift',
                    'first_contentful_paint'
                ]
            }
            params = {'key': self.api_key}
            response = await client.post(self.API_URL, params=params, headers=headers, json=payload)

            if response.status_code == 200:
                data = response.json()
                return self._parse_crux_response(data)
            elif response.status_code == 403:
                return {'success': False, 'error': 'API ключ недействителен'}
            elif response.status_code == 404:
                return {'success': False, 'error': 'Недостаточно данных для этого URL'}
            else:
                return {'success': False, 'error': f'HTTP {response.status_code}'}
        except Exception as e:
            return {'success': False, 'error': str(e)}
        finally:
            if own_client:
                await client.aclose()

    def _parse_crux_response(self, data: dict) -> dict:
        if 'error' in data:
            return {'success': False, 'error': data.get('error', {}).get('message', 'Unknown error')}

        record = data.get('record', {})
        metrics = record.get('metrics', {})

        lcp = metrics.get('largest_contentful_paint', {})
        lcp_value = lcp.get('percentiles', {}).get('p75', None)

        inp = metrics.get('interaction_to_next_paint', {})
        inp_value = inp.get('percentiles', {}).get('p75', None)

        cls = metrics.get('cumulative_layout_shift', {})
        cls_value = cls.get('percentiles', {}).get('p75', None)

        fcp = metrics.get('first_contentful_paint', {})
        fcp_value = fcp.get('percentiles', {}).get('p75', None)

        if lcp_value:
            lcp_sec = lcp_value / 1000
            lcp_rating = self._rate_lcp(lcp_sec)
        else:
            lcp_sec = None
            lcp_rating = 'no_data'

        if inp_value:
            inp_rating = self._rate_inp(inp_value)
        else:
            inp_rating = 'no_data'

        if cls_value:
            cls_rating = self._rate_cls(cls_value)
        else:
            cls_value = None
            cls_rating = 'no_data'

        if fcp_value:
            fcp_sec = fcp_value / 1000
        else:
            fcp_sec = None

        has_data = lcp_sec is not None or inp_value is not None or cls_value is not None

        return {
            'success': has_data,
            'metrics': {
                'lcp': {'value': round(lcp_sec, 2) if lcp_sec else None, 'rating': lcp_rating},
                'inp': {'value': round(inp_value) if inp_value else None, 'rating': inp_rating},
                'cls': {'value': round(cls_value, 3) if cls_value else None, 'rating': cls_rating},
                'fcp': {'value': round(fcp_sec, 2) if fcp_sec else None}
            }
        }

    def _rate_lcp(self, seconds: float) -> str:
        if seconds < 2.5:
            return 'good'
        elif seconds < 4.0:
            return 'needs_improvement'
        else:
            return 'poor'

    def _rate_inp(self, ms: float) -> str:
        if ms < 200:
            return 'good'
        elif ms < 500:
            return 'needs_improvement'
        else:
            return 'poor'

    def _rate_cls(self, score: float) -> str:
        if score < 0.1:
            return 'good'
        elif score < 0.25:
            return 'needs_improvement'
        else:
            return 'poor'

    def _calculate_overall_score(self, results: dict) -> int:
        scores = []
        for device in ['mobile', 'desktop']:
            metrics = results.get(device, {}).get('metrics', {})
            if not results.get(device, {}).get('success', False):
                continue

            lcp = metrics.get('lcp', {}).get('rating')
            if lcp == 'good':
                scores.append(40)
            elif lcp == 'needs_improvement':
                scores.append(20)

            inp = metrics.get('inp', {}).get('rating')
            if inp == 'good':
                scores.append(35)
            elif inp == 'needs_improvement':
                scores.append(17)

            cls = metrics.get('cls', {}).get('rating')
            if cls == 'good':
                scores.append(25)
            elif cls == 'needs_improvement':
                scores.append(12)

        if not scores:
            return 0
        return round(sum(scores) / (len(scores) / 3))

    def _interpret_score(self, score: int) -> str:
        if score >= 90:
            return '🌟 Отлично! Core Web Vitals в порядке'
        elif score >= 70:
            return '🟢 Хорошо. Небольшие проблемы'
        elif score >= 50:
            return '🟡 Средний уровень. Требуется оптимизация'
        elif score >= 30:
            return '🔴 Низкий уровень. Сайт медленный'
        else:
            return '❌ Критически низкий уровень'