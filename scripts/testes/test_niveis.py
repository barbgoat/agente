"""Níveis de pesquisa LOW, MEDIUM e HIGH: o que mudam no motor, na pesquisa e na janela (sem rede, Qt offscreen)."""
import json
import os
import re
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import anthropic  # noqa: E402
import httpx  # noqa: E402
import httpx2  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.dados.catalogo_db as catalogo_mod  # noqa: E402
import app.llm.openai_compat as oc  # noqa: E402
import app.sync.catalogo as atualizacao_mod  # noqa: E402
from app.infra.config import ClaudeConfig, Config, OpenAIConfig  # noqa: E402
from app.dominio.portas import Image, LLMError  # noqa: E402
from app.llm.motor import Engine, make_provider  # noqa: E402
from app.llm.claude import ClaudeProvider  # noqa: E402
from app.dominio.niveis import NIVEIS  # noqa: E402
from app.servicos.pesquisa import Searcher  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.project_view import ProjectView  # noqa: E402
from app.extracao.html import Page  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402

from .fakes import FakeProvider, fake_site_transport, make_cfg  # noqa: E402
from .test_catalogo_fontes import sonepar_cfg, sonepar_transport  # noqa: E402
from main import ligacoes, nova_janela  # noqa: E402

GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"
DIARIO = {"error": {"code": 429, "message": "You exceeded your current quota. * Quota exceeded for metric: "
                                            "generate_content_free_tier_requests, limit: 20, model: principal, "
                                            "description: Generate content requests per day limit exceeded."}}


# ---------------------------------------------------------------- configuração
def test_nivel_guardado_na_configuracao(tmp_path):
    f = tmp_path / "c.json"
    assert Config.load(f).nivel == "medium"
    cfg = Config(nivel="high")
    cfg.save(f)
    assert Config.load(f).nivel == "high"
    f.write_text(json.dumps({"nivel": "turbo", "claude": {"effort": "low"}}), encoding="utf-8")
    assert Config.load(f).nivel == "medium"  # valor desconhecido; e o "effort" das versões antigas não estorva


# ---------------------------------------------------------------- motores
@pytest.fixture
def gemini(monkeypatch):
    """Cria o motor de um nível com um serviço simulado: responde(modelo) devolve o estado ou a resposta. O 2.º valor
    é a lista dos pedidos recebidos."""
    monkeypatch.setattr(oc, "_CHEIO", {})
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "ESPERAS_COM_RESERVA_S", (0.0,))

    def criar(nivel, responde=lambda m: 200, url=GEMINI, reserva="rapido"):
        pedidos = []

        def servidor(r):
            b = json.loads(r.content)
            pedidos.append(b)
            x = responde(b["model"])
            if isinstance(x, httpx.Response):
                return x
            return httpx.Response(x, json={"model": b["model"], "choices": [{"message": {"content": '{"ok": true}'}}]})
        cfg = Config(nivel=nivel, openai=OpenAIConfig("Google Gemini", url, "principal", visao=True,
                                                      modelo_reserva=reserva))
        p = make_provider(cfg, "openai", api_key="k")
        p._transport = httpx.MockTransport(servidor)
        return p, pedidos
    return criar


def resumo(pedidos):
    return [(b["model"], b.get("reasoning_effort")) for b in pedidos]


@pytest.mark.parametrize("nivel, analise", [("low", ("rapido", "low")), ("medium", ("principal", "medium")),
                                            ("high", ("principal", "high"))])
def test_modelo_e_raciocinio_de_cada_nivel(gemini, nivel, analise):
    p, pedidos = gemini(nivel)
    p.complete_json("s", "u", {}, simples=True)   # termos de pesquisa: sempre o modelo rápido
    p.complete_json("s", "u", {})                 # análise dos resultados
    assert resumo(pedidos) == [("rapido", "low"), analise]
    assert pedidos[1]["max_tokens"] == (16000 if nivel == "high" else 8000)  # o raciocínio também conta


