"""Termos e medidas do material elétrico: parte nomes em termos comparáveis e mede a semelhança com o pedido."""
from __future__ import annotations

import re

from .texto import normalize_text

# marcas do ramo (além das que as listagens mostram): se o pedido nomeia uma, as outras marcas descem
MARCAS_COMUNS = frozenset((
    "abb", "schneider", "hager", "legrand", "siemens", "efapel", "nexans", "prysmian", "omron", "phoenix",
    "finder", "weidmuller", "sick", "festo", "smc", "parker", "camozzi", "norgren", "eaton", "ifm", "pepperl",
    "chint", "gewiss", "simon", "jung", "niessen", "wago", "ledvance", "philips", "osram", "lovato", "socomec",
    "fluke", "rittal", "obo", "unex", "aiscan", "solera", "bticino", "delta", "danfoss", "mitsubishi",
    "mean", "top",  # Mean Well, Top Cable
))
PENAL_OUTRA_MARCA = 0.35        # marca conhecida e diferente da pedida
PESO_MARCA_DESCONHECIDA = 0.9   # ainda não se sabe a marca: não se castiga, mas fica abaixo das certas

# abreviaturas usadas pelas lojas (o pedido "disjuntor" também encontra "disj")
SINONIMOS: dict[str, tuple[str, ...]] = {
    "disjuntor": ("disj", "disjunt", "mcb"),
    "diferencial": ("dif", "difer", "rccb"),
    "interruptor": ("int", "interr"),
    "contactor": ("contator", "cont", "contact"),
    "contator": ("contactor", "cont"),
    "rele": ("relé", "reles", "relay"),
    "tomada": ("tom",),
    "cabo": ("cab", "fio"),
    "fio": ("cabo", "condutor"),  # as lojas chamam "cabo" e "fio" ao mesmo condutor (ex: H07V-K)
    "caixa": ("cx",),
    "tubo": ("tub",),
    "valvula": ("valv", "electrovalvula", "eletrovalvula"),
    "fusivel": ("fus", "fusiveis"),
    "transformador": ("transf", "trafo"),
    "terminal": ("term",),
    "branco": ("br", "bco"),
    "preto": ("pr", "pto"),
    "cinzento": ("cinz", "cz"),
    # corrente contínua / alternada: as lojas portuguesas escrevem "24Vcc" e "230Vca"
    "dc": ("cc",), "cc": ("dc",), "ac": ("ca",), "ca": ("ac",),
}
_UNIT = r"(?:mm2|mm|cm|kva|kv|kw|ka|ma|va|v|w|a|p|m|pol|bar|hz|na|nf|no|nc)"
_JUNTA = re.compile(rf"(\d+(?:[.,]\d+)?)\s+({_UNIT})\b")
# secção de cabos: "3G2,5", "3 x 2.5 mm2" -> "3g25" (os endereços das lojas tiram a vírgula: "3g25")
_CONDUTOR = re.compile(r"\b(\d{1,2})\s*([xg])\s*(\d{1,3})(?:[.,](\d{1,2}))?(?:\s*mm2)?\b")
_KV = re.compile(r"\b0[.,]?6\s*/\s*1\s*kv\b")             # "0,6/1kV" -> "061kv" (como no endereço)
_TOKEN = re.compile(rf"\d{{1,2}}[xg]\d+\b|\d+(?:[.,]\d+)?{_UNIT}?\b|[a-z]+\d[a-z0-9]*|[a-z]{{2,}}")
_CURVA = re.compile(r"\bcurva\s+([a-dkz])\b")          # "curva c" -> "curvac" (a letra conta)
_TIPO = re.compile(r"\btipo\s+(ac|a|f|b|s|g)\b")         # diferencial "tipo a" -> "tipoa" (a letra conta)
_CLASSE = re.compile(r"(curva|tipo)(ac|[a-dfgksz])$")
_TENSAO = re.compile(r"(\d)\s*v\s*(dc|cc|ac|ca)\b")   # "24 vdc", "24vcc" -> "24v dc", "24v cc"
_DECIMAL = re.compile(rf"(\d+)\.(\d+)({_UNIT})?")
# designações de cabo: "H07V-K", "h05vv f", "RV-K", "RZ1-K" -> um termo só ("h07vk"): a letra final conta
_CABO_HAR = re.compile(r"\b([a-z]\d{2}[a-z]{1,4})[\s-]([a-z])\b")
_CABO_NAC = re.compile(r"\b(rv|xv|vv|rz1|lsvav|xg|rvfv)[\s-]([kfur])\b")


