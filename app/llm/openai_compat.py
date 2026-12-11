"""Motor compatível com OpenAI (/chat/completions): OpenRouter, Together, Groq, Ollama remoto, etc.

Implementado com HTTP simples (httpx) para funcionar com qualquer fornecedor que siga o formato.
"""
from __future__ import annotations

import base64
import time

import httpx

from ..config import OpenAIConfig
from ..domains import domain_allowed, host_of
from .base import Image, LLMError, LLMProvider, LLMResult, parse_json_text

# Serviços em cloud que exigem chave. Um Ollama remoto (URL próprio) pode funcionar sem chave.
KEY_HOSTS = ["openrouter.ai", "together.xyz", "together.ai", "groq.com", "openai.com", "mistral.ai",
             "deepseek.com", "fireworks.ai", "deepinfra.com", "x.ai", "cerebras.ai", "perplexity.ai",
             "googleapis.com"]


class OpenAICompatProvider(LLMProvider):
    motor = "openai"

    def __init__(self, cfg: OpenAIConfig, api_key: str | None, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self.nome = cfg.nome or "Compatível OpenAI"
        self.modelo = cfg.modelo
        self.api_key = api_key
        self._transport = transport

    def needs_key(self) -> bool:
        return domain_allowed(host_of(self.cfg.base_url or ""), KEY_HOSTS)

    def falta(self) -> str | None:
        if not self.cfg.base_url:
            return "falta o endpoint"
        if not self.cfg.modelo:
            return "falta o modelo"
        if not self.api_key and self.needs_key():
            return "falta a chave da API"
        return None

    def configured(self) -> bool:
        return self.falta() is None

    def supports_vision(self) -> bool:
        return bool(self.cfg.visao or self.cfg.modelo_visao)

    def _post(self, payload: dict, timeout: float = 180.0) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as c:
                r = c.post(url, json=payload, headers=headers)
        except httpx.HTTPError as e:
            raise LLMError(f"{self.nome}: sem ligação ao endpoint ({type(e).__name__}).") from e
        if r.status_code == 401:
            raise LLMError(f"{self.nome}: chave da API inválida ou revogada." if self.api_key else
                           f"{self.nome}: falta a chave da API (abra as Definições).")
        if r.status_code == 402:
            raise LLMError(f"{self.nome}: a conta não tem créditos.")
        if r.status_code == 429:
            raise LLMError(f"{self.nome}: limite de pedidos atingido.")
        if r.status_code >= 400:
            raise _HTTPStatus(r.status_code, r.text[:300])
        try:
            return r.json()
        except ValueError as e:
            raise LLMError(f"{self.nome}: resposta inválida do servidor.") from e

    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = 8000) -> LLMResult:
        model = self.modelo
        if image is not None:
            if not self.supports_vision():
                raise LLMError(f"{self.nome}: o modelo configurado não suporta imagens.")
            model = self.cfg.modelo_visao or self.modelo
            b64 = base64.b64encode(image.data).decode()
            user_content: object = [
                {"type": "text", "text": user},
                {"type": "image_url", "image_url": {"url": f"data:{image.media_type};base64,{b64}"}},
            ]
        else:
            user_content = user
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user_content}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        formats = []
        if self.cfg.json_schema:
            formats.append({"type": "json_schema", "json_schema": {"name": "resposta", "schema": schema}})
        formats += [{"type": "json_object"}, None]

        t0 = time.perf_counter()
        resp = None
        last_err = None
        for fmt in formats:  # se o endpoint não aceitar json_schema, tenta json_object e depois texto
            p = dict(payload)
            if fmt:
                p["response_format"] = fmt
            try:
                resp = self._post(p)
                break
            except _HTTPStatus as e:
                last_err = e
                if e.status != 400:
                    break
        if resp is None:
            raise LLMError(f"{self.nome}: erro {last_err.status}: {last_err.body}" if last_err else
                           f"{self.nome}: sem resposta")
        dt = time.perf_counter() - t0

        try:
            choice = resp["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"{self.nome}: resposta sem conteúdo.") from e
        if isinstance(text, list):  # alguns fornecedores devolvem partes
            text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
        data = parse_json_text(text)
        usage = resp.get("usage") or {}
        tin, tout = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        custo = usage.get("cost")  # OpenRouter devolve o custo real
        if not isinstance(custo, (int, float)):
            custo = self.cost(tin, tout, self.cfg.preco_input_mtok, self.cfg.preco_output_mtok)
        return LLMResult(data=data, motor=self.motor, modelo=resp.get("model") or model, tempo_s=round(dt, 2),
                         tokens_in=tin, tokens_out=tout, custo_usd=custo)


class _HTTPStatus(LLMError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}")
        self.status, self.body = status, body
