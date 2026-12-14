"""Contrato de uma fonte (um site/empresa). Cada site é um módulo próprio que cumpre esta interface.

Uma fonte sabe:
  - pesquisar(termos)      -> a página de resultados do site e os itens {url, texto};
  - ler_produto(url)       -> os dados de um produto lidos da página (referência do fabricante, marca...);
  - catalogo()             -> (opcional) todos os produtos do site, para o índice local;
  - categorias()           -> (opcional) nomes das categorias, para enriquecer o índice;
  - listar_categoria()     -> (opcional) uma página da listagem de uma categoria, com o nome completo,
                              a marca e a referência do fabricante (completa o índice aos poucos).

Quando a página do produto não mostra a referência do fabricante, a fonte genérica procura-a na ficha
técnica (PDF), só se lá estiver com um rótulo ("Part number"...) ou se for o mesmo código do nome/endereço.

O acesso à internet passa SEMPRE pelo WebSearcher (domínios permitidos, robots.txt, pausas, repetições).
"""
from __future__ import annotations

from typing import Iterator

from ..infra.config import Site
from ..extracao.html import Page
from .leitor import WebSearcher
from ..dominio.modelos import EntradaCatalogo, Produto


class Fonte:
    """Fonte genérica: funciona com qualquer site. Módulos de sites específicos herdam e afinam."""
    tem_catalogo = False           # True se a fonte sabe listar o catálogo inteiro
    tem_listagens = False          # True se a fonte sabe ler as listagens de categoria

    def __init__(self, site: Site, web: WebSearcher):
        self.site = site
        self.web = web

    @property
    def dominio(self) -> str:
        return self.site.domain

    # ---------------------------------------------------------------- pesquisa no site
    def pesquisar(self, termos: str) -> tuple[Page | None, list[dict]]:
        return self.web.search_site(self.site, termos)

    # ---------------------------------------------------------------- página de produto
    def ler_produto(self, url: str) -> Produto | None:
        from ..extracao.referencias import datasheet_of, manufacturer_ref, name_and_brand
        p = self.web.fetch_page(url)
        if p.erro:
            if p.erro in ("HTTP 404", "HTTP 410"):
                return Produto(url=url, fonte=self.dominio, inexistente=True)
            return None
        nome, marca = name_and_brand(p)
        preco = p.produto.get("preco")
        prod = Produto(url=p.url, fonte=self.dominio, nome=nome, marca=marca, referencia=manufacturer_ref(p),
                       datasheet=datasheet_of(p), texto=p.texto,
                       preco=f"{preco} {p.produto.get('moeda') or ''}".strip() if preco else None)
        if not prod.referencia and prod.datasheet:
            prod.referencia = self.ref_da_ficha(prod.datasheet, nome, p.url)
            prod.ref_da_ficha = bool(prod.referencia)
        return prod

    def ref_da_ficha(self, pdf_url: str, nome: str, url: str) -> str | None:
        """Referência do fabricante lida na ficha técnica (PDF), só quando é inequívoca."""
        from ..extracao.referencias import ref_from_datasheet
        from ..extracao.pdf import MAX_PDF_BYTES, texto_pdf
        try:
            r = self.web.get(pdf_url, max_bytes=MAX_PDF_BYTES)
            if r.status_code >= 400:
                return None
            return ref_from_datasheet(texto_pdf(r.content), nome, url)
        except Exception:  # PDF bloqueado, grande demais ou ilegível: fica sem referência (nunca se adivinha)
            return None

    # ---------------------------------------------------------------- catálogo (opcional)
    def catalogo(self, progress=None) -> Iterator[EntradaCatalogo]:
        return iter(())

    def categorias(self) -> dict[str, str]:
        return {}

    def categoria_de(self, url: str) -> str | None:
        """Código da categoria a que o produto pertence (para ler a listagem dessa categoria)."""
        return None

    def listar_categoria(self, cat: str, pagina: int) -> tuple[list[EntradaCatalogo], bool]:
        """Uma página da listagem da categoria: (produtos, há mais páginas?)."""
        return [], False
