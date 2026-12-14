"""Fontes = um módulo por site/empresa. Para acrescentar um site com regras próprias:
  1. criar app/fontes/<site>.py com uma classe que herda de Fonte (base.py);
  2. registá-la em MODULOS abaixo.
Sites sem módulo próprio usam a Fonte genérica (detecção automática da pesquisa e da lista de produtos).
"""
from __future__ import annotations

from ..dominio.modelos import Site
from .leitor import WebSearcher
from .base import Fonte
from .kaiserkraft import Kaiserkraft
from .sonepar import Sonepar
from .unis import Unis

MODULOS: dict[str, type[Fonte]] = {
    "loja.sonepar.pt": Sonepar,
    "kaiserkraft.pt": Kaiserkraft,
    "unisgroup.com": Unis,
}

__all__ = ["Fonte", "Leitor", "MODULOS", "fonte_para"]


def fonte_para(site: Site, web: WebSearcher) -> Fonte:
    return MODULOS.get(site.domain, Fonte)(site, web)


class Leitor(WebSearcher):
    """O leitor que o programa usa: no teste de um site (Definições) conta com o módulo dele."""

    def test_site(self, site: Site, query: str = "disjuntor") -> str:
        fonte = fonte_para(site, self)
        if fonte.tem_pesquisa:
            return super().test_site(site, query)
        try:
            return fonte.testar()
        except Exception as e:
            return f"Falhou: {str(e)[:200] or type(e).__name__}"
