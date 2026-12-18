"""Embeddings locais, sem IA: vetores de n-gramas de caracteres (hashing).

Captura semelhança lexical robusta a acentos, maiúsculas, ordem das palavras e pequenos
erros ("pneumatico 12mm" ~ "Tubo pneumático Ø12 mm"). Não precisa de modelo nem de rede.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
import zlib

DIM = 4096
# sinais que não existem em ASCII mas contam: sem isto "100×100" lia-se "100100", "9–13 A" lia-se "913 A" e "½" lia-se "12"
_SINAIS = str.maketrans({"×": "x", "⁄": "/", "–": "-", "—": "-", "−": "-", "Ø": " ", "ø": " ", "⌀": " ", "°": " ",
                         "″": '"', "”": '"', "“": '"', "µ": "u", "μ": "u"})


def sem_acentos(s: str) -> str:
    """Minúsculas, sem acentos e só com sinais do teclado."""
    s = re.sub(r"(?<=\d)(?=[¼-¾⅐-⅞])", " ", s or "")  # "1½" -> "1 1/2"
    return unicodedata.normalize("NFKD", s).translate(_SINAIS).encode("ascii", "ignore").decode().lower()


def normalize_text(s: str) -> str:
    s = sem_acentos(s).replace('"', " pol ").replace("''", " pol ")
    s = re.sub(r"polegadas?|inch(es)?", " pol ", s)
    return re.sub(r"[^a-z0-9/.,]+", " ", s).strip()


def embed(text: str) -> dict[int, float]:
    t = normalize_text(text)
    vec: dict[int, float] = {}
    for word in t.split():
        w = f" {word} "
        # palavra inteira pesa mais; trigramas dão tolerância a variações
        feats = [("w", word)] + [("g", w[i:i + 3]) for i in range(max(1, len(w) - 2))]
        for kind, f in feats:
            h = zlib.crc32(f"{kind}:{f}".encode()) % DIM
            vec[h] = vec.get(h, 0.0) + (2.0 if kind == "w" else 1.0)
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {k: v / norm for k, v in vec.items()}


def cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def dumps(vec: dict[int, float]) -> str:
    return json.dumps({str(k): round(v, 5) for k, v in vec.items()}, separators=(",", ":"))


def loads(s: str | None) -> dict[int, float]:
    if not s:
        return {}
    return {int(k): v for k, v in json.loads(s).items()}


def norm_ref(ref: str) -> str:
    """Normaliza um código para comparação (só letras/dígitos, maiúsculas)."""
    return re.sub(r"[^0-9A-Z]", "", (ref or "").upper())


_STOP = {"de", "do", "da", "dos", "das", "com", "para", "em", "e", "o", "a", "os", "as", "um", "uma", "x", "c"}


def terms(text: str) -> list[str]:
    t = normalize_text(text)
    t = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", t)
    t = re.sub(r"(?<=\d)x(?=\d)", " ", t)
    out = []
    for w in re.findall(r"[a-z]+|\d+(?:[.,/]\d+)?", t):
        if w not in out and w not in _STOP and (len(w) > 1 or w.isdigit()):
            out.append(w)
    return out


def code_norm(s: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


# Medidas, normas e designações: têm algarismos, e às vezes letras, como os códigos, mas não são a referência de ninguém.
_UNIDADE = (r"(?:mm2|mm|cm|km|m|kvar?|kva|va|kv|mv|v|v?(?:dc|ac|cc|ca)|kwh?|mw|w|ka|mah?|ah?|p|pol(?:os?)?|bar|[km]?hz|lm|k|cv|"
            r"hp|nm|kg|g|l|un|uni|mod|md|x|s|ms|min|h|n[aofc])")
_N = r"\d+(?:[.,]\d+)?"
_MEDIDA = re.compile("|".join((
    rf"{_N}(?:[/x-]{_N})*{_UNIDADE}?(?:/{_N}{_UNIDADE}?)?",     # 16A, 24VDC, 9-13A, 230/400V, 100x100, 1/2
    rf"\d+[xg]{_N}(?:mm2)?", r"[1-4]p\+?(?:n|t|e|pe)?",           # 3G2,5  1P+N
    r"[bcdkz][1-9]\d{0,2}a?", r"[a-z]{1,3}\d{1,3},\d+",         # C16 (curva C)  FV2,5
    r"m\d{1,2}(?:x\d+(?:[.,]\d+)?)?", r"ip\d\d[a-z]?", r"ik\d\d", r"pg\d{1,2}", r"nh\d{1,3}", r"dn\d+", r"vd\d\d",
    r"rj\d\d", r"rs\d{3}", r"cat\d[a-z]?", r"pt\d{3,4}", r"usb\d?", r"led\d+", r"(?:ac|dc)-?\d{1,2}[a-z]?",
    r"e(?:5|10|12|14|27|40)", r"gu?\d{1,2}(?:[.,]\d)?", r"b22d?", r"r7s", r"t[58]", r"mr1[16]", r"par\d\d",  # casquilhos
    r"h0[357][a-z0-9]*(?:-[a-z]\d?)?",                          # H07V-K
)))


def _e_medida(palavra: str) -> bool:
    p = sem_acentos(palavra)
    lados = re.split(r"->|=>|\u2192", p)  # "230VAC->5.1VDC": a entrada e a saída, não um código
    if len(lados) > 1:
        return all(_e_medida(x) for x in lados if x)
    partes = re.split(r"[.-]", p)
    if re.fullmatch(r"[\d.-]+", p) and (len(partes) > 2 or len(partes) == 2 and len(partes[0]) + len(partes[1]) > 6):
        return False  # "40.52.9.024.0000", "1-1415898-1": só algarismos, mas são códigos
    return bool(_MEDIDA.fullmatch(p)) and not re.fullmatch(r"\d{5,}", p)


def looks_like_code(q: str) -> bool:
    """O texto é um código (do fabricante ou da loja) e mais nada? "5SY4116-7" e "XVB L0M4" são; "disjuntor 16A" e "sensor
    M12" não: as medidas e as normas não são códigos."""
    q = q.strip()
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-.,/ ]{2,30}", q)) and codigo_no_pedido(q) == " ".join(q.split())