def test_fotos_vao_ao_modelo_principal_em_todos_os_niveis(gemini):
    for nivel in NIVEIS:
        p, pedidos = gemini(nivel)
        p.complete_json("s", "u", {}, image=Image(b"x"))
        assert pedidos[0]["model"] == "principal"


def test_reserva_trabalha_sempre_com_o_raciocinio_minimo(gemini):
    p, pedidos = gemini("high", lambda m: 503 if m == "principal" else 200)
    assert p.complete_json("s", "u", {}).modelo == "rapido"
    assert resumo(pedidos) == [("principal", "high"), ("principal", "high"), ("rapido", "low")]


def test_modelo_rapido_cheio_passa_para_o_principal(gemini):
    p, pedidos = gemini("low", lambda m: 503 if m == "rapido" else 200)
    assert p.complete_json("s", "u", {}).modelo == "principal"
    assert resumo(pedidos)[-1] == ("principal", "low")


def test_sem_reserva_usa_o_principal_em_todos_os_niveis(gemini):
    for nivel, n in NIVEIS.items():
        p, pedidos = gemini(nivel, reserva="")
        p.complete_json("s", "u", {}, simples=True)
        p.complete_json("s", "u", {})
        assert resumo(pedidos) == [("principal", "low"), ("principal", n.esforco)]


def test_raciocinio_so_se_pede_ao_gemini_e_so_se_o_modelo_aceitar(gemini):
    p, pedidos = gemini("high", url="https://api.groq.com/openai/v1")
    p.complete_json("s", "u", {})
    assert "reasoning_effort" not in pedidos[0]
    # modelo do Gemini sem níveis de raciocínio: repete igual, só sem o pedir (mantém o json_schema)
    respostas = [httpx.Response(400, json={"error": {"message": "reasoning_effort is not supported by this model"}}), 200]
    p, pedidos = gemini("high", lambda m: respostas.pop(0))
    assert p.complete_json("s", "u", {}).modelo == "principal"
    assert resumo(pedidos) == [("principal", "high"), ("principal", None)]
    assert pedidos[0]["response_format"] == pedidos[1]["response_format"]


def test_limite_diario_do_principal_passa_para_a_reserva(gemini, monkeypatch):
    """O plano gratuito do Gemini dá 20 pedidos por dia ao modelo principal; a reserva tem um limite à parte."""
    p, pedidos = gemini("medium", lambda m: httpx.Response(429, json=DIARIO) if m == "principal" else 200)
    assert p.complete_json("s", "u", {}).modelo == "rapido"
    agora = time.monotonic()
    monkeypatch.setattr(oc.time, "monotonic", lambda: agora + 30 * 60)  # meia hora depois ainda nem tenta o principal
    pedidos.clear()
    p.complete_json("s", "u", {})
    assert resumo(pedidos) == [("rapido", "low")]


def test_mensagens_de_limite_sem_alternativa(gemini):
    p, _ = gemini("medium", lambda m: httpx.Response(429, json=DIARIO), reserva="")
    with pytest.raises(LLMError, match="gastou os pedidos de hoje do modelo principal.*amanhã"):
        p.complete_json("s", "u", {})
    p, _ = gemini("medium", lambda m: httpx.Response(429), reserva="")
    with pytest.raises(LLMError, match="espere um minuto"):
        p.complete_json("s", "u", {})


def test_high_espera_mais_do_que_medium_pelo_mesmo_modelo(gemini):
    def lento(m):
        if m == "principal":
            raise httpx.ReadTimeout("sem resposta")
        return 200
    p, pedidos = gemini("medium", lento)
    assert p.limite_s == 30 and p.complete_json("s", "u", {}).modelo == "rapido"
    pedidos.clear()
    p.complete_json("s", "u", {})
    assert resumo(pedidos) == [("rapido", "low")]  # já se sabe que demora mais de 30 s
    p, pedidos = gemini("high")
    assert p.limite_s == 90 and p.complete_json("s", "u", {}).modelo == "principal"  # mas pode responder em 90 s


