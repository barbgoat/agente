"""O tipo de material de um pedido e de um produto, com sinónimos: sem motor, uma alternativa só aparece se for do mesmo
tipo que o pedido. Partilhar a palavra não chega ("cilindro de fechadura" não serve para "cilindro pneumático"), e um
número igual ("100") também não.

Cada tipo tem três padrões, sobre o texto sem acentos e em minúsculas:
- pedido: como um pedido o nomeia (pode ser mais solto: "cilindro Festo 32x100" é um cilindro pneumático);
- produto: o que o nome, a marca ou a página do produto têm de dizer para ser desse tipo;
- nao: o que faz dele outra coisa; vale para o pedido e para o nome do produto (não para a página, que fala de tudo).
Os materiais que não estão aqui seguem só a regra das palavras (mesmo_material).

Alguns tipos têm subtipos, que são tipos diferentes: um sensor indutivo não serve a quem pede um capacitivo, um
ultrassónico, um fotoelétrico ou um magnético (SUBTIPOS). As lojas abreviam: "DET ULT", "SEN CAP", "DET IND".
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .medidas import MARCAS_COMUNS, SINONIMOS, tokens
from .texto import _UNIDADE, sem_acentos, terms


@dataclass(frozen=True)
class Tipo:
    nome: str
    pedido: re.Pattern
    produto: re.Pattern
    nao: re.Pattern | None = None
    geral: "Tipo | None" = None  # num subtipo ("sensor indutivo"), o tipo de que é ("sensor")


def _p(s: str) -> re.Pattern:
    return re.compile(s)


_PNEUMATICA = r"festo|smc|camozzi|norgren|aventics|airtac|metal\s*work|pneumax|univer|parker"
_FECHADURA = r"\bcilindros?\b.{0,40}\b(?:fechadura|chave|porta|seguranca|europeu)|\bcanhao\b|\block\s*cylinder|\bbombin"
_CILINDRO_PRODUTO = (
    rf"\bcilindros?\b.{{0,60}}\b(?:pneumatic|neumatic|ar\s+comprimido|duplo\s+efeito|simples\s+efeito|dupla\s+acao|"
    rf"simples\s+acao|iso\s*-?\s*(?:15552|6432|6431|21287)|vdma|compacto|normalizado|padronizado|guiado|embolo|amortec|"
    rf"{_PNEUMATICA})|\b(?:{_PNEUMATICA})\b.{{0,60}}\bcilindros?\b|\b(?:micro|mini)cilindro|\bpist(?:ao|oes)\s+pneumatic|"
    r"\ba(?:c)?tuador(?:es)?\s+(?:linear(?:es)?\s+)?pneumatic|\b(?:pneumatic|air|compact|iso)\s+cylinder|"
    r"\bcylinders?\b.{0,30}\bpneumatic")
_ELETROVALVULA = (r"\bel[ei]c?trovalvul|\bvalvulas?\s+(?:solenoide|eletromagnetic|electromagnetic|pneumatic|de\s+comando|"
                  r"direcion|distribuidor)|\bsolenoid\s+valve|\belectrovanne|\bvalvulas?\b.{0,30}(?<![\d/])[2345]/[23](?![\d/])")
_RACOR = (r"\bracor|\bfittings?\b|\braccord|\buniao\s+(?:rapida|instantanea|pneumatica)|\bconector(?:es)?\s+(?:rapido|"
          r"instantaneo|pneumatico|roscado|de\s+encaixe|push)|\bpush[\s-]*in\b|\bligacao\s+rapida|\bengate\s+rapido|"
          r"\bconexao\s+(?:rapida|instantanea)")
_DISJUNTOR = r"\bdisj|\bmcb\b|\bcircuit\s+breaker|\bmagnetotermic|\binterruptor\s+automatico|\bdisyuntor|\bdisjoncteur"
_CONTACTOR = r"\bcontact(?:or|eur)|\bcontator|\bcont(?=\d|\.|\s)"
_ABREV_SENSOR = r"\b(?:det|sen|sens)\.?\s+(?:ind|cap|ult|fot|mag|prox)\b"  # "DET ULT", "SEN CAP" (lojas)
_SENSOR = (r"\bsensor|\bdetet|\bdetect|\bproximity|\bfotocelula|\bbarreira\s+(?:fotoeletric|optic)|\bfim\s+de\s+curso|"
           rf"\binterruptor\s+de\s+posicao|{_ABREV_SENSOR}")
_PROJETOR = r"\bproje[ct]{1,2}or|\bholofote|\bfloodlight"  # iluminação (o "proj" das lojas só no produto)
_FONTE = r"\bfontes?\s+(?:de\s+)?alimenta|\bpower\s+supply|\bfuente\s+de\s+alimenta|\balimentacao\s+(?:comutada|regulada)"

TIPOS: tuple[Tipo, ...] = (  # pela ordem: "cilindro de fechadura" antes de "cilindro"
    Tipo("cilindro de fechadura", _p(_FECHADURA), _p(_FECHADURA)),
    Tipo("cilindro pneumático",
         _p(r"\bcilindros?\b|\bpist(?:ao|oes)\s+pneumatic|\ba(?:c)?tuador(?:es)?\s+(?:linear|pneumatic)|"
            r"\b(?:pneumatic|air)\s+cylinder"),
         _p(_CILINDRO_PRODUTO),
         _p(r"fechadura|\bchave|\bporta\b|transformador|bobinag|\bgas\b|garrafa|\brolos?\b|impressao|hidraulic|"
            r"\bcanhao\b|\bmotor\s+de\s+combustao")),
    Tipo("eletroválvula", _p(_ELETROVALVULA), _p(_ELETROVALVULA)),
    Tipo("racor", _p(_RACOR), _p(_RACOR)),
    Tipo("tubo pneumático",
         _p(r"\b(?:tubo|tubagem|mangueira)s?\b.{0,20}\b(?:pneumatic\w*|ar\s+comprimido|pu|pa|poliuretano|poliamida)\b"),
         _p(r"\b(?:tubos?|tubagem|mangueiras?|tube|tubing|hose)\b"),
         _p(r"\btubos?\s+(?:de\s+)?(?:led|fluorescente|isolante|anelado|corrugado|vd|escape)|termorretr|\bcalha")),
    Tipo("disjuntor", _p(_DISJUNTOR), _p(_DISJUNTOR)),
    Tipo("contactor", _p(_CONTACTOR), _p(_CONTACTOR)),
    Tipo("sensor", _p(rf"\bsensor|\bdetet|\bdetect|{_ABREV_SENSOR}"), _p(_SENSOR)),
    Tipo("fonte de alimentação", _p(_FONTE + r"|\bfontes?\b.{0,30}\b\d+\s*v"), _p(_FONTE + r"|\bfontes?\b")),
    Tipo("projetor", _p(_PROJETOR), _p(_PROJETOR + r"|\bproj\b|flood"),
         _p(r"\bvideo\s*-?proje|\bproje[ct]{1,2}or(?:es)?\s+(?:de\s+)?(?:video|multimedia|dados|slides)")),
)


# os subtipos de cada tipo: como os nomeiam o pedido, o fabricante e as lojas (em português e em inglês)
_SUB_SENSOR = {
    "sensor indutivo": rf"\bindu[ck]?tiv|\binduktiv|\b(?:det|sen|sens|detet)\.?\s+ind\b",
    "sensor capacitivo": r"\bcapaci?tiv|\bkapazitiv|\b(?:det|sen|sens|detet)\.?\s+cap\b",
    "sensor ultrassónico": r"\bultra-?s+on|\bultraschall|\b(?:det|sen|sens|detet)\.?\s+ult\b",
    "sensor fotoelétrico": (r"\bfoto-?e?l[ei]c?tric|\bphoto-?e?l[ei]c?tric|\bfotoc[ei]lul|\boptic|\bbarreira\s+(?:fotoe|"
                            r"optic|de\s+luz)|\b(?:det|sen|sens|detet)\.?\s+fot|\breflex|\bdifus|\blaser"),
    "sensor magnético": r"\bmagnetic|\breed\b|\b(?:det|sen|sens|detet)\.?\s+mag\b",
}
_GERAL = {t.nome: t for t in TIPOS}
SUBTIPOS: dict[str, tuple[Tipo, ...]] = {
    "sensor": tuple(Tipo(nome, _p(p), _p(p), _p("|".join(q for n, q in _SUB_SENSOR.items() if n != nome)),
                         _GERAL["sensor"]) for nome, p in _SUB_SENSOR.items()),
}


def _t(texto: str | None) -> str:
    return " ".join(sem_acentos(texto or "").split())


# antes de um tipo, dizem para que é o produto, não o que ele é: "módulo de seletividade para fonte de alimentação",
# "suporte para sensor M12", "kit de fixação para cilindros", "accessory for power supply"
_PARA = re.compile(r"(?:\bpara|\bp/|\bfor|\bpour|\bpara\s+uso\s+com|\bcompativ\w*\s+com|\bcompatible\s+with|"
                   r"\bdestinad[oa]s?\s+a|\badequad[oa]s?\s+(?:para|a)|\buse\s+with)"
                   r"\s+(?:(?:o|a|os|as|um|uma|the|an?)\s+)?$")


def _diz(padrao: re.Pattern, texto: str) -> bool:
    """O texto diz que é deste tipo: o padrão aparece sem ser como destino ("para fonte de alimentação")."""
    return any(not _PARA.search(texto[max(0, m.start() - 30):m.start()]) for m in padrao.finditer(texto))


def tipo_do_pedido(pedido: str) -> Tipo | None:
    """O tipo do pedido: o que o pedido nomeia primeiro ("sensor magnético para cilindro" é um sensor; no mesmo sítio,
    o primeiro da tabela) e, se o pedido o disser, o subtipo ("sensor indutivo"). Um pedido que nomeia dois subtipos
    fica no tipo geral."""
    t = _t(pedido)
    achados = [(m.start(), i, tipo) for i, tipo in enumerate(TIPOS) if (m := tipo.pedido.search(t))]
    if not achados:
        return None
    tipo = min(achados, key=lambda x: x[:2])[2]
    if tipo.nao and tipo.nao.search(t):
        return None
    subs = [s for s in SUBTIPOS.get(tipo.nome, ()) if s.pedido.search(t)]
    return subs[0] if len(subs) == 1 else tipo


def e_do_tipo(tipo: Tipo, nome: str, pagina: str = "", marca: str | None = None) -> bool:
    """O produto é deste tipo: o nome (com a marca) ou a página dizem-no (não como destino: "módulo para fonte de
    alimentação" não é uma fonte), e o nome não diz que é outra coisa.
    Num subtipo: o nome não diz outro subtipo; e, se não disser nenhum, serve um produto do tipo geral cuja página não
    fale de outro subtipo sem falar deste (o subtipo fica por saber)."""
    n = _t(f"{marca or ''} {nome}")
    if tipo.nao and tipo.nao.search(n):
        return False
    p = _t(pagina)
    if _diz(tipo.produto, n) or _diz(tipo.produto, p):  # "para fonte de alimentação" não diz que é uma fonte
        return True
    if tipo.geral is not None and e_do_tipo(tipo.geral, nome, pagina, marca):
        return not (tipo.nao and tipo.nao.search(p))
    return False


# não dizem o que o material é: uma cor ou "conjunto" iguais não chegam
_GENERICAS = frozenset((
    "branco", "branca", "preto", "preta", "cinzento", "cinzenta", "cinza", "vermelho", "vermelha", "azul", "verde",
    "amarelo", "amarela", "castanho", "castanha", "novo", "nova", "tipo", "pack", "conjunto", "unidade", "unidades",
    "peca", "pecas", "metro", "metros", "alta", "baixa", "grande", "pequeno", "pequena", "standard", "normal",
    "led", "leds", "sim", "nao", "com", "sem"))  # LED: há-o em relés, botões e sinalizadores (3.18)


_FEMININOS = ("eletroválvula", "fonte de alimentação")


def um(nome: str) -> str:
    """ "um cilindro pneumático", "uma eletroválvula"."""
    return f"{'uma' if nome in _FEMININOS else 'um'} {nome}"


def tipo_do_produto(nome: str, marca: str | None = None) -> Tipo | None:
    """O tipo que o nome do produto (com a marca) diz, e o subtipo se o disser ("DET ULT M18" é um sensor
    ultrassónico), ou None se não disser nenhum dos da tabela."""
    n = _t(f"{marca or ''} {nome}")
    for tipo in TIPOS:
        if _diz(tipo.produto, n) and not (tipo.nao and tipo.nao.search(n)):
            subs = [s for s in SUBTIPOS.get(tipo.nome, ()) if s.produto.search(n)]
            return subs[0] if len(subs) == 1 else tipo
    return None


def do_mesmo_tipo(pedido: Tipo, produto: Tipo | None) -> str:
    """Compara o tipo do pedido com o que o nome de um produto diz: "mesmo", "outro" ou "?" (o nome diz só o tipo
    geral, sem o subtipo pedido)."""
    if produto is None:
        return "?"
    if produto is pedido or produto.geral is pedido:
        return "mesmo"
    if pedido.geral is not None and produto is pedido.geral:
        return "?"
    return "outro"


def palavras_do_material(texto: str) -> list[str]:
    """As palavras que dizem o que é: sem números, unidades ("mm"), marcas, cores nem palavras de duas letras."""
    return [w for w in terms(texto) if not w[0].isdigit() and len(w) > 2 and not re.fullmatch(_UNIDADE, w)
            and w not in MARCAS_COMUNS and w not in _GENERICAS]


def _mesma_palavra(a: str, b: str) -> bool:
    """ "tubos" e "tubo", "pneumatica" e "pneumatico", "disjuntor" e "disj" (medidas.SINONIMOS)."""
    if a == b or (min(len(a), len(b)) >= 5 and a[:5] == b[:5]) or (len(a) >= 4 and b.startswith(a)) or (
            len(b) >= 4 and a.startswith(b)):
        return True
    return b in SINONIMOS.get(a, ()) or a in SINONIMOS.get(b, ())


def mesmo_material(pedido: str, nome: str, pagina: str = "", marca: str | None = None, so_tipo: bool = False) -> bool:
    """Sem motor, o produto pode aparecer para este pedido? Se o tipo do pedido é conhecido (TIPOS), o produto tem de ser
    desse tipo. Senão, tem de partilhar com o pedido pelo menos uma palavra do material (um número igual nunca chega),
    também traduzida, como na comparação (3.18, 3.19: "duplo" e "double", "caixa" e "case"). Um pedido sem palavras (só
    números) não se filtra aqui. so_tipo: o pedido traz um código; aí só conta o tipo (o código já diz o que é, e a
    regra dos códigos trata do resto)."""
    from .tradutor import em_portugues  # 3.19: o produto também em português
    nome, pagina = em_portugues(nome or ""), em_portugues(pagina or "")
    tipo = tipo_do_pedido(pedido)
    if tipo is not None:
        return e_do_tipo(tipo, nome, pagina, marca)
    if so_tipo:
        return True
    do_pedido = palavras_do_material(pedido)
    if not do_pedido:
        return True
    texto = f"{nome} {pagina}"
    do_produto = palavras_do_material(texto)
    if any(_mesma_palavra(a, b) for a in do_pedido for b in do_produto):
        return True
    from .caracteristicas import _tem_palavra, tem_o_tipo  # aqui: caracteristicas importa este módulo
    tem = set(tokens(texto))
    return tem_o_tipo(pedido, texto, certeza=True) or any(_tem_palavra(w, tem, texto) for w in do_pedido)
