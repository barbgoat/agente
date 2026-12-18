"""Leitura das páginas de produto SEM motor: só o que a loja escreve (nunca se adivinha um código).

Usado quando não há chave de nenhum motor. A referência vem de:
  1. dados schema.org da página (campo "mpn"), ou
  2. um rótulo explícito no texto: "Ref. fabricante", "Referência do fabricante", "Código do fabricante",
     "Part number", "MPN".
Códigos internos da loja (ex: "Ref. Sonepar", "Código loja", SKU) não são referências de fabricante.
"""
from __future__ import annotations

import re

from ..dominio.texto import as_written, code_norm, codigo_no_pedido, looks_like_code, norm_ref, relevance
from ..dominio.regras import candidate, codigo_da_pagina, rank_candidates
from .html import Page

_CODE = r"([A-Za-z0-9](?:[A-Za-z0-9.\-/+]|,(?=\d)){1,38}[A-Za-z0-9])"  # "XV3G2,5PT" tem vírgula
REF_LABELS = re.compile(
    r"(?:Ref(?:\.|er[êe]ncia)?\s*(?:do\s+|de\s+)?fabricante|C[óo]digo\s+(?:do\s+|de\s+)?fabricante|"
    r"Part\s*(?:number|no\.?|nr\.?)|\bMPN)\s*[:#\-]?\s*" + _CODE, re.I)
DATASHEET = re.compile(r"ficha\s+t[ée]cnica|datasheet|data\s+sheet|technical\s+data", re.I)


def manufacturer_ref(page: Page) -> str | None:
    mpn = str(page.produto.get("mpn") or "").strip()
    if mpn:
        return mpn
    m = REF_LABELS.search(page.texto or "")
    return m.group(1) if m else None


def ref_com_rotulo(texto: str) -> str | None:
    """A referência com o rótulo do fabricante no texto ("Ref. fabricante: X", "MPN X"), só se a página tiver uma."""
    cods = {code_norm(m[1]): m[1] for m in REF_LABELS.finditer(texto or "")
            if looks_like_code(m[1]) and re.search(r"\d", m[1]) and len(code_norm(m[1])) >= 4}
    return next(iter(cods.values())) if len(cods) == 1 else None


def _name_and_brand(page: Page) -> tuple[str, str | None]:
    """Nome e marca: schema.org, ou o título ("Nome | Loja | Marca - Nome")."""
    nome = page.produto.get("nome") or (page.titulo or "").split("|")[0].strip()
    marca = page.produto.get("marca")
    if not marca and "|" in (page.titulo or ""):
        ultimo = page.titulo.split("|")[-1].strip()
        if " - " in ultimo:
            cand = ultimo.split(" - ")[0].strip()
            if 1 < len(cand) <= 40:
                marca = cand
    if not marca and nome:
        # muitas lojas escrevem "Marca - Nome do produto" no cabeçalho da página
        m = re.search(r"([A-Z][\w&.'+]*(?: [A-Z][\w&.'+]*){0,3}) - " + re.escape(nome[:25]), page.texto or "")
        if m and not any(ch.isdigit() for ch in m.group(1)):
            marca = _last_brand(m.group(1))
    return nome, marca


# marcas com mais de uma palavra; nas outras fica só a última palavra antes de " - " (antes vêm categorias)
MULTI_BRANDS = ("Schneider Electric", "Phoenix Contact", "General Electric", "Pepperl+Fuchs", "Rockwell Automation",
                "Allen Bradley", "Allen-Bradley", "B.E.G. Brück Electronic", "Eaton Moeller", "Wago Kontakttechnik")


def _last_brand(cand: str) -> str:
    for mb in MULTI_BRANDS:
        if cand.lower().endswith(mb.lower()):
            return mb
    return cand.split()[-1]


def _brand_from_list(item_text: str, nome: str) -> str | None:
    """Na lista de resultados o item começa muitas vezes pela marca (logótipo): "Siemens 5SY4116-7 DISJ…"."""
    i = item_text.find(nome[:25]) if nome else -1
    cand = item_text[:i].strip(" -|·") if i > 0 else ""
    cand = re.split(r"\s[—–\-|·]\s", cand)[-1].strip()  # "classe C — Siemens" -> "Siemens"
    return cand if 1 < len(cand) <= 30 and not any(ch.isdigit() for ch in cand) else None


