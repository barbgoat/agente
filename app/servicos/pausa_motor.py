"""Pausa do motor: depois de ele desistir por sobrecarga (dois erros 503 seguidos, ou sem resposta a tempo), as
pesquisas e as perguntas seguintes não o tentam durante motor_pausa_minutos (regras.toml), para não esperarem por ele. "Tentar agora" acaba a
pausa. Uma só, partilhada por todas as pesquisas e pela conversa do programa.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from ..dominio import parametros

AVISO = "Motor sobrecarregado; resultados sem motor."


class PausaDoMotor:
    def __init__(self, relogio: Callable[[], float] = time.monotonic):
        self._relogio = relogio
        self._ate = 0.0
        self._lock = threading.Lock()

    def pausar(self, segundos: float | None = None) -> None:
        with self._lock:
            self._ate = max(self._ate, self._relogio() + (segundos if segundos is not None
                                                               else parametros.v().motor_pausa_minutos * 60))

    def retomar(self) -> None:
        """"Tentar agora": a próxima pesquisa volta a usar o motor."""
        with self._lock:
            self._ate = 0.0

    def restante_s(self) -> float:
        with self._lock:
            return max(0.0, self._ate - self._relogio())

    def ativa(self) -> bool:
        return self.restante_s() > 0


PAUSA = PausaDoMotor()


def mensagem_da_pausa() -> str:
    """O aviso, com quanto falta para se tentar outra vez sozinho."""
    minutos = max(1, round(PAUSA.restante_s() / 60))
    return f"{AVISO} O motor volta a ser tentado daqui a {minutos} min, ou já, em \"Tentar agora\"."
