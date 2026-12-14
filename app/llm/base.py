"""O que os motores partilham. A interface (MotorLLM) está em dominio/portas.py."""
from __future__ import annotations

import json
import re

from ..dominio.portas import LLMError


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
