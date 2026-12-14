"""Fase 1: chat + pesquisa nos allowed_domains + output, com os dois motores e seleção do padrão."""
import json

import anthropic
import httpx
import httpx2
import pytest

from app.llm import prompts
from app.infra.config import ClaudeConfig, Config, OpenAIConfig
from app.dominio.dominios_web import domain_allowed, normalize_domain, url_allowed
from app.dominio.modelos import NAO_ENCONTRADO
from app.dominio.portas import LLMError
from app.llm.motor import Engine, make_provider
from app.llm.base import parse_json_text
from app.llm.claude import ClaudeProvider, strict_schema
from app.llm.openai_compat import OpenAICompatProvider
from app.dominio.regras import code_in_text, EXTRACTION_SCHEMA, postprocess
from app.servicos.pesquisa import Searcher
from app.dominio.texto import norm_ref, relevance
from app.extracao.html import find_search_link, item_matches, parse_html
from app.fontes.leitor import WebSearcher
from app.infra.http import BlockedURL

from .conftest import ALLOWED
from .fakes import EMPTY_HTML, PRODUCT_HTML, SEARCH_HTML, FakeProvider, fake_site_transport, listing, make_cfg
from main import ligacoes


# ------------------------------------------------------------------ configuração / domínios
def test_config_roundtrip(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"sites": ["https://WWW.A.pt/", {"domain": "b.com", "search_url": "https://b.com/s?q={q}"}],
                             "motor_padrao": "openai", "openai": {"base_url": "http://x:11434/v1", "modelo": "m"}}),
                 encoding="utf-8")
    cfg = Config.load(p)
    assert cfg.allowed_domains == ["a.pt", "b.com"]
    assert cfg.motor_padrao == "openai" and cfg.openai.modelo == "m"
    cfg.save(p)
    assert Config.load(p).sites[1].search_url == "https://b.com/s?q={q}"


def test_real_config_file_loads():
    cfg = Config.load()
    assert cfg.motor_padrao in ("claude", "openai") and cfg.allowed_domains


def test_domains():
    assert normalize_domain("https://www.Fornecedor1.pt/loja") == "fornecedor1.pt"
    assert domain_allowed("loja.fornecedor1.pt", ALLOWED)
    assert not domain_allowed("fornecedor1.pt.evil.com", ALLOWED)
    assert not domain_allowed("xfornecedor1.pt", ALLOWED)
    assert not url_allowed("file:///c:/x", ALLOWED)


def test_a_ficha_tecnica_pede_se_para_qualquer_material(store, project):
    """O prompt limitava-a a componentes eletrónicos; o motor recebe os PDFs da página com o nome de cada um."""
    (linha,) = [x for x in prompts.system().splitlines() if x.startswith("- Datasheet")]
    assert "qualquer material" in linha and "eletrónic" not in linha
    pedidos = []

    class Motor(FakeProvider):
        def complete_json(self, system, user, *a, **k):
            pedidos.append((system, user))
            return super().complete_json(system, user, *a, **k)
    _searcher(store, project).search_item(Engine(Motor()), "tubo pneumático 12 mm")
    system, user = pedidos[-1]
    assert linha in system and "PDFs: Ficha técnica: https://www.fornecedor1.pt/docs/pun.pdf" in user


def test_prompts_are_files():
    assert "NUNCA inventes" in prompts.system()
    assert "tubo X" in prompts.render("consultas", pedido="tubo X")
    assert "[1] a" in prompts.render("extracao", pedido="p", quantidade=1, data="d", fontes="[1] a")


# ------------------------------------------------------------------ web (pesquisa feita pela app)
def test_parse_product_page():
    page = parse_html("https://www.fornecedor1.pt/p/x", PRODUCT_HTML, ALLOWED)
    assert page.produto["mpn"] == "PUN-12X2-BL" and page.produto["marca"] == "Festo"
    assert page.produto["preco"] == "3.20"
    assert page.pdfs == ["https://www.fornecedor1.pt/docs/pun.pdf"]
    assert "PUN-12X2-BL" in page.as_source()


def test_detects_result_list_not_menu_or_banners():
    page = parse_html("https://www.fornecedor1.pt/pesquisa?q=tubo", SEARCH_HTML, ALLOWED, query="tubo pneumatico 12mm")
    urls = [i["url"] for i in page.items]
    assert urls == ["https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul",
                    "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-8mm"]
    assert page.items[0]["texto"].startswith("Festo")  # marca vinda do alt do logótipo
    assert page.item_sig is None  # só 2 itens: usa, mas ainda não aprende a estrutura


def test_learns_structure_and_finds_single_result():
    many = listing([(f"/p/disj-{i}", f"Disjuntor 1P {i}A curva C") for i in (6, 10, 16, 20)], "disjuntor")
    p1 = parse_html("https://www.fornecedor1.pt/pesquisa?q=disjuntor", many, ALLOWED, query="disjuntor")
    assert len(p1.items) == 4 and p1.item_sig
    one = listing([("/p/disj-16", "Disjuntor 1P 16A curva C")], "5SY4116-7")
    p2 = parse_html("https://www.fornecedor1.pt/pesquisa?q=x", one, ALLOWED, known_sig=p1.item_sig, query="disjuntor 16A")
    assert [i["url"] for i in p2.items] == ["https://www.fornecedor1.pt/p/disj-16"]


