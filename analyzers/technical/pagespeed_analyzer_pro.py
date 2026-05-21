#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Google PageSpeed Insights API v5 — асинхронный анализатор.
Наследует BaseAnalyzer для единообразия, но использует внешний API.
"""

import json
from urllib.parse import urlencode

import httpx
from analyzers.base_analyzer import BaseAnalyzer


class PageSpeedAnalyzerPro(BaseAnalyzer):
    """
    Анализатор на базе Google PageSpeed Insights API (v5).
    Даёт официальную оценку производительности, Core Web Vitals
    и рекомендации от Google. Дополняет серверный PageSpeedAnalyzerAsync.

    Возвращает как лабораторные данные (Lighthouse), так и реальные
    полевые данные (Chrome UX Report), если они доступны.

    Поддерживаются стратегии: 'desktop' и 'mobile'.
    """

    BASE_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

    def __init__(
        self,
        api_key: str | None = None,
        headers: dict | None = None,
        client: httpx.AsyncClient = None,
        logger=None,
    ):
        super().__init__(client=client, logger=logger)
        self.api_key = api_key
        self.headers = headers or {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }

    async def analyze(self, url: str, strategy: str = "mobile") -> dict:
        """
        Выполняет анализ через Google PSI API.

        :param url: Полный URL страницы для проверки.
        :param strategy: 'desktop' или 'mobile'.
        :return: Словарь с success, score, level, лабораторными и полевыми CWV, рекомендациями.
        """
        if strategy not in ("desktop", "mobile"):
            return self._error_result(url, "strategy должен быть 'desktop' или 'mobile'")

        result = {
            "success": True,
            "url": url,
            "strategy": strategy,
            "performance_score": None,
            "score": 0,
            "level": "low",
            "lab_data": {
                "lcp_ms": None,
                "inp_ms": None,
                "cls": None,
                "fcp_ms": None,
                "ttfb_ms": None,
                "speed_index_ms": None,
                "inp_source": None,
            },
            "field_data": None,
            "scores_by_category": {},
            "recommendations": [],
            "errors": [],
        }

        client = self._client
        own_client = False
        if client is None:
            client = httpx.AsyncClient(
                headers=self.headers,
                timeout=httpx.Timeout(30.0),
                verify=False,
                follow_redirects=True,
            )
            own_client = True

        try:
            params = {"url": url, "strategy": strategy}
            if self.api_key:
                params["key"] = self.api_key

            resp = await client.get(self.BASE_URL, params=params)
            resp.raise_for_status()
            data = resp.json()

            if "error" in data:
                err_msg = data["error"].get("message", "Неизвестная ошибка API")
                result["errors"].append(err_msg)
                result["success"] = False
                return result

            lighthouse = data.get("lighthouseResult", {})
            audits = lighthouse.get("audits", {})
            categories = lighthouse.get("categories", {})

            # Лабораторные Core Web Vitals
            result["lab_data"]["lcp_ms"] = self._extract_numeric(audits, "largest-contentful-paint")
            result["lab_data"]["cls"] = self._extract_numeric(audits, "cumulative-layout-shift")
            result["lab_data"]["fcp_ms"] = self._extract_numeric(audits, "first-contentful-paint")
            result["lab_data"]["ttfb_ms"] = self._extract_numeric(audits, "server-response-time")
            result["lab_data"]["speed_index_ms"] = self._extract_numeric(audits, "speed-index")

            # INP: пробуем родной, иначе подменяем Total Blocking Time
            inp = self._extract_numeric(audits, "interaction-to-next-paint")
            if inp is not None:
                result["lab_data"]["inp_ms"] = inp
                result["lab_data"]["inp_source"] = "native"
            else:
                tbt = self._extract_numeric(audits, "total-blocking-time")
                if tbt is not None:
                    result["lab_data"]["inp_ms"] = tbt
                    result["lab_data"]["inp_source"] = "tbt_proxy"

            # Общая оценка (performance_score) 0–1 → 0–100
            perf_cat = categories.get("performance", {})
            raw_score = perf_cat.get("score")
            result["performance_score"] = raw_score
            result["score"] = round((raw_score or 0) * 100)

            # Баллы по остальным категориям
            result["scores_by_category"] = {
                cat_id: {"title": cat_data.get("title"), "score": cat_data.get("score")}
                for cat_id, cat_data in categories.items()
            }

            # Уровень
            result["level"] = "high" if result["score"] >= 80 else "medium" if result["score"] >= 50 else "low"

            # Полевые данные CrUX (из loadingExperience)
            loading = data.get("loadingExperience", {})
            if loading and "metrics" in loading:
                field_metrics = {}
                for metric, info in loading["metrics"].items():
                    field_metrics[metric] = {
                        "percentile": info.get("percentile"),
                        "category": info.get("category"),
                        "distributions": info.get("distributions"),
                    }
                result["field_data"] = field_metrics

            # Рекомендации: только важные аудиты (opportunities, diagnostics)
            important_audits = []
            for audit_id, audit_data in audits.items():
                if not audit_data.get("details") or not audit_data.get("title"):
                    continue
                score_display = audit_data.get("scoreDisplayMode", "")
                if score_display in ("notApplicable", "manual"):
                    continue
                important_audits.append({
                    "id": audit_id,
                    "title": audit_data.get("title"),
                    "description": audit_data.get("description"),
                    "display_value": audit_data.get("displayValue"),
                    "score": audit_data.get("score"),
                })
            important_audits.sort(key=lambda a: a["score"] if isinstance(a["score"], (int, float)) else 0.5)
            result["recommendations"] = important_audits[:10]

        except httpx.HTTPError as e:
            result["success"] = False
            result["errors"].append(f"Ошибка HTTP: {e}")
        except (httpx.TimeoutException, httpx.ConnectError) as e:
            result["success"] = False
            result["errors"].append(f"Ошибка сети: {e}")
        except Exception as e:
            result["success"] = False
            result["errors"].append(f"Неизвестная ошибка: {e}")
        finally:
            if own_client:
                await client.aclose()

        return result

    def _extract_numeric(self, audits: dict, audit_id: str) -> float | None:
        """Извлекает numericValue из указанного аудита Lighthouse."""
        audit = audits.get(audit_id)
        if not audit or "numericValue" not in audit:
            return None
        return audit["numericValue"]

    def _error_result(self, url: str, message: str) -> dict:
        """Генерирует результат для некорректных параметров."""
        return {
            "success": False,
            "url": url,
            "error": message,
            "performance_score": None,
            "score": 0,
            "level": "low",
            "lab_data": {},
            "field_data": None,
            "scores_by_category": {},
            "recommendations": [],
            "errors": [message],
        }