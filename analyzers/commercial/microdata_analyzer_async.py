#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import re
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class MicrodataAnalyzer(BaseAnalyzer):
    """
    Асинхронный анализатор микроразметки Schema.org (JSON-LD + Microdata).
    Заточен под требования Яндекса 2026+:
      - Проверка критичных типов: Article, BreadcrumbList, Product, Organization,
        FAQPage, HowTo, VideoObject, LocalBusiness, AggregateRating
      - Валидация обязательных и рекомендуемых полей
      - Оценка полноты и качества разметки
      - Приоритет типов для Нейро (FAQ, HowTo, Q&A) и Алисы
      - Коммерческие типы для локального и товарного ранжирования
    """

    CRITICAL_TYPES = {
        "Article", "BreadcrumbList", "Product", "Organization",
        "FAQPage", "HowTo", "VideoObject", "LocalBusiness", "AggregateRating",
    }

    REQUIRED_FIELDS = {
        "Article": {"headline", "author", "datePublished"},
        "Product": {"name", "offers"},
        "Organization": {"name", "address"},
        "LocalBusiness": {"name", "address", "telephone"},
        "FAQPage": {"mainEntity"},
        "HowTo": {"name", "step"},
        "VideoObject": {"name", "thumbnailUrl", "uploadDate"},
        "AggregateRating": {"ratingValue", "reviewCount"},
        "BreadcrumbList": {"itemListElement"},
    }

    RECOMMENDED_FIELDS = {
        "Article": {"image", "publisher", "dateModified", "description"},
        "Product": {"image", "description", "brand", "sku", "aggregateRating"},
        "Organization": {"telephone", "email", "logo", "url", "taxID"},
        "LocalBusiness": {"openingHours", "priceRange", "geo", "image"},
        "VideoObject": {"description", "duration", "contentUrl", "embedUrl"},
        "AggregateRating": {"bestRating", "worstRating", "itemReviewed"},
        "HowTo": {"description", "image", "totalTime", "tool", "supply"},
        "FAQPage": {"about", "keywords"},
    }

    TYPE_PRIORITY = {
        "BreadcrumbList": 10,
        "Organization": 9,
        "Article": 8,
        "Product": 8,
        "LocalBusiness": 8,
        "AggregateRating": 7,
        "FAQPage": 9,
        "HowTo": 9,
        "VideoObject": 7,
    }

    TYPE_NAMES_RU = {
        "BreadcrumbList": "хлебные крошки (навигация)",
        "Article": "статья/публикация",
        "Organization": "организация",
        "Product": "товар",
        "FAQPage": "вопросы-ответы (для Нейро и Алисы)",
        "HowTo": "пошаговая инструкция (для Нейро и Алисы)",
        "LocalBusiness": "локальный бизнес (Карты)",
        "AggregateRating": "рейтинг",
        "VideoObject": "видео",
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
            "level": "low",
            "json_ld_count": 0,
            "microdata_count": 0,
            "total_items": 0,
            "found_types": [],
            "critical_types_covered": [],
            "critical_coverage": 0.0,
            "missing_critical": [],
            "type_details": {},
            "parse_errors": [],
            "robots_txt_allowed": None,
            "recommendations": [],
        }

        try:
            base_url = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
            result["robots_txt_allowed"] = await self._check_robots_txt(base_url, url)

            html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            soup = BeautifulSoup(html, "lxml")

            json_ld_items, json_errors = self._extract_json_ld(soup)
            result["json_ld_count"] = len(json_ld_items)
            result["parse_errors"].extend(json_errors)

            microdata_items, md_errors = self._extract_microdata(soup)
            result["microdata_count"] = len(microdata_items)
            result["parse_errors"].extend(md_errors)

            all_items = json_ld_items + microdata_items
            result["total_items"] = len(all_items)

            found_types = self._collect_types(all_items)
            result["found_types"] = sorted(found_types)

            covered = found_types & self.CRITICAL_TYPES
            result["critical_types_covered"] = sorted(covered)
            result["critical_coverage"] = round(len(covered) / len(self.CRITICAL_TYPES) * 100, 1)

            missing = self.CRITICAL_TYPES - covered
            result["missing_critical"] = sorted(
                missing, key=lambda t: self.TYPE_PRIORITY.get(t, 0), reverse=True
            )

            result["type_details"] = self._analyze_type_details(all_items, found_types)

            score = self._calculate_score(result)
            result["score"] = score
            result["level"] = "high" if score >= 80 else "medium" if score >= 50 else "low"

            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ------------------------------------------------------------------
    # robots.txt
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

    # ------------------------------------------------------------------
    # Извлечение JSON-LD
    # ------------------------------------------------------------------
    def _extract_json_ld(self, soup: BeautifulSoup) -> tuple[list[dict], list[str]]:
        items = []
        errors = []
        scripts = soup.find_all("script", type="application/ld+json")
        for i, script in enumerate(scripts, 1):
            if not script.string:
                continue
            try:
                data = json.loads(script.string)
                if isinstance(data, dict) and "@graph" in data:
                    graph = data["@graph"]
                    if isinstance(graph, list):
                        items.extend(graph)
                    else:
                        items.append(graph)
                elif isinstance(data, list):
                    items.extend(data)
                elif isinstance(data, dict):
                    items.append(data)
            except json.JSONDecodeError as e:
                snippet = script.string[:100].replace("\n", " ")
                errors.append(f"Ошибка JSON-LD в блоке #{i}: {e}. Фрагмент: «{snippet}...»")
            except (ValueError, TypeError) as e:
                errors.append(f"Ошибка обработки JSON-LD в блоке #{i}: {e}")
        return items, errors

    # ------------------------------------------------------------------
    # Извлечение Microdata
    # ------------------------------------------------------------------
    def _extract_microdata(self, soup: BeautifulSoup) -> tuple[list[dict], list[str]]:
        items = []
        errors = []
        try:
            scopes = soup.find_all(attrs={"itemscope": True})
            for i, scope in enumerate(scopes, 1):
                try:
                    itemtype = scope.get("itemtype", "")
                    if not itemtype:
                        continue
                    if "/" in itemtype:
                        type_name = itemtype.rsplit("/", 1)[-1]
                    else:
                        type_name = itemtype

                    properties = self._extract_microdata_properties(scope)
                    items.append({"@type": type_name, **properties})
                except Exception as e:
                    errors.append(f"Ошибка Microdata в элементе #{i}: {e}")
        except Exception as e:
            errors.append(f"Общая ошибка извлечения Microdata: {e}")
        return items, errors

    def _extract_microdata_properties(self, scope) -> dict:
        properties = {}
        for child in scope.find_all(attrs={"itemprop": True}, recursive=False):
            prop_name = child["itemprop"]
            if child.get("itemscope") is not None:
                nested_type = child.get("itemtype", "")
                if "/" in nested_type:
                    nested_type = nested_type.rsplit("/", 1)[-1]
                nested_props = self._extract_microdata_properties(child)
                value = {"@type": nested_type, **nested_props} if nested_type else nested_props
            else:
                value = (
                    child.get("content")
                    or child.get("href")
                    or child.get("src")
                    or child.get_text(strip=True)
                )
            if prop_name in properties:
                if not isinstance(properties[prop_name], list):
                    properties[prop_name] = [properties[prop_name]]
                properties[prop_name].append(value)
            else:
                properties[prop_name] = value

        for child in scope.find_all(attrs={"itemprop": True}, recursive=True):
            prop_name = child["itemprop"]
            if prop_name not in properties and not child.get("itemscope"):
                value = (
                    child.get("content")
                    or child.get("href")
                    or child.get("src")
                    or child.get_text(strip=True)
                )
                if value:
                    properties[prop_name] = value
        return properties

    # ------------------------------------------------------------------
    # Сбор типов
    # ------------------------------------------------------------------
    def _collect_types(self, items: list[dict]) -> set[str]:
        types = set()
        for item in items:
            if isinstance(item, dict) and "@type" in item:
                t = item["@type"]
                if isinstance(t, str):
                    types.add(t)
                elif isinstance(t, list):
                    types.update(t)
        return types

    # ------------------------------------------------------------------
    # Детальный анализ типов
    # ------------------------------------------------------------------
    def _analyze_type_details(self, items: list[dict], found_types: set[str]) -> dict:
        details = {}
        for type_name in found_types:
            type_items = [
                item for item in items
                if isinstance(item, dict) and item.get("@type") == type_name
            ]
            if not type_items:
                continue

            merged_fields = set()
            for item in type_items:
                merged_fields.update(item.keys())
            merged_fields -= {"@type", "@context"}

            required = self.REQUIRED_FIELDS.get(type_name, set())
            recommended = self.RECOMMENDED_FIELDS.get(type_name, set())

            missing_required = required - merged_fields
            present_recommended = merged_fields & recommended

            if required:
                required_completeness = round(
                    len(required - missing_required) / len(required) * 100, 1
                )
            else:
                required_completeness = 100.0

            if recommended:
                quality_score = round(
                    (required_completeness * 0.7)
                    + (len(present_recommended) / len(recommended) * 30),
                    1,
                )
            else:
                quality_score = required_completeness
            quality_score = min(quality_score, 100.0)

            details[type_name] = {
                "count": len(type_items),
                "present_fields": sorted(merged_fields),
                "missing_required": sorted(missing_required),
                "present_recommended": sorted(present_recommended),
                "required_completeness": required_completeness,
                "quality_score": quality_score,
                "is_critical": type_name in self.CRITICAL_TYPES,
                "is_neuro": type_name in {"FAQPage", "HowTo"},
                "priority": self.TYPE_PRIORITY.get(type_name, 0),
            }
        return details

    # ------------------------------------------------------------------
    # Итоговый балл
    # ------------------------------------------------------------------
    def _calculate_score(self, result: dict) -> int:
        score = 0.0
        score += result["critical_coverage"] * 0.45

        details = result.get("type_details", {})
        critical_details = {t: d for t, d in details.items() if d.get("is_critical")}
        if critical_details:
            avg_quality = sum(d["quality_score"] for d in critical_details.values()) / len(critical_details)
            score += avg_quality * 0.35

        diversity_bonus = min(len(result["found_types"]) * 2, 10)
        score += diversity_bonus

        parse_errors = len(result["parse_errors"])
        if parse_errors > 0:
            penalty = min(parse_errors * 3, 10)
            score -= penalty

        neuro_types = {"FAQPage", "HowTo"}
        if neuro_types & set(result.get("critical_types_covered", [])):
            score += 5

        return max(0, round(min(score, 100)))

    # ------------------------------------------------------------------
    # Рекомендации
    # ------------------------------------------------------------------
    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []
        details = result.get("type_details", {})

        missing = result.get("missing_critical", [])
        if missing:
            for t in missing[:5]:
                name = self.TYPE_NAMES_RU.get(t, t)
                priority = self.TYPE_PRIORITY.get(t, 0)
                icon = "🧠" if t in {"FAQPage", "HowTo"} else "⭐"
                recs.append((priority, f"{icon} Добавьте тип «{t}» — {name}."))

        for type_name, detail in details.items():
            missing_fields = detail.get("missing_required", [])
            if missing_fields:
                priority = self.TYPE_PRIORITY.get(type_name, 0) + 5
                fields_str = ", ".join(missing_fields)
                recs.append(
                    (priority, f"⚠️ Тип «{type_name}»: заполните обязательные поля: {fields_str}.")
                )

        if result["total_items"] == 0:
            recs.append((
                10,
                "🚫 Микроразметка полностью отсутствует. Добавьте JSON-LD с ключевыми "
                "типами: BreadcrumbList, Article/Product, Organization, FAQPage.",
            ))

        if result["parse_errors"]:
            recs.append((
                10,
                f"🔧 Обнаружены ошибки в разметке ({len(result['parse_errors'])}). "
                "Проверьте валидность JSON-LD через Яндекс.Вебмастер."
            ))

        if result["robots_txt_allowed"] is False:
            recs.append((10, "🤖 Страница запрещена в robots.txt для Яндекса — разметка не будет проиндексирована."))

        recs.sort(key=lambda x: x[0], reverse=True)
        final_recs = [r[1] for r in recs]

        if not final_recs:
            final_recs.append("✅ Микроразметка в отличном состоянии! Продолжайте поддерживать.")

        return final_recs[:12]

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "json_ld_count": 0,
            "microdata_count": 0,
            "total_items": 0,
            "found_types": [],
            "critical_types_covered": [],
            "critical_coverage": 0.0,
            "missing_critical": sorted(
                self.CRITICAL_TYPES, key=lambda t: self.TYPE_PRIORITY.get(t, 0), reverse=True
            ),
            "type_details": {},
            "parse_errors": [message],
            "robots_txt_allowed": None,
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }