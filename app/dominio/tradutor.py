"""O tradutor: o vocabulário técnico em português, inglês e espanhol, num só sítio, sem motor nem rede (regra 3.19).

O pedido é em português; as páginas podem estar em português, inglês ou espanhol (as lojas de Espanha).
- Para comparar (3.19): em_portugues dá o texto do produto também em português (o original fica), e as regras, que
  estão escritas para o português, leem-no como a uma página portuguesa.
- Para a pesquisa em inglês na Exa (7.2): em_ingles passa o pedido para inglês; o que já está em inglês fica.
- Para a comparação (3.18, 3.19): traducoes dá uma palavra do pedido em inglês e em espanhol ("latao" -> "brass",
  "laton"), sinonimo_no_texto vê se o produto a diz por um sinónimo ("cotovelo" e "em L", "elbow", "codo"), e
  tipo_noutras_linguas dá como se escreve o tipo do material ("casquilho" -> "nipple", "casquillo"...).
- Tudo sem acentos e em minúsculas, como fica o pedido. Uma palavra nova entra numa tabela daqui, com um teste.
"""
from __future__ import annotations

import re
from functools import lru_cache

from .texto import sem_acentos

# ====================================================================================================== inglês
# a pesquisa em inglês: primeiro as expressões, depois as palavras
FRASES = (
    ("projetor de video", "video projector"), ("projector de video", "video projector"),
    ("fonte de alimentacao", "power supply"), ("fonte alimentacao", "power supply"),
    ("fonte", "power supply"), ("cilindro pneumatico", "pneumatic cylinder"),
    ("tubo pneumatico", "pneumatic tubing"), ("valvula solenoide", "solenoid valve"),
    ("interruptor inversor", "changeover switch"), ("comutador inversor", "changeover switch"),
    ("sensor indutivo", "inductive sensor"), ("sensor capacitivo", "capacitive sensor"),
    ("sensor fotoeletrico", "photoelectric sensor"), ("sensor magnetico", "magnetic sensor"),
    ("fim de curso", "limit switch"), ("duplo efeito", "double acting"), ("simples efeito", "single acting"),
    ("racor rapido", "push-in fitting"), ("rosca macho", "male thread"), ("rosca femea", "female thread"),
    ("tensao de saida", "output voltage"), ("corrente de saida", "output current"),
    ("contacto auxiliar", "auxiliary contact"), ("botao de pressao", "push button"),
)
GLOSSARIO = {
    "racor": "fitting", "racores": "fittings", "cotovelo": "elbow", "joelho": "elbow", "reto": "straight",
    "direito": "straight", "uniao": "union", "reducao": "reducer", "cilindro": "cylinder", "curso": "stroke",
    "diametro": "diameter", "amortecimento": "cushioning", "eletrovalvula": "solenoid valve",
    "electrovalvula": "solenoid valve", "valvula": "valve", "tubo": "tubing", "mangueira": "hose",
    "pneumatico": "pneumatic", "pneumatica": "pneumatic", "eletrico": "electric", "indutivo": "inductive",
    "capacitivo": "capacitive", "fotoeletrico": "photoelectric", "magnetico": "magnetic", "interruptor": "switch",
    "comutador": "switch", "inversor": "changeover", "disjuntor": "circuit breaker", "rele": "relay",
    "bobina": "coil", "rosca": "thread", "macho": "male", "femea": "female", "alimentacao": "supply",
    "saida": "output", "entrada": "input", "corrente": "current", "tensao": "voltage", "potencia": "power",
    "alcance": "range", "cabo": "cable", "conector": "connector", "ligacao": "connection", "vias": "way",
    "pressostato": "pressure switch", "manometro": "pressure gauge", "regulador": "regulator", "filtro": "filter",
    "silenciador": "silencer", "polegada": "inch", "polegadas": "inch", "azul": "blue", "preto": "black",
    "branco": "white", "vermelho": "red", "verde": "green", "amarelo": "yellow", "transparente": "transparent",
    "latao": "brass", "aco": "steel", "inox": "stainless steel", "plastico": "plastic", "aluminio": "aluminium",
    "projetor": "floodlight", "projector": "floodlight", "tripe": "tripod",
    "polos": "poles", "polo": "pole", "com": "with", "sem": "without", "para": "for", "e": "and",
    "de": "", "do": "", "da": "", "dos": "", "das": "", "em": "", "um": "", "uma": "",  # "a" não: pode ser ampere
}
# o que a comparação aceita em inglês além do glossário (não entra na pesquisa em inglês)
SO_NA_COMPARACAO = {
    "niquelado": "nickel", "rasante": "flush", "blindado": "shielded", "duplo": "double", "simples": "single",
    "efeito": "acting", "estanque": "waterproof", "roscado": "threaded", "magnetico": "magnetic",
    "cilindrico": "cylindrical", "retangular": "rectangular", "quadrado": "square", "flexivel": "flexible",
}