def tokens(texto: str) -> list[str]:
    """Termos de pesquisa: palavras (sem acentos) e medidas com unidade juntas ("16 A" -> "16a")."""
    t = normalize_text(texto.replace("-", " ")).replace("+", " ")
    t = _CABO_NAC.sub(r"\1\2", _CABO_HAR.sub(r"\1\2", t))
    t = _KV.sub("061kv", t)
    t = _CONDUTOR.sub(lambda m: f"{m[1]}{m[2]}{m[3]}{m[4] or ''}", t)
    t = _CURVA.sub(r"curva\1", t)
    t = _TIPO.sub(r"tipo\1", t)
    t = _TENSAO.sub(r"\1v \2", t)
    t = _JUNTA.sub(r"\1\2", t)
    out = []
    for w in _TOKEN.findall(t):
        w = w.replace(",", ".")
        if w not in out:
            out.append(w)
    return out


def _unidade(tok: str) -> str | None:
    m = re.fullmatch(rf"\d+(?:\.\d+)?({_UNIT})", tok)
    return m.group(1) if m else None


PESO_SEM_VIRGULA = 0.6  # "2,5" encontrado como "25" num nome tirado do endereço: pode ser 2,5 ou 25


def _variantes(tok: str) -> tuple[str, ...]:
    """Formas que contam como o mesmo termo, em qualquer nome."""
    base = (tok,) + SINONIMOS.get(tok, ())
    m = re.fullmatch(r"(\d+(?:\.\d+)?)mm2", tok)
    if m:  # secções: as lojas escrevem muitas vezes "H07V-K 2,5" ou "FV 25", sem "mm2"
        base += (m[1],)
    return tuple(dict.fromkeys(base))


def _variantes_sem_virgula(tok: str) -> tuple[str, ...]:
    """"2.5mm2" -> "25mm2", "25": só valem em nomes tirados do endereço, onde a vírgula se perdeu."""
    m = _DECIMAL.fullmatch(tok)
    return (m[1] + m[2] + (m[3] or ""), m[1] + m[2]) if m else ()


def _tem(prod_toks: set[str], variantes) -> bool:
    return any(v in prod_toks or (len(v) >= 4 and not v[0].isdigit() and not _CLASSE.fullmatch(v)
                                  and any(p.startswith(v) for p in prod_toks))
               for v in variantes)  # "tipoa" não é o início de "tipoac": as classes comparam-se inteiras


def pontuar(pedido_toks: list[str], prod_toks: set[str], so_endereco: bool = True) -> float:
    """0..1: cobertura dos termos do pedido (medidas valem o dobro); medidas diferentes penalizam.
    so_endereco: o nome do produto veio só do endereço (sem vírgulas): "2,5" pode lá estar como "25".
    Com o nome completo da loja, 2,5 e 25 são medidas diferentes."""
    if not pedido_toks:
        return 0.0
    total = ganho = 0.0
    penal = 1.0
    unidades_prod = {_unidade(t) for t in prod_toks} - {None}
    for t in pedido_toks:
        peso = 2.0 if _unidade(t) else 1.0
        total += peso
        if _tem(prod_toks, _variantes(t)):
            ganho += peso
        elif so_endereco and _tem(prod_toks, _variantes_sem_virgula(t)):
            ganho += peso * PESO_SEM_VIRGULA
        elif _unidade(t) and _unidade(t) in unidades_prod:
            penal *= 0.5  # pediu 40a e o produto diz 25a: provavelmente não é este
        elif _CLASSE.fullmatch(t) and any(_CLASSE.fullmatch(p) and p.startswith(_CLASSE.fullmatch(t)[1])
                                          for p in prod_toks):
            penal *= 0.5  # pediu curva C e o produto é curva D; tipo A e o produto é tipo AC
    return ganho / total * penal


