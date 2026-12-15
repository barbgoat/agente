"""Pesquisa nos sites permitidos e leitura das páginas.

- Usa a pesquisa interna de cada site (search_url configurado ou detetado na página inicial).
- Reordena os resultados por relevância própria, porque muitas lojas fazem "OU" entre palavras e não ordenam.
- Guarda em memória as páginas lidas.
Limitação: sites que só mostram produtos via JavaScript ou com proteção anti-robô não funcionam.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import httpx

from ..dominio.dominios_web import host_of, matching_domain
from ..dominio.niveis import PAGINAS_EM_PARALELO
from ..dominio.texto import relevance
from ..extracao.html import Page, fallback_product_links, find_search_form, find_search_link, parse_html
from ..dominio.modelos import Site
from ..infra.config import Config
from ..infra.http import BlockedURL, ClienteHTTP

CACHE_TTL_S = 900     # páginas reaproveitadas entre pesquisas durante 15 min
CACHE_MAX = 400       # páginas guardadas no máximo
SEARCH_PATTERNS = (
    "/search?q={q}",
    "/pesquisa?q={q}",
    "/pesquisa/?q={q}",
    "/catalogsearch/result/?q={q}",
    "/?s={q}&post_type=product",
    "/search?search={q}",
    "/index.php?controller=search&s={q}",
    "/procurar?q={q}",
)


def _refused(erro: str) -> bool:
    """O site recusou o pedido (não vale a pena tentar outros URLs de pesquisa)."""
    return any(c in erro for c in ("HTTP 401", "HTTP 403", "HTTP 429", "HTTP 503", "robots"))


def clean_query(q: str) -> str:
    """Texto para o URL de pesquisa da loja: sem aspas, que em várias lojas anulam a pesquisa."""
    return " ".join(re.sub(r"[\"“”„«»]", " ", q).split()) or q


class WebSearcher(ClienteHTTP):
    def __init__(self, cfg: Config, transport: httpx.BaseTransport | None = None, log=None):
        super().__init__(cfg, transport)
        self._cache: dict[str, tuple[float, Page]] = {}  # chave -> (hora, página)
        self._search_tpl: dict[str, str] = {}
        self._item_sig: dict[str, tuple] = {}
        self.log = log or (lambda msg: None)
        self.avisos: list[str] = []   # problemas por site na última pesquisa (ex: HTTP 403)
        self._falhas: dict[str, str] = {}  # último erro de ligação por site

    # ------------------------------------------------------------------ páginas
    def fetch_page(self, url: str, query: str = "", is_search: bool = False) -> Page:
        key = f"{url}#{is_search}"
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < CACHE_TTL_S:
                return hit[1]
        dom = host_of(url)
        try:
            r = self.get(url)
            if r.status_code >= 400:
                page = Page(url, dom, erro=f"HTTP {r.status_code}")
            elif "html" not in r.headers.get("content-type", "html"):
                page = Page(url, dom, erro="não é HTML")
            else:
                site_dom = matching_domain(str(r.url), self.allowed) or dom
                page = parse_html(str(r.url), r.text, self.allowed, known_sig=self._item_sig.get(site_dom),
                                  query=query if is_search else None)
                page.domain = site_dom
                page.is_search, page.query = is_search, query
                if is_search and page.item_sig and site_dom not in self._item_sig:
                    self._item_sig[site_dom] = page.item_sig  # aprende a estrutura da lista deste site
        except (httpx.HTTPError, BlockedURL) as e:
            page = Page(url, dom, erro=str(e) or type(e).__name__)
        transitorio = page.erro and not page.erro.startswith(("HTTP 4", "Domínio", "Bloqueado", "Página demasiado"))
        if not transitorio:  # uma falha de rede não fica guardada: a próxima pesquisa tenta outra vez
            with self._lock:
                if len(self._cache) >= CACHE_MAX:
                    for k in sorted(self._cache, key=lambda k: self._cache[k][0])[: CACHE_MAX // 4]:
                        del self._cache[k]
                self._cache[key] = (time.monotonic(), page)
        return page

    # ------------------------------------------------------------------ URL de pesquisa
    def _base(self, site: Site) -> str:
        return f"https://www.{site.domain}" if site.domain.count(".") == 1 else f"https://{site.domain}"

    def _search_templates(self, site: Site) -> list[str]:
        if "{q}" in site.search_url:  # sem {q} não é um URL de pesquisa (ex: a página inicial): deteta-se sozinho
            return [site.search_url]
        if site.domain in self._search_tpl:
            return [self._search_tpl[site.domain]]
        base = self._base(site)
        tpls = []
        detected = self.detect_search(base + "/")
        if detected:
            tpls.append(detected)
        return tpls + [base + pat for pat in SEARCH_PATTERNS if base + pat not in tpls]

    def detect_search(self, home_url: str) -> str | None:
        """Lê a página inicial e descobre o URL de pesquisa (formulário GET ou link de pesquisa de exemplo)."""
        try:
            r = self.get(home_url)
        except (httpx.HTTPError, BlockedURL):
            return None
        if r.status_code >= 400:
            return None
        return find_search_form(str(r.url), r.text, self.allowed) or find_search_link(str(r.url), r.text, self.allowed)

    def test_site(self, site: Site, query: str = "disjuntor") -> str:
        """Diagnóstico para as Definições: o site responde e a pesquisa devolve produtos?"""
        try:
            r = self.get(self._base(site) + "/")
        except BlockedURL as e:
            return f"Falhou: {e}"
        except httpx.HTTPError as e:
            return f"Falhou: sem ligação ({type(e).__name__})"
        if r.status_code in (401, 403, 429, 503):
            return f"Falhou: o site recusa pedidos automáticos (HTTP {r.status_code}). Não é possível pesquisar aqui."
        page, items = self.search_site(site, query)
        ignorado = (f". O URL de pesquisa indicado ({site.search_url}) foi ignorado por não ter {{q}} no lugar das "
                    "palavras." if site.search_url and "{q}" not in site.search_url else "")
        if page is None:
            return "Falhou: não encontrei a pesquisa do site. Indique o URL de pesquisa com {q}" + (ignorado or ".")
        tpl = site.search_url if "{q}" in site.search_url else self._search_tpl.get(site.domain, "")
        if not items:
            porque = "a loja diz que não há resultados" if page.sem_resultados else "não reconheci a lista de produtos"
            return f"Atenção: a pesquisa responde mas sem produtos para '{query}' ({porque}). URL: {tpl}{ignorado}"
        return f"OK: pesquisa funciona ({len(items)} produtos para '{query}'). URL: {tpl}{ignorado}"

    # ------------------------------------------------------------------ pesquisa
    def search_site(self, site: Site, query: str) -> tuple[Page | None, list[dict]]:
        """Pesquisa um site. Devolve (página de resultados, itens {url, texto} pela ordem do site).

        Se a loja responder "sem resultados", devolve a página com a lista vazia (page.sem_resultados)."""
        erros = []
        q_site = clean_query(query)
        for tpl in self._search_templates(site):
            page = self.fetch_page(tpl.replace("{q}", quote_plus(q_site)), query=query, is_search=True)
            if page.erro:
                erros.append(page.erro)
                if _refused(page.erro):
                    break  # o site recusa: não insistir com outros padrões
                continue
            if page.sem_resultados:
                items = []  # não ir buscar links soltos (ex: "produtos recomendados") a uma página vazia
            else:
                items = page.items or [{"url": u, "texto": t} for u, t in fallback_product_links(page, query)]
                if not page.items:
                    page.items = items
            if items or "{q}" in site.search_url or site.domain in self._search_tpl:
                self._search_tpl.setdefault(site.domain, tpl)  # memoriza o padrão que funcionou
                return page, items
            if page.sem_resultados:
                return page, []  # a loja respondeu "sem resultados" (o padrão não fica memorizado)
        motivo = next((e for e in erros if _refused(e)), None)
        if motivo:
            aviso = f"{site.domain}: o site recusou ({motivo})"
            if aviso not in self.avisos:
                self.avisos.append(aviso)
        self._falhas[site.domain] = erros[-1] if erros else ""
        return None, []

    def _aviso_sem_produtos(self, site: Site, queries: list[str], vazio: bool) -> None:
        """Um aviso claro por site quando nenhuma consulta devolveu produtos."""
        if any(a.startswith(site.domain + ":") for a in self.avisos):
            return  # já há aviso deste site (ex: recusou)
        qs = ", ".join(f"'{q}'" for q in queries[:3]) + (" …" if len(queries) > 3 else "")
        if vazio:
            msg = f"a loja não encontrou produtos para {qs}"
        elif "{q}" in site.search_url or site.domain in self._search_tpl:
            msg = f"não reconheci produtos na página de resultados para {qs} (teste o site nas Definições)"
        else:
            falha = self._falhas.get(site.domain) or ""
            msg = (f"sem ligação ao site ({falha})" if falha and "HTTP" not in falha else
                   "não encontrei a pesquisa do site (indique o URL de pesquisa nas Definições)")
        self.avisos.append(f"{site.domain}: {msg}.")

    def adiantar(self, query: str, sites: list[Site] | None = None) -> None:
        """Faz já esta pesquisa nos sites (por omissão, todos; ex: enquanto o motor pensa nos outros termos). As páginas ficam
        em memória, e o search() seguinte aproveita-as. Os problemas são explicados nesse search()."""
        with ThreadPoolExecutor(max_workers=4) as ex:
            for f in [ex.submit(self.search_site, s, query) for s in (self.cfg.sites if sites is None else sites)]:
                f.exception()  # espera; uma falha aqui não interessa

    def search(self, queries: list[str], progress=None, pedido: str = "", sites: list[Site] | None = None,
               paginas: int | None = None) -> list[Page]:
        """Pesquisa todas as consultas em todos os sites (vários sites em paralelo; cada site com a sua
        pausa entre pedidos). Devolve páginas (listas de resultados + produtos), pela ordem dos sites.
        paginas: páginas de produto a ler por site (por omissão, web.paginas_por_site)."""
        self.avisos = []
        n = paginas or self.cfg.web.paginas_por_site
        sites = list(self.cfg.sites if sites is None else sites)
        if len(sites) <= 1:
            por_site = [self._search_one_site(s, queries, progress, pedido, n) for s in sites]
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(sites))) as ex:
                por_site = list(ex.map(lambda s: self._search_one_site(s, queries, progress, pedido, n), sites))
        pages, seen = [], set()
        for lst in por_site:
            for p in lst:
                if p.url not in seen:
                    seen.add(p.url)
                    pages.append(p)
        return pages

    def _pesquisas(self, site: Site, queries: list[str], ex: ThreadPoolExecutor, progress):
        """(página, itens) de cada consulta, por ordem. A primeira vai sozinha: é ela que descobre a pesquisa do site
        e a estrutura da lista, ou que mostra que o site recusa (e aí não se insiste)."""
        def uma(q: str) -> tuple[Page | None, list[dict]]:
            if progress:
                progress(f"A pesquisar em {site.domain}: {q}")
            return self.search_site(site, q)

        if not queries:
            return
        primeira = uma(queries[0])
        yield primeira
        if primeira[0] is None and any(a.startswith(site.domain) and "recusou" in a for a in self.avisos):
            return
        yield from ex.map(uma, queries[1:])

    def ler_paginas(self, urls: list[str], progress=None) -> list[Page]:
        """Lê várias páginas ao mesmo tempo e devolve-as pela mesma ordem."""
        def ler(u: str) -> Page:
            if progress:
                progress(f"A ler {u}")
            return self.fetch_page(u)

        with ThreadPoolExecutor(PAGINAS_EM_PARALELO) as ex:
            return list(ex.map(ler, urls))

    def _search_one_site(self, site: Site, queries: list[str], progress, pedido: str, n: int) -> list[Page]:
        pages: list[Page] = []
        seen: set[str] = set()
        candidates: dict[str, dict] = {}
        n_itens, vazio = 0, False
        try:
            with ThreadPoolExecutor(PAGINAS_EM_PARALELO) as ex:
                respostas = list(self._pesquisas(site, queries, ex, progress))
            for qi, (q, (spage, items)) in enumerate(zip(queries, respostas)):
                if spage is None:
                    continue
                vazio = vazio or spage.sem_resultados
                n_itens += len(items)
                if spage.url not in seen and spage.items:
                    seen.add(spage.url)
                    pages.append(spage)
                for pos, it in enumerate(items[:30]):
                    sc = relevance(it["texto"] + " " + it["url"], pedido or q, q) - pos * 0.002 - qi * 0.001
                    if it["url"] not in candidates or candidates[it["url"]]["score"] < sc:
                        candidates[it["url"]] = {"url": it["url"], "score": sc}
            if not n_itens:
                self._aviso_sem_produtos(site, queries, vazio)
            ranked = sorted(candidates.values(), key=lambda c: -c["score"])
            urls = [c["url"] for c in ranked[:n] if c["url"] not in seen and c["score"] > 0]
            pages += [p for p in self.ler_paginas(urls, progress) if not p.erro]
        except Exception as e:  # um site com problemas não estraga a pesquisa nos outros
            self.avisos.append(f"{site.domain}: erro inesperado ({type(e).__name__}: {str(e)[:120]}).")
        return pages
