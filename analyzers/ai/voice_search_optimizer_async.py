#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Асинхронный Voice Search Optimizer
"""

import re
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class VoiceSearchOptimizerAsync(BaseAnalyzer):
    """Асинхронный оптимизатор для голосового поиска"""
    
    def __init__(self, client=None, logger=None):
        super().__init__(client=client, logger=logger)

    async def analyze(self, url: str) -> dict:
        """Анализ оптимизации для голосового поиска"""
        try:
            html = await self.fetch_page(url, timeout=15, max_retries=2)
            
            if html is None:
                return {
                    'success': False,
                    'error': 'Не удалось загрузить страницу',
                    'voice_search_score': 0
                }
            soup = BeautifulSoup(html, 'html.parser')
            
            for script in soup(["script", "style"]):
                script.decompose()
            
            text = soup.get_text()
            words = text.split()
            
            score = 100
            issues = []
            recommendations = []
            features_found = []
            
            # 1. Длина ответа
            word_count = len(words)
            metrics = {'word_count': word_count}
            
            if word_count < 50:
                score -= 20
                issues.append('❌ Слишком мало контента для голосового поиска')
                recommendations.append('Добавьте больше контента с ответами на вопросы')
            elif word_count > 2000:
                score -= 10
                issues.append('⚠️ Слишком много контента, голосовой поиск предпочитает краткость')
                recommendations.append('Структурируйте контент с четкими ответами')
            else:
                features_found.append('✅ Оптимальная длина контента')
            
            # 2. Наличие вопросов в тексте
            question_patterns = [
                r'что такое\s+', r'как\s+', r'почему\s+', r'зачем\s+',
                r'сколько\s+', r'когда\s+', r'где\s+', r'кто\s+',
                r'какой\s+', r'какая\s+', r'какое\s+', r'какие\s+'
            ]
            
            questions_found = []
            for pattern in question_patterns:
                matches = re.findall(pattern, text.lower())
                if matches:
                    questions_found.extend(matches)
            
            metrics['questions_found'] = len(questions_found)
            
            if len(questions_found) >= 3:
                features_found.append(f'✅ Найдены вопросы в тексте ({len(questions_found)})')
            elif len(questions_found) >= 1:
                score -= 5
                issues.append('⚠️ Мало вопросов в тексте')
                recommendations.append('Добавьте больше вопросов, на которые отвечает контент')
            else:
                score -= 15
                issues.append('❌ В тексте нет вопросов')
                recommendations.append('Добавьте вопросы, на которые отвечает ваш контент')
            
            # 3. Наличие четких ответов (списки)
            list_items = len(soup.find_all(['li', 'dd', 'dt']))
            ordered_lists = len(soup.find_all('ol'))
            unordered_lists = len(soup.find_all('ul'))
            
            metrics['list_items'] = list_items
            metrics['ordered_lists'] = ordered_lists
            metrics['unordered_lists'] = unordered_lists
            
            if list_items >= 5:
                features_found.append('✅ Есть структурированные списки')
            elif list_items >= 1:
                score -= 5
                issues.append('⚠️ Мало структурированных списков')
                recommendations.append('Добавьте маркированные или нумерованные списки')
            else:
                score -= 10
                issues.append('❌ Нет структурированных списков')
                recommendations.append('Добавьте списки для лучшей структуризации')
            
            # 4. Заголовки
            h1_count = len(soup.find_all('h1'))
            h2_count = len(soup.find_all('h2'))
            h3_count = len(soup.find_all('h3'))
            
            metrics['h1_count'] = h1_count
            metrics['h2_count'] = h2_count
            metrics['h3_count'] = h3_count
            
            if h1_count == 1:
                features_found.append('✅ Один заголовок H1 (правильно)')
            elif h1_count == 0:
                score -= 15
                issues.append('❌ Отсутствует заголовок H1')
                recommendations.append('Добавьте один заголовок H1 на страницу')
            else:
                score -= 10
                issues.append(f'⚠️ Несколько заголовков H1 ({h1_count})')
                recommendations.append('Оставьте только один заголовок H1 на страницу')
            
            if h2_count >= 2:
                features_found.append(f'✅ Достаточно подзаголовков H2 ({h2_count})')
            elif h2_count >= 1:
                score -= 5
                issues.append('⚠️ Мало подзаголовков H2')
                recommendations.append('Добавьте больше подзаголовков H2 для структуры')
            else:
                score -= 10
                issues.append('❌ Нет подзаголовков H2')
                recommendations.append('Добавьте подзаголовки H2 для лучшей структуры')
            
            # 5. Простота языка
            if words:
                avg_word_length = sum(len(word) for word in words[:100]) / min(100, len(words))
                metrics['avg_word_length'] = round(avg_word_length, 2)
                
                if avg_word_length > 8:
                    score -= 10
                    issues.append('⚠️ Слишком сложные слова (длинные)')
                    recommendations.append('Используйте более простые слова')
                else:
                    features_found.append('✅ Простой язык (короткие слова)')
            
            # 6. Наличие FAQ
            faq_keywords = ['часто задаваемые вопросы', 'faq', 'вопрос-ответ', 'частые вопросы']
            has_faq = any(keyword in text.lower() for keyword in faq_keywords)
            metrics['has_faq'] = has_faq
            
            if has_faq:
                features_found.append('✅ Есть раздел FAQ/вопрос-ответ')
            else:
                score -= 5
                issues.append('⚠️ Нет раздела FAQ')
                recommendations.append('Добавьте раздел с часто задаваемыми вопросами')
            
            # 7. Schema.org разметка
            has_schema = bool(soup.find_all('script', type=lambda x: x and 'schema.org' in str(x)))
            metrics['has_schema'] = has_schema
            
            if has_schema:
                features_found.append('✅ Есть Schema.org разметка')
            else:
                score -= 10
                issues.append('❌ Нет Schema.org разметки')
                recommendations.append('Добавьте Schema.org разметку для лучшего понимания контента')
            
            # Итоговая оценка
            if score >= 85:
                voice_search_level = 'excellent'
                conclusion = '✅ Отлично оптимизирован для голосового поиска'
            elif score >= 70:
                voice_search_level = 'good'
                conclusion = '⚠️ Хорошо, но есть что улучшить'
            elif score >= 50:
                voice_search_level = 'average'
                conclusion = '⚠️ Средняя оптимизация'
            else:
                voice_search_level = 'poor'
                conclusion = '❌ Плохо оптимизирован для голосового поиска'
            
            return {
                'success': True,
                'voice_search_score': score,
                'voice_search_level': voice_search_level,
                'conclusion': conclusion,
                'features_found': features_found,
                'issues': issues,
                'recommendations': recommendations,
                'metrics': metrics,
                'features_count': len(features_found),
                'issues_count': len(issues),
                'url': url
            }
            
        except Exception as e:
            return {
                'success': False,
                'error': str(e),
                'voice_search_score': 0,
                'voice_search_level': 'error'
            }