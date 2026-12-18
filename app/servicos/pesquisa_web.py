"""Pesquisa aberta na Web (Exa), antes do motor de busca: descobre páginas de fabricantes e lê nelas a referência.

- No máximo exa_pesquisas por pedido, contando as em inglês (7.2): a) se o pedido diz a marca e ela tem site na lista,
  só esse site; b) os sites dos fabricantes; c) as lojas obrigatórias. Isto é a fase 1 (MRO); a 2 (sem MRO),
  d) os sites extra, é uma pesquisa a mais, só se a 1 não deu nada que sirva, ou com o botão (6.8). Uma pesquisa só poupa a seguinte se tiver dado
  uma linha comparada: Igual, Falta confirmar com o código ou Muito parecido (7.10).
- A Exa só dá os links: as páginas lê-as a app, com o leitor de sempre (só os sites da lista, com o robots.txt), no
  máximo exa_paginas por pesquisa e exa_tempo_s por pedido. Pára na primeira página que dê uma referência Igual.
- A referência tem de estar escrita na página. Uma página de série ou uma página que não se leu ficam no máximo
  Falta confirmar ("opcao": True), só com o link (a referência fica vazia: não se pode guardar), e só se o título não
  disser outro material (7.6). Um PDF (catálogo, folheto, ficha) não é um produto: não aparece nem gasta uma página.
- Pesquisas iguais não se pagam outra vez durante 7 dias; contam-se as do mês e, no limite, não se chama.
- Sem chave, sem créditos, sem rede ou mais de exa_espera_s: um aviso, e a pesquisa continua sem a Exa.
Quando se chama (e o pedido vago) decide-se em pesquisa.py, com as regras de dominio/descoberta_web.py e essenciais.py.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from ..dominio import parametros

from ..dominio.descoberta_web import (CATEGORIA, algo_serve, alternar_sites, CODIGO_NO_TITULO, DOCUMENTO_PDF, LISTA, PDF, SERIE, SERIE_ESCOLHA,
                                      VARIANTE_NAO_LIDA, FASE_MRO, FASE_SEM_MRO, PassoDaExa, chave_da_pesquisa, nome_da_fase, escolher_variantes,
                                      codigo_no_titulo, contador_texto, do_site_da_marca, e_pdf, em_ingles, linha_comparada,
                                      medidas_por_confirmar, opcao_que_nao_se_mostra, ordenar_links, passos_da_exa,
                                      perto_do_codigo, resumo_das_medidas, sem_lingua)
from ..dominio.caracteristicas import outra_versao
from ..dominio.dominios_web import host_of, matching_domain, url_allowed
from ..dominio.modelos import FALTA_CONFIRMAR, IGUAL, MRO, SEM_MRO, LinkWeb, PaginaFabricante, Site
from ..dominio.portas import Definicoes, ErroDescoberta, Ligacoes
from ..dominio.caracteristicas import diz_a_versao, forte_primeiro, produto_do_para, serve_para_o_modelo, tem_o_tipo
from ..dominio.regras import candidate, rank_candidates
from ..dominio.texto import as_written, codigo_no_pedido, norm_ref, relevance

PAIS = "PT"
TEMPO_PAGINA_S = 8.0        # espera máxima por uma página
TEXTO_PARA_SEMELHANCA = 1500  # o começo da página, onde está o produto, conta para a semelhança com o pedido
PREFIXO = "Pesquisa na Web (Exa)"
BONS = (IGUAL,)  # pára no primeiro Igual (6.1)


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
    fase: int = FASE_MRO                                 # a última fase que se fez (6.8)
    faltam_extras: bool = False                          # a fase 2 (sem MRO) não se fez, porque a 1 chegou: fica o botão
    escondidas: int = 0                                  # páginas de outro modelo ou tipo (não se mostram)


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
        """Todos os que se podem ler: os predefinidos (fase 1, MRO) e os extra (fase 2, sem MRO)."""
        return [*self.opcoes.sites, *self.extras] if self.opcoes is not None else []

    @property
    def extras(self) -> list[str]:
        return [s for s in getattr(self.opcoes, "extras", None) or [] if s not in self.opcoes.sites]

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
                 rejeitadas: set[str] | frozenset = frozenset(), max_alt: int = 3,
                 fase: int | None = None) -> ResultadoWeb:
        """ja: referências (normalizadas) que já estão nos resultados das lojas. rejeitadas: as deste projeto.
        fase: só essa (os botões "Procurar em MRO" e "Procurar sem MRO"); sem ela, a 1 e, se não chegar, a 2."""
        out = ResultadoWeb()
        inicio = time.monotonic()
        ex = ThreadPoolExecutor(4)
        try:
            self._procurar(out, pedido, quantidade, set(ja), set(rejeitadas), max_alt,
                           lambda: parametros.v().exa_tempo_s - (time.monotonic() - inicio), ex, fase)
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
            out.contador = self.contador()
        return out

    def _procurar(self, out: ResultadoWeb, pedido: str, quantidade, ja: set[str], rejeitadas: set[str], max_alt: int,
                  restante: Callable[[], float], ex: ThreadPoolExecutor, fase: int | None = None) -> None:
        if not self.sites:
            out.avisos.append("Exa: não há sites na lista (config.json, secção \"exa\"). A pesquisa continuou sem a Exa.")
            return
        forte = forte_primeiro(pedido)  # 2.15: "caixa para Raspberry Pi 5" pesquisa-se "Raspberry Pi 5 caixa"
        en = em_ingles(forte)
        cands: list[dict] = []
        nao_lidas: list[tuple[str, str]] = []
        vistos: set[str] = set()
        refs: set[str] = set()
        feitas = 0
        anterior: list[dict] = []  # os candidatos da pesquisa anterior
        passos = [p for p in passos_da_exa(forte, self.opcoes.sites, en, self.extras) if fase in (None, p.fase)]
        ha_extras = any(p.fase == FASE_SEM_MRO for p in passos)
        for i, passo in enumerate(passos):
            if i:  # 7.10: só se poupa a seguinte se a anterior deu uma linha comparada
                boa = self._comparada(anterior, pedido, rejeitadas)
                if boa is not None:
                    out.processo.append(f"Pesquisa {passo.nome}: não feita, porque a anterior já deu uma linha comparada "
                                        f"({boa['referencia']}, {boa['confianca']}).")
                    out.faltam_extras = ha_extras
                    break
                if passo.passo == "d" and (boa := algo_serve(out.opcoes, pedido)):
                    out.processo.append(f"Pesquisa {passo.nome}: não feita, porque os predefinidos já deram um produto "
                                        f"que serve pelo título ({boa['referencia']}, {boa['fornecedor']}).")
                    out.faltam_extras = True
                    break
                out.processo.append("A pesquisa anterior não deu nenhuma linha comparada (Igual, Falta confirmar com o "
                                    f"código ou Muito parecido): segue-se a pesquisa {passo.nome}.")
            if restante() < 1:
                out.avisos.append(f"Exa: passaram {parametros.v().exa_tempo_s:g} s; a pesquisa {passo.nome} não se fez.")
                break
            if passo.fase != out.fase or not i:
                out.processo.append(nome_da_fase(passo.fase) + ".")
            out.fase = passo.fase
            links = self._descobrir(passo, out, ex, restante)
            if links is None:
                break  # falhou ou chegou ao limite: a seguinte falhava da mesma forma
            feitas += 1
            anterior, parar = self._paginas(out, pedido, quantidade, en, passo, links, ja, rejeitadas, refs, vistos,
                                            nao_lidas, ex, restante)
            cands += anterior
            if parar:
                break
        tiradas: list[str] = []  # 7.6: dizem o tipo e nada do que o pedido pede, nem na página
        out.linhas = rank_candidates(cands, pedido, max_alt, rejeitadas, PREFIXO, motivos=tiradas) if cands else []
        out.processo += [f"{t}; não se mostra." for t in tiradas]
        out.escondidas += len(tiradas)
        if fase == FASE_MRO and self.extras and not any(r["confianca"] == IGUAL for r in out.linhas):
            out.faltam_extras = True
        # 5.7: primeiro as que dizem a versão pedida ("Pi 5"); depois, uma de cada site à vez
        out.opcoes = [r for diz in (True, False) for r in alternar_sites(
            [x for x in out.opcoes if diz_a_versao(pedido, x.get("descricao") or "") is diz])]
        for r in (*out.linhas, *out.opcoes):  # 6.8: a secção da tabela
            r["seccao"] = SEM_MRO if (r.get("fornecedor") or "").removeprefix("Exa · ") in self.extras else MRO
        if nao_lidas:
            out.avisos.append(aviso_nao_lidas(nao_lidas))
        if out.escondidas:
            out.avisos.append(f"Exa: {out.escondidas} página(s) de outro modelo ou de outro tipo de material não "
                              "se mostram; estão no Porquê?.")
        if feitas and not out.linhas and not out.opcoes:
            out.avisos.append("Exa: não encontrou nos sites da lista páginas que sirvam para este pedido.")

    def _paginas(self, out: ResultadoWeb, pedido: str, quantidade, en: str | None, passo: PassoDaExa,
                 links: list[LinkWeb], ja: set[str], rejeitadas: set[str], refs: set[str], vistos: set[str],
                 nao_lidas: list, ex: ThreadPoolExecutor, restante: Callable[[], float]) -> tuple[list[dict], bool]:
        """As páginas dos links de uma pesquisa, até exa_paginas (o mesmo artigo noutra língua só uma vez). (candidatos,
        parar): pára na primeira que dê Igual, ou sem tempo."""
        cands: list[dict] = []
        n = 0
        for link in ordenar_links([x for x in links if url_allowed(x.url, list(passo.sites))], pedido, self.extras):
            if n >= parametros.v().exa_paginas:
                break
            chave = sem_lingua(link.url)
            if chave in vistos:
                continue
            vistos.add(chave)
            if e_pdf(link.url):  # 7.6: um catálogo, um folheto ou uma ficha não é um produto; não gasta uma página
                out.processo.append(f"{link.url}: {DOCUMENTO_PDF}; não se mostra.")
                continue
            if versao := outra_versao(pedido, link.titulo):  # 7.7: nem se abre, e não gasta uma das exa_paginas
                out.processo.append(f"{link.url}: outro modelo pelo título ({versao}); não se mostra.")
                out.escondidas += 1
                continue
            n += 1
            if restante() < 0.5:
                out.avisos.append(f"Exa: passaram {parametros.v().exa_tempo_s:g} s; as outras páginas ficaram por abrir.")
                return cands, True
            pag = self._ler(link.url, ex, min(TEMPO_PAGINA_S, restante()))
            site = matching_domain(link.url, self.sites) or pag.dominio
            cand = self._uma_pagina(out, pedido, quantidade, en, link, pag, site, ja, rejeitadas, refs, nao_lidas)
            if pag.tipo == SERIE and not pag.erro and pag.variantes:
                das_variantes, parar = self._variantes(out, pedido, quantidade, en, pag, site, ja, rejeitadas, refs,
                                                       nao_lidas, ex, restante)
                cands += das_variantes
                if parar:
                    return cands, True
            if cand is None:
                continue
            cands.append(cand)
            sozinha = rank_candidates([dict(cand)], pedido, 0, None, PREFIXO)
            if sozinha and sozinha[0]["confianca"] in BONS:
                out.processo.append(f"Parou aqui: esta página deu uma referência {sozinha[0]['confianca']}; "
                                    "não se abriram mais.")
                return cands, True
        return cands, False

    @staticmethod
    def _comparada(cands: list[dict], pedido: str, rejeitadas: set[str]) -> dict | None:
        """A primeira linha comparada destes candidatos (7.10), ou None."""
        if not cands:
            return None
        linhas = rank_candidates([dict(c) for c in cands], pedido, 0, rejeitadas, PREFIXO)
        return next((r for r in linhas if linha_comparada(r)), None)

    def _descobrir(self, passo: PassoDaExa, out: ResultadoWeb, ex: ThreadPoolExecutor,
                   restante: Callable[[], float]) -> list[LinkWeb] | None:
        """Os links desta pesquisa: os guardados, se for igual a uma de há menos de exa_cache_dias dias, ou os da Exa
        (conta para o limite). None se falhou ou se chegou ao limite do mês."""
        uso, sites, texto = self.lig.uso_descoberta, list(passo.sites), passo.texto
        chave = chave_da_pesquisa(texto, sites, PAIS)
        guardada = uso.guardada(chave)
        if guardada is not None:
            out.processo.append(f"Pesquisa {passo.nome} «{texto}» em {', '.join(sites)}: igual a uma de há menos de "
                                f"{parametros.v().exa_cache_dias:g} dias, não se pagou outra vez "
                                f"({_links(len(guardada))}).")
            return guardada
        usadas, limite = uso.usadas(), self.opcoes.limite_mensal
        if usadas >= limite:
            out.avisos.append(f"Exa: chegou ao limite do mês ({usadas} de {limite}, neste computador). A pesquisa "
                              "continuou sem a Exa.")
            out.processo.append(f"Pesquisa {passo.nome}: não feita, limite do mês atingido.")
            return None
        self.progress(f"{nome_da_fase(passo.fase)}: {texto}")
        espera = max(0.1, min(parametros.v().exa_espera_s, restante()))
        futuro = ex.submit(self.lig.descoberta.descobrir, texto, sites, PAIS, parametros.v().exa_espera_s)
        try:
            links = futuro.result(timeout=espera)
        except ErroDescoberta as e:
            return self._falhou(out, passo, str(e), e.contou)
        except TimeoutError:
            return self._falhou(out, passo, f"não respondeu em {_s(espera)}", True)
        except Exception as e:  # um erro inesperado não estraga a resposta das lojas
            return self._falhou(out, passo, f"erro inesperado ({type(e).__name__})", False)
        uso.contar()
        out.pesquisas += 1
        uso.guardar(chave, links)
        out.processo.append(f"Pesquisa {passo.nome} «{texto}» em {', '.join(sites)}: {_links(len(links))}.")
        return links

    def _falhou(self, out: ResultadoWeb, passo: PassoDaExa, motivo: str, contou: bool) -> None:
        if contou:  # o pedido chegou à Exa: pode ter sido cobrado
            self.lig.uso_descoberta.contar()
            out.pesquisas += 1
        out.avisos.append(f"Exa: {motivo}. A pesquisa continuou sem a Exa.")
        out.processo.append(f"Pesquisa {passo.nome}: falhou ({motivo}).")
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
        código (até exa_variantes; nunca um código montado). As pistas só escolhem o que abrir: confirma a página do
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
                                + f"); nenhuma se abriu (no máximo {parametros.v().exa_variantes}).")
            for cod, url in empatadas[:6]:
                self._opcao_variante(out, pedido, quantidade, serie, site, cod, url, "", ja, rejeitadas, refs)
            return [], False
        cands: list[dict] = []
        for cod, url in abrir:
            if restante() < 0.5:
                out.avisos.append(f"Exa: passaram {parametros.v().exa_tempo_s:g} s; as variantes da série {nome_serie} ficaram por "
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
            "medidas": medidas_por_confirmar(pedido, f"{serie.nome} {cod}")[0],
            "pedido": pedido, "quantidade": quantidade, "referencia": cod, "marca": serie.marca,
            "site_da_marca": do_site_da_marca(pedido, serie.marca),
            "fornecedor": f"Exa · {site}", "descricao": f"{serie.nome} {cod}"[:160], "preco": None, "data": None,
            "datasheet": None, "link": url, "confianca": FALTA_CONFIRMAR, "opcao": True, "origem": "exa", "verificado": False, "motor": None,
            "duvida": f"{VARIANTE_NAO_LIDA}" + (f" ({motivo})" if motivo else "") + " Abra o link e confirme as "
                      "medidas antes de a guardar.",
            "porque": f"Falta confirmar: o código {cod} está escrito na página da série {serie.serie or serie.nome} de {site}; a "
                      "página do artigo não foi lida, por isso nenhuma medida foi confirmada."})

    # ------------------------------------------------------------------ uma página
    def _uma_pagina(self, out: ResultadoWeb, pedido: str, quantidade, en: str | None, link: LinkWeb,
                    pag: PaginaFabricante, site: str, ja: set[str], rejeitadas: set[str], refs: set[str],
                    nao_lidas: list) -> dict | None:
        """O candidato desta página (com a referência escrita nela), ou None; as páginas sem referência vão para as
        opções, só com o link."""
        def opcao(descricao: str | None, duvida: str, porque: str) -> bool:
            medidas, contra = medidas_por_confirmar(pedido, descricao or "", perto_do_codigo(pag.texto, pag.codigo_loja))
            # 4.1: o título do produto diz outra medida ("100 W" para "30 W"); numa série, escolhe-se o modelo
            if contra and pag.tipo not in (SERIE, CATEGORIA, PDF, LISTA) and not codigo_no_pedido(pedido):
                out.processo.append(f"{link.url}: não serve pelo título ({'; '.join(contra)}); não se mostra.")
                out.escondidas += 1
                return False
            # 7.6: o título diz outro material, ou o tipo e nada do que o pedido pede ("CASQUILHO E14 P/ABAJUR")
            titulos = [link.titulo, descricao or ""]
            junto = " ".join(dict.fromkeys(t for t in titulos if t))
            no_titulo = medidas if junto == (descricao or "") else medidas_por_confirmar(
                pedido, junto, perto_do_codigo(pag.texto, pag.codigo_loja))[0]
            # as palavras do site são as do endereço da página: "SiePortal" de sieportal.siemens.com não é um material
            if motivo := opcao_que_nao_se_mostra(pedido, titulos, no_titulo, f"{site} {host_of(link.url)}", pag.marca,
                                                 pag.tipo == SERIE and bool(pag.marca)):
                out.processo.append(f"{link.url}: {motivo}; não se mostra.")
                out.escondidas += 1
                return False
            partes = [duvida, pag.codigo_loja and f"Código da loja: {pag.codigo_loja}, não é a referência do fabricante."]
            # o que confere fica à frente; num código por verificar, o aviso vem primeiro
            if not (pag.tipo == SERIE and pag.marca):  # na série de um fabricante, depende do modelo que se escolher
                partes.insert(1 if duvida.startswith(CODIGO_NO_TITULO) else 0, resumo_das_medidas(medidas))
            duvida = " ".join(x for x in partes if x)
            out.opcoes.append({
                "medidas": medidas, "codigo_loja": pag.codigo_loja,
                "sem_tipo": not tem_o_tipo(pedido, f"{descricao or ''} {perto_do_codigo(pag.texto, pag.codigo_loja)}"),
                "site_da_marca": do_site_da_marca(pedido, pag.marca),
                "pedido": pedido, "quantidade": quantidade, "referencia": "", "marca": pag.marca,
                "fornecedor": f"Exa · {site}", "descricao": (descricao or "")[:160] or None, "preco": None, "data": None,
                "datasheet": pag.datasheet, "link": link.url, "confianca": FALTA_CONFIRMAR, "opcao": True, "origem": "exa", "verificado": True,
                "motor": None, "duvida": duvida, "porque": f"Falta confirmar: {porque}"})
            return True

        nome = pag.nome or link.titulo
        if norm_ref(link.url) in rejeitadas:  # rejeitada pelo link (não tinha referência)
            out.processo.append(f"{link.url}: rejeitada neste projeto.")
            return None
        # o título já diz outro modelo ("RPI4 Case" para "raspberry pi 5"): nem como opção
        if versao := outra_versao(pedido, f"{link.titulo} {pag.nome}"):
            out.processo.append(f"{link.url}: outro modelo pelo título ({versao}); não se mostra.")
            out.escondidas += 1
            return None
        if not serve_para_o_modelo(pedido, f"{link.titulo} {pag.nome or ''}",
                                    "" if pag.erro else pag.texto):
            # 2.15: "Raspberry Pi 5 16GB" (a placa) para "Caixa Raspberry Pi5": o título não diz o modelo e o tipo
            out.processo.append(f"{link.url}: o título não diz {produto_do_para(pedido)} e o tipo de material; não se "
                                "mostra.")
            out.escondidas += 1
            return None
        if pag.erro:  # o aviso das que não se leram (nao_lidas) só conta as que ficam na tabela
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
                out.processo.append(f"{link.url}: {cod} no título da página (página não verificada).")
                if opcao(nome, f"{CODIGO_NO_TITULO} ({pag.erro}). Abra o link e confirme o código antes de o guardar.",
                         f"o código {cod} está no título da página de {site}, encontrada pela Exa, que não se conseguiu "
                         "ler: não foi confirmado no texto da página."):
                    out.opcoes[-1].update(referencia=cod, verificado=False)
                    refs.add(n)  # só a que se mostra: uma escondida não impede a mesma referência noutra página
                    nao_lidas.append((site, pag.erro))
                return None
            if opcao(nome, f"Não se leu a página: {pag.erro}. Não há referência confirmada; abra o link.",
                     f"página de {site} encontrada pela Exa, que não se conseguiu ler."):
                nao_lidas.append((site, pag.erro))
            return None
        if pag.tipo == LISTA:
            out.processo.append(f"{link.url}: página que compara ou lista vários produtos; não se lê como um produto.")
            opcao(nome, "Página com vários produtos (comparação ou lista): não é a de nenhum deles. Abra o link.",
                  f"página de {site} com vários produtos, encontrada pela Exa.")
            return None
        if pag.tipo == PDF:  # 7.6: o endereço não o dizia, mas o site respondeu com um PDF
            out.processo.append(f"{link.url}: {DOCUMENTO_PDF}; não se mostra.")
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


def aviso_nao_lidas(nao_lidas: list[tuple[str, str]]) -> str:
    """As páginas que não se leram, uma linha por site e motivo (o mesmo site com outra maiúscula conta como um), as 3
    primeiras por extenso e as outras só contadas."""
    juntas: dict[tuple[str, str], int] = {}
    for site, motivo in nao_lidas:
        chave = (site.lower(), motivo.rstrip(". "))
        juntas[chave] = juntas.get(chave, 0) + 1
    partes = [f"{s}{f' ({n} páginas)' if n > 1 else ''}: {m}" for (s, m), n in list(juntas.items())[:3]]
    resto = len(juntas) - 3
    quais = "; ".join(partes) + (f"; e mais {resto} site(s)" if resto > 0 else "")
    return f"Exa: {len(nao_lidas)} página(s) não se leram ({quais}). Ficam na tabela só com o link."