def _pedacos(texto: str) -> list[str]:
    return [w for w in (p.strip(".,;:()\"'") for p in texto.split()) if w]


# o que vem antes do nome de uma gama ("gama SITOP PSU100S", "série S7-1200")
_ANTES_DA_GAMA = re.compile(r"(?i)^(?:gamas?|s[ée]ries?|linhas?|fam[íi]lias?|range|series|family|reihe)$")
_NAO_E_GAMA = frozenset("ISO DIN EN IEC VDMA NPT BSP BSPP BSPT PNP NPN LED USB PVC CE UL RAL".split())


def _parece_gama(w: str) -> bool:
    """Curto, começa por uma letra e tem algarismos, sem ser uma medida: "PSU100S", "S7-1200", "XS6". Os códigos que
    começam por um algarismo ("5SY4116", "3RT2016") são referências, ainda que incompletas."""
    n = code_norm(w)
    return (3 <= len(n) <= 8 and n[0].isalpha() and bool(re.search(r"\d", n)) and w.isascii()
            and not _e_medida(w))


def _quase_tudo_em_maiusculas(texto: str) -> bool:
    letras = [c for c in texto if c.isalpha()]
    return bool(letras) and sum(c.isupper() for c in letras) > 0.6 * len(letras)


def gamas_no_pedido(texto: str) -> list[str]:
    """Os nomes de gamas escritos no texto, que não são a referência de nenhum produto: o que vem depois de "gama",
    "série", "range"... ("gama SITOP PSU100S" -> ["PSU100S"]), e o código curto logo a seguir ao nome de uma família em
    maiúsculas ("SITOP PSU100S", "SIMATIC S7-1200"). O nome da família (só letras) não é código: não entra. A família
    só conta se se destacar: num texto quase todo em maiúsculas ("RACOR RAPIDO QSL-10H") não, e uma marca ("FESTO
    QSL-10H") também não."""
    from .medidas import marca_reconhecida, normalize_text  # aqui: medidas importa este módulo
    palavras = _pedacos(texto)
    destaca = not _quase_tudo_em_maiusculas(texto)
    out = []
    for i, w in enumerate(palavras):
        antes = palavras[i - 1] if i else ""
        antes2 = palavras[i - 2] if i > 1 else ""
        familia = (destaca and len(antes) >= 4 and antes.isalpha() and antes.isupper() and antes not in _NAO_E_GAMA
                   and not _ANTES_DA_GAMA.match(antes) and not marca_reconhecida(normalize_text(antes)))
        if _parece_gama(w) and (_ANTES_DA_GAMA.match(antes) or familia or (antes.isalpha() and _ANTES_DA_GAMA.match(antes2))):
            out.append(w)
    return out


