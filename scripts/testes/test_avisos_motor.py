"""Mensagens claras quando falta a chave, quando a loja não tem o produto, e pesquisa sem motor."""
import anthropic
import httpx
import httpx2
import pytest

from app.infra.config import ClaudeConfig, OpenAIConfig
from app.dominio.modelos import NAO_ENCONTRADO
from app.dominio.portas import LLMError
from app.llm.motor import Engine
from app.llm.claude import ClaudeProvider
from app.llm.openai_compat import OpenAICompatProvider
from app.servicos.pesquisa import Searcher
from app.fontes.leitor import clean_query, WebSearcher

from .fakes import fake_site_transport, make_cfg
from main import ligacoes


# ---------------------------------------------------------------- motores sem chave
def test_hosted_openai_compat_without_key_is_not_configured():
    p = OpenAICompatProvider(OpenAIConfig(), None)  # OpenRouter por omissão
    assert not p.configured() and p.falta() == "falta a chave da API"
    for url in ("https://api.groq.com/openai/v1", "https://api.together.xyz/v1"):
        assert not OpenAICompatProvider(OpenAIConfig(base_url=url), "").configured()
    assert OpenAICompatProvider(OpenAIConfig(), "sk-or-x").configured()


def test_remote_ollama_without_key_is_configured():
    p = OpenAICompatProvider(OpenAIConfig(nome="Ollama remoto", base_url="http://192.168.1.50:11434/v1",
                                          modelo="qwen2.5:14b"), None)
    assert p.configured() and p.falta() is None
    assert OpenAICompatProvider(OpenAIConfig(base_url=""), "k").falta() == "falta o endpoint"


def test_openai_compat_401_and_402_messages():
    cfg = OpenAIConfig(nome="Ollama remoto", base_url="http://10.0.0.5:11434/v1", modelo="m")
    sem = OpenAICompatProvider(cfg, None, transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(LLMError, match="falta a chave"):
        sem.complete_json("s", "u", {})
    com = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(LLMError, match="inválida"):
        com.complete_json("s", "u", {})
    pobre = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(402)))
    with pytest.raises(LLMError, match="créditos"):
        pobre.complete_json("s", "u", {})


def test_engine_says_what_is_missing_when_no_engine_has_a_key():
    eng = Engine(ClaudeProvider(ClaudeConfig(), None), OpenAICompatProvider(OpenAIConfig(), None), fallback=True)
    with pytest.raises(LLMError) as e:
        eng.complete_json("s", "u", {"type": "object"})
    assert "Claude: falta a chave da API" in str(e.value)
    assert "inválida" not in str(e.value)


