"""A avaliação da pesquisa: pedidos com a referência certa conhecida, e quantos a pesquisa acerta.

Os casos estão em avaliacao/avaliacao.csv (vai para o git: só a descrição do material e a referência, nunca clientes nem
preços). Colunas: pedido, referencia_certa (várias separadas por ";", ou "nenhuma"), notas, reservado ("sim" ou "não"),
erradas (as rejeitadas com motivo, "REF | motivo" separadas por ";"; sem código, o link da página).
Os casos reservados não servem para afinar as regras: no relatório só contam em percentagem, sem mostrar os pedidos.

Para cada caso conta-se (REGRAS.md 10.4): a certa em 1.º, a certa nas `avaliacao_top` primeiras, não encontrou, a
rejeitada à frente da certa, e dois erros que têm de ser 0:
- "Igual errado": a 1.ª linha é Igual e não é uma das certas, ou uma linha Igual é uma das erradas do pedido;
- "Certa excluída": a certa está entre os excluídos (Não serve).
A certa em 1.º separa-se em "verificada" (lida na página) e "página não verificada" (o código só no título de uma página
que não se leu: fica Falta confirmar, e bem). Num caso "nenhuma" (não há produto que sirva), um Igual em 1.º é erro. Os
erros dizem a causa: não encontrou, certa excluída, ordem, nível ou leitura da página. As erradas são exemplos do que
não serve: conta-se quantas vezes uma aparece à frente da certa (ou nas primeiras, se a certa não aparece).

Só biblioteca padrão: o script scripts/avaliar.py faz as pesquisas e dá os resultados a avaliar().
"""
from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from ..dominio import parametros
from ..dominio.modelos import IGUAL, MUITO_PARECIDO, NAO_SERVE, nivel

CASOS = Path(__file__).resolve().parents[2] / "avaliacao" / "avaliacao.csv"
COLUNAS = ["pedido", "referencia_certa", "notas", "reservado", "erradas"]
NENHUMA = "nenhuma"


def top() -> int:
    """avaliacao_top (10.4)."""
    return parametros.v().avaliacao_top

# as causas de um erro
NAO_ENCONTROU = "não encontrou"
ORDEM = "ordem"                 # a certa está nos resultados, mas não em 1.º
NIVEL = "nível"                 # um Igual errado, ou a certa em 1.º só como Muito parecido ou como opção
EXCLUIDA = "certa excluída"     # a certa está entre os Não serve
LEITURA = "leitura da página"   # a página do produto certo está nos resultados, mas leu-se outra referência (ou nenhuma)
SEM_RESPOSTA = "sem resposta gravada; corra --atualizar"  # 10.5: não é um erro da pesquisa


@dataclass
class Caso:
    pedido: str
    certas: list[str]           # vazia: "nenhuma" (não há produto que sirva)
    notas: str = ""
    reservado: bool = False
    erradas: dict[str, str] = field(default_factory=dict)  # referência (ou link) rejeitada -> motivo


@dataclass
class Avaliado:
    pedido: str
    reservado: bool
    posicao: int | None         # a posição da certa nas linhas à vista (1 = a primeira), ou None
    igual_errado: bool          # 10.4: tem de ser 0
    causa: str | None           # None: está certo
    verificada: bool = True     # a linha da certa foi lida na página (False: só o código no título)
    errada_a_frente: bool = False  # uma rejeitada com motivo à frente da certa (ou nas primeiras, sem a certa)
    certa_excluida: bool = False   # 10.4: tem de ser 0

    @property
    def certo(self) -> bool:
        return self.causa is None