def codigo_no_pedido(texto: str) -> str | None:
    """O código que vem escrito no pedido, tal como foi escrito ("contactor Siemens 3RT2016-1BB41" -> "3RT2016-1BB41"), ou
    None. Pode ter espaços ("XVB L0M4", "6ES7 138-4CA00-0AA0") e pode não estar completo ("5SY4116"). Uma gama ("gama
    SITOP PSU100S", "SIMATIC S7-1200") não é um código: é de muitos produtos (gamas_no_pedido)."""
    gamas = {code_norm(g) for g in gamas_no_pedido(texto)}
    palavras = [w for w in _pedacos(texto) if not (gamas and code_norm(w) in gamas)]

    def mistura(w: str) -> bool:  # letras e algarismos, sem ser uma medida: pedaço de um código
        return bool(re.search(r"\d", w) and re.search(r"[A-Za-z]", w)) and w.isascii() and not _e_medida(w)

    def forte(w: str) -> bool:
        return len(code_norm(w)) >= 5 and (mistura(w) or (bool(re.fullmatch(r"[\d.-]+", w)) and not _e_medida(w)))

    achados, i = [], 0
    while i < len(palavras):
        w, seguinte = palavras[i], palavras[i + 1] if i + 1 < len(palavras) else ""
        if not (mistura(w) or forte(w)) or (w.isdigit() and re.fullmatch(_UNIDADE, seguinte.lower())):
            i += 1  # "10000 m" também não é um código
            continue
        inicio, fim = i, i + 1
        while fim < len(palavras):
            w = palavras[fim]
            seguinte = palavras[fim + 1] if fim + 1 < len(palavras) else ""
            ate_aqui = len(code_norm("".join(palavras[inicio:fim])))
            if mistura(w) and (ate_aqui < 5 or len(code_norm(w)) < 7):
                fim += 1  # "6ES7 138-4CA00-0AA0"; já "5SY4116-7 5SY4110-7" são dois códigos
            elif re.fullmatch(r"\d{2,4}", w) and mistura(seguinte):
                fim += 1  # "6ES7 214 1AG40"
            elif len(palavras[fim - 1]) <= 3 and re.fullmatch(r"[A-Za-z]\d{2,3}", w):
                fim += 1  # "LC1 D25": sozinho, "D25" era uma curva D de 25 A
            elif fim == inicio + 1 and palavras[inicio].isdigit() and re.fullmatch(r"[A-Z]{3}", w):
                fim += 1  # "37131 CBR": o código da Efapel acaba na cor
            else:
                break
        antes = palavras[inicio - 1] if inicio else ""
        if not forte(palavras[inicio]) and re.fullmatch(r"[A-Za-z]{2,3}", antes) and (antes.isupper() or len(palavras) == 2):
            inicio -= 1  # "XVB L0M4"
        achados.append(" ".join(palavras[inicio:fim]))
        i = fim
    sozinho = len(palavras) <= 2 or (achados and len(achados[0].split()) == len(palavras))
    achados = [c for c in achados if re.search(r"\d", c) and len(code_norm(c)) >= (3 if sozinho else 5)]
    return max(achados, key=lambda c: len(code_norm(c)), default=None)


# campos por preencher num código: "DSBC-32- -PPVA-N3", "DSBC-32-...-PPVA", "DSBC-32-xx-PPVA", "DSBC-□-PPVA"
_CAMPO_VAZIO = re.compile(r"-\s+-|--|^\s*-|-\s*$|\s-\s|\.\.\.|…|[□■◻◼?*]|(?:^|[-\s/.])x{2,}(?=$|[-\s/.])", re.I)


def codigo_modelo(ref: str) -> bool:
    """O código é um modelo, com partes vazias ou por preencher (espaços entre hífenes, "...", "xx", "□"): nunca é a
    referência de um produto; é a página de uma série, onde se escolhe o modelo."""
    return bool(_CAMPO_VAZIO.search((ref or "").strip()))


def codigos_em(texto: str) -> list[str]:
    """Pedaços do pedido que podem ser um código ("autómato siemens 6ES7138-4CA00-0AA0"), dos mais compridos para os mais
    curtos. Alguns não são: servem para comparar com códigos conhecidos, nunca como resposta."""
    palavras = _pedacos(texto)
    out = []
    for n in (3, 2, 1):  # há códigos escritos com espaços ("XVB L0M4")
        for i in range(len(palavras) - n + 1):
            c = " ".join(palavras[i:i + n])
            norma = code_norm(c)
            if len(norma) >= (6 if norma.isdigit() else 5) and any(x.isdigit() for x in norma) and c not in out:
                out.append(c)
    return out


def relevance(item_text: str, pedido: str, query: str) -> float:
    """Pontuação 0..2 de um item da lista face ao pedido (e ao código pesquisado, se for um código)."""
    it = set(terms(item_text))
    pt = terms(pedido)
    cov = sum(1 for t in pt if t in it) / len(pt) if pt else 0.0
    if any(t[0].isdigit() and t not in it for t in pt):
        cov *= 0.6
    bonus = 0.0
    if looks_like_code(query) and code_norm(query) and code_norm(query) in code_norm(item_text):
        bonus = 1.0  # o item tem exatamente o código pesquisado
    return cov + bonus


def as_written(ref: str, nome: str) -> str:
    """Se o nome do produto escreve o mesmo código com separadores ("5SY4116-7" vs "5SY41167"), usa essa forma."""
    alvo = code_norm(ref)
    for tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-/]+[A-Za-z0-9]", nome or ""):
        if tok != ref and code_norm(tok) == alvo:
            return tok
    return ref
