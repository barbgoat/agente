"""Módulo da Sonepar Portugal (loja.sonepar.pt). Só o que é específico deste site.

- Catálogo: o mapa do site público (sitemap.xml -> sitemap1..N.xml) lista todos os produtos; o nome vem
  do endereço ("…/produtos/w01/01/03/5sy4116-7-disj-10ka-1p-16a_218905") e o código Sonepar do fim.
- Categorias: os links "/produtos/wXX/YY/ZZ" da página inicial têm o nome da categoria.
- Listagem de categoria ("/produtos/wXX/YY/ZZ/pagina/N", 24 por página): traz num bloco JSON
  (<script id="v-products">) o nome completo, a marca e a referência do fabricante ("externalReference")
  de cada produto. O mapa do site também lista produtos que já não existem; as listagens só os que existem.
- Produto: "Ref. fabricante 5SY41167 Ref. Sonepar 218905 GTIN …" (lido pelo extrator genérico).
"""
from __future__ import annotations

import json
import re
from typing import Iterator

from bs4 import BeautifulSoup

from ..dominio.modelos import EntradaCatalogo, Produto
from .base import Fonte

BASE = "https://loja.sonepar.pt"
SITEMAP_MAX_BYTES = 40_000_000
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_PRODUTO = re.compile(r"/produtos/(w\d+/\d+/\d+)/([^/]+)_(\d+)/?$")
_COD_SONEPAR = re.compile(r"(?:Ref\.|C[óo]digo)\s+Sonepar\s*:?\s*(\d+)", re.I)
_CAT = re.compile(r"/produtos/(w\d+/\d+/\d+)/")
_JSON_PRODUTOS = re.compile(r'<script[^>]*id="v-products"[^>]*>\s*(.*?)\s*</script>', re.S)


class Sonepar(Fonte):
    tem_catalogo = True
    tem_listagens = True

    def categorias(self) -> dict[str, str]:
        r = self.web.get(BASE + "/")
        soup = BeautifulSoup(r.text, "html.parser")
        out: dict[str, str] = {}
        for a in soup.find_all("a", href=True):
            m = re.search(r"/produtos/(w\d+/\d+/\d+)/?$", a["href"])
            nome = " ".join(a.get_text(" ", strip=True).split())
            if m and nome and m.group(1) not in out:
                out[m.group(1)] = nome
        return out

    def catalogo(self, progress=None) -> Iterator[EntradaCatalogo]:
        cats = {}
        try:
            cats = self.categorias()
        except Exception:  # sem nomes de categoria o catálogo funciona na mesma
            pass
        indice = self.web.get(BASE + "/sitemap.xml", max_bytes=SITEMAP_MAX_BYTES)
        mapas = [u for u in _LOC.findall(indice.text) if u.endswith(".xml")] or [BASE + "/sitemap.xml"]
        for i, mapa in enumerate(mapas, 1):
            if progress:
                progress(f"Catálogo Sonepar: a ler mapa do site {i}/{len(mapas)}")
            r = self.web.get(mapa, max_bytes=SITEMAP_MAX_BYTES)
            if r.status_code >= 400:
                continue
            for url in _LOC.findall(r.text):
                m = _PRODUTO.search(url)
                if not m:
                    continue
                cat, slug, cod = m.groups()
                yield EntradaCatalogo(url=url, nome=slug.replace("-", " "), codigo_loja=cod,
                                      categoria=cats.get(cat, ""), cat=cat)

    def categoria_de(self, url: str) -> str | None:
        m = _CAT.search(url)
        return m.group(1) if m else None

    def listar_categoria(self, cat: str, pagina: int) -> tuple[list[EntradaCatalogo], bool]:
        url = f"{BASE}/produtos/{cat}" + (f"/pagina/{pagina}" if pagina > 1 else "")
        r = self.web.get(url)
        if r.status_code >= 400:
            raise RuntimeError(f"listagem {url}: HTTP {r.status_code}")
        m = _JSON_PRODUTOS.search(r.text)
        if not m:  # a página mudou de formato: não se tira conclusão nenhuma (nada é marcado inexistente)
            raise RuntimeError(f"listagem {url}: sem dados dos produtos")
        out = []
        for d in json.loads(m.group(1) or "[]"):
            link, cod = str(d.get("url") or ""), str(d.get("reference") or "")
            if not link or not cod:
                continue
            out.append(EntradaCatalogo(
                url=link, nome=" ".join(str(d.get("name") or "").split()), codigo_loja=cod,
                categoria=str(d.get("subFamilyName") or ""), marca=str(d.get("brandName") or "").strip(),
                referencia=str(d.get("externalReference") or "").strip(), cat=cat, estado=1))
        tem_mais = f"/produtos/{cat}/pagina/{pagina + 1}" in r.text
        return out, tem_mais

    def ler_produto(self, url: str) -> Produto | None:
        prod = super().ler_produto(url)
        if prod is not None:
            m = _COD_SONEPAR.search(prod.texto) or re.search(r"_(\d+)/?$", url)
            prod.codigo_loja = m.group(1) if m else None
        return prod
