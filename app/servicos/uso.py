"""A página Uso das Definições: os pedidos aos motores (com os tokens) e as pesquisas na Web (Exa), por período.

Conta-se neste computador, por dia, desde que há esta contagem: serve de referência. Os limites reais são os da conta de
cada serviço (ex: pedidos por dia no plano gratuito do Gemini; pesquisas por mês na Exa).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable

PERIODOS = ("Hoje", "Últimos 7 dias", "Este mês", "Mês passado")
PERTO_DO_LIMITE = 0.8  # a partir desta parte do limite por dia, o aviso da página Uso fica amarelo


@dataclass
class Totais:
    pedidos: int = 0     # pedidos ao motor (cada tentativa)
    falhados: int = 0
    entrada: int = 0     # tokens enviados ao motor
    saida: int = 0       # tokens da resposta
    pesquisas: int = 0   # pesquisas feitas na aplicação
    exa: int = 0         # pesquisas pagas na Exa

    @property
    def tokens(self) -> int:
        return self.entrada + self.saida

    def por_pesquisa(self, valor: int) -> float | None:
        """valor a dividir pelas pesquisas feitas (None: nenhuma pesquisa no período)."""
        return valor / self.pesquisas if self.pesquisas else None


@dataclass
class UsoModelo:
    modelo: str
    hoje: Totais
    mes: Totais


@dataclass
class LimiteDia:
    """Os pedidos de hoje a um modelo, contra o limite por dia do plano da conta, indicado nas Definições."""
    rotulo: str      # ex: "Google Gemini, modelo principal"
    modelo: str
    limite: int
    usados: int

    @property
    def atingido(self) -> bool:
        return self.usados >= self.limite

    @property
    def perto(self) -> bool:
        return self.usados >= PERTO_DO_LIMITE * self.limite


@dataclass
class ResumoUso:
    periodos: dict[str, Totais] = field(default_factory=dict)  # pela ordem de PERIODOS
    modelos: list[UsoModelo] = field(default_factory=list)     # os mais usados este mês primeiro
    exa_mes: int = 0         # pesquisas na Exa este mês: o contador do limite (conta desde o início do mês)
    exa_limite: int = 0
    desde: date | None = None  # o primeiro dia contado (None: ainda nada)
    limites: list[LimiteDia] = field(default_factory=list)  # só os modelos com limite por dia indicado


def intervalo(periodo: str, hoje: date) -> tuple[date, date]:
    """O primeiro e o último dia do período (inclusive)."""
    inicio_mes = hoje.replace(day=1)
    if periodo == "Hoje":
        return hoje, hoje
    if periodo == "Últimos 7 dias":
        return hoje - timedelta(days=6), hoje
    if periodo == "Este mês":
        return inicio_mes, hoje
    if periodo == "Mês passado":
        fim = inicio_mes - timedelta(days=1)
        return fim.replace(day=1), fim
    raise ValueError(periodo)


def _dia(texto) -> date | None:
    try:
        return date.fromisoformat(str(texto))
    except ValueError:
        return None


def _int(v) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def _modelos(dia: dict) -> dict[str, dict]:
    m = dia.get("modelos")
    return {str(k): v for k, v in m.items() if isinstance(v, dict)} if isinstance(m, dict) else {}


def _totais(motores: dict[date, dict], exa: dict[date, int], de: date, ate: date, modelo: str | None = None) -> Totais:
    """A soma dos dias de `de` a `ate`; com modelo, só os pedidos desse modelo (sem pesquisas nem Exa)."""
    t = Totais()
    for d, dia in motores.items():
        if not de <= d <= ate:
            continue
        if modelo is None:
            t.pesquisas += _int(dia.get("pesquisas"))
        for nome, m in _modelos(dia).items():
            if modelo is None or nome == modelo:
                t.pedidos += _int(m.get("pedidos"))
                t.falhados += _int(m.get("falhados"))
                t.entrada += _int(m.get("entrada"))
                t.saida += _int(m.get("saida"))
    if modelo is None:
        t.exa = sum(n for d, n in exa.items() if de <= d <= ate)
    return t


def resumir(motores: dict, exa: dict, hoje: date, exa_mes: int = 0, exa_limite: int = 0,
            limites: Iterable[tuple[str, str, int]] = ()) -> ResumoUso:
    """motores: UsoMotores.dias(); exa: UsoDescoberta.dias(). O que estiver estragado conta como zero.
    limites: (rótulo, modelo, pedidos por dia) indicados nas Definições; sem modelo ou com 0, não se mostram."""
    por_dia = {d: v for k, v in motores.items() if (d := _dia(k)) is not None and isinstance(v, dict)}
    exa_dia = {d: _int(v) for k, v in exa.items() if (d := _dia(k)) is not None}
    periodos = {p: _totais(por_dia, exa_dia, *intervalo(p, hoje)) for p in PERIODOS}
    inicio_mes = intervalo("Este mês", hoje)[0]
    nomes = {n for d, dia in por_dia.items() if inicio_mes <= d <= hoje for n in _modelos(dia)}
    modelos = [UsoModelo(n, _totais(por_dia, {}, hoje, hoje, n), _totais(por_dia, {}, inicio_mes, hoje, n))
               for n in nomes]
    modelos.sort(key=lambda u: (-u.mes.pedidos, u.modelo))
    de_hoje = _modelos(por_dia.get(hoje, {}))
    por_limite = [LimiteDia(rotulo, modelo, _int(limite), _int(de_hoje.get(modelo, {}).get("pedidos")))
                  for rotulo, modelo, limite in limites if modelo and _int(limite) > 0]
    return ResumoUso(periodos, modelos, _int(exa_mes), _int(exa_limite), min([*por_dia, *exa_dia], default=None),
                     por_limite)
