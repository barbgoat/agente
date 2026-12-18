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

from .medidas import SINONIMOS, _distancia, _NUM as _NUMEROS, _tem, _variantes, chave_marca, marca_reconhecida, MARCAS_COMUNS, simplify_query, tokens
from . import parametros
from .texto import code_norm, codigo_no_pedido, gamas_no_pedido, looks_like_code, sem_acentos
from .tipos import SUBTIPOS, TIPOS, tipo_do_pedido

Intervalo = tuple[float, float]  # (16, 16) = 16 A; (9, 13) = regulável de 9 a 13 A

# como se escreve cada unidade -> nome dela
_UNIDADES = {
    "ma": "mA", "ka": "kA", "a": "A", "amp": "A", "ampere": "A", "amperes": "A", "kv": "kV", "v": "V", "volt": "V", "volts": "V",
    "kva": "kVA", "va": "VA", "kw": "kW", "w": "W", "watt": "W", "watts": "W", "cv": "cv", "hp": "cv", "mm2": "mm2", "mm": "mm",
    "cm": "cm", "m": "m", "mt": "m", "mts": "m", "metro": "m", "metros": "m", "bar": "bar", "mpa": "MPa", "kpa": "kPa",
    "psi": "psi", "hz": "Hz", "lm": "lm",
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
_CURVA_CALIBRE = re.compile(r"\b([bcdkz])\s?([1-9]\d{0,2})(?!\s?(?:-|\.\.)\s?\d)\s?a?\b")      # "C16" = curva C, 16 A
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
_PRESSAO = re.compile(rf"\bpress(?:ao|oes)\s?(?:de\s)?(?:trabalho\s|maxima\s|max\.?\s)?(?:de\s)?:?\s?({_N})"
                      rf"(?:\s?(?:-|a|ate)\s?({_N}))?\s?(bar|mpa|kpa|psi)?\b")  # "pressão 0-10 bar" é uma gama
_FRACAO_ROSCA = r"1/8|1/4|3/8|1/2|3/4|1\s1/4|1\s1/2|1|2"
# famílias de rosca: o mesmo diâmetro noutra família é outra rosca. G (paralela: G, BSP, BSPP); R (cónica: R, Rc, Rp,
# BSPT); NPT (americana: NPT, NPTF). As métricas (M12) leem-se nos moldes
_POL = r"(?:\s?(?:\"|pol\b))?"
_ROSCA_NPT = re.compile(rf"\bnptf?\s?-?\s?({_FRACAO_ROSCA})(?![\d/]){_POL}|(?<![\d/])({_FRACAO_ROSCA}){_POL}\s?-?\s?nptf?\b")
_ROSCA_R = re.compile(rf"\b(?:r[cp]?|bspt)({_FRACAO_ROSCA})(?![\d/]){_POL}|\b(?:r[cp]?|bspt)\s({_FRACAO_ROSCA})(?![\d/]){_POL}"
                      rf"(?!\s?(?:mm|m)\b)|(?<![\d/])({_FRACAO_ROSCA}){_POL}\s?bspt\b")
_ROSCA_G = re.compile(rf"\b(?:g|bspp?)\s?({_FRACAO_ROSCA})(?![\d/]){_POL}(?:\s?bspp?\b)?")
_ROSCA_BSP = re.compile(rf"(?<![\d/])({_FRACAO_ROSCA}){_POL}\s?bspp?\b")
_ROSCA_FRACAO = re.compile(rf"\brosca\s(?:de\s)?({_FRACAO_ROSCA})(?![\d/])(?:\s?(?:\"|pol\b))?")
_PARA_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, None: 1.0, "": 1.0}
_PARA_BAR = {"bar": 1.0, "mpa": 10.0, "kpa": 0.01, "MPa": 10.0, "kPa": 0.01, "psi": 0.0689476, None: 1.0, "": 1.0}

# Unidades que se convertem. Cada grandeza guarda-se numa chave, na unidade habitual dela; a unidade em que veio
# escrita fica em "_escrito", para se mostrar ("30 mA (escrito 0,03 A)"). Grandezas diferentes nunca se comparam
# entre si, mesmo com a mesma unidade: corrente nominal, sensibilidade e poder de corte; tensão e isolamento.
_F = {"mA": 1e-3, "A": 1.0, "kA": 1e3, "V": 1.0, "kV": 1e3, "W": 1.0, "kW": 1e3, "VA": 1.0, "kVA": 1e3,
      "bar": 1.0, "MPa": 10.0, "kPa": 0.01, "psi": 0.0689476}
_FAMILIA = {"mA": "I", "A": "I", "kA": "I", "V": "U", "kV": "U", "W": "P", "kW": "P", "VA": "S", "kVA": "S",
            "bar": "p", "MPa": "p", "kPa": "p", "psi": "p"}
_UN_CHAVE = {"A": "A", "mA": "mA", "kA": "kA", "Icu": "kA", "Icn": "kA", "Inc": "kA", "Imax": "kA", "Iimp": "kA",
             "In descarga": "kA", "descarga": "kA", "V": "V", "_V": "V", "Ui": "V", "Uimp": "kV", "W": "W",
             "VA": "VA", "bar": "bar"}
_ROTULO_CHAVE = {"Icu": "Icu", "Icn": "Icn", "Inc": "Inc", "Imax": "Imax", "Iimp": "Iimp", "In descarga": "In", "Ui": "Ui",
                 "Uimp": "Uimp"}
# fonte de alimentação (não um driver, um carregador nem um transformador)
_TOL = 1e-9       # só o ruído das contas


def _tol_psi() -> float:
    """psi e bar não têm conversão redonda ("10 bar (145 psi)" nas fichas): tolerancia_psi_pct (2.9)."""
    return parametros.v().tolerancia_psi_pct / 100

# o contexto decide a grandeza de um valor sem rótulo
_DIF_PALAVRA = re.compile(r"\bdif(?!us)|\brccb\b|\brcbo\b|\bvigi|\bi(?:d|\?)n\b")  # sem o "30 mA": a fonte de 500 mA
_DESCARREGADOR = re.compile(r"\bdescarreg|\bsobretens|\bspd\b|\bdps\b|\bpara-?raios")
_CONTACTOR = re.compile(r"\bconta(?:c)?tor|\bguarda[\s-]?motor|\bdisj\w*[\s-]+(?:de\s)?motor|\barrancador|\bgv[23]")
_SO_CONTACTOR = re.compile(r"\bconta(?:c)?tor")  # só os contactores têm bobina (um disjuntor-motor não tem)
# a linha da tensão de comando (bobina) de um contactor, numa página ou numa ficha (sem acentos, em minúsculas)
COMANDO = re.compile(r"tensao (?:de alimentacao )?(?:do circuito )?de comando|circuito de comando|tensao (?:nominal )?da bobina"
                     r"|tensao de control[oe]|\bbobina\b|\bcoil\b|control (?:supply )?voltage|tensao para atuacao")
_SINAL = re.compile(r"(?<![\d.,])([04])\s?(?:-|\.\.+|a|ate|/)\s?20\s?ma\b")  # "4-20 mA": um sinal, não uma corrente
# valor com rótulo: o rótulo diz a grandeza, qualquer que seja a unidade ("Icu 6000 A" é poder de corte)
_ROTULOS = {"in": "In", "ie": "In", "idn": "IΔn", "i?n": "IΔn", "sensibilidade": "IΔn", "poder de corte": "kA",
            "icu": "Icu", "icn": "Icn", "inc": "Inc", "imax": "Imax", "iimp": "Iimp", "ui": "Ui", "uimp": "Uimp",
            "ics": None, "icw": None, "idm": None, "up": None, "uc": None}  # None: reconhecidos e postos de parte
_FAM_ROTULO = {"in": "I", "ie": "I", "idn": "I", "i?n": "I", "sensibilidade": "I", "poder de corte": "I", "icu": "I",
               "icn": "I", "inc": "I", "imax": "I", "iimp": "I", "ics": "I", "icw": "I", "idm": "I", "ui": "U", "uimp": "U", "up": "U", "uc": "U"}
_ROTULADO = re.compile(r"(?<![\w?])(i\?n|idn|icu|icn|ics|icw|inc|idm|imax|iimp|in|ie|uimp|ui|up|uc|sensibilidade|poder de corte)"
                       rf"\s*(?:[=:]\s*)?({_N})\s*(?:(-|\.\.+|/|a|ate)\s*({_N})\s*)?(ma|ka|a|kv|v)\b")
_ITEM_UE = rf"(?:{_N})(?:\s*(?:kv|v)\b|(?=\s*/))"  # "Ue 230/400V", "Ue 400V 690V"
_UE = re.compile(rf"(?<![\w?])(?:ue|un)\s*(?:[=:]\s*)?({_ITEM_UE}(?:\s*[/,;]?\s*{_ITEM_UE})*)")
_POT = rf"(?:{_N})\s?(?:kw|w|cv|hp)\b"
# num contactor, a tensão junto à potência ("4 kW 400 V") é a da potência, não a da bobina nem a Ue
_V_E_POTENCIA = re.compile(rf"({_POT})\s*[/,-]?\s*({_N})\s?(kv|v)\b|{_ANTES}({_N})\s?(kv|v)\s*[/,-]?\s*({_POT})")
_NAO_E_AMPERE = ("A", "mm", "cm", "m", "mm2", "bar", "MPa", "kPa", "psi", "kW")  # "1 a 3 kW" é uma gama

_MAXIMO = r"(?:ate|max(?:imo|ima|\.)?|maximum|up\s+to)"  # "até 2 m", "máx. 16 bar"
# sensores e aparelhos com saída: em português e em inglês, como as lojas e os fabricantes escrevem
_ALCANCE = re.compile(rf"\b(?:alcance|distancia\s+de\s+detec?c?ao|detec?c?ao|sn|sr|(?:rated\s+|nominal\s+|assured\s+)?"
                      rf"(?:sensing|operating|detection|switching)\s+(?:distance|range))\s*(?:nominal\s*)?"
                      rf"(?:de\s*|:\s*|=\s*)?(?:({_MAXIMO})\s*)?({_N})\s?(mm|cm|m)\b")
_CABO_COMPRIDO = re.compile(rf"\b(?:comprimento\s+do\s+cabo|cable\s+length|cabo|cable|kabel)\s*(?:de\s*|com\s*|:\s*|=\s*)?"
                            rf"({_N})\s?(m|cm|mm)\b|{_ANTES}({_N})\s?(m)\s+(?:de\s+)?(?:cabo|cable)\b")
_FIOS = re.compile(r"(?<![\d.,])([2-5])\s?-?\s?(?:fios|wires?|wired)\b")
# NO/NC (NA/NF) escritos em maiúsculas, soltos: "PNP, NO, 3 fios", "NO/NC". "1 NA" e "1NO" são os contactos de um
# contactor (_CONTACTOS). Só contam num texto que fala de saídas ou contactos: em "CAIXA NO TETO" é uma palavra.
_NO_NC = re.compile(r"(?<![\w.\-+])(?<!\d\s)N\.?([OCAF])\.?(?![\w\-])")
_COM_SAIDA = re.compile(r"\b(?:pnp|npn|sensor|detet|detect|contacto|contact|saida|output|rele|relay|fim\s+de\s+curso|"
                        r"limit\s+switch|botao|push|interruptor|switch|fios|wires?|indutiv|inductive|capacitiv|"
                        r"fotoe|photoe|reed|pressostato|termostato|flutuador)")
_NORMALMENTE = re.compile(r"\bnormal(?:mente|ly)[\s-]+(abert|open|fechad|closed)")

# Leituras da versão 3 do REGRAS.md
SEM_MINIMO = float("-inf")  # "até 165 cm", "pressão máx. 16 bar": só se sabe o máximo (3.10, 3.12)
_COR_DA_LUZ = re.compile(r"(?<![\w.,])([1-9]\d{3,4}|[1-9]\.\d{3})\s?k\b")  # "6500K", "6.500 K": a cor da luz (3.2)
# a altura (3.2, 3.10): "altura 1,5 m", "tripé de 1,5m de altura", "tripé regulável de 0,9 a 1,6 m", "tripé até 165 cm".
# A medida a seguir a "tripé" é a altura dele
_ALTURA = re.compile(
    rf"\b(?:altura|height|tripes?)\b(?:\s+(?!de\b|ate\b|max)[a-z]+){{0,2}}\s*(?:de\s+|:\s*)?(?:({_MAXIMO})\s*:?\s*)?({_N})\s*"
    rf"(?:(-|\.\.+|a|ate)\s*({_N})\s*)?(mm|cm|m)\b(?:\s+de\s+altura\b)?"
    rf"|{_ANTES}(?:({_MAXIMO})\s*)?({_N})\s*(?:(-|\.\.+|a|ate)\s*({_N})\s*)?(mm|cm|m)\s+de\s+altura\b")
# a temperatura (3.12): "70 °C", "-20 a +70 °C", "temperatura máx. 80 ºC" (_preparar escreve o "°C" como "grauc")
_TEMPERATURA = re.compile(rf"(?:({_MAXIMO})\s*:?\s*)?([-+]?\s?(?:{_N}))\s*(?:(\.\.+|a|ate|~|-|/)\s*([-+]?\s?(?:{_N}))\s*)?grauc\b")
# opções em modelos diferentes (3.13): "disponível em 24 V ou 230 V", "disponível em 24, 48 e 230 V"
_UN_MODELO = r"(?:v|vac|vdc|a|ma|w|kw|va|kva|hz|bar|mm|cm|m)"
_DISPONIVEL = re.compile(rf"\bdisponive(?:l|is)\s+(?:em|nas?\s+versoes?(?:\s+de)?)\s+"
                         rf"((?:{_N})\s*(?:{_UN_MODELO})?(?:\s*(?:,|\be\b|\bou\b|/)\s*(?:{_N})\s*(?:{_UN_MODELO})?)*)\b")
_OU_MODELOS = re.compile(rf"{_ANTES}({_N})\s*({_UN_MODELO})?\s+ou\s+({_N})\s*({_UN_MODELO})\b")
# "até 2 m", "máx. 10 A": um valor de que só se sabe o máximo (não depois de outro número: "de 0,9 até 1,6 m")
_ATE = re.compile(rf"(?<!\d\s)(?<![\d.,])\b{_MAXIMO}\s*:?\s*(?:de\s+)?({_N})\s*"
                  rf"({'|'.join(sorted(_UNIDADES, key=len, reverse=True))})\b")