@dataclass
class Relatorio:
    casos: list[Avaliado] = field(default_factory=list)

    def _de(self, reservados: bool) -> list[Avaliado]:
        return [c for c in self.casos if c.reservado is reservados]

    def contas(self, reservados: bool = False) -> dict:
        cs = self._de(reservados)
        causas: dict[str, int] = {}
        for c in cs:
            if c.causa and c.causa != SEM_RESPOSTA:  # (10.5: não é um erro)
                causas[c.causa] = causas.get(c.causa, 0) + 1
        return {"casos": len(cs), "primeiro": sum(c.posicao == 1 for c in cs),
                "primeiro_verificada": sum(c.posicao == 1 and c.verificada for c in cs),
                "primeiro_nao_verificada": sum(c.posicao == 1 and not c.verificada for c in cs),
                "top5": sum(c.posicao is not None and c.posicao <= top() for c in cs),
                "nao_encontrou": sum(c.causa == NAO_ENCONTROU for c in cs),
                "sem_resposta": sum(c.causa == SEM_RESPOSTA for c in cs),
                "igual_errado": sum(c.igual_errado for c in cs), "certa_excluida": sum(c.certa_excluida for c in cs),
                "errada_a_frente": sum(c.errada_a_frente for c in cs), "causas": causas}

    def estado(self) -> dict:
        """Para guardar (ultima.json) e comparar com a avaliação seguinte."""
        return {c.pedido: {"posicao": c.posicao, "igual_errado": c.igual_errado, "causa": c.causa,
                           "verificada": c.verificada, "errada_a_frente": c.errada_a_frente,
                           "certa_excluida": c.certa_excluida} for c in self.casos}


def norm(ref: str) -> str:
    """ "6EP1333-2BA20" e "6ep1333 2ba20" são a mesma referência."""
    return re.sub(r"[^0-9A-Z]", "", (ref or "").upper())


# ------------------------------------------------------------------ o ficheiro dos casos
def ler_casos(caminho: Path = CASOS) -> list[Caso]:
    if not caminho.exists():
        return []
    out = []
    with caminho.open(encoding="utf-8", newline="") as f:
        for linha in csv.DictReader(f):
            pedido = (linha.get("pedido") or "").strip()
            if not pedido or pedido.startswith("#"):
                continue
            refs = [x.strip() for x in (linha.get("referencia_certa") or "").split(";") if x.strip()]
            erradas = {}
            for x in (linha.get("erradas") or "").split(";"):
                ref, _, motivo = x.partition("|")
                if ref.strip():
                    erradas[ref.strip()] = motivo.strip()
            out.append(Caso(pedido, [] if [r.lower() for r in refs] == [NENHUMA] else refs,
                            (linha.get("notas") or "").strip(),
                            (linha.get("reservado") or "").strip().lower() in ("sim", "s", "yes", "true", "1"),
                            erradas))
    return out


def gravar_casos(casos: Iterable[Caso], caminho: Path = CASOS) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUNAS)
        for c in casos:
            w.writerow([c.pedido, ";".join(c.certas) or NENHUMA, c.notas, "sim" if c.reservado else "não",
                        ";".join(f"{r} | {m}" if m else r for r, m in c.erradas.items())])


def juntar_caso(pedido: str, referencia: str, caminho: Path = CASOS, notas: str = "",
                reservado: bool = False) -> str:
    """Junta um caso (menu da tabela: "Juntar à avaliação"). Um pedido que já lá está ganha mais uma referência certa.
    Devolve o que aconteceu, para mostrar."""
    pedido, referencia = " ".join(pedido.split()), referencia.strip()
    casos = ler_casos(caminho)
    for c in casos:
        if c.pedido.lower() == pedido.lower():
            if norm(referencia) in {norm(x) for x in c.certas}:
                return f"Já está na avaliação: {pedido} -> {referencia}."
            c.certas.append(referencia)
            gravar_casos(casos, caminho)
            return f"Mais uma referência certa para \"{pedido}\": {referencia}."
    casos.append(Caso(pedido, [referencia], notas, reservado))
    gravar_casos(casos, caminho)
    return f"Juntado à avaliação: {pedido} -> {referencia}."


