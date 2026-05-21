#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Асинхронный Technical Metrics Analyzer
"""

import time
from urllib.parse import urlparse
import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class TechnicalMetricsAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор технических метрик"""

    def __init__(self, client: httpx.AsyncClient = None, logger=None):
        super().__init__(client=client, logger=logger)

    async def analyze(self, url: str) -> dict:
        """Анализ технических метрик сайта"""
        try:
            start_time = time.time()

            # 1. Загрузка страницы (нужен доступ к response.headers)
            # Используем общий клиент или временный, чтобы получить и заголовки, и текст
            client = self._client
            own_client = False
            if client is None:
                client = httpx.AsyncClient(verify=False, timeout=15)
                own_client = True

            try:
                load_start = time.time()
                response = await client.get(url)
                load_time = time.time() - load_start

                if response.status_code != 200:
                    if own_client:
                        await client.aclose()
                    return {
                        'success': False,
                        'error': f'HTTP {response.status_code}',
                        'load_time': round(load_time, 2)
                    }

                html = response.text
                soup = BeautifulSoup(html, 'html.parser')
                parsed = urlparse(url)

                metrics = {}
                issues = []
                recommendations = []

                # 2. Размер страницы
                page_size_kb = len(html) / 1024
                metrics['page_size_kb'] = round(page_size_kb, 2)

                if page_size_kb > 500:
                    issues.append(f'⚠️ Большой размер страницы: {round(page_size_kb, 2)} KB')
                    recommendations.append('Оптимизируйте размер страницы (минифицируйте CSS/JS)')
                elif page_size_kb > 1000:
                    issues.append(f'❌ Очень большой размер страницы: {round(page_size_kb, 2)} KB')
                    recommendations.append('Срочно уменьшите размер страницы')
                else:
                    issues.append(f'✅ Нормальный размер страницы: {round(page_size_kb, 2)} KB')

                # 3. Количество запросов (оцениваем по тегам)
                tags_to_check = {
                    'img': 'изображения',
                    'script': 'скрипты',
                    'link[rel="stylesheet"]': 'стили',
                    'iframe': 'фреймы'
                }

                total_requests = 0
                for selector, description in tags_to_check.items():
                    count = len(soup.select(selector))
                    total_requests += count
                    metrics[f'{description}_count'] = count

                    if count > 20 and selector == 'img':
                        issues.append(f'⚠️ Много изображений: {count}')
                        recommendations.append('Используйте lazy loading для изображений')
                    elif count > 10 and selector == 'script':
                        issues.append(f'⚠️ Много скриптов: {count}')
                        recommendations.append('Объедините JS файлы')

                metrics['total_requests'] = total_requests

                if total_requests > 50:
                    issues.append(f'⚠️ Много HTTP запросов: {total_requests}')
                    recommendations.append('Уменьшите количество запросов')

                # 4. Проверка сжатия (используем заголовки ответа)
                if 'Content-Encoding' in response.headers:
                    encoding = response.headers['Content-Encoding']
                    if 'gzip' in encoding or 'br' in encoding:
                        issues.append('✅ Сжатие включено')
                        metrics['compression'] = True
                    else:
                        issues.append('⚠️ Неоптимальное сжатие')
                        recommendations.append('Включите gzip/brotli сжатие')
                        metrics['compression'] = False
                else:
                    issues.append('❌ Сжатие отключено')
                    recommendations.append('Включите сжатие на сервере')
                    metrics['compression'] = False

                # 5. Кэширование
                cache_headers = ['Cache-Control', 'Expires']
                has_cache = False

                for header in cache_headers:
                    if header in response.headers:
                        has_cache = True
                        cache_value = response.headers[header]
                        issues.append(f'✅ Кэширование настроено ({header}: {cache_value})')
                        break

                if not has_cache:
                    issues.append('⚠️ Кэширование не настроено')
                    recommendations.append('Настройте заголовки кэширования')

                metrics['caching_enabled'] = has_cache

                # 6. Проверка редиректов
                if len(response.history) > 0:
                    redirect_count = len(response.history)
                    metrics['redirects'] = redirect_count

                    if redirect_count > 2:
                        issues.append(f'⚠️ Много редиректов: {redirect_count}')
                        recommendations.append('Уменьшите цепочку редиректов')
                    else:
                        issues.append(f'✅ Нормальное количество редиректов: {redirect_count}')
                else:
                    metrics['redirects'] = 0
                    issues.append('✅ Прямой доступ (без редиректов)')

                # 7. Время загрузки
                metrics['load_time_seconds'] = round(load_time, 2)

                if load_time > 3:
                    issues.append(f'❌ Медленная загрузка: {round(load_time, 2)} сек')
                    recommendations.append('Оптимизируйте скорость загрузки')
                elif load_time > 1.5:
                    issues.append(f'⚠️ Средняя скорость загрузки: {round(load_time, 2)} сек')
                    recommendations.append('Улучшите скорость загрузки')
                else:
                    issues.append(f'✅ Быстрая загрузка: {round(load_time, 2)} сек')

                # 8. Общая оценка
                total_issues = len([i for i in issues if '❌' in i or '⚠️' in i])

                if total_issues == 0:
                    score = 100
                    status = '✅ Отличные технические показатели'
                elif total_issues <= 2:
                    score = 80
                    status = '⚠️ Хорошие показатели, есть что улучшить'
                elif total_issues <= 5:
                    score = 60
                    status = '⚠️ Средние показатели'
                else:
                    score = 40
                    status = '❌ Плохие технические показатели'

                total_time = time.time() - start_time

                return {
                    'success': True,
                    'score': score,
                    'status': status,
                    'metrics': metrics,
                    'issues': issues,
                    'recommendations': recommendations,
                    'issues_count': total_issues,
                    'analysis_time': round(total_time, 2),
                    'url': url,
                    'domain': parsed.netloc
                }
            finally:
                if own_client:
                    await client.aclose()

        except Exception as e:
            return {
                'success': False,
                'error': str(e),
                'score': 0,
                'status': 'Ошибка анализа'
            }