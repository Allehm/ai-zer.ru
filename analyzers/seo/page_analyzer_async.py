#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from typing import List, Dict, Optional

import httpx
from bs4 import BeautifulSoup, Comment
from analyzers.base_analyzer import BaseAnalyzer


class PageAnalyzer(BaseAnalyzer):
    """
    Асинхронный массовый анализатор страниц сайта.
    Заточен под требования Яндекса 2026+:
      - Нейросетевые факторы (микроразметка, разговорность)
      - Коммерческие сигналы и E-E-A-T
      - Свежесть контента
      - Мобильная адаптация
      - Переоптимизация («Баден-Баден»)
      - Техническая безопасность
      - Базовая внутренняя перелинковка
    """

    # Месяцы для парсинга русских дат
    MONTHS_RU = {
        "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
        "мая": 5, "июня": 6, "июля": 7, "августа": 8,
        "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
        "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "июн": 6,
        "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
    }

    # Ключевые платформы отзывов (для коммерческого блока)
    REVIEW_PLATFORMS = [
        "yandex.ru/maps", "2gis.ru", "irecommend.ru", "otzovik.ru", "zoon.ru"
    ]

    def __init__(self, max_concurrent: int = 10, client: httpx.AsyncClient = None, logger=None):
        super().__init__(client=client, logger=logger)
        self.max_concurrent = max_concurrent
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        }

    async def analyze_site(
        self, base_url: str, sitemap_urls: List[str]
    ) -> Dict:
        """
        Главный метод: параллельно анализирует переданные URL страниц.
        Возвращает полную статистику и список проблем.
        """
        if not sitemap_urls:
            return {
                "pages": [],
                "statistics": self._empty_statistics(),
                "problem_pages": [],
                "total_problems": 0,
                "broken_links": [],
                "issues": ["Не передано ни одного URL для анализа"],
            }

        tasks = [self._analyze_page(client=None, url=url, base_url=base_url) for url in sitemap_urls]
        raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        pages = [p for p in raw_results if not isinstance(p, Exception) and p is not None]

        # Сбор проблем и битых ссылок
        problem_pages = []
        all_broken_links = []
        for page in pages:
            if page.get("problems"):
                problem_pages.append({"url": page["url"], "problems": page["problems"]})
            for broken in page.get("broken_links", []):
                all_broken_links.append({"page": page["url"], "url": broken["url"], "status": broken["status"]})

        stats = self._calculate_site_statistics(pages)
        return {
            "pages": pages,
            "statistics": stats,
            "problem_pages": problem_pages,
            "broken_links": all_broken_links,
            "total_problems": len(problem_pages),
            "issues": [],
        }

    async def analyze(self, url: str) -> Dict:
        """Совместимость с BaseAnalyzer: одиночный URL."""
        result = await self.analyze_site(url, [url])
        if result["pages"]:
            return result["pages"][0]
        return self._empty_page_result(url)

    # ------------------------------------------------------------------
    # Анализ отдельной страницы (композиция блоков)
    # ------------------------------------------------------------------
    async def _analyze_page(
        self, client: Optional[httpx.AsyncClient], url: str, base_url: str
    ) -> Dict:
        async with self.semaphore:
            result = self._empty_page_result(url)
            try:
                start_ts = time.time()

                # Используем fetch_page из базового класса с повторами
                html = await self.fetch_page(url, timeout=20.0, max_retries=3,
                                            headers=self.headers)
                if html is None:
                    result["error"] = "Не удалось загрузить страницу"
                    result["problems"].append("❌ Ошибка загрузки")
                    return result

                load_time = round(time.time() - start_ts, 2)
                result["status_code"] = 200  # fetch_page гарантирует 200
                result["load_time"] = load_time

                soup = BeautifulSoup(html, "lxml")
                # Удаление комментариев и скриптов
                for tag in soup.find_all(string=lambda text: isinstance(text, Comment)):
                    tag.extract()
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()

                body_text = soup.get_text(separator=" ", strip=True)

                # Последовательный вызов модулей анализа
                result["basic_seo"] = self._analyze_basic_seo(soup, body_text)
                result["content_quality"] = self._analyze_content_quality(body_text)
                result["mobile_friendly"] = self._analyze_mobile_friendly(soup)
                result["structured_data"] = self._analyze_structured_data(soup)
                result["security"] = self._analyze_security(url, soup)
                result["commercial"] = self._analyze_commercial(soup, body_text)
                result["freshness"] = self._analyze_freshness(soup)
                result["conversational"] = self._analyze_conversational(body_text)
                result["internal_links"] = self._analyze_internal_links(soup, url, base_url)

                # Проверка битых ссылок (первые 10 внутренних)
                result["broken_links"] = await self._check_broken_links(soup, url, base_url)

                # Суммарный балл и уровень
                score = self._calculate_page_score(result)
                result["score"] = score
                result["level"] = self._score_to_level(score)

                # Формирование проблем по всем блокам
                result["problems"] = self._collect_page_problems(result)
                result["recommendations"] = self._page_recommendations(result)

            except Exception as e:
                result["error"] = str(e)
                result["problems"].append(f"❌ Общая ошибка анализа: {e}")
            return result

    # ------------------------------------------------------------------
    # Блоки анализа (каждый возвращает словарь)
    # ------------------------------------------------------------------
    def _analyze_basic_seo(self, soup: BeautifulSoup, text: str) -> Dict:
        """Базовые SEO-элементы: title, description, заголовки."""
        try:
            title_tag = soup.find("title")
            title_text = title_tag.get_text(strip=True) if title_tag else ""
            title_len = len(title_text)

            desc_tag = soup.find("meta", attrs={"name": "description"})
            desc_text = desc_tag.get("content", "").strip() if desc_tag else ""
            desc_len = len(desc_text)

            h1_tags = soup.find_all("h1")
            h2_tags = soup.find_all("h2")
            words = re.findall(r"\b[а-яёa-z]{3,}\b", text, re.IGNORECASE)
            word_count = len(words)

            images = soup.find_all("img")
            images_total = len(images)
            images_with_alt = sum(1 for img in images if img.get("alt"))

            return {
                "title": title_text[:120],
                "title_length": title_len,
                "description": desc_text[:200],
                "description_length": desc_len,
                "h1_count": len(h1_tags),
                "h2_count": len(h2_tags),
                "word_count": word_count,
                "images_count": images_total,
                "images_with_alt": images_with_alt,
                "score": self._score_basic_seo(title_len, desc_len, len(h1_tags), images_total, images_with_alt),
            }
        except Exception:
            return self._empty_block_result()

    def _analyze_content_quality(self, text: str) -> Dict:
        """Качество текста: тошнота, вода, переоптимизация."""
        try:
            words = re.findall(r"\b[а-яёa-z]{3,}\b", text.lower())
            total_words = len(words)
            if total_words < 100:
                return {
                    "nausea_classic": 0.0,
                    "nausea_academic": 0.0,
                    "nausea_level": "insufficient_data",
                    "water_ratio": 0.0,
                    "keyword_density_max": 0.0,
                    "score": 0,
                }

            word_counts = Counter(words)
            # Классическая тошнота (самое частое слово)
            most_common_count = word_counts.most_common(1)[0][1]
            nausea_classic = round((most_common_count / total_words) * 100, 2)

            # Академическая тошнота
            unique_words = len(word_counts)
            nausea_academic = round(total_words / unique_words, 2)

            # Уровень тошноты
            nausea_level = "normal"
            if nausea_classic > 8:
                nausea_level = "high"
            elif nausea_classic > 5:
                nausea_level = "medium"

            # Доля воды (стоп-слова)
            stop_words = {
                "это", "того", "все", "есть", "быть", "как", "так", "для", "что",
                "или", "еще", "уже", "очень", "весь", "мой", "свой", "когда", "если",
            }
            water_count = sum(1 for w in words if w in stop_words)
            water_ratio = round(water_count / total_words, 3) if total_words else 0.0

            # Максимальная плотность одного слова (не стоп-слова)
            meaningful_words = [w for w in words if w not in stop_words]
            meaningful_counts = Counter(meaningful_words)
            max_density = (
                round(meaningful_counts.most_common(1)[0][1] / total_words, 4)
                if meaningful_counts else 0.0
            )

            score = 100
            if nausea_classic > 8:
                score -= 30
            elif nausea_classic > 5:
                score -= 15
            if water_ratio > 0.4:
                score -= 20
            if max_density > 0.05:
                score -= 20

            return {
                "nausea_classic": nausea_classic,
                "nausea_academic": nausea_academic,
                "nausea_level": nausea_level,
                "water_ratio": water_ratio,
                "keyword_density_max": max_density,
                "score": max(score, 0),
            }
        except Exception:
            return self._empty_block_result()

    def _analyze_mobile_friendly(self, soup: BeautifulSoup) -> Dict:
        """Проверка мобильной адаптации."""
        try:
            viewport = soup.find("meta", attrs={"name": "viewport"})
            viewport_content = viewport.get("content", "") if viewport else ""
            has_viewport = bool(viewport and "width=device-width" in viewport_content)
            responsive_css = bool(soup.find("link", media=re.compile(r"max-width|min-width")))
            score = 0
            if has_viewport:
                score += 50
            if responsive_css:
                score += 30
            return {
                "has_viewport": has_viewport,
                "viewport_content": viewport_content,
                "has_responsive_css": responsive_css,
                "score": score,
            }
        except Exception:
            return self._empty_block_result()

    def _analyze_structured_data(self, soup: BeautifulSoup) -> Dict:
        """Анализ микроразметки Schema.org."""
        try:
            critical_types = {"Article", "BreadcrumbList", "Organization", "Product", "FAQPage"}
            found_types = set()
            # JSON-LD
            for script in soup.find_all("script", type="application/ld+json"):
                if script.string:
                    try:
                        data = json.loads(script.string)
                        items = data if isinstance(data, list) else [data]
                        for item in items:
                            if isinstance(item, dict) and "@type" in item:
                                found_types.add(item["@type"])
                    except (json.JSONDecodeError, ValueError, KeyError):
                        continue
            # Microdata
            for elem in soup.find_all(attrs={"itemtype": True}):
                found_types.add(elem["itemtype"].rsplit("/", 1)[-1])
            coverage = len(found_types & critical_types) / len(critical_types)
            return {
                "found_types": list(found_types),
                "coverage": round(coverage * 100),
                "score": round(coverage * 100),
            }
        except Exception:
            return self._empty_block_result()

    def _analyze_security(self, url: str, soup: BeautifulSoup) -> Dict:
        """Проверка HTTPS и security-заголовков."""
        try:
            is_https = url.startswith("https://")
            # Без response.headers проверяем только наличие meta robots
            has_robots_meta = bool(soup.find("meta", attrs={"name": "robots"}))
            score = 0
            if is_https:
                score += 70
            if has_robots_meta:
                score += 30
            return {
                "is_https": is_https,
                "security_headers": {},
                "has_robots_meta": has_robots_meta,
                "score": min(score, 100),
            }
        except Exception:
            return self._empty_block_result()

    def _analyze_commercial(self, soup: BeautifulSoup, text: str) -> Dict:
        """Коммерческие сигналы: реквизиты, контакты, Яндекс.Бизнес, отзовики."""
        try:
            text_lower = text.lower()
            has_phone = bool(re.search(r"тел|телефон|\+7|8\s*\(?\d{3}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}", text_lower))
            has_email = bool(re.search(r"email|@[\w\.-]+\.[a-z]{2,}", text_lower))
            has_address = bool(re.search(r"адрес|г\.|ул\.|просп\.|офис\s+\d+", text_lower))
            has_tax_id = bool(re.search(r"ИНН\s*\d{10,12}", text_lower))
            has_ogrn = bool(re.search(r"ОГРН\s*\d{13}", text_lower))
            yandex_business_link = soup.find("a", href=re.compile(r"yandex\.ru/maps/org/"))
            review_links = soup.find_all("a", href=re.compile("|".join(self.REVIEW_PLATFORMS), re.I))
            score = 0
            if has_phone: score += 15
            if has_email: score += 10
            if has_address: score += 15
            if has_tax_id or has_ogrn: score += 20
            if yandex_business_link: score += 20
            if review_links: score += 20
            return {
                "has_phone": has_phone,
                "has_email": has_email,
                "has_address": has_address,
                "has_tax_id": has_tax_id,
                "has_ogrn": has_ogrn,
                "has_yandex_business": bool(yandex_business_link),
                "review_platform_links": len(review_links),
                "score": min(score, 100),
            }
        except Exception:
            return self._empty_block_result()

    def _analyze_freshness(self, soup: BeautifulSoup) -> Dict:
        """Дата публикации и свежесть контента."""
        try:
            date_str = None
            meta_date = (
                soup.find("meta", property="article:published_time")
                or soup.find("meta", property="article:modified_time")
                or soup.find("meta", {"name": "published_at"})
                or soup.find("meta", {"name": "date"})
            )
            if meta_date:
                date_str = meta_date.get("content")
            if not date_str:
                time_tag = soup.find("time", attrs={"datetime": True})
                if time_tag:
                    date_str = time_tag["datetime"]
            if not date_str:
                text = soup.get_text(separator=" ", strip=True)
                ru_pattern = (
                    r"(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|"
                    r"сентября|октября|ноября|декабря|янв|фев|мар|апр|мая|июн|июл|авг|сен|окт|ноя|дек)\s+(\d{4})"
                )
                match = re.search(ru_pattern, text, re.IGNORECASE)
                if match:
                    day, month_name, year = match.groups()
                    month_num = self.MONTHS_RU.get(month_name.lower())
                    if month_num:
                        try:
                            pub_date = datetime(int(year), month_num, int(day), tzinfo=timezone.utc)
                            now = datetime.now(timezone.utc)
                            delta_days = (now - pub_date).days
                            return self._freshness_result(delta_days)
                        except ValueError:
                            pass

            if date_str:
                for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
                    try:
                        pub_date = datetime.strptime(date_str.strip(), fmt)
                        if pub_date.tzinfo is None:
                            pub_date = pub_date.replace(tzinfo=timezone.utc)
                        now = datetime.now(timezone.utc)
                        delta_days = (now - pub_date).days
                        return self._freshness_result(delta_days)
                    except ValueError:
                        continue
            return {"has_date": False, "age_days": None, "score": 50, "is_fresh": None}
        except Exception:
            return self._empty_block_result()

    def _freshness_result(self, age_days: int) -> Dict:
        score = 100 if age_days <= 30 else (80 if age_days <= 90 else (50 if age_days <= 365 else 20))
        return {"has_date": True, "age_days": age_days, "score": score, "is_fresh": age_days <= 90}

    def _analyze_conversational(self, text: str) -> Dict:
        """Оценка разговорных формулировок (для Нейро и Алисы)."""
        try:
            if not text:
                return {"ratio": 0.0, "score": 0}
            patterns = [
                r"\b(вы|вас|вам|вами)\b",
                r"\b(узнайте|посмотрите|попробуйте|сделайте|настройте|выберите)\b",
                r"\b(если вы|когда вы)\b",
                r"\b(давайте|рассмотрим|представьте)\b",
                r"\?$",
                r"\b(кстати|например|обратите внимание)\b",
            ]
            sentences = re.split(r"[.!?]+", text)
            if not sentences:
                return {"ratio": 0.0, "score": 0}
            conversational = sum(
                1 for s in sentences
                if any(re.search(p, s.strip(), re.IGNORECASE) for p in patterns)
            )
            ratio = round(conversational / len(sentences), 2)
            score = ratio * 100 if ratio <= 0.3 else 100
            return {"ratio": ratio, "score": round(score)}
        except Exception:
            return self._empty_block_result()

    def _analyze_internal_links(self, soup: BeautifulSoup, current_url: str, base_url: str) -> Dict:
        """Сбор внутренних исходящих ссылок и оценка перелинковки."""
        try:
            internal_links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                full_url = urljoin(current_url, href)
                if urlparse(full_url).netloc == urlparse(base_url).netloc:
                    internal_links.append(full_url)
            return {"internal_links_count": len(internal_links), "links": internal_links[:20]}
        except Exception:
            return {"internal_links_count": 0, "links": []}

    async def _check_broken_links(
        self, soup: BeautifulSoup, page_url: str, base_url: str
    ) -> List[Dict]:
        """Проверяет до 10 внутренних/локальных ссылок на странице."""
        broken = []
        try:
            links = soup.find_all("a", href=True)
            to_check = []
            for a in links:
                href = a["href"].strip()
                if href.startswith("#") or href.startswith("javascript:") or href.startswith("mailto:") or href.startswith("tel:"):
                    continue
                full_url = urljoin(page_url, href)
                if urlparse(full_url).netloc == urlparse(base_url).netloc:
                    to_check.append(full_url)
            to_check = list(set(to_check))[:10]
            tasks = [self._head_request(link) for link in to_check]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for link, res in zip(to_check, results):
                if isinstance(res, Exception) or (isinstance(res, int) and res >= 400):
                    status = res if isinstance(res, int) else 0
                    broken.append({"url": link, "status": status})
        except Exception:
            pass
        return broken

    async def _head_request(self, url: str) -> int:
        try:
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=3.0, follow_redirects=True) as c:
                    resp = await c.head(url)
                    return resp.status_code
            resp = await client.head(url)
            return resp.status_code
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # Вспомогательные методы подсчета баллов и уровней
    # ------------------------------------------------------------------
    def _score_basic_seo(
        self, title_len: int, desc_len: int, h1_count: int, imgs: int, imgs_alt: int
    ) -> int:
        s = 0
        if 30 <= title_len <= 70:
            s += 30
        if 100 <= desc_len <= 200:
            s += 20
        if h1_count == 1:
            s += 30
        if imgs > 0:
            s += 10
        if imgs > 0 and imgs_alt == imgs:
            s += 10
        return min(s, 100)

    def _calculate_page_score(self, page_result: Dict) -> int:
        weights = {
            "basic_seo": 0.20,
            "content_quality": 0.15,
            "mobile_friendly": 0.10,
            "structured_data": 0.15,
            "security": 0.10,
            "commercial": 0.10,
            "freshness": 0.10,
            "conversational": 0.10,
        }
        total = 0.0
        for key, w in weights.items():
            block = page_result.get(key, {})
            if isinstance(block, dict):
                total += block.get("score", 0) * w
        if len(page_result.get("broken_links", [])) == 0:
            total += 5
        return round(min(total, 100))

    def _score_to_level(self, score: int) -> str:
        if score >= 80:
            return "high"
        if score >= 50:
            return "medium"
        if score >= 25:
            return "low"
        return "critical"

    def _collect_page_problems(self, result: Dict) -> List[str]:
        problems = []
        b = result.get("basic_seo", {})
        if b.get("title_length", 0) == 0:
            problems.append("❌ Отсутствует title")
        elif b.get("title_length", 0) < 30:
            problems.append(f"⚠️ Title слишком короткий ({b['title_length']} симв.)")
        elif b.get("title_length", 0) > 70:
            problems.append(f"⚠️ Title слишком длинный ({b['title_length']} симв.)")
        if b.get("description_length", 0) == 0:
            problems.append("❌ Отсутствует meta-description")
        elif b.get("description_length", 0) < 100:
            problems.append(f"⚠️ Description короткий ({b['description_length']} симв.)")
        if b.get("h1_count", 0) == 0:
            problems.append("❌ Нет H1")
        elif b.get("h1_count", 0) > 1:
            problems.append(f"⚠️ Несколько H1 ({b['h1_count']})")

        cq = result.get("content_quality", {})
        if cq.get("nausea_level") == "high":
            problems.append(f"⚠️ Высокая тошнота (классическая: {cq.get('nausea_classic')}%)")
        if cq.get("water_ratio", 0) > 0.4:
            problems.append(f"ℹ️ Высокая доля воды ({cq['water_ratio']})")
        if cq.get("keyword_density_max", 0) > 0.05:
            problems.append(f"⚠️ Высокая плотность ключевого слова ({cq['keyword_density_max']}) – риск «Баден-Баден»")

        mob = result.get("mobile_friendly", {})
        if not mob.get("has_viewport"):
            problems.append("📱 Нет viewport для мобильных")
        sd = result.get("structured_data", {})
        if sd.get("coverage", 0) < 50:
            problems.append("🔍 Низкое покрытие микроразметкой (желательно добавить Article/BreadcrumbList)")
        sec = result.get("security", {})
        if not sec.get("is_https"):
            problems.append("🔒 Сайт не использует HTTPS")
        comm = result.get("commercial", {})
        if not any([comm.get("has_phone"), comm.get("has_email"), comm.get("has_address")]):
            problems.append("📞 Нет контактной информации")
        if not comm.get("has_yandex_business"):
            problems.append("📍 Нет ссылки на карточку Яндекс.Бизнеса")
        fresh = result.get("freshness", {})
        if fresh.get("age_days") and fresh["age_days"] > 365:
            problems.append(f"📅 Контент устарел ({fresh['age_days']} дн.)")
        conv = result.get("conversational", {})
        if conv.get("ratio", 0) < 0.1:
            problems.append("💬 Низкая разговорность – сложно попасть в Нейро/Алису")
        if result.get("broken_links"):
            problems.append(f"🔗 Обнаружены битые ссылки ({len(result['broken_links'])})")
        return problems

    def _page_recommendations(self, result: Dict) -> List[str]:
        recs = []
        if result.get("basic_seo", {}).get("score", 0) < 60:
            recs.append("Доработайте title, description и заголовки для улучшения базового SEO.")
        if result.get("content_quality", {}).get("score", 0) < 60:
            recs.append("Снизьте тошноту и долю «воды» в тексте, избегайте переоптимизации.")
        if result.get("mobile_friendly", {}).get("score", 0) < 50:
            recs.append("Обеспечьте адаптацию под мобильные устройства: добавьте viewport и медиа-запросы.")
        if result.get("structured_data", {}).get("coverage", 0) < 80:
            recs.append("Разметьте страницу с помощью Schema.org (Article, BreadcrumbList, FAQPage).")
        if not result.get("security", {}).get("is_https"):
            recs.append("Переведите сайт на HTTPS и настройте заголовки безопасности.")
        if result.get("commercial", {}).get("score", 0) < 50:
            recs.append("Укажите контакты, реквизиты и ссылку на Яндекс.Бизнес для укрепления доверия.")
        age_days = (result.get("freshness", {}) or {}).get("age_days")
        if age_days is not None and age_days > 365:
            recs.append("Обновите устаревший контент, чтобы повысить актуальность в глазах поиска.")
        if result.get("conversational", {}).get("score", 0) < 30:
            recs.append("Добавьте разговорные вопросы и ответы для улучшения видимости в голосовых помощниках.")
        return recs[:5]

    # ------------------------------------------------------------------
    # Агрегация статистики по всем страницам
    # ------------------------------------------------------------------
    def _calculate_site_statistics(self, pages: List[Dict]) -> Dict:
        stats = self._empty_statistics()
        valid = [p for p in pages if p.get("status_code") == 200]
        if not valid:
            stats["pages_with_errors"] = len(pages)
            return stats

        n = len(valid)
        title_lengths = [p["basic_seo"]["title_length"] for p in valid]
        desc_lengths = [p["basic_seo"]["description_length"] for p in valid]
        stats["avg_title_length"] = round(sum(title_lengths) / n, 1)
        stats["avg_description_length"] = round(sum(desc_lengths) / n, 1)
        stats["pages_without_title"] = sum(1 for p in valid if p["basic_seo"]["title_length"] == 0)
        stats["pages_without_description"] = sum(1 for p in valid if p["basic_seo"]["description_length"] == 0)
        stats["pages_without_h1"] = sum(1 for p in valid if p["basic_seo"]["h1_count"] == 0)
        stats["pages_with_multiple_h1"] = sum(1 for p in valid if p["basic_seo"]["h1_count"] > 1)
        stats["avg_h2_count"] = round(sum(p["basic_seo"]["h2_count"] for p in valid) / n, 1)
        stats["avg_word_count"] = round(sum(p["basic_seo"]["word_count"] for p in valid) / n, 1)
        stats["avg_load_time"] = round(sum(p["load_time"] for p in valid) / n, 2)
        stats["slow_pages"] = sum(1 for p in valid if p["load_time"] > 3)

        stats["total_images"] = sum(p["basic_seo"]["images_count"] for p in valid)
        stats["images_without_alt"] = sum(
            p["basic_seo"]["images_count"] - p["basic_seo"]["images_with_alt"] for p in valid
        )

        stats["total_broken_links"] = sum(len(p.get("broken_links", [])) for p in valid)

        nausea_vals = [p["content_quality"]["nausea_classic"] for p in valid]
        stats["avg_nausea_classic"] = round(sum(nausea_vals) / n, 2)
        stats["pages_with_high_nausea"] = sum(1 for p in valid if p["content_quality"]["nausea_level"] == "high")

        stats["avg_structured_data_coverage"] = round(
            sum(p["structured_data"]["coverage"] for p in valid) / n, 1
        )

        stats["pages_with_errors"] = len(pages) - n
        stats["scores"] = [p["score"] for p in valid]
        stats["avg_score"] = round(sum(stats["scores"]) / n, 1)
        return stats

    def _empty_statistics(self) -> Dict:
        return {
            "avg_title_length": 0,
            "avg_description_length": 0,
            "pages_without_title": 0,
            "pages_without_description": 0,
            "pages_without_h1": 0,
            "pages_with_multiple_h1": 0,
            "avg_h2_count": 0,
            "avg_word_count": 0,
            "avg_load_time": 0,
            "slow_pages": 0,
            "total_images": 0,
            "images_without_alt": 0,
            "total_broken_links": 0,
            "avg_nausea_classic": 0.0,
            "pages_with_high_nausea": 0,
            "avg_structured_data_coverage": 0.0,
            "pages_with_errors": 0,
            "avg_score": 0,
        }

    def _empty_block_result(self) -> Dict:
        return {"score": 0}

    def _empty_page_result(self, url: str) -> Dict:
        return {
            "url": url,
            "status_code": 0,
            "load_time": 0.0,
            "error": None,
            "basic_seo": {},
            "content_quality": {},
            "mobile_friendly": {},
            "structured_data": {},
            "security": {},
            "commercial": {},
            "freshness": {},
            "conversational": {},
            "internal_links": {},
            "broken_links": [],
            "score": 0,
            "level": "critical",
            "problems": [],
            "recommendations": [],
        }