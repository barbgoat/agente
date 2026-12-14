"""Verificação de domínios permitidos."""
from __future__ import annotations

from urllib.parse import urlparse



def host_of(url: str) -> str:
    try:
        return normalize_domain(urlparse(url).hostname or "")
    except ValueError:
        return ""


def domain_allowed(host: str, allowed: list[str]) -> bool:
    host = normalize_domain(host)
    if not host:
        return False
    return any(host == d or host.endswith("." + d) for d in allowed)


def url_allowed(url: str, allowed: list[str]) -> bool:
    if not url or not url.lower().startswith(("http://", "https://")):
        return False
    return domain_allowed(host_of(url), allowed)


def matching_domain(url_or_host: str, allowed: list[str]) -> str | None:
    """Devolve o domínio da lista que corresponde ao URL/host (ou None)."""
    host = host_of(url_or_host) if "://" in url_or_host else normalize_domain(url_or_host)
    for d in sorted(allowed, key=len, reverse=True):
        if host == d or host.endswith("." + d):
            return d
    return None


def normalize_domain(d: str) -> str:
    d = (d or "").strip().lower()
    for prefix in ("https://", "http://"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    d = d.split("/")[0].split(":")[0].split("?")[0]
    if d.startswith("www."):
        d = d[4:]
    return d
