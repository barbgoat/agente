"""Os pedidos aos motores (Gemini, Claude...) e as pesquisas feitas, contados por dia neste computador:
data/motores/uso.json. É a referência da página Uso das Definições.

- Cada tentativa de pedido conta, também as que falham: é o que conta para os limites do serviço (ex: pedidos por dia
  no plano gratuito do Gemini). Os tokens são os que o motor diz na resposta.
- Por dia e por modelo: pedidos, falhados, tokens de entrada e de saída. Nunca o texto nem a chave.
- Também por hora (UTC, na chave "horas"): pedidos e sobrecargas de cada modelo. Servem para contar o dia como o
  serviço o conta (o Gemini repõe o limite à meia-noite da Califórnia) e para ver a que horas ele está sobrecarregado.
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
_HORA = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}Z")
HORAS = "horas"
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
        """Os dias e, na chave HORAS, as horas; o que estiver estragado fica de fora."""
        try:
            d = json.loads(ler(self.pasta / "uso.json"))
        except (OSError, ValueError):
            d = {}
        if not isinstance(d, dict):
            d = {}
        out = {k: v for k, v in d.items() if _DIA.fullmatch(str(k)) and isinstance(v, dict)}
        horas = d.get(HORAS) if isinstance(d.get(HORAS), dict) else {}
        out[HORAS] = {k: v for k, v in horas.items() if _HORA.fullmatch(str(k)) and isinstance(v, dict)}
        return out

    def _somar(self, mudar: Callable[[dict], None], hora: Callable[[dict], None] | None = None) -> None:
        with _LOCK:
            d = self._ler()
            agora = self._relogio()
            mudar(_dict(d, time.strftime("%Y-%m-%d", time.localtime(agora))))
            horas = d.pop(HORAS, {})
            if hora:
                hora(_dict(horas, time.strftime("%Y-%m-%dT%HZ", time.gmtime(agora))))
            d = dict(sorted(d.items())[-DIAS_GUARDADOS:])
            d[HORAS] = dict(sorted(horas.items())[-DIAS_GUARDADOS * 24:])
            try:
                gravar(self.pasta / "uso.json", json.dumps(d, ensure_ascii=False))
            except OSError:
                pass

    def pedido(self, modelo: str, entrada: int | None, saida: int | None, falhou: bool,
               sobrecarga: bool = False) -> None:
        nome = str(modelo or "?")

        def hora(h: dict) -> None:
            m = _dict(h, nome)
            m["pedidos"] = _int(m.get("pedidos")) + 1
            m["sobrecarga"] = _int(m.get("sobrecarga")) + (1 if sobrecarga else 0)

        def mudar(dia: dict) -> None:
            m = _dict(_dict(dia, "modelos"), nome)
            m["pedidos"] = _int(m.get("pedidos")) + 1
            m["falhados"] = _int(m.get("falhados")) + (1 if falhou else 0)
            m["entrada"] = _int(m.get("entrada")) + _int(entrada)
            m["saida"] = _int(m.get("saida")) + _int(saida)
        self._somar(mudar, hora)

    def pesquisa(self) -> None:
        self._somar(lambda dia: dia.__setitem__("pesquisas", _int(dia.get("pesquisas")) + 1))

    def dias(self) -> dict[str, dict]:
        with _LOCK:
            d = self._ler()
        d.pop(HORAS, None)
        return d

    def horas(self) -> dict[str, dict]:
        """Por hora UTC: {"2026-12-17T09Z": {modelo: {"pedidos": 3, "sobrecarga": 1}}}."""
        with _LOCK:
            return self._ler().get(HORAS, {})
