"""Fichas técnicas já lidas: o texto de cada página, guardado por endereço em data/fichas/ (não se guarda o PDF).

Uma ficha lida há menos de ficha_dias (regras.toml, 3.23) não se volta a descarregar.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from .config import DATA_DIR
from ..dominio import parametros
from .ficheiros import gravar, ler

PASTA = DATA_DIR / "fichas"


def _ficheiro(url: str, pasta: Path) -> Path:
    return pasta / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".json")


def ler_ficha(url: str, pasta: Path | None = None) -> list[str] | None:
    """As páginas guardadas desta ficha, ou None se não estiver guardada, for antiga ou estiver estragada."""
    f = _ficheiro(url, pasta or PASTA)
    try:
        d = json.loads(ler(f))
    except (OSError, ValueError):
        return None
    if d.get("url") != url or time.time() - float(d.get("lida_em", 0)) > parametros.v().ficha_dias * 86400:
        return None
    paginas = d.get("paginas")
    return paginas if isinstance(paginas, list) and all(isinstance(p, str) for p in paginas) else None


def guardar_ficha(url: str, paginas: list[str], pasta: Path | None = None) -> None:
    try:
        gravar(_ficheiro(url, pasta or PASTA), json.dumps({"url": url, "lida_em": time.time(), "paginas": paginas},
                                                           ensure_ascii=False))
    except OSError:
        pass  # sem cache, a ficha volta a ler-se da próxima vez
