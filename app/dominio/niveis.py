"""Níveis de pesquisa: quanto esforço pôr em cada pedido, como o nível de esforço do Claude.

LOW responde depressa e gasta pouco; HIGH demora mais, gasta mais e procura mais fundo. Só dados: quem os aplica é
a pesquisa (search.py) e os motores (llm/).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Nivel:
    id: str                  # valor guardado em config.json
    nome: str                # texto do botão
    resumo: str              # uma palavra, por baixo do nome
    descricao: str
    esforco: str             # raciocínio pedido ao motor para analisar os resultados: low | medium | high
    modelo_rapido: bool      # analisa com o modelo de reserva (mais rápido), se houver, em vez do principal
    limite_s: float          # quanto esperar pelo modelo principal antes de passar para a reserva
    termos_do_motor: bool    # o motor propõe termos de pesquisa (mais um pedido); senão usa as palavras do pedido
    vezes_paginas: int       # páginas lidas por site = este número x web.paginas_por_site
    catalogo_antes: bool     # completa o catálogo da loja antes de responder (senão, depois)
    # mostra logo os resultados sem motor e dá ao motor, no total, este tempo para os melhorar (None: espera por ele)
    motor_total_s: float | None = None


NIVEIS: dict[str, Nivel] = {n.id: n for n in (
    Nivel("low", "LOW", "rápida",
          "LOW: a mais rápida e a que gasta menos. Mostra logo os resultados sem motor e faz um só pedido ao motor, "
          "com o modelo rápido: se responder em 15 s, os resultados são atualizados. "
          "Boa para códigos e materiais bem descritos.",
          esforco="low", modelo_rapido=True, limite_s=30, termos_do_motor=False, vezes_paginas=1,
          catalogo_antes=False, motor_total_s=15),
    Nivel("medium", "MEDIUM", "média",
          "MEDIUM: equilibrada. O motor escolhe os termos de pesquisa e o modelo principal analisa os resultados "
          "(se não responder em 30 s, usa o modelo de reserva).",
          esforco="medium", modelo_rapido=False, limite_s=30, termos_do_motor=True, vezes_paginas=1,
          catalogo_antes=False),
    Nivel("high", "HIGH", "completa",
          "HIGH: a mais completa, a mais lenta e a que gasta mais. Lê o dobro das páginas, completa o catálogo da "
          "loja antes de responder e dá mais tempo ao modelo principal (até 45 s).",
          esforco="high", modelo_rapido=False, limite_s=45, termos_do_motor=True, vezes_paginas=2,
          catalogo_antes=True),
)}
NIVEL_PADRAO = "medium"

PAGINAS_EM_PARALELO = 3  # de cada site, em todos os níveis (com a pausa de infra/http.py entre o início de cada pedido)
