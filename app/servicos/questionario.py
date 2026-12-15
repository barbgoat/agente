"""Pede ao motor as perguntas a fazer antes de pesquisar (um pedido por ronda; ver dominio/questionario.py)."""
from __future__ import annotations

from ..dominio.portas import LLMError, Motor, Prompts
from ..dominio.questionario import ler_questionario, Questionario, QUESTIONARIO_SCHEMA


def perguntar(motor: Motor, prompts: Prompts, contexto: dict) -> Questionario:
    """As perguntas do motor para este contexto (GuiaoMotor.contexto()). LLMError se o motor falhar ou responder
    alguma coisa que não sirva: quem chama passa às perguntas fixas."""
    user = prompts.render(
        "questionario", pedido=contexto.get("pedido") or "(nada escrito)", tipo=contexto.get("tipo") or "Não sei",
        material=contexto.get("material") or "(ainda não se sabe)",
        ja_sabido="; ".join(contexto.get("ja_sabido") or []) or "nada",
        respostas="; ".join(f"{r['pergunta']} {r['resposta']}" for r in contexto.get("respostas") or []) or "nenhuma",
        ronda=contexto.get("ronda") or 1)
    r = motor.complete_json(prompts.render("questionario_sistema"), user, QUESTIONARIO_SCHEMA, max_tokens=2000,
                            simples=True)
    try:
        return ler_questionario(r.data)
    except ValueError as e:
        raise LLMError(f"perguntas inválidas: {e}") from e
