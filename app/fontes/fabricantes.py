"""Sites de fabricantes da pesquisa na Web (Exa): a marca de cada um e o tipo de página, pelo endereço.

O tipo decide o que se lê da página: num artigo, a referência escrita no nome; numa série, o nome da série (nunca uma
referência, porque depende do modelo); numa categoria, nada. Um site que não está aqui lê-se pelo nome da página.
"""
from __future__ import annotations

import re
from urllib.parse import unquote

from ..dominio.descoberta_web import ARTIGO, CATEGORIA, SERIE
from ..dominio.dominios_web import matching_domain

# domínio -> (marca, ((tipo, padrão no endereço), ...)); o primeiro padrão que encaixa decide
SITES: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "festo.com": ("Festo", ((ARTIGO, r"/a/\d+/?$"), (SERIE, r"/p/[^/?#]*-id_[^/?#]+"), (CATEGORIA, r"/c/"))),
    "smc.eu": ("SMC", ((SERIE, r"~\d+~cfg"), (CATEGORIA, r"~\d+~nav"))),
    "smcworld.com": ("SMC", ()),
    "siemens.com": ("Siemens", ()),
    "telemecaniquesensors.com": ("Telemecanique Sensors", ((ARTIGO, r"/product/reference/[^/?#]+"),)),
}


def _site(url: str):
    dominio = matching_domain(url, list(SITES))
    return SITES.get(dominio) if dominio else None


def marca_do_site(url: str) -> str | None:
    s = _site(url)
    return s[0] if s else None


def tipo_de_pagina(url: str) -> str:
    """ARTIGO, SERIE, CATEGORIA, ou "" se o endereço não diz (lê-se então pelo nome da página)."""
    s = _site(url)
    endereco = unquote(url.split("#")[0])  # a SMC escreve "~" como %7E
    for tipo, padrao in (s[1] if s else ()):
        if re.search(padrao, endereco, re.I):
            return tipo
    return ""
