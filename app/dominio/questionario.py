"""Perguntas antes de pesquisar, feitas pelo motor: o que se entende do pedido e o que falta perguntar.

O motor devolve, num só pedido, o material (como as lojas o escrevem), o que o pedido já diz e as perguntas que faltam,
cada uma com opções. O programa valida tudo (nada de opções vazias, repetidas ou compridas demais), acrescenta sempre
"Não sei" e "Outro", pergunta a quantidade no fim e escreve o texto a pesquisar. Cada medida entra com o nome dela
("diâmetro 32 mm", "curso 100 mm"), para a verificação saber o que é cada número.

A qualificação do pedido (9.8 a 9.11): nada do que se escreveu se perde no texto do motor; o que o motor dá como sabido
e o pedido não diz pergunta-se; antes de pesquisar mostra-se como se vai comparar cada característica; um número
escrito em "Outro" leva a unidade das opções.

  GuiaoMotor.atual() -> Pergunta (a responder), AEspera (falta perguntar ao motor) ou Resumo (pronto a pesquisar)
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from itertools import product

from .caracteristicas import (comparar, CONFERE, corrigir, falta_ou_contraria, ficha_do_pedido, marcas_em,
                              POR_CONFIRMAR, SEP_AFINAR, tem_o_que_comparar, tem_o_tipo)
from .texto import codigo_no_pedido, sem_acentos
from .tipos import tipo_do_pedido
from . import parametros

NAO_SEI, OUTRO = "Não sei", "Outro"
TIPOS = ("Automação", "Elétrico", "Mecânico", "Pneumático")
QUANTIDADES = ("1", "2", "5", "10")
MAX_OPCOES = 12


# ====================================================================================================== perguntas
@dataclass
class Pergunta:
    chave: str                 # identifica a pergunta (o nome da característica, "tipo", "quantidade"...)
    texto: str
    opcoes: list[str] = field(default_factory=list)
    varias: bool = False       # pode escolher mais do que uma (cada uma dá uma pesquisa)
    nao_sei: bool = True
    outro: bool = True
    dica: str = ""             # o que escrever na caixa quando se carrega em "Outro" (ou numa pergunta aberta)
    prefixo: str = ""          # o que se escreve antes do valor no texto pesquisado (ex: "diâmetro")
    decisiva: bool = False     # sem esta resposta as outras perguntas podem não servir (ex: que material é)

    @property
    def aberta(self) -> bool:
        """Só se responde a escrever."""
        return not self.opcoes


@dataclass
class Resumo:
    pesquisas: list[str]
    quantidade: float | None

    @property
    def demais(self) -> bool:
        return len(self.pesquisas) > parametros.v().pesquisas_max  # 9.5

    def itens(self) -> list[dict]:
        return [{"descricao": p, "quantidade": self.quantidade} for p in self.pesquisas]

    def ficha(self) -> str:
        """9.10: como se vai comparar o que se pesquisa ("" sem pesquisas)."""
        return texto_da_ficha(self.pesquisas)


SO_O_TIPO = "Só com o tipo de material, os resultados ficam Falta confirmar: acrescente medidas, a marca ou o modelo."
SO_A_MARCA = "Só com o tipo e a marca, os resultados ficam Falta confirmar: acrescente medidas ou o modelo."


def texto_da_ficha(pesquisas: list[str]) -> str:
    """9.10: "Vai comparar:", o tipo de material (se a app o conhece, 3.18), o código e uma linha por grupo da ficha do
    pedido (fixa, mínima, flexível, números sem unidade). Sem nada que se compare além da marca, diz que os resultados
    ficam Falta confirmar (4.2) e o que acrescentar."""
    pesquisas = [p for p in pesquisas if p and p.strip()]
    if not pesquisas:
        return ""
    tipos = list(dict.fromkeys(t.nome for p in pesquisas if (t := tipo_do_pedido(p)) is not None))
    codigos = list(dict.fromkeys(c for p in pesquisas if (c := codigo_no_pedido(p))))
    ficha = ficha_do_pedido(pesquisas)
    linhas = ["Vai comparar:"]
    if tipos:
        linhas.append(f"Tipo de material: {' ou '.join(tipos)}.")
    if codigos:
        linhas.append(f"Código: {' ou '.join(codigos)}.")
    linhas += [f"{grupo}: {', '.join(itens)}." for grupo, itens in ficha]
    if not codigos and not any(tem_o_que_comparar(p) for p in pesquisas):
        linhas.append(SO_A_MARCA if ficha else SO_O_TIPO)
    return "\n".join(linhas)


@dataclass
class AEspera:
    """Falta perguntar ao motor: contexto é o que se lhe manda."""
    contexto: dict


def numero(texto: str) -> float | None:
    m = re.search(r"\d+(?:[.,]\d+)?", texto or "")
    return float(m.group(0).replace(",", ".")) if m else None


def pergunta_do_tipo() -> Pergunta:
    return Pergunta("tipo", "Que tipo de material procura?", list(TIPOS), dica="Escreva o tipo de material ou o que procura")


def pergunta_da_quantidade() -> Pergunta:
    return Pergunta("quantidade", "Quantas unidades?", list(QUANTIDADES), dica="Escreva a quantidade")


# ====================================================================================================== o motor
QUESTIONARIO_SCHEMA = {
    "type": "object",
    "properties": {
        "material": {"type": "string"},
        "sabido": {"type": "array", "items": {"type": "object", "properties": {
            "nome": {"type": "string"}, "prefixo": {"type": "string"}, "valor": {"type": "string"}},
            "required": ["nome", "valor"]}},
        "perguntas": {"type": "array", "items": {"type": "object", "properties": {
            "nome": {"type": "string"}, "pergunta": {"type": "string"}, "prefixo": {"type": "string"},
            "opcoes": {"type": "array", "items": {"type": "string"}}, "varias": {"type": "boolean"},
            "decisiva": {"type": "boolean"}},
            "required": ["nome", "pergunta", "opcoes"]}},
    },
    "required": ["material", "perguntas"],
}


@dataclass
class Questionario:
    material: str                                   # como as lojas o escrevem, ex: "cilindro pneumático"
    sabido: list[tuple[str, str, str]]              # (nome, prefixo, valor) que o pedido já diz
    perguntas: list[Pergunta]


def _limpo(v, maximo: int) -> str:
    """Uma linha, sem travessões (estilo dos textos), cortada no máximo."""
    s = " ".join(str(v or "").replace("—", "-").replace("–", "-").split())
    return s[:maximo].strip()


def _chave(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


_SO_O_PROGRAMA = {"nao sei", "não sei", "outro", "outra", "outros", "qualquer", "indiferente", "outra marca"}
_QUANTIDADE = re.compile(r"quantidade|unidades|quantas", re.I)
_E_MARCA = re.compile(r"\b(?:marca|fabricante)")


def ler_questionario(data: dict) -> Questionario:
    """Valida o que o motor devolveu. ValueError se não servir (sem material nem perguntas)."""
    if not isinstance(data, dict):
        raise ValueError("resposta sem objeto")
    material = _limpo(data.get("material"), 60)
    sabido, vistos = [], set()
    for s in data.get("sabido") or []:
        if not isinstance(s, dict):
            continue
        nome, valor = _limpo(s.get("nome"), 40), _limpo(s.get("valor"), 40)
        if nome and valor and valor.lower() not in _SO_O_PROGRAMA and _chave(nome) not in vistos:
            vistos.add(_chave(nome))
            sabido.append((nome, _limpo(s.get("prefixo"), 25), valor))
    perguntas = []
    for p in data.get("perguntas") or []:
        if not isinstance(p, dict):
            continue
        nome, texto = _limpo(p.get("nome"), 40), _limpo(p.get("pergunta"), 140)
        if not nome or not texto or _chave(nome) in vistos or _QUANTIDADE.search(nome):
            continue  # a quantidade pergunta-a o programa, no fim
        opcoes, chaves = [], set()
        for o in p.get("opcoes") or []:
            o = _limpo(o, 40)
            if o and _chave(o) not in chaves and o.lower() not in _SO_O_PROGRAMA:
                chaves.add(_chave(o))
                opcoes.append(o)
        if not opcoes:
            continue
        vistos.add(_chave(nome))
        perguntas.append(Pergunta(nome, texto, opcoes[:MAX_OPCOES], varias=bool(p.get("varias")),
                                  dica=f"Escreva {nome.lower()}", prefixo=_limpo(p.get("prefixo"), 25),
                                  decisiva=bool(p.get("decisiva"))))
        if len(perguntas) == parametros.v().perguntas_max:  # 9.2
            break
    if not material and not perguntas:
        raise ValueError("resposta sem material nem perguntas")
    return Questionario(material, sabido, perguntas)


def dados_do_questionario(q: Questionario) -> dict:
    """O questionário no formato em que o motor o devolve (para o guardar e o voltar a ler com ler_questionario)."""
    return {"material": q.material,
            "sabido": [{"nome": n, "prefixo": pre, "valor": v} for n, pre, v in q.sabido],
            "perguntas": [{"nome": p.chave, "pergunta": p.texto, "prefixo": p.prefixo, "opcoes": list(p.opcoes),
                           "varias": p.varias, "decisiva": p.decisiva} for p in q.perguntas]}


_LIGACAO = frozenset(("para", "p", "de", "do", "da", "dos", "das", "com", "o", "a", "os", "as", "um", "uma", "e", "em",
                      "no", "na", "nos", "nas"))


def chave_do_pedido(texto: str) -> str:
    """9.7: o mesmo pedido dá a mesma chave, sem contar maiúsculas, acentos, pontuação, a ordem nem as palavras de
    ligação ("Caixa para Raspberry Pi 5" = "caixa raspberry pi 5"). "" se não houver palavras."""
    palavras = re.findall(r"[a-z0-9]+(?:[./][a-z0-9]+)*", _sem(texto))
    return " ".join(sorted({w for w in palavras if w not in _LIGACAO}))


def _sem(s: str) -> str:
    """Para comparar: minúsculas, sem acentos nem pontuação ("Festo," -> "festo"; "2,5 mm2" -> "2.5 mm2")."""
    s = re.sub(r"(?<=\d),(?=\d)", ".", sem_acentos(s or ""))
    return " ".join(re.sub(r"[^a-z0-9/.]+|(?<!\d)\.|\.(?!\d)", " ", s).split())


_UNIDADES = r"(?:mm2|mm|cm|m|bar|kw|w|v\s*(?:dc|ac)?|vdc|vac|a|ma|hz|kg|n|nm|pol)"


def ja_no_pedido(p: Pergunta, texto: str) -> str | None:
    """O valor que o pedido já dá a esta pergunta (não se pergunta outra vez), ou None:
    - uma das opções escrita no pedido ("Festo", "duplo efeito", "PNP"); uma opção com números só conta com o nome da
      medida antes ("diâmetro 32 mm"), para o "32" do curso não responder ao diâmetro;
    - o nome da medida seguido de um número ("diâmetro 32", "curso de 100 mm");
    - numa pergunta sobre a marca, uma marca conhecida escrita no pedido."""
    t = f" {_sem(texto)} "
    if not t.strip():
        return None
    nomes = [n for n in dict.fromkeys((_sem(p.prefixo), _sem(p.chave))) if n]
    for o in p.opcoes:
        k = _sem(o)
        if not k:
            continue
        if re.search(r"\d", k):
            if any(re.search(rf"\b{re.escape(n)}\s*(?:de\s+)?{re.escape(k)}(?![\w.])", t) for n in nomes):
                return o
        elif f" {k} " in t:
            return o
    for n in nomes:
        m = re.search(rf"\b{re.escape(n)}\s*(?:de\s+|:\s*|=\s*)?(\d+(?:\.\d+)?(?:\s*{_UNIDADES}(?![\w.]))?)", t)
        if m:
            return m.group(1).replace(".", ",") if "," in (texto or "") else m.group(1)
    if re.search(r"\b(?:marca|fabricante)", _sem(p.chave) + " " + _sem(p.texto)):
        for marca in marcas_em(texto):
            escrita = re.search(rf"(?i)(?<![\w]){re.escape(marca)}\w*", texto or "")
            return escrita.group(0) if escrita else marca
    return None


def _com_prefixo(prefixo: str, valor: str) -> str:
    """"diâmetro" + "32 mm" -> "diâmetro 32 mm" (sem repetir se o valor já o diz)."""
    if not prefixo or _chave(valor).startswith(_chave(prefixo)):
        return valor
    return f"{prefixo} {valor}"


def _compacto(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _sem(s))


def escrito_no_texto(valor: str, texto: str) -> bool:
    """O valor está escrito no texto, sem contar maiúsculas, acentos, espaços nem pontuação ("Raspberry Pi 5" está em
    "Caixa Raspberry Pi5"). Um valor com menos de 4 letras e algarismos tem de ser uma palavra inteira ("C" não está
    em "caixa")."""
    v = _compacto(valor)
    if len(v) >= 4:
        return v in _compacto(texto)
    return bool(v) and f" {_sem(valor)} " in f" {_sem(texto)} "


def _medidas_do_valor(prefixo: str, valor: str, texto: str) -> list:
    """As características de um valor ("diâmetro 32 mm") no texto do pedido. O valor sozinho não é um material: a linha
    do tipo por confirmar ("o que é: diâmetro", 3.18) não conta."""
    return [m for m in comparar(_com_prefixo(prefixo, valor), texto).medidas
            if not (m[0] == "o que é" and m[3] == POR_CONFIRMAR)]


def dito_no_pedido(prefixo: str, valor: str, texto: str) -> bool | None:
    """9.9: o que o motor dá como já sabido está no que a pessoa disse (texto)? True: diz; False: não diz; None: diz
    outra coisa. Vale escrito tal e qual ou lido pelas regras como a comparação o lê (3.1: "diâmetro 32 mm" está em
    "cil festo 32x100")."""
    if escrito_no_texto(valor, texto):
        return True
    medidas = _medidas_do_valor(prefixo, valor, texto)
    if any(m[3] not in (CONFERE, POR_CONFIRMAR) for m in medidas):
        return None
    return bool(medidas) and all(m[3] == CONFERE for m in medidas)


def pergunta_de_confirmar(nome: str, prefixo: str, valor: str, texto: str) -> Pergunta:
    """9.9: o que o motor deu como sabido e o pedido (texto) não diz pergunta-se, com esse valor como opção
    ("Tensão: 5,1 V? O pedido não o diz."). Se o pedido diz uma parte ("24V" de "24V DC"), diz o que falta."""
    medidas = _medidas_do_valor(prefixo, valor, texto)
    falta = [m[1] for m in medidas if m[3] == POR_CONFIRMAR]
    porque = f"O pedido não diz {', '.join(falta)}." if falta and len(falta) < len(medidas) else "O pedido não o diz."
    return Pergunta(nome, f"{nome}: {valor}? {porque}", [valor], prefixo=prefixo, dica=f"Escreva {nome.lower()}")


_NEGACAO = re.compile(r"(?<![\w/])(?:sem|nao|s/)(?![\w/])")


def muda_o_pedido(material: str, texto: str) -> bool:
    """9.9: o material escrito pelo motor não é só o que a pessoa disse (texto): traz uma medida, uma marca, um modelo
    ou um subtipo que ela não disse, ou di-lo de outra maneira ("cilindro pneumático Festo" ou "cilindro pneumático de
    duplo efeito" para "cilindro"), ou é outro material (de outro tipo, 3.18, ou sem dizer o que se pede, 2.15:
    "cilindro pneumático" para "caixa"), ou perdeu um "sem" ou um "não". As palavras do nome do tipo ("pneumático" em
    "cilindro pneumático") e os números sem unidade não contam."""
    tipo, tipo_dito = tipo_do_pedido(material), tipo_do_pedido(texto)
    if (tipo and tipo_dito and tipo.nome != tipo_dito.nome) or not tem_o_tipo(texto, material):
        return True
    if len(_NEGACAO.findall(_sem(texto))) > len(_NEGACAO.findall(_sem(material))):
        return True  # perdeu um "sem" ou um "não": as regras leem "sem tripé" como "tripé"
    do_tipo = set(_sem(tipo.nome).split()) if tipo else set()
    falta, contra = falta_ou_contraria(material, texto)
    return any(m[0] != "número sem unidade" and not (m[0] == "característica" and _sem(m[1]) in do_tipo)
               for m in falta + contra)


_SO_NUMERO = re.compile(r"\s*(\d+(?:[.,]\d+)?)\s*")
_NUMERO_E_UNIDADE = re.compile(r"\s*\d+(?:[.,]\d+)?(\s?)([^\d\s/].*?)\s*")


_UNIDADE_DA_OPCAO = re.compile(rf"(?:{_UNIDADES}|k|va|kva|lm|psi|mpa|kpa|ka|kv|p|c|l|ah|mah|l/min|rpm)"
                               r"(?:\s*(?:dc|ac|cc|ca))?")


def com_a_unidade(texto: str, opcoes: list[str]) -> str:
    """9.11: uma resposta escrita que é só um número ("24") leva a unidade das opções da pergunta, se todas as opções
    que começam por um número forem um número com a mesma unidade ("12V DC" e "24V DC": "24V DC"; "25 mm" e "32 mm":
    "40 mm"; "Tensão: 5,1 V?": "5 V"). Uma opção com número e outra coisa ("1/4", "3G2,5", "2 polos") ou com outra
    unidade: fica como se escreveu."""
    m = _SO_NUMERO.fullmatch(texto or "")
    if not m:
        return texto
    formas = []
    for o in opcoes:
        mo = _NUMERO_E_UNIDADE.fullmatch(o or "")
        if mo and _UNIDADE_DA_OPCAO.fullmatch(_sem(mo[2])):
            formas.append((mo[1], mo[2]))
        elif re.match(r"\s*\d", o or ""):
            return texto  # não se adivinha
    if not formas or len({_sem(u) for _e, u in formas}) != 1:
        return texto
    espaco, unidade = formas[0]
    return f"{m[1]}{espaco}{unidade}"


_SIM, _NAO = {"sim", "yes", "s"}, {"nao", "no", "n"}


def _sim_nao(prefixo: str, valor: str) -> str | None:
    """Resposta Sim ou Não a uma característica (9.6): Sim é "com tripé" (3.14); Não não entra (None). Outra resposta
    fica como está."""
    k = _sem(valor)
    if k in _NAO:
        return None
    if k in _SIM:
        rotulo = _sem(prefixo) and prefixo.strip()
        return (rotulo if _sem(rotulo).startswith("com ") else f"com {rotulo[:1].lower()}{rotulo[1:]}") if rotulo else None
    return valor


def so_sim_nao(valores: list[str]) -> bool:
    return bool(valores) and all(_sem(v) in _SIM | _NAO for v in valores)


def compor(material: str, partes: list[tuple[str, list[str]]], afinar: list[tuple[str, list[str]]] = ()) -> list[str]:
    """Os textos a pesquisar: o material e, pela ordem, cada característica com o seu nome. Várias opções numa
    característica dão várias pesquisas. partes: [(prefixo, [valores])]. afinar: as respostas às perguntas, que vão
    depois de SEP_AFINAR (as respostas contam como o resto do texto, 2.14; o pedido inicial é o que a avaliação testa)."""
    no_material = f" {_sem(material)} "

    def valores(pre, vals):
        if so_sim_nao(vals):  # Sim é "com X"; Não não entra (9.6); os dois: uma pesquisa com e outra sem (9.5)
            vs = list(dict.fromkeys(x for v in vals if (x := _sim_nao(pre, v))))
            return vs + [""] if vs and any(_sim_nao(pre, v) is None for v in vals) else vs
        return [_com_prefixo(pre, v) for v in vals]

    def listas(ps):
        return [vs for pre, vals in ps
                if vals and not all(f" {_sem(v)} " in no_material for v in vals) and (vs := valores(pre, vals))]
        # (o material já o diz: não se repete)
    base, mais = listas(partes), listas(afinar)
    if not material and not base and not mais:
        return []
    out = []
    for combo in product(*base, *mais):
        inicio = " ".join(" ".join([material, *combo[:len(base)]]).split())
        resto = " ".join(" ".join(combo[len(base):]).split())
        out.append(f"{inicio}{SEP_AFINAR}{resto}" if resto and inicio else inicio or resto)
    return out


def pesquisa_unica(pesquisas: list[str]) -> str:
    """Várias pesquisas numa só, como se escreve num motor de pesquisa: as palavras comuns e as diferenças com OR.
    ["disjuntor 1P 16A curva C", "disjuntor 1P 20A curva C"] -> "disjuntor 1P curva C (16A OR 20A)". Se uma das
    pesquisas não tem nada a mais (ex: uma sem marca), as diferenças ficam de fora: qualquer uma serve."""
    ps = list(dict.fromkeys(" ".join(p.split()) for p in pesquisas if p and p.strip()))
    if len(ps) <= 1:
        return ps[0] if ps else ""
    palavras = [p.split() for p in ps]
    em_todas = set.intersection(*({w.lower() for w in ws} for ws in palavras))
    comuns = [w for w in palavras[0] if w.lower() in em_todas]
    resto = [" ".join(w for w in ws if w.lower() not in em_todas) for ws in palavras]
    if not all(resto):
        return " ".join(comuns)
    alternativas = list(dict.fromkeys(f'"{r}"' if " " in r else r for r in resto))
    return " ".join(comuns + ["(" + " OR ".join(alternativas) + ")"])


# ====================================================================================================== o guião
class GuiaoMotor:
    """Decide a próxima pergunta com o motor: o tipo (fixo), depois as perguntas do motor, a quantidade e o resumo.
    Um "Não sei" numa pergunta decisiva pede mais uma ronda ao motor (no máximo rondas_max pedidos, 9.4)."""

    def __init__(self, texto: str = "", quantidade: float | None = None):
        self.texto = " ".join(texto.split())   # o que a pessoa escreveu (ou "" se começou pelas perguntas)
        self.tipo = ""
        self.material = ""
        self.sabido: list[tuple[str, str, str]] = []
        self.perguntas: list[Pergunta] = []
        self.respostas: dict[str, list[str]] = {}    # nome -> valores ([] = não sei)
        self.respondidas: set[str] = {"quantidade"} if quantidade is not None else set()
        self.quantidade = quantidade             # escrita com o pedido (ex: "10 x disjuntor"): não se pergunta
        self.rondas = 0
        self.falta_motor = bool(self.texto)          # há texto: pergunta-se já ao motor
        self._antes: list[dict] = []

    # ------------------------------------------------------------------ estado
    def no_inicio(self) -> bool:
        return not self.texto and not self.respondidas

    def pode_voltar(self) -> bool:
        return bool(self._antes)

    def voltar(self) -> None:
        if self._antes:
            self.__dict__.update(self._antes.pop())

    def _guardar(self) -> None:
        self._antes.append({k: copy.deepcopy(v) for k, v in self.__dict__.items() if k != "_antes"})

    def contexto(self) -> dict:
        """O que se manda ao motor: o pedido, o tipo e o que já se respondeu (com "não sei" incluído)."""
        resp = [{"pergunta": p.texto, "resposta": ", ".join(self.respostas.get(p.chave) or []) or NAO_SEI}
                for p in self.perguntas if p.chave in self.respondidas]
        return {"pedido": self.texto, "tipo": self.tipo or NAO_SEI, "material": self.material,
                "ja_sabido": [f"{n}: {v}" for n, _p, v in self.sabido], "respostas": resp, "ronda": self.rondas + 1}

    # ------------------------------------------------------------------ o motor
    def _o_que_disse(self) -> str:
        """O que a pessoa disse: o pedido escrito, o tipo e as respostas (9.9)."""
        return " ".join([self.texto, self.tipo, *(v for vs in self.respostas.values() for v in vs)])

    def receber(self, q: Questionario) -> None:
        """As perguntas do motor (numa segunda ronda, substituem as que faltavam responder). 9.9: o material e o que o
        motor dá como sabido só entram se a pessoa os disse; o que não disse pergunta-se, com esse valor como opção,
        antes das perguntas do motor (a marca no fim, depois delas); o que contraria o pedido não entra."""
        self.rondas += 1
        self.falta_motor = False
        disse = self._o_que_disse()
        material = q.material if not (self.texto and q.material and muda_o_pedido(q.material, disse)) else ""
        self.material = material or self.material or self.texto
        feitas = [p for p in self.perguntas if p.chave in self.respondidas]
        ja = {_chave(p.chave) for p in feitas} | {_chave(n) for n, _p, _v in self.sabido}
        confirmar = []
        for nome, prefixo, valor in q.sabido:
            if _chave(nome) in ja:
                continue
            dito = dito_no_pedido(prefixo, valor, disse)
            if dito:
                self.sabido.append((nome, prefixo, valor))
                ja.add(_chave(nome))
            elif dito is False:  # não o disse: pergunta-se (o que o pedido contraria, None, não entra)
                confirmar.append(pergunta_de_confirmar(nome, prefixo, valor, disse))
        marca = [p for p in confirmar if _E_MARCA.search(_sem(p.chave))]
        novas = []
        for p in [*(p for p in confirmar if p not in marca), *q.perguntas, *marca]:  # a marca no fim (9.2)
            if _chave(p.chave) in ja:
                continue
            ja.add(_chave(p.chave))
            valor = ja_no_pedido(p, self.texto)
            if valor:  # o pedido já o diz (o motor perguntou na mesma): não se pergunta, entra no que se sabe
                self.sabido.append((p.chave, p.prefixo, valor))
            else:
                novas.append(p)
        self.perguntas = feitas + novas

    # ------------------------------------------------------------------ perguntas
    def atual(self) -> Pergunta | AEspera | Resumo:
        if not self.texto and "tipo" not in self.respondidas:
            return pergunta_do_tipo()
        if self.falta_motor:
            return AEspera(self.contexto())
        for p in self.perguntas:
            if p.chave not in self.respondidas:
                return p
        if "quantidade" not in self.respondidas:
            return pergunta_da_quantidade()
        def rotulo(nome: str, pre: str, vals: list[str]) -> str:  # Sim/Não precisam de dizer a quê (9.6)
            return pre or (nome if so_sim_nao(vals) else "")
        partes = [(rotulo(n, pre, [v]), [v]) for n, pre, v in self.sabido]
        respostas = [(rotulo(p.chave, p.prefixo, vs), vs) for p in self.perguntas
                     for vs in [self.respostas.get(p.chave) or []]]
        if not self.texto:  # começou pelas perguntas: as respostas são o pedido
            partes, respostas = partes + respostas, []
        return Resumo([self._sem_perder(p) for p in compor(self.material or self.texto, partes, respostas)],
                      self.quantidade)

    def _sem_perder(self, pesquisa: str) -> str:
        """9.8: o texto a pesquisar tem tudo o que as regras leem no pedido escrito, com os mesmos valores. Se o texto
        do motor (o material e o que já se sabe) perde ou muda alguma coisa, o início é o pedido escrito, tal como está
        (as peças soltas perdiam o sentido: "sem tripé"); as respostas ficam depois do separador."""
        if not self.texto:
            return pesquisa
        inicio, sep, resto = pesquisa.partition(SEP_AFINAR)
        if any(falta_ou_contraria(self.texto, inicio)):
            inicio = self.texto
        return f"{inicio}{SEP_AFINAR}{resto}" if sep else inicio

    def responder(self, valores: list[str], outro: str = "") -> None:
        p = self.atual()
        if not isinstance(p, Pergunta):
            return
        self._guardar()
        outro = " ".join(outro.split())
        self.respondidas.add(p.chave)
        if p.chave == "tipo":
            if outro:
                self.texto = outro   # "Outro": é já o que se procura
            elif valores:
                self.tipo = valores[0]
            self.falta_motor = True
        elif p.chave == "quantidade":
            self.quantidade = numero(outro) if outro else (numero(valores[0]) if valores else None)
        else:
            self.respostas[p.chave] = [com_a_unidade(outro, p.opcoes)] if outro else list(valores)  # 9.11
            if p.decisiva and not self.respostas[p.chave] and self.rondas < parametros.v().rondas_max:
                self.falta_motor = True  # não sabe uma coisa que decide o resto: o motor pergunta de outra maneira


# ====================================================================================================== erros de escrita
ESTA_CERTO = "{}, está certo"


@dataclass
class Corrigido:
    """As palavras já estão escolhidas: o pedido corrigido segue para as perguntas do motor (com_motor) ou para a
    pesquisa."""
    texto: str
    quantidade: float | None
    com_motor: bool


class GuiaoCorrecao:
    """Antes de pesquisar: uma pergunta por palavra que parece mal escrita ("Fetso"), com o que pode ser ("Festo") e
    "Fetso, está certo". Outro: escreve-se a palavra certa. Depois, Corrigido."""

    def __init__(self, texto: str, quantidade: float | None, sugestoes: list[tuple[str, list[str]]],
                 com_motor: bool = False):
        self.texto = texto
        self.quantidade = quantidade
        self.sugestoes = sugestoes
        self.com_motor = com_motor
        self.trocas: dict[str, str] = {}
        self.respondidas: set[str] = set()
        self._antes: list[dict] = []

    def no_inicio(self) -> bool:
        return False

    def pode_voltar(self) -> bool:
        return bool(self._antes)

    def voltar(self) -> None:
        if self._antes:
            self.__dict__.update(self._antes.pop())

    def _guardar(self) -> None:
        self._antes.append({k: copy.deepcopy(v) for k, v in self.__dict__.items() if k != "_antes"})

    def atual(self) -> Pergunta | Corrigido:
        for palavra, opcoes in self.sugestoes:
            if palavra not in self.respondidas:
                texto = (f'Não reconheço "{palavra}". Queria dizer {opcoes[0]}?' if len(opcoes) == 1 else
                         f'Não reconheço "{palavra}". Queria dizer:')
                return Pergunta(palavra, texto, [*opcoes, ESTA_CERTO.format(palavra)], nao_sei=False,
                                dica=f"Escreva como se escreve {palavra}")
        return Corrigido(corrigir(self.texto, self.trocas), self.quantidade, self.com_motor)

    def responder(self, valores: list[str], outro: str = "") -> None:
        p = self.atual()
        if not isinstance(p, Pergunta):
            return
        self._guardar()
        self.respondidas.add(p.chave)
        escolha = " ".join(outro.split()) or (valores[0] if valores else p.chave)
        self.trocas[p.chave] = p.chave if escolha == ESTA_CERTO.format(p.chave) else escolha