def juntar_errada(pedido: str, referencia: str, motivo: str, caminho: Path = CASOS) -> str | None:
    """Uma rejeição com motivo (menu da tabela: "Rejeitar") entra como errada no caso deste pedido, se o pedido já está
    na avaliação (foi lá posto com "Juntar à avaliação"). Os outros pedidos não vão para o ficheiro (vai para o git).
    referencia: o código ou, sem ele, o link. Devolve o que aconteceu, ou None se o pedido não está na avaliação."""
    pedido, referencia = " ".join(pedido.split()), referencia.strip()
    casos = ler_casos(caminho)
    caso = next((c for c in casos if c.pedido.lower() == pedido.lower()), None)
    if caso is None or not referencia:
        return None
    if norm(referencia) in {norm(x) for x in caso.certas}:
        return f"Não se juntou como errada: {referencia} é uma das certas de \"{pedido}\"."
    caso.erradas = {r: m for r, m in caso.erradas.items() if norm(r) != norm(referencia)}
    caso.erradas[referencia] = " ".join((motivo or "").replace(";", ",").replace("|", "/").split())
    gravar_casos(casos, caminho)
    return f"Juntada à avaliação como errada ({motivo}): {referencia}."


def _chave(r: dict) -> str:
    """O que identifica uma linha: o código ou, sem ele, o link."""
    ref = r.get("referencia") or ""
    return norm(ref if ref and ref != "não encontrado" else r.get("link") or "")


# ------------------------------------------------------------------ avaliar
def _excluida(r: dict) -> bool:
    return bool(r.get("excluido")) or nivel(r.get("confianca")) == NAO_SERVE


def avaliar_caso(caso: Caso, resultados: list[dict]) -> Avaliado:
    """resultados: as linhas da pesquisa, pela ordem em que aparecem (os Não serve também: contam para "Certa
    excluída", mas não para a posição)."""
    certas = {norm(x) for x in caso.certas}
    erradas = {norm(x) for x in caso.erradas}
    todas = [r for r in resultados if r.get("referencia") or r.get("link")]
    excluidas = [r for r in todas if _excluida(r)]
    linhas = [r for r in todas if not _excluida(r)]
    com_ref = [r for r in linhas if r.get("referencia") and r["referencia"] != "não encontrado"]
    posicao = next((i for i, r in enumerate(com_ref, 1) if norm(r["referencia"]) in certas), None)
    # Igual errado: a 1.ª linha é Igual e não é uma certa, ou uma linha Igual é uma das erradas (10.4)
    igual_errado = bool(com_ref) and nivel(com_ref[0].get("confianca")) == IGUAL and norm(com_ref[0]["referencia"]) \
        not in certas
    igual_errado = igual_errado or any(nivel(r.get("confianca")) == IGUAL and _chave(r) in erradas for r in linhas)
    certa_excluida = bool(certas) and posicao is None and any(_chave(r) in certas for r in excluidas)
    if not certas:  # "nenhuma": só se erra com um Igual
        return Avaliado(caso.pedido, caso.reservado, None, igual_errado, NIVEL if igual_errado else None,
                        errada_a_frente=any(_chave(r) in erradas for r in linhas[:top()]))
    verificada = posicao is None or com_ref[posicao - 1].get("verificado") is not False
    if erradas:  # pela ordem das linhas (as sem código também, pelo link)
        chaves = [_chave(r) for r in linhas]
        ate = next((i for i, k in enumerate(chaves) if k in certas), top())
        a_frente = any(k in erradas for k in chaves[:ate])
    else:
        a_frente = False
    if certa_excluida:
        causa = EXCLUIDA
    elif posicao is None:
        pagina_certa = any(norm(r.get("referencia") or "") not in certas
                           and any(c in norm(r.get("link") or "") or c in norm(r.get("descricao") or "")
                                   for c in certas) for r in linhas)
        causa = LEITURA if pagina_certa else NAO_ENCONTROU
    elif igual_errado or (posicao == 1 and verificada and (nivel(com_ref[0].get("confianca")) == MUITO_PARECIDO
                                                           or com_ref[0].get("opcao"))):
        causa = NIVEL  # (uma página que não se leu fica Falta confirmar, e bem: não é erro de nível)
    elif posicao > 1:
        causa = ORDEM
    else:
        causa = None
    return Avaliado(caso.pedido, caso.reservado, posicao, igual_errado, causa, verificada, a_frente, certa_excluida)