# "/" só diz opções do mesmo produto na tensão, AC/DC, PNP/NPN, NO/NC e frequência (3.13): noutras grandezas, dois
# valores com "/" ficam por confirmar
_OPCOES_COM_BARRA = ("V", "_V", "Hz")


def _n(x: float, arred: bool = False) -> str:
    """arred: o valor veio de uma conversão (145 psi = 9,9974 bar): sem as casas que ninguém escreveu."""
    if arred:
        x = float(f"{x:.4g}")
    return f"{x:g}".replace(".", ",")


def _preparar(texto: str) -> str:
    texto = re.sub(r"[ØøΦ⌀]\s?", " diametro ", texto or "")  # sem_acentos apagava o símbolo
    texto = re.sub(r"[Δ∆]", "d", texto)  # "IΔn": sem isto ficava "In", a corrente nominal
    texto = re.sub(r"\s*[°º]\s*([CcFf])\b", r" grau\1 ", texto)  # "70 °C": sem_acentos apagava o "°"
    return " " + re.sub(r"(?<=[a-z])\.(?=\d)", ". ", sem_acentos(texto)) + " "  # "D.20 mm"


@lru_cache(maxsize=4096)
def _contexto(texto: str) -> frozenset:
    """O que o texto diz que é, quando isso muda o significado de um valor sem rótulo."""
    t = _preparar(texto)
    return frozenset(k for k, p in (("dif", _DIF_PALAVRA), ("spd", _DESCARREGADOR), ("contactor", _CONTACTOR))
                     if p.search(t))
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
    # uma linha por característica pedida: (característica, pedido, encontrado, estado), estado CONFERE, MUDA,
    # NAO_CONFERE ou POR_CONFIRMAR (3.1)
    medidas: tuple[tuple[str, str, str, str], ...] = ()
    # num contactor, o pedido não diz AC nem DC e o produto diz ("Bobina 24 V AC; o pedido não indica AC ou DC"). Só
    # informa: não muda a confiança
    nota: str = ""
    # as flexíveis que mudam dentro do limite (3.1): "6500 K em vez de 6000 K"
    muda: tuple[str, ...] = ()
    # as mínimas que conferem por serem superiores (4.10): "10 A, pediu 5 A"; e as dimensões a mais (3.9)
    acima: tuple[str, ...] = ()
    # avisos que não mudam o estado: "Merlin Gerin é hoje Schneider Electric", "Atenção: o nome diz 24 V, a página 12 V"
    avisos: tuple[str, ...] = ()

    @property
    def cumpre(self) -> bool:
        return not self.diferentes and not self.em_falta and not self.muda


# Entre o pedido inicial e as respostas às perguntas ("caixa para raspberry pi 5 · Plástico ABS Com dissipadores"):
# as respostas contam como o resto do texto (2.14); o pedido inicial é o que a avaliação testa (10.3)
SEP_AFINAR = " · "


def pedido_inicial(pedido: str) -> str:
    """O que a pessoa escreveu, sem as respostas às perguntas (para a avaliação)."""
    return (pedido or "").split(SEP_AFINAR.strip())[0].strip()


def _ler_v3(c: dict, tirar, chave, por) -> None:
    """As leituras da versão 3 do REGRAS.md, dentro de _ler: cor da luz, altura, temperatura, modelos diferentes ("ou",
    "disponível em") e valores de que só se sabe o máximo ("até 2 m")."""
    def cor_da_luz(m: re.Match) -> None:
        k = _num(m[1])
        if 1000 <= k <= 20000:
            c["K"].add((k, k))
        else:
            return False
    tirar(_COR_DA_LUZ, cor_da_luz)

    def altura(m: re.Match) -> None:
        g = m.groups()
        mx, a, sep, b, un = g[0:5] if g[1] else g[5:10]
        f = _PARA_MM[un]
        if b is not None:
            c["altura"].add((_num(a) * f, _num(b) * f))
            c["_regulavel"].add(("altura", (_num(a) * f, _num(b) * f)))
        elif mx:
            c["altura"].add((SEM_MINIMO, _num(a) * f))
            c["_ate"].add(("altura", (SEM_MINIMO, _num(a) * f)))
        else:
            c["altura"].add((_num(a) * f,) * 2)
    tirar(_ALTURA, altura)

    def temperatura(m: re.Match) -> None:
        a = _num(m[2].replace(" ", "").lstrip("+"))
        if m[4] is not None:
            b = _num(m[4].replace(" ", "").lstrip("+"))
            if m[3] == "/":
                c["_barra"].add(("°C", (a, a), (b, b), f"{_n(a)}/{_n(b)} °C"))
            else:
                c["°C"].add((min(a, b), max(a, b)))
                c["_funcionamento"].add(("°C", (min(a, b), max(a, b))))
        elif m[1]:
            c["°C"].add((SEM_MINIMO, a))
            c["_ate"].add(("°C", (SEM_MINIMO, a)))
        else:
            c["°C"].add((a, a))
    tirar(_TEMPERATURA, temperatura)

    def modelos(numeros: list[tuple[str, str | None]]) -> None:
        un = None
        for _, u in reversed(numeros):  # "24, 48 e 230 V": a unidade do último vale para todos
            un = u or un
            if un is None:
                return
        un = _UNIDADES.get(un.removesuffix("ac").removesuffix("dc") if un in ("vac", "vdc") else un)
        if un is None:
            return
        tipo, f = chave(un)
        for n, _ in numeros:
            c["_modelos"].add((tipo, (_num(n) * f,) * 2))
    tirar(_DISPONIVEL, lambda m: modelos(re.findall(rf"({_N})\s*({_UN_MODELO})?", m[1])))
    tirar(_OU_MODELOS, lambda m: modelos([(m[1], m[2]), (m[3], m[4])]))

    def ate(m: re.Match):
        un = _UNIDADES[m[2]]
        if un not in _FAMILIA and un not in ("mm", "cm", "m"):
            return False
        tipo, f = chave(un)
        v = (SEM_MINIMO, _num(m[1]) * f)
        por(tipo, v, un, f"até {_n(_num(m[1]))} {un}")
        c["_ate"].add((tipo, v))
    tirar(_ATE, ate)


def _num(s: str) -> float:
    if re.fullmatch(r"[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?", s):
        s = s.replace(".", "")
    return float(s.replace(",", "."))


# 3.24: os números dentro de um código ("6EP1333-2BA20", "MNH1H-2-3/8-MS", "PUN-12X2-BL") não são medidas. As
# designações normalizadas de roscas e cabos, reconhecidas pelo formato, continuam a ler-se ("G1/4", "M12", "3G2,5")
_DESIGNACAO = re.compile(r"(?i)(?:g|r|rc|rp|bspp?|bspt|nptf?)\s?\d+(?:[.,]\d+)?(?:/\d+)?(?:\s?\d/\d+)?\"?"
                         r"|m\d+(?:[.,]\d+)?(?:\s?x\s?\d+(?:[.,]\d+)?)?"
                         r"|\d+\s?[gx]\s?\d+(?:[.,]\d+)?(?:\s?mm2?)?")
_PEDACO_DE_CODIGO = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-./,]*[A-Za-z0-9]")


def codigos_no_texto(texto: str) -> list[str]:
    """Os códigos escritos num texto (com letras e algarismos, ou só algarismos e pelo menos 6), sem as designações de
    roscas e cabos (3.24)."""
    out = []
    # a vírgula entre letra e algarismo separa ("24V,5A"); entre algarismos é decimal ("3G2,5")
    pedacos = [p for w in _PEDACO_DE_CODIGO.findall(texto or "") for p in re.split(r"(?<=[A-Za-z]),|,(?=[A-Za-z])", w)]
    for w in pedacos:
        # um código tem um pedaço com letras e algarismos juntos ("2BA20", "MNH1H"), ou só algarismos e pelo menos 6;
        # "2-wire", "DC/10" e "QS-8" não ("DC/10" é "24 V DC/10 A")
        misto = any(re.search(r"[A-Za-z]", p) and re.search(r"\d", p) for p in re.split(r"[-/.]", w))
        if not (misto or re.fullmatch(r"\d{6,}", w)):
            continue
        if _DESIGNACAO.fullmatch(w) or not looks_like_code(w):
            continue
        out.append(w)
    return out


# dentro de um código, só as designações de roscas e de cabos com "G" ("QS-G1/4-8" diz G1/4; "PUN-12X2" não diz nada)
# (a rosca com a barra: "G38" num código Festo é G3/8, mas pelo formato não se distingue de outra coisa)
_DESIGNACAO_NO_CODIGO = re.compile(r"(?i)(?:g|r|rc|rp|bspp?|bspt|nptf?)\d+/\d+|m\d+(?:[.,]\d+)?(?:x\d+(?:[.,]\d+)?)?"
                                   r"|\d+g\d+(?:[.,]\d+)?")


def _sem_codigos(t: str, texto: str) -> str:
    """t (já preparado) sem os códigos do texto: o que está dentro deles não se lê como medida, exceto as designações
    de roscas e cabos, reconhecidas pelo formato (3.24)."""
    for w in sorted(set(codigos_no_texto(texto)), key=len, reverse=True):
        fica = " ".join(p for p in re.split(r"-", w) if _DESIGNACAO_NO_CODIGO.fullmatch(p))
        t = re.sub(rf"(?<![a-z0-9]){re.escape(sem_acentos(w))}(?![a-z0-9])", f" {sem_acentos(fica)} ", t)
    return t


