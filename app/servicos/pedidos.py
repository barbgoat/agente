"""Rascunhos de pedido de preço ao fornecedor (só texto, nunca enviados)."""
from __future__ import annotations

from collections import defaultdict

from ..dominio.modelos import today


def _fmt_qty(q) -> str:
    if q is None or q == "":
        return "(a indicar)"
    q = float(q)
    return f"{q:g}"


def items_without_price(refs: list[dict]) -> dict[str, list[dict]]:
    """Agrupa por fornecedor as referências validadas sem preço."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in refs:
        if r.get("validado", 1) and not (r.get("preco") or "").strip():
            groups[r.get("fornecedor") or "(fornecedor desconhecido)"].append(r)
    return dict(sorted(groups.items()))


def draft_email(fornecedor: str, items: list[dict], projeto: str = "", assinatura: str = "") -> str:
    linhas = [
        f"Para: {fornecedor}",
        f"Assunto: Pedido de cotação{(' - ' + projeto) if projeto else ''} ({today()})",
        "",
        "Bom dia,",
        "",
        "Solicitamos cotação, prazo de entrega e condições para os seguintes artigos:",
        "",
    ]
    w_ref = max([len("Referência")] + [len(str(i.get("referencia") or "")) for i in items])
    w_marca = max([len("Marca")] + [len(str(i.get("marca") or "")) for i in items])
    linhas.append(f"{'Referência'.ljust(w_ref)}  {'Marca'.ljust(w_marca)}  {'Qtd.':>10}  Descrição")
    linhas.append(f"{'-' * w_ref}  {'-' * w_marca}  {'-' * 10}  {'-' * 30}")
    for i in items:
        linhas.append(f"{str(i.get('referencia') or '').ljust(w_ref)}  {str(i.get('marca') or '').ljust(w_marca)}  "
                      f"{_fmt_qty(i.get('quantidade')):>10}  {i.get('descricao') or ''}")
    linhas += ["", "Obrigado.", "", "Com os melhores cumprimentos,", assinatura or "[Nome / Empresa]"]
    return "\n".join(linhas)


def build_drafts(refs: list[dict], projeto: str = "", assinatura: str = "") -> dict[str, str]:
    return {f: draft_email(f, items, projeto, assinatura) for f, items in items_without_price(refs).items()}
