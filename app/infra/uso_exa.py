"""As pesquisas na Web (Exa) guardadas e contadas, neste computador: data/exa/cache.json e data/exa/uso.json.

- Uma pesquisa igual (o mesmo texto, os mesmos sites e o mesmo país) feita há menos de exa_cache_dias (regras.toml) não se volta a
  pagar: usam-se os links guardados.
- Conta-se cada pesquisa feita à Exa, por mês (é o que conta para o limite) e por dia (para a página Uso das
  Definições; ficam os últimos DIAS_GUARDADOS dias). O contador é deste computador: noutro PC com a mesma chave, o
  limite real é a soma dos dois.
- Guarda-se só o texto pesquisado e os links (nunca a chave).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

from ..dominio.modelos import LinkWeb
from ..dominio import parametros
from .config import DATA_DIR
from .ficheiros import gravar, ler

PASTA = DATA_DIR / "exa"
MAX_GUARDADAS = 500  # pesquisas guardadas no máximo (saem as mais antigas)
DIAS_GUARDADOS = 400  # dias com o número de pesquisas, para a página Uso


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class UsoExa:
    def __init__(self, pasta: Path | None = None, relogio: Callable[[], float] = time.time):
        self._pasta = pasta
        self._relogio = relogio
        self._lock = threading.Lock()

    @property
    def pasta(self) -> Path:
        return self._pasta or PASTA

    def _ler(self, nome: str) -> dict:
        try:
            d = json.loads(ler(self.pasta / nome))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _gravar(self, nome: str, d: dict) -> None:
        try:
            gravar(self.pasta / nome, json.dumps(d, ensure_ascii=False))
        except OSError:
            pass  # sem disco, a pesquisa continua; só não fica guardada

    def _valida(self, entrada, agora: float) -> bool:
        return isinstance(entrada, dict) and agora - _num(entrada.get("em")) <= parametros.v().exa_cache_dias * 86400

    # ------------------------------------------------------------------ pesquisas guardadas
    def guardada(self, chave: str) -> list[LinkWeb] | None:
        with self._lock:
            e = self._ler("cache.json").get(chave)
        if not self._valida(e, self._relogio()):
            return None
        return [LinkWeb(str(x["url"]), str(x.get("titulo") or "")) for x in e.get("links") or []
                if isinstance(x, dict) and x.get("url")]

    def guardar(self, chave: str, links: list[LinkWeb]) -> None:
        with self._lock:
            agora = self._relogio()
            d = {k: v for k, v in self._ler("cache.json").items() if self._valida(v, agora)}
            d[chave] = {"em": agora, "links": [{"url": x.url, "titulo": x.titulo} for x in links]}
            if len(d) > MAX_GUARDADAS:
                d = dict(sorted(d.items(), key=lambda kv: _num(kv[1].get("em")))[-MAX_GUARDADAS:])
            self._gravar("cache.json", d)

    # ------------------------------------------------------------------ contador do mês
    def _mes(self) -> str:
        return time.strftime("%Y-%m", time.localtime(self._relogio()))

    def usadas(self) -> int:
        with self._lock:
            return int(_num(self._ler("uso.json").get(self._mes())))

    def contar(self) -> int:
        with self._lock:
            d = self._ler("uso.json")
            mes = self._mes()
            d[mes] = int(_num(d.get(mes))) + 1
            dias = d.get("dias") if isinstance(d.get("dias"), dict) else {}
            dia = time.strftime("%Y-%m-%d", time.localtime(self._relogio()))
            dias[dia] = int(_num(dias.get(dia))) + 1
            d["dias"] = dict(sorted(dias.items())[-DIAS_GUARDADOS:])
            self._gravar("uso.json", d)
            return d[mes]

    def dias(self) -> dict[str, int]:
        """Pesquisas por dia (só as contadas desde que há esta contagem: o mês conta-se desde sempre)."""
        with self._lock:
            dias = self._ler("uso.json").get("dias")
        return {str(k): int(_num(v)) for k, v in dias.items()} if isinstance(dias, dict) else {}
