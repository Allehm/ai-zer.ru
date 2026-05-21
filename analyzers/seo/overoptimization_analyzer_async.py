#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import math
import logging
from collections import Counter
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class OveroptimizationAnalyzer(BaseAnalyzer):
    """
    Асинхронный анализатор переоптимизации текста.
    Заточен под фильтр «Баден-Баден» Яндекса (актуализация 2026+):
      - Классическая тошнота (плотность самого частого слова)
      - Академическая тошнота (отношение всех слов к уникальным)
      - Плотность ключевых слов (раздельно: значимые и стоп-слова)
      - Доля «воды» (стоп-слова, общие фразы)
      - SEO-паразиты (коммерческие вставки)
      - Неестественные конструкции («ключевание», переспам)
      - Скученность ключевых слов (топ-3, коэффициент вариации)
      - Анализ повторяющихся N-грамм (биграммы, триграммы)
      - LSI-разнообразие (наличие синонимов и смежных терминов)
      - Разнообразие лексики (Type-Token Ratio)
      - Интегральная оценка риска «Баден-Баден»
      - Проверка robots.txt
    """

    # Стоп-слова для оценки «воды» (русские + английские)
    STOP_WORDS = {
        # Русские
        "и", "в", "не", "на", "я", "с", "что", "а", "по", "как", "но", "к", "у",
        "из", "о", "за", "от", "для", "же", "ну", "вот", "там", "это", "он",
        "она", "они", "мы", "вы", "ты", "ему", "ее", "его", "их", "мой", "твой",
        "наш", "ваш", "себя", "сам", "весь", "все", "всех", "всего", "этот",
        "тот", "такой", "бы", "ли", "то", "очень", "более",
        "менее", "также", "тоже", "еще", "уже", "был", "была", "было", "были",
        "будет", "будут", "есть", "нет", "да", "или", "либо", "чтобы", "когда",
        "если", "где", "куда", "откуда", "почему", "зачем", "какой", "который",
        "чей", "сколько", "надо", "можно", "нужно", "должен", "может", "только",
        "даже", "почти", "вдруг", "опять", "снова", "всегда", "никогда",
        # Английские (для мультиязычных страниц)
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
        "of", "with", "from", "by", "is", "are", "was", "were", "be", "been",
        "being", "have", "has", "had", "do", "does", "did", "will", "would",
        "could", "should", "may", "might", "can", "shall", "it", "its", "this",
        "that", "these", "those", "not", "no", "very", "just", "about", "also",
    }

    # Маркеры неестественных конструкций («ключевание»)
    UNNATURAL_PATTERNS = [
        re.compile(
            r"\b(купить|заказать|цена|стоимость|дешево|недорого|акция|скидка)\s+"
            r"\b(купить|заказать|цена|стоимость|дешево|недорого|акция|скидка)\b",
            re.IGNORECASE,
        ),
        re.compile(r"(\b\w+\b)\s+\1\s+\1", re.IGNORECASE),
        re.compile(
            r"\b(купить|заказать|цена|стоимость)\s+(?:в|во|на)\s+\w+\s+(купить|заказать|цена|стоимость)\b",
            re.IGNORECASE,
        ),
    ]

    # Слова-паразиты для SEO-текстов (настраиваемые)
    DEFAULT_SEO_PARASITES = {
        "купить", "заказать", "цена", "стоимость", "дешево", "недорого",
        "акция", "скидка", "распродажа", "бесплатно", "доставка", "самовывоз",
        "гарантия", "качество", "лучший", "отличный", "профессиональный",
    }

    # LSI-словарь: целевое слово → список синонимов/смежных терминов (пример)
    DEFAULT_LSI_MAP = {
        "купить": {"приобрести", "заказать", "оформить", "выбрать"},
        "цена": {"стоимость", "прайс", "расценки", "тариф"},
        "доставка": {"доставить", "курьер", "транспортировка", "отправка"},
        "гарантия": {"гарантийный", "обслуживание", "поддержка", "сервис"},
        "отзывы": {"мнения", "впечатления", "рекомендации", "оценки"},
    }

    # Пороги для оценки риска (настраиваемые)
    THRESHOLDS = {
        "nausea_classic_high": 7.0,
        "nausea_classic_medium": 4.0,
        "nausea_academic_high": 8.0,
        "nausea_academic_medium": 5.0,
        "water_ratio_high": 0.45,
        "water_ratio_medium": 0.35,
        "keyword_density_danger": 0.05,
        "keyword_density_warning": 0.03,
        "seo_parasite_ratio_danger": 0.08,
        "seo_parasite_ratio_warning": 0.04,
        "ngram_repeat_danger": 5,       # повторений одной N-граммы
        "ngram_repeat_warning": 3,
        "lsi_min_diversity": 0.3,       # минимальная доля LSI-терминов
        "min_words_for_analysis": 100,
    }

    def __init__(
        self,
        headers: dict | None = None,
        seo_parasites: set[str] | None = None,
        lsi_map: dict[str, set[str]] | None = None,
        thresholds: dict | None = None,
        client: httpx.AsyncClient = None,
        logger: logging.Logger = None,
    ):
        super().__init__(client=client, logger=logger)
        self.headers = headers or {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        self.seo_parasites = seo_parasites or self.DEFAULT_SEO_PARASITES
        self.lsi_map = lsi_map or self.DEFAULT_LSI_MAP
        self.thresholds = {**self.THRESHOLDS, **(thresholds or {})}

    async def analyze(self, url: str) -> dict:
        """
        Главный метод: загружает страницу, извлекает текст,
        вычисляет все метрики переоптимизации и риск «Баден-Баден».
        """
        result = {
            "success": True,
            "url": url,
            "score": 0,
            "level": "high",
            "total_words": 0,
            "unique_words": 0,
            "nausea_classic": 0.0,
            "nausea_classic_level": "normal",
            "most_common_word": None,
            "nausea_academic": 0.0,
            "nausea_academic_level": "normal",
            "water_ratio": 0.0,
            "water_level": "normal",
            "keyword_density_max": 0.0,
            "keyword_density_word": None,
            "keyword_density_level": "normal",
            "seo_parasite_ratio": 0.0,
            "seo_parasite_words": [],
            "seo_parasite_level": "normal",
            "top_keywords": [],
            "unnatural_constructions": 0,
            "keyword_clustering_scores": [],
            "keyword_clustering_avg": 100,
            "ngram_repeats": {},
            "ngram_repeat_count": 0,
            "lsi_diversity_score": 0.0,
            "lsi_diversity_level": "normal",
            "vocabulary_diversity": 0.0,
            "baden_baden_risk_score": 0,
            "baden_baden_risk_level": "low",
            "robots_txt_allowed": None,
            "errors": [],
            "recommendations": [],
        }

        try:
            # 1. Проверка robots.txt
            base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
            result["robots_txt_allowed"] = await self._check_robots_txt(
                base_url, url
            )

            # 2. Загрузка страницы
            html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            soup = BeautifulSoup(html, "lxml")

            # 3. Извлечение текста
            body_text = self._extract_text(soup)
            if not body_text:
                return self._error_result(url, "Не удалось извлечь текст страницы")

            # 4. Токенизация
            words = self._tokenize(body_text)
            result["total_words"] = len(words)
            result["unique_words"] = len(set(words))

            # 5. Недостаточно слов
            if result["total_words"] < self.thresholds["min_words_for_analysis"]:
                result["score"] = 100
                result["level"] = "high"
                result["recommendations"].append(
                    f"Текст слишком короткий ({result['total_words']} слов) — "
                    "недостаточно данных для анализа переоптимизации."
                )
                return result

            # 6. Последовательный анализ (каждый метод сохраняет ошибки)
            result["nausea_classic"], result["nausea_classic_level"], result["most_common_word"], err = (
                self._analyze_nausea_classic(words)
            )
            if err:
                result["errors"].append(f"nausea_classic: {err}")

            result["nausea_academic"], result["nausea_academic_level"], err = (
                self._analyze_nausea_academic(words)
            )
            if err:
                result["errors"].append(f"nausea_academic: {err}")

            result["water_ratio"], result["water_level"], err = (
                self._analyze_water_ratio(words)
            )
            if err:
                result["errors"].append(f"water_ratio: {err}")

            density_data = self._analyze_keyword_density(words)
            result["keyword_density_max"] = density_data["density"]
            result["keyword_density_word"] = density_data["word"]
            result["keyword_density_level"] = density_data["level"]
            if density_data.get("error"):
                result["errors"].append(f"keyword_density: {density_data['error']}")

            parasite_data = self._analyze_seo_parasites(words)
            result["seo_parasite_ratio"] = parasite_data["ratio"]
            result["seo_parasite_words"] = parasite_data["words"]
            result["seo_parasite_level"] = parasite_data["level"]
            if parasite_data.get("error"):
                result["errors"].append(f"seo_parasites: {parasite_data['error']}")

            result["unnatural_constructions"], err = self._count_unnatural_patterns(body_text)
            if err:
                result["errors"].append(f"unnatural: {err}")

            clustering_data = self._analyze_keyword_clustering(words, top_n=3)
            result["keyword_clustering_scores"] = clustering_data["scores"]
            result["keyword_clustering_avg"] = clustering_data["average"]
            if clustering_data.get("error"):
                result["errors"].append(f"clustering: {clustering_data['error']}")

            ngram_data = self._analyze_ngram_repeats(words)
            result["ngram_repeats"] = ngram_data["repeats"]
            result["ngram_repeat_count"] = ngram_data["total"]
            if ngram_data.get("error"):
                result["errors"].append(f"ngrams: {ngram_data['error']}")

            lsi_data = self._analyze_lsi_diversity(words)
            result["lsi_diversity_score"] = lsi_data["score"]
            result["lsi_diversity_level"] = lsi_data["level"]
            if lsi_data.get("error"):
                result["errors"].append(f"lsi: {lsi_data['error']}")

            result["vocabulary_diversity"] = self._calculate_diversity(words)

            # Топ-ключевые слова
            result["top_keywords"] = self._get_top_keywords(words, top_n=10)

            # Интегральная оценка риска «Баден-Баден»
            baden_score, baden_level = self._calculate_baden_baden_risk(result)
            result["baden_baden_risk_score"] = baden_score
            result["baden_baden_risk_level"] = baden_level

            # Итоговый балл
            result["score"] = max(0, 100 - baden_score)
            result["level"] = self._score_to_level(result["score"])

            # Рекомендации
            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ==================================================================
    # Загрузка и извлечение текста, robots.txt
    # ==================================================================
    async def _check_robots_txt(
        self, base_url: str, page_url: str
    ) -> bool | None:
        """Проверяет разрешение индексации для YandexBot."""
        try:
            robots_url = urljoin(base_url, "/robots.txt")
            html = await self.fetch_page(robots_url, timeout=5.0, max_retries=1)
            if html is None:
                return None
            lines = html.splitlines()
            active_yandex = False
            for line in lines:
                line = line.strip().lower()
                if line.startswith("user-agent:"):
                    agent = line.split(":", 1)[1].strip()
                    active_yandex = agent in ("yandex", "*")
                if active_yandex and line.startswith("disallow:"):
                    path = line.split(":", 1)[1].strip()
                    if path and page_url.endswith(path):
                        return False
            return True
        except Exception:
            return None

    def _extract_text(self, soup: BeautifulSoup) -> str:
        """Извлекает основной текстовый контент, удаляя служебные теги."""
        try:
            for tag in soup.find_all(
                ["script", "style", "noscript", "nav", "footer", "header", "aside"]
            ):
                tag.decompose()
            main = (
                soup.find("main")
                or soup.find("article")
                or soup.find("div", class_=re.compile(r"content|article|post|text", re.I))
                or soup.find("body")
            )
            if main:
                return main.get_text(separator=" ", strip=True)
            return soup.get_text(separator=" ", strip=True)
        except Exception:
            return ""

    def _tokenize(self, text: str) -> list[str]:
        """Токенизация: только кириллица и латиница, >=3 букв, нижний регистр."""
        return re.findall(r"[а-яёa-z]{3,}", text.lower())

    # ==================================================================
    # 1. Классическая тошнота
    # ==================================================================
    def _analyze_nausea_classic(self, words: list[str]) -> tuple[float, str, str | None, str | None]:
        try:
            counts = Counter(words)
            most_common = counts.most_common(1)
            if most_common:
                word, count = most_common[0]
                nausea = round((count / len(words)) * 100, 2)
            else:
                return 0.0, "normal", None, None

            level = self._classify(nausea, "nausea_classic")
            return nausea, level, word, None
        except Exception as e:
            return 0.0, "error", None, str(e)

    # ==================================================================
    # 2. Академическая тошнота
    # ==================================================================
    def _analyze_nausea_academic(self, words: list[str]) -> tuple[float, str, str | None]:
        try:
            unique = len(set(words))
            if unique == 0:
                return 0.0, "error", "Нет уникальных слов"
            nausea = round(len(words) / unique, 2)
            level = self._classify(nausea, "nausea_academic")
            return nausea, level, None
        except Exception as e:
            return 0.0, "error", str(e)

    # ==================================================================
    # 3. Доля «воды»
    # ==================================================================
    def _analyze_water_ratio(self, words: list[str]) -> tuple[float, str, str | None]:
        try:
            water = sum(1 for w in words if w in self.STOP_WORDS)
            ratio = round(water / len(words), 3) if words else 0.0
            level = self._classify(ratio, "water_ratio")
            return ratio, level, None
        except Exception as e:
            return 0.0, "error", str(e)

    # ==================================================================
    # 4. Плотность ключевых слов
    # ==================================================================
    def _analyze_keyword_density(self, words: list[str]) -> dict:
        result = {"density": 0.0, "word": None, "level": "normal", "error": None}
        try:
            meaningful = [w for w in words if w not in self.STOP_WORDS]
            if not meaningful:
                return result
            counts = Counter(meaningful)
            word, count = counts.most_common(1)[0]
            result["density"] = round(count / len(words), 4)
            result["word"] = word
            result["level"] = self._classify(result["density"], "keyword_density")
        except Exception as e:
            result["error"] = str(e)
        return result

    # ==================================================================
    # 5. SEO-паразиты
    # ==================================================================
    def _analyze_seo_parasites(self, words: list[str]) -> dict:
        result = {"ratio": 0.0, "words": [], "level": "normal", "error": None}
        try:
            parasite_counts = Counter(w for w in words if w in self.seo_parasites)
            total = sum(parasite_counts.values())
            result["ratio"] = round(total / len(words), 4) if words else 0.0
            result["words"] = parasite_counts.most_common(10)
            result["level"] = self._classify(result["ratio"], "seo_parasite_ratio")
        except Exception as e:
            result["error"] = str(e)
        return result

    # ==================================================================
    # 6. Неестественные конструкции
    # ==================================================================
    def _count_unnatural_patterns(self, text: str) -> tuple[int, str | None]:
        try:
            count = sum(
                len(pattern.findall(text.lower()))
                for pattern in self.UNNATURAL_PATTERNS
            )
            return count, None
        except Exception as e:
            return 0, str(e)

    # ==================================================================
    # 7. Скученность (топ-N ключевых слов)
    # ==================================================================
    def _analyze_keyword_clustering(self, words: list[str], top_n: int = 3) -> dict:
        result = {"scores": [], "average": 100, "error": None}
        try:
            meaningful = [w for w in words if w not in self.STOP_WORDS]
            if not meaningful:
                return result
            top_words = [w for w, _ in Counter(meaningful).most_common(top_n)]

            n_parts = 5
            part_size = len(words) // n_parts
            if part_size < 10:
                return result

            scores = []
            for word in top_words:
                part_counts = []
                for i in range(n_parts):
                    start = i * part_size
                    end = start + part_size if i < n_parts - 1 else len(words)
                    part_counts.append(words[start:end].count(word))
                total = sum(part_counts)
                if total == 0:
                    scores.append(100)
                    continue
                mean = total / n_parts
                if mean == 0:
                    scores.append(100)
                    continue
                variance = sum((c - mean) ** 2 for c in part_counts) / n_parts
                cv = math.sqrt(variance) / mean
                scores.append(max(0, round(100 * (1 - min(cv, 1.0)))))
            result["scores"] = scores
            result["average"] = round(sum(scores) / len(scores)) if scores else 100
        except Exception as e:
            result["error"] = str(e)
        return result

    # ==================================================================
    # 8. Повторяющиеся N-граммы (биграммы + триграммы)
    # ==================================================================
    def _analyze_ngram_repeats(self, words: list[str]) -> dict:
        result = {"repeats": {}, "total": 0, "error": None}
        try:
            ngrams = []
            for i in range(len(words) - 1):
                ngrams.append(f"{words[i]} {words[i+1]}")
            for i in range(len(words) - 2):
                ngrams.append(f"{words[i]} {words[i+1]} {words[i+2]}")

            ngram_counts = Counter(ngrams)
            repeated = {
                ngram: count
                for ngram, count in ngram_counts.items()
                if count >= self.thresholds["ngram_repeat_warning"]
            }
            result["repeats"] = dict(
                sorted(repeated.items(), key=lambda x: x[1], reverse=True)[:10]
            )
            result["total"] = sum(repeated.values())
        except Exception as e:
            result["error"] = str(e)
        return result

    # ==================================================================
    # 9. LSI-разнообразие
    # ==================================================================
    def _analyze_lsi_diversity(self, words: list[str]) -> dict:
        result = {"score": 0.0, "level": "normal", "error": None}
        try:
            unique_words = set(words)
            total_lsi_pairs = 0
            found_lsi = 0

            for target_word, synonyms in self.lsi_map.items():
                if target_word in unique_words:
                    total_lsi_pairs += 1
                    if synonyms & unique_words:
                        found_lsi += 1

            if total_lsi_pairs > 0:
                result["score"] = round(found_lsi / total_lsi_pairs, 2)
            else:
                result["score"] = 1.0

            if result["score"] < self.thresholds["lsi_min_diversity"]:
                result["level"] = "low"
            elif result["score"] < 0.6:
                result["level"] = "medium"
            else:
                result["level"] = "normal"
        except Exception as e:
            result["error"] = str(e)
        return result

    # ==================================================================
    # 10. Лексическое разнообразие (TTR)
    # ==================================================================
    def _calculate_diversity(self, words: list[str]) -> float:
        try:
            return round(len(set(words)) / len(words), 3) if words else 0.0
        except Exception:
            return 0.0

    # ==================================================================
    # Топ ключевых слов
    # ==================================================================
    def _get_top_keywords(self, words: list[str], top_n: int = 10) -> list[dict]:
        try:
            meaningful = [w for w in words if w not in self.STOP_WORDS]
            counts = Counter(meaningful)
            return [
                {
                    "word": word,
                    "count": count,
                    "density": round(count / len(words) * 100, 2),
                }
                for word, count in counts.most_common(top_n)
            ]
        except Exception:
            return []

    # ==================================================================
    # Классификация значения по порогам
    # ==================================================================
    def _classify(self, value: float, metric: str) -> str:
        high_key = f"{metric}_high"
        medium_key = f"{metric}_medium"
        danger_key = f"{metric}_danger"

        if danger_key in self.thresholds and value >= self.thresholds[danger_key]:
            return "danger"
        if high_key in self.thresholds and value >= self.thresholds[high_key]:
            return "high"
        if medium_key in self.thresholds and value >= self.thresholds[medium_key]:
            return "medium"
        return "normal"

    # ==================================================================
    # Интегральная оценка риска «Баден-Баден»
    # ==================================================================
    def _calculate_baden_baden_risk(self, result: dict) -> tuple[int, str]:
        risk = 0
        nc = result.get("nausea_classic", 0)
        if nc >= self.thresholds["nausea_classic_high"]:
            risk += 20
        elif nc >= self.thresholds["nausea_classic_medium"]:
            risk += 12
        elif nc >= 3.0:
            risk += 4

        na = result.get("nausea_academic", 0)
        if na >= self.thresholds["nausea_academic_high"]:
            risk += 15
        elif na >= self.thresholds["nausea_academic_medium"]:
            risk += 9
        elif na >= 3.5:
            risk += 3

        water = result.get("water_ratio", 0)
        if water >= self.thresholds["water_ratio_high"]:
            risk += 12
        elif water >= self.thresholds["water_ratio_medium"]:
            risk += 7
        elif water >= 0.30:
            risk += 3

        density = result.get("keyword_density_max", 0)
        if density >= self.thresholds["keyword_density_danger"]:
            risk += 12
        elif density >= self.thresholds["keyword_density_warning"]:
            risk += 7
        elif density >= 0.02:
            risk += 3

        parasite = result.get("seo_parasite_ratio", 0)
        if parasite >= self.thresholds["seo_parasite_ratio_danger"]:
            risk += 12
        elif parasite >= self.thresholds["seo_parasite_ratio_warning"]:
            risk += 7
        elif parasite >= 0.02:
            risk += 3

        unnatural = result.get("unnatural_constructions", 0)
        if unnatural >= 5:
            risk += 8
        elif unnatural >= 2:
            risk += 5
        elif unnatural >= 1:
            risk += 2

        clustering = result.get("keyword_clustering_avg", 100)
        if clustering < 30:
            risk += 8
        elif clustering < 60:
            risk += 4

        ngram_total = result.get("ngram_repeat_count", 0)
        if ngram_total >= self.thresholds["ngram_repeat_danger"] * 3:
            risk += 8
        elif ngram_total >= self.thresholds["ngram_repeat_danger"]:
            risk += 4

        lsi = result.get("lsi_diversity_score", 1.0)
        if lsi < self.thresholds["lsi_min_diversity"]:
            risk += 5
        elif lsi < 0.5:
            risk += 2

        if result.get("total_words", 0) < 300:
            risk += 5

        risk = min(risk, 100)

        if risk >= 60:
            level = "critical"
        elif risk >= 35:
            level = "high"
        elif risk >= 15:
            level = "medium"
        else:
            level = "low"

        return risk, level

    # ==================================================================
    # Уровень общего балла
    # ==================================================================
    def _score_to_level(self, score: int) -> str:
        if score >= 80:
            return "high"
        elif score >= 50:
            return "medium"
        elif score >= 25:
            return "low"
        return "critical"

    # ==================================================================
    # Рекомендации
    # ==================================================================
    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []
        nc = result.get("nausea_classic", 0)
        if nc >= self.thresholds["nausea_classic_high"]:
            word = result.get("most_common_word", "ключевое слово")
            recs.append(
                f"🔴 Классическая тошнота {nc}% — слово «{word}» повторяется слишком часто. "
                "Замените часть вхождений синонимами или перестройте предложения."
            )
        elif nc >= self.thresholds["nausea_classic_medium"]:
            recs.append(
                f"🟡 Классическая тошнота {nc}% — близка к опасному порогу. "
                "Снизьте частоту самого частого слова."
            )

        na = result.get("nausea_academic", 0)
        if na >= self.thresholds["nausea_academic_high"]:
            recs.append(
                f"🔴 Академическая тошнота {na} — бедный словарный запас. "
                "Расширьте лексику, добавьте синонимы и предметные термины."
            )
        elif na >= self.thresholds["nausea_academic_medium"]:
            recs.append(
                f"🟡 Академическая тошнота {na} — словарный запас ограничен."
            )

        water = result.get("water_ratio", 0)
        if water >= self.thresholds["water_ratio_high"]:
            recs.append(
                f"🔴 Доля «воды» {(water*100):.0f}% — удалите пустые фразы, "
                "замените общие слова на факты и цифры."
            )
        elif water >= self.thresholds["water_ratio_medium"]:
            recs.append(f"🟡 Доля «воды» {(water*100):.0f}% — выше нормы.")

        density = result.get("keyword_density_max", 0)
        kw = result.get("keyword_density_word", "ключевое слово")
        if density >= self.thresholds["keyword_density_danger"]:
            recs.append(
                f"🔴 Плотность «{kw}» {(density*100):.1f}% — критический переспам. "
                "Сократите вхождения вдвое, добавьте синонимы."
            )
        elif density >= self.thresholds["keyword_density_warning"]:
            recs.append(
                f"🟡 Плотность «{kw}» {(density*100):.1f}% — выше безопасной."
            )

        parasite = result.get("seo_parasite_ratio", 0)
        if parasite >= self.thresholds["seo_parasite_ratio_danger"]:
            recs.append(
                f"🔴 Доля SEO-паразитов {(parasite*100):.1f}% — текст выглядит как спам."
            )
        elif parasite >= self.thresholds["seo_parasite_ratio_warning"]:
            recs.append(f"🟡 Доля SEO-паразитов {(parasite*100):.1f}% — выше нормы.")

        unnatural = result.get("unnatural_constructions", 0)
        if unnatural > 0:
            recs.append(
                f"⚠️ Найдено {unnatural} неестественных конструкций — "
                "перепишите проблемные места."
            )

        clustering = result.get("keyword_clustering_avg", 100)
        if clustering < 40:
            recs.append(
                f"🔴 Ключевые слова скучены (равномерность {clustering}%). "
                "Распределите их по всему тексту."
            )
        elif clustering < 70:
            recs.append(f"🟡 Ключевые слова распределены неравномерно ({clustering}%).")

        ngram_total = result.get("ngram_repeat_count", 0)
        if ngram_total >= self.thresholds["ngram_repeat_danger"]:
            recs.append(
                f"🔴 Найдено {ngram_total} повторяющихся фраз (N-грамм). "
                "Разнообразьте формулировки."
            )

        lsi = result.get("lsi_diversity_score", 1.0)
        if lsi < self.thresholds["lsi_min_diversity"]:
            recs.append(
                f"🔴 Низкое LSI-разнообразие ({lsi:.0%}) — используйте синонимы "
                "и смежные термины вместо повторения одного слова."
            )
        elif lsi < 0.6:
            recs.append(f"🟡 LSI-разнообразие ({lsi:.0%}) — можно улучшить.")

        risk = result.get("baden_baden_risk_score", 0)
        if risk >= 60:
            recs.insert(0, "🚨 КРИТИЧЕСКИЙ риск «Баден-Баден»! Требуется полная переработка текста.")
        elif risk >= 35:
            recs.insert(0, "⚠️ ВЫСОКИЙ риск «Баден-Баден». Необходима серьёзная редактура.")

        if not recs:
            recs.append("✅ Текст выглядит естественно. Риск «Баден-Баден» минимален.")

        return recs[:15]

    # ==================================================================
    # Обработка ошибок
    # ==================================================================
    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "total_words": 0,
            "unique_words": 0,
            "nausea_classic": 0.0,
            "nausea_classic_level": "error",
            "most_common_word": None,
            "nausea_academic": 0.0,
            "nausea_academic_level": "error",
            "water_ratio": 0.0,
            "water_level": "error",
            "keyword_density_max": 0.0,
            "keyword_density_word": None,
            "keyword_density_level": "error",
            "seo_parasite_ratio": 0.0,
            "seo_parasite_words": [],
            "seo_parasite_level": "error",
            "top_keywords": [],
            "unnatural_constructions": 0,
            "keyword_clustering_scores": [],
            "keyword_clustering_avg": 0,
            "ngram_repeats": {},
            "ngram_repeat_count": 0,
            "lsi_diversity_score": 0.0,
            "lsi_diversity_level": "error",
            "vocabulary_diversity": 0.0,
            "baden_baden_risk_score": 0,
            "baden_baden_risk_level": "error",
            "robots_txt_allowed": None,
            "errors": [message],
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }