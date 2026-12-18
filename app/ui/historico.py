"""Histórico das pesquisas, dividido por dias: o dia de hoje aberto, os outros fechados até se clicar neles."""
from __future__ import annotations

import datetime as dt
import html

from .theme import ACCENT, BORDER, DANGER, MUTED, TEXT, WARN

LIGACAO_DIA = "dia:"  # href dos cabeçalhos dos dias: abre ou fecha esse dia
LIGACAO_TODOS = "dias:"  # "dias:abrir" ou "dias:fechar"
LIGACAO_MSG = "msg:"  # um aviso comprido: mostra-o inteiro ou só a primeira frase
AVISO_CURTO = 140  # um aviso da Exa maior do que isto mostra só a primeira frase até se clicar
ENCOLHE = ("Exa:",)  # só os avisos das páginas e sites encolhem; os do motor e os erros dizem o que fazer: inteiros


def dia_de(ts: float | None, hoje: dt.date) -> dt.date:
    """Mensagens antigas sem hora contam como de hoje (não se perdem num dia inventado)."""
    return dt.date.fromtimestamp(ts) if ts else hoje


def por_dias(msgs: list[dict], hoje: dt.date) -> list[tuple[dt.date, list[dict]]]:
    """As mensagens agrupadas por dia, do mais recente para o mais antigo; dentro do dia, pela ordem em que se disseram."""
    dias: dict[dt.date, list[dict]] = {}
    for m in msgs:
        dias.setdefault(dia_de(m.get("ts"), hoje), []).append(m)
    return sorted(dias.items(), key=lambda d: d[0], reverse=True)


def nome_do_dia(dia: dt.date, hoje: dt.date) -> str:
    if dia == hoje:
        return "Hoje"
    if dia == hoje - dt.timedelta(days=1):
        return "Ontem"
    return dia.strftime("%d/%m/%Y")


def _n(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def escrito_antes(ms: list[dict], i: int) -> bool:
    """O texto escrito antes das perguntas: logo a seguir vem o pedido completo (outra mensagem da pessoa)."""
    return ms[i]["papel"] == "user" and i + 1 < len(ms) and ms[i + 1]["papel"] == "user"


def n_pesquisas(ms: list[dict]) -> int:
    """Uma pesquisa por pedido completo: o texto escrito antes das perguntas não conta à parte."""
    return sum(1 for i, m in enumerate(ms) if m["papel"] == "user" and not escrito_antes(ms, i))


def primeira_frase(texto: str) -> str:
    """Até ao fim da primeira frase, com os parênteses (dizem o motivo: "Nenhum motor pronto (falta a chave)"); uma
    frase comprida corta-se num espaço."""
    fim = texto.find(". ")
    if 0 < fim <= AVISO_CURTO:
        return texto[:fim + 1]
    corte = texto.rfind(" ", 0, AVISO_CURTO)
    return texto[:corte if corte > 0 else AVISO_CURTO].rstrip(" ;,") + "…"


def _mensagem(m: dict, escrito: bool = False, expandidos: frozenset[int] | set[int] = frozenset()) -> str:
    papel, texto = m["papel"], m["texto"]
    body = html.escape(texto).replace("\n", "<br>")
    if escrito:  # o que se escreveu antes das perguntas: discreto, o pedido completo vem a seguir
        return (f'<table cellspacing="0" cellpadding="0" style="margin-top:12px; margin-left:56px"><tr><td>'
                f'<span style="color:{MUTED}">Escreveu: {body}</span></td></tr></table>')
    if papel == "user":
        hora = (f'<span style="color:{MUTED}; font-weight:400">{dt.datetime.fromtimestamp(m["ts"]).strftime("%H:%M")}'
                f'</span>&nbsp;&nbsp;' if m.get("ts") else "")
        return (f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top:12px; margin-left:10px">'
                f'<tr><td>{hora}<span style="color:{ACCENT}; font-weight:600">{body}</span></td></tr></table>')
    cor = {"aviso": WARN, "erro": DANGER}.get(papel)
    tag = {"aviso": "Aviso", "erro": "Erro"}.get(papel)
    pre = f'<span style="color:{cor}; font-weight:600">{tag}</span>&nbsp;&nbsp;' if tag else ""
    if papel == "aviso" and texto.startswith(ENCOLHE) and len(texto) > AVISO_CURTO and "_i" in m:
        aberto = m["_i"] in expandidos
        mostra = body if aberto else html.escape(primeira_frase(texto))
        body = (f'{mostra}&nbsp; <a href="{LIGACAO_MSG}{m["_i"]}" style="color:{MUTED}">'
                f'{"ver menos" if aberto else "ver mais"}</a>')
    return (f'<table cellspacing="0" cellpadding="0" style="margin-left:56px; margin-top:4px"><tr><td>'
            f'{pre}<span style="color:{MUTED if tag else TEXT}">{body}</span></td></tr></table>')


def html_do_historico(msgs: list[dict], hoje: dt.date, abertos: set[dt.date],
                      expandidos: frozenset[int] | set[int] = frozenset()) -> str:
    """Um cabeçalho por dia (clicável); só os dias em `abertos` mostram as mensagens. Os avisos compridos mostram só a
    primeira frase, salvo os de `expandidos` (posição na lista `msgs`)."""
    dias = por_dias([dict(m, _i=i) for i, m in enumerate(msgs)], hoje)
    if not dias:
        return f'<p style="color:{MUTED}">Ainda não há pesquisas neste projeto.</p>'
    partes = []
    if len(dias) > 1:
        partes.append(f'<p align="right" style="margin-bottom:4px">'
                      f'<a href="{LIGACAO_TODOS}abrir" style="color:{MUTED}">Abrir todos</a>&nbsp;&nbsp;&nbsp;'
                      f'<a href="{LIGACAO_TODOS}fechar" style="color:{MUTED}">Fechar todos</a></p>')
    for i, (dia, ms) in enumerate(dias):
        aberto = dia in abertos
        n_pesq = n_pesquisas(ms)
        n_av = sum(1 for m in ms if m["papel"] in ("aviso", "erro"))
        resumo = _n(n_pesq, "pesquisa", "pesquisas") + (f", {_n(n_av, 'aviso', 'avisos')}" if n_av else "")
        seta = "▾" if aberto else "▸"
        topo = "0" if i == 0 else "14px"
        partes.append(
            f'<table width="100%" cellspacing="0" cellpadding="6" bgcolor="{BORDER}" style="margin-top:{topo}">'
            f'<tr><td><a href="{LIGACAO_DIA}{dia.isoformat()}" style="color:{TEXT}; text-decoration:none">'
            f'<b>{seta}&nbsp; {nome_do_dia(dia, hoje)}</b></a>'
            f'&nbsp;&nbsp;<span style="color:{MUTED}">{resumo}</span></td></tr></table>')
        if aberto:
            partes.extend(_mensagem(m, escrito_antes(ms, j), expandidos) for j, m in enumerate(ms))
    return "".join(partes)
