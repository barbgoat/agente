"""Termos e medidas do material elétrico: parte nomes em termos comparáveis e mede a semelhança com o pedido."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable

from .texto import normalize_text, sem_acentos
from . import parametros

# A lista única das marcas: a mesma serve para ler o pedido (MARCAS_COMUNS, mais abaixo) e para perguntar a marca nas
# perguntas guiadas (ui/familias.py usa MARCAS_POR_AREA). Uma marca nova entra aqui e passa a valer nos dois sítios.
MARCAS_POR_AREA: dict[str, tuple[str, ...]] = {  # como se escrevem nos botões
    "elétrico": ("ABB", "Schneider", "Hager", "Legrand", "Siemens", "Efapel", "Nexans", "Eaton", "Wago", "Rittal"),
    "automação": ("Siemens", "Schneider", "Omron", "Phoenix Contact", "Finder", "Weidmüller", "Sick", "Telemecanique",
                  "Pepperl+Fuchs", "Balluff", "ifm", "Murrelektronik"),
    "pneumático": ("Festo", "SMC", "Parker", "Camozzi", "Norgren"),
}
OUTRAS_MARCAS = ("Prysmian", "Chint", "Gewiss", "Simon", "Jung", "Niessen", "Ledvance", "Philips", "Osram", "Lovato",
                 "Socomec", "Fluke", "OBO", "Unex", "Aiscan", "Solera", "BTicino", "Delta", "Danfoss", "Mitsubishi",
                 "Mean Well", "Top Cable")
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
    "automato": ("aut", "autom", "plc", "cpu"),
    "projetor": ("proj", "floodlight", "flood"),
    "lampada": ("lamp",),
    "abracadeira": ("bracadeira", "abrac"),
    "botao": ("bot",),
    "simples": ("unipolar",),  # interruptor simples: as lojas escrevem "interruptor unipolar"
    "sensor": ("sens", "detetor", "det"),
    "branco": ("branca", "br", "bco", "bc"),
    "preto": ("preta", "pr", "pto", "pt"),
    "cinzento": ("cinzenta", "cinza", "cinz", "cz"),
    "vermelho": ("vermelha", "verm", "vm"),
    "amarelo": ("amarela",),
    "castanho": ("castanha", "cast", "ct"),
    "azul": ("az",),
    "verde": ("vd",),
    # corrente contínua / alternada: as lojas portuguesas escrevem "24Vcc" e "230Vca"
    "dc": ("cc",), "cc": ("dc",), "ac": ("ca",), "ca": ("ac",),
}
_UNIT = r"(?:mm2|mm|cm|kva|kv|kw|ka|ma|va|v|w|a|p|m|pol|bar|hz|na|nf|no|nc)"
_JUNTA = re.compile(rf"(\d+(?:[.,]\d+)?)\s+({_UNIT})\b")
# secção de cabos: "3G2,5", "3 x 2.5 mm2" -> "3g25" (os endereços das lojas tiram a vírgula: "3g25")
_CONDUTOR = re.compile(r"\b(\d{1,2})\s*([xg])\s*(\d{1,3})(?:[.,](\d{1,2}))?(?:\s*mm2\b|\b|(?=(?:pt|az|br|ct|cz|vm|vd|am)\b))")
_KV = re.compile(r"\b0[.,]?6\s*/\s*1\s*kv\b")             # "0,6/1kV" -> "061kv" (como no endereço)
_TOKEN = re.compile(rf"\d{{1,2}}[xg]\d+\b|\d+(?:[.,]\d+)?{_UNIT}?\b|[a-z]+\d[a-z0-9]*|[a-z]{{2,}}")
_CURVA = re.compile(r"\bcurva\s+([a-dkz])\b")          # "curva c" -> "curvac" (a letra conta)
_TIPO = re.compile(r"\b(?:tipo|classe)\s+(ac|a|f|b|s|g)\b")  # diferencial "tipo a" -> "tipoa" (a letra conta)
_CLASSE = re.compile(r"(curva|tipo)(ac|[a-dfgksz])$")
_CASQUILHO = re.compile(r"e(?:10|14|27|40)|gu(?:4|5\.3|10)|g(?:4|9|13)|gx53|mr16|r7s|b22")  # lâmpadas: vale como medida
# "24 vdc", "24vcc", "24dc" -> "24v dc", "24v cc" ("1AC" não: é uma entrada monofásica)
_TENSAO = re.compile(r"(\d)\s*v\s*(dc|cc|ac|ca)\b|(\d\d)(dc|cc|ac|ca)\b")
_DECIMAL = re.compile(rf"(\d+)\.(\d+)({_UNIT})?")
# designações de cabo: "H07V-K", "h05vv f", "RV-K", "RZ1-K" -> um termo só ("h07vk"): a letra final conta
_CABO_HAR = re.compile(r"\b([a-z]\d{2}[a-z]{1,4})[\s-]([a-z])\b")
_CABO_NAC = re.compile(r"\b(rv|xv|vv|rz1|lsvav|xg|rvfv)[\s-]([kfur])\b")


def tokens(texto: str) -> list[str]:
    """Termos de pesquisa: palavras (sem acentos) e medidas com unidade juntas ("16 A" -> "16a")."""
    t = normalize_text(texto.replace("-", " ")).replace("+", " ")
    t = _CABO_NAC.sub(r"\1\2", _CABO_HAR.sub(r"\1\2", t))
    t = _KV.sub("061kv", t)
    t = _CONDUTOR.sub(lambda m: f"{m[1]}{m[2]}{m[3]}{m[4] or ''} ", t)
    t = _CURVA.sub(r"curva\1", t)
    t = _TIPO.sub(r"tipo\1", t)
    t = _TENSAO.sub(lambda m: f"{m[1] or m[3]}v {m[2] or m[4]}", t)
    t = _JUNTA.sub(r"\1\2", t)
    out = []
    for w in _TOKEN.findall(t):
        w = re.sub(r"^(\d+)\.0+(?=[a-z]|$)", r"\1", w.replace(",", "."))  # "4.0a" é "4a" ("2.5-4.0A" e "2,5-4A")
        if w not in out:
            out.append(w)
    return out


def partes(prod_toks: Iterable[str]) -> set[str]:
    """Os números das medidas "AxB" de um produto, soltos e em mm: "1x12" (filas x módulos) também diz 12, e a calha
    "15x35" diz 35 mm."""
    return {q for t in prod_toks if re.fullmatch(r"\d+(?:\.\d+)?(?:x\d+(?:\.\d+)?)+", t)
            for p in t.split("x") for q in (p, p + "mm")}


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


def pontuar(pedido_toks: list[str], prod_toks: set[str], so_endereco: bool = True, principal: str | None = None) -> float:
    """0..1: cobertura dos termos do pedido (medidas e o termo principal, o que se pede, valem o dobro); medidas
    diferentes penalizam.
    so_endereco: o nome do produto veio só do endereço (sem vírgulas): "2,5" pode lá estar como "25".
    Com o nome completo da loja, 2,5 e 25 são medidas diferentes."""
    if not pedido_toks:
        return 0.0
    total = ganho = 0.0
    penal = 1.0
    unidades_prod = {_unidade(t) for t in prod_toks} - {None}
    casquilhos_prod = {p for p in prod_toks if _CASQUILHO.fullmatch(p)}
    for t in pedido_toks:
        peso = 2.0 if _unidade(t) or t == principal or _CASQUILHO.fullmatch(t) else 1.0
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
        elif _CASQUILHO.fullmatch(t) and casquilhos_prod:
            penal *= 0.5  # pediu E27 e a lâmpada é E14
    return ganho / total * penal


# Como começam os códigos de cada marca e como se chamam as gamas dela. Nos produtos que só se conhecem pelo endereço, é a
# única pista da marca: "3rt2016 1bb41 contactor 24dc" não diz Siemens. Serve para ordenar o catálogo, nunca se mostra: a
# marca que aparece nos resultados é sempre a da página do produto.
_CODIGOS_DAS_MARCAS = {m: re.compile(p) for m, p in {
    "siemens": r"(?:3(?:[rst][a-z]|u[afg]|v[alt]|w[alt]|n[acejpwx]|k[acdl]|l[df])|5[stuw][a-z]|6(?:e[dps]|av|gk|xv|s[eln]|fx|ag|nh|ra)"
               r"|7(?:k[gmnt]|lf|pv|m[befhl]|ng)|8(?:g[bdfkms]|u[cds]|w[adh]|pq|mf)|4a[cmptvx]|1l[aeg])\d\w*"
               r"|sirius|sentron|sitop|simatic|sinamics|simocode|scalance",
    "abb": r"(?:2(?:cd|cs|cc|cm|cp|ck|cl|tl|tm)[a-z]|1s[a-z]{2}|gjl|gh[a-z]|3ax[bd]|3aua)\d\w*|mistral\d*",
    "schneider": r"(?:a9[a-z]|lc[12][a-z]|lr[29d]|lad|lx[14]|gv[2-7]|gb2|xb[457]|zb[2456e]|atv|abl|abe7|rx[mgz]|rs[bl]\d|rm(?:17|22|35)"
                 r"|re(?:17|22)|sr[23][abx]|hmi|tm(?:1[67]\d|2\d\d|3)|bm[xe]|140c|tsx|lv\d|mtn|nsy|ez9|r9[a-z]|m9[a-z])\w*\d\w*"
                 r"|easy9|acti9|resi9|tesys|multi9|mureva|harmony|altivar|modicon|canalis|masterpact|powerpact|transferpact"
                 r"|kaedra|pragma|zelio|phaseo|lexium|linergy|powerlogic|preventa",
    "omron": r"(?:e(?:2[abegks]|3[a-z]|5[a-z]|6[a-z])|r88|c[jp][12][a-z]|cs1[a-z]|cqm1|3g3|3z4s|s8[a-z]{2}|f3s|g(?:2r|3[a-z]{2}|7[a-z]|9s)"
             r"|h[3578][a-z]{1,2}|k[38][a-z]{2}|j7k|d4[a-z]|xw2[a-z]|xs[235][cfghmrw]|y92[a-z]|[lm]y\d)\w*",
    "legrand": r"0\d{5}[a-z]{0,2}|4[01]\d{4}|[dtcr]x3|xl3s?|dpx3|dmx3|mosaic|valena|plexo|celiane|niloe|ekinox|drivia",
    "finder": r"\d[0-9a-z]{2}\d{9}[a-z]*|master(?:basic|plus|input|output)",
    "hager": r"(?:m(?:b|c|w)n|mu|mbs|cd[ac]|cfc|n[cf]n|esc|evb)\d{3}\w*|kallysta|berker|cubyko",
    "jung": r"(?:ls\d{3}|a5[059]0|lc99\d|me\d{4})\w*", "eaton": r"(?:nzm|dil[a-z]|pkz)\w*\d\w*",
    "carlo": r"(?:rg[chs]|rm1[acde]|ic[bs]\d|ctd|rsg[dt])\d\w*", "weidmuller": r"\d{6}0000", "bticino": r"axolute|lnow|livinglight",
}.items()}
_EFAPEL = re.compile(r"\d{5} (?!tom\b|int\b|com\b)[a-z]{3}\b")  # "37131 cbr": cinco algarismos e a cor


def marca_do_codigo(nome: str) -> str:
    """A marca que se deduz do código ou da gama que vêm no nome ("3rt2016 1bb41 contactor" -> "siemens"), ou ""."""
    n = normalize_text(nome)
    if _EFAPEL.match(n):
        return "efapel"
    palavras = re.findall(r"[a-z0-9]+", n)
    for marca, p in _CODIGOS_DAS_MARCAS.items():
        # o código vem à frente; as gamas podem vir em qualquer sítio
        if palavras and p.fullmatch(palavras[0]) or any(w.isalpha() and p.fullmatch(w) for w in palavras[1:]):
            return marca
    return ""


def ref_norm(ref: str | None) -> str:
    return re.sub(r"[^0-9a-z]", "", (ref or "").lower())


def chave_marca(marca: str | None) -> str:
    """"Schneider Electric" -> "schneider", "Phoenix Contact" -> "phoenix" (o 1.º termo identifica a marca)."""
    t = tokens(marca or "")
    return t[0] if t else ""


# as marcas do ramo, como termos: se o pedido nomeia uma, as outras marcas descem
MARCAS_COMUNS = frozenset(chave_marca(m) for m in (*(m for v in MARCAS_POR_AREA.values() for m in v), *OUTRAS_MARCAS))


def _distancia(a: str, b: str) -> int:
    """Letras a mudar, tirar, pôr ou trocar de lugar para ir de a a b (Damerau-Levenshtein, versão simples)."""
    d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


@lru_cache(maxsize=8192)
def _marca_parecida(termo: str) -> str | None:
    """A marca do ramo que o termo escreve com um pequeno erro ("telemecanqiue", "shneider"): a mesma primeira letra,
    e uma letra de diferença (duas nas marcas compridas). Só nas marcas com 6 letras ou mais: nas curtas ("Festo",
    "Omron", "Sick") um erro de uma letra dá outra palavra ("festa"). Nas de 6 letras, a letra a mais, a menos ou
    trocada de lugar, nunca outra letra: "finger" é uma palavra, não a Finder."""
    if len(termo) < 5 or not termo.isalpha():
        return None
    melhor = None
    for m in sorted(MARCAS_COMUNS):
        if len(m) < parametros.v().marca_letras or m[0] != termo[0] or abs(len(m) - len(termo)) > 2:
            continue
        if len(m) <= 6 and len(m) == len(termo) and sorted(m) != sorted(termo):
            continue
        d = _distancia(termo, m)
        if d <= (2 if len(m) >= 9 else 1) and (melhor is None or d < melhor[0]):
            melhor = (d, m)
    return melhor[1] if melhor else None


def marca_reconhecida(termo: str, marcas: Iterable[str] = MARCAS_COMUNS) -> str | None:
    """A marca que o termo nomeia (já em termos, ex: "schneider"), com tolerância a pequenos erros nas marcas do ramo; ou
    None. marcas: as que contam (as do ramo, ou também as que um catálogo já viu)."""
    if termo in marcas:
        return termo
    m = _marca_parecida(termo)
    return m if m is not None and m in marcas else None


def termos_de(nome: str, nome_curto: str = "", marca: str = "", categoria: str = "", referencia: str = "") -> str:
    toks = tokens(f"{nome} {nome_curto} {marca or ''} {categoria or ''} {referencia or ''}")
    rn = ref_norm(referencia)
    if rn and rn not in toks:
        toks.append(rn)
    return " ".join(toks)


# números por extenso, como se fala ("dezasseis", "vinte e quatro", "dois e meio", "cento e vinte", "mil")
_NUM = {"zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
        "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14, "quatorze": 14,
        "quinze": 15, "dezasseis": 16, "dezesseis": 16, "dezassete": 17, "dezessete": 17, "dezoito": 18,
        "dezanove": 19, "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
        "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100, "cento": 100, "duzentos": 200, "duzentas": 200,
        "trezentos": 300, "quatrocentos": 400, "quinhentos": 500, "seiscentos": 600, "setecentos": 700,
        "oitocentos": 800, "novecentos": 900, "mil": 1000}
_PALAVRA_NUM = r"(?:" + "|".join(sorted({*_NUM, "três"}, key=len, reverse=True)) + r")"
_POR_EXTENSO = rf"\b{_PALAVRA_NUM}(?:\s+(?:e\s+)?{_PALAVRA_NUM})*(?:\s+e\s+meio)?\b"


def numero_por_extenso(texto: str) -> float | None:
    """ "vinte e quatro" -> 24; "dois e meio" -> 2.5; "mil e duzentos" -> 1200. None se não for um número."""
    total = atual = 0.0
    palavras = [sem_acentos(w.lower()) for w in texto.split() if w.lower() != "e"]
    if not palavras:
        return None
    for w in palavras:
        if w == "meio":
            atual += 0.5
        elif w == "mil":
            total, atual = total + (atual or 1) * 1000, 0.0
        elif w in _NUM:
            atual += _NUM[w]
        else:
            return None
    return total + atual


def _numero(n: float) -> str:
    return f"{n:g}".replace(".", ",")
_UNITS = [  # (padrão depois do número, unidade como as lojas escrevem). A secção primeiro: "milímetros quadrados" não é mm
    (r"mm2|mm²|mil[ií]metros?\s+quadrados", "mm2"),
    (r"mili\s*-?amperes?|miliamp[eé]res?|ma", "mA"), (r"amperes?|amp[eé]res?|amps?|a", "A"),
    (r"mil[ií]metros?|mm", "mm"), (r"cent[ií]metros?|cm", "cm"), (r"metros?|m", "m"),
    (r"volts?|v", "V"), (r"quilowatts?|kw", "kW"), (r"watts?|w", "W"), (r"bares?|bar", "bar"),
    (r"polos?|p[oó]los?|p", "P"),
]
_POLOS = {"unipolar": "1P", "bipolar": "2P", "tripolar": "3P", "tetrapolar": "4P"}
_STOP = {"de", "do", "da", "dos", "das", "para", "com", "o", "a", "os", "as", "e", "em", "no", "na", "nos",
         "nas", "que", "um", "uma", "preciso", "quero", "procuro", "queria", "tipo", "tamanho", "por", "favor"}


def simplify_query(text: str) -> str:
    """Pedido escrito "como se fala" -> termos curtos como as lojas escrevem (sem motor).
    Ex: "disjuntor de um polo de 16 amperes curva C" -> "disjuntor 1P 16A curva C"."""
    t = " " + " ".join(text.replace("·", " ").split()) + " "  # o separador das respostas (pedido inicial · respostas)
    # números por extenso antes de uma unidade: "um polo", "dezasseis amperes", "vinte e quatro volts", "dois e meio
    # milímetros quadrados". Sem unidade não se mexe ("um disjuntor")
    unidades = "|".join(p for p, _ in _UNITS)
    t = re.sub(rf"(?i)({_POR_EXTENSO})\s+(?:de\s+)?(?=(?:{unidades})\b)",
               lambda m: _numero(numero_por_extenso(m[1])) + " " if numero_por_extenso(m[1]) is not None else m[0], t)
    for w, p in _POLOS.items():
        t = re.sub(rf"(?i)\b{w}\b", p, t)
    for pat, unit in _UNITS:
        t = re.sub(rf"(?i)\b(\d+(?:[.,]\d+)?)\s*(?:{pat})\b", rf"\g<1>{unit}", t)
    t = re.sub(r"(?i)(\d+(?:[.,]\d+)?)\s*(?:polegadas?|pol\.?|\")", r'\1"', t)
    t = re.sub(r"(?i)\btipo\s+(AC|A|F|B|S|G)\b", r"tipo-\1", t)  # "tipo A" de um diferencial conta: não sai
    words = [w for w in t.split() if w.lower() not in _STOP]
    return " ".join(words).replace("tipo-", "tipo ") or text.strip()
