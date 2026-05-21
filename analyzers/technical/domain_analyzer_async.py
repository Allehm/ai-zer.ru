#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Domain, SSL, WHOIS analyzer (адаптирован)."""

import asyncio, socket, ssl, re, logging
from datetime import datetime
from urllib.parse import urlparse
import httpx
from analyzers.base_analyzer import BaseAnalyzer


class DomainAnalyzerAsync(BaseAnalyzer):
    def __init__(self, client=None, logger=None):
        super().__init__(client=client, logger=logger)

    async def analyze(self, url: str) -> dict:
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path
        clean_domain = domain.replace('www.', '')

        ssl_task = self.check_ssl(domain)
        whois_task = self.get_whois(clean_domain)
        server_task = self._check_server_response(url)
        www_task = self._check_www_redirect(clean_domain)
        favicon_task = self._check_favicon(url)

        ssl_res, whois_res, server_res, www_res, favicon_res = await asyncio.gather(
            ssl_task, whois_task, server_task, www_task, favicon_task
        )
        return {
            'domain': clean_domain, 'full_url': url,
            'ssl': ssl_res, 'whois': whois_res,
            'server_response': server_res, 'www_redirect': www_res,
            'favicon': favicon_res,
            'score': self.calculate_score(...)
        }

    async def check_ssl(self, domain: str) -> dict:
        # использует self.fetch_page для проверки HTTPS
        resp = await self.fetch_page(f"https://{domain}", timeout=5.0)
        # и затем socket в executor для сертификата
        ...

    async def _check_server_response(self, url: str) -> dict:
        html = await self.fetch_page(url, timeout=5.0, max_retries=1)
        # парсинг ответа через self._client
        ...

    # WHOIS через loop.run_in_executor (без изменений)