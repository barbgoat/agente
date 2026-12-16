"""Perguntas da conversa (conversa.py): tipos de material, materiais e as características que se escolhem.

Estrutura:  tipo (Elétrico, Automação, Pneumático / mecânico)
              -> material (disjuntor, relé, cilindro...)
                   -> grupos de características, cada um numa secção: Medidas, Requisitos, Marca.
Cada material tem as suas: um cabo não tem curva, um disjuntor não tem secção.

Cada opção já está escrita como as lojas escrevem ("16A", "curva C", "30mA", "3G2,5"), por isso o texto
pesquisado é exatamente o que se vê. Várias opções marcadas no mesmo grupo dão várias pesquisas
(ex: 16A e 20A = duas pesquisas); grupos sem nada marcado ficam de fora.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from ..dominio.medidas import MARCAS_POR_AREA

MAX_PESQUISAS = 12  # várias opções marcadas multiplicam as pesquisas: limite para não sobrecarregar os sites

ELETRICO, AUTOMACAO, PNEUMATICO = "Elétrico", "Automação", "Pneumático / mecânico"
TIPOS = (ELETRICO, AUTOMACAO, PNEUMATICO)
MEDIDAS, REQUISITOS, MARCA = "Medidas", "Requisitos", "Marca"
SECOES = (MEDIDAS, REQUISITOS, MARCA)

# marcas para a pesquisa escrita à mão (sem material escolhido), por tipo
# a lista única das marcas (a mesma com que se lê o pedido): dominio/medidas.py
MARCAS_POR_TIPO = {
    ELETRICO: MARCAS_POR_AREA["elétrico"],
    AUTOMACAO: MARCAS_POR_AREA["automação"],
    PNEUMATICO: MARCAS_POR_AREA["pneumático"],
}


@dataclass(frozen=True)
class Grupo:
    nome: str
    opcoes: tuple[str, ...]
    secao: str = REQUISITOS


@dataclass(frozen=True)
class Familia:
    nome: str                 # o que aparece no botão
    termo: str                # início do texto pesquisado
    tipo: str
    grupos: tuple[Grupo, ...]  # pela ordem em que entram no texto (como as lojas escrevem)


def _marca(*marcas: str) -> Grupo:
    return Grupo("Marca", marcas, MARCA)


_QUADRO = _marca("ABB", "Schneider", "Hager", "Legrand", "Siemens")
_APARELHAGEM = _marca("Efapel", "Legrand", "Schneider", "Hager", "ABB")
_PNEU = _marca("Festo", "SMC", "Parker", "Camozzi")
_CORES_APARELHAGEM = ("branco", "preto", "cinzento", "alumínio")

FAMILIAS: tuple[Familia, ...] = (
    # ------------------------------------------------------------------ elétrico
    Familia("Disjuntor", "disjuntor", ELETRICO, (
        Grupo("Polos", ("1P", "1P+N", "2P", "3P", "4P")),
        Grupo("Corrente", ("6A", "10A", "16A", "20A", "25A", "32A", "40A", "50A", "63A"), MEDIDAS),
        Grupo("Curva", ("curva B", "curva C", "curva D")),
        Grupo("Poder de corte", ("4,5kA", "6kA", "10kA"), MEDIDAS),
        _QUADRO,
    )),
    Familia("Diferencial", "interruptor diferencial", ELETRICO, (
        Grupo("Polos", ("2P", "4P")),
        Grupo("Corrente", ("25A", "40A", "63A"), MEDIDAS),
        Grupo("Sensibilidade", ("30mA", "300mA"), MEDIDAS),
        Grupo("Tipo", ("tipo AC", "tipo A", "tipo F", "tipo B")),
        _QUADRO,
    )),
    Familia("Contactor", "contactor", ELETRICO, (
        Grupo("Polos", ("3P", "4P")),
        Grupo("Corrente", ("9A", "12A", "18A", "25A", "32A", "40A"), MEDIDAS),
        Grupo("Contacto auxiliar", ("1NA", "1NF")),
        Grupo("Bobina", ("24V AC", "24V DC", "230V AC")),
        _marca("Schneider", "Siemens", "ABB", "Hager", "Legrand"),
    )),
    Familia("Fio / cabo", "cabo", ELETRICO, (
        Grupo("Tipo", ("H07V-K", "H07V-U", "H05VV-F", "XV", "RV-K")),
        Grupo("Secção (1 condutor)", ("1,5mm2", "2,5mm2", "4mm2", "6mm2", "10mm2", "16mm2"), MEDIDAS),
        Grupo("Multicondutor", ("3G1,5", "3G2,5", "4G1,5", "4G2,5", "5G1,5", "5G2,5", "5G4", "5G6"), MEDIDAS),
        Grupo("Cor", ("azul", "castanho", "preto", "cinzento", "verde/amarelo")),
        _marca("Nexans", "Prysmian", "Top Cable"),
    )),
    Familia("Tomada", "tomada", ELETRICO, (
        Grupo("Tipo", ("schuko", "schuko com obturador")),
        Grupo("Montagem", ("encastrar", "saliente")),
        Grupo("Proteção", ("IP44", "IP55", "IP65")),
        Grupo("Cor", _CORES_APARELHAGEM),
        _APARELHAGEM,
    )),
    Familia("Interruptor", "interruptor", ELETRICO, (
        Grupo("Tipo", ("simples", "comutador de lustre", "comutador de escada", "inversor", "bipolar")),
        Grupo("Montagem", ("encastrar", "saliente")),
        Grupo("Proteção", ("IP44", "IP55", "IP65")),
        Grupo("Cor", _CORES_APARELHAGEM),
        _APARELHAGEM,
    )),
    # ------------------------------------------------------------------ automação
    Familia("Relé", "relé", AUTOMACAO, (
        Grupo("Tipo", ("interface", "temporizado", "monitorização")),
        Grupo("Contactos", ("1 inversor", "2 inversores", "4 inversores")),
        Grupo("Bobina", ("24V DC", "24V AC", "230V AC")),
        _marca("Finder", "Schneider", "Omron", "Phoenix Contact", "Weidmüller"),
    )),
    Familia("Fonte de alimentação", "fonte de alimentação", AUTOMACAO, (
        Grupo("Saída", ("24V DC", "12V DC")),
        Grupo("Corrente de saída", ("2,5A", "5A", "10A", "20A"), MEDIDAS),
        Grupo("Entrada", ("230V AC", "400V AC")),
        _marca("Phoenix Contact", "Siemens", "Omron", "Mean Well", "Schneider"),
    )),
    Familia("Sensor indutivo", "sensor indutivo", AUTOMACAO, (
        Grupo("Rosca", ("M8", "M12", "M18", "M30"), MEDIDAS),
        Grupo("Alcance", ("2mm", "4mm", "8mm", "15mm"), MEDIDAS),
        Grupo("Saída", ("PNP", "NPN")),
        Grupo("Contacto", ("NA", "NF")),
        Grupo("Ligação", ("cabo", "conector M12")),
        _marca("Sick", "Omron", "ifm", "Schneider", "Pepperl+Fuchs", "Telemecanique", "Balluff"),
    )),
    Familia("Botão / sinalizador", "botão", AUTOMACAO, (
        Grupo("Tipo", ("pulsador", "seletor", "emergência", "sinalizador")),
        Grupo("Diâmetro", ("22mm", "30mm"), MEDIDAS),
        Grupo("Cor", ("verde", "vermelho", "preto", "amarelo", "branco")),
        _marca("Schneider", "Siemens", "ABB", "Eaton"),
    )),
    # ------------------------------------------------------------------ pneumático / mecânico
    Familia("Tubo pneumático", "tubo pneumático", PNEUMATICO, (
        Grupo("Diâmetro exterior", ("4mm", "6mm", "8mm", "10mm", "12mm"), MEDIDAS),
        Grupo("Material", ("PU", "PA")),
        Grupo("Cor", ("azul", "preto", "transparente")),
        _PNEU,
    )),
    Familia("Racor pneumático", "racor", PNEUMATICO, (
        Grupo("Forma", ("reto", "cotovelo", "em T")),
        Grupo("Tubo", ("4mm", "6mm", "8mm", "10mm", "12mm"), MEDIDAS),
        Grupo("Rosca", ('1/8"', '1/4"', '3/8"', '1/2"'), MEDIDAS),
        _PNEU,
    )),
    Familia("Eletroválvula", "eletroválvula", PNEUMATICO, (
        Grupo("Vias", ("3/2", "5/2", "5/3")),
        Grupo("Rosca", ('1/8"', '1/4"', '1/2"'), MEDIDAS),
        Grupo("Bobina", ("24V DC", "230V AC")),
        _PNEU,
    )),
    Familia("Cilindro pneumático", "cilindro", PNEUMATICO, (
        Grupo("Tipo", ("duplo efeito", "simples efeito")),
        Grupo("Diâmetro", ("16mm", "20mm", "25mm", "32mm", "40mm", "50mm", "63mm"), MEDIDAS),
        Grupo("Curso", ("25mm", "50mm", "100mm", "200mm"), MEDIDAS),
        Grupo("Norma", ("ISO 6432", "ISO 15552")),
        _PNEU,
    )),
)


def familia(nome: str) -> Familia | None:
    return next((f for f in FAMILIAS if f.nome == nome), None)


def familias_dos_tipos(tipos) -> list[Familia]:
    tipos = set(tipos)
    return [f for f in FAMILIAS if f.tipo in tipos]


def marcas_dos_tipos(tipos) -> list[str]:
    return list(dict.fromkeys(m for t in TIPOS if t in set(tipos) for m in MARCAS_POR_TIPO[t]))


def compor(fam: Familia, escolhas: dict[str, list[str]], extra: str = "") -> list[str]:
    """Textos a pesquisar: termo do material + uma opção de cada grupo com escolhas (+ texto livre).
    Ex: Disjuntor, {"Polos": ["1P"], "Corrente": ["16A", "20A"]} -> ["disjuntor 1P 16A", "disjuntor 1P 20A"]."""
    listas = [escolhas[g.nome] for g in fam.grupos if escolhas.get(g.nome)]
    extra = " ".join(extra.split())
    return [" ".join([fam.termo, *combo] + ([extra] if extra else [])) for combo in product(*listas)]


def compor_livre(texto: str, marcas: list[str]) -> list[str]:
    """Pesquisa escrita à mão + marcas marcadas: uma pesquisa por marca."""
    texto = " ".join(texto.split())
    if not texto:
        return []
    return [f"{texto} {m}" for m in marcas] if marcas else [texto]


def total(fam: Familia, escolhas: dict[str, list[str]]) -> int:
    n = 1
    for g in fam.grupos:
        n *= max(1, len(escolhas.get(g.nome) or []))
    return n
