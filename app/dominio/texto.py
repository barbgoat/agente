"""Embeddings locais, sem IA: vetores de n-gramas de caracteres (hashing).

Captura semelhança lexical robusta a acentos, maiúsculas, ordem das palavras e pequenos
erros ("pneumatico 12mm" ~ "Tubo pneumático Ø12 mm"). Não precisa de modelo nem de rede.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
import zlib

DIM = 4096


def normalize_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("ø", " ").replace('"', " pol ").replace("''", " pol ")
    s = re.sub(r"polegadas?|inch(es)?", " pol ", s)
    return re.sub(r"[^a-z0-9/.,]+", " ", s).strip()


def embed(text: str) -> dict[int, float]:
    t = normalize_text(text)
    vec: dict[int, float] = {}
    for word in t.split():
        w = f" {word} "
        # palavra inteira pesa mais; trigramas dão tolerância a variações
        feats = [("w", word)] + [("g", w[i:i + 3]) for i in range(max(1, len(w) - 2))]
        for kind, f in feats:
            h = zlib.crc32(f"{kind}:{f}".encode()) % DIM
            vec[h] = vec.get(h, 0.0) + (2.0 if kind == "w" else 1.0)
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {k: v / norm for k, v in vec.items()}


def cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def dumps(vec: dict[int, float]) -> str:
    return json.dumps({str(k): round(v, 5) for k, v in vec.items()}, separators=(",", ":"))


def loads(s: str | None) -> dict[int, float]:
    if not s:
        return {}
    return {int(k): v for k, v in json.loads(s).items()}


def norm_ref(ref: str) -> str:
    """Normaliza um código para comparação (só letras/dígitos, maiúsculas)."""
    return re.sub(r"[^0-9A-Z]", "", (ref or "").upper())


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


def codigos_em(texto: str) -> list[str]:
    """Pedaços do pedido que podem ser um código ("autómato siemens 6ES7138-4CA00-0AA0"), dos mais compridos para os mais
    curtos. Alguns não são: servem para comparar com códigos conhecidos, nunca como resposta."""
    palavras = [w for w in (p.strip(".,;:()\"'") for p in texto.split()) if w]
    out = []
    for n in (3, 2, 1):  # há códigos escritos com espaços ("XVB L0M4")
        for i in range(len(palavras) - n + 1):
            c = " ".join(palavras[i:i + n])
            norma = code_norm(c)
            if len(norma) >= (6 if norma.isdigit() else 5) and any(x.isdigit() for x in norma) and c not in out:
                out.append(c)
    return out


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


def as_written(ref: str, nome: str) -> str:
    """Se o nome do produto escreve o mesmo código com separadores ("5SY4116-7" vs "5SY41167"), usa essa forma."""
    alvo = code_norm(ref)
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-/]+[A-Za-z0-9]", nome or ""):
        if tok != ref and code_norm(tok) == alvo:
            return tok
    return ref