# ==================================================================================================== espanhol
# a palavra em espanhol (as lojas de Espanha: es.rs-online.com, es.rubix.com). Só palavras que já têm a tradução
# inglesa (tipo_noutras_linguas: um tipo sem tradução fica por confirmar; com ela, tem de se ver)
EM_ESPANHOL = {
    "latao": ("laton",), "aco": ("acero",), "inox": ("inoxidable",), "plastico": ("plastico",),
    "aluminio": ("aluminio",), "niquelado": ("niquelado",), "duplo": ("doble",), "simples": ("simple",),
    "efeito": ("efecto",), "macho": ("macho",), "femea": ("hembra",), "rosca": ("rosca",), "roscado": ("roscado",),
    "mangueira": ("manguera",), "pneumatico": ("neumatico",), "pneumatica": ("neumatica",),
    "eletrovalvula": ("electrovalvula",), "electrovalvula": ("electrovalvula",), "cabo": ("cable",),
    "alimentacao": ("alimentacion",), "saida": ("salida",), "corrente": ("corriente",), "tensao": ("tension",),
    "ligacao": ("conexion",), "fotoeletrico": ("fotoelectrico",),
    "pressostato": ("presostato",), "polegada": ("pulgada",), "polegadas": ("pulgadas",),
    "curso": ("carrera",), "amortecimento": ("amortiguacion",), "flexivel": ("flexible",),
    "rasante": ("enrasado",), "blindado": ("blindado",), "cilindrico": ("cilindrico",), "retangular": ("rectangular",),
    "tripe": ("tripode",), "projetor": ("proyector", "foco"), "projector": ("proyector", "foco"),
    "cotovelo": ("codo", "acodado"), "joelho": ("codo", "acodado"), "reducao": ("reduccion",),
    # o feminino, quando muda ("caja estanca", "carcasa negra")
    "estanque": ("estanco", "estanca"), "preto": ("negro", "negra"), "branco": ("blanco", "blanca"),
    "vermelho": ("rojo", "roja"), "amarelo": ("amarillo", "amarilla"), "eletrico": ("electrico", "electrica"),
    "indutivo": ("inductivo", "inductiva"), "quadrado": ("cuadrado", "cuadrada"),
}

