"""Os pedidos aos motores (Gemini, Claude...) e as pesquisas feitas, contados por dia neste computador:
data/motores/uso.json. É a referência da página Uso das Definições.

- Cada tentativa de pedido conta, também as que falham: é o que conta para os limites do serviço (ex: pedidos por dia
  no plano gratuito do Gemini). Os tokens são os que o motor diz na resposta.
- Por dia e por modelo: pedidos, falhados, tokens de entrada e de saída. Nunca o texto nem a chave.
- Ficam os últimos DIAS_GUARDADOS dias. O contador é deste computador: noutro PC com a mesma chave, o uso da conta é a
  soma dos dois.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from .config import DATA_DIR
from .ficheiros import gravar, ler

PASTA = DATA_DIR / "motores"
DIAS_GUARDADOS = 400
_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")
# um só para o programa: a pesquisa e as definições têm cada uma o seu contador, a escrever no mesmo ficheiro
_LOCK = threading.Lock()


def _int(v) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def _dict(d: dict, chave: str) -> dict:
    """d[chave], criado (ou refeito, se estiver estragado) como um dicionário vazio."""
    if not isinstance(d.get(chave), dict):
        d[chave] = {}
    return d[chave]


class UsoMotores:
    """Implementa dominio.portas.UsoMotores. Nunca lança exceções: sem disco, só não fica contado."""

    def __init__(self, pasta: Path | None = None, relogio: Callable[[], float] = time.time):
        self._pasta = pasta
        self._relogio = relogio

    @property
    def pasta(self) -> Path:
        return self._pasta or PASTA

    def _ler(self) -> dict:
        try:
            d = json.loads(ler(self.pasta / "uso.json"))
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict):
            return {}
        return {k: v for k, v in d.items() if _DIA.fullmatch(str(k)) and isinstance(v, dict)}

    def _somar(self, mudar: Callable[[dict], None]) -> None:
        with _LOCK:
            d = self._ler()
            mudar(_dict(d, time.strftime("%Y-%m-%d", time.localtime(self._relogio()))))
            d = dict(sorted(d.items())[-DIAS_GUARDADOS:])
            try:
                gravar(self.pasta / "uso.json", json.dumps(d, ensure_ascii=False))
            except OSError:
                pass

    def pedido(self, modelo: str, entrada: int | None, saida: int | None, falhou: bool) -> None:
        def mudar(dia: dict) -> None:
            m = _dict(_dict(dia, "modelos"), str(modelo or "?"))
            m["pedidos"] = _int(m.get("pedidos")) + 1
            m["falhados"] = _int(m.get("falhados")) + (1 if falhou else 0)
            m["entrada"] = _int(m.get("entrada")) + _int(entrada)
            m["saida"] = _int(m.get("saida")) + _int(saida)
        self._somar(mudar)

    def pesquisa(self) -> None:
        self._somar(lambda dia: dia.__setitem__("pesquisas", _int(dia.get("pesquisas")) + 1))

    def dias(self) -> dict[str, dict]:
        with _LOCK:
            return self._ler()
