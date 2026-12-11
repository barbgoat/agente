"""Motor compatível com OpenAI (/chat/completions): Google Gemini, OpenRouter, Together, Groq, Ollama remoto, etc.

Implementado com HTTP simples (httpx) para funcionar com qualquer fornecedor que siga o formato.
"""
from __future__ import annotations

import base64
import json
import time

import httpx

from ..config import OpenAIConfig
from ..domains import domain_allowed, host_of
from .base import Image, LLMError, LLMProvider, LLMResult, parse_json_text

# Serviços em cloud que exigem chave. Um Ollama remoto (URL próprio) pode funcionar sem chave.
KEY_HOSTS = ["openrouter.ai", "together.xyz", "together.ai", "groq.com", "openai.com", "mistral.ai",
             "deepseek.com", "fireworks.ai", "deepinfra.com", "x.ai", "cerebras.ai", "perplexity.ai",
             "googleapis.com"]
# serviço sobrecarregado ou falha passageira: tenta de novo sozinho, com estas pausas (segundos)
SOBRECARGA = (500, 502, 503, 504, 529)
ESPERAS_S = (2.0, 6.0)
ESPERAS_COM_RESERVA_S = (2.0,)   # com modelo de reserva, não vale a pena esperar muito pelo principal
CHEIO_DURANTE_S = 120.0          # depois de uma sobrecarga, usa logo a reserva durante este tempo
_CHEIO: dict[tuple[str, str], float] = {}  # (endereço, modelo) -> até quando se considera cheio


def _mensagem(corpo: str) -> str:
    """Texto do erro dentro da resposta JSON ({"error": {"message": ...}}, às vezes numa lista)."""
    try:
        d = json.loads(corpo)
    except ValueError:
        return corpo.strip()[:200]
    if isinstance(d, list) and d:
        d = d[0]
    err = d.get("error") if isinstance(d, dict) else None
    if isinstance(err, dict) and err.get("message"):
        return str(err["message"])[:200]
    if isinstance(err, str):
        return err[:200]
    return corpo.strip()[:200]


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

    def _post(self, payload: dict, timeout: float = 180.0, esperas: tuple = ()) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        esperas = esperas or ESPERAS_S
        for tentativa in range(len(esperas) + 1):
            try:
                with httpx.Client(timeout=timeout, transport=self._transport) as c:
                    r = c.post(url, json=payload, headers=headers)
            except httpx.HTTPError as e:
                raise LLMError(f"{self.nome}: sem ligação ao endpoint ({type(e).__name__}).") from e
            if r.status_code not in SOBRECARGA or tentativa == len(esperas):
                break
            time.sleep(esperas[tentativa])  # sobrecarga costuma passar em segundos
        status = r.status_code
        if status in SOBRECARGA:
            raise _Sobrecarga(status, payload.get("model", ""))
        if status in (400, 403) and any(x in r.text for x in ("API_KEY_INVALID", "API key not valid",
                                                                       "API key expired")):
            status = 401  # Gemini responde 400 a uma chave errada
        if status == 401:
            raise LLMError(f"{self.nome}: chave da API inválida ou revogada." if self.api_key else
                           f"{self.nome}: falta a chave da API (abra as Definições).")
        if status == 402:
            raise LLMError(f"{self.nome}: a conta não tem créditos.")
        if status == 429:
            raise LLMError(f"{self.nome}: limite de pedidos atingido (nos planos gratuitos, espere um minuto "
                           "e tente de novo).")
        if status >= 400:
            raise _HTTPStatus(status, r.text[:300])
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
        reserva = (self.cfg.modelo_reserva or "").strip()
        if reserva == model:
            reserva = ""
        chave = (self.cfg.base_url, model)
        t0 = time.perf_counter()
        try:
            if reserva and _CHEIO.get(chave, 0) > time.monotonic():
                raise _Sobrecarga(503, model)  # esteve cheio há pouco: vai direto à reserva
            resp = self._pedir(model, system, user_content, schema, max_tokens,
                               ESPERAS_COM_RESERVA_S if reserva else ESPERAS_S)
            _CHEIO.pop(chave, None)
        except _Sobrecarga as e:
            _CHEIO[chave] = time.monotonic() + CHEIO_DURANTE_S
            if not reserva:
                raise LLMError(self._msg_sobrecarga(e.status, [model])) from e
            try:  # o principal está cheio: usa o modelo de reserva
                resp = self._pedir(reserva, system, user_content, schema, max_tokens, ESPERAS_S)
            except _Sobrecarga as e2:
                raise LLMError(self._msg_sobrecarga(e2.status, [model, reserva])) from e2
            model = reserva
        return self._resultado(resp, model, time.perf_counter() - t0)

    def _msg_sobrecarga(self, status: int, modelos: list[str]) -> str:
        quais = " e ".join(modelos)
        dica = (" ou indique nas Definições um Modelo de reserva (ex: gemini-3.5-flash-lite)"
                if "googleapis.com" in self.cfg.base_url and len(modelos) == 1 else "")
        return (f"{self.nome}: {'os modelos' if len(modelos) > 1 else 'o modelo'} {quais} "
                f"{'estão sobrecarregados' if len(modelos) > 1 else 'está sobrecarregado'} neste momento "
                f"(erro {status}). A chave está certa; tente daqui a 1 ou 2 minutos{dica}.")

    def _pedir(self, model: str, system: str, user_content, schema: dict, max_tokens: int,
               esperas: tuple = ()) -> dict:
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

        resp = None
        last_err = None
        for fmt in formats:  # se o endpoint não aceitar json_schema, tenta json_object e depois texto
            p = dict(payload)
            if fmt:
                p["response_format"] = fmt
            try:
                resp = self._post(p, esperas=esperas)
                break
            except _HTTPStatus as e:
                last_err = e
                if e.status != 400:
                    break
        if resp is None:
            raise LLMError(f"{self.nome}: erro {last_err.status}: {_mensagem(last_err.body)}" if last_err else
                           f"{self.nome}: sem resposta")
        return resp

    def _resultado(self, resp: dict, model: str, dt: float) -> LLMResult:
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


class _Sobrecarga(LLMError):
    def __init__(self, status: int, modelo: str):
        super().__init__(f"sobrecarga {status}")
        self.status, self.modelo = status, modelo


class _HTTPStatus(LLMError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}")
        self.status, self.body = status, body
