#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Асинхронный AI Content Analyzer
"""

import re
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class AIContentAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор AI контента"""
    
    def __init__(self, client=None, logger=None):
        super().__init__(client=client, logger=logger)
    
    async def analyze(self, url: str) -> dict:
        """Анализ контента на признаки AI"""
        try:
            html = await self.fetch_page(url, timeout=10, max_retries=2)
            
            if html is None:
                return {
                    'success': False,
                    'error': 'Не удалось загрузить страницу',
                    'ai_probability': 0,
                    'human_probability': 0,
                    'confidence': 'low'
                }
            soup = BeautifulSoup(html, 'html.parser')
            
            # Убираем скрипты и стили
            for script in soup(["script", "style"]):
                script.decompose()
            
            text = soup.get_text()
            words = text.split()
            
            # Простые эвристики для определения AI контента
            ai_indicators = 0
            total_checks = 5
            
            # 1. Длина текста (AI часто генерирует длинные тексты)
            if len(words) > 1000:
                ai_indicators += 1
            
            # 2. Повторяющиеся фразы
            word_freq = {}
            for word in words[:500]:
                word = word.lower()
                if len(word) > 3:
                    word_freq[word] = word_freq.get(word, 0) + 1
            
            high_freq_words = [w for w, f in word_freq.items() if f > 10]
            if len(high_freq_words) > 3:
                ai_indicators += 1
            
            # 3. Сложные конструкции
            complex_patterns = [
                r'более того', r'следовательно', r'таким образом',
                r'в заключение', r'подводя итог'
            ]
            
            complex_count = 0
            for pattern in complex_patterns:
                if re.search(pattern, text.lower()):
                    complex_count += 1
            
            if complex_count > 2:
                ai_indicators += 1
            
            # 4. Отсутствие личных местоимений
            personal_pronouns = ['я', 'мы', 'меня', 'нас', 'мне', 'нам']
            pronoun_count = sum(1 for pronoun in personal_pronouns if pronoun in text.lower())
            if pronoun_count < 2:
                ai_indicators += 1
            
            # 5. Структура (наличие заголовков h2, h3)
            h2_count = len(soup.find_all('h2'))
            h3_count = len(soup.find_all('h3'))
            if h2_count > 3 and h3_count > 5:
                ai_indicators += 1
            
            # Расчет вероятности
            ai_probability = ai_indicators / total_checks
            human_probability = 1 - ai_probability
            
            if ai_probability > 0.7:
                confidence = 'high'
                conclusion = 'Возможно AI-контент'
            elif ai_probability > 0.4:
                confidence = 'medium'
                conclusion = 'Смешанный контент'
            else:
                confidence = 'low'
                conclusion = 'Скорее всего человеческий контент'
            
            return {
                'success': True,
                'ai_probability': round(ai_probability, 2),
                'human_probability': round(human_probability, 2),
                'confidence': confidence,
                'conclusion': conclusion,
                'indicators_found': ai_indicators,
                'total_checks': total_checks,
                'text_length': len(words),
                'h2_count': h2_count,
                'h3_count': h3_count
            }
            
        except Exception as e:
            return {
                'success': False,
                'error': str(e),
                'ai_probability': 0,
                'human_probability': 0,
                'confidence': 'unknown'
            }