def _ler(texto: str, ctx: frozenset = frozenset(), pedido: bool = False) -> dict[str, set]:
    """As características escritas num texto, por tipo: {"A": {(16, 16)}, "curva": {"C"}, "cor": {"azul"}}. Os tipos que
    começam por "_" só ajudam a confirmar: não são exigências. ctx: o contexto da comparação (ver _contexto), que vale
    também para este texto ("dif": o pedido ou o produto é um diferencial). pedido: o texto é o pedido."""
    t = _preparar(texto)
    c: dict[str, set] = defaultdict(set)
    dif = "dif" in ctx or bool(_DIF_PALAVRA.search(t))
    spd = "spd" in ctx or bool(_DESCARREGADOR.search(t))
    contactor = "contactor" in ctx or bool(_CONTACTOR.search(t))

    def por(tipo: str, v: tuple, un: str | None, escrito: str) -> None:
        c[tipo].add(v)
        if un in _FAMILIA:
            c["_escrito"].add((tipo, v, un, escrito))

    def chave(un: str) -> tuple[str, float]:
        """A grandeza de um valor sem rótulo, e o fator para a unidade dela."""
        if un in ("mm", "cm", "m"):
            return "mm", _PARA_MM[un]
        fam = _FAMILIA.get(un)
        if fam is None:
            return un, 1.0
        if un == "mA":
            tipo = "mA" if dif else "A"  # fora de um diferencial, 500 mA é uma corrente
        elif un == "kA":
            tipo = "descarga" if spd else "kA"  # num descarregador, kA sem rótulo não é poder de corte
        else:
            tipo = {"I": "A", "U": "V", "P": "W", "S": "VA", "p": "bar"}[fam]
        return tipo, _F[un] / _F[_UN_CHAVE[tipo]]

    def valores(tipo: str, f: float, a: float, sep: str | None, b: float | None, un: str) -> None:
        if b is None:
            por(tipo, (a * f, a * f), un, f"{_n(a)} {un}")
        elif sep != "/" and a < b:
            por(tipo, (a * f, b * f), un, f"{_n(a)}-{_n(b)} {un}")
        elif sep == "/" and tipo not in _OPCOES_COM_BARRA:  # "16/20 A": não se sabe se são opções (3.13)
            c["_barra"].add((tipo, (a * f, a * f), (b * f, b * f), f"{_n(a)}/{_n(b)} {un}"))
        else:
            por(tipo, (a * f, a * f), un, f"{_n(a)} {un}")
            por(tipo, (b * f, b * f), un, f"{_n(b)} {un}")

    def tirar(padrao: re.Pattern, ler) -> None:
        """Lê e apaga, para o mesmo pedaço não contar como duas coisas."""
        nonlocal t

        def um(m: re.Match) -> str:
            return " " if ler(m) is not False else m[0]
        t = padrao.sub(um, t)

    disjuntor, diferencial, cabo = (bool(p.search(t)) for p in (_DISJUNTOR, _DIFERENCIAL, _E_CABO))
    t = _sem_codigos(t, texto)  # o tipo lê-se também pelo código ("5SY4116"); as medidas não (3.24)

    # 1. o que se parece com outras coisas e tem de sair primeiro
    tirar(_USO, lambda m: None)
    tirar(_SINAL, lambda m: c["sinal"].add(f"{m[1]}-20 mA"))
    # saídas e sensores: NO/NC, número de fios, alcance e comprimento do cabo (antes das medidas soltas)
    if _COM_SAIDA.search(t):
        for m in _NO_NC.finditer(texto or ""):
            c["contacto"].add("NO" if m[1] in "OA" else "NC")
    tirar(_NORMALMENTE, lambda m: c["contacto"].add("NO" if m[1] in ("abert", "open") else "NC"))
    tirar(_FIOS, lambda m: c["fios"].add(m[1]))
    tirar(re.compile(r"\b(single|1|three|3)[\s-]?phase\b"),
          lambda m: c["fases"].add("monofásico" if m[1] in ("single", "1") else "trifásico"))
    tirar(_ALCANCE, lambda m: c["alcance"].add((_num(m[2]) * _PARA_MM[m[3]],) * 2) if not m[1] else (
        c["alcance"].add((SEM_MINIMO, _num(m[2]) * _PARA_MM[m[3]])),
        c["_ate"].add(("alcance", (SEM_MINIMO, _num(m[2]) * _PARA_MM[m[3]])))))
    tirar(_CABO_COMPRIDO, lambda m: c["comprimento do cabo"].add(
        (_num(m[1] or m[3]) * _PARA_MM[m[2] or m[4]],) * 2))
    _ler_v3(c, tirar, chave, por)

    def ue(m: re.Match) -> None:
        itens = re.findall(rf"({_N})(?:\s*(kv|v)\b)?", m[1])
        un = None
        for n, u in reversed(itens):  # "230/400V": o 230 também é em V
            un = _UNIDADES[u] if u else un
            if un is None:
                continue
            v = _num(n) * _F[un]
            por("V", (v, v), un, f"{_n(_num(n))} {un}")
            c["_Ue"].add((v, v))
    tirar(_UE, ue)

    def rotulado(m: re.Match):
        un = _UNIDADES[m[5]]
        if _FAMILIA[un] != _FAM_ROTULO[m[1]]:
            return False  # "In 16 a 230 V": não é um valor com rótulo
        rot = _ROTULOS[m[1]]
        if rot is None:
            return None  # Ics, Icw, Up, Uc: não se comparam nem passam por outra grandeza
        tipo = {"In": "In descarga" if spd else "A", "IΔn": "mA", "kA": "descarga" if spd else "kA"}.get(rot, rot)
        valores(tipo, _F[un] / _F[_UN_CHAVE[tipo]], _num(m[2]), m[3], _num(m[4]) if m[4] else None, un)
    tirar(_ROTULADO, rotulado)
    tirar(_ALIMENTACAO, lambda m: c["corrente"].add("AC"))
    for tipo, molde in _MOLDES:
        tirar(molde, lambda m, tipo=tipo: c[tipo].add(m[1].upper() if tipo != "fases" else m[1] + "fásico"))
    tirar(_CABO, lambda m: c["cabo"].add("".join(x for x in m.groups() if x).upper()))
    t = _TENSAO.sub(lambda m: f"{m[1]}v {m[2]} ", t)

    # 2. pneumática e mecânica: rosca, diâmetro, curso, comprimento e pressão (antes das polegadas e dos lados)
    rosca = lambda m: c["rosca"].add("G" + m[1].replace(" ", " "))  # noqa: E731
    tirar(_ROSCA_NPT, lambda m: c["rosca"].add(next(x for x in m.groups() if x) + " NPT"))
    tirar(_ROSCA_R, lambda m: c["rosca"].add("R" + next(x for x in m.groups() if x)))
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
        un = _UNIDADES[m[3]] if m[3] else None
        a, b = _num(m[1]), _num(m[2]) if m[2] else None
        if b is None and re.search(r"\bmax", m[0]):  # "pressão máxima 16 bar": o máximo suportado (3.12)
            f = _PARA_BAR[un] if un else 1.0
            por("bar", (SEM_MINIMO, a * f), un, f"máx. {_n(a)} {un or 'bar'}")
            c["_ate"].add(("bar", (SEM_MINIMO, a * f)))
            return
        if un is None:  # sem unidade: bar, como sempre (não se escreve de onde veio)
            c["bar"] |= {(a, a)} if b is None else {(a, b)} if a < b else {(a, a), (b, b)}
            return
        valores("bar", _PARA_BAR[un], a, "-" if b is not None else None, b, un)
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
    def contactos(m: re.Match) -> None:
        c["contactos"].add(m[1] + ("NA" if m[2] in "ao" else "NF"))
        c["_contacto"].add("NO" if m[2] in "ao" else "NC")  # "1 NO" numa ficha de sensor confirma a saída NO
    tirar(_CONTACTOS, contactos)

    # 5. números com unidade, cada um na sua grandeza e na unidade dela (os comprimentos em mm, as pressões em bar)
    if contactor:
        def junto(m: re.Match) -> str:
            n, u, pot = (m[2], m[3], m[1]) if m[1] else (m[4], m[5], m[6])
            un = _UNIDADES[u]
            v = _num(n) * _F[un]
            # no produto só confirma (nunca dá "Não confere"); no pedido continua a ser exigida
            por("V" if pedido else "_V", (v, v), un, f"{_n(_num(n))} {un}")
            return f" {pot} "
        t = _V_E_POTENCIA.sub(junto, t)

    def medida(m: re.Match) -> None:
        a, sep, b, un = _num(m[1]), m[2], m[3], _UNIDADES[m[4]]
        tipo, f = chave(un)
        if b is not None and sep in ("a", "ate") and (un not in _NAO_E_AMPERE or a >= _num(b)):
            por("A", (a, a), "A", f"{_n(a)} A")  # "16 A 230 V" e "9A 4kW": não é "de 16 a 230 V" nem "de 9 a 4 kW"
            valores(tipo, f, _num(b), None, None, un)
            return
        valores(tipo, f, a, sep, _num(b) if b is not None else None, un)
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
    if re.search(r"\b(?:direct|continuous)\s+current\b", t):
        c["corrente"].add("DC")
    if re.search(r"\balternating\s+current\b", t):
        c["corrente"].add("AC")
    for nome, molde in _MONTAGEM:
        if molde.search(t):
            c["montagem"].add(nome)
    if c["Hz"] and not c["corrente"]:
        c["corrente"].add("AC")
    c["_soltos"] = {(_num(x),) * 2 for x in _SOLTO.findall(t)}  # números sem unidade: "VD 20", "/24DC/ 5"
    if cabo and len(c["_soltos"]) == 1 and not (c["mm2"] or c["_mm2"]):
        c["mm2"] = c.pop("_soltos")  # "H07V-K FV 25 Azul"
    if pedido:  # as palavras que nenhuma regra leu: ver _por_reconhecer
        c["_resto"] = {w for w in re.findall(r"[a-z]+", t) if len(w) >= 4}
    return {k: v for k, v in c.items() if v}


@lru_cache(maxsize=256)  # o mesmo pedido compara-se com dezenas de produtos. Só para ler: quem chama não altera o resultado
def caracteristicas(texto: str, ctx: frozenset = frozenset()) -> dict[str, set]:
    """As características de um texto, escritas como nas lojas ("1P 16A") ou como se fala ("um polo de 16 amperes").
    ctx: ver _ler. Sem as palavras que nenhuma regra leu: essas dá-as _lidas_e_resto."""
    return {k: v for k, v in _lidas_e_resto(texto, ctx).items() if k != "_resto"}


@lru_cache(maxsize=256)
def _lidas_e_resto(texto: str, ctx: frozenset = frozenset()) -> dict[str, set]:
    """Como caracteristicas, e em "_resto" as palavras que nenhuma regra leu (ver _por_reconhecer)."""
    c = _ler(texto, ctx, pedido=True)
    falado = simplify_query(texto)
    if falado != texto:
        lido = _ler(falado, ctx, pedido=True)
        for k, v in lido.items():
            c[k] = c.get(k, set()) | v
        # por ler fica só o que nenhuma das duas formas leu ("dezasseis" em "dezasseis amperes" leu-se como 16 A)
        resto = c.pop("_resto", set()) & lido.get("_resto", set())
        if resto:
            c["_resto"] = resto
    return c


_COM_SOLTOS = ("mm", "mm2", "A", "W", "módulos", "diâmetro", "curso", "comprimento")  # escritas muitas vezes sem unidade
# um produto que diz "32 mm" também diz o diâmetro 32 (e "4 mm" o alcance, "2 m" o comprimento do cabo)
_EM_MM = ("diâmetro", "curso", "comprimento", "alcance", "comprimento do cabo", "altura")

CONFERE, NAO_CONFERE, POR_CONFIRMAR, MUDA = "Confere", "Não confere", "Por confirmar", "Muda"

# Intervalos (3.11): só cobrem o pedido nas tensões de alimentação, nas temperaturas e pressões de funcionamento, nas
# medidas reguláveis e nas gamas de regulação (relés térmicos, disjuntores-motor). Num disjuntor ou fusível, um intervalo
# de correntes é uma série de modelos. Os outros intervalos ficam por confirmar.
_COBREM = ("V", "_V", "°C", "bar", "altura")
_REGULACAO = re.compile(r"\brele\w*\s+termic|\btermic\w*\s+(?:de\s+)?(?:protec|sobrecarga)|\bdisj\w*[\s-]+(?:de\s)?motor|"
                        r"\bguarda[\s-]?motor|\bgv[23]|\bregula|\bajust|\bthermal\s+overload|\boverload\s+relay|"
                        r"\bmotor\s+protection")
_SERIE_DE_CALIBRES = re.compile(r"\bdisj|\bmcb\b|\bcircuit\s+breaker|\bfusiv|\bfuse")
# "máx." é mínima (3.12) só nestas grandezas sem rótulo próprio: a pressão e a temperatura (o isolamento tem rótulo, Ui;
# a corrente máxima de contacto não se distingue da corrente: fica por confirmar)
_MINIMA_COM_MAXIMO = ("bar", "°C")
_DESIGNACOES = ("IP", "IK", "lados")  # tuplos que não são intervalos


def _e_par(v) -> bool:
    return isinstance(v, tuple) and len(v) == 2 and all(isinstance(x, float) for x in v)


def _separar(c: dict, regulacao: bool, serie: bool) -> tuple[dict, dict]:
    """Tira das características de um texto os valores que não confirmam um pedido sozinhos e devolve-os à parte, por
    grandeza, com o porquê: "ate" (só se sabe o máximo, 3.10 e 3.12), "serie" (um intervalo de calibres num disjuntor,
    3.11), "intervalo" (um intervalo que não cobre, 3.11), "modelo" (modelos diferentes, 3.13) e "barra" (dois valores
    com "/" que podem não ser opções, 3.13)."""
    if not c:
        return c, {}
    out = defaultdict(set, {k: set(v) for k, v in c.items()})
    esp: dict[str, list] = defaultdict(list)
    for tipo, vals in c.items():
        if (tipo.startswith("_") and tipo != "_V") or tipo in _DESIGNACOES:
            continue
        for v in vals:
            if not _e_par(v) or v[0] == v[1]:
                continue
            if v[0] == SEM_MINIMO:
                if tipo in _MINIMA_COM_MAXIMO:
                    continue
                kind = "ate"
            elif tipo in _COBREM or (tipo == "A" and regulacao):
                continue
            else:
                kind = "serie" if tipo == "A" and serie else "intervalo"
            out[tipo].discard(v)
            esp[tipo].append((kind, v, ""))
    modelos: dict[str, list] = defaultdict(list)
    for tipo, v in c.get("_modelos", ()):
        modelos[tipo].append(v)
    for tipo, vs in modelos.items():
        txt = " ou ".join(_escrever(tipo, v) for v in sorted(vs))
        esp[tipo] += [("modelo", v, txt) for v in vs]
    for tipo, a, b, txt in c.get("_barra", ()):
        esp[tipo] += [("barra", a, txt), ("barra", b, txt)]
    return out, esp


def _especiais(tipo: str, esp: dict, dif: bool) -> list:
    chaves = (*_chaves(tipo, dif), "_" + tipo, *(("mm",) if tipo in _EM_MM else ()))
    return [e for k in chaves for e in esp.get(k, ())]


def _distancia_a(q: tuple, v: tuple) -> float:
    """Quanto falta a v (um valor ou um intervalo) para chegar a q."""
    return max(v[0] - q[0], q[1] - v[1], 0.0)


def _no_limite(q: tuple, v: tuple, limite: float, pct: bool) -> bool:
    """Uma flexível: v está dentro do limite de q (3.2)?"""
    return _distancia_a(q, v) <= (abs(q[1]) * limite / 100 if pct else limite) + 1e-9
_NOMES = {"A": "corrente", "V": "tensão", "mA": "sensibilidade", "kA": "poder de corte", "mm": "medida", "mm2": "secção",
          "bar": "pressão", "W": "potência", "kW": "potência", "kVA": "potência", "VA": "potência", "corrente": "AC/DC",
          "lados": "dimensões", "condutores": "condutores", "polos": "polos", "curva": "curva", "tipo": "tipo",
          "cor": "cor", "polegadas": "polegadas", "IP": "proteção", "IK": "proteção ao choque", "cabo": "tipo de cabo",
          "vias": "vias", "contactos": "contactos", "montagem": "montagem", "Hz": "frequência", "lm": "fluxo luminoso",
          "casquilho": "casquilho", "saída": "saída", "fases": "fases", "conector": "conector", "categoria": "categoria",
          "PG": "bucim", "rosca": "rosca", "diâmetro": "diâmetro", "curso": "curso", "comprimento": "comprimento",
          "Icu": "poder de corte (Icu)", "Icn": "poder de corte (Icn)", "Inc": "corrente condicional de curto-circuito (Inc)", "Ui": "tensão de isolamento",
          "Uimp": "tensão de impulso", "Imax": "corrente máxima de descarga", "Iimp": "corrente de impulso",
          "In descarga": "corrente nominal de descarga", "descarga": "corrente de descarga", "sinal": "sinal",
          "contacto": "contacto (NO/NC)", "fios": "fios", "alcance": "alcance", "comprimento do cabo": "comprimento do cabo",
          "gama": "gama", "K": "cor da luz", "altura": "altura", "°C": "temperatura"}
# Por confirmar: o que o produto diz de parecido, para se ver porque não se compara (só Icn quando se pede Icu...)
_RELACIONADOS = {"kA": ("Inc",), "Icu": ("Icn", "kA"), "Icn": ("Icu", "kA"), "descarga": ("Imax", "Iimp", "In descarga", "descarga"),
                 "Imax": ("Iimp", "In descarga", "descarga"), "Iimp": ("Imax", "In descarga", "descarga"),
                 "In descarga": ("Imax", "Iimp", "descarga"), "V": ("_V",)}


def nome_da_medida(tipo: str) -> str:
    return _NOMES.get(tipo, tipo)


def _dentro(quer: tuple, v: tuple, tol: float = _TOL) -> bool:
    return v[0] - tol * abs(v[0]) - 1e-9 <= quer[0] and quer[1] <= v[1] + tol * abs(v[1]) + 1e-9


def _chaves(tipo: str, dif: bool = False) -> tuple[str, ...]:
    """Onde se procura no produto o que o pedido diz deste tipo: o poder de corte sem rótulo aceita o Icu e o Icn, e num
    diferencial também o Inc (que é outra grandeza: mostra-se "Inc")."""
    if tipo == "kA":
        return ("kA", "Icu", "Icn", "Inc") if dif else ("kA", "Icu", "Icn")
    return (tipo,)


