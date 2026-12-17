"""Pesquisa aberta na Web (Exa), depois das lojas: descobre páginas de fabricantes e lê nelas a referência.

- No máximo MAX_PESQUISAS por pedido: em português e, só se essa não der nada, em inglês.
- A Exa só dá os links: as páginas lê-as a app, com o leitor de sempre (só os sites da lista, com o robots.txt), no
  máximo PAGINAS_POR_PESQUISA por pesquisa e LIMITE_TOTAL_S por pedido. Pára na primeira página que dê uma referência
  "exato" ou "provável".
- A referência tem de estar escrita na página. Uma página de série, um PDF ou uma página que não se leu ficam "opção",
  só com o link (a referência fica vazia: não se pode guardar).
- Pesquisas iguais não se pagam outra vez durante 7 dias; contam-se as do mês e, no limite, não se chama.
- Sem chave, sem créditos, sem rede ou mais de LIMITE_EXA_S: um aviso, e a pesquisa continua sem a Exa.
Quando se chama (e o pedido vago) decide-se em pesquisa.py, com as regras de dominio/descoberta_web.py e essenciais.py.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from ..dominio.descoberta_web import (CATEGORIA, CODIGO_NO_TITULO, LISTA, MAX_VARIANTES, PDF, SERIE, SERIE_ESCOLHA,
                                      VARIANTE_NAO_LIDA, chave_da_pesquisa, escolher_variantes,
                                      codigo_no_titulo, contador_texto,
                                      em_ingles, ordenar_links, sem_lingua)
from ..dominio.caracteristicas import outra_versao
from ..dominio.dominios_web import host_of, matching_domain, url_allowed
from ..dominio.modelos import OPCAO, LinkWeb, PaginaFabricante, Site
from ..dominio.portas import Definicoes, ErroDescoberta, Ligacoes
from ..dominio.regras import candidate, rank_candidates
from ..dominio.texto import as_written, norm_ref, relevance

LIMITE_EXA_S = 8.0          # espera máxima por cada pesquisa da Exa
LIMITE_TOTAL_S = 20.0       # tudo o que a Web acrescenta a um pedido (pesquisas e páginas)
PAGINAS_POR_PESQUISA = 4    # links abertos (ou mostrados, se forem PDF) por pesquisa
MAX_PESQUISAS = 2           # português e inglês
PAIS = "PT"
TEMPO_PAGINA_S = 8.0        # espera máxima por uma página
TEXTO_PARA_SEMELHANCA = 1500  # o começo da página, onde está o produto, conta para a semelhança com o pedido
PREFIXO = "Pesquisa na Web (Exa)"
BONS = ("exato", "provável")


def _s(segundos: float) -> str:
    return f"{round(segundos, 1):g} s"


def _links(n: int) -> str:
    return f"{n} link" + ("" if n == 1 else "s")


@dataclass
class _OpcoesWebDaExa:
    paginas_por_site: int = 1
    timeout_s: float = TEMPO_PAGINA_S
    respeitar_robots: bool = True  # sempre, nos sites da pesquisa na Web


@dataclass
class _DefinicoesDaExa:
    """As definições do leitor das páginas dos fabricantes: só os sites da pesquisa na Web."""
    sites: list[Site]
    web: _OpcoesWebDaExa
    nivel: str = ""
    max_alternativas: int = 3
    limiar_local: float = 0.75
    exa: object = None

    @property
    def allowed_domains(self) -> list[str]:
        return [s.domain for s in self.sites]


@dataclass
class ResultadoWeb:
    linhas: list[dict] = field(default_factory=list)    # com nível (exato, provável, a confirmar, alternativa)
    opcoes: list[dict] = field(default_factory=list)    # "opção": série, categoria, PDF, página não lida, sem referência
    avisos: list[str] = field(default_factory=list)
    processo: list[str] = field(default_factory=list)   # o que se fez, para "Como se chegou a este resultado"
    pesquisas: int = 0                                   # pesquisas feitas à Exa (que contam para o limite)
    contador: str = ""                                   # "Exa: X de 1000 este mês, neste computador."
    escondidas: int = 0                                  # páginas de outro modelo pelo título (não se mostram)


class PesquisaWeb:
    def __init__(self, cfg: Definicoes, lig: Ligacoes, progress: Callable[[str], None] | None = None):
        self.cfg = cfg
        self.lig = lig
        self.progress = progress or (lambda m: None)
        self.opcoes = getattr(cfg, "exa", None)
        self._leitor = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ estado
    def ligada(self) -> bool:
        return bool(self.opcoes is not None and self.opcoes.ativo and self.lig.descoberta is not None
                    and self.lig.uso_descoberta is not None)

    @property
    def sites(self) -> list[str]:
        return list(self.opcoes.sites) if self.opcoes is not None else []

    def contador(self) -> str:
        return contador_texto(self.lig.uso_descoberta.usadas(), self.opcoes.limite_mensal)

    def leitor(self):
        """Um leitor só para os sites da pesquisa na Web (criado na primeira página)."""
        with self._lock:
            if self._leitor is None:
                web = getattr(self.cfg, "web", None)
                tempo = min(float(getattr(web, "timeout_s", 0) or TEMPO_PAGINA_S), TEMPO_PAGINA_S)
                self._leitor = self.lig.novo_leitor(_DefinicoesDaExa([Site(d) for d in self.sites],
                                                                     _OpcoesWebDaExa(timeout_s=tempo), exa=self.opcoes))
            return self._leitor

    def fechar(self) -> None:
        with self._lock:
            if self._leitor is not None:
                self._leitor.close()
                self._leitor = None

    def ler_ficha(self, url: str):
        """A ficha técnica de uma página de fabricante, com o mesmo leitor (só os sites da lista)."""
        dominio = matching_domain(url, self.sites)
        return self.lig.fonte_para(Site(dominio), self.leitor()).ler_ficha(url) if dominio else None

    # ------------------------------------------------------------------ a pesquisa
    def procurar(self, pedido: str, quantidade: float | None = None, ja: set[str] | frozenset = frozenset(),
                 rejeitadas: set[str] | frozenset = frozenset(), max_alt: int = 3) -> ResultadoWeb:
        """ja: referências (normalizadas) que já estão nos resultados das lojas. rejeitadas: as deste projeto."""
        out = ResultadoWeb()
        inicio = time.monotonic()
        ex = ThreadPoolExecutor(4)
        try:
            self._procurar(out, pedido, quantidade, set(ja), set(rejeitadas), max_alt,
                           lambda: LIMITE_TOTAL_S - (time.monotonic() - inicio), ex)
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
            out.contador = self.contador()
        return out

    def _procurar(self, out: ResultadoWeb, pedido: str, quantidade, ja: set[str], rejeitadas: set[str], max_alt: int,
                  restante: Callable[[], float], ex: ThreadPoolExecutor) -> None:
        if not self.sites:
            out.avisos.append("Exa: não há sites na lista (config.json, secção \"exa\"). A pesquisa continuou sem a Exa.")
            return
        en = em_ingles(pedido)
        textos = [("português", pedido)] + ([("inglês", en)] if en else [])
        cands: list[dict] = []
        nao_lidas: list[tuple[str, str]] = []
        vistos: set[str] = set()
        refs: set[str] = set()
        series = feitas = 0
        for i, (lingua, texto) in enumerate(textos[:MAX_PESQUISAS]):
            if i and (cands or series):
                out.processo.append(f"Pesquisa em {lingua}: não feita, porque a primeira já deu resultados.")
                break
            if restante() < 1:
                out.avisos.append(f"Exa: passaram {LIMITE_TOTAL_S:g} s; a pesquisa em {lingua} não se fez.")
                break
            links = self._descobrir(texto, lingua, out, ex, restante)
            if links is None:
                break  # falhou ou chegou ao limite: a segunda falhava da mesma forma
            feitas += 1
            parar, n = False, 0
            for link in ordenar_links([x for x in links if url_allowed(x.url, self.sites)]):
                if n >= PAGINAS_POR_PESQUISA:
                    break
                chave = sem_lingua(link.url)
                if chave in vistos:
                    continue
                vistos.add(chave)
                n += 1
                if restante() < 0.5:
                    out.avisos.append(f"Exa: passaram {LIMITE_TOTAL_S:g} s; as outras páginas ficaram por abrir.")
                    parar = True
                    break
                pag = self._ler(link.url, ex, min(TEMPO_PAGINA_S, restante()))
                site = matching_domain(link.url, self.sites) or pag.dominio
                cand = self._uma_pagina(out, pedido, quantidade, en, link, pag, site, ja, rejeitadas, refs, nao_lidas)
                series += pag.tipo == SERIE and not pag.erro
                if pag.tipo == SERIE and not pag.erro and pag.variantes:
                    das_variantes, parar = self._variantes(out, pedido, quantidade, en, pag, site, ja, rejeitadas, refs,
                                                           nao_lidas, ex, restante)
                    cands += das_variantes
                    if parar:
                        break
                if cand is None:
                    continue
                cands.append(cand)
                sozinha = rank_candidates([dict(cand)], pedido, 0, None, PREFIXO)
                if sozinha and sozinha[0]["confianca"] in BONS:
                    out.processo.append(f"Parou aqui: esta página deu uma referência {sozinha[0]['confianca']}; "
                                        "não se abriram mais.")
                    parar = True
                    break
            if parar:
                break
        out.linhas = rank_candidates(cands, pedido, max_alt, rejeitadas, PREFIXO) if cands else []
        if nao_lidas:
            quais = "; ".join(f"{s}: {m}" for s, m in nao_lidas[:3]) + ("; ..." if len(nao_lidas) > 3 else "")
            out.avisos.append(f"Exa: {len(nao_lidas)} página(s) não se leram. {quais[0].upper() + quais[1:]}. Ficam na "
                              "tabela só com o link.")
        if out.escondidas:
            out.avisos.append(f"Exa: {out.escondidas} página(s) de outro modelo pelo título (ex.: outra versão) não se "
                              "mostram; estão no Porquê?.")
        if feitas and not out.linhas and not out.opcoes:
            out.avisos.append("Exa: não encontrou nos sites da lista páginas que sirvam para este pedido.")

    def _descobrir(self, texto: str, lingua: str, out: ResultadoWeb, ex: ThreadPoolExecutor,
                   restante: Callable[[], float]) -> list[LinkWeb] | None:
        """Os links desta pesquisa: os guardados, se for igual a uma de há menos de 7 dias, ou os da Exa (conta para o
        limite). None se falhou ou se chegou ao limite do mês."""
        uso, sites = self.lig.uso_descoberta, self.sites
        chave = chave_da_pesquisa(texto, sites, PAIS)
        guardada = uso.guardada(chave)
        if guardada is not None:
            out.processo.append(f"Pesquisa em {lingua} «{texto}»: igual a uma de há menos de 7 dias, não se pagou outra "
                                f"vez ({_links(len(guardada))}).")
            return guardada
        usadas, limite = uso.usadas(), self.opcoes.limite_mensal
        if usadas >= limite:
            out.avisos.append(f"Exa: chegou ao limite do mês ({usadas} de {limite}, neste computador). A pesquisa "
                              "continuou sem a Exa.")
            out.processo.append(f"Pesquisa em {lingua}: não feita, limite do mês atingido.")
            return None
        self.progress(f"Pesquisa na Web (Exa): {texto}")
        espera = max(0.1, min(LIMITE_EXA_S, restante()))
        futuro = ex.submit(self.lig.descoberta.descobrir, texto, sites, PAIS, LIMITE_EXA_S)
        try:
            links = futuro.result(timeout=espera)
        except ErroDescoberta as e:
            return self._falhou(out, lingua, str(e), e.contou)
        except TimeoutError:
            return self._falhou(out, lingua, f"não respondeu em {_s(espera)}", True)
        except Exception as e:  # um erro inesperado não estraga a resposta das lojas
            return self._falhou(out, lingua, f"erro inesperado ({type(e).__name__})", False)
        uso.contar()
        out.pesquisas += 1
        uso.guardar(chave, links)
        out.processo.append(f"Pesquisa em {lingua} «{texto}» em {', '.join(sites)}: {_links(len(links))}.")
        return links

    def _falhou(self, out: ResultadoWeb, lingua: str, motivo: str, contou: bool) -> None:
        if contou:  # o pedido chegou à Exa: pode ter sido cobrado
            self.lig.uso_descoberta.contar()
            out.pesquisas += 1
        out.avisos.append(f"Exa: {motivo}. A pesquisa continuou sem a Exa.")
        out.processo.append(f"Pesquisa em {lingua}: falhou ({motivo}).")
        return None

    def _ler(self, url: str, ex: ThreadPoolExecutor, espera: float) -> PaginaFabricante:
        self.progress(f"A ler {url}")
        futuro = ex.submit(self.lig.descoberta.ler_pagina, self.leitor(), url)
        try:
            return futuro.result(timeout=max(0.1, espera))
        except TimeoutError:
            return PaginaFabricante(url, host_of(url), erro=f"o site não respondeu em {_s(espera)}")
        except Exception as e:
            return PaginaFabricante(url, host_of(url), erro=f"não foi possível abrir a página ({type(e).__name__})")

    # ------------------------------------------------------------------ as variantes de uma série
    def _variantes(self, out: ResultadoWeb, pedido: str, quantidade, en: str | None, serie: PaginaFabricante,
                   site: str, ja: set[str], rejeitadas: set[str], refs: set[str], nao_lidas: list,
                   ex: ThreadPoolExecutor, restante: Callable[[], float]) -> tuple[list[dict], bool]:
        """Uma página de série que lista as variantes: abre as páginas de artigo das que têm mais pistas do pedido no
        código (até MAX_VARIANTES; nunca um código montado). As pistas só escolhem o que abrir: confirma a página do
        artigo. Empatadas demais: nenhuma se abre, ficam opções com o código. (candidatos, parar)"""
        abrir, empatadas, pistas = escolher_variantes(serie.variantes, pedido)
        nome_serie = serie.serie or serie.nome
        if not abrir and not empatadas:
            out.processo.append(f"{serie.url}: {len(serie.variantes)} variantes na página; nenhuma tem no código o que o "
                                "pedido diz, nenhuma se abriu.")
            return [], False
        if empatadas:
            out.processo.append(f"{serie.url}: {len(empatadas)} variantes servem igualmente pelo código ("
                                + ", ".join(c for c, _ in empatadas[:6]) + (", ..." if len(empatadas) > 6 else "")
                                + f"); nenhuma se abriu (no máximo {MAX_VARIANTES}).")
            for cod, url in empatadas[:6]:
                self._opcao_variante(out, pedido, quantidade, serie, site, cod, url, "", ja, rejeitadas, refs)
            return [], False
        cands: list[dict] = []
        for cod, url in abrir:
            if restante() < 0.5:
                out.avisos.append(f"Exa: passaram {LIMITE_TOTAL_S:g} s; as variantes da série {nome_serie} ficaram por "
                                  "abrir.")
                self._opcao_variante(out, pedido, quantidade, serie, site, cod, url, "sem tempo", ja, rejeitadas, refs)
                continue
            n = norm_ref(cod)
            if n in rejeitadas or n in ja or n in refs:
                out.processo.append(f"{url}: variante {cod}, já está nos resultados ou foi rejeitada.")
                continue
            bate = ", ".join(sorted(p for p in pistas if p in {x.upper() for x in cod.split("-")}))
            out.processo.append(f"{url}: variante {cod} da série {nome_serie}, escolhida pelo código ({bate}); abre-se a "
                                "página do artigo.")
            pag = self._ler(url, ex, min(TEMPO_PAGINA_S, restante()))
            if pag.erro or norm_ref(pag.referencia or "") != n:
                motivo = pag.erro or "a página não mostra este código"
                if pag.erro:
                    nao_lidas.append((site, pag.erro))
                self._opcao_variante(out, pedido, quantidade, serie, site, cod, url, motivo, ja, rejeitadas, refs)
                continue
            cand = self._uma_pagina(out, pedido, quantidade, en, LinkWeb(url, cod), pag, site, ja, rejeitadas, refs,
                                    nao_lidas)
            if cand is None:
                continue
            cands.append(cand)
            sozinha = rank_candidates([dict(cand)], pedido, 0, None, PREFIXO)
            if sozinha and sozinha[0]["confianca"] in BONS:
                out.processo.append(f"Parou aqui: a variante {cod} deu uma referência {sozinha[0]['confianca']}.")
                return cands, True
        return cands, False

    @staticmethod
    def _opcao_variante(out: ResultadoWeb, pedido: str, quantidade, serie: PaginaFabricante, site: str, cod: str,
                        url: str, motivo: str, ja: set[str], rejeitadas: set[str], refs: set[str]) -> None:
        """Uma variante cujo artigo não se leu: opção com o código escrito na página da série, não verificada."""
        n = norm_ref(cod)
        if n in rejeitadas or n in ja or n in refs:
            return
        refs.add(n)
        out.opcoes.append({
            "pedido": pedido, "quantidade": quantidade, "referencia": cod, "marca": serie.marca,
            "fornecedor": f"Exa · {site}", "descricao": f"{serie.nome} {cod}"[:160], "preco": None, "data": None,
            "datasheet": None, "link": url, "confianca": OPCAO, "origem": "exa", "verificado": False, "motor": None,
            "duvida": f"{VARIANTE_NAO_LIDA}" + (f" ({motivo})" if motivo else "") + " Abra o link e confirme as "
                      "medidas antes de a guardar.",
            "porque": f"Opção: o código {cod} está escrito na página da série {serie.serie or serie.nome} de {site}; a "
                      "página do artigo não foi lida, por isso nenhuma medida foi confirmada."})

    # ------------------------------------------------------------------ uma página
    def _uma_pagina(self, out: ResultadoWeb, pedido: str, quantidade, en: str | None, link: LinkWeb,
                    pag: PaginaFabricante, site: str, ja: set[str], rejeitadas: set[str], refs: set[str],
                    nao_lidas: list) -> dict | None:
        """O candidato desta página (com a referência escrita nela), ou None; as páginas sem referência vão para as
        opções, só com o link."""
        def opcao(descricao: str | None, duvida: str, porque: str) -> None:
            out.opcoes.append({
                "pedido": pedido, "quantidade": quantidade, "referencia": "", "marca": pag.marca,
                "fornecedor": f"Exa · {site}", "descricao": (descricao or "")[:160] or None, "preco": None, "data": None,
                "datasheet": pag.datasheet, "link": link.url, "confianca": OPCAO, "origem": "exa", "verificado": True,
                "motor": None, "duvida": duvida, "porque": f"Opção: {porque}"})

        nome = pag.nome or link.titulo
        if norm_ref(link.url) in rejeitadas:  # rejeitada pelo link (não tinha referência)
            out.processo.append(f"{link.url}: rejeitada neste projeto.")
            return None
        # o título já diz outro modelo ("RPI4 Case" para "raspberry pi 5"): nem como opção
        if versao := outra_versao(pedido, f"{link.titulo} {pag.nome}"):
            out.processo.append(f"{link.url}: outro modelo pelo título ({versao}); não se mostra.")
            out.escondidas += 1
            return None
        if pag.erro:
            nao_lidas.append((site, pag.erro))
            out.processo.append(f"{link.url}: não se leu, {pag.erro}.")
            cod = codigo_no_titulo(link.titulo) or codigo_no_titulo(pag.nome or "")
            n = norm_ref(cod or "")
            if cod and n in rejeitadas:
                out.processo.append(f"{link.url}: {cod} no título, rejeitada neste projeto.")
                return None
            if cod and (n in ja or n in refs):
                out.processo.append(f"{link.url}: {cod} no título, já está nos resultados.")
                return None
            if cod:  # o código fica à vista, mas não confirmado: guarda-se só depois de o confirmar (ver ui)
                refs.add(n)
                out.processo.append(f"{link.url}: {cod} no título da página (página não verificada).")
                opcao(nome, f"{CODIGO_NO_TITULO} ({pag.erro}). Abra o link e confirme o código antes de o guardar.",
                      f"o código {cod} está no título da página de {site}, encontrada pela Exa, que não se conseguiu "
                      "ler: não foi confirmado no texto da página.")
                out.opcoes[-1].update(referencia=cod, verificado=False)
                return None
            opcao(nome, f"Não se leu a página: {pag.erro}. Não há referência confirmada; abra o link.",
                  f"página de {site} encontrada pela Exa, que não se conseguiu ler.")
            return None
        if pag.tipo == LISTA:
            out.processo.append(f"{link.url}: página que compara ou lista vários produtos; não se lê como um produto.")
            opcao(nome, "Página com vários produtos (comparação ou lista): não é a de nenhum deles. Abra o link.",
                  f"página de {site} com vários produtos, encontrada pela Exa.")
            return None
        if pag.tipo == PDF:
            out.processo.append(f"{link.url}: documento PDF, não se abre na pesquisa.")
            opcao(nome, "Documento em PDF (catálogo ou ficha técnica): não se abre na pesquisa. Abra o link.",
                  f"documento de {site} encontrado pela Exa.")
            return None
        if pag.tipo == SERIE:
            out.processo.append(f"{link.url}: página da série {pag.serie or pag.nome}.")
            opcao(nome, SERIE_ESCOLHA, f"página de uma série de {pag.marca or site}"
                  + (f" ({pag.serie})" if pag.serie else "") + ", encontrada pela Exa. A referência depende do "
                  "modelo: escolha-o na página.")
            return None
        if pag.tipo == CATEGORIA:
            out.processo.append(f"{link.url}: página de uma categoria.")
            opcao(nome, "Página de uma categoria do site; escolha o produto.",
                  f"página de uma categoria de {site}, encontrada pela Exa.")
            return None
        if not pag.referencia:
            out.processo.append(f"{link.url}: a página não mostra uma referência.")
            opcao(nome, "A página não mostra uma referência confirmada no texto. Abra o link.",
                  f"página de {site} encontrada pela Exa, sem referência legível.")
            return None
        nref = norm_ref(pag.referencia)
        if nref in rejeitadas:
            out.processo.append(f"{link.url}: {pag.referencia}, rejeitada neste projeto.")
            return None
        if nref in ja or nref in refs:
            out.processo.append(f"{link.url}: {pag.referencia}, já está nos resultados.")
            return None
        refs.add(nref)
        out.processo.append(f"{link.url}: referência {pag.referencia} escrita na página.")
        alvo = f"{pag.nome} {pag.marca or ''} {pag.referencia} {pag.texto[:TEXTO_PARA_SEMELHANCA]}"
        score = max(relevance(alvo, pedido, pedido), relevance(alvo, en, en) if en else 0.0)
        return candidate(pedido, quantidade, as_written(pag.referencia, pag.nome), pag.marca, f"Exa · {site}",
                         pag.nome, link.url, pag.datasheet, None, score, origem="exa",
                         nota=f"referência escrita na página de {site}, encontrada pela Exa", texto=pag.texto)
