"""Registo de erros e métricas: em pastas temporárias, sem rede nem créditos."""
import logging
import os
import re
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from app.dominio.portas import LLMError, MetricaPesquisa  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402
from app.infra import logs  # noqa: E402
from app.infra.config import ClaudeConfig, OpenAIConfig  # noqa: E402
from app.llm.claude import ClaudeProvider  # noqa: E402
from app.llm.motor import Engine  # noqa: E402
from app.llm.openai_compat import OpenAICompatProvider  # noqa: E402
from app.servicos.pesquisa import Searcher  # noqa: E402
from .fakes import FakeProvider, fake_site_transport, make_cfg  # noqa: E402
from main import ligacoes  # noqa: E402

CHAVES = ["sk-ant-api03-AbCdEf123456_xyz-789", "sk-or-v1-0123456789abcdef0123", "AIzaSyA1234567890abcdefghijklmnopqrstuv",
          "AQ.Ab8RN6exemplo1234567", "gsk_AbCdEf1234567890", "Zx9Kq2Lm8Rt4Vb6Nc1Pw3Ys5Hd7Gf0Ja2"]


@pytest.fixture
def registo(tmp_path):
    """Função que lê o que está no ficheiro (registo.handler: quem escreve nele)."""
    raiz, art = logging.getLogger(), logging.getLogger("articlab")
    niveis = raiz.level, art.level
    h = logs.configurar(tmp_path / "logs")

    def ler() -> str:
        return (tmp_path / "logs" / "articlab.log").read_text(encoding="utf-8")
    ler.handler = h
    yield ler
    raiz.removeHandler(h)
    h.close()
    raiz.setLevel(niveis[0])
    art.setLevel(niveis[1])


def linhas(texto: str, tipo: str) -> list[dict]:
    """Os campos de cada linha "pesquisa ..." ou "motor ..."."""
    return [{k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|\S+)', l)}
            for l in texto.splitlines() if re.match(rf"\S+ \S+ \w+ {tipo} id=", l)]


def pesquisador(store, project, nivel="medium"):
    cfg = replace(make_cfg(), nivel=nivel)
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))


# ---------------------------------------------------------------------- ficheiro
def test_o_ficheiro_e_criado_e_roda(tmp_path, registo):
    h = registo.handler
    assert (h.maxBytes, h.backupCount) == (5 * 1024 * 1024, 4)  # 5 ficheiros com o atual
    h.maxBytes = 300
    for i in range(60):
        logs.log.info("linha %d", i)
    nomes = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert nomes == ["articlab.log"] + [f"articlab.log.{i}" for i in range(1, 5)]
    assert "linha 59" in registo()


def test_ficheiro_preso_por_outro_programa_nao_perde_linhas(tmp_path, registo, monkeypatch):
    def preso(*a):
        raise PermissionError("em uso")
    monkeypatch.setattr(logs.os, "replace", preso)
    registo.handler.maxBytes = 100
    for i in range(10):
        logs.log.info("linha %d", i)
    assert registo().count("linha") == 10
    assert [p.name for p in (tmp_path / "logs").iterdir()] == ["articlab.log"]


def test_sem_poder_escrever_o_programa_segue(tmp_path, registo, monkeypatch):
    (tmp_path / "ocupado").write_text("sou um ficheiro")
    assert logs.configurar(tmp_path / "ocupado") is None
    h = registo.handler

    def disco_cheio(*a):
        raise OSError("disco cheio")
    monkeypatch.setattr(h, "format", disco_cheio)
    logs.log.error("perde-se, mas não rebenta")


def test_das_bibliotecas_so_passam_avisos(registo):
    logging.getLogger("httpx").info("HTTP Request: GET https://loja.pt/?q=tubo")
    logging.getLogger("httpx").warning("aviso")
    assert "loja.pt" not in registo() and "aviso" in registo()


# ---------------------------------------------------------------------- chaves
@pytest.mark.parametrize("chave", CHAVES)
def test_chaves_mascaradas_em_todo_o_lado(registo, chave):
    logs.log.info("texto %s", chave)
    try:
        raise ValueError(f"falhou com {chave}")
    except ValueError:
        logs.log.error("erro", exc_info=True)
    # cortado a 80 caracteres a meio da chave: não pode sobrar o início
    logs.RegistoMetricas().pesquisa(MetricaPesquisa("i", "low", "x" * 60 + " " + chave))
    t = registo()
    assert chave not in t and chave[:12] not in t and t.count(logs.OCULTO) >= 3


@pytest.mark.parametrize("texto", ["Authorization: Bearer segredo123", "{'x-api-key': 'segredo123'}", "X-Sync-Sig=segredo123",
                                   "https://a.pt/?key=segredo123&q=1", 'token = "segredo123"', "bearer segredo123"])
