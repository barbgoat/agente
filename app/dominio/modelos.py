"""Tipos de dados partilhados por todas as camadas.

Os resultados são dicionários (a interface acrescenta-lhes o estado e vão para JSON nas comparações): os
TypedDict só dizem que campos têm, não mudam o que são ao correr.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypedDict


NAO_ENCONTRADO = "não encontrado"
# O resultado de cada linha (REGRAS.md, secção 4), do melhor para o pior: é a ordem da tabela e dos filtros
IGUAL = "Igual"                      # tudo confere (4.4)
FALTA_CONFIRMAR = "Falta confirmar"  # alguma característica por confirmar, ou a página não foi lida (4.2)
MUITO_PARECIDO = "Muito parecido"    # mudam de 1 a `flexiveis_max` flexíveis (4.3)
NAO_SERVE = "Não serve"              # excluído: não aparece na tabela, fica em "N excluídos" com o motivo (4.1)
ORDEM_CONFIANCAS = (IGUAL, FALTA_CONFIRMAR, MUITO_PARECIDO, NAO_SERVE, NAO_ENCONTRADO)
# os nomes antigos (4.12): os registos guardados com eles continuam válidos
A_CONFIRMAR = FALTA_CONFIRMAR
OPCAO = "opção"
NOMES_ANTIGOS = {"exato": IGUAL, "provável": IGUAL, "a confirmar": FALTA_CONFIRMAR, OPCAO: FALTA_CONFIRMAR,
                 "alternativa": MUITO_PARECIDO}


def nivel(confianca: str | None) -> str | None:
    """O resultado com o nome de hoje: "provável" -> "Igual" (4.12)."""
    return NOMES_ANTIGOS.get(confianca, confianca) if confianca else confianca


# 6.8: as três fases da pesquisa, pela ordem em que se fazem; cada linha diz a sua ("seccao") e fica nessa secção
MRO, SEM_MRO, MOTOR_DE_BUSCA = "mro", "sem_mro", "motor"
FASES = {MRO: 1, SEM_MRO: 2, MOTOR_DE_BUSCA: 3}


def seccao_da_linha(r: dict) -> str:
    """A fase que encontrou a linha (6.8). As guardadas antes de 2026-12-18 tinham "fase" com a ordem antiga (1: motor
    de busca, 2: Exa nos predefinidos, 3: Exa nos extra); as de antes das fases, só a origem."""
    if r.get("seccao") in FASES:
        return r["seccao"]
    if r.get("origem") != "exa":
        return MOTOR_DE_BUSCA
    return SEM_MRO if r.get("fase") == 3 else MRO


def today() -> str:
    return time.strftime("%Y-%m-%d")


Confianca = Literal["Igual", "Falta confirmar", "Muito parecido", "Não serve", "não encontrado"]


class Material(TypedDict):
    """Uma linha do pedido."""
    descricao: str
    quantidade: float | None


class Resultado(TypedDict, total=False):
    """Uma linha da tabela de resultados."""
    pedido: str
    quantidade: float | None
    referencia: str
    marca: str | None
    fornecedor: str | None
    descricao: str | None
    preco: str | None
    data: str | None
    datasheet: str | None
    link: str | None
    confianca: Confianca
    duvida: str | None
    origem: str | None
    verificado: bool
    motor: str | None
    comparacao_id: str


class Referencia(TypedDict, total=False):
    """Uma referência validada, tal como está guardada."""
    id: str
    fornecedor: str | None
    marca: str | None
    referencia: str
    descricao: str | None
    datasheet: str | None
    preco: str | None
    data: str | None
    validado: int
    link: str | None
    confianca: str | None
    quantidade: float | None
    pedido_original: str | None
    motor: str | None
    updated_at: float
    projeto: str     # só nas pesquisas em todos os projetos
    score: float     # idem: semelhança com o pedido


@dataclass
class Projeto:
    id: str
    nome: str
    path: Path                 # onde está a base de dados (projeto.db)
    pasta: Path | None = None  # a pasta do projeto, escolhida pelo utilizador (None: guardado na pasta do programa)

    @property
    def db_path(self) -> Path:
        return self.path / "projeto.db"


@dataclass
class EntradaCatalogo:
    url: str
    nome: str                      # nome do produto (pode ser abreviado, ex: tirado do URL)
    codigo_loja: str = ""          # código interno da loja (ex: código Sonepar)
    categoria: str = ""            # nome da categoria, se conhecido
    marca: str = ""
    referencia: str = ""           # referência do FABRICANTE, se a listagem a mostrar
    cat: str = ""                  # código da categoria no site (para ler a listagem)
    estado: int = 0                # 0 desconhecido, 1 visto numa listagem, -1 já não existe


@dataclass
class Produto:
    url: str
    fonte: str                     # domínio
    nome: str = ""
    marca: str | None = None
    referencia: str | None = None  # referência do FABRICANTE, tal como a página a escreve
    codigo_loja: str | None = None
    datasheet: str | None = None
    preco: str | None = None
    texto: str = ""                # texto da página (para confirmar códigos)
    # só o do próprio produto (nome, descrição, características): onde se confirmam as medidas. None: não se separou
    texto_produto: str | None = None
    inexistente: bool = False      # a página do produto já não existe (HTTP 404/410)
    ref_da_ficha: bool = False     # a referência foi lida na ficha técnica (PDF)
    estado: str = ""               # o que o utilizador tem de saber se não for um produto novo (ex: recondicionado)


@dataclass
class Ficha:
    """O texto de uma ficha técnica (PDF), uma página por elemento. erro: porque não se leu (vazio se se leu)."""
    url: str
    paginas: list[str] = field(default_factory=list)
    erro: str = ""


@dataclass
class LinkWeb:
    """Um link que a pesquisa na Web (Exa) devolveu: só o endereço e o título. A página lê-a a app."""
    url: str
    titulo: str = ""


@dataclass
class PaginaFabricante:
    """Uma página de um fabricante, aberta com o leitor da app depois da pesquisa na Web.
    tipo: "artigo" (um produto), "série" (escolhe-se o modelo no site), "categoria", "pdf" (não se abre) ou "" (não se
    sabe). referencia: escrita na página (nunca montada). erro: porque não se leu, já em português (vazio se se leu)."""
    url: str
    dominio: str = ""
    tipo: str = ""
    nome: str = ""
    referencia: str | None = None
    serie: str | None = None
    marca: str | None = None
    texto: str = ""                 # o texto do produto, onde se confirmam as medidas
    datasheet: str | None = None
    erro: str = ""
    codigo_loja: str | None = None  # o código que a loja dá ao produto ("Referência: AB54168"): nunca é a referência (1.7)
    # numa página de série, as variantes que ela lista: (código escrito na página, link para a página do artigo)
    variantes: list[tuple[str, str]] = field(default_factory=list)


# tabelas de um projeto partilhadas entre PCs (o chat não sai deste)
SYNC_TABLES = ("projetos", "referencias", "rejeitadas", "pedidos", "comparacoes")


MOTORES = ("claude", "openai")


def outro_motor(motor: str) -> str:
    return next(m for m in MOTORES if m != motor)


@dataclass
class Site:
    domain: str
    search_url: str = ""   # ex: https://www.fornecedor1.pt/pesquisa?q={q} ; vazio = detetar
