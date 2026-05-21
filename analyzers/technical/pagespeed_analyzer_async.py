#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import time
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from analyzers.base_analyzer import BaseAnalyzer


class PageSpeedAnalyzerAsync(BaseAnalyzer):
    """
    Асинхронный анализатор скорости загрузки страницы.
    Оценивает серверные метрики, критичные для ранжирования в Яндексе (2026+):
      - Время до первого байта (TTFB) и общее время загрузки HTML
      - Размер HTML и эффективность сжатия (Brotli/Gzip/без сжатия)
      - Использование HTTP/2
      - Количество и типы внешних ресурсов (скрипты, стили, изображения, шрифты)
      - Оптимизация изображений (форматы WebP/AVIF, lazy load, размеры)
      - Наличие Турбо-страниц и заголовков кэширования (max-age, ETag)
      - Заголовки безопасности (HSTS)
      - Приблизительная оценка CLS через атрибуты width/height
    Дополняет Google PageSpeed Insights, фокусируясь на серверной стороне
    и специфических для Яндекса технологиях.
    """

    THRESHOLDS = {
        "ttfb_good": 0.5,
        "ttfb_medium": 1.0,
        "load_time_good": 1.5,
        "load_time_medium": 3.0,
        "html_size_good": 200,
        "html_size_medium": 500,
        "resource_count_medium": 50,
        "resource_count_high": 80,
        "max_age_min": 86400,
    }

    def __init__(self, headers: dict | None = None, client: httpx.AsyncClient = None, logger=None):
        super().__init__(client=client, logger=logger)
        self.headers = headers or {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept-Encoding": "gzip, deflate, br",
        }

    async def analyze(self, url: str) -> dict:
        result = {
            "success": True,
            "url": url,
            "score": 0,
            "level": "low",
            "ttfb_sec": None,
            "load_time_sec": None,
            "html_size_kb": None,
            "is_http2": False,
            "content_encoding": None,
            "uses_brotli": False,
            "uses_gzip": False,
            "resource_count": 0,
            "resource_breakdown": {},
            "image_metrics": {},
            "turbo_enabled": False,
            "cache_headers": {},
            "max_age_seconds": None,
            "security_headers": {},
            "crawler_errors": [],
            "recommendations": [],
        }

        client = self._client
        own_client = False
        if client is None:
            client = httpx.AsyncClient(
                headers=self.headers,
                timeout=httpx.Timeout(10.0),
                verify=False,
                follow_redirects=True,
            )
            own_client = True

        try:
            start_time = time.monotonic()
            response = await client.get(url)
            load_time = round(time.monotonic() - start_time, 3)

            if response.status_code != 200:
                return self._error_result(url, f"HTTP {response.status_code}")

            result["ttfb_sec"] = round(response.elapsed.total_seconds(), 3) if response.elapsed else None
            result["load_time_sec"] = load_time
            result["is_http2"] = response.http_version == "HTTP/2"
            html_content = response.text
            result["html_size_kb"] = round(len(response.content) / 1024, 1)
            result["content_encoding"] = response.headers.get("Content-Encoding", "").lower()
            result["uses_brotli"] = "br" in result["content_encoding"]
            result["uses_gzip"] = "gzip" in result["content_encoding"]

            soup = BeautifulSoup(html_content, "lxml")
            result["resource_count"], result["resource_breakdown"] = self._count_resources(soup)
            result["image_metrics"] = self._analyze_images(soup)
            result["turbo_enabled"] = self._check_turbo(soup)
            cache_info = self._check_cache_headers(response)
            result["cache_headers"] = cache_info
            result["max_age_seconds"] = self._extract_max_age(response)
            result["security_headers"] = self._check_security_headers(response)

            score = self._calculate_score(result)
            result["score"] = score
            result["level"] = "high" if score >= 80 else "medium" if score >= 50 else "low"
            result["recommendations"] = self._generate_recommendations(result)

        except Exception as e:
            return self._error_result(url, f"Критический сбой: {str(e)}")
        finally:
            if own_client:
                await client.aclose()

        return result

    # ------------------------------------------------------------------
    # Вспомогательные методы
    # ------------------------------------------------------------------
    def _count_resources(self, soup: BeautifulSoup) -> tuple[int, dict]:
        breakdown = {
            "scripts": 0,
            "styles": 0,
            "images": 0,
            "videos": 0,
            "iframes": 0,
            "fonts": 0,
            "other": 0,
        }
        try:
            breakdown["scripts"] = len(soup.find_all("script", src=True))
            breakdown["styles"] = len(soup.find_all("link", rel="stylesheet"))
            breakdown["images"] = len(soup.find_all("img", src=True))
            breakdown["videos"] = len(soup.find_all("video")) + len(soup.find_all("audio"))
            breakdown["iframes"] = len(soup.find_all("iframe"))
            font_links = soup.find_all("link", rel=re.compile(r".*", re.I))
            breakdown["fonts"] = sum(1 for f in font_links if f.get("href", "").endswith((".woff", ".woff2", ".ttf")))
            total = sum(breakdown.values())
        except Exception:
            total = 0
            breakdown = {}
        return total, breakdown

    def _analyze_images(self, soup: BeautifulSoup) -> dict:
        result = {
            "total_images": 0,
            "with_webp_or_avif": 0,
            "with_lazy": 0,
            "with_dimensions": 0,
            "has_picture": False,
        }
        try:
            images = soup.find_all("img")
            result["total_images"] = len(images)
            for img in images:
                src = img.get("src", "").lower()
                if ".webp" in src or ".avif" in src:
                    result["with_webp_or_avif"] += 1
                if img.get("loading") == "lazy":
                    result["with_lazy"] += 1
                if img.get("width") is not None and img.get("height") is not None:
                    result["with_dimensions"] += 1
            if soup.find("picture"):
                result["has_picture"] = True
        except Exception:
            pass
        return result

    def _check_turbo(self, soup: BeautifulSoup) -> bool:
        try:
            return bool(soup.find(
                "link", rel="alternate", type="application/rss+xml",
                href=re.compile(r"turbo"),
            ))
        except Exception:
            return False

    def _check_cache_headers(self, response: httpx.Response) -> dict:
        headers = response.headers
        return {
            "has_cache_control": "cache-control" in headers,
            "has_etag": "etag" in headers,
            "has_expires": "expires" in headers,
        }

    def _extract_max_age(self, response: httpx.Response) -> int | None:
        cache_control = response.headers.get("Cache-Control", "")
        match = re.search(r"max-age=(\d+)", cache_control)
        if match:
            return int(match.group(1))
        return None

    def _check_security_headers(self, response: httpx.Response) -> dict:
        return {
            "has_hsts": "strict-transport-security" in response.headers,
        }

    def _calculate_score(self, result: dict) -> int:
        score = 0

        ttfb = result.get("ttfb_sec")
        if ttfb is not None:
            if ttfb <= self.THRESHOLDS["ttfb_good"]:
                score += 15
            elif ttfb <= self.THRESHOLDS["ttfb_medium"]:
                score += 10
            else:
                score += 3

        load_time = result.get("load_time_sec")
        if load_time is not None:
            if load_time <= self.THRESHOLDS["load_time_good"]:
                score += 15
            elif load_time <= self.THRESHOLDS["load_time_medium"]:
                score += 10
            else:
                score += 3

        html_size = result.get("html_size_kb", 0)
        if result.get("uses_brotli"):
            score += 5
        elif result.get("uses_gzip"):
            score += 3
        if html_size <= self.THRESHOLDS["html_size_good"]:
            score += 10
        elif html_size <= self.THRESHOLDS["html_size_medium"]:
            score += 6
        else:
            score += 2

        if result["is_http2"]:
            score += 10

        res_count = result.get("resource_count", 0)
        if res_count <= 30:
            score += 10
        elif res_count <= self.THRESHOLDS["resource_count_medium"]:
            score += 6
        else:
            score += 2

        img = result.get("image_metrics", {})
        total_img = img.get("total_images", 0)
        if total_img == 0:
            score += 20
        else:
            w_ratio = img.get("with_webp_or_avif", 0) / total_img
            l_ratio = img.get("with_lazy", 0) / total_img
            d_ratio = img.get("with_dimensions", 0) / total_img
            score += round(w_ratio * 8)
            score += round(l_ratio * 6)
            score += round(d_ratio * 6)

        max_age = result.get("max_age_seconds")
        if max_age and max_age >= self.THRESHOLDS["max_age_min"]:
            score += 5
        elif max_age is not None:
            score += 2

        if result["turbo_enabled"]:
            score += 5

        if result.get("security_headers", {}).get("has_hsts"):
            score += 5

        return min(score, 100)

    def _generate_recommendations(self, result: dict) -> list[str]:
        recs = []

        ttfb = result.get("ttfb_sec")
        if ttfb is not None:
            if ttfb > self.THRESHOLDS["ttfb_medium"]:
                recs.append(f"🐌 Слишком долгий ответ сервера (TTFB {ttfb:.2f} с). Проверьте хостинг, используйте CDN, оптимизируйте backend.")
            elif ttfb > self.THRESHOLDS["ttfb_good"]:
                recs.append(f"⏳ TTFB ({ttfb:.2f} с) можно улучшить до ≤0.5 с.")

        load_time = result.get("load_time_sec")
        if load_time is not None:
            if load_time > self.THRESHOLDS["load_time_medium"]:
                recs.append(f"⏱️ Полная загрузка HTML ({load_time:.2f} с) превышает 3 с.")
            elif load_time > self.THRESHOLDS["load_time_good"]:
                recs.append(f"⏱️ Общее время ({load_time:.2f} с) стоит сократить до 1.5 с.")

        if not result.get("uses_brotli") and not result.get("uses_gzip"):
            recs.append("📦 Включите сжатие Brotli (предпочтительно) или Gzip на сервере.")
        elif not result.get("uses_brotli"):
            recs.append("📦 Перейдите на Brotli — он эффективнее Gzip и приветствуется Яндексом.")

        if not result.get("is_http2"):
            recs.append("🚀 Включите HTTP/2 для ускорения загрузки ресурсов.")

        res_count = result.get("resource_count", 0)
        if res_count > self.THRESHOLDS["resource_count_high"]:
            recs.append(f"📉 Очень много внешних ресурсов ({res_count}) — объедините и минимизируйте CSS/JS.")
        elif res_count > self.THRESHOLDS["resource_count_medium"]:
            recs.append(f"📉 Много ресурсов ({res_count}) — оптимизируйте подключение файлов.")

        img = result.get("image_metrics", {})
        total_img = img.get("total_images", 0)
        if total_img > 0:
            if img.get("with_webp_or_avif", 0) < total_img:
                recs.append("🖼️ Переведите изображения в WebP или AVIF — это снизит вес и улучшит LCP.")
            if img.get("with_lazy", 0) < total_img:
                recs.append("🖼️ Включите атрибут loading=\"lazy\" для изображений вне первого экрана.")
            if img.get("with_dimensions", 0) < total_img:
                recs.append("📐 Укажите width и height у всех изображений, чтобы предотвратить сдвиги (CLS).")

        if not result.get("turbo_enabled"):
            recs.append("🚀 Внедрите Яндекс.Турбо для мгновенной загрузки на мобильных.")

        max_age = result.get("max_age_seconds")
        if max_age is None:
            recs.append("🗄️ Настройте Cache-Control с max-age для статических ресурсов.")
        elif max_age < self.THRESHOLDS["max_age_min"]:
            recs.append(f"🗄️ Увеличьте max-age (сейчас {max_age} с) – минимум 1 день для статики.")

        if not recs:
            recs.append("✅ Серверная производительность на высоте! Рекомендуем также проверить Google PageSpeed Insights для анализа Core Web Vitals.")

        return recs[:10]

    def _error_result(self, url: str, message: str) -> dict:
        return {
            "success": False,
            "url": url,
            "error": message,
            "score": 0,
            "level": "low",
            "ttfb_sec": None,
            "load_time_sec": None,
            "html_size_kb": None,
            "is_http2": False,
            "content_encoding": None,
            "uses_brotli": False,
            "uses_gzip": False,
            "resource_count": 0,
            "resource_breakdown": {},
            "image_metrics": {},
            "turbo_enabled": False,
            "cache_headers": {},
            "max_age_seconds": None,
            "security_headers": {},
            "crawler_errors": [message],
            "recommendations": ["Повторите попытку позже."],
        }