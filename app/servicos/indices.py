"""Os índices dos sites, mantidos em dia em segundo plano enquanto o programa está aberto (como um motor de busca).

A pesquisa tem sempre prioridade: o varrimento pára enquanto houver uma a decorrer (ver sync/catalogo.py).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from ..dominio.portas import Definicoes, Fonte, LeitorWeb, Ligacoes

log = logging.getLogger("articlab.indices")
ARRANQUE_S = 30.0  # o varrimento só começa depois de o programa abrir: não atrasa o arranque


class Indices:
    def __init__(self, definicoes: Callable[[], Definicoes], ligacoes: Ligacoes):
        self._cfg = definicoes
        self.lig = ligacoes
        self._parar = threading.Event()
        self._web: LeitorWeb | None = None
        self._chave: tuple | None = None
        self._lock = threading.Lock()

    def iniciar(self) -> None:
        threading.Thread(target=self._correr, name="indices", daemon=True).start()

    def parar(self) -> None:
        self._parar.set()
        with self._lock:
            if self._web is not None:
                self._web.close()
                self._web = None

    def _correr(self) -> None:
        if self._parar.wait(ARRANQUE_S):
            return
        try:
            self.lig.catalogos.manter_em_dia(self._fontes, self._parar)
        except Exception:
            log.error("varrimento dos índices parou", exc_info=True)

    def _fontes(self) -> list[Fonte]:
        """As fontes dos sites definidos agora, com um leitor próprio (refeito se os sites mudarem)."""
        cfg = self._cfg()
        chave = (tuple((s.domain, s.search_url) for s in cfg.sites), cfg.web.timeout_s, cfg.web.respeitar_robots)
        with self._lock:
            if self._parar.is_set():
                return []
            if self._web is None or chave != self._chave:
                if self._web is not None:
                    self._web.close()
                self._web, self._chave = self.lig.novo_leitor(cfg), chave
            web = self._web
        return [self.lig.fonte_para(s, web) for s in cfg.sites]

    def estado(self) -> list[str]:
        """Uma linha por site com índice, para mostrar (ex: na barra de estado)."""
        out = []
        for f in self._fontes():
            e = self.lig.catalogos.estado(f)
            if not e or not e["produtos"]:
                continue
            dias = (time.time() - e["atualizado_em"]) / 86400 if e["atualizado_em"] else None
            out.append(f"{f.dominio}: {e['produtos']} produtos, {e['com_referencia']} com referência do fabricante, "
                       f"{e['categorias_lidas']} de {e['categorias']} categorias lidas"
                       + (f", lista de há {dias:.0f} dias" if dias is not None and dias >= 1 else ""))
        return out
