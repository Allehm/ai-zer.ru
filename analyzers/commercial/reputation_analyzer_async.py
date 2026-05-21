#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import json
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class ReputationAnalyzerAsync(BaseAnalyzer):
    """
    Асинхронный анализатор репутации бренда.
    Оценивает сигналы доверия, негативную тональность, присутствие
    на отзовиках и микроразметку рейтингов.
    """

    DEFAULT_NEGATIVE_WORDS = {
        "проблема", "жалоба", "негативный", "плохой", "ужасный",
        "отвратительный", "кошмар", "обман", "мошенник", "развод",
        "недоволен", "некомпетентный", "испорчен", "брак",
    }

    def __init__(
        self,
        headers: dict | None = None,
        negative_words: set | None = None,
        client: httpx.AsyncClient = None,
        logger=None,
    ):
        super().__init__(client=client, logger=logger)
        self.headers = headers or {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        self.negative_words = negative_words or self.DEFAULT_NEGATIVE_WORDS

    async def analyze(self, url: str) -> dict:
        """Основной метод: сбор метрик репутации и вычисление общего балла."""
        result = {
            "success": True,
            "url": url,
            "brand": None,
            "score": 0,
            "level": "low",
            "serm_health_score": 0,
            "brand_mention_volume": None,
            "negative_mention_ratio": 0.0,
            "review_platform_presence": 0,
            "average_rating_across_platforms": None,
            "brand_search_volume": None,
            "top10_branded_results_ownership": None,
            "response_time_to_negative": None,
            "robots_txt_allowed": None,
            "recommendations": [],
        }

        try:
            # 1. Проверка robots.txt
            base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
            result["robots_txt_allowed"] = await self._check_robots_txt(base_url, url)

            # 2. Загрузка страницы
            html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            soup = BeautifulSoup(html, "lxml")

            # 3. Определение бренда
            brand = self._extract_brand(soup, url)
            result["brand"] = brand

            # 4. Анализ на странице
            serm, neg_ratio, rat_value, platform_links = self._onpage_analysis(soup, brand)
            result["serm_health_score"] = serm
            result["negative_mention_ratio"] = round(neg_ratio, 4)
            result["average_rating_across_platforms"] = rat_value

            # 5. Подсчёт платформ с отзывами по ссылкам
            known_platforms = {
                "yandex.ru/maps", "2gis.ru", "irecommend.ru",
                "otzovik.ru", "zoon.ru",
            }
            found = set()
            for link in platform_links:
                for plat in known_platforms:
                    if plat in link:
                        found.add(plat)
            result["review_platform_presence"] = len(found)

            # 6. Метрики, требующие внешних API
            result["brand_mention_volume"] = "Требуется подключение Brand Analytics / Медиалогия"
            result["brand_search_volume"] = "Требуется API Яндекс.Wordstat"
            result["top10_branded_results_ownership"] = "Требуется ручной SERM-анализ выдачи Яндекса"
            result["response_time_to_negative"] = "Нет данных: необходим мониторинг упоминаний"

            # 7. Итоговый скор и уровень
            score = self._calculate_score(result)
            result["score"] = score
            result["level"] = "high" if score >= 80 else "medium" if score >= 50 else "low"

            # 8. Рекомендации
            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ------------------------------------------------------------------
    # Вспомогательные методы
    # ------------------------------------------------------------------
    async def _check_robots_txt(self, base_url: str, page_url: str) -> bool | None:
        try:
            robots_url = urljoin(base_url, "/robots.txt")
            robots_content = await self.fetch_page(robots_url, timeout=5.0, max_retries=1)
            if robots_content is None:
                return None
            lines = robots_content.splitlines()
            active_yandex = False
            for line in lines:
                line = line.strip().lower()
                if line.startswith("user-agent:"):
                    agent = line.split(":", 1)[1].strip()
                    active_yandex = agent == "yandex" or agent == "*"
                if active_yandex and line.startswith("disallow:"):
                    path = line.split(":", 1)[1].strip()
                    if path and page_url.endswith(path):
                        return False
            return True
        except Exception:
            return None

    def _extract_brand(self, soup: BeautifulSoup, url: str) -> str:
        try:
            og_site = soup.find("meta", property="og:site_name")
            if og_site and og_site.get("content"):
                return og_site["content"].strip()
        except Exception:
            pass

        try:
            title = soup.find("title")
            if title and title.string:
                t = title.string.strip()
                for sep in (" | ", " – ", " - ", " — "):
                    if sep in t:
                        parts = t.rsplit(sep, 1)
                        if len(parts) == 2:
                            return parts[1].strip()
                return t
        except Exception:
            pass

        try:
            domain = urlparse(url).netloc
            return domain.replace("www.", "").split(".")[0].capitalize()
        except Exception:
            return "Неизвестный бренд"

    def _onpage_analysis(self, soup: BeautifulSoup, brand: str) -> tuple[int, float, float | None, list[str]]:
        body_text = soup.get_text(separator=" ", strip=True)
        words = re.findall(r"[а-яёa-z]+", body_text, re.IGNORECASE)
        total_words = len(words) if words else 1

        neg_count = sum(1 for w in words if w.lower() in self.negative_words)
        negative_ratio = neg_count / total_words

        trust_signals = 0

        if soup.find("a", href=re.compile(r"tel:")) or soup.find("a", href=re.compile(r"mailto:")):
            trust_signals += 1
        if soup.find(string=re.compile(r"(адрес|офис|проспект|улица)", re.IGNORECASE)):
            trust_signals += 1

        social_domains = ["vk.com", "facebook.com", "instagram.com", "t.me", "youtube.com", "ok.ru"]
        social_links = [a["href"] for a in soup.find_all("a", href=True) if any(d in a["href"] for d in social_domains)]
        if social_links:
            trust_signals += 1

        rating_value = None
        try:
            json_lds = soup.find_all("script", type="application/ld+json")
            for script in json_lds:
                try:
                    data = json.loads(script.string)
                    if isinstance(data, dict):
                        if data.get("@type") == "AggregateRating":
                            rating_value = float(data["ratingValue"])
                        elif isinstance(data.get("aggregateRating"), dict):
                            rating_value = float(data["aggregateRating"]["ratingValue"])
                except (json.JSONDecodeError, ValueError, KeyError):
                    continue
        except Exception:
            pass

        if soup.find("a", href=re.compile(r"(privacy|policy|oferta|политик)", re.IGNORECASE)):
            trust_signals += 1

        all_links = [a["href"] for a in soup.find_all("a", href=True) if a["href"].startswith("http")]

        base_score = min(trust_signals, 5) * 20
        penalty = int(negative_ratio * 100) * 2
        serm_health = max(0, base_score - penalty)

        return serm_health, negative_ratio, rating_value, all_links

    def _calculate_score(self, result: dict) -> int:
        score = 0.0
        score += result["serm_health_score"] * 0.5
        plat_pres = min(result["review_platform_presence"], 5)
        score += (plat_pres / 5.0) * 100 * 0.2
        if result["average_rating_across_platforms"] is not None:
            rat = result["average_rating_across_platforms"]
            rating_score = min((rat / 5.0) * 100, 100)
            score += rating_score * 0.2
        neg_ratio = result["negative_mention_ratio"]
        neg_score = max(0, 100 * (1 - min(neg_ratio, 0.2) / 0.2 * 0.5))
        score += neg_score * 0.1
        return round(min(score, 100))

    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []
        if result["serm_health_score"] < 80:
            recs.append(
                "SERM: Проведите аудит выдачи Яндекса, выявите источники негатива, "
                "разработайте контент-план для позитивных статей и пресс-релизов."
            )
        if result["negative_mention_ratio"] > 0.1:
            recs.append(
                "Негатив: Подключите мониторинг (Brand Analytics, Медиалогия) и "
                "оперативно отрабатывайте каждый негативный отзыв."
            )
        if result["review_platform_presence"] < 5:
            recs.append(
                "Платформы: Зарегистрируйте компанию на Яндекс.Картах, 2ГИС, Zoon, "
                "IRecommend, Отзовик и заполните профили."
            )
        if (
            result["average_rating_across_platforms"] is not None
            and result["average_rating_across_platforms"] < 4.0
        ):
            recs.append(
                "Рейтинг: Стимулируйте довольных клиентов оставлять отзывы, "
                "отвечайте на негатив с предложением решения проблемы."
            )
        if result["robots_txt_allowed"] is False:
            recs.append(
                "Robots.txt: Страница запрещена для Яндекса. Проверьте файл robots.txt, "
                "снимите запрет для User-agent: Yandex."
            )
        if not recs:
            recs.append("Отличная репутация! Продолжайте удерживать позиции.")
        return recs

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "serm_health_score": 0,
            "brand_mention_volume": None,
            "negative_mention_ratio": 0.0,
            "review_platform_presence": 0,
            "average_rating_across_platforms": None,
            "brand_search_volume": None,
            "top10_branded_results_ownership": None,
            "response_time_to_negative": None,
            "robots_txt_allowed": None,
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }