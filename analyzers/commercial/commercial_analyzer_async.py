#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import json
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class CommercialAnalyzer(BaseAnalyzer):
    """
    Асинхронный анализатор коммерческих факторов для Яндекса 2026+.
    Проверяет:
      - Реквизиты (ИНН, ОГРН, КПП, юридический адрес, БИК, расчётный счёт)
      - Контакты (телефон, email, физический адрес, схема проезда, время работы, мессенджеры)
      - Цены и условия оплаты (наличие, валюта, способы оплаты, разметка Schema.org)
      - Доставка и гарантии (условия, возврат, сроки, самовывоз)
      - Яндекс.Бизнес (ссылка на карточку, виджет отзывов, отзовики)
      - Элементы доверия (сертификаты, портфолио, партнёры, СМИ, реальные фото)
      - Юридические страницы («О компании», «Контакты», «Политика», «Оферта»)
      - Микроразметка коммерческих типов (Organization, LocalBusiness, Product, AggregateRating)
      - Турбо-страницы Яндекса
      - Агрегированные ошибки по всем блокам
    """

    COMMERCIAL_WEIGHTS = {
        "requisites": 0.20,
        "contacts": 0.15,
        "pricing": 0.15,
        "delivery_warranty": 0.15,
        "yandex_business": 0.15,
        "trust_elements": 0.10,
        "legal_pages": 0.10,
    }

    PATTERNS = {
        "inn": re.compile(r"ИНН\s*[:;]?\s*(\d{10}|\d{12})", re.IGNORECASE),
        "ogrn": re.compile(r"ОГРН(?:ИП)?\s*[:;]?\s*(\d{13}|\d{15})", re.IGNORECASE),
        "kpp": re.compile(r"КПП\s*[:;]?\s*(\d{9})", re.IGNORECASE),
        "bik": re.compile(r"БИК\s*[:;]?\s*(\d{9})", re.IGNORECASE),
        "account": re.compile(
            r"(?:расч[её]тный|р/с)\s*(?:сч[её]т)?\s*[:;]?\s*(\d{20})", re.IGNORECASE
        ),
        "legal_address": re.compile(
            r"(?:юридический|фактический|почтовый)\s*адрес\s*[:;]?\s*"
            r"((?:\d{6},?\s*)?(?:г\.|город|ул\.|улица|пр\.|проспект|д\.|дом).+?)(?:\.|$)",
            re.IGNORECASE,
        ),
        "phone": re.compile(
            r"(?:\+7|8)\s*\(?\d{3,5}\)?[\s-]?\d{1,3}[\s-]?\d{2}[\s-]?\d{2}"
        ),
        "email": re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.IGNORECASE),
        "work_hours": re.compile(
            r"(?:режим\s*работы|график\s*работы|часы\s*работы|время\s*работы|мы\s*работаем)\s*[:;]?\s*"
            r"(.+?)(?:\.|$)",
            re.IGNORECASE,
        ),
    }

    DEFAULT_REVIEW_PLATFORMS = [
        "yandex.ru/maps", "2gis.ru", "irecommend.ru", "otzovik.ru",
        "zoon.ru", "yell.ru", "pravda-sotrudnikov.ru",
    ]

    DEFAULT_PAYMENT_METHODS = [
        "visa", "mastercard", "мир", "сбп", "юmoney", "яндекс.деньги",
        "qiwi", "webmoney", "наличными", "картой", "рассрочка", "кредит",
    ]

    DEFAULT_DELIVERY_METHODS = [
        "доставка", "самовывоз", "пункт выдачи", "почта", "сдэк",
        "boxberry", "dhl", "курьер", "транспортная компания", "собственный склад",
    ]

    def __init__(
        self,
        headers: dict | None = None,
        review_platforms: list[str] | None = None,
        payment_methods: list[str] | None = None,
        delivery_methods: list[str] | None = None,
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
        self.review_platforms = review_platforms or self.DEFAULT_REVIEW_PLATFORMS
        self.payment_methods = payment_methods or self.DEFAULT_PAYMENT_METHODS
        self.delivery_methods = delivery_methods or self.DEFAULT_DELIVERY_METHODS

    async def analyze(self, url: str) -> dict:
        result = {
            "success": True,
            "url": url,
            "score": 0,
            "level": "low",
            "requisites": {},
            "contacts": {},
            "pricing": {},
            "delivery_warranty": {},
            "yandex_business": {},
            "trust_elements": {},
            "legal_pages": {},
            "schema_org_commercial": {},
            "turbo_pages": {},
            "robots_txt_allowed": None,
            "errors": [],
            "recommendations": [],
        }

        try:
            base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
            result["robots_txt_allowed"] = await self._check_robots_txt(base_url, url)

            html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            soup = BeautifulSoup(html, "lxml")
            body_text = soup.get_text(separator=" ", strip=True)
            json_ld_items = self._extract_json_ld(soup)

            result["requisites"] = self._analyze_requisites(body_text)
            result["contacts"] = self._analyze_contacts(soup, body_text)
            result["pricing"] = self._analyze_pricing(soup, body_text, json_ld_items)
            result["delivery_warranty"] = self._analyze_delivery_warranty(body_text)
            result["yandex_business"] = self._analyze_yandex_business(soup, body_text)
            result["trust_elements"] = self._analyze_trust_elements(soup, body_text)
            result["legal_pages"] = self._analyze_legal_pages(soup)
            result["schema_org_commercial"] = self._analyze_schema_commercial(json_ld_items)
            result["turbo_pages"] = self._analyze_turbo_pages(soup)

            for block_name in [
                "requisites", "contacts", "pricing", "delivery_warranty",
                "yandex_business", "trust_elements", "legal_pages",
                "schema_org_commercial", "turbo_pages",
            ]:
                block_errors = result[block_name].get("errors", [])
                for err in block_errors:
                    result["errors"].append(f"{block_name}: {err}")

            score = self._calculate_score(result)
            result["score"] = score
            result["level"] = "high" if score >= 80 else "medium" if score >= 50 else "low"
            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ==================================================================
    # Загрузка, robots.txt, JSON-LD
    # ==================================================================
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

    def _extract_json_ld(self, soup: BeautifulSoup) -> list[dict]:
        items = []
        try:
            scripts = soup.find_all("script", type="application/ld+json")
            for script in scripts:
                if not script.string:
                    continue
                try:
                    data = json.loads(script.string)
                    if isinstance(data, dict) and "@graph" in data:
                        graph = data["@graph"]
                        items.extend(graph if isinstance(graph, list) else [graph])
                    elif isinstance(data, list):
                        items.extend(data)
                    elif isinstance(data, dict):
                        items.append(data)
                except (json.JSONDecodeError, ValueError):
                    continue
        except Exception:
            pass
        return items

    # ==================================================================
    # 1. Реквизиты
    # ==================================================================
    def _analyze_requisites(self, text: str) -> dict:
        result = {
            "has_inn": False, "inn_value": None,
            "has_ogrn": False, "ogrn_value": None,
            "has_kpp": False, "kpp_value": None,
            "has_bik": False, "bik_value": None,
            "has_account": False, "account_value": None,
            "has_legal_address": False, "legal_address_value": None,
            "score": 0, "errors": [],
        }

        try:
            inn_match = self.PATTERNS["inn"].search(text)
            if inn_match:
                result["has_inn"] = True
                result["inn_value"] = inn_match.group(1)

            ogrn_match = self.PATTERNS["ogrn"].search(text)
            if ogrn_match:
                result["has_ogrn"] = True
                result["ogrn_value"] = ogrn_match.group(1)

            kpp_match = self.PATTERNS["kpp"].search(text)
            if kpp_match:
                result["has_kpp"] = True
                result["kpp_value"] = kpp_match.group(1)

            bik_match = self.PATTERNS["bik"].search(text)
            if bik_match:
                result["has_bik"] = True
                result["bik_value"] = bik_match.group(1)

            account_match = self.PATTERNS["account"].search(text)
            if account_match:
                result["has_account"] = True
                result["account_value"] = account_match.group(1)

            addr_match = self.PATTERNS["legal_address"].search(text)
            if addr_match:
                result["has_legal_address"] = True
                result["legal_address_value"] = addr_match.group(1).strip()[:200]

            score = 0
            if result["has_inn"]:
                score += 30
            if result["has_ogrn"]:
                score += 30
            if result["has_kpp"]:
                score += 10
            if result["has_legal_address"]:
                score += 20
            if result["has_bik"] or result["has_account"]:
                score += 10
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 2. Контакты
    # ==================================================================
    def _analyze_contacts(self, soup: BeautifulSoup, text: str) -> dict:
        result = {
            "has_phone": False, "phone_count": 0,
            "has_email": False, "email_count": 0,
            "has_physical_address": False,
            "has_map": False,
            "has_work_hours": False, "work_hours_value": None,
            "has_messengers": False,
            "has_callback": False,
            "score": 0, "errors": [],
        }

        try:
            phones = self.PATTERNS["phone"].findall(text)
            tel_links = soup.find_all("a", href=re.compile(r"^tel:"))
            result["has_phone"] = len(phones) > 0 or len(tel_links) > 0
            result["phone_count"] = max(len(phones), len(tel_links))

            emails = self.PATTERNS["email"].findall(text)
            mailto_links = soup.find_all("a", href=re.compile(r"^mailto:"))
            result["has_email"] = len(emails) > 0 or len(mailto_links) > 0
            result["email_count"] = max(len(emails), len(mailto_links))

            address_patterns = [
                r"(?:адрес|находимся|расположен[ыа]|офис)\s*[:;]?\s*(?:г\.|город|ул\.|улица|пр\.|проспект|д\.|дом|офис|к\.\d)",
                r"\d{6},?\s*(?:г\.|город|ул\.|улица|пр\.|проспект)",
            ]
            for pattern in address_patterns:
                if re.search(pattern, text, re.IGNORECASE):
                    result["has_physical_address"] = True
                    break

            map_indicators = [
                soup.find("iframe", src=re.compile(r"yandex\.ru/maps|2gis\.ru|google\.com/maps")),
                soup.find("a", href=re.compile(r"yandex\.ru/maps|2gis\.ru|google\.com/maps")),
                soup.find("div", class_=re.compile(r"map|yandex-map|ymap", re.I)),
                soup.find("script", src=re.compile(r"api-maps\.yandex\.ru|maps\.googleapis")),
            ]
            result["has_map"] = any(map_indicators)

            hours_match = self.PATTERNS["work_hours"].search(text)
            if hours_match:
                result["has_work_hours"] = True
                result["work_hours_value"] = hours_match.group(1).strip()[:100]

            messenger_patterns = [
                r"(?:telegram|whatsapp|viber|ватсап|вайбер|телеграм)",
                r"t\.me/", r"wa\.me/", r"vk\.com/",
            ]
            result["has_messengers"] = any(re.search(p, text, re.IGNORECASE) for p in messenger_patterns)

            callback_indicators = [
                soup.find(class_=re.compile(r"callback|call-back|обратный", re.I)),
                soup.find("button", string=re.compile(r"заказать\s*звонок|обратный\s*звонок|перезвон", re.I)),
            ]
            result["has_callback"] = any(callback_indicators)

            score = 0
            if result["has_phone"]:
                score += 30
            if result["has_email"]:
                score += 15
            if result["has_physical_address"]:
                score += 25
            if result["has_map"]:
                score += 10
            if result["has_work_hours"]:
                score += 10
            if result["has_messengers"]:
                score += 5
            if result["has_callback"]:
                score += 5
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 3. Цены и оплата
    # ==================================================================
    def _analyze_pricing(self, soup: BeautifulSoup, text: str, json_ld_items: list[dict]) -> dict:
        result = {
            "has_prices": False,
            "has_currency": False,
            "has_payment_methods": False,
            "payment_methods_found": [],
            "has_price_schema": False,
            "price_schema_valid": False,
            "has_cta_button": False,
            "score": 0,
            "errors": [],
        }

        try:
            price_patterns = [
                r"\d{1,3}(?:\s?\d{3})*\s*(?:руб|₽|\$|€|р\.)",
                r"(?:цена|стоимость|прайс|тариф)\s*[:;]?\s*\d+",
                r"от\s+\d{1,3}(?:\s?\d{3})*\s*(?:руб|₽)",
                r"\d{1,3}(?:\s?\d{3})*\s*(?:руб|₽)\s*(?:/|за)\s*(?:шт|мес|час|день|нед|год)",
            ]
            result["has_prices"] = any(re.search(p, text, re.IGNORECASE) for p in price_patterns)
            result["has_currency"] = bool(re.search(r"(?:руб|₽|\$|€|р\.)", text))

            payment_found = [m for m in self.payment_methods if re.search(m, text, re.IGNORECASE)]
            result["has_payment_methods"] = len(payment_found) > 0
            result["payment_methods_found"] = payment_found

            for item in json_ld_items:
                if not isinstance(item, dict):
                    continue
                item_type = item.get("@type", "")
                if item_type == "Product":
                    result["has_price_schema"] = True
                    offers = item.get("offers", {})
                    if isinstance(offers, dict) and "price" in offers:
                        result["price_schema_valid"] = True
                    elif isinstance(offers, list):
                        for offer in offers:
                            if isinstance(offer, dict) and "price" in offer:
                                result["price_schema_valid"] = True
                                break
                elif item_type == "Offer" and "price" in item:
                    result["has_price_schema"] = True
                    result["price_schema_valid"] = True

            cta_patterns = [
                soup.find("button", string=re.compile(r"купить|заказать|оформить|в корзину|забронировать", re.I)),
                soup.find("a", string=re.compile(r"купить|заказать|оформить|в корзину|забронировать", re.I)),
                soup.find(class_=re.compile(r"buy|order|cart|btn-buy|btn-order", re.I)),
            ]
            result["has_cta_button"] = any(cta_patterns)

            score = 0
            if result["has_prices"]:
                score += 30
            if result["has_currency"]:
                score += 10
            if result["has_payment_methods"]:
                score += 15
            if result["has_price_schema"]:
                score += 15
            if result["price_schema_valid"]:
                score += 15
            if result["has_cta_button"]:
                score += 15
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 4. Доставка и гарантии
    # ==================================================================
    def _analyze_delivery_warranty(self, text: str) -> dict:
        result = {
            "has_delivery_info": False,
            "delivery_methods_found": [],
            "has_pickup": False,
            "has_delivery_terms": False,
            "has_warranty": False,
            "has_return_policy": False,
            "score": 0,
            "errors": [],
        }

        try:
            delivery_found = [m for m in self.delivery_methods if re.search(m, text, re.IGNORECASE)]
            result["has_delivery_info"] = len(delivery_found) > 0
            result["delivery_methods_found"] = delivery_found
            result["has_pickup"] = bool(re.search(r"самовывоз", text, re.IGNORECASE))
            result["has_delivery_terms"] = bool(
                re.search(r"(?:доставка|получение)\s*(?:за|в течение|через)\s*\d+\s*(?:день|дня|дней|час|часа|часов|недел)", text, re.IGNORECASE)
            )
            result["has_warranty"] = bool(
                re.search(r"гарантия\s*(?:\d+\s*(?:год|лет|месяц|месяцев|день|дней))?", text, re.IGNORECASE)
            )
            result["has_return_policy"] = bool(
                re.search(r"(?:возврат|обмен)\s*(?:товара|денег|средств)?\s*(?:в течение|за|через)?\s*\d*\s*(?:день|дней|дня)?", text, re.IGNORECASE)
            )

            score = 0
            if result["has_delivery_info"]:
                score += 25
            if result["has_pickup"]:
                score += 15
            if result["has_delivery_terms"]:
                score += 15
            if result["has_warranty"]:
                score += 25
            if result["has_return_policy"]:
                score += 20
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 5. Яндекс.Бизнес + отзовики
    # ==================================================================
    def _analyze_yandex_business(self, soup: BeautifulSoup, text: str) -> dict:
        result = {
            "has_yandex_business_link": False,
            "yandex_business_url": None,
            "has_yandex_reviews_widget": False,
            "has_review_platform_links": False,
            "review_platforms_found": [],
            "score": 0,
            "errors": [],
        }

        try:
            yandex_link = soup.find("a", href=re.compile(r"yandex\.ru/maps/org/"))
            if yandex_link:
                result["has_yandex_business_link"] = True
                result["yandex_business_url"] = yandex_link["href"]

            if soup.find("iframe", src=re.compile(r"yandex\.ru/maps-reviews-widget")):
                result["has_yandex_reviews_widget"] = True

            platforms_found = [p for p in self.review_platforms if soup.find("a", href=re.compile(re.escape(p)))]
            result["has_review_platform_links"] = len(platforms_found) > 0
            result["review_platforms_found"] = platforms_found

            score = 0
            if result["has_yandex_business_link"]:
                score += 40
            if result["has_yandex_reviews_widget"]:
                score += 30
            score += min(len(platforms_found) * 10, 30)
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 6. Элементы доверия
    # ==================================================================
    def _analyze_trust_elements(self, soup: BeautifulSoup, text: str) -> dict:
        result = {
            "has_certificates": False,
            "certificate_count": 0,
            "has_portfolio": False,
            "has_partners": False,
            "has_press": False,
            "has_real_photos": False,
            "score": 0,
            "errors": [],
        }

        try:
            cert_patterns = [
                r"сертификат", r"лицензия", r"свидетельство", r"сро",
                r"iso\s*\d+", r"гост", r"диплом", r"аккредитация",
            ]
            result["certificate_count"] = sum(len(re.findall(p, text, re.IGNORECASE)) for p in cert_patterns)
            result["has_certificates"] = result["certificate_count"] > 0

            portfolio_patterns = [
                r"портфолио", r"наши работы", r"выполненные проекты",
                r"кейсы", r"примеры работ", r"галерея",
            ]
            result["has_portfolio"] = any(re.search(p, text, re.IGNORECASE) for p in portfolio_patterns)

            partner_indicators = [
                soup.find(class_=re.compile(r"partner|client|клиент|партнер", re.I)),
                soup.find("section", id=re.compile(r"partner|client", re.I)),
                re.search(r"нам доверяют|наши клиенты|наши партнеры|среди клиентов", text, re.IGNORECASE),
            ]
            result["has_partners"] = any(partner_indicators)

            press_indicators = [
                re.search(r"сми\s*о\s*нас|пресса\s*о\s*нас|публикации|новости\s*компании", text, re.IGNORECASE),
                soup.find("a", href=re.compile(r"(?:forbes|rbk|kommersant|vedomosti|tass|interfax)")),
            ]
            result["has_press"] = any(press_indicators)

            for img in soup.find_all("img", alt=True):
                alt = img.get("alt", "").lower()
                if any(kw in alt for kw in ("офис", "команда", "сотрудник", "производство", "склад", "магазин", "интерьер")):
                    result["has_real_photos"] = True
                    break

            score = 0
            if result["has_certificates"]:
                score += 30
            if result["has_portfolio"]:
                score += 25
            if result["has_partners"]:
                score += 20
            if result["has_press"]:
                score += 15
            if result["has_real_photos"]:
                score += 10
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 7. Юридические страницы
    # ==================================================================
    def _analyze_legal_pages(self, soup: BeautifulSoup) -> dict:
        result = {
            "has_about": False,
            "has_contacts": False,
            "has_privacy": False,
            "has_offer": False,
            "has_terms": False,
            "score": 0,
            "errors": [],
        }

        try:
            for link in soup.find_all("a", href=True):
                href = link.get("href", "").lower()
                text_content = link.get_text(strip=True).lower()

                if not result["has_about"] and (re.search(r"/about|/o-kompanii|/company|о компании", href) or "о компании" in text_content):
                    result["has_about"] = True
                if not result["has_contacts"] and (re.search(r"/contact|/kontakt|контакт", href) or "контакт" in text_content):
                    result["has_contacts"] = True
                if not result["has_privacy"] and re.search(r"/privacy|/policy|/confidential|политик|конфиденциальн", href):
                    result["has_privacy"] = True
                if not result["has_offer"] and re.search(r"/offer|/oferta|/public|оферт|договор", href):
                    result["has_offer"] = True
                if not result["has_terms"] and re.search(r"/terms|/agreement|/rules|соглашен|условия", href):
                    result["has_terms"] = True

            score = 0
            if result["has_about"]:
                score += 25
            if result["has_contacts"]:
                score += 25
            if result["has_privacy"]:
                score += 20
            if result["has_offer"]:
                score += 20
            if result["has_terms"]:
                score += 10
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 8. Микроразметка коммерческих типов
    # ==================================================================
    def _analyze_schema_commercial(self, json_ld_items: list[dict]) -> dict:
        result = {
            "has_organization": False, "organization_valid": False,
            "has_localbusiness": False, "localbusiness_valid": False,
            "has_product": False, "product_valid": False,
            "has_aggregate_rating": False,
            "aggregate_rating_value": None, "aggregate_rating_count": None,
            "score": 0, "errors": [],
        }

        try:
            for item in json_ld_items:
                if not isinstance(item, dict):
                    continue
                item_type = item.get("@type", "")

                if item_type == "Organization":
                    result["has_organization"] = True
                    if "name" in item and ("address" in item or "telephone" in item):
                        result["organization_valid"] = True
                elif item_type == "LocalBusiness":
                    result["has_localbusiness"] = True
                    if "name" in item and "address" in item and "telephone" in item:
                        result["localbusiness_valid"] = True
                elif item_type == "Product":
                    result["has_product"] = True
                    offers = item.get("offers", {})
                    if isinstance(offers, dict) and "price" in offers:
                        result["product_valid"] = True
                    elif isinstance(offers, list):
                        for offer in offers:
                            if isinstance(offer, dict) and "price" in offer:
                                result["product_valid"] = True
                                break
                elif item_type == "AggregateRating":
                    result["has_aggregate_rating"] = True
                    if "ratingValue" in item:
                        result["aggregate_rating_value"] = float(item["ratingValue"])
                    if "reviewCount" in item:
                        result["aggregate_rating_count"] = int(item["reviewCount"])

                if "aggregateRating" in item:
                    ar = item["aggregateRating"]
                    if isinstance(ar, dict):
                        result["has_aggregate_rating"] = True
                        if "ratingValue" in ar:
                            result["aggregate_rating_value"] = float(ar["ratingValue"])
                        if "reviewCount" in ar:
                            result["aggregate_rating_count"] = int(ar["reviewCount"])

            score = 0
            if result["has_organization"]:
                score += 20
                if result["organization_valid"]:
                    score += 10
            if result["has_localbusiness"]:
                score += 25
                if result["localbusiness_valid"]:
                    score += 10
            if result["has_product"]:
                score += 15
                if result["product_valid"]:
                    score += 10
            if result["has_aggregate_rating"]:
                score += 10
            result["score"] = min(score, 100)

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # 9. Турбо-страницы
    # ==================================================================
    def _analyze_turbo_pages(self, soup: BeautifulSoup) -> dict:
        result = {
            "has_turbo_link": False,
            "has_yandex_tableau": False,
            "has_data_turbo": False,
            "score": 50,
            "errors": [],
        }

        try:
            if soup.find("link", rel="alternate", type="application/rss+xml", href=re.compile(r"turbo")):
                result["has_turbo_link"] = True
            if soup.find("meta", attrs={"name": "yandex-tableau"}):
                result["has_yandex_tableau"] = True
            if soup.find(attrs={"data-turbo": True}):
                result["has_data_turbo"] = True

            if result["has_turbo_link"]:
                result["score"] = 90
            elif result["has_yandex_tableau"]:
                result["score"] = 80
            elif result["has_data_turbo"]:
                result["score"] = 70

        except Exception as e:
            result["errors"].append(str(e))

        return result

    # ==================================================================
    # Итоговый балл
    # ==================================================================
    def _calculate_score(self, result: dict) -> int:
        total = 0.0
        for key, weight in self.COMMERCIAL_WEIGHTS.items():
            block = result.get(key, {})
            if isinstance(block, dict) and "score" in block:
                total += block["score"] * weight

        schema_score = result.get("schema_org_commercial", {}).get("score", 0)
        total += schema_score * 0.05

        turbo_score = result.get("turbo_pages", {}).get("score", 50)
        if turbo_score >= 80:
            total += 3

        return round(min(total, 100))

    # ==================================================================
    # Рекомендации
    # ==================================================================
    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []

        req = result.get("requisites", {})
        if not req.get("has_inn") and not req.get("has_ogrn"):
            recs.append("🔴 Укажите ИНН и ОГРН — критично для коммерческого ранжирования")
        elif not req.get("has_inn"):
            recs.append("🟡 Добавьте ИНН организации")
        elif not req.get("has_ogrn"):
            recs.append("🟡 Добавьте ОГРН организации")
        if not req.get("has_legal_address"):
            recs.append("🟡 Укажите юридический адрес")

        contacts = result.get("contacts", {})
        if not contacts.get("has_phone"):
            recs.append("🔴 Добавьте контактный телефон")
        if not contacts.get("has_physical_address"):
            recs.append("🟡 Укажите физический адрес (офис, магазин)")
        if not contacts.get("has_work_hours"):
            recs.append("🟡 Добавьте часы работы")
        if not contacts.get("has_map"):
            recs.append("💡 Встройте Яндекс.Карту со схемой проезда")

        pricing = result.get("pricing", {})
        if not pricing.get("has_prices"):
            recs.append("🔴 Укажите цены")
        if not pricing.get("has_payment_methods"):
            recs.append("🟡 Опишите способы оплаты")
        if not pricing.get("has_price_schema"):
            recs.append("🟡 Добавьте Schema.org Product/Offer с ценой")

        dw = result.get("delivery_warranty", {})
        if not dw.get("has_delivery_info"):
            recs.append("🔴 Укажите условия доставки или самовывоза")
        if not dw.get("has_warranty"):
            recs.append("🟡 Добавьте гарантийные обязательства")
        if not dw.get("has_return_policy"):
            recs.append("🟡 Опишите условия возврата")

        yb = result.get("yandex_business", {})
        if not yb.get("has_yandex_business_link"):
            recs.append("🔴 Добавьте ссылку на карточку в Яндекс.Бизнесе")

        trust = result.get("trust_elements", {})
        if not trust.get("has_certificates"):
            recs.append("🟡 Разместите сертификаты и лицензии")
        if not trust.get("has_portfolio"):
            recs.append("💡 Добавьте портфолио работ или кейсы")

        legal = result.get("legal_pages", {})
        if not legal.get("has_about"):
            recs.append("🟡 Создайте страницу «О компании»")
        if not legal.get("has_privacy"):
            recs.append("🟡 Добавьте политику конфиденциальности")
        if not legal.get("has_offer"):
            recs.append("🟡 Опубликуйте договор-оферту")

        if not recs:
            recs.append("✅ Коммерческие факторы в отличном состоянии!")

        return recs[:15]

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "requisites": {"score": 0, "errors": [message]},
            "contacts": {"score": 0, "errors": [message]},
            "pricing": {"score": 0, "errors": [message]},
            "delivery_warranty": {"score": 0, "errors": [message]},
            "yandex_business": {"score": 0, "errors": [message]},
            "trust_elements": {"score": 0, "errors": [message]},
            "legal_pages": {"score": 0, "errors": [message]},
            "schema_org_commercial": {"score": 0, "errors": [message]},
            "turbo_pages": {"score": 50, "errors": [message]},
            "robots_txt_allowed": None,
            "errors": [message],
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }