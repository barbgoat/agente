"""Pede ao motor as perguntas a fazer antes de pesquisar (um pedido por ronda; ver dominio/questionario.py).

9.7: as perguntas da 1.ª ronda de um pedido escrito ficam guardadas; sem motor, um pedido igual usa-as (guardadas_para).
"""
from __future__ import annotations

from ..dominio.portas import LLMError, Motor, PerguntasGuardadas, Prompts
from ..dominio.questionario import (chave_do_pedido, dados_do_questionario, ler_questionario, Questionario,
                                    QUESTIONARIO_SCHEMA)


def _chave(contexto: dict) -> str:
    """A chave do pedido, só na 1.ª ronda de um pedido escrito (as rondas seguintes dependem das respostas)."""
    if (contexto.get("ronda") or 1) != 1 or contexto.get("respostas") or not contexto.get("pedido"):
        return ""
    return chave_do_pedido(contexto["pedido"])


def perguntar(motor: Motor, prompts: Prompts, contexto: dict, guardadas: PerguntasGuardadas | None = None) -> Questionario:
    """As perguntas do motor para este contexto (GuiaoMotor.contexto()). LLMError se o motor falhar ou responder
    alguma coisa que não sirva: quem chama passa às perguntas guardadas ou às fixas. guardadas: onde ficam as
    perguntas da 1.ª ronda (9.7)."""
    user = prompts.render(
        "questionario", pedido=contexto.get("pedido") or "(nada escrito)", tipo=contexto.get("tipo") or "Não sei",
        material=contexto.get("material") or "(ainda não se sabe)",
        ja_sabido="; ".join(contexto.get("ja_sabido") or []) or "nada",
        respostas="; ".join(f"{r['pergunta']} {r['resposta']}" for r in contexto.get("respostas") or []) or "nenhuma",
        ronda=contexto.get("ronda") or 1)
    r = motor.complete_json(prompts.render("questionario_sistema"), user, QUESTIONARIO_SCHEMA, max_tokens=2000,
                            simples=True)
    try:
        q = ler_questionario(r.data)
    except ValueError as e:
        raise LLMError(f"perguntas inválidas: {e}") from e
    if guardadas is not None and (chave := _chave(contexto)):
        guardadas.guardar(chave, dados_do_questionario(q))
    return q


def guardadas_para(guardadas: PerguntasGuardadas | None, contexto: dict) -> tuple[Questionario, str] | None:
    """9.7: as perguntas que o motor já fez a este pedido, e o dia em que as fez ("17/12/2026"), ou None."""
    chave = _chave(contexto)
    e = guardadas.ler(chave) if guardadas is not None and chave else None
    if not e:
        return None
    dados, dia = e
    try:
        q = ler_questionario(dados)
    except ValueError:
        return None
    a, m, d = (dia.split("-") + ["", "", ""])[:3]
    return q, (f"{d}/{m}/{a}" if a and m and d else dia)