def avaliar(casos: list[Caso], pesquisar: Callable[[str], list[dict]],
            avisar: Callable[[str], None] = lambda m: None, sem_resposta: Callable[[], int] = lambda: 0) -> Relatorio:
    """pesquisar(pedido) -> as linhas da tabela. Um caso que falha conta como "não encontrou" e não para os outros.
    sem_resposta() -> quantos pedidos à rede não tinham resposta gravada até agora: um caso em que esse número sobe fica
    "sem resposta gravada; corra --atualizar", e não conta como "não encontrou" nem como "piorou" (10.5)."""
    rel = Relatorio()
    for caso in casos:
        antes = sem_resposta()
        try:
            linhas = pesquisar(caso.pedido)
        except Exception as e:  # noqa: BLE001
            avisar(f"Falhou: {caso.pedido if not caso.reservado else '(reservado)'}: {type(e).__name__}: {e}")
            linhas = []
        if sem_resposta() > antes:
            rel.casos.append(Avaliado(caso.pedido, caso.reservado, None, False, SEM_RESPOSTA, verificada=False))
        else:
            rel.casos.append(avaliar_caso(caso, linhas))
    return rel


# ------------------------------------------------------------------ comparar e mostrar
def _pontos(e: dict) -> int:
    """Quanto melhor, mais: certo > a certa em 1.º com outro erro > no top 5 > mais abaixo > não está."""
    menos = 10 if e.get("errada_a_frente") else 0  # uma rejeitada à frente da certa
    errado = e.get("igual_errado", e.get("errado_com_confianca"))  # (os estados guardados antes da versão 3)
    if e.get("causa") is None:
        return ((100 if e.get("verificada", True) else 80) if not errado else 50) - menos
    p = e.get("posicao")
    base = 60 if p == 1 else 40 - min(p, 20) if p else 0
    return base - (30 if errado else 0) - (30 if e.get("certa_excluida") else 0) - menos


def comparar(atual: dict, anterior: dict | None) -> dict[str, list[str]]:
    """{"melhorou": [...], "piorou": [...]} pelos estados (Relatorio.estado) de duas avaliações. Casos novos não contam."""
    out: dict[str, list[str]] = {"melhorou": [], "piorou": []}
    for pedido, e in atual.items():
        antes = (anterior or {}).get(pedido)
        if antes is None or SEM_RESPOSTA in (e.get("causa"), antes.get("causa")):  # 10.5: sem resposta não piora
            continue
        d = _pontos(e) - _pontos(antes)
        if d:
            out["melhorou" if d > 0 else "piorou"].append(pedido)
    return out


def ler_estado(caminho: Path) -> dict | None:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def guardar_estado(estado: dict, caminho: Path) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")


def _pct(n: int, total: int) -> str:
    return f"{100 * n / total:.0f}%" if total else "-"


