"""Confirma na página o que o motor diz de um produto: preço, marca e descrição (o código confirma-se em regras.py).

Na dúvida retira-se: um preço em falta vê-se e pede-se ao fornecedor; um preço errado vai parar ao orçamento.
"""
from __future__ import annotations

import re

from .medidas import MARCAS_COMUNS, simplify_query, tokens
from .texto import normalize_text

_NUM = (r"(?:\d{1,3}(?:,\d{3})+\.\d{1,4}"                         # 1,234.50
        r"|\d{1,3}(?:[ .\u00a0\u202f]\d{3})+(?:,\d{1,4})?(?![\d])"  # 1.234,50  1 234,50
        r"|\d+(?:[.,]\d{1,4})?)")
_MOEDA = r"(?:€|\$|£|(?:eur|euros?|usd|gbp)\b)"
_ANTES = re.compile(rf"(?<!\d)(?<!\d\s){_MOEDA}\s*({_NUM})", re.I)    # "€ 3,20", mas não "3,20 € 16 A"
_DEPOIS = re.compile(rf"(?<![\d.,])({_NUM})\s*{_MOEDA}", re.I)
_CAMPO = re.compile(rf"\"preco\":\s*\"?({_NUM})|\bpre[çc]o\s*:?\s*({_NUM})(?![\d%])", re.I)  # sem a moeda ao lado
_VIRGULA_SOLTA = re.compile(r"(?<=\d)\s+([.,])\s*(?=\d{2}\b)|(?<=\d)([.,])\s+(?=\d{2}\s*(?:€|eur))", re.I)

_IVA = {"sem": re.compile(r"(?:\bs/|\bsem|\bexcl\w*\.?|\+)\s*(?:o\s+)?iva|iva\s+(?:n[ãa]o\s+inclu|exclu)", re.I),
        "com": re.compile(r"(?:\bc/|\bcom|\bincl\w*\.?)\s*(?:o\s+)?iva|iva\s+inclu", re.I)}
_UNIDADES = {"m": ("m", "mt", "mts", "metro", "metros"), "un": ("un", "uni", "unid", "unidade", "unidades", "peça", "pç"),
             "rolo": ("rolo", "rolos"), "kg": ("kg", "quilo"), "cx": ("cx", "caixa"), "emb": ("emb", "embalagem"),
             "par": ("par",), "cento": ("cento",)}
_POR = re.compile(r"(?:/|\bpor\s+|\bcada\s+)\s*(\d+)?\s*([a-zç]+)", re.I)


def _valores(n: str, duplo: bool = False) -> set[float]:
    """O que o número pode querer dizer: "3.200" tanto é 3,2 como 3200. duplo: "16 123,45" também pode ser um 16
    seguido de 123,45 (texto corrido da página)."""
    out = set()
    partes = re.split(r"[ \u00a0\u202f]", n)
    if duplo and len(partes) > 1:
        out |= _valores(partes[-1])
    n = "".join(partes)
    seps = re.findall(r"[.,]", n)
    if not seps:
        return out | {float(n)}
    ultimo = n.rfind(seps[-1])
    decimal = float(re.sub(r"[.,]", "", n[:ultimo]) + "." + n[ultimo + 1:])
    inteiro = float(re.sub(r"[.,]", "", n))
    if len(set(seps)) > 1:
        return out | {decimal}
    if len(seps) > 1:
        return out | {inteiro}
    return out | ({decimal, inteiro} if len(n) - ultimo - 1 == 3 else {decimal})


def _montantes(texto: str) -> list[str]:
    """Números com a moeda ao lado."""
    return [m[1] for p in (_ANTES, _DEPOIS) for m in p.finditer(_VIRGULA_SOLTA.sub(lambda m: m[1] or m[2], texto))]


def sem_precos(nome: str) -> str:
    """Nome do produto numa lista, sem o preço que vem a seguir."""
    return " ".join(re.sub(rf"{_MOEDA}\s*{_NUM}|{_NUM}\s*{_MOEDA}", " ", nome, flags=re.I).split())


def _por(texto: str) -> set[tuple[str, str]]:
    """Unidades do preço: "/m", "por metro" -> ("1", "m"); "/100 m" -> ("100", "m")."""
    out = set()
    for qtd, u in _POR.findall(texto):
        for base, formas in _UNIDADES.items():
            if u.lower() in formas:
                out.add((qtd or "1", base))
    return out