def test_campos_de_autorizacao_mascarados(texto):
    assert "segredo123" not in logs.mascarar(texto)


def test_a_mascara_nao_estraga_materiais_nem_referencias():
    for t in ("disjuntor 1P 16A curva C 5SY4116-7", "H07V-K 3G2,5 mm2", "gemini-3.5-flash-lite", "PUN-12X2-BL",
              "motor id=3f9a1b2c modelo=claude-opus-5-5 tin=5120 tout=310"):
        assert logs.mascarar(t) == t


# ---------------------------------------------------------------------- exceções
@pytest.fixture
def ganchos(monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    monkeypatch.setattr(threading, "excepthook", lambda a: None)
    logs.apanhar_excecoes()


def test_excecao_nao_tratada_registada(registo, ganchos):
    try:
        raise RuntimeError("rebentou " + "y" * 500)
    except RuntimeError:
        sys.excepthook(*sys.exc_info())
    t = registo()
    assert "CRITICAL exceção não tratada" in t and "RuntimeError: rebentou" in t and "test_logs.py" in t
    assert "y" * 200 not in t  # mensagem cortada


def test_excecao_numa_thread_registada(registo, ganchos):
    def mau():
        raise KeyError("na thread")
    t = threading.Thread(target=mau, name="leitura")
    t.start()
    t.join()
    assert "na thread leitura" in registo() and "KeyError" in registo()


def test_excecoes_do_qt_registadas(tmp_path):
    """Numa QThread, num clique e no Worker. Em subprocesso: o Qt usa o excepthook verdadeiro."""
    codigo = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QThread, QTimer
from app.infra import logs
from app.ui.worker import Worker
logs.configurar(Path(sys.argv[1])); logs.apanhar_excecoes()
app = QCoreApplication([])
class T(QThread):
    def run(self): raise RuntimeError("numa QThread")
def clique(): raise RuntimeError("num clique")
def tarefa(w): raise RuntimeError("no Worker")
t, w = T(), Worker(tarefa)
QTimer.singleShot(0, clique); t.start(); w.start()
QTimer.singleShot(500, app.quit); app.exec(); t.wait(); w.wait()
"""
    r = subprocess.run([sys.executable, "-B", "-c", codigo, str(tmp_path)], cwd=RAIZ, capture_output=True, text=True,
                       timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    t = (tmp_path / "articlab.log").read_text(encoding="utf-8")
    for onde in ("numa QThread", "num clique", "no Worker"):
        assert f"RuntimeError: {onde}" in t, r.stderr


def test_mensagens_dos_motores_nao_se_registam(registo):
    mensagem = " ".join(["texto do pedido", "repetido"])  # montada: o rasto mostra as linhas do código
    try:
        try:
            raise ValueError("causa")
        except ValueError as e:
            raise LLMError(mensagem) from e
    except LLMError:
        logs.log.error("falhou", exc_info=True)
    assert mensagem not in registo() and "LLMError" in registo() and "ValueError: causa" in registo()


# ---------------------------------------------------------------------- linha resumo
def test_resumo_da_pesquisa(registo, store, project):
    r = pesquisador(store, project).search_item(Engine(FakeProvider(cost=0.01)), "tubo pneumático\n1/2 " + "z" * 100)
    (l,) = linhas(registo(), "pesquisa")
    assert list(l) == ["id", "nivel", "material", "total", "motor", "web", "modelo", "fallback", "falhou", "tin", "tout",
                       "custo", "fontes", "resultado"]
    assert re.fullmatch(r"[0-9a-f]{8}", l["id"]) and l["nivel"] == "medium"
    assert l["material"].startswith("tubo pneumático 1/2 zz") and len(l["material"]) == 80
    assert (l["tin"], l["tout"], l["custo"]) == ("200", "100", "0.020000")  # 2 pedidos ao motor
    assert l["modelo"] == r.modelo and l["fallback"] == "não" and int(l["fontes"]) > 0
    assert l["resultado"] == r.resultados[0]["confianca"].split()[0]
    total, motor, web = (float(l[k][:-1]) for k in ("total", "motor", "web"))
    assert abs(total - motor - web) <= 0.02
    assert "3,20" not in registo() and "Tubo PU" not in registo()  # nem respostas nem páginas


def test_resumo_com_o_outro_motor_e_com_falha(registo, store, project):
    s = pesquisador(store, project, "low")
    s.search_item(Engine(FakeProvider(fail=True), FakeProvider("openai", "B"), fallback=True), "tubo 12 mm")
    s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm")
    s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm", recuperar=False)
    a, b, c = linhas(registo(), "pesquisa")
    assert a["fallback"] == "sim" and a["falhou"] == "não" and a["resultado"] != "erro"
    assert b["falhou"] == "sim" and b["resultado"] != "erro" and b["tin"] == "-"  # lido das páginas, sem motor
    assert c["falhou"] == "sim" and c["resultado"] == "erro"
    assert len({a["id"], b["id"], c["id"]}) == 3


def test_resumo_sem_motor_da_base_local_e_de_uma_excecao(registo, store, project, monkeypatch):
    s = pesquisador(store, project)
    s.search_without_engine("tubo pneumático 12 mm")
    store.db(project.id).save_reference({"referencia": "ABC-123", "descricao": "tubo azul"})
    s.search_item(Engine(FakeProvider()), "ABC-123")
    monkeypatch.setattr(s, "local_candidates", lambda p: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        s.search_without_engine("tubo")
    sem, local, erro = linhas(registo(), "pesquisa")
    assert sem["modelo"] == "-" and sem["motor"] == "0.00s"
    assert local["modelo"] == "-" and local["resultado"] == "exato" and local["fontes"] == "1"
    assert erro["resultado"] == "erro"


# ---------------------------------------------------------------------- pedidos aos motores
def compat(responder, **cfg):
    return OpenAICompatProvider(OpenAIConfig(nome="X", base_url="https://x.pt/v1", modelo="principal", **cfg), "segredo-1",
                                transport=httpx.MockTransport(responder), metricas=logs.RegistoMetricas())


def test_uma_linha_por_tentativa_com_o_id_da_pesquisa(registo, monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_COM_RESERVA_S", (0.0,))
    monkeypatch.setattr(oc, "_CHEIO", {})

    def responder(req):
        if b"principal" in req.content:
            return httpx.Response(503, text="corpo do erro")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": "resposta secreta"}'}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    with logs.RegistoMetricas().em_pesquisa() as pid:
        compat(responder, modelo_reserva="reserva").complete_json("s", "pedido secreto", {})
    ls = linhas(registo(), "motor")
    assert [(l["modelo"], l["erro"], l["http"], l["tin"], l["tout"]) for l in ls] == [
        ("principal", "Sobrecarga", "503", "-", "-"), ("principal", "Sobrecarga", "503", "-", "-"),
        ("reserva", "-", "200", "7", "3")]
    assert {l["id"] for l in ls} == {pid}
    for x in ("secret", "corpo do erro", "segredo-1"):
        assert x not in registo()


def test_falta_de_ligacao_e_resposta_ilegivel(registo):
    def sem_rede(req):
        raise httpx.ConnectError("sem rede")
    with pytest.raises(LLMError):
        compat(sem_rede).complete_json("s", "u", {})
    with pytest.raises(LLMError):
        compat(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "conversa"}}]})).complete_json(
            "s", "u", {})
    a, b = linhas(registo(), "motor")
    assert (a["erro"], a["http"]) == ("ConnectError", "-") and b["http"] == "200"
    assert "não traz o JSON pedido" in registo() and "conversa" not in registo()


def claude(criar):
    api = SimpleNamespace(messages=SimpleNamespace(create=criar))
    return ClaudeProvider(ClaudeConfig(modelo="claude-x"), None, client=api, metricas=logs.RegistoMetricas())


def test_pedidos_ao_claude(registo):
    import anthropic

    def resposta(texto, paragem="end_turn"):
        return SimpleNamespace(stop_reason=paragem, model="claude-x", content=[SimpleNamespace(type="text", text=texto)],
                               usage=SimpleNamespace(input_tokens=11, output_tokens=4))

    def limite(**k):
        raise anthropic.RateLimitError("detalhe", body=None, response=httpx.Response(
            429, request=httpx.Request("POST", "https://x.pt")))
    claude(lambda **k: resposta('{"ok": 1}')).complete_json("s", "u", {})
    for criar in (limite, lambda **k: resposta("", "refusal"), lambda **k: resposta("conversa")):
        with pytest.raises(LLMError):
            claude(criar).complete_json("s", "u", {})
    assert [(l["erro"], l["http"], l["tin"]) for l in linhas(registo(), "motor")] == [
        ("-", "200", "11"), ("RateLimitError", "429", "-"), ("refusal", "200", "11"), ("RespostaIlegivel", "200", "11")]


def test_sem_chave_nao_conta_como_pedido(registo):
    with pytest.raises(LLMError):
        ClaudeProvider(ClaudeConfig(), None, metricas=logs.RegistoMetricas()).complete_json("s", "u", {})
    assert linhas(registo(), "motor") == []


def test_main_configura_o_registo_antes_da_janela_e_so_na_primeira():
    txt = (RAIZ / "main.py").read_text(encoding="utf-8")
    assert txt.index("instancia.arrancar()") < txt.index("logs.configurar(") < txt.index("from app.ui import theme")
    assert "logs.apanhar_excecoes()" in txt