def texto(rel: Relatorio, anterior: dict | None = None) -> str:
    """O relatório para o terminal. Dos casos reservados, só as percentagens (nunca os pedidos)."""
    c = rel.contas()
    linhas = [f"Casos: {c['casos']}",
              f"  certa em 1.º: {c['primeiro']} ({_pct(c['primeiro'], c['casos'])})",
              f"    certa e verificada: {c['primeiro_verificada']} ({_pct(c['primeiro_verificada'], c['casos'])})",
              f"    encontrada, página não verificada: {c['primeiro_nao_verificada']} "
              f"({_pct(c['primeiro_nao_verificada'], c['casos'])})",
              f"  certa nas {top()} primeiras: {c['top5']} ({_pct(c['top5'], c['casos'])})",
              f"  não encontrou: {c['nao_encontrou']}",
              *([f"  {SEM_RESPOSTA}: {c['sem_resposta']}"] if c["sem_resposta"] else []),
              f"  rejeitada à frente da certa: {c['errada_a_frente']}",
              f"  Igual errado: {c['igual_errado']}" + ("  (tem de ser 0)" if c["igual_errado"] else ""),
              f"  Certa excluída: {c['certa_excluida']}" + ("  (tem de ser 0)" if c["certa_excluida"] else "")]
    if c["causas"]:
        linhas.append("Erros por causa: " + ", ".join(f"{k} {v}" for k, v in sorted(c["causas"].items())))
    for a in rel.casos:
        if not a.reservado and a.causa == SEM_RESPOSTA:
            linhas.append(f"  [{SEM_RESPOSTA}] {a.pedido}")
        elif not a.reservado and not a.certo:
            onde = f"em {a.posicao}.º" if a.posicao else "não está"
            linhas.append(f"  [{a.causa}] {a.pedido} (a certa {onde}"
                          + ("; Igual errado" if a.igual_errado else "")
                          + ("; rejeitada à frente" if a.errada_a_frente else "") + ")")
        elif not a.reservado and a.errada_a_frente:
            linhas.append(f"  [rejeitada à frente] {a.pedido}")
    r = rel.contas(reservados=True)
    if r["casos"]:
        linhas.append(f"Reservados: {r['casos']} casos; certa em 1.º {_pct(r['primeiro'], r['casos'])} (verificada "
                      f"{_pct(r['primeiro_verificada'], r['casos'])}), nas {top()} "
                      f"primeiras {_pct(r['top5'], r['casos'])}, Igual errado "
                      f"{_pct(r['igual_errado'], r['casos'])}, Certa excluída {_pct(r['certa_excluida'], r['casos'])}")
    if anterior is not None:
        reservados = {a.pedido for a in rel.casos if a.reservado}
        mudou = comparar(rel.estado(), anterior)
        for k in ("melhorou", "piorou"):
            vis = [p for p in mudou[k] if p not in reservados]
            n_res = len(mudou[k]) - len(vis)
            if mudou[k]:
                linhas.append(f"{k.capitalize()} desde a última avaliação: {len(mudou[k])}"
                              + (f" ({n_res} reservados)" if n_res else "")
                              + "".join(f"\n  {p}" for p in vis))
        if not mudou["melhorou"] and not mudou["piorou"]:
            linhas.append("Igual à última avaliação.")
    return "\n".join(linhas)


# ------------------------------------------------------------------ comparar os modos (só lojas, só Exa, as duas)
LOJAS, EXA, AMBAS = "lojas", "exa", "ambas"
MODOS = (LOJAS, EXA, AMBAS)
HOST_EXA = "api.exa.ai"


@dataclass
class Gasto:
    """O que um modo pediu: pesquisas da Exa (as da rede gastam créditos) e pedidos aos sites (lojas e fabricantes)."""
    exa: int = 0
    exa_rede: int = 0
    sites: int = 0

    @classmethod
    def de(cls, por_host: dict[str, int], por_host_rede: dict[str, int]) -> "Gasto":
        return cls(por_host.get(HOST_EXA, 0), por_host_rede.get(HOST_EXA, 0),
                   sum(n for h, n in por_host.items() if h != HOST_EXA))


def tabela_modos(resultados: dict[str, tuple[Relatorio, Gasto]]) -> str:
    """Uma linha por modo, com os acertos (sem os reservados) e o que gastou. Para decidir com números se compensa
    pesquisar só nas lojas, só na Exa ou nas duas."""
    cab = ["Modo", "Certa 1.º", "Verificada", f"Top {top()}", "Não encontrou", "Igual errado", "Certa excluída",
           "Rejeitada à frente", "Pesquisas Exa", "Pedidos aos sites"]
    linhas = [cab]
    for modo, (rel, g) in resultados.items():
        c = rel.contas()
        linhas.append([modo, f"{c['primeiro']}/{c['casos']}", str(c["primeiro_verificada"]), str(c["top5"]),
                       str(c["nao_encontrou"]), str(c["igual_errado"]), str(c["certa_excluida"]),
                       str(c["errada_a_frente"]),
                       f"{g.exa} ({g.exa_rede} da rede)" if g.exa_rede else str(g.exa), str(g.sites)])
    larg = [max(len(l[i]) for l in linhas) for i in range(len(cab))]
    return "\n".join("  ".join(v.ljust(larg[i]) for i, v in enumerate(l)).rstrip() for l in linhas)
