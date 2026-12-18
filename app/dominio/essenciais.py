"""O mínimo que um pedido tem de dizer para valer a pena uma pesquisa na Web (que se paga), por material: o que falta
(sem isso não se pesquisa sozinho; fica o botão "Procurar em MRO") e o que convém indicar.

Um pedido com um código ou com o nome de uma série nunca fica bloqueado, e os materiais que não estão aqui também não.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .caracteristicas import de_aparelho, marcas_em, produto_do_para
from .descoberta_web import NAO_SERIE
from .texto import codigo_no_pedido, sem_acentos


@dataclass(frozen=True)
class Falta:
    material: str
    falta: tuple[str, ...] = ()
    convem: tuple[str, ...] = ()


_N = r"\d+(?:[.,]\d+)?"
_FRACAO = r"(?:1/8|1/4|3/8|1/2|3/4)"
_MM = rf"(?:\b{_N}\s*mm\b|\bdiametro\s*(?:de\s*)?{_N}|\bd\s*{_N}\b|\btubo\s*(?:de\s*)?{_N})"
_POLEGADA = rf"(?<![\d/]){_FRACAO}(?![\d/])"
_ROSCA = (rf"(?:\b(?:g|r|rc|npt|bspp?|bspt)\s*{_FRACAO}(?![\d/])|{_POLEGADA}|"
          rf"\bm(?:3|4|5|6|7|8|10|12|14|16|18|20|22|30)(?:\s*x\s*{_N})?\b)")
_VIAS = r"(?<![\d/])(?:2/2|3/2|4/2|5/2|5/3|4/3)(?![\d/])"
_TENSAO = rf"\b{_N}\s*v(?:dc|ac|cc|ca)?\b"
_SAIDA_DC = rf"(?:\b{_N}\s*v\s*(?:dc|cc)\b|\b{_N}\s*vdc\b|\b(?:5|12|15|24|48)\s*v\b(?!\s*(?:ac|ca)\b))"
_ENTRADA_AC = rf"(?:\b{_N}\s*v\s*(?:ac|ca)\b|\b{_N}\s*vac\b|\b(?:110|115|120|230|400)\s*v\b)"
_CORRENTE_OU_POTENCIA = rf"\b{_N}\s*(?:a|w|kw|va)\b"
_CORRENTE = rf"\b{_N}\s*a\b"
_FORMA_RACOR = (r"\b(?:reto|recto|direito|cotovelo|joelho|curva|angular|uniao|reducao|cruz|banjo|passa\s*-?\s*muro|"
                r"te|tee|elbow|straight)\b|\bem\s+[tly]\b|(?<![\w/-])[tly](?![\w/-])")
_TIPO_SENSOR = (r"indutiv|capacitiv|fotoeletric|fotoelectric|optic|magnetic|reed|ultrasson|ultra-?son|pressao|"
                r"temperatura|nivel|fim\s+de\s+curso|barreira|laser|radar|proximidade|presenca|movimento|fluxo|"
                r"caudal|vazao|\bcor\b|contraste")


def _racor(t: str) -> Falta:
    falta, convem = [], []
    tubo, rosca = re.search(_MM, t), re.search(_ROSCA, t)
    if not re.search(_FORMA_RACOR, t):
        falta.append("a forma (reto, cotovelo, T)")
    if not (tubo or rosca):
        falta.append("a medida do tubo (ex.: 8 mm) ou a rosca (ex.: G1/4)")
    elif not rosca and not re.search(r"\buniao\b", t):
        convem.append("a rosca (ex.: G1/4)")
    elif not tubo:
        convem.append("o diâmetro do tubo (ex.: 8 mm)")
    return Falta("racor", tuple(falta), tuple(convem))


def _tubo(t: str) -> Falta:
    falta = () if re.search(_MM, t) or re.search(_POLEGADA, t) else ("o diâmetro exterior (ex.: 8 mm)",)
    convem = () if re.search(r"\b(?:pu|pa|pe|poliuretano|poliamida|nylon|pvc|silicone|ptfe)\b", t) else (
        "o material (PU ou PA)",)
    return Falta("tubo", falta, convem)


def _sensor(t: str) -> Falta:
    falta = () if re.search(_TIPO_SENSOR, t) else ("o tipo (indutivo, capacitivo ou fotoelétrico)",)
    convem = []
    if not re.search(r"\bm(?:8|12|18|30)\b", t):
        convem.append("a rosca (ex.: M12, M18)")
    if not re.search(r"\b(?:pnp|npn)\b", t):
        convem.append("a saída (PNP ou NPN)")
    if not re.search(rf"\b{_N}\s*mm\b|\balcance\b", t):
        convem.append("o alcance (ex.: 4 mm)")
    return Falta("sensor", falta, tuple(convem))


def _fonte(t: str) -> Falta:
    falta = []
    if not re.search(_SAIDA_DC, t):
        falta.append("a tensão de saída (ex.: 24 V DC)")
    if not re.search(_CORRENTE_OU_POTENCIA, t):
        falta.append("a corrente ou a potência (ex.: 5 A ou 120 W)")
    convem = () if re.search(_ENTRADA_AC, t) else ("a tensão de entrada (ex.: 230 V AC)",)
    return Falta("fonte de alimentação", tuple(falta), convem)


def _eletrovalvula(t: str) -> Falta:
    falta = []
    rosca, vias = re.search(_ROSCA, t), re.search(_VIAS, t)
    if not (re.search(_TENSAO, t) or re.search(r"\bbobina\s*(?:de\s*)?\d", t)):
        falta.append("a tensão da bobina (ex.: 24 V DC)")
    if not (rosca or vias):
        falta.append("a rosca (ex.: G1/4) ou as vias (ex.: 5/2)")
    elif not vias:
        return Falta("eletroválvula", tuple(falta), ("as vias (ex.: 3/2 ou 5/2)",))
    elif not rosca:
        return Falta("eletroválvula", tuple(falta), ("a rosca (ex.: G1/4)",))
    return Falta("eletroválvula", tuple(falta))


def _cilindro(t: str) -> Falta:
    falta = []
    medidas = re.search(rf"\b{_N}\s*x\s*{_N}\b", t)  # "32x100": diâmetro x curso
    if not (medidas or re.search(rf"\bdiametro\s*(?:de\s*)?{_N}|\bd\s*{_N}\b", t)):
        falta.append("o diâmetro (ex.: 32 mm)")
    if not (medidas or re.search(rf"\bcurso\s*(?:de\s*)?{_N}", t)):
        falta.append("o curso (ex.: 100 mm)")
    convem = () if re.search(r"\biso\b", t) else ("a norma (ex.: ISO 15552)",)
    return Falta("cilindro", tuple(falta), convem)


def _inversor(t: str) -> Falta:
    aparelhagem = re.search(r"escada|aparelhagem|parede|encastrar|saliente|embutir|tecla|mecanismo|modulo|intermedio", t)
    fontes = re.search(r"\bfontes?\b|\brede\b|gerador|\bgrupo\b|i\s*-?\s*0\s*-?\s*ii|transferencia|changeover|transfer", t)
    falta = () if aparelhagem or fontes else (
        "se é aparelhagem de parede (inversor de escada) ou um comutador de fontes (rede e gerador)",)
    convem = ("a corrente e os polos (ex.: 40 A, 4P)",) if fontes and not re.search(_CORRENTE, t) else ()
    return Falta("interruptor inversor", falta, convem)


_MATERIAIS = (  # pela ordem: "racor para tubo 8mm" é um racor
    (r"\bcilindro", _cilindro),
    (r"\belec?trovalvula|\bvalvula\s+(?:solenoide|pneumatica|de\s+comando)", _eletrovalvula),
    (r"\bracor|\bfitting", _racor),
    (r"\btubo\b|\bmangueira", _tubo),
    (r"\bsensor|\bdetetor|\bdetector", _sensor),
    (r"\bfonte\b", _fonte),
    (r"\b(?:interruptor|comutador)\b.*\binversor\b|\binversor\b.*\b(?:interruptor|comutador)\b", _inversor),
)


def serie_no_pedido(pedido: str) -> str | None:
    """Um nome de série escrito no pedido, em maiúsculas ("racor QS 8mm" -> "QS"): não é norma, unidade nem marca."""
    for w in re.findall(r"(?<![\w-])[A-Z]{2,}(?:-[A-Z]+)*(?![\w-])", pedido or ""):
        if w not in NAO_SERIE and not marcas_em(w):
            return w
    return None


def o_que_falta(pedido: str) -> Falta | None:
    """O que falta e o que convém indicar, ou None se o material não está na lista, ou se o pedido tem um código ou
    uma série, ou diz o modelo a que se destina ("fonte para Raspberry Pi 5": é ele que diz a tensão, 2.15). Nesses
    casos nunca bloqueia."""
    if codigo_no_pedido(pedido or "") or serie_no_pedido(pedido):
        return None
    y = produto_do_para(pedido or "")
    if y and (re.search(r"\d", y) or de_aparelho(y)):  # só uma marca ("para Siemens") não chega
        return None
    t = " ".join(sem_acentos((pedido or "").replace("ø", " diametro ").replace("Ø", " diametro ")).split())
    for padrao, regra in _MATERIAIS:
        if re.search(padrao, t):
            return regra(t)
    return None