def confirmar_preco(preco: str | None, texto: str) -> tuple[str | None, bool]:
    """(preço a mostrar, confirmado?). texto: onde o preço deste produto tem de estar. Se o valor lá estiver mas a
    unidade ou o IVA não, fica só o valor. "sob consulta" e semelhantes não são um preço."""
    if not preco or not re.search(r"\d", preco):
        return None, True
    ditos = _montantes(preco) or re.findall(rf"{_NUM}(?!\s*%)", preco)[:1]
    vistos: set[float] = set()
    for n in _montantes(texto) + [a or b for a, b in _CAMPO.findall(texto)]:
        vistos |= _valores(n, duplo=True)
    if not ditos or not all(_valores(n) & vistos for n in ditos):
        return None, False
    iva_falso = any(p.search(preco) and not p.search(texto) for p in _IVA.values())
    if iva_falso or _por(preco) - _por(texto):
        m = re.search(rf"{_MOEDA}\s*{_NUM}|{_NUM}\s*{_MOEDA}", preco, re.I)
        return (m[0] if m else ditos[0]), False
    return preco, True


_TAXAS_IVA = (1.23, 1.22, 1.16, 1.13, 1.12, 1.09, 1.06, 1.05, 1.04)  # continente, Madeira e Açores


def comparar_preco(guardado: str | None, da_loja: str | None, texto: str) -> str:
    """O preço guardado face à página do produto, lida agora: "igual", "mudou", "novo" (não havia nenhum guardado) ou
    "sem preço" (a página não o mostra). da_loja: o dos dados do produto; texto: o da página."""
    tem = bool(re.search(r"\d", guardado or ""))
    if not da_loja:
        return "igual" if tem and confirmar_preco(guardado, texto)[0] else "sem preço"
    if not tem:
        return "novo"

    def lidos(p: str) -> set[float]:
        return _valores((_montantes(p) or re.findall(_NUM, p))[0])
    antes, agora = lidos(guardado), lidos(da_loja)
    if antes & agora:
        return "igual"
    com_iva = any(abs(max(a, b) / min(a, b) - t) < 0.005 for a in antes for b in agora if min(a, b) > 0 for t in _TAXAS_IVA)
    # a página mostra os dois, com e sem IVA; fora disso, o antigo pode lá estar riscado
    return "igual" if com_iva and confirmar_preco(guardado, texto)[0] else "mudou"


def _palavras(s: str) -> str:
    return f" {' '.join(re.findall(r'[a-z0-9]+', normalize_text(s)))} "


def confirmar_marca(marca: str | None, texto: str) -> bool:
    """A marca está escrita na página. Das marcas conhecidas basta o primeiro nome ("Schneider Electric")."""
    m, t = _palavras(marca or ""), _palavras(texto)
    if not m.strip():
        return False
    primeira = m.split()[0]
    return m in t or (len(primeira) >= 5 and primeira in MARCAS_COMUNS and f" {primeira} " in t)


def _termos(texto: str) -> tuple[set[str], set[str]]:
    """(medidas e termos comparáveis, palavras soltas tal como escritas)."""
    return set(tokens(texto)) | set(tokens(simplify_query(texto))), set(_palavras(texto).split())


def _tipo(t: str) -> str | None:
    """Que característica o termo indica: "16a" -> "a", "curvac" -> "curva", "h07vk" -> "cabo"."""
    m = (re.fullmatch(r"\d+(?:\.\d+)?([a-z]+2?)", t) or re.fullmatch(r"(curva|tipo)(?:ac|[a-z])", t))
    if m:
        return m[1]
    return "cabo" if re.fullmatch(r"[a-z]\d{2}[a-z]{2,}", t) else None


def _esta_em(t: str, ev: set[str], soltas: set[str]) -> bool:
    """t: um termo de medidas.tokens() com uma medida, um código ou uma classe."""
    if t in ev:
        return True
    classe = re.fullmatch(r"(?:curva|tipo)(ac|[a-z])", t)
    if classe:  # "C16" = curva C
        return classe[1] in soltas or any(re.fullmatch(rf"{classe[1]}\d+", p) for p in soltas)
    num = re.match(r"\d+(?:\.\d+)?", t)
    if not num:
        return False
    n = re.escape(num[0])
    if t == f"{num[0]}mm2" and num[0] in ev:
        return True  # "FV 2,5": as lojas omitem a unidade
    return any(re.fullmatch(rf"[a-z]{{1,3}}{n}|{n}[a-z]{{3,}}", p) for p in soltas)  # "C16", "1POL"


def confirmar_descricao(descricao: str, texto: str, referencia: str = "", nome: str = "") -> bool:
    """Todas as medidas, códigos e classes (curva C, tipo A) da descrição estão na página. É aqui que um motor
    engana mais: repete as características do pedido, mesmo que o produto seja outro. As palavras não contam.
    nome: se o nome do produto já diz uma medida desse tipo, é essa que vale (numa ficha técnica longa aparece quase
    qualquer número)."""
    limpa = descricao.replace(referencia, " ") if referencia else descricao
    na_pagina, no_nome = _termos(texto), _termos(nome)
    tipos_nome = {_tipo(t) for t in no_nome[0]} - {None}
    for t in _termos(limpa)[0]:
        tipo = _tipo(t)
        if tipo or any(c.isdigit() for c in t):
            if not _esta_em(t, *(no_nome if tipo in tipos_nome else na_pagina)):
                return False
    return True