def test_nivel_escolhe_o_esforco_do_claude():
    vistos = []

    def servidor(req):
        b = json.loads(req.content)
        vistos.append((b["output_config"]["effort"], b["max_tokens"]))
        return httpx2.Response(200, json={
            "id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "stop_reason": "end_turn",
            "content": [{"type": "text", "text": '{"ok": true}'}], "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}})
    client = anthropic.Anthropic(api_key="k", http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(servidor)))
    for nivel, n in NIVEIS.items():
        assert make_provider(Config(nivel=nivel), "claude", api_key="k").esforco == n.esforco == nivel
        p = ClaudeProvider(ClaudeConfig(), "k", client=client, esforco=n.esforco)
        p.complete_json("s", "u", {"type": "object"}, simples=True)
        p.complete_json("s", "u", {"type": "object"})
    assert vistos == [("low", 8000), ("low", 8000), ("low", 8000), ("medium", 8000), ("low", 8000), ("high", 16000)]


# ---------------------------------------------------------------- pesquisa
def pesquisador(store, project, nivel, log=None, progress=None):
    cfg = make_cfg()
    cfg.nivel = nivel
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport(log)), progress=progress)


def test_low_faz_um_so_pedido_ao_motor(store, project):
    prov = FakeProvider()
    r = pesquisador(store, project, "low").search_item(Engine(prov), "tubo de 12 milímetros")
    assert prov.calls == ["extracao"]
    assert r.consultas == ["tubo de 12 milímetros", "tubo 12mm"]  # as palavras do pedido, como as lojas escrevem
    for nivel in ("medium", "high"):
        prov = FakeProvider()
        r = pesquisador(store, project, nivel).search_item(Engine(prov), "tubo 12 mm")
        assert prov.calls == ["consultas", "extracao"] and "tubo PU 1/2" in r.consultas


def test_high_le_o_dobro_das_paginas(store, project, monkeypatch):
    pedidas = []
    original = WebSearcher.search
    monkeypatch.setattr(WebSearcher, "search", lambda self, *a, paginas=None, **k: (
        pedidas.append(paginas), original(self, *a, paginas=paginas, **k))[1])
    for nivel in NIVEIS:
        pesquisador(store, project, nivel).search_item(Engine(FakeProvider()), "tubo 12 mm")
    assert pedidas == [2, 2, 4]  # web.paginas_por_site = 2 nestes testes


def test_site_e_motor_trabalham_ao_mesmo_tempo(store, project):
    """Enquanto o motor prepara os termos, o pedido já está a ser pesquisado no site, e só uma vez."""
    log, visto = [], threading.Event()

    class Motor(FakeProvider):
        def complete_json(self, system, user, schema, *a, **k):
            if "consultas" in schema["properties"]:
                fim = time.monotonic() + 5
                while not any("/pesquisa" in u for u in log) and time.monotonic() < fim:
                    time.sleep(0.005)
                if any("/pesquisa" in u for u in log):
                    visto.set()
            return super().complete_json(system, user, schema, *a, **k)
    r = pesquisador(store, project, "medium", log).search_item(Engine(Motor()), "tubo 12 mm")
    assert visto.is_set() and r.encontrado
    assert len(log) == len(set(log))  # nenhuma página pedida duas vezes


def test_paginas_lidas_tres_de_cada_vez_e_pela_ordem(monkeypatch):
    juntas = threading.Barrier(3, timeout=5)

    def ler(self, url, *a, **k):
        juntas.wait()  # só passa quando houver 3 a ser lidas ao mesmo tempo
        return Page(url, "a.pt")
    monkeypatch.setattr(WebSearcher, "fetch_page", ler)
    w = WebSearcher(make_cfg(), transport=fake_site_transport())
    urls = [f"https://a.pt/{i}" for i in range(6)]
    assert [p.url for p in w.ler_paginas(urls)] == urls


@pytest.fixture
def sonepar(store, project, tmp_path, monkeypatch):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    log = []

    def criar(nivel):
        cfg = sonepar_cfg()
        cfg.nivel = nivel
        return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=sonepar_transport(log)))
    return criar, lambda: any(p.startswith("/produtos/w02/01/01") and "_" not in p for p in log)


