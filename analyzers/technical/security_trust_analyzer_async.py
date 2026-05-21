#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import socket
import ssl
import re
from datetime import datetime
from urllib.parse import urlparse
import httpx
from analyzers.base_analyzer import BaseAnalyzer


class DomainAnalyzerAsync(BaseAnalyzer):
    """Асинхронный анализатор информации о домене, SSL и базовых параметров"""

    def __init__(self, client: httpx.AsyncClient = None, logger=None):
        super().__init__(client=client, logger=logger)
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }

    async def analyze(self, url: str) -> dict:
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path
        clean_domain = domain.replace('www.', '')

        ssl_task = self.check_ssl(domain)
        whois_task = self.get_whois(clean_domain)
        server_task = self._check_server_response(url)
        www_task = self._check_www_redirect(clean_domain)
        favicon_task = self._check_favicon(url)

        ssl_result, whois_result, server_result, www_result, favicon_result = await asyncio.gather(
            ssl_task, whois_task, server_task, www_task, favicon_task
        )

        results = {
            'domain': clean_domain,
            'full_url': url,
            'ssl': ssl_result,
            'whois': whois_result,
            'server_response': server_result,
            'www_redirect': www_result,
            'favicon': favicon_result
        }
        results['score'] = self.calculate_score(results)
        return results

    # ------------------------------------------------------------------
    # SSL проверка
    # ------------------------------------------------------------------
    async def check_ssl(self, domain: str) -> dict:
        """Асинхронная проверка SSL сертификата"""
        try:
            # Проверяем доступность HTTPS через fetch_page
            https_ok = await self.fetch_page(f"https://{domain}", timeout=5.0, max_retries=1) is not None
            if not https_ok:
                return {
                    'valid': False,
                    'https_available': False,
                    'error': 'HTTPS недоступен',
                    'status': 'critical'
                }

            # Получаем сертификат через run_in_executor
            loop = asyncio.get_event_loop()
            cert = await loop.run_in_executor(None, self._get_ssl_cert, domain)

            if not cert:
                return {
                    'valid': False,
                    'https_available': True,
                    'error': 'Не удалось получить сертификат',
                    'status': 'critical'
                }

            not_before = datetime.strptime(cert['notBefore'], '%b %d %H:%M:%S %Y %Z')
            not_after = datetime.strptime(cert['notAfter'], '%b %d %H:%M:%S %Y %Z')
            now = datetime.now()
            days_left = (not_after - now).days

            issuer = dict(x[0] for x in cert['issuer'])
            issuer_name = issuer.get('organizationName', 'Unknown')

            return {
                'valid': True,
                'https_available': True,
                'issuer': issuer_name,
                'subject': dict(x[0] for x in cert['subject']).get('commonName', ''),
                'issued': not_before.strftime('%Y-%m-%d'),
                'expires': not_after.strftime('%Y-%m-%d'),
                'days_left': days_left,
                'status': 'good' if days_left > 30 else 'warning' if days_left > 7 else 'critical'
            }
        except Exception as e:
            return {
                'valid': False,
                'https_available': False,
                'error': str(e),
                'status': 'critical'
            }

    def _get_ssl_cert(self, domain: str) -> dict | None:
        """Блокирующий SSL handshake (выполняется в executor)"""
        try:
            context = ssl.create_default_context()
            with socket.create_connection((domain, 443), timeout=5) as sock:
                with context.wrap_socket(sock, server_hostname=domain) as ssock:
                    return ssock.getpeercert()
        except Exception:
            return None

    # ------------------------------------------------------------------
    # WHOIS
    # ------------------------------------------------------------------
    async def get_whois(self, domain: str) -> dict:
        """Асинхронный WHOIS запрос"""
        try:
            punycode_domain = self.encode_to_punycode(domain)
            loop = asyncio.get_event_loop()
            whois_text = await loop.run_in_executor(None, self._do_whois_query, punycode_domain)

            if not whois_text:
                return {
                    'success': False,
                    'error': 'Нет ответа от WHOIS сервера',
                    'registrar': 'Не указан',
                    'creation_date': 'Скрыто (приватность домена)',
                    'expiration_date': 'Скрыто (приватность домена)',
                    'days_to_expire': None,
                    'status': 'unknown',
                    'name_servers': []
                }

            if "No entries found" in whois_text or "not found" in whois_text.lower():
                return {
                    'success': False,
                    'error': 'Домен не найден',
                    'registrar': 'Не указан',
                    'creation_date': 'Скрыто (приватность домена)',
                    'expiration_date': 'Скрыто (приватность домена)',
                    'days_to_expire': None,
                    'status': 'unknown',
                    'name_servers': []
                }

            return self._parse_whois_response(whois_text, punycode_domain)

        except Exception as e:
            return {
                'success': False,
                'error': str(e),
                'registrar': 'Не указан',
                'creation_date': 'Скрыто (приватность домена)',
                'expiration_date': 'Скрыто (приватность домена)',
                'days_to_expire': None,
                'status': 'unknown',
                'name_servers': []
            }

    def _do_whois_query(self, domain: str) -> str | None:
        """Блокирующий WHOIS socket запрос"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(15)
            sock.connect(('whois.ripn.net', 43))
            sock.send(f"{domain}\r\n".encode())
            response = b""
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                response += data
            sock.close()
            return response.decode('utf-8', errors='ignore')
        except Exception:
            return None

    def _parse_whois_response(self, whois_text: str, punycode_domain: str) -> dict:
        creation_date = None
        expiration_date = None
        registrar = None
        name_servers = []
        domain_status = None

        for line in whois_text.split('\n'):
            line_lower = line.lower()
            if 'created:' in line_lower:
                match = re.search(r'created:\s*([\d\-T:Z]+)', line, re.IGNORECASE)
                if match:
                    raw_date = match.group(1)
                    creation_date = raw_date.split('T')[0] if 'T' in raw_date else raw_date
            if 'paid-till:' in line_lower:
                match = re.search(r'paid-till:\s*([\d\-T:Z]+)', line, re.IGNORECASE)
                if match:
                    raw_date = match.group(1)
                    expiration_date = raw_date.split('T')[0] if 'T' in raw_date else raw_date
            if 'registrar:' in line_lower:
                match = re.search(r'registrar:\s*(.+)', line, re.IGNORECASE)
                if match:
                    registrar = match.group(1).strip()
            if 'nserver:' in line_lower:
                match = re.search(r'nserver:\s*(\S+)', line, re.IGNORECASE)
                if match:
                    ns = match.group(1).rstrip('.')
                    name_servers.append(ns)
            if 'state:' in line_lower:
                match = re.search(r'state:\s*(.+)', line, re.IGNORECASE)
                if match:
                    domain_status = match.group(1).strip()

        display_domain = self.decode_punycode(punycode_domain)
        days_to_expire = None
        if expiration_date:
            try:
                exp_date = datetime.strptime(expiration_date, '%Y-%m-%d')
                days_to_expire = (exp_date - datetime.now()).days
            except Exception:
                pass

        return {
            'success': True,
            'registrar': registrar or 'RUCENTER-RF',
            'creation_date': creation_date or 'Не указана',
            'expiration_date': expiration_date or 'Не указана',
            'days_to_expire': days_to_expire,
            'status': 'good' if days_to_expire and days_to_expire > 90 else ('warning' if days_to_expire and days_to_expire > 30 else 'critical'),
            'name_servers': name_servers[:5],
            'domain_status': domain_status,
            'domain_display': display_domain
        }

    def encode_to_punycode(self, domain: str) -> str:
        try:
            if domain.startswith('xn--'):
                return domain
            return domain.encode('idna').decode('ascii')
        except Exception:
            return domain

    def decode_punycode(self, domain: str) -> str:
        try:
            if domain.startswith('xn--'):
                return domain.encode('ascii').decode('idna')
            return domain
        except Exception:
            return domain

    # ------------------------------------------------------------------
    # Проверка HTTP ответа
    # ------------------------------------------------------------------
    async def _check_server_response(self, url: str) -> dict:
        """Асинхронная проверка HTTP ответа сервера"""
        try:
            # Используем общий клиент или временный
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as c:
                    response = await c.get(url)
                    status_code = response.status_code
                    headers = response.headers
            else:
                response = await client.get(url)
                status_code = response.status_code
                headers = response.headers

            status = 'good'
            if status_code >= 500:
                status = 'critical'
            elif status_code >= 400:
                status = 'warning'

            return {
                'status_code': status_code,
                'status': status,
                'server': headers.get('Server', 'Unknown'),
                'content_type': headers.get('Content-Type', 'Unknown'),
                'content_length': headers.get('Content-Length', 'Unknown')
            }
        except Exception as e:
            return {
                'status_code': 0,
                'status': 'critical',
                'error': str(e)
            }

    # ------------------------------------------------------------------
    # WWW редирект
    # ------------------------------------------------------------------
    async def _check_www_redirect(self, domain: str) -> dict:
        results = {'www': {}, 'non_www': {}, 'preferred': 'unknown'}
        www_url = f"https://www.{domain}"
        non_www_url = f"https://{domain}"

        client = self._client
        if client is None:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as c:
                www_result = await self._check_redirect(c, www_url)
                non_www_result = await self._check_redirect(c, non_www_url)
        else:
            www_result = await self._check_redirect(client, www_url)
            non_www_result = await self._check_redirect(client, non_www_url)

        results['www'] = www_result
        results['non_www'] = non_www_result

        if results['non_www']['status'] == 200 and results['www']['status'] in [301, 302]:
            results['preferred'] = 'non-www (www редиректит на без www)'
            results['canonical'] = non_www_url
        elif results['www']['status'] == 200 and results['non_www']['status'] in [301, 302]:
            results['preferred'] = 'www (без www редиректит на www)'
            results['canonical'] = www_url
        elif results['non_www']['status'] == 200 and results['www']['status'] == 200:
            results['preferred'] = 'warning: доступны обе версии (нужен canonical)'
            results['canonical'] = 'duplicate'

        return results

    async def _check_redirect(self, client: httpx.AsyncClient, url: str) -> dict:
        try:
            response = await client.get(url)
            return {
                'status': response.status_code,
                'location': response.headers.get('Location', '')
            }
        except Exception:
            return {'status': 0, 'error': 'Failed'}

    # ------------------------------------------------------------------
    # Favicon
    # ------------------------------------------------------------------
    async def _check_favicon(self, base_url: str) -> dict:
        parsed = urlparse(base_url)
        favicon_url = f"{parsed.scheme}://{parsed.netloc}/favicon.ico"
        try:
            client = self._client
            if client is None:
                async with httpx.AsyncClient(timeout=3.0) as c:
                    response = await c.get(favicon_url)
                    status_code = response.status_code
                    headers = response.headers
                    content = response.content
            else:
                response = await client.get(favicon_url)
                status_code = response.status_code
                headers = response.headers
                content = response.content

            if status_code == 200:
                return {
                    'exists': True,
                    'url': favicon_url,
                    'size': len(content),
                    'content_type': headers.get('Content-Type', 'Unknown')
                }
            return {'exists': False, 'url': favicon_url, 'status': status_code}
        except Exception:
            return {'exists': False, 'url': favicon_url, 'error': 'Failed to load'}

    # ------------------------------------------------------------------
    # Итоговый скор
    # ------------------------------------------------------------------
    def calculate_score(self, results: dict) -> int:
        score = 0
        if results['ssl'].get('valid') and results['ssl'].get('https_available'):
            score += 20
            if results['ssl'].get('days_left', 0) > 30:
                score += 10

        whois_data = results['whois']
        if whois_data.get('success'):
            if whois_data.get('creation_date') not in ['Не указана', 'Скрыто']:
                score += 10
            if whois_data.get('expiration_date') not in ['Не указана', 'Скрыто']:
                score += 10
                if whois_data.get('days_to_expire') and whois_data.get('days_to_expire') > 90:
                    score += 5
            if whois_data.get('registrar') not in ['Не указан', 'Скрыто']:
                score += 5

        if results['server_response'].get('status_code') == 200:
            score += 20

        if 'warning' not in results['www_redirect'].get('preferred', ''):
            score += 15

        if results['favicon'].get('exists'):
            score += 15

        return min(score, 100)