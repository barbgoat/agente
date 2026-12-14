"""Módulo da kaiserkraft Portugal (www.kaiserkraft.pt): equipamento para armazém, oficina e escritório.

- Pesquisa: o robots.txt do site pede que os programas não usem a pesquisa ("/search", "?text="). Por isso só se
  procura no catálogo guardado no PC, feito com o mapa do site, que é público.
- Catálogo: sitemap.xml -> PRODUCT-pt-EUR-N.xml. O nome vem do endereço:
    /carros/carros-de-plataforma/carro-de-plataforma-km731/cxlxa-1000-x-600-x-1000-mm/p/M4955233/  (uma variante)
    /whiteboard-silva-movel-smit-visual/b/S33581539/                                              (um produto)
- Produto: a página não traz a referência do fabricante, só o número de artigo da kaiserkraft ("Nº: 850775 49"), que é
  com que se encomenda. A marca vem no título, a seguir a um travessão, e o preço é sem IVA.
"""
from __future__ import annotations

import re
from typing import Iterator

from ..dominio.modelos import EntradaCatalogo, Produto
from ..extracao.html import Page
from .base import Fonte

BASE = "https://www.kaiserkraft.pt"
LOJA = "kaiserkraft"
SITEMAP_MAX_BYTES = 60_000_000
ROTULO = "Número de artigo para encomenda (a loja não publica a do fabricante)"
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)\s*(?:\]\]>)?\s*</loc>")
_PRODUTO = re.compile(r"kaiserkraft\.pt/(.+)/[pb]/([A-Z]\d+)/?$")
_ARTIGO = re.compile(r"\bNº:\s*(\d{5,7}(?: \d{2})?)\b")
_PRECO = re.compile(r"(\d[\d.]*),(-|\d{2}) €\s+Preço[^()]{0,30}\(Preço s/IVA\)")


class Kaiserkraft(Fonte):
    tem_catalogo = True
    tem_pesquisa = False
    semelhanca_minima = 0.5  # loja de equipamento: num pedido elétrico só tem coisas vagamente parecidas

    def catalogo(self, progress=None) -> Iterator[EntradaCatalogo]:
        indice = self.web.get(BASE + "/sitemap.xml", max_bytes=SITEMAP_MAX_BYTES)
        mapas = [u for u in _LOC.findall(indice.text) if "/PRODUCT-" in u]
        vistos: set[str] = set()
        for i, mapa in enumerate(mapas, 1):
            if progress:
                progress(f"Catálogo {LOJA}: a ler mapa do site {i}/{len(mapas)}")
            r = self.web.get(mapa, max_bytes=SITEMAP_MAX_BYTES)
            if r.status_code >= 400:
                raise RuntimeError(f"{mapa}: HTTP {r.status_code}")  # meio catálogo não substitui o anterior
            for url in _LOC.findall(r.text):
                m = _PRODUTO.search(url)
                if not m or m[2] in vistos:
                    continue
                vistos.add(m[2])
                partes = [p.replace("-", " ") for p in m[1].split("/")]
                # categoria / subcategoria / produto / variante; nos produtos sem variantes só vem o nome
                cats, nome = (partes[:2], partes[2:]) if len(partes) > 2 else (partes[:-1], partes[-1:])
                yield EntradaCatalogo(url=url, nome=" ".join(nome), codigo_loja=m[2], categoria=" ".join(cats))

    def afinar(self, p: Page) -> Page:
        """Junta aos dados da página o número de artigo, a marca e o preço, que só estão no texto."""
        artigo = _ARTIGO.search(p.texto or "")
        if p.erro or not artigo or p.texto.startswith(ROTULO):
            return p
        titulo = (p.titulo or "").split("|")[0].strip()
        # "Cabo de bateria E-Drive – TENTE: para iões de lítio"
        marca = re.search(r" – ([^:–]{2,40}?)(?::|$)", titulo)
        preco = _PRECO.search(p.texto)
        p.produto = {"nome": titulo, "marca": marca[1].strip() if marca else p.produto.get("marca"), "mpn": artigo[1]}
        if preco:
            p.produto["preco"] = f"{preco[1]},{'00' if preco[2] == '-' else preco[2]}"
            p.produto["moeda"] = "€ s/IVA"
        # "1.295,- €" -> "1.295,00 €": senão o preço não se consegue confirmar na página
        p.texto = f"{ROTULO}: {artigo[1]}. " + re.sub(r"(\d),- €", r"\1,00 €", p.texto)
        return p

    def ler_produto(self, url: str) -> Produto | None:
        prod = super().ler_produto(url)
        if prod is not None:
            prod.codigo_loja = prod.referencia
        return prod

    def testar(self) -> str:
        """Diagnóstico para as Definições: não há pesquisa a experimentar, mas o mapa e um produto têm de abrir."""
        indice = self.web.get(BASE + "/sitemap.xml", max_bytes=SITEMAP_MAX_BYTES)
        mapas = [u for u in _LOC.findall(indice.text) if "/PRODUCT-" in u]
        if not mapas:
            return f"Falhou: o mapa do site não lista produtos (HTTP {indice.status_code})."
        url = next((u for u in _LOC.findall(self.web.get(mapas[-1], max_bytes=SITEMAP_MAX_BYTES).text)
                    if _PRODUTO.search(u)), None)
        prod = self.ler_produto(url) if url else None
        if prod is None or not prod.referencia:
            return "Falhou: o mapa do site abre, mas não consegui ler um produto."
        return (f"OK: lê o catálogo público e as páginas de produto (ex: {prod.nome}). Pesquisa-se por palavras, não por "
                "código, porque o site pede aos programas que não usem a pesquisa dele.")
