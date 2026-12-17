"""Texto de um PDF (fichas técnicas), só com a biblioteca base do Python.

Lê os blocos de conteúdo (comprimidos com Flate ou não) e junta o texto dos operadores Tj/TJ.
Não percebe todas as codificações de letra: o que não conseguir ler fica de fora (nunca se inventa texto).
Se o pacote "pypdf" estiver instalado, usa-o, porque lê mais fichas.
"""
from __future__ import annotations

import re
import zlib

from ..dominio import parametros

MAX_PAGINAS = 3         # para a referência: está sempre no início


def max_pdf_bytes() -> int:
    """ficha_mb (3.23)."""
    return int(parametros.v().ficha_mb * 1_000_000)


def max_paginas_ficha() -> int:
    """ficha_paginas (3.23): há fichas (Siemens) com dados técnicos até à 6.ª página de 10."""
    return int(parametros.v().ficha_paginas)

_STREAM = re.compile(rb"<<(.*?)>>\s*stream\r?\n(.*?)\r?\n?endstream", re.S)
_OPS = re.compile(rb"\((?:\\.|[^\\)])*\)\s*(?:Tj|'|\")|\[(?:\\.|[^\]])*\]\s*TJ|<[0-9A-Fa-f\s]+>\s*Tj")
_LITERAL = re.compile(rb"\(((?:\\.|[^\\)])*)\)")
_HEX = re.compile(rb"<([0-9A-Fa-f\s]+)>")
_ESC = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


def _literal(b: bytes) -> str:
    out = bytearray()
    i = 0
    while i < len(b):
        c = b[i:i + 1]
        if c == b"\\" and i + 1 < len(b):
            n = b[i + 1:i + 2]
            m = re.match(rb"[0-7]{1,3}", b[i + 1:i + 4])
            if m:
                out.append(int(m.group(0), 8) & 0xFF)
                i += 1 + len(m.group(0))
                continue
            out += _ESC.get(n, n)
            i += 2
            continue
        out += c
        i += 1
    return out.decode("latin-1")


def _hex(b: bytes) -> str:
    h = re.sub(rb"\s", b"", b)
    if len(h) % 2:
        h += b"0"
    raw = bytes.fromhex(h.decode())
    txt = raw.decode("latin-1")
    # letras de 2 bytes sem tabela de conversão não se conseguem ler: descarta
    return txt if sum(ch.isprintable() for ch in txt) >= 0.9 * max(len(txt), 1) else ""


def _texto_simples(dados: bytes) -> str:
    partes = []
    for m in _STREAM.finditer(dados):
        dic, corpo = m.group(1), m.group(2)
        if b"/Image" in dic or b"/DCTDecode" in dic:
            continue
        if b"FlateDecode" in dic:
            try:
                corpo = zlib.decompress(corpo)
            except zlib.error:
                try:
                    corpo = zlib.decompressobj().decompress(corpo)
                except zlib.error:
                    continue
        for op in _OPS.finditer(corpo):
            s = op.group(0)
            if s.startswith(b"<"):
                partes.append("".join(_hex(h) for h in _HEX.findall(s)))
            else:
                partes.append("".join(_literal(x) for x in _LITERAL.findall(s)))
            partes.append(" ")
        partes.append("\n")
    texto = "".join(partes)
    return re.sub(r"[^\S\n]+", " ", "".join(ch for ch in texto if ch.isprintable() or ch == "\n"))


def paginas_pdf(dados: bytes, max_paginas: int | None = None) -> list[str] | None:
    """O texto de cada página (até max_paginas), só com o pypdf. None se não for um PDF que ele consiga abrir. Uma
    ficha que é só imagem dá páginas vazias: não se faz OCR."""
    if not dados.startswith(b"%PDF"):
        return None
    try:
        import io

        import pypdf
        leitor = pypdf.PdfReader(io.BytesIO(dados))
        return [(p.extract_text() or "") for p in leitor.pages[:max_paginas or max_paginas_ficha()]]
    except Exception:  # PDF estragado ou encriptado
        return None


def texto_pdf(dados: bytes) -> str:
    if not dados.startswith(b"%PDF"):
        return ""
    try:
        import io

        import pypdf  # opcional
        leitor = pypdf.PdfReader(io.BytesIO(dados))
        return "\n".join((p.extract_text() or "") for p in leitor.pages[:MAX_PAGINAS])
    except ImportError:
        pass
    except Exception:
        pass
    return _texto_simples(dados)
