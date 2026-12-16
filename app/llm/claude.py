"""Motor Claude (API da Anthropic, pago por uso) - SDK oficial `anthropic`.

O SDK só é carregado no primeiro pedido: são milhares de ficheiros e era quase todo o tempo de arranque da
aplicação, mesmo para quem usa outro motor.
"""
from __future__ import annotations

import base64
import time
from typing import TYPE_CHECKING

from ..infra.config import ClaudeConfig
from ..dominio.portas import (Image, LLMError, LLMResult, MetricaPedido, Metricas, MotorLLM, MotorSobrecarregado,
                              SEM_METRICAS)
from .base import parse_json_text

if TYPE_CHECKING:
    import anthropic

# Opus 5.5 / Sonnet 5.5 / Fable aceitam "fallbacks": se o modelo recusar por política,
# a API repete o pedido noutro modelo dentro da mesma chamada.
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1")
# como no motor compatível com OpenAI: no máximo 60 s por pedido (2 tentativas de 30 s), e uma sobrecarga repetida
# (o SDK tenta uma vez de novo sozinho) desiste e segue sem motor
LIMITE_TENTATIVA_S = 30.0
TENTATIVAS_A_MAIS = 1
SOBRECARGA = (500, 502, 503, 504, 529)


class ClaudeProvider(MotorLLM):
    motor = "claude"
    nome = "Claude"

    def __init__(self, cfg: ClaudeConfig, api_key: str | None, client: anthropic.Anthropic | None = None,
                 esforco: str = "low", metricas: Metricas = SEM_METRICAS):
        self.cfg = cfg
        self.esforco = esforco
        self.metricas = metricas
        self.modelo = cfg.modelo
        self.api_key = api_key
        self._client = client

    def configured(self) -> bool:
        return bool(self.api_key) or self._client is not None

    def falta(self) -> str | None:
        return None if self.configured() else "falta a chave da API"

    def supports_vision(self) -> bool:
        return bool(self.cfg.visao)

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            if not self.api_key:
                raise LLMError("Claude: falta a chave da API (abra as Definições).")
            import anthropic
            self._client = anthropic.Anthropic(api_key=self.api_key, timeout=LIMITE_TENTATIVA_S,
                                               max_retries=TENTATIVAS_A_MAIS)
        return self._client

    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = 8000, simples: bool = False) -> LLMResult:
        client = self.client  # antes de carregar o SDK: sem chave, falha logo
        m = MetricaPedido(self.modelo, 0.0)
        t0 = time.perf_counter()
        try:
            return self._pedir(client, m, system, user, schema, image, max_tokens, simples)
        except Exception as e:
            if m.erro is None:
                m.erro = "RespostaIlegivel" if m.http == 200 else type(e.__cause__ or e).__name__
                m.http = m.http or getattr(e.__cause__ or e, "status_code", None)
            raise
        finally:
            m.tempo_s = time.perf_counter() - t0
            self.metricas.pedido_motor(m)

    def _pedir(self, client: anthropic.Anthropic, m: MetricaPedido, system: str, user: str, schema: dict,
               image: Image | None, max_tokens: int, simples: bool) -> LLMResult:
        """m: vai sendo preenchida com o que se souber da resposta."""
        import anthropic
        content: list[dict] = []
        if image is not None:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": image.media_type,
                "data": base64.standard_b64encode(image.data).decode("utf-8")}})
        content.append({"type": "text", "text": user})

        esforco = "low" if simples else self.esforco
        params = dict(
            model=self.modelo,
            max_tokens=2 * max_tokens if esforco == "high" else max_tokens,  # o raciocínio também conta
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": esforco,
                           "format": {"type": "json_schema", "schema": strict_schema(schema)}},
        )
        t0 = time.perf_counter()
        try:
            if self.modelo in _FALLBACK_MODELS:
                resp = client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params)
            else:
                resp = client.messages.create(**params)
        except anthropic.AuthenticationError as e:
            raise LLMError("Claude: chave da API inválida ou revogada.") from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError("Claude: a chave não tem permissão para este modelo.") from e
        except anthropic.NotFoundError as e:
            raise LLMError(f"Claude: modelo '{self.modelo}' não encontrado.") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Claude: limite de pedidos atingido, tente mais tarde.") from e
        except anthropic.BadRequestError as e:
            if "credit balance" in str(e.message).lower():
                raise LLMError("Claude: a conta da API não tem créditos (Claude Console, Billing).") from e
            raise LLMError(f"Claude: pedido inválido: {e.message}") from e
        except anthropic.APIStatusError as e:
            if e.status_code in SOBRECARGA:
                raise MotorSobrecarregado(f"Claude: o serviço está sobrecarregado (erro {e.status_code}).") from e
            raise LLMError(f"Claude: erro do servidor ({e.status_code}).") from e
        except anthropic.APITimeoutError as e:
            raise MotorSobrecarregado(f"Claude: não respondeu a tempo (no máximo "
                                      f"{LIMITE_TENTATIVA_S * (1 + TENTATIVAS_A_MAIS):g} s).") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Claude: sem ligação à API (verifique a internet).") from e
        dt = time.perf_counter() - t0

        u = resp.usage
        tin = (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) + \
              (getattr(u, "cache_creation_input_tokens", 0) or 0)
        tout = u.output_tokens or 0
        modelo = getattr(resp, "model", self.modelo) or self.modelo
        m.modelo, m.http, m.tokens_in, m.tokens_out = modelo, 200, tin, tout
        if resp.stop_reason in ("refusal", "max_tokens"):
            m.erro = resp.stop_reason
        if resp.stop_reason == "refusal":
            raise LLMError("Claude recusou o pedido.")
        if resp.stop_reason == "max_tokens":
            raise LLMError("Claude: resposta cortada (max_tokens).")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        data = parse_json_text(text)
        return LLMResult(data=data, motor=self.motor, modelo=modelo,
                         tempo_s=round(dt, 2), tokens_in=tin, tokens_out=tout,
                         custo_usd=self.cost(tin, tout, self.cfg.preco_input_mtok, self.cfg.preco_output_mtok))


def strict_schema(schema: dict) -> dict:
    """Saída estruturada exige additionalProperties=false em todos os objetos."""
    if isinstance(schema, dict):
        out = {k: strict_schema(v) for k, v in schema.items()}
        if out.get("type") == "object":
            out["additionalProperties"] = False
            if "properties" in out:
                out["required"] = list(out["properties"].keys())
        return out
    if isinstance(schema, list):
        return [strict_schema(x) for x in schema]
    return schema
