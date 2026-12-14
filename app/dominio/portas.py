"""Interfaces que os serviços conhecem. As implementações estão em fontes/, llm/ e dados/."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterator, Protocol

from .modelos import EntradaCatalogo, Produto, Projeto, Referencia, Resultado


class LLMError(Exception):
    """Falha do motor (rede, chave, quota, resposta inválida...)."""


@dataclass
class Image:
    data: bytes
    media_type: str = "image/jpeg"


@dataclass
class LLMResult:
    data: dict
    motor: str
    modelo: str
    tempo_s: float
    tokens_in: int = 0
    tokens_out: int = 0
    custo_usd: float | None = None
    aviso: str | None = None


class MotorLLM(ABC):
    motor: str = ""          # "claude" | "openai"
    nome: str = ""           # nome visível
    modelo: str = ""

    @abstractmethod
    def supports_vision(self) -> bool: ...

    @abstractmethod
    def configured(self) -> bool:
        """Tem o mínimo para funcionar (chave/endpoint)?"""

    def falta(self) -> str | None:
        """O que falta para o motor funcionar, em texto curto (None = pronto)."""
        return None if self.configured() else "não configurado"

    @abstractmethod
    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = 8000, simples: bool = False) -> LLMResult:
        """Pede uma resposta JSON que cumpra `schema`. Lança LLMError em caso de falha.
        simples: tarefa fácil (ex: termos de pesquisa), que o motor pode fazer da maneira mais rápida."""

    def cost(self, tin: int, tout: int, pin: float, pout: float) -> float | None:
        if not pin and not pout:
            return None
        return round(tin / 1e6 * pin + tout / 1e6 * pout, 6)


class Fonte(Protocol):
    """Um site de um fornecedor."""
    tem_catalogo: bool
    tem_listagens: bool

    @property
    def dominio(self) -> str: ...

    def ler_produto(self, url: str) -> Produto | None: ...

    def catalogo(self, progress=None) -> Iterator[EntradaCatalogo]: ...

    def categoria_de(self, url: str) -> str | None: ...

    def listar_categoria(self, cat: str, pagina: int) -> tuple[list[EntradaCatalogo], bool]: ...


class Catalogo(Protocol):
    """Índice local dos produtos de um site."""

    def total(self) -> int: ...

    def precisa_atualizar(self, max_dias: float = ...) -> bool: ...

    def atualizar(self, fonte: Fonte, progress=None) -> int: ...

    def proxima_pagina(self, cat: str, max_dias: float = ...) -> int | None: ...

    def guardar_listagem(self, cat: str, pagina: int, entradas: list, tem_mais: bool) -> int: ...

    def aprender_marca(self, url: str, marca: str) -> None: ...

    def marcas_em(self, texto: str) -> list[str]: ...

    def marcar_inexistente(self, url: str) -> None: ...

    def pesquisar(self, texto: str, limite: int = ..., candidatos: int = ...) -> list[dict]: ...

    def por_referencia(self, ref: str, limite: int = ...) -> list[dict]: ...


class RepositorioProjeto(Protocol):
    """Dados de um projeto."""

    def save_reference(self, item: dict) -> str: ...

    def references(self) -> list[Referencia]: ...

    def reject(self, item: dict) -> None: ...

    def rejected_set(self) -> set[str]: ...

    def save_comparison(self, grupo: str, pedido: str, motor: str, modelo: str, tempo_s: float,
                        custo_usd: float | None, resultados: list[Resultado], erro: str | None) -> str: ...

    def mark_comparison(self, cid: str, validado: bool) -> None: ...

    def changes_since(self, since: float) -> dict[str, list[dict]]: ...

    def merge_rows(self, table: str, rows: list[dict]) -> int: ...


class Repositorio(Protocol):
    """Todos os projetos."""

    def list(self) -> list[Projeto]: ...

    def exists(self, pid: str) -> bool: ...

    def db(self, pid: str) -> RepositorioProjeto: ...

    def search_all(self, text: str, limit: int = ...) -> list[Referencia]: ...