def _cumpre(tipo: str, quer, tem: dict[str, set], tol: float = _TOL, dif: bool = False) -> bool:
    if tipo == "descarga":
        return False  # kA sem rótulo num descarregador: Imax, Iimp ou In, não se sabe
    valores = tem.get("_" + tipo, set()).union(*(tem.get(k, set()) for k in _chaves(tipo, dif)))
    if tipo in _EM_MM:
        valores = valores | tem.get("mm", set())
    if tipo == "rosca" and isinstance(quer, str) and quer.endswith('"'):  # "rosca 1/4" também é G1/4
        return quer in valores or "G" + quer.rstrip('"') in valores
    if isinstance(quer, tuple) and tipo != "lados":
        if tipo in _COM_SOLTOS:
            valores = valores | tem.get("_soltos", set())
        return any(_dentro(quer, v, tol) for v in valores)
    if tipo == "lados":  # "100x100" numa caixa de 100x100x50
        return any(not _sobra(quer, v) for v in valores)
    if tipo in ("IP", "IK"):  # uma proteção maior também serve (mínima, 3.2)
        return any(len(v) == len(quer) and all(a >= b for a, b in zip(v, quer)) for v in valores)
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


def _escrever(tipo: str, v, un: str | None = None) -> str:
    """un: a unidade em que se mostra (a do pedido); por omissão, a da grandeza."""
    n = _n
    if _e_par(v) and v[0] == SEM_MINIMO:  # "até 1,65 m", "altura até 1,65 m"
        txt = _escrever(tipo, (v[1], v[1]), un)
        return f"{tipo} até {txt[len(tipo) + 1:]}" if txt.startswith(tipo + " ") else f"até {txt}"
    if tipo in _UN_CHAVE and isinstance(v, tuple):
        base, arred = _UN_CHAVE[tipo], False
        if un and un != base and _FAMILIA.get(un) == _FAMILIA[base]:
            k, arred = _F[base] / _F[un], True
            v = (v[0] * k, v[1] * k)
        else:
            un = base
        return (n(v[0], arred) if v[0] == v[1] else f"{n(v[0], arred)}-{n(v[1], arred)}") + f" {un}"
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
    if tipo == "fios":
        return f"{v} fios"
    return f"{tipo}{v}" if tipo in ("IP", "IK", "PG") else v


def _escrito(c: dict, tipo: str, v) -> tuple[str | None, str | None]:
    """(unidade, texto) com que o valor veio escrito: ("A", "0,03 A")."""
    for e in c.get("_escrito", ()):
        if e[0] == tipo and e[1] == v:
            return e[2], e[3]
    return None, None


def _mostrar(tipo: str, v, c: dict | None = None) -> str:
    """O valor como foi escrito em c (a unidade do pedido)."""
    return _escrever(tipo, v, _escrito(c, tipo, v)[0] if c else None)


def _juntar(tipo: str, valores: Iterable, c: dict | None = None) -> str:
    return " e ".join(sorted(_mostrar(tipo, v, c) for v in valores))


def _do_produto(tipo: str, v, un: str | None, tem: dict, chave: str | None = None) -> str:
    """Um valor do produto (na chave `chave` dele), na unidade do pedido, com o rótulo e como estava escrito:
    "30 mA (escrito 0,03 A)", "10 kA (Icu)"."""
    chave = chave or tipo
    txt = _escrever(chave if chave in _UN_CHAVE else tipo, v, un)
    extra = [_ROTULO_CHAVE[chave]] if chave != tipo and chave in _ROTULO_CHAVE else []
    escrito = _escrito(tem, chave, v)[1]
    if escrito and escrito != txt:
        extra.append(f"escrito {escrito}")
    return f"{txt} ({', '.join(extra)})" if extra else txt


def _encontrado(tipo: str, q, un: str | None, tem: dict, tol: float, dif: bool = False) -> str | None:
    """O valor do produto que cumpre q, escrito como _do_produto (só nas grandezas com unidade)."""
    if tipo not in _UN_CHAVE or not isinstance(q, tuple):
        return None
    for k in (*_chaves(tipo, dif), "_" + tipo):
        for v in sorted(tem.get(k, ())):
            if _dentro(q, v, tol):
                return _do_produto(tipo, v, un, tem, k)
    return None


def _relacionados(tipo: str, un: str | None, tem: dict) -> str:
    """Por confirmar: o que o produto diz de parecido ("Icn 6 kA", "400 V junto à potência")."""
    partes = []
    for k in _RELACIONADOS.get(tipo, ()):
        for v in sorted(tem.get(k, ())):
            txt = _do_produto(k, v, un, tem)
            partes.append(f"{_ROTULO_CHAVE[k]} {txt}" if k in _ROTULO_CHAVE else
                          f"{txt} junto à potência" if k == "_V" else f"{txt} sem rótulo")
    return "; ".join(partes)


# o nome do produto pode trazer mais do que um valor destes e calar o que se pediu (a tensão dos contactos e a da bobina):
# se a página falar do valor pedido, fica por confirmar em vez de diferente
_A_CONFIRMAR_NA_PAGINA = ("V", "corrente", "W", "kW", "mm", "cm", "m", "vias", "contactos", "montagem")


def marcas_em(texto: str, marcas: Collection[str] = MARCAS_COMUNS) -> list[str]:
    """As marcas que o texto nomeia ("contactor 9A Schneider" -> ["schneider"]), também com um pequeno erro
    ("Telemecanqiue" -> ["telemecanique"])."""
    return [m for t in tokens(texto) if (m := marca_reconhecida(t, marcas))]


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


def contexto_da_telemecanique(pedido: str) -> str | None:
    """3.22: "comando" se o pedido for de um aparelho de comando (aí a Telemecanique é Schneider Electric), "sensor" se
    for de um sensor (a marca própria Telemecanique Sensors); None nos outros."""
    regras = parametros.atual()
    o_que = sem_acentos(o_que_se_pede(pedido) or pedido).lower()
    if any(re.search(rf"\b{re.escape(w)}", o_que) for w in regras.telemecanique_comando):
        return "comando"
    if any(re.search(rf"\b{re.escape(w)}", o_que) for w in regras.telemecanique_sensores):
        return "sensor"
    return None


def marcas_de_hoje(pedido: str, marcas: Collection[str] = MARCAS_COMUNS) -> list[str]:
    """As marcas que o pedido diz, pelo nome de hoje e sem repetidas (3.20, 3.22): "Merlin Gerin" -> "schneider";
    "Telemecanique" num aparelho de comando -> "schneider"."""
    antigas = {chave_marca(k): chave_marca(v) for k, v in parametros.atual().marcas_antigas.items()}
    comando = contexto_da_telemecanique(pedido) == "comando"
    out: list[str] = []
    for m in marcas_em(pedido, {*marcas, *antigas}):
        m = antigas.get(m, m)
        m = "schneider" if comando and m == "telemecanique" else m
        if m not in out:
            out.append(m)
    return out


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


# Palavras do pedido que não são características: rótulos de um valor que já se compara ("tensão 24V", "alcance 4mm"),
# palavras de ligação e quantidades. Tudo o resto que as regras não leem é uma característica por reconhecer.
_SO_ROTULOS = frozenset((
    "saida", "saidas", "entrada", "entradas", "output", "input", "tensao", "corrente", "nominal", "gama", "serie",
    "series", "familia", "corpo", "material", "tamanho", "medida", "medidas", "alimentacao", "tipo", "modelo",
    "referencia", "codigo", "marca", "fabricante", "unidade", "unidades", "peca", "pecas", "novo", "nova", "original",
    "rosca", "diametro", "curso", "comprimento", "pressao", "alcance", "cabo", "cable", "fios", "contacto", "contactos",
    "altura", "height",  # a altura lê-se (3.10): o rótulo não é outra característica
    "polos", "polo", "vias", "modulos", "potencia", "frequencia", "ligacao", "montagem", "standard", "normal", "igual",
    "equivalente", "semelhante", "compativel", "urgente", "quantidade", "metro", "metros", "para", "como", "pack",
    "conjunto", "trabalho", "maxima", "maximo", "minima", "minimo", "aprox", "cerca", "outro", "outra", "mesmo", "mesma",
    "dois", "duas", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "with", "from",
    "rapido", "rapida",  # "racor rápido" é o racor de encaixe: não é outra coisa
))
# palavras do pedido em si (quem pede, quando, para quem): nunca dizem como é o material
_SEM_VALOR_TECNICO = frozenset((
    "preciso", "precisamos", "precisa", "necessito", "necessitamos", "queria", "queriamos", "quero", "procuro",
    "procuramos", "pretendo", "pretendemos", "gostaria", "urgente", "urgentes", "urgencia", "favor", "obrigado",
    "obrigada", "orcamento", "orcamentar", "cotacao", "proposta", "encomenda", "encomendar", "comprar", "entregar",
    "entrega", "enviar", "envio", "hoje", "amanha", "semana", "prazo", "cliente", "clientes", "obra", "obras", "stock",
    "disponivel", "disponibilidade", "possivel", "rapidamente", "asap", "please", "urgent"))
# "para" seguido de um lugar ou de um uso ("para o quadro elétrico", "para uso exterior") não conta; seguido de um
# produto, modelo ou série ("caixa para Raspberry Pi 5", "racor para tubo 8 mm") é "compatível com" (2.5)
_PARA_FRASE = re.compile(r"\b(?:para\s+|p/\s*)((?:(?:o|a|os|as|um|uma)\s+)?[^,;.()·]*)")
_ARTIGOS = frozenset(("o", "a", "os", "as", "um", "uma", "de", "do", "da", "dos", "das"))


def _frases_para(t: str, marcas: Collection[str]) -> list[tuple[list[str], bool]]:
    """As frases depois de "para" num texto sem acentos: (palavras, é um produto?). Um lugar ou um uso da lista do
    regras.toml nunca é um produto; fora dela, é um produto o que tiver um tipo de material, uma marca ou um modelo com
    algarismos."""
    lugares = set(parametros.atual().lugares_e_usos)
    out = []
    for m in _PARA_FRASE.finditer(t):
        palavras = [w for w in re.findall(r"[a-z0-9]+", m[1]) if w not in _ARTIGOS]
        if not palavras:
            continue
        lugar = palavras[0] in lugares or " ".join(palavras[:2]) in lugares or " ".join(palavras[:3]) in lugares
        produto = not lugar and bool(re.search(r"\d", m[1]) or any(marca_reconhecida(w, marcas) for w in palavras)
                                     or any(tipo.pedido.search(m[1]) for tipo in TIPOS))
        out.append((palavras, produto))
    return out


def _compativel_com(pedido: str, marcas: Collection[str] = MARCAS_COMUNS) -> set[str]:
    """As palavras do pedido que dizem com que produto tem de ser compatível ("raspberry" em "caixa para Raspberry Pi
    5")."""
    # as respostas às perguntas vêm depois de " · " (2.14): não fazem parte do produto do "para"
    t = " ".join(sem_acentos(pedido.replace("·", ",")).lower().split())
    out = {w for palavras, produto in _frases_para(t, marcas) if produto for w in palavras}
    # sem "para", o modelo do pedido ("Caixa Raspberry Pi5") vale o mesmo (2.15)
    return out or set(re.findall(r"[a-z0-9]+", sem_acentos(modelo_do_pedido(pedido, marcas)).lower()))


_MEDIDA_ESCRITA = re.compile(r"(?i)(?<![\w-])\d+(?:[.,]\d+)?\s*(?:mm2|mm|cm|m|bar|kw|w|vdc|vac|v|ma|a|hz|kg|nm|pol|\")"
                             r"(?![a-z0-9])")


def produto_do_para(pedido: str, marcas: Collection[str] = MARCAS_COMUNS) -> str:
    """2.15: o modelo ou a marca que vem depois de "para" no pedido inicial ("Raspberry Pi 5" em "caixa para Raspberry
    Pi 5"), como está escrito, ou "" (sem "para"; "para" seguido de um lugar, de um uso ou só de um tipo de material)."""
    for m in re.finditer(r"(?i)\b(?:para\s+|p/\s*)(?:(?:o|a|os|as|um|uma)\s+)?([^,;.()·]*)", pedido_inicial(pedido)):
        sem_medidas = _MEDIDA_ESCRITA.sub(" ", m[1])  # "tubo 8 mm" é uma medida, não um modelo
        forte = re.search(r"\d", sem_medidas) or any(marca_reconhecida(w, marcas) for w in re.findall(r"\w+", m[1]))
        if forte and any(produto for _p, produto in _frases_para(" ".join(sem_acentos(m[0]).lower().split()), marcas)):
            return " ".join(m[1].split())  # só um modelo ou uma marca: "para cilindro" é só o uso de um sensor
    return modelo_do_pedido(pedido, marcas)


_NOMES_DE_MEDIDAS = frozenset(("diametro", "curso", "comprimento", "largura", "altura", "profundidade", "seccao",
                               "rosca", "pressao", "potencia", "tensao", "corrente", "tamanho", "medida"))


def modelo_do_pedido(pedido: str, marcas: Collection[str] = MARCAS_COMUNS) -> str:
    """2.15, sem "para": um nome que nenhuma regra conhece seguido de uma versão (2.8), como está escrito no pedido
    inicial: "Raspberry Pi5" em "Caixa Raspberry Pi5". "" se não houver ("cabo cat 6": "cat 6" é do próprio cabo)."""
    inicial = pedido_inicial(pedido)
    # um aparelho da lista do regras.toml ("Raspberry pi", "Arduino"), com a versão a seguir, se houver ("Pi 5", "Pi5")
    base = sem_acentos(inicial).lower()
    for ap in sorted(parametros.atual().aparelhos, key=len, reverse=True):
        m = re.search(rf"(?<![a-z0-9]){re.escape(ap)}(?:\s?-?\d{{1,2}}(?![\d.,]|\s?(?:mm|cm|m|v|a|w|bar)\b))?(?![a-z0-9])", base)
        if m:
            return " ".join(inicial[m.start():m.end()].split())
    desconhecidas = set(_por_reconhecer(inicial, _contexto(inicial), marcas))
    for nome in versoes(inicial):
        if nome in _NOMES_DE_MEDIDAS:  # "diâmetro 32" é uma medida, não uma versão
            continue
        m = re.search(rf"(?i)((?:[\w-]+\s+){{0,2}})({re.escape(nome)}\s?-?\d{{1,2}})(?![a-z0-9])", sem_acentos(inicial))
        if not m:
            continue
        antes = []  # as palavras desconhecidas encostadas à versão ("Raspberry" em "Raspberry Pi5"; não "pneumático
        for w in reversed(m[1].split()):  # Festo diâmetro 32", com "Festo" no meio)
            if w.lower() not in desconhecidas:
                break
            antes.insert(0, w)
        if antes or nome in desconhecidas:
            ini = sem_acentos(inicial).lower().rfind(antes[0].lower(), 0, m.start(2)) if antes else m.start(2)
            return " ".join(inicial[ini:m.end(2)].split())
    return ""


