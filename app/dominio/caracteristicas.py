"""Compara o que o pedido exige com o que se sabe de um produto: medidas, polos, curva, tipo, cor, corrente, marca...

Duas peças com quase o mesmo nome podem ser a certa e a errada: "tipo A" e "tipo AC", cabo azul e cabo preto. A semelhança
das palavras (medidas.pontuar) não chega para as distinguir; aqui cada característica do pedido tem de bater certo.

Na dúvida não se inventa uma diferença: o que o nome do produto não diz fica "por confirmar", não "diferente".
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import lru_cache

from .medidas import _tem, _variantes, chave_marca, MARCAS_COMUNS, simplify_query, tokens
from .texto import sem_acentos

Intervalo = tuple[float, float]  # (16, 16) = 16 A; (9, 13) = regulável de 9 a 13 A

# como se escreve cada unidade -> nome dela
_UNIDADES = {
    "ma": "mA", "ka": "kA", "a": "A", "amp": "A", "ampere": "A", "amperes": "A", "kv": "kV", "v": "V", "volt": "V", "volts": "V",
    "kva": "kVA", "va": "VA", "kw": "kW", "w": "W", "watt": "W", "watts": "W", "cv": "cv", "hp": "cv", "mm2": "mm2", "mm": "mm",
    "cm": "cm", "m": "m", "mt": "m", "mts": "m", "metro": "m", "metros": "m", "bar": "bar", "mpa": "MPa", "kpa": "kPa",
    "hz": "Hz", "lm": "lm",
    "mod": "módulos", "md": "módulos", "modulo": "módulos", "modulos": "módulos", "porta": "portas", "portas": "portas",
    "via": "vias", "vias": "vias", "saida": "saídas", "saidas": "saídas", "entrada": "entradas", "entradas": "entradas",
    "elemento": "elementos", "elementos": "elementos", "furo": "furos", "furos": "furos", "circuito": "circuitos",
    "circuitos": "circuitos", "aparelho": "aparelhos", "aparelhos": "aparelhos",
}
_N = r"[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?(?!\d)|\d+(?:[.,]\d+)?"  # "1.500" são mil e quinhentos; "0.125" não
_ANTES = r"(?<![\w.,])"
_MEDIDA = re.compile(rf"{_ANTES}({_N})\s*(?:(-|\.\.+|/|a|ate)\s*({_N})\s*)?"
                     rf"({'|'.join(sorted(_UNIDADES, key=len, reverse=True))})\b")
_SOLTO = re.compile(rf"(?<![\d.,])({_N})(?![\d.,]*\w)")
_FIM_N = r"(?![\d.,]*\d)"

_DISJUNTOR = re.compile(r"\bdisj|\bmagneto|\bmcb\b|\bcurva\b|\b5s[ylp]\d")
_DIFERENCIAL = re.compile(r"\bdif(?!us)|\brccb\b|\brcbo\b|\bvigi|\d\s?ma\b")
# categoria de utilização ("AC-3", "DC-13"): não é corrente alternada nem contínua
_USO = re.compile(r"\b(?:[ad]c-(?:1[1-5]|[1-8][a-d]?)|ac\s?(?:1|3|4|15)|dc\s?1[23])\b(?!\s*(?:[kmv]?a|k?w|v)\b)")
_ALIMENTACAO = re.compile(r"\b[1-3]\s?ac\b")                           # "1AC/24DC/5": entrada monofásica em alternada
_TENSAO = re.compile(r"((?:[5-9]|\d{2,})(?:[.,]\d+)?)\s*v?\s?(dc|cc|ac|ca|uc)\b")  # "24VDC", "24 vcc", "24DC"
_CORRENTE = {"dc": "DC", "cc": "DC", "continua": "DC", "ac": "AC", "ca": "AC", "alternada": "AC"}
_POLOS = re.compile(rf"{_ANTES}([1-4])\s?p(?:olos?)?(?:\s?\+\s?(n|t|e|pe)\b|(n)\b|\b)|{_ANTES}([13])\s?\+\s?(n)\b")
_POL_DE_POLOS = re.compile(rf"{_ANTES}([1-4])\s?pol\b")
_VIAS = re.compile(r"(?<![\d/])([2-5])/([23])(?![\d/])(?!\s*(?:pol|\"))")  # válvula 5/2
_FRACAO = re.compile(r"(?<![\d/.,])(?:([123])\s+)?(\d{1,2})/(2|4|8|16|32)(?![\d/])")
_POLEGADAS = re.compile(rf"{_ANTES}(\d+)\s?(?:\"|''|pol\b|polegadas?)")
_CONDUTORES = re.compile(rf"{_ANTES}(\d{{1,2}})\s?(g|x)\s?(\d+(?:[.,]\d+)?)(?:\s?mm2)?{_FIM_N}(?!\s?(?:x|mm\b|a\b))")
_E_CABO = re.compile(r"\bcabos?\b|\bfios?\b|\bcondutor|\bmangueira|\bh0[357]|\b(?:fvv|rvk|xv|vv)\b|\b\d{1,2}g\d")
_PROTECAO = re.compile(rf"{_ANTES}([1-4])\s?x\s?(\d+)\s?a\b")           # "3x16A" = 3P 16A
_LADOS = re.compile(rf"(?<![\d.,])(\d+(?:[.,]\d+)?(?:\s?x\s?\d+(?:[.,]\d+)?)+)(?:\s?(?:mm2|mm|cm))?{_FIM_N}")
_CURVA = re.compile(r"\b(?:curva|classe|cl|caracteristica)\s?:?\s?-?([bcdkz])\b")
_CURVA_CALIBRE = re.compile(r"\b([bcdkz])\s?([1-9]\d{0,2})\s?a?\b")      # "C16" = curva C, 16 A
_CALIBRE_CURVA = re.compile(r"(\d\s?a)\s([bcdkz])\b")                  # "16A C"
_TIPO = re.compile(r"\b(?:tipo|classe|cl)\s?-?(ac|asi|a|b|f|hi|si|s|g|[123])\b")
_TIPO_SOLTO = re.compile(r"(\d\s?ma)\s(ac|a|f|b)\b")                   # "30mA AC"
_CABO = re.compile(r"\b(h0[357][a-z0-9]{1,8}?)[\s-]?([kfur])\b|\b(rv|xv|vv|xz1|rz1|lsvav|lxv|lv|xg|rvfv|xav)[\s-]?([kfur])?\b")
_MOLDES = tuple((tipo, re.compile(p)) for tipo, p in (
    ("IP", r"\bip\s?-?(\d\d)[a-z]?\b"), ("IK", r"\bik\s?-?(\d\d)\b"), ("rosca", r"\b(m\d{1,2})(?:x\d+(?:[.,]\d+)?)?\b"),
    ("PG", r"\bpg\s?(\d{1,2})\b"), ("categoria", r"\bcat\.?\s?([5-8][ea]?)\b"), ("conector", r"\b(rj\d\d)\b"),
    ("casquilho", r"\b(e(?:5|10|12|14|27|40)|gu?(?:4|5[.,]3|9|10|13|23|24)|b22d?|r7s|mr1[16])\b"),
    ("saída", r"\b(pnp|npn)\b"), ("fases", r"\b(mono|tri)fas\w*"),
))
# pneumática e mecânica: diâmetro, curso, comprimento, pressão e rosca (os comprimentos em mm, as pressões em bar)
_CILINDRO = re.compile(r"\bcilindro|\bcil\b|\bactuador|\batuador")
_UN_COMPRIMENTO = r"(mm|cm|m)?(?![\d.,]*[a-z0-9])"
_DIAMETRO = re.compile(rf"\bdiam(?:etro)?\.?\s?(?:de\s)?:?\s?({_N})\s?{_UN_COMPRIMENTO}")
_DIAMETRO_DEPOIS = re.compile(rf"{_ANTES}({_N})\s?(mm|cm|m)?\s+de\s+diam(?:etro)?\b")
_D_NUMERO = re.compile(rf"\bd\s?({_N})(?:\s?x\s?({_N}))?\s?(mm)?(?![\d.,]*[a-z0-9])")  # "D32", "D32x100" (cilindros)
_CURSO = re.compile(rf"\bcurso\s?(?:de\s)?:?\s?({_N})\s?{_UN_COMPRIMENTO}")
_CURSO_C = re.compile(rf"\bc\s?({_N})\s?(mm)?(?![\d.,]*[a-z0-9])")  # "C100", só em cilindros
_DIAMETRO_X_CURSO = re.compile(rf"{_ANTES}({_N})\s?x\s?({_N})\s?(mm)?{_FIM_N}")  # "32x100" num cilindro
_COMPRIMENTO = re.compile(rf"\b(?:comprimento|compr\.?|l\s?=)\s?(?:de\s)?:?\s?({_N})\s?{_UN_COMPRIMENTO}")
_PRESSAO = re.compile(rf"\bpress(?:ao|oes)\s?(?:de\s)?(?:trabalho\s|maxima\s|max\.?\s)?(?:de\s)?:?\s?({_N})\s?(bar|mpa|kpa)?\b")
_FRACAO_ROSCA = r"1/8|1/4|3/8|1/2|3/4|1\s1/4|1\s1/2|1|2"
_ROSCA_G = re.compile(rf"\b(?:g|bsp[pt]?)\s?({_FRACAO_ROSCA})(?![\d/])(?:\s?(?:\"|pol\b))?(?:\s?bsp[pt]?\b)?")
_ROSCA_BSP = re.compile(rf"(?<![\d/])({_FRACAO_ROSCA})\s?(?:\"|pol\b)?\s?bsp[pt]?\b")
_ROSCA_FRACAO = re.compile(rf"\brosca\s(?:de\s)?({_FRACAO_ROSCA})(?![\d/])(?:\s?(?:\"|pol\b))?")
_PARA_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, None: 1.0, "": 1.0}
_PARA_BAR = {"bar": 1.0, "mpa": 10.0, "kpa": 0.01, "MPa": 10.0, "kPa": 0.01, None: 1.0, "": 1.0}
_CONTACTOS = re.compile(rf"{_ANTES}(\d)\s?n\.?\s?([aofc])\.?(?=\W|$)")
_MONTAGEM = (("de encastrar", re.compile(r"\b(?:encast|embeb|embut|empotr)\w*")), ("saliente", re.compile(r"\b(?:salient|superfic)\w*")))

_CORES = {"azul": "azu[il]s?", "preto": "pret[oa]s?|negr[oa]s?", "branco": "branc[oa]s?", "vermelho": "vermelh[oa]s?|encarnad[oa]s?",
          "verde": "verdes?", "amarelo": "amarel[oa]s?", "castanho": "castanh[oa]s?", "cinzento": "cinz(?:a|as|ent[oa]s?)",
          "laranja": "laranjas?", "violeta": "violetas?|rox[oa]s?|lilas", "rosa": "rosas?", "marfim": "marfim",
          "transparente": "transparentes?|incolor", "antracite": "antracite", "bege": "beges?|creme"}
_ABREVIATURAS = {"azul": "az", "preto": "pt|pr|pto|bk", "branco": "br|bc|bco", "vermelho": "vm|verm", "verde": "vd", "amarelo": "am",
                 "castanho": "ct|cast", "cinzento": "cz|cinz", "laranja": "lj|lar"}
_TERRA = re.compile(r"\b(?:verdes?|vd)[\s/-]*(?:e\s)?(?:amarel[oa]s?|am)\b|\b(?:amarel[oa]s?|am)[\s/-]*(?:e\s)?(?:verdes?|vd)\b")

# O nome do produto diz que ele é outra coisa, se o pedido não falar disso: (o que é, como se vê no nome, o que no pedido o
# torna normal). "Disjuntor diferencial" não serve a quem pede um disjuntor, nem a tampa a quem pede a caixa.
_OUTRA_COISA = tuple((o_que, re.compile(no_nome), re.compile(no_pedido)) for o_que, no_nome, no_pedido in (
    ("é diferencial", r"\bdif(?!us)|\brccb\b|\brcbo\b", r"\bdif(?!us)|\brccb\b|\brcbo\b|\d\s?ma\b"),
    ("é um contacto auxiliar", r"\b(?:cont\w*|bloc\w*)\s(?:\w+\s){0,2}aux", r"\baux"),
))
_ACESSORIOS = ("tampa", "suporte", "kit", "adaptador", "etiqueta", "espelho", "moldura", "pente", "fixacao", "acessorio",
               "separador", "obturador", "bobine", "bobina", "junta", "uniao", "ferramenta", "mascara", "cabeca", "base",
               "alavanca", "palanca", "leva", "corpo", "modulo", "cab", "disp")  # "MÓDULO LED+DIODO" (de um relé), "CAB PUL
# ROLDANA" e "DISP ROLDANA" (cabeça e dispositivo de ataque de um fim de curso)
# "Mureva - Espelho frontal", "kaedra   suporte para quadro": o nome da gama e, a seguir, o que o produto é
_GAMA = r"(?:\w+\s*(?:-|\s{2,})\s*)?"
_PARA = re.compile(r"\bp/\s?|\bpara\b")
_CLASSE_OU_UNIDADE = re.compile(r"(?:curva|tipo)\w{0,2}|classe|polos?|volts?|amperes?|modulos?|quadrados?|milimetros?|polegadas?")


@dataclass(frozen=True)
class Comparacao:
    """Vazia quando o produto tem tudo o que o pedido exige."""
    diferentes: tuple[str, ...] = ()  # "curva D em vez de curva C": o pedido diz uma coisa e o produto diz outra
    em_falta: tuple[str, ...] = ()    # "30 mA": o pedido diz, e do produto não se sabe
    # uma linha por medida pedida: (medida, pedido, encontrado, estado), estado CONFERE, NAO_CONFERE ou POR_CONFIRMAR
    medidas: tuple[tuple[str, str, str, str], ...] = ()

    @property
    def cumpre(self) -> bool:
        return not self.diferentes and not self.em_falta


def _num(s: str) -> float:
    if re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?", s):
        s = s.replace(".", "")
    return float(s.replace(",", "."))


def _ler(texto: str) -> dict[str, set]:
    """As características escritas num texto, por tipo: {"A": {(16, 16)}, "curva": {"C"}, "cor": {"azul"}}. Os tipos que
    começam por "_" só ajudam a confirmar: não são exigências."""
    texto = re.sub(r"[ØøΦ⌀]\s?", " diametro ", texto or "")  # sem_acentos apagava o símbolo
    t = " " + re.sub(r"(?<=[a-z])\.(?=\d)", ". ", sem_acentos(texto)) + " "  # "D.20 mm"
    c: dict[str, set] = defaultdict(set)

    def tirar(padrao: re.Pattern, ler) -> None:
        """Lê e apaga, para o mesmo pedaço não contar como duas coisas."""
        nonlocal t

        def um(m: re.Match) -> str:
            return " " if ler(m) is not False else m[0]
        t = padrao.sub(um, t)

    disjuntor, diferencial, cabo = (bool(p.search(t)) for p in (_DISJUNTOR, _DIFERENCIAL, _E_CABO))

    # 1. o que se parece com outras coisas e tem de sair primeiro
    tirar(_USO, lambda m: None)
    tirar(_ALIMENTACAO, lambda m: c["corrente"].add("AC"))
    for tipo, molde in _MOLDES:
        tirar(molde, lambda m, tipo=tipo: c[tipo].add(m[1].upper() if tipo != "fases" else m[1] + "fásico"))
    tirar(_CABO, lambda m: c["cabo"].add("".join(x for x in m.groups() if x).upper()))
    t = _TENSAO.sub(lambda m: f"{m[1]}v {m[2]} ", t)

    # 2. pneumática e mecânica: rosca, diâmetro, curso, comprimento e pressão (antes das polegadas e dos lados)
    rosca = lambda m: c["rosca"].add("G" + m[1].replace(" ", " "))  # noqa: E731
    tirar(_ROSCA_G, rosca)
    tirar(_ROSCA_BSP, rosca)
    tirar(_ROSCA_FRACAO, lambda m: c["rosca"].add(m[1] + '"'))
    cilindro = bool(_CILINDRO.search(t))

    def mm(tipo: str, n: str, un: str | None) -> None:
        v = _num(n) * _PARA_MM[un]
        c[tipo].add((v, v))
    tirar(_DIAMETRO, lambda m: mm("diâmetro", m[1], m[2]))
    tirar(_DIAMETRO_DEPOIS, lambda m: mm("diâmetro", m[1], m[2]))
    if not disjuntor and not re.search(r"\bcurva\b", t):
        tirar(_D_NUMERO, lambda m: (mm("diâmetro", m[1], m[3]), m[2] and cilindro and mm("curso", m[2], m[3]))
              if (m[2] is None or cilindro) else False)
    tirar(_CURSO, lambda m: mm("curso", m[1], m[2]))
    if cilindro:
        tirar(_CURSO_C, lambda m: mm("curso", m[1], m[2]))
        tirar(_DIAMETRO_X_CURSO, lambda m: (mm("diâmetro", m[1], m[3]), mm("curso", m[2], m[3])))
    tirar(_COMPRIMENTO, lambda m: mm("comprimento", m[1], m[2]))

    def pressao(m: re.Match) -> None:
        v = _num(m[1]) * _PARA_BAR[m[2]]
        c["bar"].add((v, v))
    tirar(_PRESSAO, pressao)

    # 3. polegadas, vias das válvulas e medidas com lados
    tirar(_VIAS, lambda m: c["vias"].add(f"{m[1]}/{m[2]}"))

    def fracao(m: re.Match):
        if int(m[2]) >= int(m[3]) or int(m[2]) % 2 == 0:
            return False  # "16/4" não são polegadas
        c["polegadas"].add(f"{m[1]} {m[2]}/{m[3]}" if m[1] else f"{m[2]}/{m[3]}")
    tirar(re.compile(_FRACAO.pattern + r"(?:\s?(?:pol\b|\"))?"), fracao)
    if c["A"] or re.search(r"\d\s?k?a\b", t):
        tirar(_POL_DE_POLOS, lambda m: c["polos"].add(m[1] + "P"))  # "DISJ 10KA 1POL": num disjuntor são polos
    tirar(_POLEGADAS, lambda m: c["polegadas"].add(m[1]))
    tirar(_PROTECAO, lambda m: (c["polos"].add(m[1] + "P"), c["A"].add((_num(m[2]),) * 2)))

    def condutores(m: re.Match) -> None:
        if m[1] == "1":
            c["mm2"].add((_num(m[3]),) * 2)  # "1x2,5": um condutor
            return
        c["condutores"].add(f"{m[1]}{'G' if m[2] == 'g' else 'x'}{m[3].replace('.', ',')}")
        c["_mm2"].add((_num(m[3]),) * 2)
    if cabo:
        tirar(_CONDUTORES, condutores)
    tubo = re.search(r"\btubo|\bmangueira", t)

    def lados(m: re.Match) -> None:
        n = tuple(_num(x) for x in re.split(r"\s?x\s?", m[1]))
        c["lados"].add(n)
        if tubo:
            c["_mm"].add((max(n),) * 2)  # "tubo 12x8" é um tubo de 12 mm
    tirar(_LADOS, lados)

    # 4. aparelhagem
    def polos(m: re.Match) -> None:
        n, mais = m[1] or m[4], (m[2] or m[3] or m[5] or "").upper()
        c["polos"].add(f"{n}P" + ("" if not mais else "+N" if mais == "N" else "+T"))
    tirar(_POLOS, polos)
    if disjuntor or not diferencial:
        tirar(_CURVA, lambda m: c["curva"].add(m[1].upper()))
    if disjuntor:
        tirar(_CURVA_CALIBRE, lambda m: (c["curva"].add(m[1].upper()), c["A"].add((_num(m[2]),) * 2)))
        for m in _CALIBRE_CURVA.finditer(t):
            c["curva"].add(m[2].upper())
        t = _CALIBRE_CURVA.sub(r"\1 ", t)
    if diferencial:
        for m in _TIPO_SOLTO.finditer(t):
            c["tipo"].add(m[2].upper())
        t = _TIPO_SOLTO.sub(r"\1 ", t)
    tirar(_TIPO, lambda m: c["tipo"].add(m[1].upper()))
    tirar(_CONTACTOS, lambda m: c["contactos"].add(m[1] + ("NA" if m[2] in "ao" else "NF")))

    # 5. números com unidade (os comprimentos passam a mm e as pressões a bar)
    def medida(m: re.Match) -> None:
        a, sep, b, un = _num(m[1]), m[2], m[3], _UNIDADES[m[4]]
        f = 1.0
        if un in ("cm", "m"):
            f, un = _PARA_MM[un], "mm"
        elif un in ("MPa", "kPa"):
            f, un = _PARA_BAR[un], "bar"
        if b is None:
            c[un].add((a * f, a * f))
            return
        b = _num(b)
        if sep in ("a", "ate") and un not in ("A", "mm", "mm2", "bar", "kW"):
            c["A"].add((a, a))  # "16 A 230 V": não é "de 16 a 230 V"
            c[un].add((b * f, b * f))
        elif sep != "/" and a < b:
            c[un].add((a * f, b * f))
        else:
            c[un] |= {(a * f, a * f), (b * f, b * f)}
    tirar(_MEDIDA, medida)

    # 6. palavras
    if _TERRA.search(t):
        c["cor"].add("verde/amarelo")
        t = _TERRA.sub(" ", t)
    for cor, formas in _CORES.items():
        if re.search(rf"\b(?:{formas})\b", t):
            c["cor"].add(cor)
    for cor, formas in _ABREVIATURAS.items():  # "am" ou "pr" podem querer dizer outra coisa: só servem para confirmar
        if re.search(rf"(?<![a-z])(?:{formas})\b", t):
            c["_cor"].add(cor)
    for palavra in re.findall(r"[a-z]+", t):
        if palavra in _CORRENTE:
            if diferencial and not c["V"]:  # "INT DIF 40A AC": o tipo, não a corrente
                c["_tipo"].add(_CORRENTE[palavra])
            else:
                c["corrente"].add(_CORRENTE[palavra])
        elif palavra == "uc":
            c["corrente"] |= {"AC", "DC"}
        elif palavra == "schuko":
            c["_polos"].add("2P+T")
    for nome, molde in _MONTAGEM:
        if molde.search(t):
            c["montagem"].add(nome)
    if c["Hz"] and not c["corrente"]:
        c["corrente"].add("AC")
    c["_soltos"] = {(_num(x),) * 2 for x in _SOLTO.findall(t)}  # números sem unidade: "VD 20", "/24DC/ 5"
    if cabo and len(c["_soltos"]) == 1 and not (c["mm2"] or c["_mm2"]):
        c["mm2"] = c.pop("_soltos")  # "H07V-K FV 25 Azul"
    return {k: v for k, v in c.items() if v}


@lru_cache(maxsize=256)  # o mesmo pedido compara-se com dezenas de produtos. Só para ler: quem chama não altera o resultado
def caracteristicas(texto: str) -> dict[str, set]:
    """As características de um texto, escritas como nas lojas ("1P 16A") ou como se fala ("um polo de 16 amperes")."""
    c = _ler(texto)
    falado = simplify_query(texto)
    if falado != texto:
        for k, v in _ler(falado).items():
            c[k] = c.get(k, set()) | v
    return c


_COM_SOLTOS = ("mm", "mm2", "A", "W", "módulos", "diâmetro", "curso", "comprimento")  # escritas muitas vezes sem unidade
_EM_MM = ("diâmetro", "curso", "comprimento")  # um produto que diz "32 mm" também diz o diâmetro 32

CONFERE, NAO_CONFERE, POR_CONFIRMAR = "Confere", "Não confere", "Por confirmar"
_NOMES = {"A": "corrente", "V": "tensão", "mA": "sensibilidade", "kA": "poder de corte", "mm": "medida", "mm2": "secção",
          "bar": "pressão", "W": "potência", "kW": "potência", "kVA": "potência", "VA": "potência", "corrente": "AC/DC",
          "lados": "dimensões", "condutores": "condutores", "polos": "polos", "curva": "curva", "tipo": "tipo",
          "cor": "cor", "polegadas": "polegadas", "IP": "proteção", "IK": "proteção ao choque", "cabo": "tipo de cabo",
          "vias": "vias", "contactos": "contactos", "montagem": "montagem", "Hz": "frequência", "lm": "fluxo luminoso",
          "casquilho": "casquilho", "saída": "saída", "fases": "fases", "conector": "conector", "categoria": "categoria",
          "PG": "bucim", "rosca": "rosca", "diâmetro": "diâmetro", "curso": "curso", "comprimento": "comprimento"}


def nome_da_medida(tipo: str) -> str:
    return _NOMES.get(tipo, tipo)


def _cumpre(tipo: str, quer, tem: dict[str, set]) -> bool:
    valores = tem.get(tipo, set()) | tem.get("_" + tipo, set())
    if tipo in _EM_MM:
        valores = valores | tem.get("mm", set())
    if tipo == "rosca" and isinstance(quer, str) and quer.endswith('"'):  # "rosca 1/4" também é G1/4
        return quer in valores or "G" + quer.rstrip('"') in valores
    if isinstance(quer, tuple) and tipo != "lados":
        if tipo in _COM_SOLTOS:
            valores = valores | tem.get("_soltos", set())
        return any(v[0] - 1e-9 <= quer[0] and quer[1] <= v[1] + 1e-9 for v in valores)
    if tipo == "lados":  # "100x100" numa caixa de 100x100x50
        return any(not _sobra(quer, v) for v in valores)
    if tipo == "IP":  # uma proteção maior também serve
        return any(v[0] >= quer[0] and v[1] >= quer[1] for v in valores)
    if tipo == "cabo":
        return any(v.startswith(quer) for v in valores)  # "XV" também é "XV-U"
    if tipo == "condutores":  # quem pede "3x2,5" costuma aceitar "3G2,5" (um dos condutores é o de terra); ao contrário não
        return quer in valores or quer.replace("x", "G") in valores
    return quer in valores


def _sobra(quer: tuple, tem: tuple) -> list:
    """Os lados pedidos que o produto não tem."""
    resto = list(tem)
    out = []
    for x in quer:
        if x in resto:
            resto.remove(x)
        else:
            out.append(x)
    return out


def _escrever(tipo: str, v) -> str:
    def n(x: float) -> str:
        return f"{x:g}".replace(".", ",")
    if tipo in ("mm", *_EM_MM) and isinstance(v, tuple):
        def comp(x: float) -> str:
            return f"{n(x / 1000)} m" if x >= 1000 and x % 100 == 0 else f"{n(x)} mm"
        txt = comp(v[0]) if v[0] == v[1] else f"{comp(v[0])}-{comp(v[1])}"
        return txt if tipo == "mm" else f"{tipo} {txt}"
    if tipo == "lados":
        return "x".join(n(x) for x in v)
    if isinstance(v, tuple):
        return (n(v[0]) if v[0] == v[1] else f"{n(v[0])}-{n(v[1])}") + f" {tipo}"
    if tipo == "polegadas":
        return f'{v}"'
    if tipo in ("curva", "tipo", "cor", "cabo", "categoria"):
        return f"{tipo} {v}"
    if tipo == "vias":
        return f"{v} vias"
    return f"{tipo}{v}" if tipo in ("IP", "IK", "PG") else v


def _juntar(tipo: str, valores: Iterable) -> str:
    return " e ".join(sorted(_escrever(tipo, v) for v in valores))


# o nome do produto pode trazer mais do que um valor destes e calar o que se pediu (a tensão dos contactos e a da bobina):
# se a página falar do valor pedido, fica por confirmar em vez de diferente
_A_CONFIRMAR_NA_PAGINA = ("V", "corrente", "W", "kW", "mm", "cm", "m", "vias", "contactos", "montagem")


def marcas_em(texto: str, marcas: Collection[str] = MARCAS_COMUNS) -> list[str]:
    """As marcas que o texto nomeia ("contactor 9A Schneider" -> ["schneider"])."""
    return [t for t in tokens(texto) if t in marcas]


def _outra_coisa(pedido: str, nome: str) -> str | None:
    """O que o nome diz que o produto é, se for outra coisa que não a pedida."""
    p, n = sem_acentos(pedido), sem_acentos(nome)
    for o_que, no_nome, no_pedido in _OUTRA_COISA:
        if no_nome.search(n) and not no_pedido.search(p):
            return o_que
    inicio = re.sub(r"^[^a-z]*(?:\S*\d\S*\s+)*", "", n)  # sem o código à frente
    for a in _ACESSORIOS:
        if a[:5] in p:
            continue
        if re.match(rf"{_GAMA}{a}\b", inicio) or (re.match(rf"(?:\w+\s)?{a}\b", inicio) and _PARA.search(n)):
            return f"é um acessório ({a})"
    return None


def falta_palavra(palavra: str, tem: set[str]) -> bool:
    """A palavra (já em termos, ex: "tomada") não está nestes termos, nem por outras formas ("tom", "tomadas")."""
    raiz = palavra[:max(4, len(palavra) - 2)]  # "branco" e "branca", "pneumático" e "pneumática"
    return not _tem(tem, _variantes(palavra)) and not any(p.startswith(raiz) for p in tem)


def o_que_se_pede(pedido: str) -> str | None:
    """A primeira palavra do pedido que diz o que é (sem medidas nem marcas): "fonte" em "fonte 24V Siemens"."""
    return next(iter(palavras_em_falta(pedido, "")), None)


def palavras_em_falta(pedido: str, produto: str, minimo: int = 4) -> list[str]:
    """Palavras do pedido que não estão no produto, nem por outras formas ("tomada" e "tom"). Sem medidas nem marcas.
    minimo: letras que uma palavra precisa de ter para contar (3 conta "fio")."""
    tem = set(tokens(produto))
    out = []
    for t in tokens(simplify_query(pedido)):
        if len(t) < minimo or any(x.isdigit() for x in t) or t in MARCAS_COMUNS or _CLASSE_OU_UNIDADE.fullmatch(t):
            continue
        if falta_palavra(t, tem):
            out.append(t)
    return out


def comparar(pedido: str, produto: str, pagina: str = "", marca: str | None = None,
             marcas: Collection[str] = MARCAS_COMUNS) -> Comparacao:
    """produto: o nome e a descrição dele. pagina: mais texto onde se pode confirmar o que o nome não diz (a ficha do
    produto, o pedido com que foi guardado). marca: a do produto, se se souber. marcas: as que se reconhecem no pedido."""
    quer, tem = caracteristicas(pedido), _ler(produto)
    mais = _ler(pagina) if pagina else {}
    diferentes, em_falta, medidas = [], [], []

    def linha(tipo: str, v, encontrado: str, estado: str) -> None:
        medidas.append((nome_da_medida(tipo), _escrever(tipo, v), encontrado, estado))

    for tipo, valores in quer.items():
        if tipo.startswith("_"):
            continue
        faltam = {v for v in valores if not _cumpre(tipo, v, tem)}
        for v in sorted(valores - faltam, key=str):
            linha(tipo, v, _escrever(tipo, v), CONFERE)
        if not faltam:
            continue
        outros = {v for v in tem.get(tipo, set())  # (uma caixa "100x100" não contradiz "100x100x50": só não diz a altura)
                  if not any(_cumpre(tipo, q, {tipo: {v}}) or (tipo == "lados" and not _sobra(v, q)) for q in valores)}
        na_pagina = {v for v in faltam if _cumpre(tipo, v, mais)}
        if outros and not (tipo in _A_CONFIRMAR_NA_PAGINA and na_pagina == faltam):
            diferentes.append(f"{_juntar(tipo, outros)} em vez de {_juntar(tipo, faltam)}")
            for v in sorted(faltam, key=str):
                linha(tipo, v, _juntar(tipo, outros), NAO_CONFERE)
        elif outros:  # o nome diz outro valor, mas a página fala do pedido (ex: tensão dos contactos e da bobina)
            em_falta.append(_juntar(tipo, faltam))
            for v in sorted(faltam, key=str):
                linha(tipo, v, f"{_juntar(tipo, outros)} no nome; {_escrever(tipo, v)} na página", POR_CONFIRMAR)
        else:
            if faltam - na_pagina:
                em_falta.append(_juntar(tipo, faltam - na_pagina))
            for v in sorted(faltam, key=str):
                linha(tipo, v, f"{_escrever(tipo, v)} (na página)" if v in na_pagina else "", CONFERE if v in na_pagina
                      else POR_CONFIRMAR)

    # números sem unidade: não se sabe o que são, mas nunca se ignoram
    numeros = _numeros(tem) | _numeros(mais)
    sem_numero = []
    for v in sorted(quer.get("_soltos", set())):
        n = f"{v[0]:g}".replace(".", ",")
        if any(a - 1e-9 <= v[0] <= b + 1e-9 for a, b in numeros):
            medidas.append(("número sem unidade", n, n, CONFERE))
        else:
            medidas.append(("número sem unidade", n, "", POR_CONFIRMAR))
            sem_numero.append(f"número {n}")
    if sem_numero:
        em_falta.append(" e ".join(sem_numero))

    pedidas = marcas_em(pedido, marcas)
    if pedidas:
        pedida = " ".join(pedidas).title()
        desta = {chave_marca(marca)} if marca else set(marcas_em(produto, marcas))
        if desta and not any(m in desta or (marca and m in tokens(marca)) for m in pedidas):
            outra_marca = marca or " ".join(sorted(desta)).title()
            diferentes.append(f"marca {outra_marca} em vez de {pedida}")
            medidas.append(("marca", pedida, outra_marca, NAO_CONFERE))
        elif not desta and not any(m in tokens(pagina) for m in pedidas):
            em_falta.append(f"marca {pedida}")
            medidas.append(("marca", pedida, "", POR_CONFIRMAR))
        else:
            medidas.append(("marca", pedida, marca or pedida, CONFERE))
    if outra := _outra_coisa(pedido, produto):
        diferentes.append(outra)
        medidas.append(("o que é", o_que_se_pede(pedido) or pedido, outra, NAO_CONFERE))
    return Comparacao(tuple(diferentes), tuple(em_falta), tuple(medidas))


def _numeros(c: dict[str, set]) -> set[tuple[float, float]]:
    """Todos os números de umas características (com ou sem unidade), para confirmar um número solto do pedido."""
    out = set()
    for vals in c.values():
        for v in vals:
            if isinstance(v, tuple) and v and all(isinstance(x, float) for x in v):
                out |= {(v[0], v[1])} if len(v) == 2 else {(x, x) for x in v}
    return out


def entender(pedido: str, marcas: Collection[str] = MARCAS_COMUNS) -> dict:
    """O que se entendeu do pedido, para mostrar: o tipo, a marca e cada medida (os números sem unidade também)."""
    c = caracteristicas(pedido)
    medidas = [f"{nome_da_medida(t)}: {_juntar(t, v)}" for t, v in c.items() if not t.startswith("_")]
    medidas += [f"número {v[0]:g} (sem unidade: não se sabe o que é)".replace(".", ",")
                for v in sorted(c.get("_soltos", set()))]
    return {"tipo": o_que_se_pede(pedido), "marcas": [m.title() for m in marcas_em(pedido, marcas)], "medidas": medidas}
