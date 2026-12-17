"""A página Uso das Definições: os pedidos aos motores (com os tokens) e as pesquisas na Web (Exa), por período.

Conta-se neste computador, por dia, desde que há esta contagem: serve de referência. Os limites reais são os da conta de
cada serviço (ex: pedidos por dia no plano gratuito do Gemini; pesquisas por mês na Exa).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable

PERIODOS = ("Hoje", "Últimos 7 dias", "Este mês", "Mês passado")
PERTO_DO_LIMITE = 0.8  # a partir desta parte do limite por dia, o aviso da página Uso fica amarelo
DIAS_SOBRECARGA = 30   # as sobrecargas por hora contam-se nos últimos 30 dias
MIN_PEDIDOS_FAIXA = 5  # com menos pedidos numa faixa de horas, a percentagem não diz nada
RECENTE = timedelta(hours=1)  # "sobrecarregado agora": as sobrecargas desta hora e da anterior
MIN_RECENTES = 2      # com menos pedidos recentes, não se diz que está sobrecarregado
FAIXAS = tuple((h, h + 4) for h in range(0, 24, 4))  # 00-04, 04-08, ... (horas deste computador)


def _domingo(ano: int, mes: int, n: int) -> date:
    """O n-ésimo domingo do mês."""
    d = date(ano, mes, 1)
    return d + timedelta(days=(6 - d.weekday()) % 7 + 7 * (n - 1))


def hora_da_california(utc: datetime) -> datetime:
    """A hora de Los Angeles (sem a base de dados dos fusos, que o Windows não traz): -8 h, ou -7 h com a hora de
    verão, do 2.º domingo de março às 2:00 até ao 1.º domingo de novembro às 2:00."""
    utc = utc.astimezone(timezone.utc)
    inicio = datetime.combine(_domingo(utc.year, 3, 2), datetime.min.time(), timezone.utc) + timedelta(hours=10)
    fim = datetime.combine(_domingo(utc.year, 11, 1), datetime.min.time(), timezone.utc) + timedelta(hours=9)
    return (utc + timedelta(hours=-7 if inicio <= utc < fim else -8)).replace(tzinfo=None)


def dia_do_servico(utc: datetime) -> date:
    """O dia que conta para o limite por dia do Gemini: repõe-se à meia-noite da Califórnia."""
    return hora_da_california(utc).date()


def proxima_reposicao(utc: datetime) -> datetime:
    """Quando o limite por dia se repõe a seguir (em UTC): a próxima meia-noite da Califórnia."""
    utc = utc.astimezone(timezone.utc)
    la = hora_da_california(utc)
    meia_noite = datetime.combine(la.date() + timedelta(days=1), datetime.min.time())
    return utc + (meia_noite - la)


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

    @property
    def faltam(self) -> int:
        return max(0, self.limite - self.usados)


@dataclass
class Faixa:
    """Uma faixa de horas (deste computador) nos últimos DIAS_SOBRECARGA dias: os pedidos e quantos deram sobrecarga."""
    de: int
    ate: int
    pedidos: int = 0
    sobrecarga: int = 0

    @property
    def parte(self) -> float | None:
        """A parte dos pedidos com sobrecarga (None: poucos pedidos para dizer alguma coisa)."""
        return self.sobrecarga / self.pedidos if self.pedidos >= MIN_PEDIDOS_FAIXA else None


@dataclass
class ResumoUso:
    periodos: dict[str, Totais] = field(default_factory=dict)  # pela ordem de PERIODOS
    modelos: list[UsoModelo] = field(default_factory=list)     # os mais usados este mês primeiro
    exa_mes: int = 0         # pesquisas na Exa este mês: o contador do limite (conta desde o início do mês)
    exa_limite: int = 0
    desde: date | None = None  # o primeiro dia contado (None: ainda nada)
    limites: list[LimiteDia] = field(default_factory=list)  # só os modelos com limite por dia indicado
    repoe: datetime | None = None  # quando o limite por dia se repõe, na hora deste computador
    faixas: list[Faixa] = field(default_factory=list)  # pedidos e sobrecargas por faixa de horas
    recentes: dict[str, tuple[int, int]] = field(default_factory=dict)  # modelo -> (pedidos, sobrecargas) há pouco

    def limite(self, modelo: str) -> LimiteDia | None:
        return next((x for x in self.limites if x.modelo == modelo), None)

    @property
    def exa_parte(self) -> float:
        """A parte do limite do mês da Exa já gasta (0 a 1)."""
        return min(1.0, self.exa_mes / self.exa_limite) if self.exa_limite > 0 else 0.0

    def melhor_faixa(self) -> Faixa | None:
        """A faixa com menos sobrecargas (das que têm pedidos que cheguem); None se nenhuma os tem."""
        boas = [f for f in self.faixas if f.parte is not None]
        return min(boas, key=lambda f: (f.parte, -f.pedidos)) if boas else None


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


def _hora(texto) -> datetime | None:
    try:
        return datetime.strptime(str(texto), "%Y-%m-%dT%HZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _local(utc: datetime) -> datetime:
    return utc.astimezone()


def resumir(motores: dict, exa: dict, hoje: date, exa_mes: int = 0, exa_limite: int = 0,
            limites: Iterable[tuple[str, str, int]] = (), horas: dict | None = None, agora: datetime | None = None,
            local: Callable[[datetime], datetime] = _local) -> ResumoUso:
    """motores: UsoMotores.dias(); exa: UsoDescoberta.dias(). O que estiver estragado conta como zero.
    limites: (rótulo, modelo, pedidos por dia) indicados nas Definições; sem modelo ou com 0, não se mostram.
    horas: UsoMotores.horas(), com elas os pedidos de hoje contam-se como o serviço os conta (o dia da Califórnia) e
    vêem-se as sobrecargas por faixa de horas. agora: em UTC. local: passa uma hora UTC para a deste computador."""
    por_dia = {d: v for k, v in motores.items() if (d := _dia(k)) is not None and isinstance(v, dict)}
    exa_dia = {d: _int(v) for k, v in exa.items() if (d := _dia(k)) is not None}
    periodos = {p: _totais(por_dia, exa_dia, *intervalo(p, hoje)) for p in PERIODOS}
    inicio_mes = intervalo("Este mês", hoje)[0]
    nomes = {n for d, dia in por_dia.items() if inicio_mes <= d <= hoje for n in _modelos(dia)}
    modelos = [UsoModelo(n, _totais(por_dia, {}, hoje, hoje, n), _totais(por_dia, {}, inicio_mes, hoje, n))
               for n in nomes]
    modelos.sort(key=lambda u: (-u.mes.pedidos, u.modelo))
    de_hoje = _modelos(por_dia.get(hoje, {}))
    por_hora = {h: v for k, v in (horas or {}).items() if (h := _hora(k)) is not None and isinstance(v, dict)}
    agora = agora or datetime.now(timezone.utc)
    dia_servico = dia_do_servico(agora)
    no_servico = [m for h, v in por_hora.items() if dia_do_servico(h) == dia_servico for m in _modelos({"modelos": v}).items()]

    def usados(modelo: str) -> int:
        if por_hora:  # o dia do serviço (da Califórnia)
            return sum(_int(m.get("pedidos")) for n, m in no_servico if n == modelo)
        return _int(de_hoje.get(modelo, {}).get("pedidos"))  # contagens de antes de haver horas: o dia daqui

    por_limite = [LimiteDia(rotulo, modelo, _int(limite), usados(modelo))
                  for rotulo, modelo, limite in limites if modelo and _int(limite) > 0]
    faixas = [Faixa(de, ate) for de, ate in FAIXAS]
    for h, v in por_hora.items():
        if agora - h > timedelta(days=DIAS_SOBRECARGA):
            continue
        f = faixas[local(h).hour // 4]
        for m in _modelos({"modelos": v}).values():
            f.pedidos += _int(m.get("pedidos"))
            f.sobrecarga += _int(m.get("sobrecarga"))
    recentes: dict[str, tuple[int, int]] = {}
    for h, v in por_hora.items():
        if agora - h <= RECENTE:
            for n, m in _modelos({"modelos": v}).items():
                a, b = recentes.get(n, (0, 0))
                recentes[n] = (a + _int(m.get("pedidos")), b + _int(m.get("sobrecarga")))
    repoe = local(proxima_reposicao(agora)) if por_limite else None
    return ResumoUso(periodos, modelos, _int(exa_mes), _int(exa_limite), min([*por_dia, *exa_dia], default=None),
                     por_limite, repoe, faixas, recentes)


@dataclass
class EstadoMotor:
    """O que a barra de cima diz do motor: a etiqueta, se é aviso, a dica e quantos pedidos faltam hoje."""
    texto: str
    aviso: bool
    dica: str = ""
    contagem: str = ""


def estado_do_motor(r: ResumoUso, modelo: str, pausado: bool) -> EstadoMotor:
    """pausado: a pesquisa deixou o motor de lado por uns minutos (estava sobrecarregado)."""
    lim = r.limite(modelo)
    repoe = f"Repõe às {r.repoe:%H:%M}." if r.repoe else ""
    melhor = r.melhor_faixa()
    extra = " ".join(x for x in (repoe, melhor and f"Menos sobrecargas entre as {melhor.de:02d}h e as "
                                                  f"{melhor.ate:02d}h.") if x)
    contagem = f"Faltam {lim.faltam} de {lim.limite}" if lim else ""
    pedidos, sobrecarga = r.recentes.get(modelo, (0, 0))
    if pausado:
        return EstadoMotor("Sobrecarregado", True, "O serviço não está a dar conta: as pesquisas seguem sem motor "
                           "durante uns minutos. " + extra, contagem)
    if lim and lim.atingido:
        return EstadoMotor("Limite do dia", True, f"Chegou aos {lim.limite} pedidos de hoje. " + extra, contagem)
    if pedidos >= MIN_RECENTES and 2 * sobrecarga >= pedidos:
        return EstadoMotor("Sobrecarregado", True, f"Na última hora, {sobrecarga} de {pedidos} pedidos não tiveram "
                           "resposta por o serviço estar sobrecarregado. " + extra, contagem)
    return EstadoMotor("Pronto", False, extra, contagem)