def _datasheet(page: Page) -> str | None:
    for u in page.pdfs:
        if DATASHEET.search(page.pdf_nomes.get(u, "")):
            return u
    return None


def page_candidates(pages: list[Page], pedido: str, quantidade=None) -> list[dict]:
    """Candidatos lidos das páginas de produto (pesquisa no site)."""
    na_lista = {it["url"]: it.get("texto", "") for p in pages if p.is_search for it in p.items}
    codigo = codigo_no_pedido(pedido)
    out = []
    for p in pages:
        if p.is_search or p.erro:
            continue
        ref = manufacturer_ref(p)
        if not ref:
            continue
        nome, marca = _name_and_brand(p)
        marca = marca or _brand_from_list(na_lista.get(p.url, ""), nome)
        ref = as_written(ref, nome)
        score = relevance(f"{nome} {marca or ''} {ref}", pedido, pedido)
        # o código pedido é o deste produto: a referência, ou o código da loja ou o GTIN que a página lhe dá
        este = bool(codigo) and (norm_ref(codigo) in {norm_ref(str(x)) for x in (ref, p.produto.get("sku"), p.produto.get("gtin"))}
                                 or codigo_da_pagina(codigo, p.texto or ""))
        if este:
            score = 2.0
        elif codigo and norm_ref(ref).startswith(norm_ref(codigo)):
            score = max(score, 1.0)  # código incompleto
        preco = p.produto.get("preco")
        out.append(candidate(pedido, quantidade, ref, marca, p.domain, nome, p.url, _datasheet(p),
                             f"{preco} {p.produto.get('moeda') or ''}".strip() if preco else None, score, e_este=este,
                             texto=p.texto_produto or ""))  # as medidas só no que é do produto
    return out


def extract_without_engine(pages: list[Page], pedido: str, quantidade=None, max_alt: int = 3,
                           rejected: set[str] | None = None) -> list[dict]:
    """Resultados lidos diretamente das páginas de produto, ordenados por semelhança com o pedido."""
    return rank_candidates(page_candidates(pages, pedido, quantidade), pedido, max_alt, rejected)


PDF_LABELS = re.compile(
    r"(?:Ref(?:\.|er[êe]ncia)?\s*(?:do\s+|de\s+)?fabricante|C[óo]digo\s+(?:do\s+|de\s+)?fabricante|"
    r"Part\s*(?:number|no\.?|nr\.?)|\bMPN|Article\s*(?:number|no\.?)|Art\.?\s*-?\s*Nr\.?|"
    r"Order\s*(?:number|no\.?|code)|Bestell\s*-?\s*(?:nummer|nr\.?)|Product\s*(?:number|code)|"
    r"R[ée]f[ée]rence|Refer[êe]ncia|Ref\.)\s*[:#\-]?\s*" + _CODE, re.I)


def ref_from_datasheet(texto: str, nome: str, url: str) -> str | None:
    """Referência do fabricante numa ficha técnica (PDF). Só aceita:
      1. um código com rótulo ("Part number: 3RT2936-4EA2", "Referência: ..."), ou
      2. um código que também está no nome do produto ou no endereço da página (a mesma referência
         escrita em dois sítios), ex: cabeçalho "3RT29364EA2" e endereço ".../3rt2936-4ea2-contactor_248623".
    Nunca devolve um código só porque aparece no PDF."""
    if not texto:
        return None
    for m in PDF_LABELS.finditer(texto):
        cod = m.group(1).strip(".-/")
        if looks_like_code(cod) and re.search(r"\d", cod) and len(code_norm(cod)) >= 4:
            return cod
    slug = re.sub(r"_\d+/?$", "", url.rstrip("/").rsplit("/", 1)[-1])
    alvos = code_norm(nome) + " " + code_norm(slug)
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-/]{4,38}[A-Za-z0-9]", texto):
        cn = code_norm(tok)
        if len(cn) >= 6 and re.search(r"\d", cn) and re.search(r"[A-Z]", cn) and cn in alvos:
            return tok
    return None


# nomes públicos (usados pelos módulos de fontes)
name_and_brand = _name_and_brand
datasheet_of = _datasheet
