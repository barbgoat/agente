"""Fontes = um módulo por site/empresa. Para acrescentar um site com regras próprias:
  1. criar app/fontes/<site>.py com uma classe que herda de Fonte (base.py);
  2. registá-la em MODULOS abaixo.
Sites sem módulo próprio usam a Fonte genérica (detecção automática da pesquisa e da lista de produtos).
"""
from __future__ import annotations

from ..config import Site
from ..web import WebSearcher
from .base import EntradaCatalogo, Fonte, Produto
from .sonepar import Sonepar

MODULOS: dict[str, type[Fonte]] = {
    "loja.sonepar.pt": Sonepar,
}

__all__ = ["EntradaCatalogo", "Fonte", "Produto", "MODULOS", "fonte_para"]


def fonte_para(site: Site, web: WebSearcher) -> Fonte:
    return MODULOS.get(site.domain, Fonte)(site, web)
