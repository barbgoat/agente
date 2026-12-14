"""Validação individual de resultados (usada pela interface)."""
from __future__ import annotations

from ..dominio.modelos import NAO_ENCONTRADO
from ..dominio.portas import RepositorioProjeto


def can_validate(r: dict) -> bool:
    return bool(r.get("referencia")) and r["referencia"] != NAO_ENCONTRADO


def validate(db: RepositorioProjeto, r: dict) -> str:
    """Grava a referência marcada na base de dados e regista o acerto do motor."""
    if not can_validate(r):
        raise ValueError("Resultado 'não encontrado' não pode ser validado.")
    item = dict(r)
    item["pedido_original"] = r.get("pedido")
    rid = db.save_reference(item)
    if r.get("comparacao_id"):
        db.mark_comparison(r["comparacao_id"], True)
    return rid


def reject(db: RepositorioProjeto, r: dict) -> None:
    """Regista a referência como rejeitada (não volta a ser sugerida) e o erro do motor."""
    if not can_validate(r):
        return
    db.reject(r)
    if r.get("comparacao_id"):
        db.mark_comparison(r["comparacao_id"], False)