def test_claude_without_credits_message():
    def handler(req):
        return httpx2.Response(400, json={"type": "error", "error": {
            "type": "invalid_request_error",
            "message": "Your credit balance is too low to access the Anthropic API."}})

    client = anthropic.Anthropic(api_key="k", max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    with pytest.raises(LLMError, match="créditos"):
        ClaudeProvider(ClaudeConfig(), "k", client=client).complete_json("s", "u", {"type": "object"})


# ---------------------------------------------------------------- lojas sem o produto
def test_shop_without_products_gives_a_clear_warning():
    w = WebSearcher(make_cfg(), transport=fake_site_transport())
    pages = w.search(["XYZ-999"], pedido="XYZ-999")
    assert pages == []
    assert w.avisos == ["fornecedor1.pt: a loja não encontrou produtos para 'XYZ-999'."]


def test_no_results_page_does_not_pick_loose_links():
    w = WebSearcher(make_cfg(), transport=fake_site_transport())
    page, items = w.search_site(make_cfg().sites[0], "inexistente")
    assert page is not None and page.sem_resultados and items == []


def test_test_site_reports_empty_search():
    cfg = make_cfg()
    msg = WebSearcher(cfg, transport=fake_site_transport()).test_site(cfg.sites[0], "XYZ-999")
    assert msg.startswith("Atenção:") and "não há resultados" in msg


def test_quotes_are_removed_from_the_shop_query():
    log = []
    w = WebSearcher(make_cfg(), transport=fake_site_transport(log))
    w.search(['tubo "12 mm"'], pedido="tubo 12 mm")
    pesquisas = [u for u in log if "/pesquisa" in u]
    assert pesquisas and all("%22" not in u for u in pesquisas)
    assert clean_query('tubo 1/2"') == "tubo 1/2" and clean_query('"') == '"'


# ---------------------------------------------------------------- sem motor: base local + sites
def _searcher(store, project, log=None):
    return Searcher(make_cfg(), store, project.id, ligacoes(), web=WebSearcher(make_cfg(), transport=fake_site_transport(log)))


def test_without_engine_local_db_first(store, project):
    log = []
    s = _searcher(store, project, log)
    s.db.save_reference({"referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt",
                         "descricao": "Tubo pneumático PU 12 mm azul", "validado": 1})
    r = s.search_without_engine("tubo pneumático PU 12 mm azul", 5)
    assert r.encontrado and r.resultados[0]["origem"] == "local" and r.motor is None
    assert log == []  # nem foi à web
    s.web.close()


def test_without_engine_reads_reference_from_shop_pages(store, project):
    s = _searcher(store, project)
    r = s.search_without_engine("tubo pneumático 12 mm", 10)
    top = r.resultados[0]
    assert top["referencia"] == "PUN-12X2-BL" and top["marca"] == "Festo"   # schema.org mpn + brand
    assert top["link"].endswith("/p/tubo-pneumatico-pu-12mm-azul") and top["datasheet"].endswith("pun.pdf")
    assert top["quantidade"] == 10 and top["confianca"] in ("provável", "alternativa")
    assert "Confirme no link" in top["duvida"]
    # a página do tubo de 8 mm diz só "ref PUN-8X1,25", sem rótulo de fabricante: não é aproveitada
    assert all(x["referencia"] != "PUN-8X1,25" for x in r.resultados)
    s.web.close()


def test_without_engine_not_found(store, project):
    s = _searcher(store, project)
    r = s.search_without_engine("XYZ-999")
    assert not r.encontrado and r.resultados[0]["referencia"] == NAO_ENCONTRADO
    assert any("não encontrou produtos" in a for a in r.avisos)
    s.web.close()


def test_manufacturer_ref_never_uses_shop_codes():
    from app.extracao.referencias import manufacturer_ref
    from app.extracao.html import Page
    p = Page("https://loja.sonepar.pt/produtos/x", "loja.sonepar.pt",
             titulo="Disjuntor 40 A, curva C | Sonepar Portugal | ABB - Disjuntor 40 A",
             texto="Ref. fabricante 2CDS212001R0404 Ref. Sonepar 100061 GTIN 4016779631181")
    assert manufacturer_ref(p) == "2CDS212001R0404"
    p.texto = "Ref. Sonepar 100061 Código loja 55 GTIN 4016779631181"
    assert manufacturer_ref(p) is None


def test_simplify_query_spoken_to_shop_terms():
    from app.dominio.medidas import simplify_query
    assert simplify_query("disjuntor de um polo de 16 amperes curva C") == "disjuntor 1P 16A curva C"
    assert simplify_query("diferencial bipolar 40 amperes 30 miliamperes") == "diferencial 2P 40A 30mA"
    assert simplify_query("preciso de uma válvula de 1/2 polegada") == 'válvula 1/2"'
    assert simplify_query("5SY4116-7") == "5SY4116-7"  # códigos ficam iguais


def test_one_word_request_is_never_probable(store, project):
    s = _searcher(store, project)
    r = s.search_without_engine("tubo")
    assert r.resultados and all(x["confianca"] == "alternativa" for x in r.resultados)
    s.web.close()


# ---------------------------------------------------------------- Google Gemini (endpoint compatível com OpenAI)
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"


def test_gemini_needs_key_and_wrong_key_message():
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="gemini-3.8-flash")
    assert OpenAICompatProvider(cfg, None).falta() == "falta a chave da API"
    erro = httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid.",
                                               "details": [{"reason": "API_KEY_INVALID"}]}})
    p = OpenAICompatProvider(cfg, "AIza-errada", transport=httpx.MockTransport(lambda r: erro))
    with pytest.raises(LLMError, match="chave da API inválida"):
        p.complete_json("s", "u", {})
    limite = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    with pytest.raises(LLMError, match="espere um minuto"):
        limite.complete_json("s", "u", {})


def test_overloaded_service_retries_then_clear_message(monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "_CHEIO", {})
    corpo = '[{"error": {"code": 503, "message": "This model is currently experiencing high demand.", ' \
            '"status": "UNAVAILABLE"}}]'
    pedidos = []

    def sempre_503(r):
        pedidos.append(r)
        return httpx.Response(503, text=corpo)
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="gemini-3.8-flash")
    with pytest.raises(LLMError, match="sobrecarregado.*A chave está certa.*Modelo de reserva") as e:
        OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(sempre_503)).complete_json("s", "u", {})
    assert len(pedidos) == 3 and "{" not in str(e.value)  # tentou 3 vezes; sem texto técnico

    respostas = [httpx.Response(503, text=corpo),
                 httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})]
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: respostas.pop(0)))
    assert p.complete_json("s", "u", {}).data == {"ok": True}  # à 2.ª tentativa passou


