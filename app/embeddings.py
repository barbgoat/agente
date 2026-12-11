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
