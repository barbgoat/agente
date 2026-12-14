"""Atualização do índice local de cada site: a lista completa e, aos poucos, as listagens das categorias.

Como se lê cada site está em fontes/; como se guarda, em dados/catalogo_db.py. Aqui só se decide quando.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..dominio.niveis import PAGINAS_EM_PARALELO
from ..dominio.portas import Catalogo, Fonte

Progress = Callable[[str], None]
ORCAMENTO_LISTAGENS_S = 8.0  # tempo máximo, por pesquisa, a completar o índice com as listagens do site
ORCAMENTO_FUNDO_S = 20.0  # idem, em segundo plano, depois de mostrar os resultados

_CATALOGOS: dict[str, Catalogo] = {}  # um índice aberto por domínio, partilhado
_CAT_LOCK = threading.Lock()


class AtualizadorCatalogos:
    def __init__(self, abrir_catalogo: Callable[[str], Catalogo]):
        self._abrir = abrir_catalogo

    def abrir(self, fonte: Fonte, progress: Progress, avisos: list[str]) -> Catalogo | None:
        """Índice local do site (se o módulo do site o suportar). Constrói/atualiza quando preciso."""
        if not fonte.tem_catalogo:
            return None
        with _CAT_LOCK:
            cat = _CATALOGOS.get(fonte.dominio)
            if cat is None:
                cat = _CATALOGOS[fonte.dominio] = self._abrir(fonte.dominio)
            if cat.precisa_atualizar():
                progress(f"A preparar o catálogo de {fonte.dominio} (na 1.ª vez e uma vez por semana)…")
                try:
                    cat.atualizar(fonte, progress=progress)
                except Exception as e:
                    if not cat.total():
                        avisos.append(f"{fonte.dominio}: não consegui ler o catálogo ({type(e).__name__})"
                                      + ("; usei a pesquisa do site." if fonte.tem_pesquisa else "."))
                        return None
                    avisos.append(f"{fonte.dominio}: não consegui atualizar o catálogo; usei o anterior.")
        return cat

    def completar_agora(self, fonte: Fonte, cat: Catalogo, cats: dict[str, str], progress: Progress) -> bool:
        """Antes de responder. Devolve se o índice mudou."""
        return self._completar(fonte, cat, cats, time.monotonic() + ORCAMENTO_LISTAGENS_S, progress, threading.Event())

    def completar_depois(self, pendentes: list[tuple], parar: threading.Event) -> None:
        """Em segundo plano, depois de responder: pendentes = [(fonte, catálogo, categorias)], que vai esvaziando."""
        fim = time.monotonic() + ORCAMENTO_FUNDO_S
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