def de_aparelho(pedido: str) -> bool:
    """7.2: o pedido fala de um aparelho da lista do regras.toml (Raspberry Pi, Arduino...)."""
    base = sem_acentos(pedido or "").lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(ap)}(?![a-z])", base) for ap in parametros.atual().aparelhos)


def forte_primeiro(pedido: str) -> str:
    """2.15: o texto a pesquisar com o produto do "para" à frente: "caixa para Raspberry Pi 5 · Preto" ->
    "Raspberry Pi 5 caixa · Preto". Sem ele, o pedido como está."""
    y = produto_do_para(pedido)
    if not y:
        return pedido
    inicial = pedido_inicial(pedido)
    resto = (pedido or "")[len(inicial):] if (pedido or "").startswith(inicial) else ""
    x = re.sub(rf"(?i)\s*(?:\b(?:para\s+|p/\s*)(?:(?:o|a|os|as|um|uma)\s+)?)?{re.escape(y)}", " ", inicial, count=1)
    return " ".join(f"{y} {x}".split()) + resto


def tem_o_produto_do_para(pedido: str, nome: str) -> bool:
    """2.15: o nome diz o produto do "para". Se ele tem um código de modelo ("S7-1200", "LC1D09", "5420"), é o código
    que tem de lá estar, com ou sem separadores (dizer só "Siemens" não chega); senão, uma palavra dele com 3 ou mais
    caracteres ("raspberry"). Sem "para" um produto, True."""
    y = _MEDIDA_ESCRITA.sub(" ", produto_do_para(pedido))
    codigos = [c for w in y.split() if len(c := code_norm(sem_acentos(w))) >= 4 and re.search(r"\d", c)]
    if codigos:
        junto = code_norm(sem_acentos(nome or ""))
        return any(c in junto for c in codigos)
    fortes = [w for w in re.findall(r"[a-z0-9]+", sem_acentos(y).lower()) if len(w) >= 3 and re.search(r"[a-z]", w)]
    if not fortes:
        return True
    n = sem_acentos(nome or "").lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}", n) for w in fortes)


# 2.15: como se escreve o tipo de material noutras línguas (títulos de páginas em inglês e em espanhol)
_TIPO_NOUTRAS_LINGUAS = {
    "caixa": ("case", "enclosure", "housing", "box", "caja", "cx"), "bobina": ("coil", "solenoid"),
    "suporte": ("bracket", "mount", "holder", "soporte"), "cabo": ("cable", "cord", "lead"),
    "fonte": ("power supply", "power supplies", "psu", "fuente", "adaptador ac dc", "ac dc adapter"), "tampa": ("cover", "lid", "tapa"), "carregador": ("charger", "cargador"),
    "dissipador": ("heatsink", "heat sink", "disipador"), "ventoinha": ("fan", "ventilador"),
    "bateria": ("battery", "batteries", "akku"), "capa": ("case", "cover", "funda"), "filtro": ("filter",),
    "projetor": ("floodlight", "flood light", "foco", "proyector", "work light", "worklight", "luz de trabajo"),
    "adaptador": ("adapter", "adaptor"), "ecra": ("display", "screen", "pantalla"), "teclado": ("keyboard",),
    # o casquilho de canalização (duplo, de redução), o de chumaceira e o de lâmpada: as medidas dizem qual
    "casquilho": ("niple", "nipple", "bushing", "bush", "casquillo", "lampholder", "lamp holder", "portalamparas"),
}


def tem_o_tipo(pedido: str, texto: str, certeza: bool = False) -> bool:
    """2.15: o texto diz o tipo de material do pedido ("caixa"), em português (também no plural ou abreviado) ou como
    se escreve noutras línguas ("case", "caja"). True se não se sabe: sem tipo no pedido, ou um tipo de que a app não
    conhece a tradução ("tinteiro"); nesse caso a linha fica à vista, por confirmar. certeza: aí, o texto tem mesmo de dizer o tipo."""
    from .descoberta_web import _PALAVRAS  # aqui: descoberta_web importa regras, que importa este módulo
    tipo = sem_acentos(o_que_se_pede(pedido_inicial(pedido)) or "").lower()
    if not tipo:
        return True
    t = f" {' '.join(re.findall(r'[a-z0-9]+', sem_acentos(texto or '').lower()))} "
    raiz = tipo[:max(4, len(tipo) - 2)]
    traduzido = (*_TIPO_NOUTRAS_LINGUAS.get(tipo, ()), *([_PALAVRAS[tipo]] if _PALAVRAS.get(tipo) else ()))
    formas = (*traduzido, *SINONIMOS.get(tipo, ()))
    if not traduzido and not certeza:
        return True
    # também na grafia antiga: "projector" é "projetor"
    return any(re.search(rf" {re.escape(raiz)}", x) for x in (t, t.replace("ct", "t"))) or any(
        re.search(rf" {re.escape(f)}(?:e?s)? ", t) for f in formas)  # também no plural: "fuentes", "boxes"


def _tipo_por_confirmar(pedido: str, texto: str) -> str | None:
    """3.18: o tipo do pedido, como o pedido o escreve ("casquilho"), quando a tabela dos tipos não o conhece e o texto
    do produto não o diz, em português (no plural, abreviado, com sinónimos) nem como a app sabe que se escreve noutras
    línguas. None: sem produto, com um código no pedido (o código já diz o que é), com um tipo da tabela (aí decide
    mesmo_material), ou se o produto o diz."""
    if not texto.strip() or codigo_no_pedido(pedido) or tipo_do_pedido(pedido) is not None:
        return None
    o_que = o_que_se_pede(pedido_inicial(pedido))
    if not o_que or tem_o_tipo(pedido, texto, certeza=True):
        return None
    escrita = _como_no_pedido(o_que, pedido)
    return escrita.lower() if escrita.istitle() else escrita  # "Casquilho duplo 3/4": no meio da frase, "casquilho"


def serve_para_o_modelo(pedido: str, texto: str, pagina: str = "") -> bool:
    """2.15: num pedido com um produto forte ("Caixa Raspberry Pi5"), o texto diz esse produto e o tipo de material
    ("Pi 5 Case | Caja para Raspberry Pi"); "Raspberry Pi 5 16GB" (a placa) não serve. pagina: o texto lido da
    página, onde também se pode dizer o produto, mas não o tipo. Sem produto forte, True."""
    if not produto_do_para(pedido):
        return True
    return tem_o_produto_do_para(pedido, f"{texto} {pagina}") and tem_o_tipo(pedido, texto)


_NEGADO_DEPOIS = r"(?:vendid[oa]s?\s+a\s+parte|nao\s+(?:esta\s+|estao\s+)?incluid|not\s+included|sold\s+separately)"


def _negado(palavra: str, texto: str) -> bool:
    """O produto diz que não traz a palavra: "sem tripé", "tripé vendido à parte", "tripod not included" (3.14)."""
    raiz = re.escape(palavra[:max(4, len(palavra) - 2)])
    t = " ".join(sem_acentos(texto).lower().split())
    return bool(re.search(rf"\b(?:sem|without|excl\w*)\s+(?:(?:o|a|os|as)\s+)?{raiz}\w*|\b{raiz}\w*\s+(?:\w+\s+)?"
                          rf"{_NEGADO_DEPOIS}", t))


def _dito_com(palavra: str, texto: str) -> bool:
    """O produto diz que traz a palavra: "com tripé", "with tripod", "tripé incluído" (3.14). "Compatível com tripé"
    não diz que o traz."""
    raiz = re.escape(palavra[:max(4, len(palavra) - 2)])
    t = " ".join(sem_acentos(texto).lower().split())
    return bool(re.search(rf"(?<!compativel )(?<!compatible )\b(?:com|with|incl\w*)\s+(?:(?:o|a|os|as|um|uma)\s+)?"
                          rf"{raiz}\w*|\b{raiz}\w*\s+incluid", t))
# o que o glossário das pesquisas em inglês (descoberta_web) não traz
_EM_INGLES = {"niquelado": "nickel", "rasante": "flush", "blindado": "shielded", "duplo": "double", "simples": "single",
              "efeito": "acting", "estanque": "waterproof", "roscado": "threaded", "magnetico": "magnetic",
              "cilindrico": "cylindrical", "retangular": "rectangular", "quadrado": "square"}


_LACUNA = re.compile(r"(?<!\\)\.\{0,\d+\}")  # ".{0,30}": o que pode haver entre duas palavras de um tipo


@lru_cache(maxsize=None)
def _com_lacunas(padrao: re.Pattern) -> re.Pattern:
    """O padrão de um tipo com cada lacuna num grupo com nome ("lacuna0", ...), para se saber onde está."""
    n = iter(range(1000))
    return re.compile(_LACUNA.sub(lambda m: f"(?P<lacuna{next(n)}>{m[0]})", padrao.pattern), padrao.flags)


_PALAVRAS_DOS_TIPOS = frozenset(w for tipo in (*TIPOS, *(s for subs in SUBTIPOS.values() for s in subs))
                                for w in re.findall(r"[a-z]+", sem_acentos(tipo.nome)) if len(w) >= 4)


def _espacos_do_tipo(t: str) -> list[tuple[int, int]]:
    """Onde o texto diz o tipo do material: o que os padrões dos tipos apanham, menos as lacunas (3.4: em "fonte para
    Raspberry Pi 5 5,1 V" o tipo é "fonte" e "5,1 V"; "para Raspberry Pi 5", no meio, não é do tipo). Numa lacuna, só
    as palavras do nome de um tipo são do tipo ("pneumático" em "tubo pneumático PU")."""
    out = []
    for tipo in (*TIPOS, *(s for subs in SUBTIPOS.values() for s in subs)):
        padrao = _com_lacunas(tipo.pedido)
        for m in padrao.finditer(t):
            inicio = m.start()
            for a, b in sorted(m.span(g) for g in padrao.groupindex if m.group(g) is not None):
                out.append((inicio, a))
                out += [(a + w.start(), a + w.end()) for w in re.finditer(r"[a-z]+", t[a:b])
                        if w[0] in _PALAVRAS_DOS_TIPOS]
                inicio = b
            out.append((inicio, m.end()))
    return [(a, b) for a, b in out if a < b]


def _por_reconhecer(pedido: str, ctx: frozenset, marcas: Collection[str]) -> list[str]:
    """As palavras do pedido que nenhuma regra leu ("latao" em "eletroválvula 2/2 G3/8 latão"), pela ordem do pedido.
    Ficam de fora o tipo do material ("eletroválvula", "sensor indutivo"; só as palavras do tipo, não as que estão no
    meio, como "latão" em "válvula latão 5/2"), o que se pede, as marcas, as gamas e a palavra antes delas, as cores, a
    montagem, AC/DC e os rótulos (_SO_ROTULOS): essas já se comparam noutro sítio. E as que não têm valor técnico: as
    do pedido em si ("preciso", "urgente": _SEM_VALOR_TECNICO) e o destino ("para o quadro", 2.5)."""
    resto = _lidas_e_resto(pedido, ctx).get("_resto")
    if not resto:
        return []
    t = " ".join(sem_acentos(pedido).split())
    fora: set[str] = set()
    espacos = _espacos_do_tipo(t)
    for m in re.finditer(r"[a-z]+", t):  # a palavra inteira: o padrão do tipo pode ler só o início ("indutiv")
        if any(a < m.end() and m.start() < b for a, b in espacos):
            fora.add(m[0])
    for palavras, produto in _frases_para(t, marcas):  # o destino: "para o quadro elétrico da obra"
        if not produto:
            fora.update(palavras)
    for g in gamas_no_pedido(pedido):
        if m := re.search(rf"([a-z]+)\s+{re.escape(sem_acentos(g))}\b", t):
            fora.add(m[1])  # "SITOP PSU100S": a família da gama
    o_que = o_que_se_pede(pedido)
    out: list[str] = []
    for w in re.findall(r"[a-z]+", t):
        if (w not in resto or w in out or w in fora or w in _SO_ROTULOS or w in _SEM_VALOR_TECNICO or w in _CORRENTE
                or w == "schuko"
                or w in _UNIDADES or _CLASSE_OU_UNIDADE.fullmatch(w) or w in marcas or marca_reconhecida(w, marcas)
                or (o_que and not falta_palavra(w, {o_que}))
                or any(re.fullmatch(f, w) for f in (*_CORES.values(), *_ABREVIATURAS.values()))
                or any(mo.fullmatch(w) for _, mo in _MONTAGEM)):
            continue
        out.append(w)
    return out


# a mesma coisa dita de outras maneiras, no texto do produto (sem acentos, em minúsculas). Formas dos racores: o
# cotovelo é o joelho, o "em L" e o "elbow"; o reto é o direito e o "straight"; o T é o "tee"
_COTOVELO = r"\b(?:cotovelo|joelho|elbow|angular|curva|em\s+l|l-?(?:fitting|shaped|connector))\b"
_RETO = r"\b(?:reto|recto|direito|straight)\b"
_EM_T = r"\b(?:em\s+t|tee|t-?(?:fitting|connector))\b"
_SINONIMOS = {"cotovelo": _COTOVELO, "joelho": _COTOVELO, "angular": _COTOVELO, "reto": _RETO, "recto": _RETO,
              "direito": _RETO, "uniao": r"\b(?:uniao|union)\b", "reducao": r"\b(?:reducao|reducer|reducing)\b"}


