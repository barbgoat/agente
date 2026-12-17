"""Respostas HTTP gravadas, para a avaliação (scripts/avaliar.py) dar sempre o mesmo resultado sem gastar créditos.

Cada pedido (método, endereço e corpo; nunca os cabeçalhos, onde vai a chave) tem um ficheiro em data/avaliacao/cache.
O que já está gravado lê-se sempre de lá. Sem atualizar, um pedido que lá não está falha como "sem ligação" e nunca vai
à rede. Com atualizar (--atualizar), só o que ainda não está gravado vai à rede (os casos novos), e grava-se; com
refazer (--refazer), volta tudo à rede. Não se gravam as respostas que não são do site: chave recusada (401), sem
créditos (402), pedidos a mais (429) e erros do servidor (5xx).
"""
from __future__ import annotations

import base64
from collections import Counter
import hashlib
import json
from pathlib import Path

import httpx

from .config import DATA_DIR

PASTA = DATA_DIR / "avaliacao" / "cache"
NAO_GRAVAR = {401, 402, 429}


class SemCache(httpx.ConnectError):
    """O pedido não está gravado e não se pode ir à rede."""


class TransporteGravado(httpx.BaseTransport):
    def __init__(self, pasta: Path = PASTA, atualizar: bool = False, rede: httpx.BaseTransport | None = None,
                 refazer: bool = False, registo: list | None = None):
        self.pasta = pasta
        self.refazer = refazer                  # volta a pedir à rede o que já está gravado
        self.atualizar = atualizar or refazer   # vai à rede pelo que não está gravado
        self._rede = rede
        self.da_cache = self.da_rede = 0  # contas para o resumo
        self.sem_resposta = 0  # pedidos que não estavam gravados (sem atualizar): a avaliação diz "corra --atualizar"
        self.por_host: Counter[str] = Counter()       # pedidos por site (gravados ou da rede)
        self.por_host_rede: Counter[str] = Counter()  # só os que foram à rede
        self.registo = registo  # se dado, recebe (método, endereço, de onde veio a resposta) de cada pedido (--detalhe)

    def _registar(self, request: httpx.Request, como: str) -> None:
        if self.registo is not None:
            self.registo.append((request.method, str(request.url), como))

    def _ficheiro(self, request: httpx.Request) -> Path:
        corpo = request.read()
        h = hashlib.sha256(request.method.encode() + b" " + str(request.url).encode() + b"\n" + corpo).hexdigest()
        return self.pasta / f"{h[:32]}.json"

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        f = self._ficheiro(request)
        self.por_host[request.url.host] += 1
        if f.exists() and not self.refazer:
            d = json.loads(f.read_text(encoding="utf-8"))
            self.da_cache += 1
            self._registar(request, f"gravada (HTTP {d['status']})")
            return httpx.Response(d["status"], headers=d["headers"], content=base64.b64decode(d["corpo"]),
                                  request=request)
        if not self.atualizar:
            self.sem_resposta += 1
            self._registar(request, "sem resposta gravada")
            raise SemCache(f"não está gravado (use --atualizar): {request.method} {request.url}", request=request)
        if self._rede is None:
            self._rede = httpx.HTTPTransport()
        r = self._rede.handle_request(request)
        # os bytes como vieram (comprimidos, se vieram): o cliente descomprime ao ler. Da stream, e não com iter_raw(),
        # que recusa uma resposta já lida
        corpo = b"".join(r.stream)
        r.close()
        self.da_rede += 1
        self.por_host_rede[request.url.host] += 1
        self._registar(request, f"da rede (HTTP {r.status_code})")
        if r.status_code not in NAO_GRAVAR and r.status_code < 500:
            self.pasta.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"url": str(request.url), "status": r.status_code,
                                     "headers": [[k, v] for k, v in r.headers.multi_items()],
                                     "corpo": base64.b64encode(corpo).decode()}), encoding="utf-8")
        return httpx.Response(r.status_code, headers=r.headers.multi_items(), content=corpo, request=request)

    def close(self) -> None:
        """Cada httpx.Client fecha o transporte ao sair; este serve vários clientes: só fechar() o fecha."""

    def fechar(self) -> None:
        if self._rede is not None:
            self._rede.close()
