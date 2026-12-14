"""Módulo da UNIS Group (www.unisgroup.com, versão portuguesa): peças de automação, na maioria recondicionadas.

- Pesquisa: o robots.txt do site pede que os programas não usem a pesquisa ("?search="). Por isso só se procura no
  catálogo guardado no PC, feito com o mapa do site, que é público.
- Catálogo: /pt-pt/sitemap.xml -> um ficheiro .xml.gz com /pt-pt/produtos/<código>. Não há nomes, só códigos: por isso
  procura-se pelos códigos que vierem no pedido. O endereço perde os separadores ("BUS3-15/30" -> "bus3-15-30"): serve
  para encontrar a página, mas a referência que se mostra é a da página.
- Produto: o texto diz o estado da peça ("Recondicionados" ou "Novo") e o preço sem IVA, e a seguir o preço da REPARAÇÃO
  de uma peça do cliente, que não é o do produto. Os dados schema.org não servem para o preço: misturam os dois e
  trazem outro valor.
"""
from __future__ import annotations

import re
import zlib
from typing import Iterator

from ..dominio.modelos import EntradaCatalogo
from ..extracao.html import Page
from .base import Fonte

BASE = "https://www.unisgroup.com/pt-pt"
LOJA = "UNIS"
MAPA_MAX_BYTES = 60_000_000
ROTULO = "Referência do fabricante"
RECONDICIONADO = "recondicionado"
SO_REPARACAO = "só reparação, a loja não a vende"
POR_CONFIRMAR = "novo ou recondicionado, confirme na página"
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)\s*(?:\]\]>)?\s*</loc>")
_PRODUTO = re.compile(r"unisgroup\.com/pt-pt/produtos/([^/?#]+)/?$")
# "Recondicionados Produto reutilizável… Preço 1 402,00 € sem IVA" (o preço pode ser "Preço mediante solicitação")
_VENDA = re.compile(r"\b(Recondicionados?|Novo) Produto(?!s)(.*?)\bPreço (?:(\d[\d .]*,\d{2}) € sem IVA|Preço mediante)")
_REPARACAO = re.compile(r"O seu produto tem anomalias|\bReparação\b")
_FICHA = re.compile(r"Informações de produto \".*?\"(.*?)(?:Fechar menu|avaliações|$)")


def _descomprimir(b: bytes) -> str:
    if b[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(wbits=31)
        b = d.decompress(b, MAPA_MAX_BYTES)
        if d.unconsumed_tail:
            raise RuntimeError("o mapa do site é demasiado grande")
    return b.decode("utf-8", "replace")


class Unis(Fonte):
    tem_catalogo = True
    tem_pesquisa = False
    catalogo_de_codigos = True

    def _mapas(self) -> list[str]:
        r = self.web.get(BASE + "/sitemap.xml", max_bytes=MAPA_MAX_BYTES)
        if r.status_code >= 400:
            raise RuntimeError(f"mapa do site: HTTP {r.status_code}")
        return _LOC.findall(_descomprimir(r.content))

    def _produtos(self, mapa: str) -> Iterator[tuple[str, str]]:
        r = self.web.get(mapa, max_bytes=MAPA_MAX_BYTES)
        if r.status_code >= 400:
            raise RuntimeError(f"{mapa}: HTTP {r.status_code}")  # meio catálogo não substitui o anterior
        for url in _LOC.findall(_descomprimir(r.content)):
            m = _PRODUTO.search(url)
            if m:
                yield url, m[1]

    def catalogo(self, progress=None) -> Iterator[EntradaCatalogo]:
        mapas = self._mapas()
        for i, mapa in enumerate(mapas, 1):
            if progress:
                progress(f"Catálogo {LOJA}: a ler mapa do site {i}/{len(mapas)}")
            for url, codigo in self._produtos(mapa):
                yield EntradaCatalogo(url=url, nome=codigo.upper(), referencia=codigo.upper())

    def afinar(self, p: Page) -> Page:
        """Fica só com o que é do produto à venda: código, marca, estado e preço. O resto da página é igual em todas, e o
        preço da reparação não pode passar pelo do produto."""
        ref = (p.produto.get("nome") or "").strip()
        if p.erro or not ref or p.texto.startswith(ROTULO):
            return p
        marca = p.produto.get("marca")
        if marca and marca.lower() == "diversen":  # "vários", em neerlandês: a loja não sabe a marca
            marca = None
        elif marca and len(marca) <= 3:
            marca = marca.upper()  # "B&r", "Abb"
        fim = _REPARACAO.search(p.texto)
        vendas = _VENDA.findall(p.texto[:fim.start()] if fim else p.texto)
        # à venda nova e recondicionada: fica a nova
        venda = next((v for v in vendas if v[0] == "Novo"), vendas[0] if vendas else None)
        if venda:
            p.estado = "" if venda[0] == "Novo" else RECONDICIONADO
        else:
            p.estado = SO_REPARACAO if fim and "Preço" not in p.texto[:fim.start()] else POR_CONFIRMAR
        preco = re.sub(r"[ .]", "", venda[2]) if venda and venda[2] else None
        if preco:
            preco = f"{int(preco[:-3]):,}".replace(",", ".") + preco[-3:]  # "1 402,00" -> "1.402,00"
        categoria = (p.produto.get("categoria") or "").split(">")[-1].strip()
        nome = f"{categoria} {ref}".strip()
        ficha = _FICHA.search(p.texto)
        detalhes = re.sub(r"Marca: DIVERSEN\b", "", ficha[1], flags=re.I) if ficha else ""
        p.produto = {k: v for k, v in (("nome", nome), ("marca", marca), ("mpn", ref), ("preco", preco),
                                       ("moeda", "€ s/IVA" if preco else None)) if v}
        p.titulo = nome
        p.texto = " ".join(x for x in (
            f"{ROTULO}: {ref}.", f"Marca: {marca}." if marca else "", f"Categoria: {categoria}." if categoria else "",
            f"Estado: {p.estado or 'novo'}.", f"Preço: {preco} € s/IVA." if preco else "Preço: sob consulta.",
            " ".join(detalhes.split())) if x)
        return p

    def testar(self) -> str:
        """Diagnóstico para as Definições: não há pesquisa a experimentar, mas o mapa e um produto têm de abrir."""
        url = next((u for mapa in self._mapas() for u, _ in self._produtos(mapa)), None)
        if url is None:
            return "Falhou: o mapa do site não lista produtos."
        prod = self.ler_produto(url)
        if prod is None or not prod.referencia:
            return "Falhou: o mapa do site abre, mas não consegui ler um produto."
        return (f"OK: lê o catálogo público e as páginas de produto (ex: {prod.nome}). Pesquisa-se por código, não por "
                "palavras, porque o catálogo só tem códigos e o site pede aos programas que não usem a pesquisa dele.")