def test_catalogo_completa_se_depois_de_responder_exceto_em_high(sonepar):
    criar, leu_listagem = sonepar
    nada = Engine(FakeProvider(extraction={"resultados": []}))
    s = criar("medium")
    s.search_item(nada, "disjuntor 16A curva C")
    assert not leu_listagem()
    parar = threading.Event()
    parar.set()
    s.completar_catalogo(parar)  # começou outra pesquisa: não lê nada
    assert not leu_listagem()
    s.completar_catalogo(threading.Event())
    assert leu_listagem()


def test_high_completa_o_catalogo_antes_de_responder(sonepar):
    criar, leu_listagem = sonepar
    criar("high").search_item(Engine(FakeProvider(extraction={"resultados": []})), "disjuntor 16A curva C")
    assert leu_listagem()


# ---------------------------------------------------------------- janela
@pytest.fixture
def janela(store, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(MainWindow, "current_engine", lambda self: Engine(FakeProvider("openai", "Gemini")))
    monkeypatch.setattr(ProjectView, "_shared_web", lambda self: WebSearcher(self.cfg, transport=fake_site_transport()))
    w = nova_janela(make_cfg(), store)
    a, b = store.create("Obra A"), store.create("Obra B")
    w.reload_projects(a.id)
    w.reload_projects(b.id)
    yield w
    w.close()
    w.deleteLater()
    QApplication.processEvents()


def marcado(v) -> list[str]:
    return [n for n, b in v.nivel.botoes.items() if b.isChecked()]


def test_botao_muda_o_nivel_em_todo_o_programa(janela, tmp_path):
    vistas = list(janela.views.values())
    assert len(vistas) == 2 and [marcado(v) for v in vistas] == [["medium"], ["medium"]]
    vistas[0].nivel.botoes["low"].click()
    assert janela.cfg.nivel == "low" and [marcado(v) for v in vistas] == [["low"], ["low"]]
    assert json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))["nivel"] == "low"  # fica guardado
    assert janela.statusBar().currentMessage().startswith("LOW: a mais rápida")  # diz o que muda
    janela.a_niveis["high"].trigger()  # também pelo menu Pesquisa > Nível de pesquisa
    assert janela.cfg.nivel == "high" and [marcado(v) for v in vistas] == [["high"], ["high"]]
    assert janela.a_niveis["high"].isChecked() and not janela.a_niveis["low"].isChecked()


def test_nivel_nao_muda_a_meio_de_uma_pesquisa(janela):
    v = janela.vista()
    v.busy(True)
    assert not v.nivel.isEnabled() and not any(a.isEnabled() for a in janela.a_niveis.values())
    v.busy(False)
    assert v.nivel.isEnabled() and all(a.isEnabled() for a in janela.a_niveis.values())


def test_resultados_mostram_nivel_tempo_e_modelo(janela, monkeypatch):
    completou = threading.Event()
    monkeypatch.setattr(Searcher, "completar_catalogo", lambda self, parar: completou.set())
    v = janela.vista()
    v.nivel.botoes["low"].click()
    v.input.setText("tubo 12 mm")
    v.send()
    fim = time.monotonic() + 15
    while v.worker.isRunning() and time.monotonic() < fim:
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()
    assert re.fullmatch(r"Resultados  ·  LOW  ·  \d+\.\d s", v.t_main.header.text())
    assert "Modelo: openai-teste" in v.t_main.header.toolTip()
    assert completou.wait(5)  # com os resultados à vista, completa o catálogo em segundo plano
    v._run(lambda wk: None, lambda r: None)
    assert v._parar_catalogo is not None
    while v.worker.isRunning():
        QApplication.processEvents()


def test_textos_dos_niveis_seguem_as_regras():
    for n in NIVEIS.values():
        for t in (n.nome, n.resumo, n.descricao):
            assert "—" not in t and not re.search(r"\b(IA|Agente)\b", t), t
