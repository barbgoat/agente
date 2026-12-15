"""Atualização do índice local de cada site: a lista completa e as listagens das categorias.

Como um motor de busca: enquanto o programa está aberto, um varrimento em segundo plano (manter_em_dia) refaz a lista
de cada site uma vez por semana e vai lendo as listagens de todas as categorias (nome completo, marca e referência do
fabricante de cada produto), devagar e parando sempre que há uma pesquisa. As pesquisas usam o índice que houver e só
esperam por ele na primeira vez (vazio) ou se ninguém o atualizou há muito tempo.

Como se lê cada site está em fontes/; como se guarda, em dados/catalogo_db.py. Aqui só se decide quando.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Callable, Iterator

from ..dominio.niveis import PAGINAS_EM_PARALELO
from ..dominio.portas import Catalogo, Fonte

log = logging.getLogger("articlab.catalogo")
Progress = Callable[[str], None]
ORCAMENTO_LISTAGENS_S = 8.0  # tempo máximo, por pesquisa, a completar o índice com as listagens do site
ORCAMENTO_FUNDO_S = 20.0  # idem, em segundo plano, depois de mostrar os resultados
ESPERA_NA_PESQUISA_DIAS = 28  # mais velho do que isto, a pesquisa espera que se refaça (ninguém o atualizou)
RENOVAR_LISTAGENS_DIAS = 30  # no varrimento de fundo, cada categoria volta a ler-se uma vez por mês
PAUSA_FUNDO_S = 1.0  # entre páginas do varrimento de fundo: a loja quase não dá por ele
TENTAR_DE_NOVO_S = 3600.0  # uma categoria que falhou (ou tudo em dia): volta a ver-se daqui a uma hora

_CATALOGOS: dict[str, Catalogo] = {}  # um índice aberto por domínio, partilhado
_CAT_LOCK = threading.Lock()
_A_REFAZER: dict[str, threading.Lock] = {}  # um só a refazer a lista de cada site de cada vez


def _refazer_lock(dominio: str) -> threading.Lock:
    with _CAT_LOCK:
        return _A_REFAZER.setdefault(dominio, threading.Lock())


class AtualizadorCatalogos:
    def __init__(self, abrir_catalogo: Callable[[str], Catalogo]):
        self._abrir = abrir_catalogo
        self._pesquisas = 0
        self._livre = threading.Event()  # ligado quando não há nenhuma pesquisa a decorrer
        self._livre.set()
        self._conta = threading.Lock()
        self._falhou: dict[tuple[str, str], float] = {}  # (domínio, categoria) -> quando falhou

    def _catalogo(self, fonte: Fonte) -> Catalogo:
        with _CAT_LOCK:
            cat = _CATALOGOS.get(fonte.dominio)
            if cat is None:
                cat = _CATALOGOS[fonte.dominio] = self._abrir(fonte.dominio)
            return cat

    @staticmethod
    def _espera_na_pesquisa(cat: Catalogo) -> bool:
        """A pesquisa só espera que o índice se refaça se estiver vazio, for de outra versão, ou ninguém o atualizar há
        semanas. Com uns dias, usa-o assim e o varrimento de fundo refá-lo."""
        return cat.precisa_atualizar() and (not cat.total() or cat.atualizado_em() is None
                                            or cat.precisa_atualizar(ESPERA_NA_PESQUISA_DIAS))

    def abrir(self, fonte: Fonte, progress: Progress, avisos: list[str]) -> Catalogo | None:
        """Índice local do site (se o módulo do site o suportar). Constrói-o, se ainda não houver."""
        if not fonte.tem_catalogo:
            return None
        cat = self._catalogo(fonte)
        if self._espera_na_pesquisa(cat):
            with _refazer_lock(fonte.dominio):  # se o varrimento de fundo já o está a refazer, espera por ele
                if self._espera_na_pesquisa(cat):
                    progress(f"A preparar o catálogo de {fonte.dominio} (só na 1.ª vez)…")
                    try:
                        cat.atualizar(fonte, progress=progress)
                    except Exception as e:
                        if not cat.total():
                            avisos.append(f"{fonte.dominio}: não consegui ler o catálogo ({type(e).__name__})"
                                          + ("; usei a pesquisa do site." if fonte.tem_pesquisa else "."))
                            return None
                        avisos.append(f"{fonte.dominio}: não consegui atualizar o catálogo; usei o anterior.")
        return cat

    def estado(self, fonte: Fonte) -> dict | None:
        """Estado do índice do site (ver Catalogo.estado), ou None se o site não tiver índice."""
        return self._catalogo(fonte).estado() if fonte.tem_catalogo else None

    # ------------------------------------------------------------------ varrimento de fundo
    @contextmanager
    def em_pesquisa(self) -> Iterator[None]:
        """Enquanto durar, o varrimento de fundo não pede nada às lojas: a pesquisa tem a vez."""
        with self._conta:
            self._pesquisas += 1
            self._livre.clear()
        try:
            yield
        finally:
            with self._conta:
                self._pesquisas -= 1
                if not self._pesquisas:
                    self._livre.set()

    def _a_vez(self, parar: threading.Event) -> bool:
        """Espera que não haja pesquisas. False se for para parar."""
        while not self._livre.wait(1.0):
            if parar.is_set():
                return False
        return not parar.is_set()

    def manter_em_dia(self, fontes: Callable[[], list[Fonte]], parar: threading.Event) -> None:
        """Em segundo plano, até `parar` ser ligado: refaz a lista de cada site quando tem mais de uma semana e lê as
        listagens de todas as categorias (as nunca lidas primeiro; depois, cada uma uma vez por mês). fontes: as dos
        sites definidos agora (as Definições podem mudar entretanto)."""
        while not parar.is_set():
            trabalhou = False
            for fonte in fontes():
                if not fonte.tem_catalogo or not self._a_vez(parar):
                    continue
                try:
                    trabalhou |= self._manter_site(fonte, parar)
                except Exception:  # um site com problemas não impede os outros
                    log.warning("varrimento de %s", fonte.dominio, exc_info=True)
            if not trabalhou:
                parar.wait(TENTAR_DE_NOVO_S)  # tudo em dia, ou tudo a falhar: volta a ver mais tarde

    def _manter_site(self, fonte: Fonte, parar: threading.Event) -> bool:
        cat = self._catalogo(fonte)
        trabalhou = False
        if cat.precisa_atualizar():
            trava = _refazer_lock(fonte.dominio)
            if trava.acquire(blocking=False):  # uma pesquisa já o está a refazer: fica feito
                try:
                    if cat.precisa_atualizar():
                        log.info("varrimento: a refazer a lista de %s", fonte.dominio)
                        cat.atualizar(fonte)
                        trabalhou = True
                except Exception:
                    log.warning("varrimento: lista de %s", fonte.dominio, exc_info=True)
                finally:
                    trava.release()
        if not fonte.tem_listagens:
            return trabalhou
        agora = time.time()
        for c in cat.categorias_por_ler(RENOVAR_LISTAGENS_DIAS):
            if agora - self._falhou.get((fonte.dominio, c), 0.0) < TENTAR_DE_NOVO_S:
                continue
            if not self._ler_categoria(fonte, cat, c, parar):
                break
            trabalhou = True
        return trabalhou

    def _ler_categoria(self, fonte: Fonte, cat: Catalogo, c: str, parar: threading.Event) -> bool:
        """Lê a listagem da categoria até ao fim, uma página de cada vez. False se for para parar."""
        while self._a_vez(parar):
            pag = cat.proxima_pagina(c, RENOVAR_LISTAGENS_DIAS)
            if pag is None:
                return True
            try:
                entradas, tem_mais = fonte.listar_categoria(c, pag)
            except Exception:  # fica para mais tarde, a partir desta página
                log.info("varrimento: %s %s página %s falhou", fonte.dominio, c, pag, exc_info=True)
                self._falhou[(fonte.dominio, c)] = time.time()
                return True
            cat.guardar_listagem(c, pag, entradas, tem_mais)
            if parar.wait(PAUSA_FUNDO_S):
                return False
            if not tem_mais:
                return True
        return False

    # ------------------------------------------------------------------ durante e depois de uma pesquisa
    def completar_agora(self, fonte: Fonte, cat: Catalogo, cats: dict[str, str], progress: Progress) -> bool:
        """Antes de responder. Devolve se o índice mudou."""
        return self._completar(fonte, cat, cats, time.monotonic() + ORCAMENTO_LISTAGENS_S, progress, threading.Event())

    def completar_depois(self, pendentes: list[tuple], parar: threading.Event) -> None:
        """Em segundo plano, depois de responder: pendentes = [(fonte, catálogo, categorias)], que vai esvaziando."""
        fim = time.monotonic() + ORCAMENTO_FUNDO_S
        with self.em_pesquisa():  # ainda é desta pesquisa: o varrimento de fundo espera
            while pendentes and not parar.is_set():
                fonte, cat, cats = pendentes.pop(0)
                try:
                    self._completar(fonte, cat, cats, fim, lambda m: None, parar)
                except Exception:  # o índice continua a servir tal como estava
                    pass

    @staticmethod
    def _completar(fonte, cat: Catalogo, cats: dict[str, str], fim: float, progress: Progress,
                   parar: threading.Event) -> bool:
        """Lê as listagens destas categorias (nome completo, marca e referência do fabricante) até à hora fim
        (time.monotonic). O que ficar por ler continua na próxima pesquisa."""
        mudou = False
        with ThreadPoolExecutor(PAGINAS_EM_PARALELO) as ex:
            for c, nome in cats.items():
                while time.monotonic() < fim and not parar.is_set():
                    pag = cat.proxima_pagina(c)
                    if pag is None:
                        break
                    progress(f"A completar o catálogo de {fonte.dominio} ({nome}, página {pag})…")
                    paginas = list(range(pag, pag + PAGINAS_EM_PARALELO))
                    futuros = [ex.submit(fonte.listar_categoria, c, n) for n in paginas]
                    acabou = False
                    for n, f in zip(paginas, futuros):
                        try:
                            entradas, tem_mais = f.result()
                        except Exception:  # o site falhou: fica para a próxima pesquisa
                            acabou = True
                            break
                        cat.guardar_listagem(c, n, entradas, tem_mais)
                        mudou = True
                        if not tem_mais:
                            acabou = True
                            break
                    if acabou and cat.proxima_pagina(c) is not None:
                        break  # falha: não insiste nesta categoria nesta pesquisa
        return mudou