def test_no_results_page_has_no_items_and_no_echo():
    page = parse_html("https://www.fornecedor1.pt/pesquisa?q=XYZ-999", EMPTY_HTML, ALLOWED, query="XYZ-999")
    assert page.items == []
    page.is_search, page.query = True, "XYZ-999"
    src = page.as_source()
    assert "XYZ-999" not in src.split("\n", 1)[1].replace(page.url, "")  # o eco da pesquisa não confirma o código


def test_code_matching_rules():
    t = "Siemens 5SY4206-7 DISJ Ref. fabricante 5SY42067; tubo PUN 12X2-BL PUN-8X1,25"
    assert code_in_text(norm_ref("5SY4206-7"), t) and code_in_text(norm_ref("PUN-8X1,25"), t)
    assert not code_in_text(norm_ref("5SY4206"), t)    # código cortado não conta
    assert not code_in_text(norm_ref("12X2"), t)
    assert item_matches("Siemens 5SY4116-8 DISJ 10KA", "5SY4116-7")
    assert not item_matches("Descubra a nova série de aparelhagem", "A9F74116")
    assert relevance("Siemens 5SY4116-7 DISJ 10KA 1P 16A", "disjuntor 16A", "5SY4116-7") > \
        relevance("Siemens 5SY4116-8 DISJ 10KA 1POL D16", "disjuntor 16A", "5SY4116-7")


def test_find_search_link_from_example():
    html = '<a href="https://loja.x.pt/pesquisa/?q=nexans&utm_source=banner">Nexans</a>'
    assert find_search_link("https://loja.x.pt/", html, ["loja.x.pt"]) == "https://loja.x.pt/pesquisa/?q={q}"


def test_web_blocks_foreign_domains_and_redirects():
    log = []
    web = WebSearcher(make_cfg(), transport=fake_site_transport(log))
    with pytest.raises(BlockedURL):
        web.get("https://evil.com/x")
    with pytest.raises(BlockedURL):
        web.get("https://www.fornecedor1.pt/redir")  # redireciona para evil.com
    with pytest.raises(BlockedURL):
        web.get("https://www.fornecedor1.pt/privado/x")  # robots.txt
    assert not any("evil.com" in u for u in log)


def test_web_search_collects_pages():
    web = WebSearcher(make_cfg(), transport=fake_site_transport())
    pages = web.search(["tubo pneumatico 12mm"])
    urls = [p.url for p in pages]
    assert urls[0].startswith("https://www.fornecedor1.pt/pesquisa")
    assert "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul" in urls


# ------------------------------------------------------------------ pipeline completo com motor falso
def _searcher(store, project, progress=None):
    cfg = make_cfg()
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()), progress=progress)


def test_full_search_output_order_and_fields(store, project):
    msgs = []
    s = _searcher(store, project, msgs.append)
    prov = FakeProvider()
    res = s.search_item(Engine(prov), "tubo pneumático 1/2 polegada", 10)
    assert prov.calls == ["consultas", "extracao"]
    r = res.resultados[0]
    assert r["referencia"] == "PUN-12X2-BL" and r["marca"] == "Festo"
    assert r["fornecedor"] == "fornecedor1.pt"
    assert r["link"] == "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul"
    assert r["datasheet"] == "https://www.fornecedor1.pt/docs/pun.pdf"
    assert r["preco"] and r["data"] and r["confianca"] == "exato" and r["verificado"]
    assert r["quantidade"] == 10 and r["motor"] == "claude"
    assert res.custo_usd == 0.02 and res.tempo_llm_s == 1.0
    assert any(m.startswith("A pesquisar em ") for m in msgs)


def test_invented_code_is_dropped(store, project):
    """Regra: nunca inventar códigos. Um código que não está escrito em nenhuma fonte não é mostrado."""
    s = _searcher(store, project)
    prov = FakeProvider(extraction={"resultados": [
        {"referencia": "XYZ-999", "fonte": 2, "confianca": "exato", "datasheet": "https://evil.com/a.pdf"},
        {"referencia": "PUN-12X2", "fonte": 2, "confianca": "alternativa"}]})  # código cortado: também não
    r = s.search_item(Engine(prov), "tubo 12").resultados
    assert len(r) == 1 and r[0]["referencia"] == NAO_ENCONTRADO
    assert "Nenhum código confirmado" in r[0]["duvida"]


def test_code_found_in_other_source_gets_that_link(store, project):
    s = _searcher(store, project)
    prov = FakeProvider(extraction={"resultados": [{"referencia": "PUN-8X1,25", "fonte": 2, "confianca": "alternativa"}]})
    r = s.search_item(Engine(prov), "tubo 8").resultados[0]
    assert r["referencia"] == "PUN-8X1,25" and r["link"].endswith("/p/tubo-pneumatico-pu-8mm")