def _tem_palavra(palavra: str, tem: set[str], texto: str = "") -> bool:
    """A palavra está no produto, em português ou em inglês ("latao" ou "brass"), ou por um sinónimo (_SINONIMOS:
    "cotovelo" e "em L"). texto: o do produto, para os sinónimos de mais de uma palavra."""
    if not falta_palavra(palavra, tem):
        return True
    if palavra in _SINONIMOS and re.search(_SINONIMOS[palavra], " ".join(sem_acentos(texto).lower().split())):
        return True
    from .descoberta_web import _PALAVRAS  # aqui: descoberta_web importa regras, que importa este módulo
    en = _PALAVRAS.get(palavra) or _EM_INGLES.get(palavra)
    return bool(en) and all(not falta_palavra(x, tem) for x in en.split())


# ---------------------------------------------------------------- palavras que não se reconhecem: o que podem ser
_UNIDADES_FALADAS = ("amperes", "volts", "watts", "milimetros", "metros", "polos", "bares", "quadrados")


@lru_cache(maxsize=1)
def _vocabulario() -> dict[str, str]:
    """As palavras que o programa conhece (sem acentos) -> como se mostram: as marcas, os tipos de material, as palavras
    do glossário, os sinónimos, os números por extenso e as unidades faladas."""
    from .descoberta_web import _PALAVRAS  # aqui: descoberta_web importa regras, que importa este módulo
    out: dict[str, str] = {}
    for m in MARCAS_COMUNS:
        out.setdefault(sem_acentos(m.lower()), m.title())
    for t in (*TIPOS, *(x for subs in SUBTIPOS.values() for x in subs)):
        for w in re.findall(r"\w+", t.nome):
            out.setdefault(sem_acentos(w.lower()), w)
    for fonte in (_PALAVRAS, _EM_INGLES, _SINONIMOS, _NUMEROS, _CORES, dict.fromkeys(_SO_ROTULOS),
                  dict.fromkeys(_UNIDADES_FALADAS)):
        for k in fonte:
            for w in k.split():
                out.setdefault(sem_acentos(w.lower()), w)
    return {k: v for k, v in out.items() if len(k) >= 4 and k.isalpha()}


def _parecidas(palavra: str) -> list[str]:
    """As palavras conhecidas a um pequeno erro desta ("fetso" -> "Festo"; "indutvo" -> "indutivo"): a mesma primeira
    letra, uma letra de diferença (duas nas palavras de 7 letras ou mais), a mais parecida primeiro. Até três."""
    voc = _vocabulario()
    if palavra in voc:
        return []
    limite = 1 if len(palavra) <= 6 else 2
    cands = sorted((d, k) for k in voc if k[0] == palavra[0] and abs(len(k) - len(palavra)) <= limite
                   and (d := _distancia(palavra, k)) <= limite)
    # a mesma palavra noutra grafia ("eletroválvula" e "electrovalvula") só uma vez
    unicas = {re.sub(r"c(?=t)", "", k): voc[k] for _, k in reversed(cands)}
    return list(dict.fromkeys(unicas[re.sub(r"c(?=t)", "", k)] for _, k in cands))[:3]


def sugestoes(pedido: str, marcas: Collection[str] = MARCAS_COMUNS) -> list[tuple[str, list[str]]]:
    """As palavras do pedido que nenhuma regra lê e que parecem um erro de escrita de uma palavra conhecida, com o que
    podem ser: [("Fetso", ["Festo"])]. Como o pedido as escreve. No máximo perguntas_de_escrita (2.6). Um número por extenso já se
    lê ("dezasseis amperes" é 16 A): não se pergunta. O nome do material conta se não for de nenhum tipo conhecido."""
    from .tipos import tipo_do_pedido  # aqui: tipos importa este módulo
    palavras = _por_reconhecer(pedido, frozenset(), marcas)
    o_que = o_que_se_pede(pedido)
    if o_que and tipo_do_pedido(pedido) is None:  # o nome do material também se pode escrever mal ("cilndro")
        palavras = [o_que, *palavras]
    out = []
    for w in dict.fromkeys(palavras):
        ops = _parecidas(w)
        if ops:
            out.append((_como_no_pedido(w, pedido), ops))
    return out[:parametros.v().perguntas_de_escrita]


def corrigir(pedido: str, trocas: dict[str, str]) -> str:
    """O pedido com as palavras trocadas pelo que a pessoa escolheu ({"Fetso": "Festo"}); a palavra inteira."""
    for velha, nova in trocas.items():
        if velha != nova:
            pedido = re.sub(rf"(?<!\w){re.escape(velha)}(?!\w)", nova.replace("\\", r"\\"), pedido)
    return pedido


def _como_no_pedido(palavra: str, pedido: str) -> str:
    """ "latao" -> "latão", como o pedido a escreve."""
    return next((w for w in re.findall(r"\w+", pedido) if sem_acentos(w) == palavra), palavra)


def o_que_distingue(pedido: str, produtos: list[tuple[str, str | None]]) -> list[str]:
    """As características que o pedido não diz e que mudam entre estes produtos (nome, marca): pelo nome de cada um,
    porque a página fala de tudo. Ex: "fonte 24V 5A" e três fontes de 120 W, uma de montagem em calha e outra IP67 ->
    ["marca", "proteção"]. Até quatro."""
    quer = caracteristicas(pedido)
    out: list[str] = []
    if not marcas_em(pedido) and len({chave_marca(m) for _, m in produtos if m}) > 1:
        out.append("marca")
    lidos = [_ler(nome) for nome, _ in produtos]
    for k in dict.fromkeys(k for c in lidos for k in c):
        if k.startswith("_") or k in quer:
            continue
        if len({frozenset(c.get(k, ())) for c in lidos}) > 1 and nome_da_medida(k) not in out:
            out.append(nome_da_medida(k))
    return out[:4]


# ---------------------------------------------------------------- versões: "Raspberry Pi 5", "cat 6", "série 3"
# uma palavra seguida de um número pequeno sem unidade é uma versão; o mesmo nome com outro número é outro modelo
_VERSAO_PEDIDO = re.compile(r"(?<![\w.,/-])([a-z]{2,})\s?-?(\d{1,2})(?![\d.,/x×]|\s?(?:mm2?|cm|m|v|vac|vdc|a|ma|w|kw|kva|"
                            r"bar|p|x|vias|polos?|fios|pol|hz|kg|g|l|mts?|metros?|un|unid|pcs|pecas?|%|\"|°|grau[cf]|k)\b)")
_NAO_SAO_NOMES = frozenset(("de", "do", "da", "dos", "das", "com", "para", "em", "por", "ate", "no", "na", "os", "as",
                            "um", "uma", "ip", "ik", "pg", "ref", "qtd", "x"))


def versoes(texto: str) -> dict[str, set[int]]:
    """As versões que um texto pede: {"pi": {5}} em "caixa para raspberry pi 5"."""
    out: dict[str, set[int]] = {}
    texto = re.sub(r"\s*[°º]\s*([CcFf])\b", r" grau\1", texto or "")  # "70 °C": sem_acentos apagava o "°"
    for m in _VERSAO_PEDIDO.finditer(" ".join(sem_acentos(texto).lower().split())):
        if m[1] not in _NAO_SAO_NOMES and m[1] not in _UNIDADES and not _CLASSE_OU_UNIDADE.fullmatch(m[1]):
            out.setdefault(m[1], set()).add(int(m[2]))
    return out


def _numeros_do_nome(nome: str, texto: str) -> set[int]:
    """Os números que vêm com este nome no texto, também colados: "pi" em "RPI4 Case" -> {4}."""
    t = " ".join(sem_acentos(texto or "").lower().split())
    return {int(n) for n in re.findall(rf"(?<![a-z0-9])[a-z]*{re.escape(nome)}\s?-?(\d{{1,2}})(?!\d)", t)}


def diz_a_versao(pedido: str, nome: str) -> bool:
    """O nome do produto diz todas as versões do pedido ("Pi 5"). Sem versões no pedido, True."""
    return all(_numeros_do_nome(w, nome) & quer for w, quer in versoes(pedido).items())


def outra_versao(pedido: str, nome: str) -> str | None:
    """O nome do produto diz o mesmo nome com outro número ("RPI4 Case", "Pi3A+ Case" para "raspberry pi 5"): "Pi 4 em
    vez de Pi 5". Também colado ("rpi4"). None se não diz versão nenhuma, ou se diz a pedida."""
    for w, quer in versoes(pedido).items():
        tem = _numeros_do_nome(w, nome)
        if tem and not tem & quer:
            nome_v = w.title() if len(w) > 2 else w.capitalize()
            return (f"{nome_v} {' e '.join(str(n) for n in sorted(tem))} em vez de "
                    f"{nome_v} {' e '.join(str(n) for n in sorted(quer))}")
    return None