# ======================================================================================================= tipos
# 2.15: como se escreve o tipo de material noutras línguas (títulos de páginas em inglês e em espanhol)
TIPO_NOUTRAS_LINGUAS = {
    "caixa": ("case", "enclosure", "housing", "box", "caja", "cx"), "bobina": ("coil", "solenoid"),
    "suporte": ("bracket", "mount", "holder", "soporte"), "cabo": ("cable", "cord", "lead"),
    "fonte": ("power supply", "power supplies", "psu", "fuente", "adaptador ac dc", "ac dc adapter"),
    "tampa": ("cover", "lid", "tapa"), "carregador": ("charger", "cargador"),
    "dissipador": ("heatsink", "heat sink", "disipador"), "ventoinha": ("fan", "ventilador"),
    "bateria": ("battery", "batteries", "akku"), "capa": ("case", "cover", "funda"), "filtro": ("filter",),
    "projetor": ("floodlight", "flood light", "foco", "proyector", "work light", "worklight", "luz de trabajo"),
    "adaptador": ("adapter", "adaptor"), "ecra": ("display", "screen", "pantalla"), "teclado": ("keyboard",),
    # o casquilho de canalização (duplo, de redução), o de chumaceira e o de lâmpada: as medidas dizem qual
    "casquilho": ("niple", "nipple", "bushing", "bush", "casquillo", "lampholder", "lamp holder", "portalamparas"),
    # só na comparação: na pesquisa em inglês a ordem das palavras muda ("mola de gás" é "gas spring")
    "parafuso": ("screw", "bolt", "tornillo"), "porca": ("nut", "tuerca"), "anilha": ("washer", "arandela"),
    "mola": ("spring", "muelle", "resorte"), "rolamento": ("bearing", "rodamiento"),
    "bracadeira": ("clamp", "cable tie", "abrazadera", "brida"), "lampada": ("lamp", "bulb", "bombilla", "lampara"),
    "tomada": ("socket", "outlet", "enchufe"), "fita": ("tape", "strip", "cinta", "tira"),
}

# ===================================================================================================== sinónimos
# a mesma coisa dita de outras maneiras, no texto do produto. Formas dos racores: o cotovelo é o joelho, o "em L", o
# "elbow" e o "codo"; o reto é o direito, o "straight" e o "recto"
_COTOVELO = r"\b(?:cotovelo|joelho|elbow|codo|acodad[oa]|angular|curva|em\s+l|l-?(?:fitting|shaped|connector))\b"
_RETO = r"\b(?:reto|recto|direito|straight)\b"
SINONIMOS = {"cotovelo": _COTOVELO, "joelho": _COTOVELO, "angular": _COTOVELO, "reto": _RETO, "recto": _RETO,
             "direito": _RETO, "uniao": r"\b(?:uniao|union)\b", "reducao": r"\b(?:reducao|reduccion|reducer|reducing)\b"}

# uma palavra solta: não faz parte de um código ("QSL-10H") nem de uma medida ("10mm")
_PALAVRA = re.compile(r"(?<![\w/-])[a-z]+(?![\w/-])")


def em_ingles(texto: str) -> str | None:
    """O pedido em inglês, com o glossário: medidas, marcas e códigos ficam como estão, e o que o glossário não conhece
    também. None se nada muda (não vale a pena outra pesquisa)."""
    t = " ".join(sem_acentos(texto).split())
    if not t:
        return None
    en = t
    for pt, ing in FRASES:
        en = re.sub(rf"(?<![\w/-]){pt}(?![\w/-])", ing, en)
    en = _PALAVRA.sub(lambda m: GLOSSARIO.get(m.group(0), m.group(0)), en)
    en = " ".join(en.replace(" ,", ",").split())
    return en if en and en != t else None


def traducoes(palavra: str) -> tuple[str, ...]:
    """A palavra do pedido (sem acentos, em minúsculas) em inglês e em espanhol: "latao" -> ("brass", "laton");
    "inox" -> ("stainless steel", "inoxidable"). Uma tradução de várias palavras tem de estar toda no produto."""
    en = GLOSSARIO.get(palavra) or SO_NA_COMPARACAO.get(palavra)
    return tuple(dict.fromkeys(x for x in (en, *EM_ESPANHOL.get(palavra, ())) if x and x != palavra))


def sinonimo_no_texto(palavra: str, texto: str) -> bool:
    """O texto diz a palavra por um sinónimo, também noutra língua ("cotovelo": "em L", "elbow", "codo")."""
    padrao = SINONIMOS.get(palavra)
    return bool(padrao) and bool(re.search(padrao, " ".join(sem_acentos(texto).lower().split())))


