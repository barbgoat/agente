"""Interface única para os motores de IA (todos em cloud)."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass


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


class LLMProvider(ABC):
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


def parse_json_text(text: str) -> dict:
    """Extrai JSON de uma resposta de texto (tolerante a ```json ...```)."""
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    else:
        a, b = text.find("{"), text.rfind("}")
        if a >= 0 and b > a:
            text = text[a:b + 1]
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError) as e:
        raise LLMError(f"Resposta não é JSON válido: {e}") from e
    if not isinstance(data, dict):
        raise LLMError("Resposta JSON não é um objeto")
    return data
