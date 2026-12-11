"""Leitura das páginas de produto SEM motor: só o que a loja escreve (nunca se adivinha um código).

Usado quando não há chave de nenhum motor. A referência vem de:
  1. dados schema.org da página (campo "mpn"), ou
  2. um rótulo explícito no texto: "Ref. fabricante", "Referência do fabricante", "Código do fabricante",
     "Part number", "MPN".
Códigos internos da loja (ex: "Ref. Sonepar", "Código loja", SKU) não são referências de fabricante.
"""
from __future__ import annotations

import re

from .db import norm_ref, today
from .postprocess import code_in_text
from .web import Page, code_norm, looks_like_code, relevance, terms  # noqa: F401

_CODE = r"([A-Za-z0-9](?:[A-Za-z0-9.\-/+]|,(?=\d)){1,38}[A-Za-z0-9])"  # "XV3G2,5PT" tem vírgula
REF_LABELS = re.compile(
    r"(?:Ref(?:\.|er[êe]ncia)?\s*(?:do\s+|de\s+)?fabricante|C[óo]digo\s+(?:do\s+|de\s+)?fabricante|"
    r"Part\s*(?:number|no\.?|nr\.?)|\bMPN)\s*[:#\-]?\s*" + _CODE, re.I)
DATASHEET = re.compile(r"ficha\s+t[ée]cnica|datasheet|data\s+sheet|technical\s+data", re.I)


_NUM = {"um": "1", "uma": "1", "dois": "2", "duas": "2", "tres": "3", "três": "3", "quatro": "4",
        "cinco": "5", "seis": "6", "oito": "8", "dez": "10", "doze": "12"}
_UNITS = [  # (padrão depois do número, unidade como as lojas escrevem)
    (r"mili\s*-?amperes?|miliamp[eé]res?|ma", "mA"), (r"amperes?|amp[eé]res?|amps?|a", "A"),
    (r"mil[ií]metros?|mm", "mm"), (r"cent[ií]metros?|cm", "cm"), (r"metros?|m", "m"),
    (r"volts?|v", "V"), (r"quilowatts?|kw", "kW"), (r"watts?|w", "W"), (r"bares?|bar", "bar"),
    (r"polos?|p[oó]los?|p", "P"), (r"mm2|mm²|mil[ií]metros quadrados", "mm2"),
]
_POLOS = {"unipolar": "1P", "bipolar": "2P", "tripolar": "3P", "tetrapolar": "4P"}
_STOP = {"de", "do", "da", "dos", "das", "para", "com", "o", "a", "os", "as", "e", "em", "no", "na", "nos",
         "nas", "que", "um", "uma", "preciso", "quero", "procuro", "queria", "tipo", "tamanho", "por", "favor"}


def simplify_query(text: str) -> str:
    """Pedido escrito "como se fala" -> termos curtos como as lojas escrevem (sem motor).
    Ex: "disjuntor de um polo de 16 amperes curva C" -> "disjuntor 1P 16A curva C"."""
    t = " " + " ".join(text.split()) + " "
    for w, n in _NUM.items():  # "um polo", "dois polos", "quatro mm"...
        t = re.sub(rf"(?i)\b{w}\s+(?=(?:{'|'.join(p for p, _ in _UNITS)})\b)", n + " ", t)
    for w, p in _POLOS.items():
        t = re.sub(rf"(?i)\b{w}\b", p, t)
    for pat, unit in _UNITS:
        t = re.sub(rf"(?i)\b(\d+(?:[.,]\d+)?)\s*(?:{pat})\b", rf"\g<1>{unit}", t)
    t = re.sub(r"(?i)(\d+(?:[.,]\d+)?)\s*(?:polegadas?|pol\.?|\")", r'\1"', t)
    t = re.sub(r"(?i)\btipo\s+(AC|A|F|B|S|G)\b", r"tipo-\1", t)  # "tipo A" de um diferencial conta: não sai
    words = [w for w in t.split() if w.lower() not in _STOP]
    return " ".join(words).replace("tipo-", "tipo ") or text.strip()