def tipo_noutras_linguas(tipo: str) -> tuple[str, ...]:
    """Como se escreve o tipo do material ("caixa", sem acentos) em inglês e em espanhol: "case", "caja"... Vazio se a
    app não sabe (aí o tipo fica por confirmar)."""
    return tuple(dict.fromkeys((*TIPO_NOUTRAS_LINGUAS.get(tipo, ()), *traducoes(tipo))))


@lru_cache(maxsize=1)
def _portuguesas() -> frozenset[str]:
    return frozenset(palavras_conhecidas())


@lru_cache(maxsize=1)
def palavras_conhecidas() -> tuple[str, ...]:
    """As palavras portuguesas que o tradutor conhece (para as sugestões de erros de escrita)."""
    return tuple(dict.fromkeys((*GLOSSARIO, *SO_NA_COMPARACAO, *SINONIMOS, *EM_ESPANHOL)))


# ================================================================================ o produto em português (3.19)
# o pedido é sempre em português; a página pode estar em inglês ou em espanhol. Expressões que não se traduzem
# palavra a palavra (a ordem muda, ou a palavra sozinha diz outra coisa)
FRASES_PARA_PORTUGUES = {
    # inglês
    "not included": "nao incluido", "sold separately": "vendido a parte", "second hand": "segunda mao",
    "direct current": "corrente continua", "alternating current": "corrente alternada",
    "control supply voltage": "tensao de comando", "coil voltage": "tensao da bobina",
    "single phase": "monofasico", "three phase": "trifasico",
    # espanhol
    "se vende por separado": "vendido a parte", "vendido por separado": "vendido a parte",
    "no incluido": "nao incluido", "no incluida": "nao incluida", "no incluidos": "nao incluidos",
    "segunda mano": "segunda mao", "fuente de alimentacion": "fonte de alimentacao",
    "doble efecto": "duplo efeito", "simple efecto": "simples efeito", "rosca hembra": "rosca femea",
    "final de carrera": "fim de curso", "acero inoxidable": "inox", "corriente continua": "corrente continua",
    "corriente alterna": "corrente alternada", "tension de salida": "tensao de saida",
    "corriente de salida": "corrente de saida", "sin": "sem", "con": "com",
    # "acoplamiento" sozinho também é o acoplamento de veios: só nos racores ("de compresión", "rápido", "macho")
    "acoplamiento de compresion": "racor de compressao", "acoplamiento rapido": "racor rapido",
    "acoplamiento macho": "racor macho", "acoplamiento hembra": "racor femea",
}
# palavras com mais de um sentido: ficam como estão ("case" é caixa ou capa; "lead" é cabo ou chumbo; "socket" é
# tomada ou sextavado interior; "outlet" é tomada ou o estado do produto; "cinta", "brida", "tira" e "foco" também
# são palavras portuguesas; "electric" está no nome de marcas, "Schneider Electric")
NAO_SE_TRADUZEM = frozenset(("case", "cover", "box", "lead", "mount", "holder", "cx", "bush", "cord", "socket",
                             "outlet", "strip", "tira", "cinta", "brida", "foco", "solenoid", "housing", "and",
                             "electric"))
_COM_ACENTOS = {"a": "[aáàâãä]", "e": "[eéèêë]", "i": "[iíìîï]", "o": "[oóòôõö]", "u": "[uúùûü]", "c": "[cç]",
                "n": "[nñ]"}


def _chave(texto: str) -> str:
    return " ".join(sem_acentos(texto).replace("-", " ").split())


