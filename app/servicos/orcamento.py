"""Leitura de orçamento.txt: uma linha por material, quantidade opcional.

Formatos aceites (exemplos):
    tubo pneumático 1/2 polegada
    10 x tubo pneumático 12 mm
    10x disjuntor 16A curva C
    disjuntor 16A curva C ; 4
    disjuntor 16A curva C - 4 un
    caixa de derivação<TAB>12
    5 un contactor 9A 230V
    # comentário (ignorado)
As medidas não são quantidades: "3x2,5 cabo RV-K" e "100x100 caixa" ficam inteiras na descrição.
"""
from __future__ import annotations

import re
from pathlib import Path

_NUM = r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
_MEDIDA = r"(?!\d+(?:[.,]\d+)?\s*(?:mm2|mm²|mm|cm|m)?\s+[^\W\d])"  # "3 x 2,5 cabo": 3 condutores, não 3 unidades
_UN = r"(?:un|uni|unid|unidades?|pcs?|peças?|pç|m|mts?|metros?|rolos?|cx|caixas?)\.?"
_PATTERNS = [
    re.compile(rf"^{_NUM}\s*(?:x|×|\*)\s+{_MEDIDA}(.+)$", re.I),       # 10 x tubo
    re.compile(rf"^{_NUM}\s*(?:x|×)(?=[^\W\d])(.+)$", re.I),           # 10xtubo, mas não 100x100
    re.compile(rf"^{_NUM}\s*{_UN}\s+(.+)$", re.I),                     # 5 un contactor
    re.compile(rf"^(.+?)\s*[;\t|]\s*{_NUM}\s*(?:{_UN})?$", re.I),      # tubo ; 4
    re.compile(rf"^(.+?)\s+[-–]\s+{_NUM}\s*(?:{_UN})?$", re.I),        # tubo - 4 un
    re.compile(rf"^(.+?)\s*(?:qtd|quant|quantidade)\.?\s*:?\s*{_NUM}\s*(?:{_UN})?$", re.I),  # tubo qtd: 4
    re.compile(rf"^(.+?)\s+{_NUM}\s*{_UN}$", re.I),                    # tubo 4 un
]


def numero(s: str) -> float:
    """"2,5" -> 2.5; "1.000" -> 1000 (o ponto separa os milhares)."""
    if re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?", s):
        s = s.replace(".", "")
    return float(s.replace(",", "."))


def parse_line(line: str) -> dict | None:
    line = line.strip().strip("﻿")
    if not line or line.startswith("#"):
        return None
    line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+(?=\D)", "", line)  # marcadores de lista "- " / "1) "
    for i, pat in enumerate(_PATTERNS):
        m = pat.match(line)
        if not m:
            continue
        if i <= 2:
            qty, desc = m.group(1), m.group(2)
        else:
            desc, qty = m.group(1), m.group(2)
        desc = desc.strip(" ;:-\t")
        if desc and re.search(r"[A-Za-zÀ-ÿ]", desc):
            return {"descricao": desc, "quantidade": numero(qty)}
    return {"descricao": line.strip(), "quantidade": None}


def parse_text(text: str) -> list[dict]:
    """Os materiais do texto, por ordem. O mesmo material em várias linhas fica numa só, com as quantidades somadas."""
    items: dict[str, dict] = {}
    for line in text.splitlines():
        it = parse_line(line)
        if not it:
            continue
        igual = items.setdefault(" ".join(it["descricao"].lower().split()), it)
        if igual is not it and it["quantidade"] is not None:
            igual["quantidade"] = (igual["quantidade"] or 0) + it["quantidade"]
    return list(items.values())


def read_file(path: Path) -> list[dict]:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return parse_text(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return []
