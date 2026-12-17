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

from ..dominio.modelos import EntradaCatalogo, Ficha, Produto, Site
from ..extracao.html import Page
from .leitor import WebSearcher


class Fonte:
    """Fonte genérica: funciona com qualquer site. Módulos de sites específicos herdam e afinam."""
    tem_catalogo = False           # True se a fonte sabe listar o catálogo inteiro
    tem_pesquisa = True            # False se o site pede aos programas que não usem a pesquisa dele (robots.txt)
    semelhanca_minima = 0.0        # produtos do catálogo menos parecidos com o pedido do que isto (0 a 1) ignoram-se
    catalogo_de_codigos = False    # True se o catálogo só tem códigos: procura-se por eles, não por palavras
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
    def afinar(self, pagina: Page) -> Page:
        """Completa os dados de uma página com o que só este site escreve à sua maneira."""
        return pagina

    def primeiro_produto(self, urls, tentativas: int = 3) -> tuple[Produto | None, str]:
        """Para os testes das Definições: o primeiro destes produtos que se lê com referência, ou porque falharam todos.
        Experimenta vários, porque uma página lenta ou retirada não quer dizer que o site não sirva."""
        erros = []
        for url in list(urls)[:tentativas]:
            p = self.web.fetch_page(url)  # fica em memória: ler_produto já a encontra
            if p.erro:
                erros.append(p.erro)
                continue
            prod = self.ler_produto(url)
            if prod is not None and prod.referencia:
                return prod, ""
            erros.append("")
        if not erros:
            return None, "o mapa do site não lista produtos."
        if any("timed out" in e.lower() or "timeout" in e.lower() for e in erros):
            return None, ("as páginas de produto demoraram mais de "
                          f"{self.web.cfg.web.timeout_s:g} s a responder. O site pode estar lento: tente outra vez.")
        if any(e.startswith("HTTP") for e in erros):
            return None, f"as páginas de produto respondem {next(e for e in erros if e.startswith('HTTP'))}."
        if any(erros):
            return None, f"as páginas de produto não abrem ({next(e for e in erros if e)[:80]})."
        return None, "as páginas de produto abrem, mas não consegui ler a referência."

    def ler_produto(self, url: str) -> Produto | None:
        from ..extracao.referencias import datasheet_of, manufacturer_ref, name_and_brand
        p = self.afinar(self.web.fetch_page(url))  # fica em memória: a leitura seguinte já a encontra assim
        if p.erro:
            if p.erro in ("HTTP 404", "HTTP 410"):
                return Produto(url=url, fonte=self.dominio, inexistente=True)
            return None
        nome, marca = name_and_brand(p)
        preco = p.produto.get("preco")
        prod = Produto(url=p.url, fonte=self.dominio, nome=nome, marca=marca, referencia=manufacturer_ref(p),
                       datasheet=datasheet_of(p), texto=p.texto, texto_produto=p.texto_produto, estado=p.estado,
                       preco=f"{preco} {p.produto.get('moeda') or ''}".strip() if preco else None)
        if not prod.referencia and prod.datasheet:
            prod.referencia = self.ref_da_ficha(prod.datasheet, nome, p.url)
            prod.ref_da_ficha = bool(prod.referencia)
        return prod

    def ler_ficha(self, url: str) -> Ficha:
        """O texto da ficha técnica (PDF) até 12 páginas e 8 MB, só com o pypdf, com o leitor de sempre (só os sites
        permitidos, com o robots.txt). Fica guardada 30 dias: a mesma ficha não se volta a descarregar."""
        from ..extracao.pdf import max_pdf_bytes, paginas_pdf
        from ..infra import cache_fichas
        guardada = cache_fichas.ler_ficha(url)
        if guardada is not None:
            return Ficha(url, guardada)
        try:
            r = self.web.get(url, max_bytes=max_pdf_bytes())
        except Exception as e:  # sem rede, domínio ou robots.txt, ficha grande demais
            return Ficha(url, erro=str(e) or type(e).__name__)
        if r.status_code >= 400:
            return Ficha(url, erro=f"HTTP {r.status_code}")
        paginas = paginas_pdf(r.content)
        if paginas is None:
            return Ficha(url, erro="não é um PDF que se consiga ler")
        cache_fichas.guardar_ficha(url, paginas)
        return Ficha(url, paginas)

    def ref_da_ficha(self, pdf_url: str, nome: str, url: str) -> str | None:
        """Referência do fabricante lida na ficha técnica (PDF), só quando é inequívoca."""
        from ..extracao.referencias import ref_from_datasheet
        from ..extracao.pdf import max_pdf_bytes, texto_pdf
        try:
            r = self.web.get(pdf_url, max_bytes=max_pdf_bytes())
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
