"""As perguntas que o motor fez a cada pedido escrito, neste computador: data/perguntas/guardadas.json (9.7).

Sem motor (em pausa, com erro ou a demorar), um pedido igual usa estas perguntas em vez das habituais. Guarda-se só o
que o motor devolveu (o material, o que o pedido já diz e as perguntas, com as opções) e o dia; nunca a chave.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

from .config import DATA_DIR
from .ficheiros import gravar, ler

PASTA = DATA_DIR / "perguntas"
MAX_GUARDADAS = 1000  # pedidos guardados no máximo (saem os mais antigos)


class GuardaPerguntas:
    def __init__(self, pasta: Path | None = None, relogio: Callable[[], float] = time.time):
        self._pasta = pasta
        self._relogio = relogio
        self._lock = threading.Lock()

    @property
    def ficheiro(self) -> Path:
        return (self._pasta or PASTA) / "guardadas.json"

    def _ler(self) -> dict:
        try:
            d = json.loads(ler(self.ficheiro))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def ler(self, chave: str) -> tuple[dict, str] | None:
        if not chave:
            return None
        with self._lock:
            e = self._ler().get(chave)
        if not isinstance(e, dict) or not isinstance(e.get("dados"), dict):
            return None
        return e["dados"], str(e.get("dia") or "")

    def guardar(self, chave: str, dados: dict) -> None:
        if not chave or not isinstance(dados, dict):
            return
        with self._lock:
            agora = self._relogio()
            d = {k: v for k, v in self._ler().items() if isinstance(v, dict) and k != chave}
            d[chave] = {"em": agora, "dia": time.strftime("%Y-%m-%d", time.localtime(agora)), "dados": dados}
            if len(d) > MAX_GUARDADAS:
                d = dict(sorted(d.items(), key=lambda kv: float(kv[1].get("em") or 0))[-MAX_GUARDADAS:])
            try:
                gravar(self.ficheiro, json.dumps(d, ensure_ascii=False))
            except OSError:
                pass  # sem disco, a conversa continua; só não fica guardada