def ref_norm(ref: str | None) -> str:
    return re.sub(r"[^0-9a-z]", "", (ref or "").lower())


def chave_marca(marca: str | None) -> str:
    """"Schneider Electric" -> "schneider", "Phoenix Contact" -> "phoenix" (o 1.º termo identifica a marca)."""
    t = tokens(marca or "")
    return t[0] if t else ""


def termos_de(nome: str, nome_curto: str = "", marca: str = "", categoria: str = "", referencia: str = "") -> str:
    toks = tokens(f"{nome} {nome_curto} {marca or ''} {categoria or ''} {referencia or ''}")
    rn = ref_norm(referencia)
    if rn and rn not in toks:
        toks.append(rn)
    return " ".join(toks)


_NUM = {"um": "1", "uma": "1", "dois": "2", "duas": "2", "tres": "3", "três": "3", "quatro": "4",
        "cinco": "5", "seis": "6", "oito": "8", "dez": "10", "doze": "12"}
_UNITS = [  # (padrão depois do número, unidade como as lojas escrevem)
    (r"mili\s*-?amperes?|miliamp[eé]res?|ma", "mA"), (r"amperes?|amp[eé]res?|amps?|a", "A"),
    (r"mil[ií]metros?|mm", "mm"), (r"cent[ií]metros?|cm", "cm"), (r"metros?|m", "m"),
    (r"volts?|v", "V"), (r"quilowatts?|kw", "kW"), (r"watts?|w", "W"), (r"bares?|bar", "bar"),
    (r"polos?|p[oó]los?|p", "P"), (r"mm2|mm²|mil[ií]metros quadrados", "mm2"),
]
_POLOS = {"unipolar": "1P", "bipolar": "2P", "tripolar": "3P", "tetrapolar": "4P"}
_STOP = {"de", "do", "da", "dos", "das", "para", "com", "o", "a", "os", "as", "e", "em", "no", "na", "nos",
         "nas", "que", "um", "uma", "preciso", "quero", "procuro", "queria", "tipo", "tamanho", "por", "favor"}


def simplify_query(text: str) -> str:
    """Pedido escrito "como se fala" -> termos curtos como as lojas escrevem (sem motor).
    Ex: "disjuntor de um polo de 16 amperes curva C" -> "disjuntor 1P 16A curva C"."""
    t = " " + " ".join(text.split()) + " "
    for w, n in _NUM.items():  # "um polo", "dois polos", "quatro mm"...
        t = re.sub(rf"(?i)\b{w}\s+(?=(?:{'|'.join(p for p, _ in _UNITS)})\b)", n + " ", t)
    for w, p in _POLOS.items():
        t = re.sub(rf"(?i)\b{w}\b", p, t)
    for pat, unit in _UNITS:
        t = re.sub(rf"(?i)\b(\d+(?:[.,]\d+)?)\s*(?:{pat})\b", rf"\g<1>{unit}", t)
    t = re.sub(r"(?i)(\d+(?:[.,]\d+)?)\s*(?:polegadas?|pol\.?|\")", r'\1"', t)
    t = re.sub(r"(?i)\btipo\s+(AC|A|F|B|S|G)\b", r"tipo-\1", t)  # "tipo A" de um diferencial conta: não sai
    words = [w for w in t.split() if w.lower() not in _STOP]
    return " ".join(words).replace("tipo-", "tipo ") or text.strip()
