#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import json
from datetime import datetime, timezone
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup

from analyzers.base_analyzer import BaseAnalyzer


class NeuroAliceAnalyzer(BaseAnalyzer):
    """
    Асинхронный анализатор видимости в Яндекс Нейро и Алисе.
    Оценивает структурированность контента, наличие быстрых ответов,
    разговорных формулировок, микроразметки и свежести материалов.
    """

    # Месяцы для парсинга русских дат
    MONTHS_RU = {
        "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
        "мая": 5, "июня": 6, "июля": 7, "августа": 8,
        "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
        "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "июн": 6,
        "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
    }

    def __init__(self, headers: dict | None = None, client: httpx.AsyncClient = None, logger=None):
        super().__init__(client=client, logger=logger)
        self.headers = headers or {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }

    async def analyze(self, url: str) -> dict:
        result = {
            "success": True,
            "url": url,
            "score": 0,
            "level": "low",
            "geo_score": 0,
            "presence_in_featured_snippet": False,
            "conversational_query_relevance": 0.0,
            "structured_data_completeness": 0,
            "content_age_freshness": None,
            "answer_presence": 0.0,
            "brand_authority_signals": 0,
            "robots_txt_allowed": None,
            "recommendations": [],
        }

        try:
            # Проверка robots.txt
            base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
            result["robots_txt_allowed"] = await self._check_robots_txt(base_url, url)

            # Загрузка страницы
            html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            soup = BeautifulSoup(html, "lxml")

            title_text = self._extract_title(soup)
            body_text = self._extract_body_text(soup)

            result["geo_score"] = self._calculate_geo_score(soup, body_text)

            result["presence_in_featured_snippet"] = self._check_featured_snippet(
                soup, body_text
            )

            result["conversational_query_relevance"] = (
                self._calculate_conversational_relevance(body_text)
            )

            result["structured_data_completeness"] = (
                self._calculate_structured_data_completeness(soup)
            )

            result["content_age_freshness"] = self._extract_content_age(soup)

            result["answer_presence"] = self._calculate_answer_presence(body_text)

            result["brand_authority_signals"] = self._count_authority_signals(
                soup, body_text
            )

            score = self._calculate_score(result)
            result["score"] = score
            result["level"] = (
                "high" if score >= 80 else "medium" if score >= 50 else "low"
            )

            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ------------------------------------------------------------------
    # Вспомогательные методы
    # ------------------------------------------------------------------

    async def _check_robots_txt(self, base_url: str, page_url: str) -> bool | None:
        """Проверка разрешения индексации для YandexBot."""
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

    def _extract_title(self, soup: BeautifulSoup) -> str:
        try:
            title = soup.find("title")
            if title and title.string:
                return title.string.strip()
        except Exception:
            pass
        return ""

    def _extract_body_text(self, soup: BeautifulSoup) -> str:
        try:
            for tag in soup.find_all(["script", "style", "noscript", "nav", "footer"]):
                tag.decompose()
            main = soup.find("main") or soup.find("article") or soup.find("body")
            if main:
                return main.get_text(separator=" ", strip=True)
        except Exception:
            pass
        try:
            return soup.get_text(separator=" ", strip=True)
        except Exception:
            return ""

    def _calculate_geo_score(self, soup: BeautifulSoup, body_text: str) -> int:
        score = 0

        if soup.find("h1"):
            score += 10
        if soup.find("h2"):
            score += 10
        if soup.find("h3"):
            score += 10

        if soup.find("ul") or soup.find("ol"):
            score += 15

        if soup.find("table"):
            score += 15

        first_p = soup.find("p")
        if first_p and len(first_p.get_text(strip=True)) > 100:
            score += 15

        words = body_text.split()
        word_count = len(words) if words else 0
        if word_count >= 2000:
            score += 25
        elif word_count >= 1000:
            score += 15
        elif word_count >= 500:
            score += 10

        return min(score, 100)

    def _check_featured_snippet(
        self, soup: BeautifulSoup, body_text: str
    ) -> bool:
        ol = soup.find("ol")
        if ol and len(ol.find_all("li", recursive=False)) >= 3:
            return True

        table = soup.find("table")
        if table and table.find("tr") and len(table.find_all("tr")) >= 3:
            return True

        first_sentences = body_text[:500]
        if re.search(r"\b\w[\w\s]{3,50}\s[—–-]\s(это|представляет собой)", first_sentences):
            return True

        for h_tag in soup.find_all(["h2", "h3"]):
            h_text = h_tag.get_text(strip=True)
            if "?" in h_text or h_text.lower().startswith(
                ("как", "что", "почему", "зачем", "кто")
            ):
                next_p = h_tag.find_next_sibling("p")
                if next_p and 50 < len(next_p.get_text(strip=True)) <= 300:
                    return True
        return False

    def _calculate_conversational_relevance(self, body_text: str) -> float:
        if not body_text:
            return 0.0

        conversational_patterns = [
            r"\b(вы|вас|вам|вами)\b",
            r"\b(узнайте|посмотрите|попробуйте|сделайте|настройте|выберите)\b",
            r"\b(если вы|когда вы)\b",
            r"\b(давайте|рассмотрим|представьте)\b",
            r"\?$",
            r"\b(кстати|например|обратите внимание)\b",
        ]

        sentences = re.split(r"[.!?]+", body_text)
        if not sentences:
            return 0.0

        conversational_count = 0
        for sentence in sentences:
            for pattern in conversational_patterns:
                if re.search(pattern, sentence.strip(), re.IGNORECASE):
                    conversational_count += 1
                    break

        return round(conversational_count / len(sentences), 2)

    def _calculate_structured_data_completeness(self, soup: BeautifulSoup) -> int:
        """Оценивает покрытие критическими типами Schema.org."""
        critical_types = {"FAQPage", "HowTo", "Article", "QAPage", "BreadcrumbList"}
        found_types = set()

        try:
            scripts = soup.find_all("script", type="application/ld+json")
            for script in scripts:
                if script.string:
                    try:
                        data = json.loads(script.string)
                        items = data if isinstance(data, list) else [data]
                        for item in items:
                            if isinstance(item, dict) and "@type" in item:
                                found_types.add(item["@type"])
                                self._extract_nested_types(item, found_types)
                    except (json.JSONDecodeError, ValueError):
                        continue
        except Exception:
            pass

        try:
            microdata_elements = soup.find_all(attrs={"itemtype": True})
            for el in microdata_elements:
                itemtype = el["itemtype"]
                type_name = itemtype.rsplit("/", 1)[-1]
                found_types.add(type_name)
        except Exception:
            pass

        coverage = len(found_types & critical_types) / len(critical_types)
        return round(coverage * 100)

    def _extract_nested_types(self, item: dict, found_types: set) -> None:
        if not isinstance(item, dict):
            return
        for key, value in item.items():
            if key == "@type" and isinstance(value, str):
                found_types.add(value)
            elif isinstance(value, dict):
                self._extract_nested_types(value, found_types)
            elif isinstance(value, list):
                for v in value:
                    if isinstance(v, dict):
                        self._extract_nested_types(v, found_types)

    def _extract_content_age(self, soup: BeautifulSoup) -> int | None:
        """Определяет возраст контента в днях (ISO и русские форматы)."""
        date_str = None

        # Метатеги
        meta_date = (
            soup.find("meta", property="article:published_time")
            or soup.find("meta", property="article:modified_time")
            or soup.find("meta", {"name": "published_at"})
            or soup.find("meta", {"name": "date"})
        )
        if meta_date:
            date_str = meta_date.get("content")

        # <time datetime="...">
        if not date_str:
            time_tag = soup.find("time", attrs={"datetime": True})
            if time_tag:
                date_str = time_tag["datetime"]

        # Поиск в тексте русских дат типа "10 января 2024"
        if not date_str:
            text = soup.get_text(separator=" ", strip=True)
            ru_pattern = r"(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря|янв|фев|мар|апр|мая|июн|июл|авг|сен|окт|ноя|дек)\s+(\d{4})"
            match = re.search(ru_pattern, text, re.IGNORECASE)
            if match:
                day, month_name, year = match.groups()
                month_num = self.MONTHS_RU.get(month_name.lower())
                if month_num:
                    try:
                        pub_date = datetime(int(year), month_num, int(day))
                        pub_date = pub_date.replace(tzinfo=timezone.utc)
                        now = datetime.now(timezone.utc)
                        return max(0, (now - pub_date).days)
                    except ValueError:
                        pass

        if not date_str:
            return None

        date_str_clean = date_str.strip()
        for fmt in [
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d",
        ]:
            try:
                pub_date = datetime.strptime(date_str_clean, fmt)
                if pub_date.tzinfo is None:
                    pub_date = pub_date.replace(tzinfo=timezone.utc)
                now = datetime.now(timezone.utc)
                return max(0, (now - pub_date).days)
            except ValueError:
                continue
        return None

    def _calculate_answer_presence(self, body_text: str) -> float:
        if not body_text:
            return 0.0

        question_blocks = re.findall(
            r"[^.!?\n]{10,}\?[^.!?\n]{20,}(?:\.|!|\n|$)",
            body_text, re.IGNORECASE
        )
        qa_blocks = re.findall(
            r"(?:вопрос|q)[:\s]+([^.!?\n]{10,}\?)",
            body_text, re.IGNORECASE
        )
        total_blocks = len(question_blocks) + len(qa_blocks)
        if total_blocks == 0:
            return 0.0
        return round(min(total_blocks / 10, 1.0), 2)

    def _count_authority_signals(self, soup: BeautifulSoup, body_text: str) -> int:
        signals = 0

        gov_edu_links = soup.find_all(
            "a",
            href=re.compile(
                r"(\.gov\b|\.edu\b|wikipedia\.org|scholar\.google|cyberleninka)",
                re.IGNORECASE
            ),
        )
        if gov_edu_links:
            signals += len(gov_edu_links)

        if soup.find("meta", {"name": "author"}) or soup.find(
            attrs={"rel": "author"}
        ) or soup.find(class_=re.compile(r"author", re.IGNORECASE)):
            signals += 1

        if soup.find("meta", property="article:published_time") or soup.find(
            "time", attrs={"datetime": True}
        ):
            signals += 1

        research_patterns = [
            r"по данным\b", r"исследовани[еяй]\b", r"статистик[аеи]\b",
            r"\d{1,3}[%]\b", r"источник:",
        ]
        for pattern in research_patterns:
            if re.search(pattern, body_text, re.IGNORECASE):
                signals += 1
                break

        return signals

    def _calculate_score(self, result: dict) -> int:
        score = 0.0
        score += result["geo_score"] * 0.30
        if result["presence_in_featured_snippet"]:
            score += 100 * 0.20
        conv_rel = result["conversational_query_relevance"]
        score += (conv_rel / 0.3) * 100 * 0.15 if conv_rel <= 0.3 else 100 * 0.15
        score += result["structured_data_completeness"] * 0.15
        age = result["content_age_freshness"]
        if age is not None:
            if age <= 90:
                score += 100 * 0.10
            elif age <= 180:
                score += 70 * 0.10
            elif age <= 365:
                score += 40 * 0.10
            else:
                score += 10 * 0.10
        ans_pres = result["answer_presence"]
        score += ans_pres * 100 * 0.10
        return round(min(score, 100))

    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []
        if result["geo_score"] < 80:
            recs.append(
                "GEO_Score: Внедрите чёткую структуру «вопрос-ответ», добавьте "
                "списки и таблицы, усильте фактологичность материалов."
            )
        if not result["presence_in_featured_snippet"]:
            recs.append(
                "Featured Snippet: Создайте контент в формате «определение + список» "
                "или «таблица-сравнение», используйте вопросительные заголовки h2/h3."
            )
        if result["conversational_query_relevance"] < 0.15:
            recs.append(
                "Разговорные запросы: Добавьте раздел «Вопросы и ответы» с реальными "
                "вопросами, используйте обращения «вы», императивы."
            )
        if result["structured_data_completeness"] < 100:
            recs.append(
                "Микроразметка: Добавьте Schema.org FAQPage, HowTo, Article, "
                "BreadcrumbList. Проверьте валидность через Яндекс.Вебмастер."
            )
        age = result["content_age_freshness"]
        if age is not None:
            if age > 90:
                recs.append(f"Возраст контента ({age} дн.): Обновите страницу, добавив актуальные данные.")
        else:
            recs.append("Дата публикации: Добавьте метатеги datePublished/dateModified.")
        if result["answer_presence"] < 0.8:
            recs.append(
                "Прямые ответы: Переработайте вводные абзацы для прямого ответа на вопросы."
            )
        if result["brand_authority_signals"] < 10:
            recs.append(
                "Авторитетность: Добавьте ссылки на .gov, .edu, Wikipedia, укажите авторов."
            )
        if result["robots_txt_allowed"] is False:
            recs.append(
                "Robots.txt: Страница запрещена для Яндекса. Разрешите индексацию в robots.txt."
            )
        if not recs:
            recs.append("Отличная оптимизация для Нейро и Алисы!")
        return recs

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "geo_score": 0,
            "presence_in_featured_snippet": False,
            "conversational_query_relevance": 0.0,
            "structured_data_completeness": 0,
            "content_age_freshness": None,
            "answer_presence": 0.0,
            "brand_authority_signals": 0,
            "robots_txt_allowed": None,
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }