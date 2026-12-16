"""Motor compatível com OpenAI (/chat/completions): Google Gemini, OpenRouter, Together, Groq, Ollama remoto, etc.

Implementado com HTTP simples (httpx) para funcionar com qualquer fornecedor que siga o formato.
"""
from __future__ import annotations

import base64
import json
import logging
import time

import httpx

from ..infra.config import OpenAIConfig
from ..dominio.dominios_web import domain_allowed, host_of
from ..dominio.portas import (Image, LLMError, LLMResult, MetricaPedido, Metricas, MotorLLM, MotorSobrecarregado,
                              SEM_METRICAS)
from .base import parse_json_text

log = logging.getLogger("articlab.llm")

# Serviços em cloud que exigem chave. Um Ollama remoto (URL próprio) pode funcionar sem chave.
KEY_HOSTS = ["openrouter.ai", "together.xyz", "together.ai", "groq.com", "openai.com", "mistral.ai",
             "deepseek.com", "fireworks.ai", "deepinfra.com", "x.ai", "cerebras.ai", "perplexity.ai",
             "googleapis.com"]
# serviço sobrecarregado ou falha passageira: tenta de novo sozinho, com estas pausas (segundos)
SOBRECARGA = (500, 502, 503, 504, 529)
ESPERAS_S = (2.0, 6.0)
ESPERAS_COM_RESERVA_S = ()       # com modelo de reserva, um erro de sobrecarga passa logo para ela
SOBRECARGAS_SEGUIDAS = 2         # dois erros de sobrecarga seguidos (em qualquer modelo): desiste e segue sem motor
LIMITE_POR_MODELO_S = 45.0       # espera máxima por um modelo, com as repetições
LIMITE_TOTAL_S = 60.0            # espera máxima pelo pedido inteiro: todos os modelos e todas as tentativas
LIMITE_COM_RESERVA_S = 30.0      # havendo outro modelo a seguir: ao fim deste tempo (com repetições) passa para ele
CHEIO_DURANTE_S = 120.0          # depois de uma sobrecarga ou demora, salta esse modelo durante este tempo
LIMITE_DIARIO_DURANTE_S = 3600.0  # idem, quando se gastaram os pedidos do dia (Gemini gratuito: 20 no 3.8-flash)
# (endereço, modelo) -> (até quando se evita, quantos segundos se esperou por ele). Quem aceita esperar mais do que
# isso volta a tentar; uma sobrecarga declarada pelo serviço conta como espera infinita
_CHEIO: dict[tuple[str, str], tuple[float, float]] = {}
# só o Gemini: os outros serviços variam no que aceitam (alguns recusam o pedido inteiro)
RACIOCINIO_HOSTS = ["googleapis.com"]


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


class OpenAICompatProvider(MotorLLM):
    motor = "openai"

    def __init__(self, cfg: OpenAIConfig, api_key: str | None, transport: httpx.BaseTransport | None = None,
                 esforco: str = "medium", rapido: bool = False, limite_s: float | None = None,
                 metricas: Metricas = SEM_METRICAS):
        """rapido: usar o modelo de reserva em primeiro lugar. limite_s: ver LIMITE_COM_RESERVA_S."""
        self.cfg = cfg
        self.metricas = metricas
        self.esforco, self.rapido, self.limite_s = esforco, rapido, limite_s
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

    def _registar(self, modelo: str, t0: float, r: httpx.Response | None, erro: str | None = None) -> None:
        """Uma linha por tentativa: cada uma conta para os limites do serviço."""
        m = MetricaPedido(modelo, time.perf_counter() - t0, erro=erro)
        if r is not None:
            m.http = r.status_code
            if r.status_code >= 400:
                m.erro = ("Sobrecarga" if r.status_code in SOBRECARGA else
                          "Limite" if r.status_code == 429 else "PedidoRecusado")
            else:
                try:
                    uso = r.json().get("usage") or {}
                    m.tokens_in, m.tokens_out = uso.get("prompt_tokens"), uso.get("completion_tokens")
                except (ValueError, AttributeError):
                    m.erro = "RespostaIlegivel"
        self.metricas.pedido_motor(m)

    def _post(self, payload: dict, esperas: tuple | None = None, fim: float | None = None,
              seguidas: list[int] | None = None) -> dict:
        """fim: hora (time.monotonic) a partir da qual já não se espera, e o modelo conta como sobrecarregado.
        seguidas: [quantos erros de sobrecarga seguidos houve neste pedido], partilhado por todos os modelos."""
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        esperas = ESPERAS_S if esperas is None else esperas
        seguidas = [0] if seguidas is None else seguidas
        if fim is None:
            fim = time.monotonic() + LIMITE_POR_MODELO_S
        for tentativa in range(len(esperas) + 1):
            timeout = max(0.1, fim - time.monotonic())
            t0 = time.perf_counter()
            try:
                with httpx.Client(timeout=timeout, transport=self._transport) as c:
                    r = c.post(url, json=payload, headers=headers)
            except httpx.HTTPError as e:
                self._registar(payload.get("model", ""), t0, None, type(e).__name__)
                if isinstance(e, httpx.ReadTimeout):  # há ligação, mas o modelo não responde a tempo
                    raise _Demora(504, payload.get("model", "")) from e
                raise LLMError(f"{self.nome}: sem ligação ao endpoint ({type(e).__name__}).") from e
            self._registar(payload.get("model", ""), t0, r)
            if r.status_code in SOBRECARGA:
                seguidas[0] += 1
                if seguidas[0] >= SOBRECARGAS_SEGUIDAS:
                    raise _Desiste(r.status_code, payload.get("model", ""))
            else:
                seguidas[0] = 0
            if r.status_code not in SOBRECARGA or tentativa == len(esperas):
                break
            if fim is not None and time.monotonic() + esperas[tentativa] >= fim:
                break  # já não há tempo para outra tentativa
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
            raise _Limite(payload.get("model", ""), diario="perday" in r.text.lower().replace(" ", ""))
        if status >= 400:
            raise _HTTPStatus(status, r.text[:300])
        try:
            return r.json()
        except ValueError as e:
            raise LLMError(f"{self.nome}: resposta inválida do servidor.") from e

    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = 8000, simples: bool = False) -> LLMResult:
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
        # modelos a tentar, por ordem, com o raciocínio de cada um. A reserva trabalha sempre com o mínimo: existe para
        # ser rápida (medido no gemini-3.5-flash-lite: 2 s no mínimo, mais de 30 s no máximo)
        ordem = [(model, self.esforco)]
        reserva = (self.cfg.modelo_reserva or "").strip()
        if reserva and reserva != model:
            ordem.append((reserva, "low"))
            if image is None and (simples or self.rapido):
                ordem = [(reserva, "low"), (model, "low")]
        elif simples:
            ordem = [(model, "low")]
        limite = min(LIMITE_COM_RESERVA_S if self.limite_s is None else self.limite_s, LIMITE_POR_MODELO_S)
        t0 = time.perf_counter()
        fim_total = time.monotonic() + LIMITE_TOTAL_S
        seguidas = [0]       # erros de sobrecarga seguidos, em todos os modelos deste pedido
        tentados: list[str] = []
        for i, (m, esforco) in enumerate(ordem):
            ultimo = i == len(ordem) - 1
            chave = (self.cfg.base_url, m)
            ate, esperou = _CHEIO.get(chave, (0.0, 0.0))
            if not ultimo and ate > time.monotonic() and limite <= esperou:
                continue  # falhou há pouco: vai direto ao seguinte
            agora = time.monotonic()
            if fim_total - agora < 0.5:
                raise MotorSobrecarregado(self._msg_demora(tentados or [m]))
            tentados.append(m)
            fim = min(agora + (LIMITE_POR_MODELO_S if ultimo else limite), fim_total)
            try:
                resp = self._pedir(m, system, user_content, schema, max_tokens,
                                   ESPERAS_S if ultimo else ESPERAS_COM_RESERVA_S, fim=fim, esforco=esforco,
                                   seguidas=seguidas)
                _CHEIO.pop(chave, None)
                break
            except _Sobrecarga as e:  # cheio, lento ou sem pedidos (cada modelo tem o seu limite): tenta o seguinte
                diario = isinstance(e, _Limite) and e.diario
                _CHEIO[chave] = (time.monotonic() + (LIMITE_DIARIO_DURANTE_S if diario else CHEIO_DURANTE_S),
                                 (fim - agora) if isinstance(e, _Demora) else float("inf"))
                if isinstance(e, _Desiste):  # dois erros seguidos: não se tenta mais nenhum modelo
                    raise MotorSobrecarregado(self._msg_sobrecarga(e.status, tentados)) from e
                if ultimo and isinstance(e, _Demora):
                    raise MotorSobrecarregado(self._msg_demora(tentados)) from e
                if ultimo and diario:
                    raise LLMError(f"{self.nome}: gastou os pedidos de hoje do modelo {m} (limite do plano gratuito). "
                                   "Tente amanhã ou escolha outro modelo nas Definições.") from e
                if ultimo and isinstance(e, _Limite):
                    raise LLMError(f"{self.nome}: limite de pedidos atingido (nos planos gratuitos, espere um minuto "
                                   "e tente de novo).") from e
                if ultimo:
                    raise MotorSobrecarregado(self._msg_sobrecarga(e.status, tentados)) from e
        try:
            return self._resultado(resp, m, time.perf_counter() - t0)
        except LLMError:
            log.warning("motor modelo=%s: a resposta chegou mas não traz o JSON pedido", m)
            raise

    def _msg_demora(self, modelos: list[str]) -> str:
        quais = " e ".join(modelos)
        return (f"{self.nome}: {'os modelos' if len(modelos) > 1 else 'o modelo'} {quais} não "
                f"{'responderam' if len(modelos) > 1 else 'respondeu'} a tempo (no máximo {LIMITE_POR_MODELO_S:g} s "
                f"por modelo e {LIMITE_TOTAL_S:g} s por pedido).")

    def _msg_sobrecarga(self, status: int, modelos: list[str]) -> str:
        quais = " e ".join(modelos)
        dica = (" ou indique nas Definições um Modelo de reserva (ex: gemini-3.5-flash-lite)"
                if "googleapis.com" in self.cfg.base_url and len(modelos) == 1 else "")
        return (f"{self.nome}: {'os modelos' if len(modelos) > 1 else 'o modelo'} {quais} "
                f"{'estão sobrecarregados' if len(modelos) > 1 else 'está sobrecarregado'} neste momento "
                f"(erro {status}). A chave está certa; tente daqui a 1 ou 2 minutos{dica}.")

    def _pedir(self, model: str, system: str, user_content, schema: dict, max_tokens: int,
               esperas: tuple | None = None, fim: float | None = None, esforco: str = "",
               seguidas: list[int] | None = None) -> dict:
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user_content}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        if esforco and domain_allowed(host_of(self.cfg.base_url), RACIOCINIO_HOSTS):
            payload["reasoning_effort"] = esforco
            if esforco == "high":
                payload["max_tokens"] = 2 * max_tokens  # o raciocínio também conta para este limite
        formats = []
        if self.cfg.json_schema:
            formats.append({"type": "json_schema", "json_schema": {"name": "resposta", "schema": schema}})
        formats += [{"type": "json_object"}, None]

        resp = None
        last_err = None
        while formats:  # se o endpoint não aceitar json_schema, tenta json_object e depois texto
            fmt = formats.pop(0)
            p = dict(payload)
            if fmt:
                p["response_format"] = fmt
            try:
                resp = self._post(p, esperas, fim, seguidas)
                break
            except _HTTPStatus as e:
                last_err = e
                if e.status != 400:
                    break
                if "reasoning_effort" in payload and any(x in e.body.lower() for x in ("reasoning", "thinking")):
                    del payload["reasoning_effort"]  # modelo sem níveis de raciocínio: repete sem o pedir
                    formats.insert(0, fmt)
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


class _Demora(_Sobrecarga):
    """Não respondeu dentro do tempo combinado."""


class _Desiste(_Sobrecarga):
    """Erros de sobrecarga seguidos (SOBRECARGAS_SEGUIDAS): não vale a pena tentar mais nenhum modelo."""


class _Limite(_Sobrecarga):
    """Limite de pedidos do plano, por minuto ou por dia."""
    def __init__(self, modelo: str, diario: bool):
        super().__init__(429, modelo)
        self.diario = diario


class _HTTPStatus(LLMError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}")
        self.status, self.body = status, body
