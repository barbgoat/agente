"""Sites e motores falsos para testes sem rede."""
from __future__ import annotations

import json

import httpx

from app.dominio.modelos import Site
from app.infra.config import Config
from app.dominio.portas import LLMError, LLMResult, MotorLLM

MENU = "".join(f'<li><a href="/produtos/w0{i}/0{j}">Categoria {i}.{j} cabos e tubos</a></li>'
               for i in range(1, 9) for j in range(1, 9))
BANNERS = """<div class="banners">
<div class="bn"><a href="/campanha-luz"><img src="/b1.jpg" alt="promo"></a><p>Descubra a nova série de aparelhagem</p></div>
<div class="bn"><a href="/buchas-rapidas"><img src="/b2.jpg" alt="promo"></a><p>Descubra a nova geração de buchas</p></div>
</div>"""


def listing(items: list[tuple[str, str]], query: str = "tubo") -> str:
    lis = "".join(f'<li class="col"><div class="item"><a href="{u}"><img src="/i.jpg" alt=""></a>'
                  f'<div class="content"><img alt="Festo" src="/logo.jpg"><a href="{u}"><h2>{t}</h2></a>'
                  f'<div class="ref">Código loja: <span>{abs(hash(u)) % 100000}</span></div></div></div></li>'
                  for u, t in items)
    return (f"<html><body><header><ul class='menu'>{MENU}</ul></header><nav><a href='/carrinho'>Carrinho</a></nav>"
            f"<main><h1>Pesquisa por '{query}'</h1>{BANNERS}<ul class='row productsList'>{lis}</ul>"
            f"<a href='https://evil.com/p/tubo'>Tubo noutro site</a><a href='/contacto'>Contacto</a></main></body></html>")


SEARCH_HTML = listing([("/p/tubo-pneumatico-pu-12mm-azul", "Tubo pneumático PU 12 mm azul"),
                       ("/p/tubo-pneumatico-pu-8mm", "Tubo pneumático PU 8 mm")])
EMPTY_HTML = ("<html><body><header><ul class='menu'>" + MENU + "</ul></header><main><h1>Pesquisa por 'XYZ-999'</h1>"
              + BANNERS + "<p>Não foram encontrados resultados.</p></main></body></html>")

PRODUCT_HTML = """<html><head><title>Tubo PU 12 mm - Fornecedor1</title>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"Tubo pneumático PU 12x8 azul",
"sku":"F1-778","mpn":"PUN-12X2-BL","brand":{"@type":"Brand","name":"Festo"},
"offers":{"@type":"Offer","price":"3.20","priceCurrency":"EUR"}}</script></head>
<body><main><h1>Tubo pneumático PU 12x8 azul</h1><p>Ref. fabricante PUN-12X2-BL. Preço 3,20 € s/IVA por metro.</p>
<a href="/docs/pun.pdf">Ficha técnica</a></main></body></html>"""


def fake_site_transport(log: list | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if log is not None:
            log.append(url)
        host = request.url.host
        path = request.url.path
        if host not in ("www.fornecedor1.pt", "fornecedor1.pt"):
            return httpx.Response(500, text="não devia ter sido chamado")
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /privado\n")
        if path == "/pesquisa":
            q = request.url.params.get("q", "")
            html = EMPTY_HTML if "999" in q or "inexistente" in q else SEARCH_HTML
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if path == "/p/tubo-pneumatico-pu-12mm-azul":
            return httpx.Response(200, text=PRODUCT_HTML, headers={"content-type": "text/html"})
        if path == "/p/tubo-pneumatico-pu-8mm":
            return httpx.Response(200, text="<html><main>Tubo 8mm ref PUN-8X1,25</main></html>",
                                  headers={"content-type": "text/html"})
        if path == "/redir":
            return httpx.Response(302, headers={"location": "https://evil.com/x"})
        return httpx.Response(404, text="nada")
    return httpx.MockTransport(handler)


def make_cfg() -> Config:
    cfg = Config()
    cfg.sites = [Site("fornecedor1.pt", "https://www.fornecedor1.pt/pesquisa?q={q}")]
    cfg.web.paginas_por_site = 2
    return cfg


class FakeProvider(MotorLLM):
    """Devolve respostas pré-definidas conforme o tipo de pedido."""

    def __init__(self, motor="claude", nome="Falso", extraction=None, fail=False, vision=True, cost=0.01):
        self.motor, self.nome, self.modelo = motor, nome, f"{motor}-teste"
        self.extraction = extraction
        self.fail = fail
        self.vision = vision
        self._cost = cost
        self.calls: list[str] = []

    def supports_vision(self):
        return self.vision

    def configured(self):
        return True

    def complete_json(self, system, user, schema, image=None, max_tokens=8000, simples=False):
        if self.fail:
            raise LLMError(f"{self.nome}: falha simulada")
        props = schema.get("properties", {})
        if "consultas" in props:
            self.calls.append("consultas")
            data = {"consultas": ["tubo pneumatico 12mm", "tubo PU 1/2"]}
        elif "descricao_pesquisa" in props:
            self.calls.append("foto")
            data = {"tipo": "tubo pneumático", "marca": "Festo", "codigos": ["PUN-12X2-BL"],
                    "caracteristicas": "12 mm", "descricao_pesquisa": "tubo pneumático Festo 12 mm"}
        else:
            self.calls.append("extracao")
            data = self.extraction if self.extraction is not None else {"resultados": [
                {"referencia": "PUN-12X2-BL", "marca": "Festo", "descricao": "Tubo PU 12x8 azul",
                 "preco": "3,20 €/m s/IVA", "datasheet": "https://www.fornecedor1.pt/docs/pun.pdf",
                 "fonte": 2, "confianca": "exato", "duvida": None}], "resumo": "ok"}
        return LLMResult(data=json.loads(json.dumps(data)), motor=self.motor, modelo=self.modelo,
                         tempo_s=0.5, tokens_in=100, tokens_out=50, custo_usd=self._cost)
