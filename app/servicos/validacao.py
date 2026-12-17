"""Validação individual de resultados (usada pela interface)."""
from __future__ import annotations

from ..dominio.modelos import NAO_ENCONTRADO
from ..dominio.portas import RepositorioProjeto


def can_validate(r: dict) -> bool:
    return bool(r.get("referencia")) and r["referencia"] != NAO_ENCONTRADO


# os motivos do menu "Rejeitar" (o último pede o texto)
MOTIVOS = ("Outro modelo ou versão", "Outro material", "Outra medida", "Não é o produto pedido")
OUTRO_MOTIVO = "Outro motivo..."


def chave_rejeitada(r: dict) -> str:
    """O que fica rejeitado: o código ou, sem ele, o link da página."""
    return r["referencia"] if can_validate(r) else r.get("link") or ""


def can_reject(r: dict) -> bool:
    """Rejeita-se pela referência ou, sem ela, pelo link da página (ex.: uma página que não se pôde ler)."""
    return can_validate(r) or bool(r.get("link"))


def pode_escrever_referencia(r: dict) -> bool:
    """Linha sem referência mas com página: quem a abriu pode escrever o código que lá viu, para a guardar."""
    return not can_validate(r) and bool(r.get("link")) and r.get("referencia") != NAO_ENCONTRADO


def escrever_referencia(r: dict, codigo: str) -> bool:
    """Põe na linha o código escrito pelo utilizador (visto na página). Nunca é montado pelo programa: fica marcado
    como confirmado pelo utilizador. Devolve False se o código vier vazio."""
    codigo = " ".join((codigo or "").split())
    if not codigo or codigo.lower() == NAO_ENCONTRADO:
        return False
    r["referencia"] = codigo
    r["verificado"] = True
    r["escrita_a_mao"] = True
    r["porque"] = f"Referência escrita à mão por quem viu a página. {r.get('porque') or ''}".strip()
    return True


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
    if not can_reject(r):
        return
    db.reject({**r, "referencia": chave_rejeitada(r)})
    if r.get("comparacao_id"):
        db.mark_comparison(r["comparacao_id"], False)
