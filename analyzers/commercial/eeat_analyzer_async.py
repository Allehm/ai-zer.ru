#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class EEATAnalyzer(BaseAnalyzer):
    """
    Асинхронный анализатор E-E-A-T (Опыт, Экспертиза, Авторитет, Доверие)
    с акцентом на требования Яндекса 2026+:
    - Нейро и Алиса (микроразметка, разговорные формулировки)
    - Коммерческие факторы (ИНН, карточка Яндекс.Бизнеса)
    - Свежесть контента
    - Защита от переоптимизации («Баден-Баден»)
    """

    MONTHS_RU = {
        "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
        "мая": 5, "июня": 6, "июля": 7, "августа": 8,
        "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
        "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "июн": 6,
        "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
    }

    def __init__(
        self,
        headers: dict | None = None,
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

    async def analyze(self, url: str) -> dict:
        result = {
            "success": True,
            "url": url,
            "score": 0,
            "level": "critical",
            "authors": {},
            "expertise": {},
            "trust": {},
            "social_proof": {},
            "freshness": {},
            "commercial_signals": {},
            "overoptimization_risk": {},
            "conversational_score": 0.0,
            "recommendations": [],
        }

        try:
            html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            soup = BeautifulSoup(html, "lxml")
            base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
            body_text = self._extract_body_text(soup)

            result["authors"] = self._check_authors(soup, base_url, body_text)
            result["expertise"] = self._check_expertise(soup, body_text)
            result["trust"] = self._check_trust(soup, url, body_text)
            result["social_proof"] = self._check_social_proof(soup, body_text)
            result["freshness"] = self._check_freshness(soup)
            result["commercial_signals"] = self._check_commercial_signals(soup, body_text)
            result["overoptimization_risk"] = self._check_overoptimization(body_text)
            result["conversational_score"] = self._calculate_conversational(body_text)

            score = self._calculate_total_score(result)
            result["score"] = score
            result["level"] = self._get_level(score)
            result["recommendations"] = self._generate_recommendations(result)
            result["robots_txt_allowed"] = await self._check_robots_txt(base_url, url)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ------------------------------------------------------------------
    # Утилиты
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
                    active_yandex = agent in ("yandex", "*")
                if active_yandex and line.startswith("disallow:"):
                    path = line.split(":", 1)[1].strip()
                    if path and page_url.endswith(path):
                        return False
            return True
        except Exception:
            return None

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

    def _get_level(self, score: int) -> str:
        if score >= 80:
            return "high"
        elif score >= 50:
            return "medium"
        elif score >= 25:
            return "low"
        return "critical"

    # ------------------------------------------------------------------
    # 1. Авторы
    # ------------------------------------------------------------------
    def _check_authors(self, soup: BeautifulSoup, base_url: str, text: str) -> dict:
        result = {
            "has_author": False, "author_name": None, "author_url": None,
            "author_bio": False, "author_photo": False,
            "author_position": False, "author_experience": False,
            "external_profiles": [], "score": 0,
        }

        try:
            scripts = soup.find_all("script", type="application/ld+json")
            for script in scripts:
                if script.string:
                    try:
                        data = json.loads(script.string)
                        items = data if isinstance(data, list) else [data]
                        for item in items:
                            if isinstance(item, dict):
                                if item.get("@type") == "Person":
                                    result["has_author"] = True
                                    result["author_name"] = item.get("name")
                                    result["author_url"] = item.get("url")
                                elif item.get("@type") in ("Article", "BlogPosting"):
                                    author_data = item.get("author")
                                    if isinstance(author_data, dict):
                                        result["has_author"] = True
                                        result["author_name"] = author_data.get("name")
                                        result["author_url"] = author_data.get("url")
                    except (json.JSONDecodeError, ValueError, KeyError):
                        continue

            if not result["has_author"]:
                meta_author = soup.find("meta", attrs={"name": "author"})
                if meta_author and meta_author.get("content"):
                    result["has_author"] = True
                    result["author_name"] = meta_author["content"]
                else:
                    author_link = soup.find("a", rel="author")
                    if author_link:
                        result["has_author"] = True
                        result["author_name"] = author_link.text.strip()
                        result["author_url"] = urljoin(base_url, author_link.get("href", ""))

            author_blocks = soup.find_all(class_=re.compile(r"author|byline|writer", re.I))
            for block in author_blocks:
                if not result["author_name"]:
                    name_tag = block.find(["span", "div", "a"])
                    if name_tag:
                        result["author_name"] = name_tag.get_text(strip=True)
                        result["has_author"] = True
                if block.find("img"):
                    result["author_photo"] = True
                if len(block.get_text(strip=True)) > 100:
                    result["author_bio"] = True

            if re.search(r"(эксперт|специалист|профессионал|руководитель|основатель)", text, re.I):
                result["author_position"] = True
            if re.search(r"(опыт\s+работы|\d{1,2}\s+(год|лет|месяц)\.?\s+в\s+|стаж\s+работы)", text, re.I):
                result["author_experience"] = True

            ext_links = soup.find_all("a", href=True)
            for link in ext_links:
                href = link["href"]
                if any(d in href for d in ["vc.ru", "tenchat.ru", "dzen.ru", "habr.com"]):
                    result["external_profiles"].append(href)
            result["external_profiles"] = list(set(result["external_profiles"]))

            score = 0
            if result["has_author"]:
                score += 25
            if result["author_photo"]:
                score += 15
            if result["author_bio"]:
                score += 20
            if result["author_position"]:
                score += 20
            if result["author_experience"]:
                score += 20
            result["score"] = min(score, 100)

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 2. Экспертиза
    # ------------------------------------------------------------------
    def _check_expertise(self, soup: BeautifulSoup, text: str) -> dict:
        result = {
            "has_citations": False, "has_external_links": False,
            "has_statistics": False, "has_case_studies": False,
            "has_professional_terms": False, "professional_term_density": 0.0,
            "citations_count": 0, "external_links_count": 0, "score": 0,
        }

        try:
            all_links = soup.find_all("a", href=True)
            external_links = [l for l in all_links if l["href"].startswith("http")]
            result["external_links_count"] = len(external_links)
            result["has_external_links"] = len(external_links) > 0

            citations = re.findall(r"«[^»]+»|\"[^\"]+\"|\([^)]{10,}\)|\[[^\]]+\]", text)
            result["citations_count"] = len(citations)
            result["has_citations"] = len(citations) >= 3

            if re.search(r"\d+%|\d+\s*тыс|\d+\s*млн|\d+\s*раз|средн(ий|ее)|более\s+\d+", text):
                result["has_statistics"] = True

            if re.search(r"(кейс|пример|успешный\s+проект|результат\s+(клиента|внедрения))", text, re.I):
                result["has_case_studies"] = True

            prof_terms = [
                "исследование", "анализ", "методология", "эксперимент", "показатель",
                "конверсия", "трафик", "ранжирование", "индексация", "алгоритм",
            ]
            text_lower = text.lower()
            found_terms = [t for t in prof_terms if t in text_lower]
            if found_terms:
                result["has_professional_terms"] = True

            words = re.findall(r"[а-яёa-z]+", text_lower)
            total_words = len(words) if words else 1
            term_count = sum(1 for w in words if w in prof_terms)
            result["professional_term_density"] = round(term_count / total_words, 4)

            score = 0
            if result["has_external_links"]:
                score += 20
            if result["has_citations"]:
                score += 20
            if result["has_statistics"]:
                score += 20
            if result["has_case_studies"]:
                score += 20
            if result["has_professional_terms"]:
                if result["professional_term_density"] > 0.08:
                    score += 10
                else:
                    score += 20
            result["score"] = min(score, 100)

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 3. Доверие
    # ------------------------------------------------------------------
    def _check_trust(self, soup: BeautifulSoup, url: str, text: str) -> dict:
        result = {
            "has_contacts": False, "has_phone": False, "has_email": False,
            "has_address": False, "has_about": False, "has_privacy_policy": False,
            "has_offer": False, "has_certificates": False,
            "has_tax_id": False, "has_ogrn": False,
            "has_yandex_business": False, "has_organization_schema": False,
            "score": 0,
        }

        try:
            text_lower = text.lower()
            if re.search(r"тел|телефон|\+7|8\s*\(?\d{3}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}", text_lower):
                result["has_phone"] = True
            if re.search(r"email|e-mail|@[\w\.-]+\.[a-z]{2,}", text_lower):
                result["has_email"] = True
            if re.search(r"адрес|г\.|ул\.|просп\.|шоссе|офис\s+\d+", text_lower):
                result["has_address"] = True
            result["has_contacts"] = result["has_phone"] or result["has_email"] or result["has_address"]

            result["has_about"] = bool(soup.find("a", href=re.compile(r"/about|/o-kompanii|/company", re.I)))
            result["has_privacy_policy"] = bool(soup.find("a", href=re.compile(r"/privacy|/policy|/confidential", re.I)))
            result["has_offer"] = bool(soup.find("a", href=re.compile(r"/offer|/oferta|/public", re.I)))

            if re.search(r"(сертификат|лицензия|свидетельство|сро|iso|аккредитация)", text_lower):
                result["has_certificates"] = True
            if re.search(r"ИНН\s*\d{10,12}", text):
                result["has_tax_id"] = True
            if re.search(r"ОГРН\s*\d{13}", text):
                result["has_ogrn"] = True

            business_link = soup.find("a", href=re.compile(r"yandex\.ru/maps/org/"))
            if business_link:
                result["has_yandex_business"] = True

            scripts = soup.find_all("script", type="application/ld+json")
            for script in scripts:
                if script.string:
                    try:
                        data = json.loads(script.string)
                        items = data if isinstance(data, list) else [data]
                        for item in items:
                            if isinstance(item, dict) and item.get("@type") == "Organization":
                                result["has_organization_schema"] = True
                                break
                    except (json.JSONDecodeError, ValueError):
                        continue

            score = 0
            if result["has_contacts"]:
                score += 20
            if result["has_about"]:
                score += 10
            if result["has_privacy_policy"]:
                score += 10
            if result["has_offer"]:
                score += 10
            if result["has_certificates"]:
                score += 15
            if result["has_tax_id"] or result["has_ogrn"]:
                score += 15
            if result["has_yandex_business"]:
                score += 10
            if result["has_organization_schema"]:
                score += 10
            result["score"] = min(score, 100)

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 4. Социальное доказательство
    # ------------------------------------------------------------------
    def _check_social_proof(self, soup: BeautifulSoup, text: str) -> dict:
        result = {
            "has_reviews": False, "has_rating": False,
            "has_testimonials": False, "has_clients": False,
            "has_social_links": False, "has_yandex_reviews_widget": False,
            "aggregate_rating_value": None, "score": 0,
        }

        try:
            text_lower = text.lower()
            if re.search(r"отзыв|рекоменд|благодар", text_lower):
                result["has_reviews"] = True
            if re.search(r"рейтинг|оценк|звезд|5/5|4\.[5-9]", text_lower):
                result["has_rating"] = True

            if soup.find("iframe", src=re.compile(r"yandex\.ru/maps-reviews-widget")):
                result["has_yandex_reviews_widget"] = True
                result["has_reviews"] = True

            if re.search(r"(кейс|история успеха|результат клиента|нам доверяют)", text_lower):
                result["has_testimonials"] = True

            if re.search(r"(клиент|партнер|сотрудничаем|более\s+\d+\s+(клиентов|компаний))", text_lower):
                result["has_clients"] = True

            social_links = soup.find_all("a", href=re.compile(r"vk\.com|t\.me|wa\.me|ok\.ru|youtube\.com|dzen\.ru", re.I))
            result["has_social_links"] = len(social_links) > 0

            scripts = soup.find_all("script", type="application/ld+json")
            for script in scripts:
                if script.string:
                    try:
                        data = json.loads(script.string)
                        items = data if isinstance(data, list) else [data]
                        for item in items:
                            if isinstance(item, dict):
                                rating = None
                                if item.get("@type") == "AggregateRating":
                                    rating = item.get("ratingValue")
                                elif "aggregateRating" in item:
                                    rating = item["aggregateRating"].get("ratingValue")
                                if rating:
                                    result["aggregate_rating_value"] = float(rating)
                                    result["has_rating"] = True
                    except (json.JSONDecodeError, ValueError):
                        continue

            score = 0
            if result["has_reviews"]:
                score += 25
            if result["has_rating"]:
                score += 20
            if result["has_testimonials"]:
                score += 20
            if result["has_clients"]:
                score += 20
            if result["has_social_links"]:
                score += 15
            if result["has_yandex_reviews_widget"]:
                score += 10
            result["score"] = min(score, 100)

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 5. Свежесть
    # ------------------------------------------------------------------
    def _check_freshness(self, soup: BeautifulSoup) -> dict:
        result = {"has_date": False, "age_days": None, "is_fresh": None, "score": 100}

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
                            result["age_days"] = max(0, (now - pub_date).days)
                            result["has_date"] = True
                        except ValueError:
                            pass

            if date_str and not result["has_date"]:
                for fmt in ["%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"]:
                    try:
                        pub_date = datetime.strptime(date_str.strip(), fmt)
                        if pub_date.tzinfo is None:
                            pub_date = pub_date.replace(tzinfo=timezone.utc)
                        now = datetime.now(timezone.utc)
                        result["age_days"] = max(0, (now - pub_date).days)
                        result["has_date"] = True
                        break
                    except ValueError:
                        continue

            if result["has_date"]:
                if result["age_days"] <= 30:
                    result["score"] = 100
                    result["is_fresh"] = True
                elif result["age_days"] <= 90:
                    result["score"] = 80
                    result["is_fresh"] = True
                elif result["age_days"] <= 365:
                    result["score"] = 50
                    result["is_fresh"] = False
                else:
                    result["score"] = 20
                    result["is_fresh"] = False
            else:
                result["score"] = 50

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 6. Коммерческие сигналы
    # ------------------------------------------------------------------
    def _check_commercial_signals(self, soup: BeautifulSoup, text: str) -> dict:
        result = {
            "has_prices": False,
            "has_delivery_info": False,
            "has_warranty": False,
            "has_requisites": False,
            "score": 0,
        }

        try:
            text_lower = text.lower()
            if re.search(r"цена|стоимость|от\s+\d+\s*(руб|₽|\$)", text_lower):
                result["has_prices"] = True
            if re.search(r"доставка|самовывоз|курьер|пункт\s+выдачи", text_lower):
                result["has_delivery_info"] = True
            if re.search(r"гарантия|возврат|обмен|возврат\s+товара", text_lower):
                result["has_warranty"] = True
            if re.search(r"инн\s*\d{10,12}|огрн\s*\d{13}", text_lower):
                result["has_requisites"] = True

            score = sum([
                25 if result["has_prices"] else 0,
                25 if result["has_delivery_info"] else 0,
                25 if result["has_warranty"] else 0,
                25 if result["has_requisites"] else 0,
            ])
            result["score"] = min(score, 100)

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 7. Переоптимизация
    # ------------------------------------------------------------------
    def _check_overoptimization(self, text: str) -> dict:
        result = {"keyword_density": 0.0, "risk_level": "low", "score": 100}

        try:
            words = re.findall(r"[а-яёa-z]+", text.lower())
            total = len(words) if words else 1
            freq = {}
            for w in words:
                if len(w) >= 3:
                    freq[w] = freq.get(w, 0) + 1

            if freq:
                max_density = max(count / total for count in freq.values())
                result["keyword_density"] = round(max_density, 4)

            if result["keyword_density"] > 0.05:
                result["risk_level"] = "high"
                result["score"] = 20
            elif result["keyword_density"] > 0.03:
                result["risk_level"] = "medium"
                result["score"] = 50
            elif result["keyword_density"] > 0.02:
                result["risk_level"] = "elevated"
                result["score"] = 80

        except Exception as e:
            result["error"] = str(e)

        return result

    # ------------------------------------------------------------------
    # 8. Разговорные формулировки
    # ------------------------------------------------------------------
    def _calculate_conversational(self, text: str) -> float:
        if not text:
            return 0.0

        conversational_patterns = [
            r"\b(вы|вас|вам|вами)\b",
            r"\b(узнайте|посмотрите|попробуйте|сделайте|настройте|выберите)\b",
            r"\b(если вы|когда вы)\b",
            r"\b(давайте|рассмотрим|представьте)\b",
            r"\?$",
            r"\b(кстати|например|обратите внимание)\b",
        ]

        sentences = re.split(r"[.!?]+", text)
        if not sentences:
            return 0.0

        conversational_count = 0
        for sentence in sentences:
            for pattern in conversational_patterns:
                if re.search(pattern, sentence.strip(), re.IGNORECASE):
                    conversational_count += 1
                    break

        return round(conversational_count / len(sentences), 2)

    # ------------------------------------------------------------------
    # Итоговый балл
    # ------------------------------------------------------------------
    def _calculate_total_score(self, result: dict) -> int:
        weights = {
            "authors": 0.25,
            "expertise": 0.20,
            "trust": 0.25,
            "social_proof": 0.10,
            "freshness": 0.10,
            "commercial_signals": 0.05,
            "overoptimization_risk": 0.05,
        }

        total = 0.0
        for key, weight in weights.items():
            sub = result.get(key, {})
            if isinstance(sub, dict):
                total += sub.get("score", 0) * weight

        conv = result.get("conversational_score", 0)
        total += min(conv, 0.3) * (5 / 0.3)

        return round(min(total, 100))

    # ------------------------------------------------------------------
    # Рекомендации
    # ------------------------------------------------------------------
    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []

        authors = result.get("authors", {})
        if not authors.get("has_author"):
            recs.append("Добавьте информацию об авторе: имя, должность, фото.")
        if not authors.get("author_bio"):
            recs.append("Добавьте биографию автора (образование, опыт).")

        expertise = result.get("expertise", {})
        if not expertise.get("has_external_links"):
            recs.append("Добавьте ссылки на авторитетные источники.")
        if not expertise.get("has_statistics"):
            recs.append("Используйте статистику, цифры, проценты.")

        trust = result.get("trust", {})
        commercial = result.get("commercial_signals", {})
        if not trust.get("has_contacts"):
            recs.append("Разместите контактную информацию.")
        if not trust.get("has_privacy_policy"):
            recs.append("Добавьте политику конфиденциальности.")
        if not trust.get("has_offer"):
            recs.append("Опубликуйте публичную оферту.")
        if not trust.get("has_tax_id") and not trust.get("has_ogrn"):
            recs.append("Укажите ИНН и ОГРН организации.")
        if not trust.get("has_yandex_business"):
            recs.append("Добавьте ссылку на Яндекс.Бизнес.")
        if not commercial.get("has_prices"):
            recs.append("Укажите цены или стоимость услуг.")

        social = result.get("social_proof", {})
        if not social.get("has_reviews"):
            recs.append("Добавьте блок с отзывами клиентов.")

        freshness = result.get("freshness", {})
        if freshness.get("age_days") is not None and freshness["age_days"] > 365:
            recs.append(f"Контент устарел ({freshness['age_days']} дн.). Обновите информацию.")

        overopt = result.get("overoptimization_risk", {})
        if overopt.get("risk_level") in ("high", "medium"):
            recs.append("Текст имеет признаки переоптимизации.")

        if result.get("conversational_score", 0) < 0.15:
            recs.append("Добавьте разговорные формулировки.")

        return recs[:15]

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "error",
            "authors": {"score": 0},
            "expertise": {"score": 0},
            "trust": {"score": 0},
            "social_proof": {"score": 0},
            "freshness": {"score": 0},
            "commercial_signals": {"score": 0},
            "overoptimization_risk": {"score": 0},
            "conversational_score": 0.0,
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }