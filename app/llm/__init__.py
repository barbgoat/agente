"""Fábrica de motores + fallback."""
from __future__ import annotations

from ..config import MOTORES, Config
from ..niveis import NIVEIS
from .base import Image, LLMError, LLMProvider, LLMResult
from .claude import ClaudeProvider
from .openai_compat import OpenAICompatProvider

__all__ = ["Image", "LLMError", "LLMProvider", "LLMResult", "make_provider", "Engine", "outro_motor"]


def make_provider(cfg: Config, motor: str, api_key: str | None = None) -> LLMProvider:
    if api_key is None:
        from ..secure_store import load_api_key
        api_key = load_api_key(motor)
    n = NIVEIS[cfg.nivel]
    if motor == "claude":
        return ClaudeProvider(cfg.claude, api_key, esforco=n.esforco)
    if motor == "openai":
        return OpenAICompatProvider(cfg.openai, api_key, esforco=n.esforco, rapido=n.modelo_rapido,
                                    limite_s=n.limite_s)
    raise ValueError(f"motor desconhecido: {motor}")


def outro_motor(motor: str) -> str:
    return next(m for m in MOTORES if m != motor)


class Engine:
    """Motor escolhido + fallback opcional para o outro motor (com aviso visível)."""

    def __init__(self, primary: LLMProvider, secondary: LLMProvider | None = None, fallback: bool = False):
        self.primary = primary
        self.secondary = secondary
        self.fallback = fallback and secondary is not None
        self.avisos: list[str] = []

    @property
    def motor(self) -> str:
        return self.primary.motor

    def supports_vision(self) -> bool:
        return self.primary.supports_vision() or (self.fallback and self.secondary.supports_vision())

    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = 8000, simples: bool = False) -> LLMResult:
        prim = self.primary
        if image is not None and not prim.supports_vision() and self.fallback and self.secondary.supports_vision():
            prim = self.secondary  # motor padrão não vê imagens -> usa o outro
        try:
            if not prim.configured():
                raise LLMError(f"{prim.nome}: {prim.falta() or 'não configurado'} (abra as Definições).")
            return prim.complete_json(system, user, schema, image, max_tokens, simples)
        except LLMError as e:
            sec = self.secondary if prim is self.primary else self.primary
            if not self.fallback or sec is None or not sec.configured():
                raise
            if image is not None and not sec.supports_vision():
                raise
            res = sec.complete_json(system, user, schema, image, max_tokens, simples)
            res.aviso = f"{prim.nome} falhou ({e}). Usado {sec.nome} como alternativa."
            self.avisos.append(res.aviso)
            return res