def test_not_found_message(store, project):
    s = _searcher(store, project)
    prov = FakeProvider(extraction={"resultados": [
        {"referencia": "não encontrado", "fonte": 0, "confianca": "não encontrado",
         "duvida": "Não encontro tubo de 1/2 pol. Alternativa: tubo 12 mm."}]})
    r = s.search_item(Engine(prov), "tubo 1/2").resultados
    assert len(r) == 1 and r[0]["referencia"] == NAO_ENCONTRADO and "1/2 pol" in r[0]["duvida"]


def test_postprocess_alternatives_limit_and_rejected():
    sources = [{"tipo": "web", "url": "https://fornecedor1.pt/a", "fornecedor": "fornecedor1.pt",
                "texto": " ".join(f"R{i}" for i in range(9)), "pdfs": []}]
    raw = [{"referencia": "R0", "fonte": 1, "confianca": "exato"}] + \
          [{"referencia": f"R{i}", "fonte": 1, "confianca": "alternativa"} for i in range(1, 9)]
    out = postprocess(raw, pedido="p", quantidade=None, sources=sources, allowed=ALLOWED,
                      rejected={"R0"}, max_alt=3)
    assert [r["referencia"] for r in out] == ["R1", "R2", "R3"]  # R0 rejeitada; máx 3 alternativas


def test_engine_fallback_with_warning():
    a = FakeProvider("claude", "Claude", fail=True)
    b = FakeProvider("openai", "OpenRouter")
    eng = Engine(a, b, fallback=True)
    r = eng.complete_json("s", "u", {"properties": {"consultas": {}}})
    assert r.motor == "openai" and "Claude falhou" in r.aviso
    with pytest.raises(LLMError):
        Engine(a, b, fallback=False).complete_json("s", "u", {"properties": {"consultas": {}}})


def test_no_web_results_no_llm_extraction(store, project):
    cfg = make_cfg()
    cfg.sites[0].search_url = "https://www.fornecedor1.pt/nada?q={q}"
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    prov = FakeProvider()
    r = s.search_item(Engine(prov), "coisa inexistente")
    assert r.resultados[0]["referencia"] == NAO_ENCONTRADO and "extracao" not in prov.calls


# ------------------------------------------------------------------ motores reais (HTTP simulado)
def test_openai_compat_provider_request_and_parse():
    seen = {}

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen["body"], seen["auth"], seen["url"] = body, req.headers.get("authorization"), str(req.url)
        if body.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": "json_schema não suportado"})
        return httpx.Response(200, json={"model": "m1", "choices": [{"message": {
            "content": '```json\n{"consultas": ["a"]}\n```'}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    cfg = OpenAIConfig(base_url="https://openrouter.ai/api/v1", modelo="m1", preco_input_mtok=1, preco_output_mtok=2)
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(handler))
    r = p.complete_json("sys", "user", {"type": "object"})
    assert r.data == {"consultas": ["a"]} and r.tokens_in == 10
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"]["response_format"] == {"type": "json_object"}  # recuou de json_schema
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}
    assert r.custo_usd == pytest.approx(10 / 1e6 + 10 / 1e6)


def test_openai_compat_errors():
    p = OpenAICompatProvider(OpenAIConfig(), "k", transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(LLMError, match="chave"):
        p.complete_json("s", "u", {})
    p = OpenAICompatProvider(OpenAIConfig(visao=False, modelo_visao=""), "k")
    from app.dominio.portas import Image
    with pytest.raises(LLMError, match="imagens"):
        p.complete_json("s", "u", {}, image=Image(b"x"))


def test_claude_provider_request_shape():
    seen = {}

    def handler(req: httpx2.Request):
        seen["body"] = json.loads(req.content)
        seen["beta"] = req.headers.get("anthropic-beta")
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": '{"consultas": ["tubo 12 mm"]}'}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 100}})

    client = anthropic.Anthropic(api_key="k", http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    p = ClaudeProvider(ClaudeConfig(), "k", client=client)
    from app.dominio.portas import Image
    r = p.complete_json("sys", "user", {"type": "object", "properties": {"consultas": {"type": "array"}}},
                        image=Image(b"\x89PNG", "image/png"))
    b = seen["body"]
    assert b["model"] == "claude-opus-5-5" and b["system"] == "sys"
    assert b["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert b["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in seen["beta"]
    assert b["messages"][0]["content"][0]["type"] == "image"
    assert r.data == {"consultas": ["tubo 12 mm"]}
    assert r.custo_usd == pytest.approx(1000 / 1e6 * 4 + 100 / 1e6 * 20)


def test_claude_without_key_not_configured():
    p = make_provider(Config(), "claude", api_key="")
    assert not p.configured()


def test_strict_schema_valid():
    s = strict_schema(EXTRACTION_SCHEMA)
    item = s["properties"]["resultados"]["items"]
    assert item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])


def test_parse_json_text():
    assert parse_json_text('x ```json\n{"a": 1}\n``` y') == {"a": 1}
    with pytest.raises(LLMError):
        parse_json_text("sem json")