def test_other_errors_show_only_the_message():
    cfg = OpenAIConfig(nome="X", base_url="http://10.0.0.5:11434/v1", modelo="m")
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(
        lambda r: httpx.Response(404, json={"error": {"message": "model not found"}})))
    with pytest.raises(LLMError, match=r"^X: erro 404: model not found$"):
        p.complete_json("s", "u", {})


def test_reserve_model_used_when_main_is_overloaded(monkeypatch):
    import json as _json

    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "ESPERAS_COM_RESERVA_S", (0.0,))
    monkeypatch.setattr(oc, "_CHEIO", {})
    modelos = []

    def servidor(r):
        m = _json.loads(r.content)["model"]
        modelos.append(m)
        if m == "gemini-3.8-flash":
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return httpx.Response(200, json={"model": m, "choices": [{"message": {"content": '{"ok": true}'}}]})
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="gemini-3.8-flash",
                       modelo_reserva="gemini-3.5-flash-lite")
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(servidor))
    r = p.complete_json("s", "u", {})
    assert r.data == {"ok": True} and r.modelo == "gemini-3.5-flash-lite"
    assert modelos == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"]  # 1 nova tentativa só
    modelos.clear()
    p.complete_json("s", "u", {})  # logo a seguir: o principal esteve cheio, vai direto à reserva
    assert modelos == ["gemini-3.5-flash-lite"]


def test_both_models_overloaded_message(monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "ESPERAS_COM_RESERVA_S", (0.0,))
    monkeypatch.setattr(oc, "_CHEIO", {})
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="a", modelo_reserva="b")
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(LLMError, match="os modelos a e b estão sobrecarregados"):
        p.complete_json("s", "u", {})


@pytest.fixture
def servidor_lento():
    """Servidor local verdadeiro (o tempo limite só conta com uma ligação a sério): cada modelo demora o que
    estiver em demora e responde com o estado que estiver em estado. pedidos: os modelos pedidos, por ordem."""
    import json as _json
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Servidor(ThreadingHTTPServer):
        daemon_threads = True
        block_on_close = False  # os pedidos abandonados não atrasam o fim do teste
        demora: dict = {}
        estado: dict = {}

    class Pedido(BaseHTTPRequestHandler):
        def do_POST(self):
            m = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
            self.server.pedidos.append(m)
            time.sleep(self.server.demora.get(m, 0))
            corpo = _json.dumps({"model": m, "choices": [{"message": {"content": '{"ok": true}'}}]}).encode()
            try:
                self.send_response(self.server.estado.get(m, 200))
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
            except OSError:
                pass  # o programa já desistiu deste pedido

        def log_message(self, *a):
            pass

    srv = Servidor(("127.0.0.1", 0), Pedido)
    srv.pedidos = []
    srv.url = f"http://127.0.0.1:{srv.server_port}/v1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_reserve_model_used_when_main_is_slow(monkeypatch, servidor_lento):
    import app.llm.openai_compat as oc
    assert oc.LIMITE_COM_RESERVA_S == 30.0  # pedido do utilizador
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 0.5)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora = {"lento": 5}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="lento", modelo_reserva="rapido")
    r = OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})
    assert r.data == {"ok": True} and r.modelo == "rapido"
    assert 0.5 <= r.tempo_s < 2.5  # o tempo mostrado inclui a espera pelo principal
    r = OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})  # o 2.º pedido da mesma pesquisa não volta a esperar
    assert r.modelo == "rapido" and r.tempo_s < 0.5
    assert servidor_lento.pedidos == ["lento", "rapido", "rapido"]


def test_time_limit_covers_the_retries(monkeypatch, servidor_lento):
    """Erro de sobrecarga e nova tentativa contam para o mesmo limite, em vez de o recomeçarem."""
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 1.0)
    monkeypatch.setattr(oc, "ESPERAS_COM_RESERVA_S", (0.0, 0.0, 0.0, 0.0, 0.0))
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora, servidor_lento.estado = {"cheio": 0.7}, {"cheio": 503}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="cheio", modelo_reserva="rapido")
    r = OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})
    assert r.modelo == "rapido" and servidor_lento.pedidos == ["cheio", "cheio", "rapido"]
    assert r.tempo_s < 2


def test_without_reserve_a_slow_model_is_waited_for(monkeypatch, servidor_lento):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 0.2)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora = {"lento": 0.8}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="lento")
    assert OpenAICompatProvider(cfg, "k").complete_json("s", "u", {}).modelo == "lento"
    # a própria reserva também não tem este limite: já não há outra a seguir
    servidor_lento.demora = {"lento": 5, "reserva": 0.8}
    cfg.modelo_reserva = "reserva"
    assert OpenAICompatProvider(cfg, "k").complete_json("s", "u", {}).modelo == "reserva"
