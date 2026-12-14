"""Fontes = um módulo por site/empresa. Para acrescentar um site com regras próprias:
  1. criar app/fontes/<site>.py com uma classe que herda de Fonte (base.py);
  2. registá-la em MODULOS abaixo.
Sites sem módulo próprio usam a Fonte genérica (detecção automática da pesquisa e da lista de produtos).
"""
from __future__ import annotations

from ..infra.config import Site
from ..infra.http import WebSearcher
from .base import Fonte
from .sonepar import Sonepar

MODULOS: dict[str, type[Fonte]] = {
    "loja.sonepar.pt": Sonepar,
}

__all__ = ["Fonte", "MODULOS", "fonte_para"]


def fonte_para(site: Site, web: WebSearcher) -> Fonte:
    return MODULOS.get(site.domain, Fonte)(site, web)
