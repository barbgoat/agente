"""Pesquisa aberta na Web com a Exa (exa.ai): só descobre links nos sites indicados. As páginas lê-as a app, com o leitor
de sempre (só esses sites, com o robots.txt e as pausas).

- A chave vem da variável de ambiente EXA_API_KEY: nunca se grava, nunca se mostra e nunca vai para os registos.
- Para a Exa vai só o texto do material, os sites e o país (nunca o projeto nem o cliente). Pedem-se só os links e os
  títulos, sem o texto das páginas.
"""
from __future__ import annotations

import logging
import os
import re

import httpx

from ..dominio.descoberta_web import (ARTIGO, CATEGORIA, LISTA, PDF, SERIE, SO_COM_JAVASCRIPT, TEXTO_MINIMO,
                                      codigo_da_loja, e_pdf,
                                      motivo_nao_lida, modelo_no_nome, nome_da_pagina, referencia_na_pagina,
                                      referencia_no_endereco, serie_do_modelo, serie_no_nome,
                                      variantes_da_serie, varios_produtos_no_endereco, zona_do_produto)
from ..dominio.dominios_web import host_of
from ..dominio.modelos import LinkWeb, PaginaFabricante
from ..dominio.portas import ErroDescoberta, LeitorWeb
from ..extracao.referencias import datasheet_of, ref_com_rotulo
from .fabricantes import marca_do_site, tipo_de_pagina

log = logging.getLogger("articlab.exa")

ENDERECO = "https://api.exa.ai/search"
VARIAVEL = "EXA_API_KEY"
RESULTADOS = 10


class Exa:
    nome = "Exa"

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._transport = transport  # nos testes, uma Exa falsa

    # ------------------------------------------------------------------ descobrir links
    def descobrir(self, texto: str, sites: list[str], pais: str = "PT", limite_s: float = 8.0) -> list[LinkWeb]:
        chave = (os.environ.get(VARIAVEL) or "").strip()
        if not chave:
            raise ErroDescoberta(f"falta a chave (variável {VARIAVEL})")
        if not sites:
            raise ErroDescoberta("não há sites na lista")
        corpo = {"query": texto, "includeDomains": list(sites), "numResults": RESULTADOS, "userLocation": pais}
        try:
            with httpx.Client(timeout=limite_s, transport=self._transport) as c:
                r = c.post(ENDERECO, json=corpo, headers={"x-api-key": chave})
        except httpx.ConnectTimeout:
            raise ErroDescoberta(f"sem ligação (não respondeu em {limite_s:g} s)") from None
        except httpx.TimeoutException:
            raise ErroDescoberta(f"não respondeu em {limite_s:g} s", contou=True) from None
        except httpx.HTTPError as e:
            raise ErroDescoberta(f"sem ligação ({type(e).__name__})") from None
        n = r.status_code
        if n == 401:
            raise ErroDescoberta("a chave foi recusada (HTTP 401)")
        if n == 402:
            raise ErroDescoberta("sem créditos (HTTP 402)")
        if n == 403:
            raise ErroDescoberta("acesso recusado (HTTP 403)")
        if n == 429:
            raise ErroDescoberta("demasiados pedidos seguidos (HTTP 429)")
        if n >= 400:
            raise ErroDescoberta(f"respondeu com um erro (HTTP {n})")
        try:
            dados = r.json()
            resultados = dados.get("results") or []
        except (ValueError, AttributeError):
            raise ErroDescoberta("a resposta não se percebeu", contou=True) from None
        links = []
        for x in resultados if isinstance(resultados, list) else []:
            url = str((x or {}).get("url") or "") if isinstance(x, dict) else ""
            if url.lower().startswith(("http://", "https://")):
                links.append(LinkWeb(url, " ".join(str(x.get("title") or "").split())[:200]))
        log.info("Exa: %d links", len(links))
        return links

    # ------------------------------------------------------------------ ler uma página
    def ler_pagina(self, leitor: LeitorWeb, url: str) -> PaginaFabricante:
        """O que a página do fabricante diz: a referência (escrita no nome ou no endereço, e sempre também no texto), ou a
        série. Um PDF não se descarrega aqui (os catálogos abrem-se a pedido). Uma página que compara ou lista vários
        produtos não se lê: não é a de nenhum deles. Do texto fica só a zona do produto (sem relacionados nem
        acessórios)."""
        dominio, marca, tipo = host_of(url), marca_do_site(url), tipo_de_pagina(url)
        if e_pdf(url):
            return PaginaFabricante(url, dominio, PDF, marca=marca)
        if varios_produtos_no_endereco(url):
            return PaginaFabricante(url, dominio, LISTA, marca=marca)
        p = leitor.ler_paginas([url])[0]
        if p.erro:
            if p.erro == "não é HTML":
                return PaginaFabricante(url, dominio, PDF, marca=marca)
            return PaginaFabricante(url, dominio, tipo, marca=marca, erro=motivo_nao_lida(p.erro))
        nome = nome_da_pagina(p.titulo)
        texto = getattr(p, "texto", "") or ""
        if len(texto.strip()) < TEXTO_MINIMO:
            return PaginaFabricante(url, dominio, tipo, nome=nome, marca=marca, erro=SO_COM_JAVASCRIPT)
        ref = serie = None
        modelo = modelo_no_nome(nome) if tipo != CATEGORIA else None
        if modelo:  # "DSBC-32- -PPVA-N3": um modelo com campos por preencher, mesmo num endereço de artigo
            tipo, serie = SERIE, serie_do_modelo(modelo)
        elif tipo in ("", ARTIGO):  # nunca o JSON-LD: nos fabricantes fala às vezes de outro produto (acessórios)
            ref = (referencia_na_pagina(nome, texto) or referencia_no_endereco(url, texto)
                   or ref_com_rotulo(texto))
        if not ref and not serie and tipo in ("", SERIE):
            serie = serie_no_nome(nome, marca)
            if not tipo and serie and re.search(r"\d", serie):
                serie = None  # num site que não se conhece, um código que não está no texto não é uma série
        if not tipo:
            tipo = ARTIGO if ref else SERIE if serie else ""
        if ref:
            texto = zona_do_produto(texto, ref)
        # o código da loja, só nos sites que não são de um fabricante
        da_loja = codigo_da_loja(texto, url) if not ref and not marca and tipo != CATEGORIA else None
        # numa série, as variantes que a página lista (códigos escritos nos links para páginas do mesmo site)
        variantes = [(c, u) for c, u in variantes_da_serie(getattr(p, "links", []) or [], serie or "")
                     if host_of(u) == dominio] if tipo == SERIE else []
        return PaginaFabricante(url, dominio, tipo, nome=nome, referencia=ref, serie=serie, marca=marca, texto=texto,
                                datasheet=datasheet_of(p), variantes=variantes, codigo_loja=da_loja)
