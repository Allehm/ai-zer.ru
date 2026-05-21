#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import json
from urllib.parse import urljoin
from collections import Counter

from bs4 import BeautifulSoup, Comment
from analyzers.base_analyzer import BaseAnalyzer


class SocialAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор Open Graph, микроразметки, iframe и тошноты текста"""

    def __init__(self, client=None, logger=None):
        super().__init__(client=client, logger=logger)

    async def analyze(self, url: str) -> dict:
        try:
            html = await self.fetch_page(url, timeout=10.0, max_retries=2)
            if html is None:
                return {
                    'error': 'Не удалось загрузить страницу',
                    'open_graph': {'has_og': False, 'tags': {}, 'missing': []},
                    'schema': {'has_schema': False, 'types': []},
                    'social_links': [],
                    'iframe': {'count': 0, 'list': []},
                    'nausea': {'classic': 0, 'academic': 0, 'top_words': [], 'warning': 'Ошибка загрузки страницы'},
                    'score': 0
                }

            soup = BeautifulSoup(html, 'lxml')

            for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
                comment.extract()
            for script in soup(["script", "style"]):
                script.decompose()

            # Параллельные проверки
            og = self.check_open_graph(soup)
            schema = self.check_schema(soup)
            social_links = self.find_social_links(soup, url)
            iframe = self.check_iframes(soup)
            nausea = self.check_text_nausea(soup, url)
            favicon = self.check_favicon(soup, url)

            results = {
                'open_graph': og,
                'schema': schema,
                'social_links': social_links,
                'iframe': iframe,
                'nausea': nausea,
                'favicon': favicon
            }
            results['score'] = self.calculate_score(results)
            return results

        except Exception as e:
            return {
                'error': str(e),
                'open_graph': {'has_og': False, 'tags': {}, 'missing': []},
                'schema': {'has_schema': False, 'types': []},
                'social_links': [],
                'iframe': {'count': 0, 'list': []},
                'nausea': {'classic': 0, 'academic': 0, 'top_words': [], 'warning': f'Ошибка: {e}'},
                'score': 0
            }

    def check_open_graph(self, soup: BeautifulSoup) -> dict:
        og_tags = {}
        og_properties = ['og:title', 'og:description', 'og:image', 'og:url', 'og:site_name', 'og:type', 'og:locale']

        for prop in og_properties:
            meta = soup.find('meta', property=prop) or soup.find('meta', attrs={'name': prop})
            if meta and meta.get('content'):
                og_tags[prop] = meta['content']

        required_tags = ['og:title', 'og:description', 'og:image']
        missing = [tag for tag in required_tags if tag not in og_tags]

        return {
            'has_og': len(og_tags) > 0,
            'tags': og_tags,
            'missing': missing,
            'count': len(og_tags),
            'has_all_required': len(missing) == 0
        }

    def check_schema(self, soup: BeautifulSoup) -> dict:
        schema_types = []

        json_ld_scripts = soup.find_all('script', type='application/ld+json')
        for script in json_ld_scripts:
            if script.string:
                try:
                    data = json.loads(script.string)
                    if isinstance(data, list):
                        for item in data:
                            if item.get('@type'):
                                schema_types.append(item['@type'])
                    elif isinstance(data, dict):
                        if data.get('@type'):
                            schema_types.append(data['@type'])
                except Exception:
                    pass

        microdata_items = soup.find_all(attrs={'itemscope': True})
        for item in microdata_items:
            if item.get('itemtype'):
                itemtype = item['itemtype'].split('/')[-1]
                schema_types.append(itemtype)

        important_types = ['Organization', 'WebPage', 'Product', 'Article', 'BreadcrumbList', 'FAQPage']
        found_important = [t for t in important_types if t in schema_types]

        return {
            'has_schema': len(schema_types) > 0,
            'types': list(set(schema_types))[:10],
            'count': len(schema_types),
            'json_ld_count': len(json_ld_scripts),
            'microdata_count': len(microdata_items),
            'important_types_found': found_important,
            'important_types_count': len(found_important)
        }

    def check_text_nausea(self, soup: BeautifulSoup, url: str) -> dict:
        text = soup.get_text()
        words = re.findall(r'\b[а-яА-Яa-zA-Z]{4,}\b', text.lower())

        if len(words) < 100:
            return {
                'classic_nausea': 0,
                'academic_nausea': 0,
                'top_words': [],
                'total_words': len(words),
                'unique_words': 0,
                'level': 'low',
                'warning': f'Недостаточно текста ({len(words)} слов)',
                'url': url
            }

        word_counts = Counter(words)
        total_words = len(words)
        unique_words = len(word_counts)
        most_common_word, most_common_count = word_counts.most_common(1)[0]
        classic_nausea = round((most_common_count / total_words) * 100, 2)
        academic_nausea = round(total_words / unique_words, 2)

        level = 'normal'
        if classic_nausea > 8:
            level = 'high'
        elif classic_nausea > 5:
            level = 'medium'

        return {
            'classic_nausea': classic_nausea,
            'academic_nausea': academic_nausea,
            'top_words': word_counts.most_common(10),
            'total_words': total_words,
            'unique_words': unique_words,
            'level': level,
            'most_common_word': most_common_word,
            'most_common_count': most_common_count,
            'url': url
        }

    def find_social_links(self, soup: BeautifulSoup, base_url: str) -> list:
        social_patterns = {
            'vk.com': 'ВКонтакте',
            'vkontakte': 'ВКонтакте',
            't.me': 'Telegram',
            'telegram.org': 'Telegram',
            'whatsapp.com': 'WhatsApp',
            'wa.me': 'WhatsApp',
            'youtube.com': 'YouTube',
            'youtu.be': 'YouTube',
            'ok.ru': 'Одноклассники',
            'odnoklassniki': 'Одноклассники',
            'zen.yandex.ru': 'Яндекс.Дзен',
            'dzen.ru': 'Яндекс.Дзен'
        }

        found = []
        for link in soup.find_all('a', href=True):
            href = link['href'].lower()
            for pattern, name in social_patterns.items():
                if pattern in href:
                    is_duplicate = False
                    for item in found:
                        if item['network'] == name and item['url'] == link['href']:
                            is_duplicate = True
                            break
                    if not is_duplicate:
                        found.append({
                            'network': name,
                            'url': link['href'],
                            'text': link.text.strip() or name
                        })
                    break

        return found[:10]

    def check_iframes(self, soup: BeautifulSoup) -> dict:
        iframes = soup.find_all('iframe')
        iframe_list = []

        for iframe in iframes[:15]:
            src = iframe.get('src', 'Не указан')
            loading = iframe.get('loading', 'Не указано')

            iframe_type = 'Другое'
            src_lower = src.lower()
            if 'youtube' in src_lower or 'youtu.be' in src_lower:
                iframe_type = 'YouTube'
            elif 'vimeo' in src_lower:
                iframe_type = 'Vimeo'
            elif 'google.com/maps' in src_lower:
                iframe_type = 'Google Maps'
            elif 'yandex' in src_lower and 'maps' in src_lower:
                iframe_type = 'Yandex Maps'
            elif 'vk.com' in src_lower:
                iframe_type = 'ВКонтакте'

            iframe_list.append({
                'src': src[:100] + '...' if len(src) > 100 else src,
                'type': iframe_type,
                'loading': loading,
                'has_lazy_load': loading == 'lazy'
            })

        return {
            'count': len(iframes),
            'list': iframe_list,
            'has_iframes': len(iframes) > 0
        }

    def check_favicon(self, soup: BeautifulSoup, base_url: str) -> dict:
        icon = soup.find('link', rel=lambda x: x and 'icon' in x.lower())
        if icon and icon.get('href'):
            href = icon['href']
            if href.startswith('http'):
                favicon_url = href
            else:
                favicon_url = urljoin(base_url, href)
            return {'found': True, 'url': favicon_url, 'method': 'link rel="icon"'}
        return {'found': False, 'method': 'не найден в HTML'}

    def calculate_score(self, results: dict) -> int:
        score = 0

        og = results.get('open_graph', {})
        if og.get('has_all_required'):
            score += 25
        elif og.get('has_og'):
            score += 15
        score += min(og.get('count', 0) * 1, 10)

        schema = results.get('schema', {})
        if schema.get('has_schema'):
            score += 15
            important_count = schema.get('important_types_count', 0)
            score += min(important_count * 5, 20)

        iframe = results.get('iframe', {})
        if iframe.get('has_iframes'):
            lazy_count = sum(1 for i in iframe.get('list', []) if i.get('has_lazy_load'))
            if lazy_count == iframe.get('count', 0) and iframe.get('count', 0) > 0:
                score += 5
            elif iframe.get('count', 0) > 0:
                score += 2
        else:
            score += 5

        social_links = results.get('social_links', [])
        if social_links:
            score += min(len(social_links) * 2, 10)

        nausea = results.get('nausea', {})
        if nausea.get('total_words', 0) > 100:
            if nausea.get('level') == 'normal':
                score += 10
            elif nausea.get('level') == 'medium':
                score += 5

        if results.get('favicon', {}).get('found'):
            score += 10

        return min(score, 100)