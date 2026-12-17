"""Registo de erros e métricas em data/logs/articlab.log.

Cada pesquisa e cada pedido a um motor deixam uma linha. Nunca se registam chaves, cabeçalhos, páginas, respostas
dos motores nem as mensagens de erro deles (podem repetir parte do pedido). Por segurança, tudo o que se escreve
passa ainda por mascarar(). Falhar a escrever o registo nunca pára o programa.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import traceback
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterator

from ..dominio.portas import LLMError, MetricaPedido, MetricaPesquisa, UsoMotores

NOME = "articlab.log"
MAX_BYTES = 5 * 1024 * 1024
ANTIGOS = 4            # mais o atual: 5 ficheiros
MAX_MATERIAL = 80
MAX_MENSAGEM = 200     # das exceções

log = logging.getLogger("articlab")

OCULTO = "[oculto]"
_CHAVES = re.compile(
    r"\b(?:sk|gsk|xai|pplx|fw|csk)[-_][\w-]{8,}"       # Anthropic, OpenAI, OpenRouter, Groq, xAI...
    r"|\bAIza[\w-]{20,}|\bAQ\.[\w-]{10,}"              # Google
    r"|\b(?=\w*\d)(?=\w*[A-Z])(?=\w*[a-z])\w{32,}\b")  # qualquer sequência longa com ar de chave
_CAMPOS = re.compile(
    r"(?i)([\"']?\b(?:authorization|x-api-key|x-goog-api-key|x-sync-sig|api[-_ ]?key|key|token|password)\b[\"']?"
    r"\s*[:=]\s*[\"']?)(?:(?:bearer|basic)\s+)?[^\s\"',;&}]+")
_BEARER = re.compile(r"(?i)\b(bearer\s+)[^\s\"',;&}]+")


def mascarar(texto: str) -> str:
    """Tapa o que pareça uma chave, um token ou um cabeçalho de autorização."""
    texto = _CAMPOS.sub(rf"\1{OCULTO}", texto)
    texto = _BEARER.sub(rf"\1{OCULTO}", texto)
    return _CHAVES.sub(OCULTO, texto)


def _curto(texto: str, limite: int) -> str:
    """Numa só linha. Mascara antes de cortar: meia chave já não seria reconhecida."""
    t = mascarar(" ".join(str(texto).split()))
    return t if len(t) <= limite else t[:limite - 1] + "…"


class Formatador(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        antes, record.exc_text = record.exc_text, None  # outro formatador pode ter lá deixado a mensagem inteira
        try:
            return mascarar(super().format(record))
        finally:
            record.exc_text = antes

    def formatException(self, ei) -> str:
        """Onde aconteceu, com as mensagens cortadas e sem as dos motores."""
        partes, e, vistas = [], ei[1], set()
        while e is not None and id(e) not in vistas:
            vistas.add(id(e))
            msg = "(mensagem do motor omitida)" if isinstance(e, LLMError) else _curto(e, MAX_MENSAGEM)
            partes.append("".join(traceback.format_tb(e.__traceback__)) + f"{type(e).__name__}: {msg}")
            e = e.__cause__ or (None if e.__suppress_context__ else e.__context__)
        return "\ncausada por:\n".join(partes)


class _Ficheiro(RotatingFileHandler):
    def doRollover(self) -> None:
        """No Windows não se muda o nome a um ficheiro que outro programa tenha aberto: nesse caso continua no mesmo,
        sem perder linhas nem empurrar os antigos."""
        if self.stream:
            self.stream.close()
            self.stream = None
        prova = self.baseFilename + ".rodar"
        try:
            os.replace(self.baseFilename, prova)
            os.replace(prova, self.baseFilename)
        except OSError:
            self.stream = self._open()
            return
        super().doRollover()

    def handleError(self, record: logging.LogRecord) -> None:
        pass  # disco cheio, sem permissões...: perde-se a linha, o programa continua


def configurar(pasta: Path) -> logging.Handler | None:
    """Começa a registar em pasta/articlab.log. None: não foi possível, e o programa segue sem registo."""
    try:
        Path(pasta).mkdir(parents=True, exist_ok=True)
        h = _Ficheiro(Path(pasta) / NOME, maxBytes=MAX_BYTES, backupCount=ANTIGOS, encoding="utf-8")
    except OSError:
        return None
    h.setFormatter(Formatador("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    raiz = logging.getLogger()
    raiz.addHandler(h)
    raiz.setLevel(logging.WARNING)  # das bibliotecas, só avisos e erros (o httpx regista os endereços em INFO)
    log.setLevel(logging.INFO)
    return h


def apanhar_excecoes() -> None:
    """Regista as exceções que ninguém tratou, na janela, nas threads e nas QThread, e segue para o que já existia."""
    antes, antes_thread = sys.excepthook, threading.excepthook

    def geral(tipo, e, tb) -> None:
        if not issubclass(tipo, KeyboardInterrupt):
            log.critical("exceção não tratada", exc_info=(tipo, e, tb))
        antes(tipo, e, tb)

    def de_thread(args) -> None:
        if args.exc_value is not None and not issubclass(args.exc_type, SystemExit):
            log.critical("exceção não tratada na thread %s", args.thread.name if args.thread else "?",
                         exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        antes_thread(args)

    sys.excepthook, threading.excepthook = geral, de_thread


# ---------------------------------------------------------------------- métricas
_PESQUISA: ContextVar[str] = ContextVar("pesquisa", default="")


def _v(x) -> str:
    return "-" if x is None or x == "" else str(x)


# o serviço do motor não deu conta do pedido (não é o limite da conta, que é o 429 "Limite")
_SOBRECARGA_HTTP = {500, 502, 503, 504, 529}
_SOBRECARGA_ERRO = {"Sobrecarga", "MotorSobrecarregado", "OverloadedError", "InternalServerError", "APITimeoutError"}


def sobrecarga(m: MetricaPedido) -> bool:
    return bool(m.erro) and (m.http in _SOBRECARGA_HTTP or m.erro in _SOBRECARGA_ERRO or "Timeout" in m.erro)


class RegistoMetricas:
    """Implementa dominio.portas.Metricas no registo. Os pedidos ao motor levam o id da pesquisa em curso."""

    def __init__(self, uso: UsoMotores | None = None):
        """uso: onde também se contam os pedidos (com os tokens) e as pesquisas, para a página Uso das Definições."""
        self.uso = uso

    @contextmanager
    def em_pesquisa(self) -> Iterator[str]:
        atual = _PESQUISA.get()
        if atual:  # ex: a foto e a pesquisa que ela origina
            yield atual
            return
        marca = _PESQUISA.set(uuid.uuid4().hex[:8])
        try:
            yield _PESQUISA.get()
        finally:
            _PESQUISA.reset(marca)

    def pedido_motor(self, m: MetricaPedido) -> None:
        log.log(logging.WARNING if m.erro else logging.INFO,
                "motor id=%s modelo=%s t=%.2fs tin=%s tout=%s erro=%s http=%s", _v(_PESQUISA.get()),
                _curto(_v(m.modelo), 80), m.tempo_s, _v(m.tokens_in), _v(m.tokens_out), _v(m.erro), _v(m.http))
        if self.uso is not None:
            self.uso.pedido(m.modelo, m.tokens_in, m.tokens_out, bool(m.erro), sobrecarga(m))

    def pesquisa(self, m: MetricaPesquisa) -> None:
        log.info('pesquisa id=%s nivel=%s material="%s" total=%.2fs motor=%.2fs web=%.2fs modelo=%s fallback=%s falhou=%s '
                 "tin=%s tout=%s custo=%s fontes=%d resultado=%s", _v(m.id), m.nivel,
                 _curto(m.material, MAX_MATERIAL).replace('"', "'"), m.tempo_total_s, m.tempo_motor_s,
                 max(0.0, m.tempo_total_s - m.tempo_motor_s), _curto(_v(m.modelo), 80),
                 "sim" if m.fallback else "não", "sim" if m.motor_falhou else "não", _v(m.tokens_in), _v(m.tokens_out),
                 "-" if m.custo_usd is None else f"{m.custo_usd:.6f}", m.n_fontes, _v(m.resultado))
        if self.uso is not None:
            self.uso.pesquisa()