def comparar(pedido: str, produto: str, pagina: str = "", marca: str | None = None,
             marcas: Collection[str] = MARCAS_COMUNS, pagina_do_produto: bool = False,
             marca_da_gama: str | None = None) -> Comparacao:
    """produto: o nome e a descrição dele. pagina: mais texto onde se pode confirmar o que o nome não diz (a ficha do
    produto, o pedido com que foi guardado). marca: a do produto, se se souber. marcas: as que se reconhecem no pedido.
    pagina_do_produto: a página é só a zona do próprio produto (sem relacionados nem acessórios): aí também pode
    contradizer ("Trifásica", "24V DC / 20A"), quando o valor pedido não aparece nela de nenhuma maneira.
    marca_da_gama: a marca dos produtos que têm no nome a gama pedida (2.3), se se souber."""
    ctx = _contexto(pedido) | _contexto(produto)  # um diferencial, um descarregador, um contactor
    dif = "dif" in ctx
    quer, tem = caracteristicas(pedido, ctx), _ler(produto, ctx)
    mais = _ler(pagina, ctx) if pagina else {}
    contactor = e_contactor(pedido, produto)
    if contactor and pagina:  # a tensão e o AC/DC da página só na linha da tensão de comando (bobina)
        mais = _so_da_bobina(pagina, ctx, mais, quer.get("corrente") or set())
    diferentes, em_falta, medidas = [], [], []
    muda, acima, avisos = [], [], []
    regras = parametros.atual()
    material = f"{o_que_se_pede(pedido) or ''} {pedido}"
    sp = sem_acentos(f"{pedido} {produto}").lower()
    regulacao = bool(_REGULACAO.search(sp))
    serie = bool(_SERIE_DE_CALIBRES.search(sp)) and not regulacao
    tem, esp = _separar(tem, regulacao, serie)
    mais, esp_pag = _separar(mais, regulacao, serie)
    vezes = regras.maximo_vezes(material)

    def linha(tipo: str, v, encontrado: str, estado: str) -> None:
        medidas.append((nome_da_medida(tipo), _mostrar(tipo, v, quer), encontrado, estado))

    def com_psi(c: dict) -> bool:
        return any(e[0] == "bar" and e[2] == "psi" for e in c.get("_escrito", ()))

    for tipo, valores in quer.items():
        if tipo.startswith("_"):
            continue
        nome = nome_da_medida(tipo)
        regra = regras.tipo(nome, material)
        tol = _tol_psi() if tipo == "bar" and (com_psi(quer) or com_psi(tem) or com_psi(mais)) else _TOL
        un = next((u for u in (_escrito(quer, tipo, v)[0] for v in valores) if u), None)  # a unidade do pedido

        def cumpre(q, c: dict, tipo=tipo, tol=tol) -> bool:
            if tipo == "A" and regulacao and _e_par(q) and q[0] < q[1]:
                # pede-se uma gama de regulação ("2,5-4 A"): o produto tem de ter essa gama (3.11)
                return any(_e_par(v) and abs(v[0] - q[0]) <= 1e-6 and abs(v[1] - q[1]) <= 1e-6
                           for v in c.get("A", ()))
            return _cumpre(tipo, q, c, tol, dif)

        def pela_regra(q, outros: list, c: dict, tipo=tipo, regra=regra, nome=nome, un=un) -> tuple[str, str]:
            """Um valor pedido que o produto diz de outra maneira: confere se for uma mínima superior (até
            `fonte_max_vezes` vezes nas fontes), muda se for uma flexível dentro do limite; senão não confere. Uma
            medida sem rótulo nunca dá Não serve (3.8)."""
            if tipo == "mm":
                return POR_CONFIRMAR, ""
            nums = [(k, v) for k, v in outros if _e_par(v) and _e_par(q)]
            if regra == parametros.MINIMA:
                sup = [(k, v) for k, v in nums if v[0] >= q[1] - 1e-9 and (vezes is None or v[1] <= q[1] * vezes + 1e-9)]
                if sup:
                    k, v = min(sup, key=lambda x: x[1])
                    return CONFERE, f"{_do_produto(tipo, v, un, c, k)}, pediu {_mostrar(tipo, q, quer)}"
            elif regra == parametros.FLEXIVEL:
                limite = regras.limite(nome, material)
                if limite is None:
                    return MUDA, ""
                if any(_no_limite(q, v, limite, regras.limite_em_pct(nome, material)) for _, v in nums):
                    return MUDA, ""
            return NAO_CONFERE, ""

        faltam = {v for v in valores if not cumpre(v, tem)}
        for v in sorted(valores - faltam, key=str):
            encontrado = _encontrado(tipo, v, un, tem, tol, dif) or _mostrar(tipo, v, quer)
            estado = CONFERE
            if tipo == "lados":  # 3.9: uma dimensão a mais confere e mostra-se; maior ou igual a uma pedida, por confirmar
                prod = next((x for x in sorted(tem.get("lados", ())) if not _sobra(v, x)), None)
                extra = _sobra(prod, v) if prod else []
                if extra:
                    encontrado = f"{_escrever('lados', prod)}, pediu {_escrever('lados', v)}"
                    if max(extra) >= min(v) - 1e-9:
                        estado = POR_CONFIRMAR
                        em_falta.append(f"{encontrado} (a medida a mais pode ser uma das pedidas)")
                    else:
                        acima.append(encontrado)
            elif tipo in ("IP", "IK") and v not in tem.get(tipo, set()):
                prod = max(x for x in tem.get(tipo, ()) if len(x) == len(v) and all(a >= b for a, b in zip(x, v)))
                encontrado = f"{_escrever(tipo, prod)}, pediu {_escrever(tipo, v)}"
                acima.append(encontrado)
            elif (pagina_do_produto and regra == parametros.FIXA and tipo in _UN_CHAVE
                  and not (contactor and tipo in ("V", "_V"))
                  and (contra := _contradiz_na_pagina(tipo, {v}, mais, tol, dif))):
                # 3.7: o nome diz o pedido e a zona do produto diz outro valor
                pag = " e ".join(_do_produto(tipo, x, un, mais, k) for k, x in contra)
                estado = POR_CONFIRMAR
                em_falta.append(f"{_mostrar(tipo, v, quer)} (o nome diz {encontrado}, a página diz {pag})")
                avisos.append(f"Atenção: o nome diz {encontrado}, a página diz {pag}")
                encontrado = f"{encontrado} no nome; {pag} na página"
            linha(tipo, v, encontrado, estado)
        if not faltam:
            continue

        # 3.10 a 3.13: só o máximo, intervalos que não cobrem, séries de calibres, modelos e "/"
        especiais = _especiais(tipo, esp, dif)
        for v in sorted(faltam, key=str):
            if not _e_par(v) or not especiais:
                continue
            dentro = [e for e in especiais if _e_par(v) and _dentro(v, e[1], tol)]
            regulavel_pontual = (tipo == "A" and regulacao and _e_par(v) and v[0] < v[1]
                                 and any(_e_par(x) and v[0] - 1e-9 <= x[0] and x[1] <= v[1] + 1e-9
                                         for x in tem.get("A", ())))
            if regulavel_pontual:  # pediu-se uma gama de regulação e o produto diz um valor dentro dela
                faltam.discard(v)
                txt = _juntar(tipo, [x for x in tem.get("A", ()) if v[0] - 1e-9 <= x[0] and x[1] <= v[1] + 1e-9])
                em_falta.append(f"{_mostrar(tipo, v, quer)} (o produto diz {txt}: confirme a gama de regulação)")
                linha(tipo, v, f"{txt}: confirme a gama de regulação", POR_CONFIRMAR)
                continue
            if dentro:
                kind, x, txt = dentro[0]
                txt = txt or _escrever(tipo, x, un)
                porque = {"ate": "confirme se chega ao pedido", "serie": "escolha o modelo",
                          "modelo": "escolha o modelo", "barra": "não se sabe se são opções",
                          "intervalo": "não se sabe se o intervalo cobre o pedido"}[kind]
                faltam.discard(v)
                em_falta.append(f"{_mostrar(tipo, v, quer)} ({txt}: {porque})")
                linha(tipo, v, f"{txt}: {porque}", POR_CONFIRMAR)
            elif especiais and not tem.get(tipo) and not any(tem.get(k) for k in _chaves(tipo, dif)):
                # o produto só diz valores destes e o pedido não está entre eles
                txt = " e ".join(dict.fromkeys(e[2] or _escrever(tipo, e[1], un) for e in especiais))
                outros_esp = [(tipo, e[1]) for e in especiais if e[0] in ("ate", "intervalo")]
                estado, _ = pela_regra(v, outros_esp, tem) if outros_esp else (NAO_CONFERE, "")
                faltam.discard(v)
                if estado == MUDA:
                    muda.append(f"{txt} em vez de {_mostrar(tipo, v, quer)}")
                elif estado == POR_CONFIRMAR:
                    em_falta.append(f"{_mostrar(tipo, v, quer)} ({txt})")
                else:
                    estado = NAO_CONFERE
                    diferentes.append(f"{txt} em vez de {_mostrar(tipo, v, quer)}")
                linha(tipo, v, txt, estado)
        if not faltam:
            continue

        outros = list(dict.fromkeys(  # (uma caixa "100x100" não contradiz "100x100x50": só não diz a altura)
            (k, v) for k in _chaves(tipo, dif) for v in sorted(tem.get(k, ()), key=str)
            if tipo != "descarga" and not any(cumpre(q, {tipo: {v}}) or (tipo == "lados" and not _sobra(v, q))
                                              for q in valores)))
        txt_outros = " e ".join(_do_produto(tipo, v, un, tem, k) if tipo in _UN_CHAVE else _escrever(tipo, v)
                                for k, v in outros)
        na_pagina = {v for v in faltam if cumpre(v, mais)}
        ue = tem.get("_Ue")

        def pelas_regras(lista: list, txt: str, c: dict, sufixo: str = "") -> None:
            """Cada valor que falta, contra os valores do produto que dizem outra coisa (lista): confere (mínima
            superior), muda (flexível no limite), por confirmar (medida sem rótulo) ou não confere."""
            nao = []
            for v in sorted(faltam, key=str):
                if v in na_pagina and sufixo:
                    linha(tipo, v, _na_pagina(tipo, v, quer, pagina, ctx, tol, dif, False), CONFERE)
                    continue
                estado, achado = pela_regra(v, lista, c)
                if estado == CONFERE:
                    acima.append(achado + sufixo)
                    linha(tipo, v, achado + sufixo, CONFERE)
                elif estado == MUDA:
                    muda.append(f"{txt} em vez de {_mostrar(tipo, v, quer)}")
                    linha(tipo, v, txt, MUDA)
                elif estado == POR_CONFIRMAR:
                    em_falta.append(f"{_mostrar(tipo, v, quer)} ({txt}: não diz o que mede)")
                    linha(tipo, v, txt, POR_CONFIRMAR)
                else:
                    nao.append(v)
                    linha(tipo, v, txt, NAO_CONFERE)
            if nao:
                diferentes.append(f"{txt} em vez de {_juntar(tipo, nao, quer)}")

        if tipo == "V" and outros and ue and not (len(ue) == 1 or any(q[1] > max(x[1] for x in ue) + 1e-9
                                                                        for q in faltam)):
            # várias Ue e o pedido abaixo da máxima: só a única ou a máxima indicada dizem "Não confere"
            em_falta.append(_juntar(tipo, faltam, quer))
            for v in sorted(faltam, key=str):
                linha(tipo, v, "Ue " + " e ".join(_do_produto("V", x, un, tem) for x in sorted(ue)), POR_CONFIRMAR)
        elif outros and not (tipo in _A_CONFIRMAR_NA_PAGINA and na_pagina == faltam):
            pelas_regras(outros, txt_outros, tem)
        elif outros:  # o nome diz outro valor, mas a página fala do pedido (ex: tensão dos contactos e da bobina)
            em_falta.append(_juntar(tipo, faltam, quer))
            for v in sorted(faltam, key=str):
                linha(tipo, v, f"{txt_outros} no nome; {_mostrar(tipo, v, quer)} na página", POR_CONFIRMAR)
        elif pagina_do_produto and (contra := _contradiz_na_pagina(tipo, faltam - na_pagina, mais, tol, dif)):
            # o nome não diz, e a página do próprio produto diz outro valor (e nunca o pedido)
            txt = " e ".join(_do_produto(tipo, v, un, mais, k) if tipo in _UN_CHAVE else _escrever(tipo, v)
                             for k, v in contra) + " (na página)"
            pelas_regras(contra, txt, mais, " (na página)")
        else:
            parecido = _relacionados(tipo, un, tem)
            ainda = []
            for v in sorted(faltam, key=str):
                if v in na_pagina:
                    linha(tipo, v, _na_pagina(tipo, v, quer, pagina, ctx, tol, dif,
                                              contactor and tipo in ("V", "corrente")), CONFERE)
                    continue
                if regra == parametros.MINIMA and _e_par(v):  # uma mínima superior na página também confere
                    na_pag = [(k, x) for k in _chaves(tipo, dif) for x in sorted(mais.get(k, ()), key=str)]
                    estado, achado = pela_regra(v, na_pag, mais)
                    if estado == CONFERE:
                        acima.append(achado + " (na página)")
                        linha(tipo, v, achado + " (na página)", CONFERE)
                        continue
                ainda.append(v)
                linha(tipo, v, parecido, POR_CONFIRMAR)
            if ainda:
                em_falta.append(_juntar(tipo, ainda, quer))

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

    # 3.20 e 3.22: os nomes antigos de uma marca e a Telemecanique
    antigas = {chave_marca(k): (k.title(), v) for k, v in regras.marcas_antigas.items()}  # "merlin": ("Merlin Gerin", ..)
    contexto = contexto_da_telemecanique(pedido)
    comando, sensor = contexto == "comando", contexto == "sensor"

    def hoje(m: str) -> str:
        m = chave_marca(antigas[m][1]) if m in antigas else m
        return "schneider" if comando and m == "telemecanique" else m

    pedidas = marcas_em(pedido, {*marcas, *antigas})
    if pedidas:
        pedida = " ".join(antigas[m][0] if m in antigas else m for m in pedidas).title()
        desta = {chave_marca(marca)} if marca else set(marcas_em(produto, {*marcas, *antigas}))
        outra_marca = marca or " ".join(antigas[m][0] if m in antigas else m for m in sorted(desta)).title()
        if desta and any(m in desta or (marca and m in tokens(marca)) for m in pedidas):
            medidas.append(("marca", pedida, marca or pedida, CONFERE))
        elif desta and any(hoje(m) in {hoje(d) for d in desta} for m in pedidas):
            medidas.append(("marca", pedida, outra_marca, CONFERE))
            for m in (*pedidas, *desta):
                if m in antigas:
                    avisos.append(f"{antigas[m][0]} é hoje {antigas[m][1]}")
            if comando and "telemecanique" in {*pedidas, *desta}:
                avisos.append("Telemecanique é Schneider Electric nos aparelhos de comando")
        elif sensor and {hoje(m) for m in (*pedidas, *desta)} == {"telemecanique", "schneider"}:
            # num sensor, a loja pode listar Telemecanique Sensors como Schneider Electric, ou ao contrário
            em_falta.append(f"marca {pedida} (listado como {outra_marca}; nos sensores a marca é Telemecanique Sensors)")
            medidas.append(("marca", pedida, outra_marca, POR_CONFIRMAR))
        elif desta:
            diferentes.append(f"marca {outra_marca} em vez de {pedida}")
            medidas.append(("marca", pedida, outra_marca, NAO_CONFERE))
        elif not any(m in tokens(pagina) for m in pedidas):
            em_falta.append(f"marca {pedida}")
            medidas.append(("marca", pedida, "", POR_CONFIRMAR))
        else:
            medidas.append(("marca", pedida, marca or pedida, CONFERE))
    for g in gamas_no_pedido(pedido):  # uma gama compara-se como gama: PSU100L não é PSU100S
        ng = code_norm(g)
        no_nome, na_pag = _codigos_curtos(produto), _codigos_curtos(pagina)
        outras = [w for n, w in no_nome.items() if n != ng and _mesma_familia(n, ng)]
        # o nome não diz a gama ("6EP1333-1LB00 SITOP"): a página do próprio produto pode dizer que é outra
        # ("SITOP PSU100L 24V / 5A"). Só se não disser também a pedida
        outras_pag = [w for n, w in na_pag.items() if n != ng and _mesma_familia(n, ng)]
        if ng in no_nome:
            medidas.append(("gama", g, no_nome[ng], CONFERE))
        elif ng in na_pag and not outras:
            medidas.append(("gama", g, f"{na_pag[ng]} (na página)", CONFERE))
        elif outras or outras_pag:
            # outra gama da mesma família: flexível só dentro da mesma marca (2.3). A marca da gama é a dos produtos
            # que a têm no nome (marca_da_gama); sem se saber, fica por confirmar
            outra = f"{outras[0]}" if outras else f"{outras_pag[0]} (na página)"
            estado = regras.tipo("gama", material)
            if estado == parametros.FLEXIVEL and marca_da_gama and marca:
                estado = MUDA if chave_marca(marca_da_gama) == chave_marca(marca) else NAO_CONFERE
            elif estado == parametros.FLEXIVEL:
                estado = MUDA if pedidas and not any(d[0] == "marca" and d[3] != CONFERE for d in medidas) \
                    else POR_CONFIRMAR
            else:
                estado = NAO_CONFERE
            if estado == MUDA:
                muda.append(f"gama {outra} em vez de {g}")
            elif estado == POR_CONFIRMAR:
                em_falta.append(f"gama {g} (o produto é da gama {outra}: confirme a marca)")
            else:
                diferentes.append(f"gama {outra} em vez de {g}")
            medidas.append(("gama", g, outra, estado))
        else:
            em_falta.append(f"gama {g}")
            medidas.append(("gama", g, "", POR_CONFIRMAR))
    # uma palavra do pedido que nenhuma regra reconhece nunca se ignora: confere se o produto a diz, senão fica por
    # confirmar (e vai para a dúvida). "Sem X", "X vendido à parte": não confere (3.14). Um "sem X" no pedido é ao
    # contrário: confere com "sem X", não confere com "com X", senão fica por confirmar (3.14). As palavras de "para"
    # seguido de um produto são "compatível com" (2.5)
    palavras = [w for w in _por_reconhecer(pedido, ctx, marcas)
                if not any(w in tokens(k) for k in regras.marcas_antigas)]  # "Merlin Gerin": é a marca
    if palavras:
        no_produto = set(tokens(f"{produto} {pagina}"))
        compativel = _compativel_com(pedido, marcas)
        do_compativel = [w for w in palavras if w in compativel]
        # 2.5: a zona do produto leu-se e nem ela nem o nome dizem nenhuma palavra do produto com que tem de ser
        # compatível ("raspberry"): é outro produto. Só com o nome, fica por confirmar
        outro_produto = (pagina_do_produto and bool((pagina or "").strip()) and bool(do_compativel)
                         and not any(_tem_palavra(w, no_produto, f"{produto} {pagina}") for w in do_compativel))
        faltam = []
        for w in palavras:
            escrita = _como_no_pedido(w, pedido)
            rotulo = "compatível com" if w in compativel else "característica"
            if outro_produto and w in compativel:
                diferentes.append(f"não é para {escrita}")
                medidas.append((rotulo, escrita, "", NAO_CONFERE))
            elif _negado(w, pedido):  # "projetor sem tripé": o produto não pode trazer o tripé
                quer = f"sem {escrita}"
                if _negado(w, f"{produto} {pagina}"):
                    medidas.append((rotulo, quer, quer, CONFERE))
                elif _dito_com(w, f"{produto} {pagina}"):
                    diferentes.append(f"com {escrita}")
                    medidas.append((rotulo, quer, f"com {escrita}", NAO_CONFERE))
                else:  # não o diz, ou só fala dele ("compatível com tripé"): por confirmar
                    faltam.append(quer)
                    medidas.append((rotulo, quer, "", POR_CONFIRMAR))
            elif _tem_palavra(w, no_produto, f"{produto} {pagina}"):
                if _negado(w, f"{produto} {pagina}"):
                    diferentes.append(f"sem {escrita}")
                    medidas.append((rotulo, escrita, f"sem {escrita}", NAO_CONFERE))
                else:
                    medidas.append((rotulo, escrita, escrita, CONFERE))
            else:  # parece um erro de escrita: diz-se o que pode ser ("Fetso (será Festo?)")
                ops = _parecidas(w)
                faltam.append(f"{escrita} (será {ops[0]}?)" if ops else escrita)
                medidas.append((rotulo, escrita, "", POR_CONFIRMAR))
        em_falta.extend(faltam)
    if versao := outra_versao(pedido, produto):  # "RPI4 Case" para "raspberry pi 5": outro modelo
        diferentes.append(versao)
        medidas.append(("versão", versao.split(" em vez de ")[1], versao.split(" em vez de ")[0], NAO_CONFERE))
    if outra := _outra_coisa(pedido, produto):
        diferentes.append(outra)
        medidas.append(("o que é", o_que_se_pede(pedido) or pedido, outra, NAO_CONFERE))
    elif o_que := _tipo_por_confirmar(pedido, f"{produto} {pagina}"):
        # 3.18: um tipo que a tabela dos tipos não conhece ("casquilho") e o produto não diz, em português nem numa
        # língua que a app conheça: pode ser outra coisa com as mesmas medidas ("Double Knuckle Joint" e "duplo")
        em_falta.append(f"se é {o_que}")
        medidas.append(("o que é", o_que, "", POR_CONFIRMAR))
    nota = ""
    if contactor and not quer.get("corrente"):
        bobina = (tem.get("corrente") or set()) | (mais.get("corrente") or set())
        if len(bobina) == 1:
            nota = nota_bobina([m[1] for m in medidas if m[0] == nome_da_medida("V") and m[3] == CONFERE],
                               next(iter(bobina)))
    return Comparacao(tuple(diferentes), tuple(em_falta), tuple(medidas), nota, tuple(muda), tuple(acima), tuple(avisos))


