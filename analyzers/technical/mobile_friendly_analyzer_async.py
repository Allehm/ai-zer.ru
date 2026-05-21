#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class MobileFriendlyAnalyzer(BaseAnalyzer):
    """
    Асинхронный анализатор мобильной адаптации страницы.
    Заточен под требования Яндекса 2026+ (Mobile-First Index):
      - Viewport и масштабирование
      - Медиа-запросы и адаптивные стили
      - Размер тач-элементов (кнопки, ссылки)
      - Размер шрифтов и читаемость
      - Адаптивные изображения (srcset, picture, WebP, AVIF)
      - Отсутствие горизонтального скролла
      - Сравнение mobile/desktop версий (dynamic serving)
      - Производительность и легковесность
      - Специфичные проверки Яндекса (Турбо-страницы)
    """

    # Минимальные размеры тач-элементов (px, рекомендация Яндекса и Google)
    MIN_TOUCH_WIDTH = 48
    MIN_TOUCH_HEIGHT = 48
    MIN_TOUCH_SPACING = 8

    # Рекомендуемые размеры шрифтов для мобильных (px)
    MIN_FONT_SIZE = 14
    IDEAL_FONT_SIZE = 16

    # Максимальный размер страницы для Mobile-First (МБ)
    MAX_PAGE_SIZE_MOBILE = 1.5
    IDEAL_PAGE_SIZE_MOBILE = 0.5

    # Паттерны viewport для проверки
    VIEWPORT_PATTERNS = {
        "width_device": re.compile(r"width\s*=\s*device-width"),
        "initial_scale_1": re.compile(r"initial-scale\s*=\s*1(?:\.0)?"),
        "no_zoom_disable": re.compile(r"user-scalable\s*=\s*no"),
        "maximum_scale_fixed": re.compile(r"maximum-scale\s*=\s*1"),
    }

    # Классы, указывающие на мелкие элементы (Bootstrap, Tailwind, Foundation)
    SMALL_ELEMENT_CLASSES = {
        "btn-sm", "btn-xs", "btn-small",
        "text-xs", "text-sm",
        "button-sm", "button-xs",
        "small", "tiny",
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
        self.mobile_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Mobile Safari/537.36"
            )
        }

    async def analyze(self, url: str) -> dict:
        """
        Главный метод: загружает страницу с десктопным и мобильным
        User-Agent, оценивает мобильную адаптацию по 8 блокам.
        """
        result = {
            "success": True,
            "url": url,
            "score": 0,
            "level": "low",
            "viewport": {},
            "media_queries": {},
            "touch_elements": {},
            "fonts": {},
            "images": {},
            "layout": {},
            "performance": {},
            "turbo_pages": {},
            "mobile_vs_desktop": {},
            "errors": [],
            "recommendations": [],
        }

        try:
            # 1. Загрузка десктопной версии
            desktop_html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.headers)
            if desktop_html is None:
                return self._error_result(url, "Не удалось загрузить страницу")

            # 2. Загрузка мобильной версии
            mobile_html = await self.fetch_page(url, timeout=10.0, max_retries=2, headers=self.mobile_headers)

            # 3. Парсинг HTML
            soup = BeautifulSoup(desktop_html, "lxml")

            # 4. Последовательный анализ всех блоков
            result["viewport"] = self._analyze_viewport(soup)
            result["media_queries"] = self._analyze_media_queries(soup, desktop_html)
            result["touch_elements"] = self._analyze_touch_elements(soup)
            result["fonts"] = self._analyze_fonts(soup, desktop_html)
            result["images"] = self._analyze_images(soup)
            result["layout"] = self._analyze_layout(soup, desktop_html)
            result["performance"] = self._analyze_performance(desktop_html)
            result["turbo_pages"] = self._analyze_turbo_pages(soup)

            # 5. Сравнение версий
            if mobile_html:
                result["mobile_vs_desktop"] = self._compare_versions(desktop_html, mobile_html)

            # 6. Итоговый балл и уровень
            score = self._calculate_score(result)
            result["score"] = score
            result["level"] = "high" if score >= 80 else "medium" if score >= 50 else "low"

            # 7. Рекомендации
            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")

        return result

    # ==================================================================
    # 1. Анализ viewport
    # ==================================================================
    def _analyze_viewport(self, soup: BeautifulSoup) -> dict:
        result = {
            "has_viewport": False,
            "viewport_content": None,
            "is_correct": False,
            "has_width_device": False,
            "has_initial_scale": False,
            "is_zoom_disabled": False,
            "warnings": [],
            "errors": [],
            "score": 0,
        }

        try:
            viewport_meta = soup.find("meta", attrs={"name": "viewport"})
            if not viewport_meta:
                result["warnings"].append("Метатег viewport отсутствует")
            else:
                content = viewport_meta.get("content", "").strip()
                result["has_viewport"] = True
                result["viewport_content"] = content

                result["has_width_device"] = bool(
                    self.VIEWPORT_PATTERNS["width_device"].search(content)
                )
                result["has_initial_scale"] = bool(
                    self.VIEWPORT_PATTERNS["initial_scale_1"].search(content)
                )
                result["is_zoom_disabled"] = bool(
                    self.VIEWPORT_PATTERNS["no_zoom_disable"].search(content)
                    or self.VIEWPORT_PATTERNS["maximum_scale_fixed"].search(content)
                )

                result["is_correct"] = (
                    result["has_width_device"]
                    and result["has_initial_scale"]
                    and not result["is_zoom_disabled"]
                )

                if not result["has_width_device"]:
                    result["warnings"].append(
                        "Отсутствует width=device-width — страница не адаптируется под ширину экрана"
                    )
                if not result["has_initial_scale"]:
                    result["warnings"].append(
                        "Отсутствует initial-scale=1 — может некорректно отображаться на мобильных"
                    )
                if result["is_zoom_disabled"]:
                    result["warnings"].append(
                        "Отключено масштабирование (user-scalable=no или maximum-scale=1) — "
                        "ухудшает доступность (a11y) и может штрафоваться Яндексом"
                    )

            if result["is_correct"]:
                result["score"] = 100
            elif result["has_viewport"]:
                score = 50
                if result["has_width_device"]:
                    score += 30
                if result["has_initial_scale"]:
                    score += 15
                if not result["is_zoom_disabled"]:
                    score += 5
                result["score"] = min(score, 80)
            else:
                result["score"] = 0

        except Exception as e:
            result["errors"].append(f"Ошибка анализа viewport: {e}")

        return result

    # ==================================================================
    # 2. Анализ медиа-запросов
    # ==================================================================
    def _analyze_media_queries(self, soup: BeautifulSoup, html: str) -> dict:
        result = {
            "has_media_queries": False,
            "responsive_css_links": 0,
            "inline_media_queries": 0,
            "has_print_styles": False,
            "errors": [],
            "score": 0,
        }

        try:
            for link in soup.find_all("link", rel="stylesheet"):
                media = link.get("media", "")
                if media and media != "all":
                    media_lower = media.lower()
                    if any(kw in media_lower for kw in ("width", "max-width", "min-width")):
                        result["responsive_css_links"] += 1
                    if "print" in media_lower:
                        result["has_print_styles"] = True

            style_tags = soup.find_all("style")
            inline_styles = soup.find_all(style=True)
            all_css = " ".join(tag.string or "" for tag in style_tags if tag.string)
            all_css += " ".join(tag.get("style", "") for tag in inline_styles)
            media_blocks = re.findall(r"@media\s*\(.*?(?:width|device)", all_css, re.IGNORECASE)
            result["inline_media_queries"] = len(media_blocks)
            result["has_media_queries"] = (
                result["responsive_css_links"] > 0 or result["inline_media_queries"] > 0
            )

            if result["has_media_queries"]:
                score = 50
                score += min(result["responsive_css_links"] * 10, 30)
                score += min(result["inline_media_queries"] * 5, 20)
                result["score"] = min(score, 100)
            else:
                result["score"] = 0

        except Exception as e:
            result["errors"].append(f"Ошибка анализа медиа-запросов: {e}")

        return result

    # ==================================================================
    # 3. Анализ тач-элементов
    # ==================================================================
    def _analyze_touch_elements(self, soup: BeautifulSoup) -> dict:
        result = {
            "total_interactive": 0,
            "small_elements": 0,
            "small_element_examples": [],
            "crowded_elements": 0,
            "errors": [],
            "score": 100,
        }

        try:
            interactive = set()
            interactive.update(soup.find_all("button"))
            interactive.update(soup.find_all("input", type="submit"))
            interactive.update(soup.find_all("input", type="button"))
            interactive.update(soup.find_all("[role='button']"))
            for a in soup.find_all("a", href=True):
                classes = set(a.get("class", []))
                if classes & self.SMALL_ELEMENT_CLASSES:
                    interactive.add(a)
                style = a.get("style", "").lower()
                if "inline-block" in style or "inline-flex" in style:
                    interactive.add(a)

            result["total_interactive"] = len(interactive)
            small_examples = []

            for elem in interactive:
                style = elem.get("style", "")
                classes = set(elem.get("class", []))
                width = self._extract_css_dimension(style, "width")
                height = self._extract_css_dimension(style, "height")
                min_w = self._extract_css_dimension(style, "min-width")
                min_h = self._extract_css_dimension(style, "min-height")
                font_size = self._extract_css_dimension(style, "font-size")
                actual_w = min_w or width
                actual_h = min_h or height
                is_small = False
                reason = ""

                if actual_w and actual_w < self.MIN_TOUCH_WIDTH:
                    is_small = True
                    reason = f"ширина {actual_w}px (мин. {self.MIN_TOUCH_WIDTH}px)"
                if actual_h and actual_h < self.MIN_TOUCH_HEIGHT:
                    is_small = True
                    reason = f"высота {actual_h}px (мин. {self.MIN_TOUCH_HEIGHT}px)"
                if classes & self.SMALL_ELEMENT_CLASSES:
                    is_small = True
                    reason = f"класс {classes & self.SMALL_ELEMENT_CLASSES} (предположительно мелкий)"
                if font_size and font_size < 12:
                    is_small = True
                    reason = f"шрифт {font_size}px (слишком мелкий для кнопки)"

                if is_small:
                    result["small_elements"] += 1
                    if len(small_examples) < 5:
                        small_examples.append(reason)

            result["small_element_examples"] = small_examples[:5]

            # Скученность
            all_links = soup.find_all("a", href=True)
            for i, link in enumerate(all_links[:-1]):
                nxt = all_links[i + 1]
                sibling = link.next_sibling
                if sibling and sibling == nxt:
                    result["crowded_elements"] += 1

            if result["total_interactive"] > 0:
                small_ratio = result["small_elements"] / result["total_interactive"]
                if small_ratio > 0.3:
                    result["score"] = 30
                elif small_ratio > 0.15:
                    result["score"] = 60
                elif small_ratio > 0.05:
                    result["score"] = 80
                elif small_ratio > 0:
                    result["score"] = 90

            if result["crowded_elements"] > 10:
                result["score"] = max(result["score"] - 15, 0)
            elif result["crowded_elements"] > 5:
                result["score"] = max(result["score"] - 5, 0)

        except Exception as e:
            result["errors"].append(f"Ошибка анализа тач-элементов: {e}")

        return result

    def _extract_css_dimension(self, style: str, property_name: str) -> int | None:
        pattern = re.compile(rf"{property_name}\s*:\s*(\d+)px", re.IGNORECASE)
        match = pattern.search(style)
        return int(match.group(1)) if match else None

    # ==================================================================
    # 4. Анализ шрифтов
    # ==================================================================
    def _analyze_fonts(self, soup: BeautifulSoup, html: str) -> dict:
        result = {
            "has_small_fonts": False,
            "small_font_count": 0,
            "small_font_examples": [],
            "uses_rem_em": False,
            "base_font_size": None,
            "errors": [],
            "score": 100,
        }

        try:
            if re.search(r"font-size\s*:\s*\d+\.?\d*\s*(rem|em)", html, re.IGNORECASE):
                result["uses_rem_em"] = True

            all_font_sizes = re.findall(r"font-size\s*:\s*(\d+)px", html, re.IGNORECASE)
            small_sizes = []
            for size_str in all_font_sizes:
                size = int(size_str)
                if size < self.MIN_FONT_SIZE:
                    result["small_font_count"] += 1
                    if size not in small_sizes:
                        small_sizes.append(size)
            result["small_font_examples"] = sorted(small_sizes)[:5]
            result["has_small_fonts"] = result["small_font_count"] > 0

            body_tag = soup.find("body")
            if body_tag:
                body_style = body_tag.get("style", "")
                match = re.search(r"font-size\s*:\s*(\d+)px", body_style, re.IGNORECASE)
                if match:
                    result["base_font_size"] = int(match.group(1))

            total_sizes = len(all_font_sizes) if all_font_sizes else 1
            small_ratio = result["small_font_count"] / total_sizes
            if small_ratio > 0.3:
                result["score"] = 30
            elif small_ratio > 0.15:
                result["score"] = 60
            elif small_ratio > 0:
                result["score"] = 80

            if result["uses_rem_em"]:
                result["score"] = min(result["score"] + 15, 100)
            if result["base_font_size"] and result["base_font_size"] >= self.IDEAL_FONT_SIZE:
                result["score"] = min(result["score"] + 10, 100)

        except Exception as e:
            result["errors"].append(f"Ошибка анализа шрифтов: {e}")

        return result

    # ==================================================================
    # 5. Анализ изображений
    # ==================================================================
    def _analyze_images(self, soup: BeautifulSoup) -> dict:
        result = {
            "total_images": 0,
            "with_srcset": 0,
            "has_picture": False,
            "has_webp": False,
            "has_avif": False,
            "lazy_loaded": 0,
            "missing_alt": 0,
            "errors": [],
            "score": 100,
        }

        try:
            images = soup.find_all("img")
            result["total_images"] = len(images)
            if not images:
                return result

            for img in images:
                if img.get("srcset"):
                    result["with_srcset"] += 1
                if img.get("loading") == "lazy":
                    result["lazy_loaded"] += 1
                if not img.get("alt"):
                    result["missing_alt"] += 1
                src = img.get("src", "").lower()
                if ".webp" in src:
                    result["has_webp"] = True
                if ".avif" in src:
                    result["has_avif"] = True

            result["has_picture"] = bool(soup.find("picture"))
            for source in soup.find_all("source"):
                srcset = source.get("srcset", "").lower()
                if ".webp" in srcset:
                    result["has_webp"] = True
                if ".avif" in srcset:
                    result["has_avif"] = True

            total = result["total_images"]
            score = 0.0
            srcset_ratio = result["with_srcset"] / total
            score += min(srcset_ratio, 1.0) * 40
            lazy_ratio = result["lazy_loaded"] / total
            score += min(lazy_ratio, 1.0) * 20
            if result["has_webp"]:
                score += 20
            if result["has_avif"]:
                score += 10
            if result["has_picture"]:
                score += 5
            alt_ratio = result["missing_alt"] / total
            if alt_ratio > 0.5:
                score -= 15
            elif alt_ratio > 0.2:
                score -= 10
            elif alt_ratio > 0:
                score -= 5
            result["score"] = max(0, min(round(score), 100))

        except Exception as e:
            result["errors"].append(f"Ошибка анализа изображений: {e}")

        return result

    # ==================================================================
    # 6. Анализ макета
    # ==================================================================
    def _analyze_layout(self, soup: BeautifulSoup, html: str) -> dict:
        result = {
            "has_large_fixed_elements": False,
            "large_fixed_count": 0,
            "tables_without_wrapper": 0,
            "has_overflow_hidden": False,
            "errors": [],
            "score": 100,
        }

        try:
            large_fixed = re.findall(r"(?:width|min-width)\s*:\s*(\d+)px", html, re.IGNORECASE)
            for size_str in large_fixed:
                if int(size_str) > 400:
                    result["large_fixed_count"] += 1
            result["has_large_fixed_elements"] = result["large_fixed_count"] > 0

            tables = soup.find_all("table")
            for table in tables:
                parent = table.parent
                has_wrapper = False
                if parent and parent != soup:
                    parent_style = parent.get("style", "").lower()
                    parent_class = " ".join(parent.get("class", [])).lower()
                    if any(kw in parent_style + parent_class for kw in ("overflow", "responsive", "scroll", "table-wrap")):
                        has_wrapper = True
                if not has_wrapper:
                    result["tables_without_wrapper"] += 1

            if re.search(r"overflow\s*:\s*hidden", html, re.IGNORECASE):
                result["has_overflow_hidden"] = True

            penalty = 0
            if result["has_large_fixed_elements"]:
                penalty += min(result["large_fixed_count"] * 3, 30)
            if result["tables_without_wrapper"] > 0:
                penalty += min(result["tables_without_wrapper"] * 15, 30)
            if result["has_overflow_hidden"]:
                penalty += 10
            result["score"] = max(0, 100 - penalty)

        except Exception as e:
            result["errors"].append(f"Ошибка анализа макета: {e}")

        return result

    # ==================================================================
    # 7. Анализ производительности (размер HTML)
    # ==================================================================
    def _analyze_performance(self, html: str) -> dict:
        result = {
            "html_size_kb": 0.0,
            "html_size_mb": 0.0,
            "is_lightweight": False,
            "warnings": [],
            "errors": [],
            "score": 100,
        }

        try:
            size_bytes = len(html.encode("utf-8"))
            result["html_size_kb"] = round(size_bytes / 1024, 1)
            result["html_size_mb"] = round(size_bytes / (1024 * 1024), 2)

            if result["html_size_mb"] > self.MAX_PAGE_SIZE_MOBILE:
                result["warnings"].append(
                    f"Размер HTML ({result['html_size_mb']} МБ) превышает "
                    f"{self.MAX_PAGE_SIZE_MOBILE} МБ — слишком тяжёлая для мобильных"
                )
                result["score"] = 20
            elif result["html_size_mb"] > self.IDEAL_PAGE_SIZE_MOBILE:
                result["warnings"].append(
                    f"Размер HTML ({result['html_size_mb']} МБ) выше идеального "
                    f"({self.IDEAL_PAGE_SIZE_MOBILE} МБ) для Mobile-First"
                )
                result["score"] = 60
            else:
                result["is_lightweight"] = True

        except Exception as e:
            result["errors"].append(f"Ошибка анализа производительности: {e}")

        return result

    # ==================================================================
    # 8. Проверка Турбо-страниц Яндекса
    # ==================================================================
    def _analyze_turbo_pages(self, soup: BeautifulSoup) -> dict:
        result = {
            "has_turbo_link": False,
            "has_yandex_tableau": False,
            "has_data_turbo": False,
            "score": 50,
        }

        try:
            turbo_link = soup.find("link", rel="alternate", type="application/rss+xml", href=re.compile(r"turbo"))
            if turbo_link:
                result["has_turbo_link"] = True
            tableau_meta = soup.find("meta", attrs={"name": "yandex-tableau"})
            if tableau_meta:
                result["has_yandex_tableau"] = True
            if soup.find(attrs={"data-turbo": True}):
                result["has_data_turbo"] = True

            if result["has_turbo_link"]:
                result["score"] = 90
            elif result["has_yandex_tableau"]:
                result["score"] = 80
            elif result["has_data_turbo"]:
                result["score"] = 70

        except Exception:
            pass

        return result

    # ==================================================================
    # 9. Сравнение версий (десктоп vs мобильная)
    # ==================================================================
    def _compare_versions(self, desktop_html: str, mobile_html: str) -> dict:
        result = {
            "html_identical": False,
            "size_difference_percent": 0.0,
            "likely_dynamic_serving": False,
            "errors": [],
            "score": 50,
        }

        try:
            desktop_size = len(desktop_html)
            mobile_size = len(mobile_html)
            if desktop_size > 0:
                diff = abs(desktop_size - mobile_size) / desktop_size * 100
                result["size_difference_percent"] = round(diff, 1)
            result["html_identical"] = desktop_html.strip() == mobile_html.strip()
            result["likely_dynamic_serving"] = (
                not result["html_identical"] and result["size_difference_percent"] > 10
            )
            if result["likely_dynamic_serving"]:
                result["score"] = 80
            elif result["html_identical"]:
                result["score"] = 60

        except Exception as e:
            result["errors"].append(f"Ошибка сравнения версий: {e}")

        return result

    # ==================================================================
    # Итоговый балл
    # ==================================================================
    def _calculate_score(self, result: dict) -> int:
        weights = {
            "viewport": 0.30,
            "images": 0.20,
            "touch_elements": 0.15,
            "fonts": 0.15,
            "layout": 0.10,
            "media_queries": 0.05,
            "performance": 0.05,
        }

        total = 0.0
        for key, weight in weights.items():
            block = result.get(key, {})
            if isinstance(block, dict) and "score" in block:
                total += block["score"] * weight

        if result.get("mobile_vs_desktop", {}).get("likely_dynamic_serving"):
            total += 3

        turbo_score = result.get("turbo_pages", {}).get("score", 50)
        if turbo_score >= 80:
            total += 5

        return round(min(total, 100))

    # ==================================================================
    # Рекомендации
    # ==================================================================
    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []

        vp = result.get("viewport", {})
        if vp.get("score", 0) < 100:
            if not vp.get("has_viewport"):
                recs.append(
                    "📱 КРИТИЧНО: Добавьте метатег viewport: "
                    "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                )
            elif not vp.get("has_width_device"):
                recs.append("📱 Добавьте width=device-width в метатег viewport")
            if vp.get("is_zoom_disabled"):
                recs.append("🔍 Уберите user-scalable=no — это ухудшает доступность и может штрафоваться")

        img = result.get("images", {})
        if img.get("total_images", 0) > 0:
            srcset_pct = round(img.get("with_srcset", 0) / img["total_images"] * 100)
            if srcset_pct < 50:
                recs.append(f"🖼️ Только {srcset_pct}% изображений имеют srcset — добавьте для адаптивной загрузки")
            if not img.get("has_webp"):
                recs.append("🖼️ Конвертируйте изображения в WebP для уменьшения размера на 30-50%")
            lazy_pct = round(img.get("lazy_loaded", 0) / img["total_images"] * 100)
            if lazy_pct < 50:
                recs.append(f"⏳ Только {lazy_pct}% изображений с loading='lazy' — добавьте отложенную загрузку")
            if img.get("missing_alt", 0) > 0:
                recs.append(f"📝 {img['missing_alt']} изображений без alt-текста")

        touch = result.get("touch_elements", {})
        if touch.get("score", 100) < 80:
            recs.append(
                f"👆 Увеличьте размер интерактивных элементов до {self.MIN_TOUCH_WIDTH}×{self.MIN_TOUCH_HEIGHT}px "
                f"(найдено {touch.get('small_elements', 0)} мелких)"
            )
        if touch.get("crowded_elements", 0) > 5:
            recs.append("👆 Увеличьте отступы между соседними ссылками (минимум 8px)")

        fonts = result.get("fonts", {})
        if fonts.get("score", 100) < 70:
            recs.append(f"🔤 Увеличьте размер шрифта до минимум {self.MIN_FONT_SIZE}px")

        layout = result.get("layout", {})
        if layout.get("has_large_fixed_elements"):
            recs.append(f"📐 {layout['large_fixed_count']} элементов с width > 400px — замените на max-width")
        if layout.get("tables_without_wrapper", 0) > 0:
            recs.append(f"📐 {layout['tables_without_wrapper']} таблиц без адаптивной обёртки — оберните в <div style='overflow-x:auto'>")

        if not result.get("media_queries", {}).get("has_media_queries"):
            recs.append("🎨 Добавьте CSS @media-запросы для адаптации под разные экраны")

        perf = result.get("performance", {})
        if not perf.get("is_lightweight") and perf.get("html_size_mb", 0) > 0:
            recs.append(f"⚡ Уменьшите размер HTML ({perf['html_size_mb']} МБ) — удалите лишние инлайн-стили и скрипты")

        turbo = result.get("turbo_pages", {})
        if not turbo.get("has_turbo_link") and not turbo.get("has_yandex_tableau"):
            recs.append("🚀 Настройте Турбо-страницы Яндекса для ускорения загрузки на мобильных")

        if not recs:
            recs.append("✅ Отличная мобильная адаптация! Страница полностью готова к Mobile-First Index Яндекса.")

        return recs[:12]

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "viewport": {"score": 0},
            "media_queries": {"score": 0},
            "touch_elements": {"score": 0},
            "fonts": {"score": 0},
            "images": {"score": 0},
            "layout": {"score": 0},
            "performance": {"score": 0},
            "turbo_pages": {"score": 0},
            "mobile_vs_desktop": {"score": 0},
            "errors": [message],
            "recommendations": ["Повторите попытку или проверьте доступность сайта."],
        }