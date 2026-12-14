"""Pesquisa web feita pela própria app, apenas nos domínios permitidos.

- Usa a pesquisa interna de cada site (search_url configurado ou detetado na página inicial).
- Deteta a lista de resultados (bloco repetido de produtos) e reordena-a por relevância própria,
  porque muitas lojas fazem "OU" entre palavras e não ordenam por relevância.
- Segue redirecionamentos manualmente e bloqueia qualquer salto para fora dos domínios.
- Respeita robots.txt (configurável) e espera um pouco entre pedidos ao mesmo site.
- Extrai dados de produto: JSON-LD schema.org/Product, título, texto (sem menus), PDFs.
Limitação: sites que só mostram produtos via JavaScript ou com proteção anti-robô não funcionam.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from .config import Config, Site
from .domains import host_of, matching_domain, url_allowed
from .embeddings import normalize_text

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PesquisaReferencias/1.0"
MAX_BYTES = 4_000_000
TEXT_LIMIT = 3500
MIN_INTERVAL_S = 0.3  # entre pedidos ao mesmo site
PAGINAS_EM_PARALELO = 3  # de cada site (com a pausa acima entre o início de cada pedido)
CACHE_TTL_S = 900     # páginas reaproveitadas entre pesquisas durante 15 min
CACHE_MAX = 400       # páginas guardadas no máximo
RETRIES = 2           # novas tentativas em falhas de rede passageiras
_TRANSIENT = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError)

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
SKIP_PATH = re.compile(
    r"/(cart|carrinho|checkout|login|entrar|account|conta|register|registo|wishlist|contact|contacto|"
    r"blog|news|noticias|faq|help|ajuda|about|sobre|privacy|privacidade|terms|termos|cookies?|"
    r"search|pesquisa|catalogsearch|brands?|marcas?|campanhas?|lojas?)(/|$|\?)", re.I)
PRODUCT_HINT = re.compile(r"/(p|product|products|produto|produtos|item|artigo|art|dp|pd)/|\.html?$|-p-\d|[_-]\d{4,}", re.I)
SEARCH_LINK = re.compile(r"/(search|pesquisa|procura|procurar|busca|zoeken|suche)[^?#]*\?", re.I)
_SEARCH_NAMES = ("q", "s", "search", "searchterm", "query", "keyword", "keywords", "k", "term", "text", "search_query")
NO_RESULTS = re.compile(r"\b(0|zero|nenhum) (resultados?|produtos?|artigos?) (encontrad|para)|sem resultados|"
                        r"n[ãa]o (foram encontrad|encontr[áa]mos|h[áa] resultados|existem resultados)|"
                        r"no (results|products) (found|match)|your search returned no", re.I)
FOCUS_WORDS = ("ref", "referência", "referencia", "código", "codigo", "gtin", "ean", "mpn", "fabricante",
               "preço", "preco", "€", "características", "especificações", "datasheet", "ficha técnica")


class BlockedURL(Exception):
    pass


@dataclass
class Page:
    url: str
    domain: str
    titulo: str = ""
    texto: str = ""
    produto: dict = field(default_factory=dict)      # dados JSON-LD Product
    pdfs: list[str] = field(default_factory=list)
    pdf_nomes: dict = field(default_factory=dict)     # url -> texto do link (ex: "Ficha técnica")
    links: list[tuple[str, str]] = field(default_factory=list)  # (url, texto da âncora)
    items: list[dict] = field(default_factory=list)  # lista de resultados detetada: {"url", "texto"}
    item_sig: tuple | None = None                     # assinatura HTML da lista de resultados
    is_search: bool = False
    query: str = ""
    erro: str | None = None
    sem_resultados: bool = False                      # a loja respondeu "não foram encontrados produtos"

    def as_source(self, terms: list[str] | None = None, limit: int = TEXT_LIMIT) -> str:
        parts = [f"URL: {self.url}", f"Fornecedor: {self.domain}"]
        if self.is_search:
            # página de resultados: só a lista (sem o eco do termo pesquisado, que não confirma nada)
            parts.append("Tipo: lista de resultados da pesquisa do site")
            for i, it in enumerate(self.items[:20], 1):
                parts.append(f"- {strip_echo(it['texto'], self.query)} | {it['url']}")
            if not self.items:
                parts.append("(sem produtos na lista)")
            return "\n".join(parts)
        if self.titulo:
            parts.append(f"Título: {self.titulo}")
        if self.produto:
            parts.append("Dados de produto: " + json.dumps(self.produto, ensure_ascii=False)[:1500])
        if self.pdfs:
            parts.append("PDFs: " + " | ".join(
                (f"{self.pdf_nomes[u]}: {u}" if self.pdf_nomes.get(u) else u) for u in self.pdfs[:8]))
        parts.append("Texto: " + focus_text(self.texto, terms or [], limit))
        return "\n".join(parts)


class WebSearcher:
    def __init__(self, cfg: Config, transport: httpx.BaseTransport | None = None, log=None):
        self.cfg = cfg
        self.allowed = cfg.allowed_domains
        self.client = httpx.Client(timeout=cfg.web.timeout_s, follow_redirects=False, transport=transport,
                                   headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-PT,pt;q=0.9,en;q=0.6"})
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._cache: dict[str, tuple[float, Page]] = {}  # chave -> (hora, página)
        self._search_tpl: dict[str, str] = {}
        self._item_sig: dict[str, tuple] = {}
        self._last_hit: dict[str, float] = {}
        self._lock = threading.Lock()
        self.log = log or (lambda msg: None)
        self.avisos: list[str] = []   # problemas por site na última pesquisa (ex: HTTP 403)
        self._falhas: dict[str, str] = {}  # último erro de ligação por site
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
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.client.get(base + "/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[base] = rp
                else:
                    self._robots[base] = None  # sem robots.txt -> permitido
            except httpx.HTTPError:
                self._robots[base] = None
        rp = self._robots[base]
        return rp is None or rp.can_fetch(USER_AGENT, url)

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
        if site.search_url:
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
        if page is None:
            return "Falhou: não encontrei a pesquisa do site. Indique o URL de pesquisa com {q}."
        tpl = site.search_url or self._search_tpl.get(site.domain, "")
        if not items:
            porque = "a loja diz que não há resultados" if page.sem_resultados else "não reconheci a lista de produtos"
            return f"Atenção: a pesquisa responde mas sem produtos para '{query}' ({porque}). URL: {tpl}"
        return f"OK: pesquisa funciona ({len(items)} produtos para '{query}'). URL: {tpl}"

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
            if items or site.search_url or site.domain in self._search_tpl:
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
        elif site.search_url or site.domain in self._search_tpl:
            msg = f"não reconheci produtos na página de resultados para {qs} (teste o site nas Definições)"
        else:
            falha = self._falhas.get(site.domain) or ""
            msg = (f"sem ligação ao site ({falha})" if falha and "HTTP" not in falha else
                   "não encontrei a pesquisa do site (indique o URL de pesquisa nas Definições)")
        self.avisos.append(f"{site.domain}: {msg}.")

    def adiantar(self, query: str) -> None:
        """Faz já esta pesquisa em todos os sites (ex: enquanto o motor pensa nos outros termos). As páginas ficam
        em memória, e o search() seguinte aproveita-as. Os problemas são explicados nesse search()."""
        with ThreadPoolExecutor(max_workers=4) as ex:
            for f in [ex.submit(self.search_site, s, query) for s in self.cfg.sites]:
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

def _refused(erro: str) -> bool:
    """O site recusou o pedido (não vale a pena tentar outros URLs de pesquisa)."""
    return any(c in erro for c in ("HTTP 401", "HTTP 403", "HTTP 429", "HTTP 503", "robots"))


def clean_query(q: str) -> str:
    """Texto para o URL de pesquisa da loja: sem aspas, que em várias lojas anulam a pesquisa."""
    return " ".join(re.sub(r"[\"“”„«»]", " ", q).split()) or q


# ---------------------------------------------------------------------- relevância
_STOP = {"de", "do", "da", "dos", "das", "com", "para", "em", "e", "o", "a", "os", "as", "um", "uma", "x", "c"}


def terms(text: str) -> list[str]:
    t = normalize_text(text)
    t = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", t)
    t = re.sub(r"(?<=\d)x(?=\d)", " ", t)
    out = []
    for w in re.findall(r"[a-z]+|\d+(?:[.,/]\d+)?", t):
        if w not in out and w not in _STOP and (len(w) > 1 or w.isdigit()):
            out.append(w)
    return out


def code_norm(s: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


def looks_like_code(q: str) -> bool:
    q = q.strip()
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-./ ]{2,30}", q)) and bool(re.search(r"\d", q)) \
        and len(q.split()) <= 2 and bool(re.search(r"[A-Za-z]", q) or len(q) >= 5)


def relevance(item_text: str, pedido: str, query: str) -> float:
    """Pontuação 0..2 de um item da lista face ao pedido (e ao código pesquisado, se for um código)."""
    it = set(terms(item_text))
    pt = terms(pedido)
    cov = sum(1 for t in pt if t in it) / len(pt) if pt else 0.0
    if any(t[0].isdigit() and t not in it for t in pt):
        cov *= 0.6
    bonus = 0.0
    if looks_like_code(query) and code_norm(query) and code_norm(query) in code_norm(item_text):
        bonus = 1.0  # o item tem exatamente o código pesquisado
    return cov + bonus


# ---------------------------------------------------------------------- parsing
def _flatten_jsonld(obj) -> list[dict]:
    out = []
    if isinstance(obj, list):
        for x in obj:
            out += _flatten_jsonld(x)
    elif isinstance(obj, dict):
        out.append(obj)
        for key in ("@graph", "itemListElement", "item", "mainEntity"):
            if key in obj:
                out += _flatten_jsonld(obj[key])
    return out


def _product_from_jsonld(items: list[dict]) -> dict:
    for it in items:
        t = it.get("@type")
        types = t if isinstance(t, list) else [t]
        if "Product" not in types:
            continue
        brand = it.get("brand")
        if isinstance(brand, dict):
            brand = brand.get("name")
        offers = it.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        prod = {
            "nome": it.get("name"), "sku": it.get("sku"), "mpn": it.get("mpn"),
            "gtin": it.get("gtin13") or it.get("gtin") or it.get("gtin8"),
            "marca": brand, "descricao": (it.get("description") or "")[:300],
            "preco": offers.get("price") or offers.get("lowPrice"),
            "moeda": offers.get("priceCurrency"),
        }
        return {k: v for k, v in prod.items() if v not in (None, "", [])}
    return {}


def _sig(el: Tag) -> tuple:
    return (el.name, tuple(sorted(c for c in el.get("class", []) if not re.search(r"\d{3,}|active|selected", c))))


def _clean(text: str) -> str:
    return " ".join(text.split())


def _is_product_href(href: str, allowed: list[str]) -> bool:
    if not url_allowed(href, allowed):
        return False
    p = urlparse(href)
    return bool(p.path.strip("/")) and not SKIP_PATH.search(p.path + ("?" if p.query else "")) \
        and not href.lower().split("?")[0].endswith((".pdf", ".jpg", ".png"))


def item_matches(text: str, query: str) -> bool:
    """O item partilha algum termo significativo com o que foi pesquisado (ou contém o código)."""
    qt = [t for t in terms(query) if len(t) >= 2]
    it = set(terms(text))
    if any(t in it for t in qt):
        return True
    cq = code_norm(query)
    return looks_like_code(query) and len(cq) >= 4 and cq[: max(4, len(cq) - 2)] in code_norm(text)


def _item_link(el: Tag, url: str, allowed: list[str]) -> str | None:
    for a in el.find_all("a", href=True) if el.name != "a" else [el]:
        href = urljoin(url, a["href"]).split("#")[0]
        if _is_product_href(href, allowed):
            return href
    return None


def _item_text(el: Tag) -> str:
    txt = _clean(el.get_text(" ", strip=True))
    for img in el.find_all("img", alt=True):
        alt = _clean(img.get("alt") or "")
        if alt and alt not in txt and len(alt) < 60:
            txt = f"{alt} — {txt}"   # muitas lojas põem a marca só no alt do logótipo
            break
    return txt


def detect_items(soup: BeautifulSoup, url: str, allowed: list[str], query: str,
                 known_sig: tuple | None = None) -> tuple[list[dict], tuple | None]:
    """Encontra a lista de resultados de uma página de pesquisa.

    Candidatos: grupos de elementos irmãos com a mesma estrutura e link de produto.
    A lista de resultados é o grupo cujos itens partilham termos com a pesquisa (menus, banners e
    destaques não partilham). Devolve (itens, assinatura a aprender ou None)."""
    groups: dict[tuple, list[Tag]] = {}
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        if not _is_product_href(href, allowed):
            continue
        el = a
        for _ in range(6):
            parent = el.parent
            if parent is None or parent.name in ("body", "html", "[document]"):
                break
            key = (id(parent), _sig(el))
            lst = groups.setdefault(key, [])
            if el not in lst:
                lst.append(el)
            el = parent

    best, best_score, best_sig, best_ratio = None, 0.0, None, 0.0
    for (_pid, sig), els in groups.items():
        full_sig = (_sig(els[0].parent), sig)
        texts = [_item_text(e) for e in els]
        n = len(els)
        avg_len = sum(len(t) for t in texts) / n
        ratio = sum(1 for t in texts if item_matches(t, query)) / n
        img_ratio = sum(1 for e in els if e.find("img")) / n
        if known_sig and full_sig == known_sig:
            if ratio == 0:
                continue  # estrutura conhecida, mas nada a ver com a pesquisa (ex: sugestões)
            score = 1e9 + ratio
        elif n < 2 or avg_len < 15 or avg_len > 600 or ratio == 0:
            continue
        elif ratio < 0.4 and not (n >= 8 and img_ratio >= 0.8):
            # poucos itens com os termos: só vale se for uma lista grande de produtos com imagem
            # (lojas que fazem "OU" entre palavras e misturam produtos pouco relacionados)
            continue
        else:
            score = n * max(ratio, 0.2) * (1 + img_ratio) * min(avg_len, 160) / 40
        if score > best_score:
            best, best_score, best_sig, best_ratio = els, score, full_sig, ratio
    if not best:
        return [], None
    learn = best_sig if (best_sig == known_sig or (len(best) >= 3 and best_ratio >= 0.6)) else None
    items = []
    for el in best:
        link = _item_link(el, url, allowed)
        if link and link not in [i["url"] for i in items]:
            items.append({"url": link, "texto": _item_text(el)[:300]})
    return items, learn


_PRODUCT_DATA = re.compile(r"ref(?:\.|er[êe]ncia)?\s*(?:do\s+)?fabricante|c[óo]digo\s+(?:do\s+)?fabricante|"
                           r"\bgtin\b|\bean\b|\bmpn\b|part\s*number", re.I)


def _prune_menus(root: Tag) -> None:
    """Remove blocos de navegação: muitos links e pouco texto próprio."""
    for el in root.find_all(["ul", "ol", "div", "section", "aside", "table"]):
        if el.parent is None:
            continue
        links = el.find_all("a")
        if len(links) < 8:
            continue
        txt = el.get_text(" ", strip=True)
        if el.find("h1") or _PRODUCT_DATA.search(txt):
            continue  # bloco com o produto (título ou dados de referência): nunca é menu
        total = len(_clean(txt)) or 1
        link_txt = sum(len(_clean(a.get_text(" ", strip=True))) for a in links)
        if link_txt / total > 0.65:
            el.decompose()


def _pdf_label(a: Tag) -> str:
    """Nome de um link para PDF: texto, title, ou o rótulo ao lado (ex: <div>Ficha técnica</div><a ...>)."""
    for cand in (a.get_text(" ", strip=True), a.get("title"), a.get("aria-label")):
        if cand and cand.strip():
            return _clean(cand)[:60]
    prev = a.find_previous_sibling()
    if prev is not None and prev.get_text(strip=True):
        return _clean(prev.get_text(" ", strip=True))[:60]
    if a.parent is not None and len(a.parent.get_text(strip=True)) < 120:
        return _clean(a.parent.get_text(" ", strip=True))[:60]
    return ""


def parse_html(url: str, html: str, allowed: list[str], known_sig: tuple | None = None,
               query: str | None = None) -> Page:
    """query != None indica página de resultados de pesquisa (deteta a lista de produtos)."""
    soup = BeautifulSoup(html, "html.parser")
    jsonld = []
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            jsonld += _flatten_jsonld(json.loads(s.string or s.get_text() or ""))
        except (json.JSONDecodeError, ValueError):
            pass
    titulo = ""
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        titulo = og["content"]
    elif soup.title and soup.title.string:
        titulo = soup.title.string
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True) and h1.get_text(strip=True) not in titulo:
        titulo = f"{titulo} | {h1.get_text(strip=True)}".strip(" |")

    links, pdfs, pdf_nomes = [], [], {}
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]
        if not url_allowed(href, allowed):
            continue
        if href.lower().split("?")[0].endswith(".pdf"):
            if href not in pdfs:
                pdfs.append(href)
            nome = _pdf_label(a)
            if nome and not pdf_nomes.get(href):
                pdf_nomes[href] = nome
            continue
        links.append((href, _clean(a.get_text(" ", strip=True))[:150]))

    for tag in soup(["script", "style", "noscript", "svg", "template", "iframe"]):
        tag.decompose()
    items, sig, vazio = [], None, False
    if query is not None:
        items, sig = detect_items(soup, url, allowed, query, known_sig)
        body_txt = (soup.body or soup).get_text(" ", strip=True)[:20000].lower()
        if NO_RESULTS.search(body_txt):
            items, sig, vazio = [], None, True
    for tag in soup(["header", "footer", "nav", "form"]):
        tag.decompose()
    main = soup.find("main") or soup.body or soup
    _prune_menus(main)
    texto = _clean(main.get_text(" ", strip=True))
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        texto = meta["content"].strip() + " " + texto
    return Page(url=url, domain=host_of(url), titulo=_clean(titulo)[:200], texto=texto,
                produto=_product_from_jsonld(jsonld), pdfs=pdfs, pdf_nomes=pdf_nomes, links=links, items=items,
                item_sig=sig, sem_resultados=vazio)


def focus_text(texto: str, query_terms: list[str], limit: int = TEXT_LIMIT) -> str:
    """Escolhe os trechos mais informativos (referências, características, termos pedidos) até `limit`."""
    if len(texto) <= limit:
        return texto
    size = 400
    chunks = [texto[i:i + size] for i in range(0, len(texto), size)]
    qt = [t for t in query_terms if len(t) > 1]

    def score(c: str) -> float:
        lc = c.lower()
        s = sum(2 for w in FOCUS_WORDS if w in lc)
        s += sum(1 for t in qt if t in normalize_text(lc))
        s += len(re.findall(r"\b[A-Z0-9]{2,}[-./]?[A-Z0-9]{2,}\b", c)) * 0.3
        return s

    ranked = sorted(range(len(chunks)), key=lambda i: -score(chunks[i]))
    keep = sorted(ranked[: max(1, limit // size)])
    return " … ".join(chunks[i] for i in keep)


def strip_echo(text: str, query: str) -> str:
    """Remove o termo pesquisado quando aparece como eco ("Pesquisa por 'X'")."""
    if not query:
        return text
    return re.sub(r"(pesquisa|resultados?|search|procura)\s+(por|para|for)\s+['\"“]?" + re.escape(query) +
                  r"['\"”]?", r"\1", text, flags=re.I)


def find_search_form(url: str, html: str, allowed: list[str]) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    for form in soup.find_all("form"):
        if (form.get("method") or "get").lower() != "get":
            continue
        field_name = None
        for inp in form.find_all("input"):
            name = (inp.get("name") or "").strip()
            if not name:
                continue
            if (inp.get("type") or "text").lower() == "search" or name.lower() in _SEARCH_NAMES:
                field_name = name
                break
        if not field_name:
            continue
        action = urljoin(url, form.get("action") or url)
        if not url_allowed(action, allowed):
            continue
        params = [f"{field_name}={{q}}"]
        for inp in form.find_all("input", type="hidden"):
            if inp.get("name") and inp.get("value") is not None:
                params.append(f"{quote_plus(inp['name'])}={quote_plus(inp['value'])}")
        return action.split("?")[0] + "?" + "&".join(params)
    return None


def find_search_link(url: str, html: str, allowed: list[str]) -> str | None:
    """Usa um link de pesquisa de exemplo da página (ex: /pesquisa/?q=nexans) como modelo."""
    for m in re.finditer(r'href=["\']([^"\']+)["\']', html):
        href = urljoin(url, m.group(1).replace("&amp;", "&"))
        if not SEARCH_LINK.search(href) or not url_allowed(href, allowed):
            continue
        p = urlparse(href)
        params = parse_qsl(p.query, keep_blank_values=True)
        names = [k for k, _ in params if k.lower() in _SEARCH_NAMES]
        if not names:
            continue
        rest = [(k, v) for k, v in params if k != names[0] and not k.lower().startswith("utm")]
        query = f"{names[0]}={{q}}" + (("&" + urlencode(rest)) if rest else "")
        return f"{p.scheme}://{p.netloc}{p.path}?{query}"
    return None


def fallback_product_links(page: Page, query: str, limit: int = 12) -> list[tuple[str, str]]:
    """Sem lista detetada: links que parecem produtos e partilham termos com a consulta."""
    qt = terms(query)
    page_path = urlparse(page.url).path.rstrip("/")
    scored: dict[str, tuple[float, str]] = {}
    for href, text in page.links:
        p = urlparse(href)
        path = p.path.rstrip("/")
        if not path or path == page_path or len(path) < 4 or SKIP_PATH.search(p.path + ("?" if p.query else "")):
            continue
        hay = set(terms(text + " " + path.replace("-", " ").replace("_", " ")))
        score = sum(1.0 for t in qt if t in hay)
        if PRODUCT_HINT.search(path):
            score += 1.5
        if score >= 2.0 and score > scored.get(href, (0, ""))[0]:
            scored[href] = (score, text)
    return [(h, t) for h, (s, t) in sorted(scored.items(), key=lambda x: -x[1][0])[:limit]]