def _codigos_curtos(texto: str) -> dict[str, str]:
    """Os nomes curtos com letras e algarismos de um texto (gamas, séries): {sem separadores: como está escrito}."""
    out = {}
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*[A-Za-z0-9]", texto or ""):
        n = code_norm(w)
        if 3 <= len(n) <= 8 and re.search(r"\d", n) and re.search(r"[A-Z]", n):
            out.setdefault(n, w)
    return out


def _mesma_familia(a: str, b: str) -> bool:
    """Duas gamas da mesma família ("PSU100L" e "PSU100S", "S7-1500" e "S7-1200"): as mesmas letras à frente e pelo
    menos três caracteres iguais no início."""
    la, lb = re.match(r"[A-Z]*", a)[0], re.match(r"[A-Z]*", b)[0]
    comum = len(next((a[:i] for i in range(min(len(a), len(b)), 0, -1) if a[:i] == b[:i]), ""))
    return bool(la) and la == lb and comum >= 3


_PEDACO_MAX = 160


def _pedacos_da_pagina(pagina: str) -> list[str]:
    """A página em linhas curtas, para mostrar de onde veio um valor: as linhas compridas partem-se nas frases."""
    out = []
    for ln in (pagina or "").splitlines():
        ln = " ".join(ln.split())
        if not ln:
            continue
        out += [p for p in re.split(r"(?<=[.;|])\s+|\s{2,}", ln) if p] if len(ln) > _PEDACO_MAX else [ln]
    return out[:600]


def _na_pagina(tipo: str, v, quer: dict, pagina: str, ctx: frozenset, tol: float, dif: bool,
               so_bobina: bool = False) -> str:
    """ "5 A (na página: «Output current 5 A»)": o valor pedido e a linha da página onde está escrito. so_bobina: num
    contactor, a tensão só conta na linha da bobina (como em _so_da_bobina)."""
    txt = _mostrar(tipo, v, quer)
    numeros = {round(x * f, 6) for x in (v if isinstance(v, tuple) else ()) for f in (1, 10, 1000, 0.1, 0.001)
               if isinstance(x, float)}
    for p in _pedacos_da_pagina(pagina):
        if so_bobina and (not COMANDO.search(sem_acentos(p)) or "auxiliar" in sem_acentos(p)):
            continue
        if numeros and not any(round(_num(n), 6) in numeros for n in re.findall(_N, p)):
            continue
        if _cumpre(tipo, v, _ler(p, ctx), tol, dif):
            p = p if len(p) <= 100 else p[:99] + "…"
            return f"{txt} (na página: «{p}»)"
    return f"{txt} (na página)"


def e_contactor(pedido: str, produto: str = "") -> bool:
    """É um contactor (tem bobina)? Um disjuntor-motor ou um arrancador não."""
    return bool(_SO_CONTACTOR.search(sem_acentos(f"{pedido} {produto}")))


def nota_bobina(tensoes: list[str], corrente: str) -> str:
    """"Bobina 24 V AC; o pedido não indica AC ou DC"."""
    bobina = f"Bobina {' e '.join(tensoes)} {corrente}" if tensoes else f"Bobina em {corrente}"
    return f"{bobina}; o pedido não indica AC ou DC"


def _so_da_bobina(pagina: str, ctx: frozenset, mais: dict, pedida: set) -> dict:
    """Num contactor, a tensão e o AC/DC da página só contam na linha da tensão de comando (bobina), nunca nas da
    potência nem nas dos contactos auxiliares. Se o pedido disser AC ou DC, essa linha também o tem de dizer."""
    v, corrente = set(), set()
    for ln in pagina.splitlines():
        if not COMANDO.search(sem_acentos(ln)) or "auxiliar" in sem_acentos(ln):
            continue
        c = _ler(ln, ctx)
        corrente |= c.get("corrente") or set()
        if c.get("V") and (not pedida or (c.get("corrente") or set()) & pedida):
            v |= c["V"]
    # "_V" (a tensão junto à potência) também confirmava: numa página de contactor deixa de contar
    return {**mais, "V": v, "_V": set(), "corrente": corrente, "_corrente": set()}


def _contradiz_na_pagina(tipo: str, faltam: set, mais: dict, tol: float, dif: bool) -> list:
    """Os valores (chave, valor) da página do próprio produto que dizem outra coisa do que o pedido nesta medida, se o
    valor pedido não estiver na página de nenhuma maneira (nem como número sem unidade, como nas tabelas "Valor
    nominal corrente de saída 1 5"). [] se não contradiz."""
    if not faltam or tipo == "descarga":
        return []
    numeros = _numeros(mais)
    if any(any(a - 1e-9 <= q[0] and q[-1] <= b + 1e-9 for a, b in numeros)
           for q in faltam if isinstance(q, tuple) and q and all(isinstance(x, float) for x in q)):
        return []
    return list(dict.fromkeys(
        (k, v) for k in _chaves(tipo, dif) for v in sorted(mais.get(k, ()), key=str)
        if not any(_cumpre(tipo, q, {tipo: {v}}, tol) or (tipo == "lados" and not _sobra(v, q)) for q in faltam)))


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
    medidas = [f"{nome_da_medida(t)}: {_juntar(t, v, c)}" for t, v in c.items() if not t.startswith("_")]
    medidas += [f"número {v[0]:g} (sem unidade: não se sabe o que é)".replace(".", ",")
                for v in sorted(c.get("_soltos", set()))]
    return {"tipo": o_que_se_pede(pedido), "marcas": [m.title() for m in marcas_em(pedido, marcas)], "medidas": medidas}


def estado_lido(nome: str, zona: str = "", pedido: str = "") -> str | None:
    """O estado do produto que não é novo (4.11): "recondicionado", "usado" ou "outlet"; None se for novo ou se o pedido
    pedir esse estado. "Usado" e "outlet" só contam no nome ou num campo de estado ("Estado: usado"); "recondicionado"
    conta em qualquer parte da zona do produto. As frases da lista nao_contam ("pode ser usado em", "socket outlet") não
    contam."""
    est = parametros.atual().estado

    def limpo(texto: str) -> str:
        t = " ".join(sem_acentos(texto or "").lower().split())
        for frase in est.get("nao_contam", ()):
            t = t.replace(frase, " ")
        return t

    def diz(texto: str, estado: str) -> bool:
        return any(re.search(rf"\b{re.escape(w)}", texto) for w in est.get(estado, ()))

    n, z, p = limpo(nome), limpo(zona), limpo(pedido)
    campos = "|".join(re.escape(c) for c in est.get("campos", ()))
    em_campo = " ".join(m[1] for m in re.finditer(rf"\b(?:{campos})\s*:?\s*([a-z -]{{2,40}})", z)) if campos else ""
    for estado in ("recondicionado", "usado", "outlet"):
        if diz(p, estado):
            continue
        if diz(n, estado) or diz(em_campo, estado) or (estado == "recondicionado" and diz(z, estado)):
            return estado
    return None


# ====================================================================================================== a ficha do pedido
# 9.10: como se vai comparar cada característica do pedido, nos grupos e pela ordem em que se mostram
TEM_DE_SER_IGUAL, IGUAL_OU_SUPERIOR, PODE_DIFERIR = "Tem de ser igual", "Igual ou superior", "Pode diferir"
SEM_UNIDADE = "Números sem unidade (só o mesmo número)"
_GRUPO_DA_REGRA = {parametros.FIXA: TEM_DE_SER_IGUAL, parametros.MINIMA: IGUAL_OU_SUPERIOR,
                   parametros.FLEXIVEL: PODE_DIFERIR}
_NUMERO_SOLTO = "número sem unidade"
_UMA_POR_VALOR = ("característica", _NUMERO_SOLTO)  # cada palavra (ou número) é uma característica à parte


def _valor_na_ficha(nome: str, valor: str) -> str:
    """Como uma característica do pedido se escreve na ficha ("para Raspberry", "IP65")."""
    return f"para {valor}" if nome == "compatível com" else valor


def _numero(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def _com_o_limite(nome: str, valor: str, regra: str, material: str) -> str:
    """O limite que a comparação aceita, como se lê no regras.toml (3.2): "6000 K (± 500 K)", "30 W (± 10 %)",
    "5 A (até 2 vezes)" na corrente de uma fonte."""
    regras = parametros.atual()
    if regra == parametros.FLEXIVEL:
        limite = regras.limite(nome, material)
        if limite is None:
            return valor
        if regras.limite_em_pct(nome, material):
            return f"{valor} (± {_numero(limite)} %)"
        unidade = re.search(r"[^\d\s.,]+$", valor.strip())
        return f"{valor} (± {_numero(limite)}{' ' + unidade.group(0) if unidade else ''})"
    e = regras.excecao(material)
    vezes = regras.maximo_vezes(material)
    if regra == parametros.MINIMA and vezes and e and e.tipos.get(nome) == parametros.MINIMA:
        return f"{valor} (até {_numero(vezes)} vezes)"
    return valor


def ficha_do_pedido(pedidos: list[str] | tuple[str, ...]) -> list[tuple[str, list[str]]]:
    """9.10: o que a comparação vai verificar, em grupos: [(grupo, [valores])]. Lê-se exatamente o que a comparação lê
    (comparar com um produto vazio, com o mesmo material para as exceções), e cada característica vai para o grupo da
    sua regra (3.2): tem de ser igual (fixa), igual ou superior (mínima), pode diferir (flexível, com o limite); os
    números sem unidade só conferem com o mesmo número (3.15). Várias pesquisas (várias opções, 9.5): os valores da
    mesma característica juntam-se com "ou"; uma que só está nalgumas leva "(só nalgumas pesquisas)"."""
    regras = parametros.atual()
    pedidos = [p for p in pedidos if p and p.strip()]
    valores: dict[tuple[str, str], list[str]] = {}
    em_quantos: dict[tuple[str, str], int] = {}
    for p in pedidos:
        material = f"{o_que_se_pede(p) or ''} {p}"  # como a comparação escolhe as exceções
        vistos = set()
        for nome, valor, _encontrado, _estado in comparar(p, "").medidas:
            regra = regras.tipo(nome, material)
            grupo = SEM_UNIDADE if nome == _NUMERO_SOLTO else _GRUPO_DA_REGRA.get(regra, TEM_DE_SER_IGUAL)
            chave = (grupo, f"{nome}: {valor}" if nome in _UMA_POR_VALOR else nome)
            if chave in vistos:
                continue
            vistos.add(chave)
            texto = _com_o_limite(nome, _valor_na_ficha(nome, valor), regra, material)
            if texto not in valores.setdefault(chave, []):
                valores[chave].append(texto)
            em_quantos[chave] = em_quantos.get(chave, 0) + 1
    out = []
    for grupo in (TEM_DE_SER_IGUAL, IGUAL_OU_SUPERIOR, PODE_DIFERIR, SEM_UNIDADE):
        itens = [" ou ".join(vs) + ("" if em_quantos[k] == len(pedidos) else " (só nalgumas pesquisas)")
                 for k, vs in valores.items() if k[0] == grupo]
        if itens:
            out.append((grupo, itens))
    return out


def tem_o_que_comparar(pedido: str) -> bool:
    """O pedido diz alguma característica além da marca: sem isso, os resultados ficam Falta confirmar (regras.decidir)."""
    return any(m[0] != "marca" for m in comparar(pedido, "").medidas)


def falta_ou_contraria(pedido: str, texto: str) -> tuple[list[tuple], list[tuple]]:
    """9.8 e 9.9: o que o pedido diz e o texto não diz (por confirmar) e o que o texto diz de outra maneira (não
    confere, muda): ([medidas em falta], [medidas contrariadas]). A mesma leitura da comparação (3.1), sem o tipo por
    confirmar (3.18): nas perguntas, o tipo trata-se à parte (o motor pode dar nome ao material: "mola de gás" para
    "peça para abrir uma porta")."""
    falta, contra = [], []
    for m in comparar(pedido, texto).medidas:
        if m[0] == "o que é" and m[3] == POR_CONFIRMAR:
            continue
        if m[3] == POR_CONFIRMAR:
            falta.append(m)
        elif m[3] != CONFERE:
            contra.append(m)
    return falta, contra