@lru_cache(maxsize=1)
def para_portugues() -> dict[str, str]:
    """Inglês e espanhol -> português (sem acentos, em minúsculas): o glossário ao contrário, as palavras espanholas, os
    tipos noutras línguas e as expressões. Só o que tem um sentido: uma palavra com dois (NAO_SE_TRADUZEM, ou dita
    por dois tipos) e as que também são portuguesas ficam como estão."""
    portuguesas = set(palavras_conhecidas())
    pares: list[tuple[str, str]] = [(en, pt) for pt, en in FRASES]
    pares += [(en, pt) for tabela in (GLOSSARIO, SO_NA_COMPARACAO) for pt, en in tabela.items() if en]
    pares += [(es, pt) for pt, formas in EM_ESPANHOL.items() for es in formas]
    tipos = [(x, pt) for pt, formas in TIPO_NOUTRAS_LINGUAS.items() for x in formas]
    out: dict[str, str] = {}
    dois_sentidos = {x for x, pt in tipos if any(y == x and p != pt for y, p in tipos)}
    for x, pt in (*pares, *tipos):
        x = _chave(x)
        if x == _chave(pt) or x in portuguesas or x in NAO_SE_TRADUZEM or x in dois_sentidos:
            continue
        out.setdefault(x, pt)
    out.update({_chave(k): v for k, v in FRASES_PARA_PORTUGUES.items()})
    return out


@lru_cache(maxsize=1)
def _padrao_para_portugues() -> re.Pattern:
    def padrao(chave: str) -> str:
        return "".join(r"[\s-]+" if ch == " " else _COM_ACENTOS.get(ch, re.escape(ch)) for ch in chave)
    chaves = sorted(para_portugues(), key=len, reverse=True)  # primeiro as expressões
    # também no plural ("tornillos", "cables")
    return re.compile(r"(?<![\w/-])(?:" + "|".join(padrao(k) for k in chaves) + r")(?:e?s)?(?![\w/-])", re.I)


@lru_cache(maxsize=1)
def _marcas_com_vocabulario() -> re.Pattern | None:
    """Os nomes das marcas com palavras que se traduzem ("Top Cable"): uma marca nunca se traduz."""
    from .medidas import MARCAS_POR_AREA, OUTRAS_MARCAS
    d = para_portugues()
    nomes = {_chave(m) for m in (*(m for v in MARCAS_POR_AREA.values() for m in v), *OUTRAS_MARCAS)}
    com = sorted((n for n in nomes if any(w in d or w[:-1] in d for w in n.split())), key=len, reverse=True)
    if not com:
        return None
    return re.compile(r"(?<![\w/-])(?:" + "|".join(
        r"[\s-]+".join("".join(_COM_ACENTOS.get(ch, re.escape(ch)) for ch in w) for w in n.split()) for n in com)
        + r")(?![\w/-])", re.I)


def _traduz(m: re.Match, marcas: list[tuple[int, int]]) -> str:
    original = _chave(m[0])
    d = para_portugues()
    if original in _portuguesas() or any(a < m.end() and m.start() < b for a, b in marcas):
        return m[0]  # uma palavra portuguesa ("simples", não o plural de "simple") e uma marca ficam como estão
    chave = next((c for c in (original, original[:-1], original[:-2]) if c in d), original)  # o plural: no singular
    antes = m.string[:m.start()]
    if chave == "red" and re.search(r"\bde\s+$", antes, re.I):
        return m[0]  # "cable de red" é espanhol: rede, não vermelho
    if chave == "for" and re.search(r"\b(?:se|quando|que|caso)\s+$", antes, re.I):
        return m[0]  # "se for igual" é português ("for power supply" é "para fonte de alimentação")
    return d.get(chave, m[0])


@lru_cache(maxsize=4096)
def em_portugues(texto: str) -> str:
    """3.19: o texto do produto também em português, para se comparar com o pedido. O original fica como está (o que se
    mostra da página é o que lá está, e as regras que já leem inglês continuam a ler); cada linha com palavras em
    inglês ou em espanhol ganha a seguir a sua versão em português ("Caja estanca IP65" -> "... \\ncaixa estanque
    IP65"). Códigos, medidas e marcas não mudam. Um texto só em português fica igual."""
    if not texto:
        return texto or ""
    padrao, marcas = _padrao_para_portugues(), _marcas_com_vocabulario()
    novas = []
    for linha in texto.splitlines():
        onde = [m.span() for m in marcas.finditer(linha)] if marcas else []
        if (t := padrao.sub(lambda m: _traduz(m, onde), linha)) != linha:
            novas.append(t)
    return "\n".join((texto, *novas)) if novas else texto
