"""Leitura do HTML das lojas: lista de resultados, dados de produto (schema.org), texto e PDFs.

Deteta a lista de resultados (bloco repetido de produtos) pela estrutura, sem regras por loja.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote_plus, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from ..dominio.dominios_web import host_of, url_allowed
from ..dominio.texto import code_norm, looks_like_code, normalize_text, terms


TEXT_LIMIT = 3500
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
    estado: str = ""                                  # preenchido pelo módulo do site (ex: "recondicionado")
    sem_resultados: bool = False                      # a loja respondeu "não foram encontrados produtos"
    # só o que é do próprio produto (nome, descrição, tabela de características), uma linha por item; sem produtos
    # relacionados, acessórios, sugestões nem menus. None: não se conseguiu separar (as medidas não se confirmam aqui)
    texto_produto: str | None = None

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
            "categoria": it.get("category") if isinstance(it.get("category"), str) else None,
        }
        return {k: v for k, v in prod.items() if v not in (None, "", [])}
    return {}


def _sig(el: Tag) -> tuple:
    return (el.name, tuple(sorted(c for c in el.get("class", []) if not re.search(r"\d{3,}|active|selected", c))))


def _clean(text: str) -> str:
    return " ".join(text.split())


# zonas que não são do produto (pela classe ou id): produtos relacionados, acessórios, sugestões, carrinho, menus
_FORA_DO_PRODUTO = re.compile(
    r"related|similar|accessor|acessori|alsoneeded|also-|cross-?sell|up-?sell|recommend|suggest|sugest|carousel|slick"
    r"|viewed|vistos|relacionad|semelhant|complement|cart|basket|carrinho|breadcrum|menu|banner|cookie|newsletter"
    r"|review|avalia|opini", re.I)
# zonas do produto: cabeçalho, descrição, especificações, características
_ZONA_DO_PRODUTO = re.compile(
    r"product-?_?(?:info|header|detail|description|data)|descri|spec|caracter|tecnic|technical|atribut|attribute"
    r"|feature|propert|detail", re.I)
_LINHA = ["li", "tr", "p", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd"]


def _marca(el: Tag) -> str:
    return " ".join([*(el.get("class") or []), el.get("id") or ""])


def _fora(el: Tag) -> bool:
    """O elemento está numa zona que não é do produto (ele ou um dos de cima)?"""
    return any(isinstance(x, Tag) and _FORA_DO_PRODUTO.search(_marca(x)) for x in (el, *el.parents))


def _linhas_da_zona(el: Tag) -> list[str]:
    """Uma linha por item (li, linha de tabela, parágrafo, título; dt com o dd a seguir), sem as partes de fora."""
    folhas = [x for x in el.find_all(_LINHA) if not x.find(_LINHA) and not _fora(x)]
    if not folhas:
        return [] if _fora(el) else [_clean(el.get_text(" ", strip=True))]
    out = []
    for x in folhas:
        if x.name == "dd" and out and getattr(x.find_previous_sibling(), "name", None) == "dt":
            out[-1] += " " + _clean(x.get_text(" ", strip=True))
        else:
            out.append(_clean(x.get_text(" ", strip=True)))
    return out


def texto_do_produto(raiz: Tag, produto: dict) -> str | None:
    """O texto do próprio produto: o nome (h1 e schema.org), a descrição (schema.org) e as zonas de descrição e de
    características, e as tabelas, fora das zonas de produtos relacionados, acessórios, sugestões e menus. None se a
    página não tiver nenhuma dessas zonas: aí não se sabe separar o produto do resto."""
    zonas: list[Tag] = []
    escolhidas: set[int] = set()  # por identidade: no BeautifulSoup, "==" compara o conteúdo
    for el in raiz.find_all(True):
        if any(id(x) in escolhidas for x in el.parents):
            continue
        if ((el.name == "h1" or el.name in ("table", "dl") or _ZONA_DO_PRODUTO.search(_marca(el)))
                and not _fora(el)):
            zonas.append(el)
            escolhidas.add(id(el))
    linhas = [str(produto[k]) for k in ("nome", "descricao") if produto.get(k)]
    for z in zonas:
        linhas += _linhas_da_zona(z)
    linhas = [x for x in dict.fromkeys(linhas) if x]
    return "\n".join(linhas) if zonas or produto.get("descricao") else None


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
    produto = _product_from_jsonld(jsonld)
    texto_produto = texto_do_produto(soup.body or soup, produto) if query is None else None
    _prune_menus(main)
    texto = _clean(main.get_text(" ", strip=True))
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        texto = meta["content"].strip() + " " + texto
    return Page(url=url, domain=host_of(url), titulo=_clean(titulo)[:200], texto=texto,
                produto=produto, pdfs=pdfs, pdf_nomes=pdf_nomes, links=links, items=items,
                item_sig=sig, sem_resultados=vazio, texto_produto=texto_produto)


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