def manufacturer_ref(page: Page) -> str | None:
    mpn = str(page.produto.get("mpn") or "").strip()
    if mpn:
        return mpn
    m = REF_LABELS.search(page.texto or "")
    return m.group(1) if m else None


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


def _as_written(ref: str, nome: str) -> str:
    """Se o nome do produto escreve o mesmo código com separadores ("5SY4116-7" vs "5SY41167"), usa essa forma."""
    alvo = code_norm(ref)
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-/]+[A-Za-z0-9]", nome or ""):
        if tok != ref and code_norm(tok) == alvo:
            return tok
    return ref


def _datasheet(page: Page) -> str | None:
    for u in page.pdfs:
        if DATASHEET.search(page.pdf_nomes.get(u, "")):
            return u
    return None


def candidate(pedido: str, quantidade, ref: str, marca, fornecedor: str, nome: str, link: str,
              datasheet=None, preco=None, score: float = 0.0, origem: str = "web", nota: str = "") -> dict:
    return {"pedido": pedido, "quantidade": quantidade, "referencia": ref, "marca": marca,
            "fornecedor": fornecedor, "descricao": (nome or "")[:160] or None, "preco": preco,
            "data": today() if preco else None, "datasheet": datasheet, "link": link, "origem": origem,
            "verificado": True, "motor": None, "_score": score, "_nota": nota}


def page_candidates(pages: list[Page], pedido: str, quantidade=None) -> list[dict]:
    """Candidatos lidos das páginas de produto (pesquisa no site)."""
    na_lista = {it["url"]: it.get("texto", "") for p in pages if p.is_search for it in p.items}
    out = []
    for p in pages:
        if p.is_search or p.erro:
            continue
        ref = manufacturer_ref(p)
        if not ref:
            continue
        nome, marca = _name_and_brand(p)
        marca = marca or _brand_from_list(na_lista.get(p.url, ""), nome)
        ref = _as_written(ref, nome)
        score = relevance(f"{nome} {marca or ''} {ref}", pedido, pedido)
        if looks_like_code(pedido) and code_in_text(norm_ref(pedido), p.texto or ""):
            score = max(score, 2.0)  # o pedido é um código escrito na página (código da loja, GTIN...)
        preco = p.produto.get("preco")
        out.append(candidate(pedido, quantidade, ref, marca, p.domain, nome, p.url, _datasheet(p),
                             f"{preco} {p.produto.get('moeda') or ''}".strip() if preco else None, score))
    return out


def rank_candidates(found: list[dict], pedido: str, max_alt: int = 3, rejected: set[str] | None = None) -> list[dict]:
    """Ordena por semelhança, tira repetidos e rejeitadas, e dá a confiança (nunca "exato" por descrição)."""
    rejected = rejected or set()
    vistos, unicos = set(), []
    for r in sorted(found, key=lambda r: -r["_score"]):
        n = norm_ref(r["referencia"])
        if n in vistos or n in rejected:
            continue
        vistos.add(n)
        unicos.append(r)
    out = []
    n_termos = len(terms(pedido))
    for i, r in enumerate(unicos[: 1 + max_alt]):
        score, nota = r.pop("_score"), r.pop("_nota", "")
        if i == 0 and score > 1.0:
            conf = "exato"  # o pedido trazia exatamente este código
        elif i == 0 and score >= 0.75 and n_termos >= 2:  # uma palavra só ("válvula") é vaga demais
            conf = "provável"
        else:
            conf = "alternativa"
        r["confianca"] = conf
        r["duvida"] = (f"Sem motor: {nota or 'lido da página da loja'} (semelhança com o pedido "
                       f"{min(score, 1):.0%}). Confirme no link se é o material pedido.")
        out.append(r)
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
as_written = _as_written
datasheet_of = _datasheet
