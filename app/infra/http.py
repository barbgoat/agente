"""Pedidos HTTP, apenas aos domínios permitidos.

- Segue redirecionamentos manualmente e bloqueia qualquer salto para fora dos domínios.
- Respeita robots.txt (configurável) e espera um pouco entre pedidos ao mesmo site.
"""
from __future__ import annotations

import threading
import time
from urllib.parse import urljoin, urlparse

import httpx

from .config import Config
from .robots import Robots
from ..dominio.dominios_web import url_allowed

PROGRAMA = "PesquisaReferencias"  # o nome a que os sites se podem dirigir no robots.txt
USER_AGENT = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {PROGRAMA}/1.0"
MAX_BYTES = 4_000_000
MIN_INTERVAL_S = 0.3  # entre pedidos ao mesmo site
RETRIES = 2           # novas tentativas em falhas de rede passageiras
_TRANSIENT = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError)


class BlockedURL(Exception):
    pass


class ClienteHTTP:
    def __init__(self, cfg: Config, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.allowed = cfg.allowed_domains
        self.client = httpx.Client(timeout=cfg.web.timeout_s, follow_redirects=False, transport=transport,
                                   headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-PT,pt;q=0.9,en;q=0.6"})
        self._robots: dict[str, Robots | None] = {}
        self._last_hit: dict[str, float] = {}
        self._lock = threading.Lock()
        self.delay = MIN_INTERVAL_S if transport is None else 0.0

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------------ HTTP seguro
    def _robots_ok(self, url: str) -> bool:
        if not self.cfg.web.respeitar_robots:
            return True
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            try:
                r = self._ler_robots(base + "/robots.txt")
                self._robots[base] = Robots(r.text) if r is not None and r.status_code == 200 else None
            except httpx.HTTPError:
                self._robots[base] = None  # sem robots.txt -> permitido
        rp = self._robots[base]
        return rp is None or rp.permite(PROGRAMA, url)

    def _ler_robots(self, url: str) -> httpx.Response | None:
        """O robots.txt, seguindo até 5 redirecionamentos (só dentro dos domínios permitidos)."""
        for _ in range(6):
            r = self.client.get(url)
            if not (r.is_redirect and r.headers.get("location")):
                return r
            url = urljoin(url, r.headers["location"])
            if not url_allowed(url, self.allowed):
                break
        return None

    def _throttle(self, host: str) -> None:
        """Pausa mínima entre pedidos ao mesmo site (segura com vários sites em paralelo)."""
        if not self.delay:
            return
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._last_hit.get(host, 0) + self.delay)
            self._last_hit[host] = slot
        if slot > now:
            time.sleep(slot - now)

    def _get_once(self, url: str) -> httpx.Response:
        """GET com novas tentativas em falhas passageiras (timeout, ligação cortada, 502/504)."""
        for attempt in range(RETRIES + 1):
            last = attempt == RETRIES
            try:
                r = self.client.get(url)
            except _TRANSIENT:
                if last:
                    raise
            else:
                if r.status_code not in (502, 504) or last:
                    return r
            if self.delay:
                time.sleep(0.7 * (attempt + 1))
        raise httpx.ConnectError(f"sem resposta: {url}")  # não chega aqui

    def get(self, url: str, max_bytes: int = MAX_BYTES) -> httpx.Response:
        """GET só a domínios permitidos; redirecionamentos verificados um a um."""
        for _ in range(6):
            if not url_allowed(url, self.allowed):
                raise BlockedURL(f"Domínio não permitido: {url}")
            if not self._robots_ok(url):
                raise BlockedURL(f"Bloqueado por robots.txt: {url}")
            self._throttle(urlparse(url).netloc)
            r = self._get_once(url)
            if r.is_redirect and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            if len(r.content) > max_bytes:
                raise BlockedURL(f"Página demasiado grande: {url}")
            return r
        raise BlockedURL(f"Demasiados redirecionamentos: {url}")
