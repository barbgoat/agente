"""Níveis de pesquisa: quanto esforço pôr em cada pedido, como o nível de esforço do Claude.

LOW responde depressa e gasta pouco; HIGH demora mais, gasta mais e procura mais fundo. Só dados: quem os aplica é
a pesquisa (search.py) e os motores (llm/).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from . import parametros


def _valor(x: str | float | None) -> float | None:
    """Um número, ou o nome de um valor do regras.toml."""
    return parametros.valor(x) if isinstance(x, str) else x


@dataclass(frozen=True)
class Nivel:
    id: str                  # valor guardado em config.json
    nome: str                # texto do botão
    resumo: str              # uma palavra, por baixo do nome
    texto: str               # a descrição, com os valores do regras.toml entre chavetas
    esforco: str             # raciocínio pedido ao motor para analisar os resultados: low | medium | high
    modelo_rapido: bool      # analisa com o modelo de reserva (mais rápido), se houver, em vez do principal
    limite: str | float      # quanto esperar pelo modelo principal antes de passar para a reserva (s, ou o nome do valor)
    termos_do_motor: bool    # o motor propõe termos de pesquisa (mais um pedido); senão usa as palavras do pedido
    vezes: str | int         # páginas lidas por site = este número x web.paginas_por_site
    catalogo_antes: bool     # completa o catálogo da loja antes de responder (senão, depois)
    # mostra logo os resultados sem motor e dá ao motor, no total, este tempo para os melhorar (None: espera por ele)
    motor_total: str | float | None = None

    @property
    def limite_s(self) -> float:
        return float(_valor(self.limite))

    @property
    def vezes_paginas(self) -> int:
        return int(_valor(self.vezes))

    @property
    def motor_total_s(self) -> float | None:
        x = _valor(self.motor_total)
        return None if x is None else float(x)

    @property
    def descricao(self) -> str:
        return self.texto.format(**{k: f"{x:g}" for k, x in asdict(parametros.v()).items()})


NIVEIS: dict[str, Nivel] = {n.id: n for n in (
    Nivel("low", "LOW", "rápida",
          "LOW: a mais rápida e a que gasta menos. Mostra logo os resultados sem motor e faz um só pedido ao motor, "
          "com o modelo rápido: se responder em {low_motor_s} s, os resultados são atualizados. "
          "Boa para códigos e materiais bem descritos.",
          esforco="low", modelo_rapido=True, limite=30, termos_do_motor=False, vezes=1,
          catalogo_antes=False, motor_total="low_motor_s"),
    Nivel("medium", "MEDIUM", "média",
          "MEDIUM: equilibrada. O motor escolhe os termos de pesquisa e o modelo principal analisa os resultados "
          "(se não responder em {medium_espera_s} s, usa o modelo de reserva).",
          esforco="medium", modelo_rapido=False, limite="medium_espera_s", termos_do_motor=True, vezes=1,
          catalogo_antes=False),
    Nivel("high", "HIGH", "completa",
          "HIGH: a mais completa, a mais lenta e a que gasta mais. Lê {high_paginas_vezes} vezes as páginas, completa o "
          "catálogo da loja antes de responder e dá mais tempo ao modelo principal (até {high_espera_s} s).",
          esforco="high", modelo_rapido=False, limite="high_espera_s", termos_do_motor=True,
          vezes="high_paginas_vezes", catalogo_antes=True),
)}
NIVEL_PADRAO = "medium"

PAGINAS_EM_PARALELO = 3  # de cada site, em todos os níveis (com a pausa de infra/http.py entre o início de cada pedido)
