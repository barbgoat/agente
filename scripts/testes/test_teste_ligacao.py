"""Definições: "Testar ligação" e "Testar site" não prendem a janela; e o arranque não carrega o SDK do Claude (Qt
offscreen)."""
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

from app.dominio.modelos import Site  # noqa: E402
from app.infra.config import ClaudeConfig, Config  # noqa: E402
from app.dominio.portas import LLMError, LLMResult  # noqa: E402
from app.llm.claude import ClaudeProvider  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402

from .fakes import fake_site_transport, make_cfg  # noqa: E402
from main import definicoes  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class MotorLento:
    """Só responde quando o teste mandar."""
    nome = "Google Gemini"

    def __init__(self, resposta):
        self.resposta, self.responder, self.acabou = resposta, threading.Event(), threading.Event()

    def complete_json(self, *a, **k):
        self.responder.wait(10)
        self.acabou.set()
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


def ate(condicao, limite_s=5.0) -> bool:
    fim = time.monotonic() + limite_s
    while not condicao() and time.monotonic() < fim:
        QApplication.processEvents()
        time.sleep(0.01)
    return condicao()


@pytest.fixture
def testar(qapp, monkeypatch):
    """Abre as Definições e carrega em "Testar ligação" do Gemini: devolve (definições, botão, motor, mensagens)."""
    abertos = []

    def carregar(resposta=LLMResult({"ok": True}, "openai", "gemini-3.8-flash", 63.7)):
        motor, mensagens = MotorLento(resposta), []
        for tipo in ("information", "warning"):
            monkeypatch.setattr(QMessageBox, tipo, lambda pai, titulo, texto, t=tipo: mensagens.append((t, texto)))
        serv = definicoes(Config())
        serv.lig = replace(serv.lig, novo_motor=lambda cfg, m: motor)
        d = SettingsDialog(serv)
        d.show()
        botao = [b for b in d.findChildren(QPushButton) if b.text() == "Testar ligação"][1]
        inicio = time.monotonic()
        botao.click()
        assert time.monotonic() - inicio < 1  # não ficou à espera da resposta
        abertos.append((d, motor))
        return d, botao, motor, mensagens

    yield carregar
    for d, motor in abertos:
        motor.responder.set()
        d.close()
        d.deleteLater()
    QApplication.processEvents()


def test_a_janela_continua_viva_enquanto_o_servico_nao_responde(testar):
    d, botao, motor, mensagens = testar()
    assert not botao.isEnabled()
    assert ate(lambda: botao.text() == "A testar… 1 s")  # os segundos avançam: a janela está a processar eventos
    d.o_model.setText("outro-modelo")  # e pode-se continuar a editar
    assert not mensagens
    motor.responder.set()
    assert ate(lambda: mensagens)
    assert mensagens == [("information", "Google Gemini respondeu em 63.7 s (gemini-3.8-flash).")]
    assert botao.isEnabled() and botao.text() == "Testar ligação"


@pytest.mark.parametrize("erro, texto", [
    (LLMError("Google Gemini: chave da API inválida ou revogada."),
     "Falhou: Google Gemini: chave da API inválida ou revogada."),
    (RuntimeError("inesperado"), "Falhou: RuntimeError: inesperado"),
])
def test_falha_mostra_o_erro_e_liberta_o_botao(testar, erro, texto):
    _, botao, motor, mensagens = testar(erro)
    motor.responder.set()
    assert ate(lambda: mensagens)
    assert mensagens == [("warning", texto)]
    assert botao.isEnabled() and botao.text() == "Testar ligação"


def test_fechar_as_definicoes_abandona_o_teste(testar):
    d, _, motor, mensagens = testar()
    d.reject()
    motor.responder.set()
    assert motor.acabou.wait(5)
    assert not ate(lambda: mensagens, 0.6)  # nenhuma mensagem aparece depois de fechar


# ---------------------------------------------------------------- testar site
class SiteLento:
    """Faz de WebSearcher: só responde quando o teste mandar."""
    def __init__(self, resposta):
        self.resposta, self.responder, self.fechado = resposta, threading.Event(), threading.Event()

    def test_site(self, site):
        self.responder.wait(10)
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return f"{self.resposta} {site.domain}"

    def close(self):
        self.fechado.set()


@pytest.fixture
def sites(qapp):
    """Abre as Definições com dois sites, o 2.º escolhido, e carrega em "Testar site selecionado"."""
    abertos = []

    def carregar(web):
        serv = definicoes(Config(sites=[Site("a.pt"), *make_cfg().sites]))
        serv.lig = replace(serv.lig, novo_leitor=web if callable(web) else lambda cfg: web)
        d = SettingsDialog(serv, aba=1)
        d.show()
        d.sites.setCurrentCell(1, 0)
        botao = next(b for b in d.findChildren(QPushButton) if b.text() == "Testar site selecionado")
        inicio = time.monotonic()
        botao.click()
        assert time.monotonic() - inicio < 1  # não ficou à espera do site
        abertos.append((d, web))
        return d, botao

    yield carregar
    for d, web in abertos:
        if isinstance(web, SiteLento):
            web.responder.set()
        d.close()
        d.deleteLater()
    QApplication.processEvents()


def estados(d) -> dict:
    return {d.sites.item(i, 0).text(): d.sites.item(i, 2).text() for i in range(d.sites.rowCount())}


def test_site_lento_nao_prende_a_janela(sites):
    web = SiteLento("OK:")
    d, botao = sites(web)
    assert not botao.isEnabled()
    assert ate(lambda: botao.text() == "A testar… 1 s")
    assert estados(d) == {"a.pt": "", "fornecedor1.pt": "A testar…"}  # vê-se qual está a ser testado
    web.responder.set()
    assert ate(botao.isEnabled)
    assert botao.text() == "Testar site selecionado"
    assert estados(d) == {"a.pt": "", "fornecedor1.pt": "OK: fornecedor1.pt"}
    assert web.fechado.is_set()


def test_site_com_a_pesquisa_verdadeira(sites):
    """O WebSearcher verdadeiro (com um site simulado) também funciona fora da janela."""
    d, botao = sites(lambda cfg: WebSearcher(cfg, transport=fake_site_transport()))
    assert ate(botao.isEnabled)
    # a loja simulada só tem tubos, e o teste pergunta por "disjuntor"
    assert estados(d)["fornecedor1.pt"].startswith("Atenção: a pesquisa responde mas sem produtos para 'disjuntor'")


def test_lista_alterada_durante_o_teste_do_site(sites):
    web = SiteLento("OK:")
    d, botao = sites(web)
    d.sites.removeRow(0)  # o site em teste passou a ser a 1.ª linha
    d._add_site("novo.pt", "")
    web.responder.set()
    assert ate(botao.isEnabled)
    assert estados(d) == {"fornecedor1.pt": "OK: fornecedor1.pt", "novo.pt": ""}


def test_site_removido_durante_o_teste(sites):
    web = SiteLento("OK:")
    d, botao = sites(web)
    d.sites.removeRow(1)
    web.responder.set()
    assert ate(botao.isEnabled)
    assert estados(d) == {"a.pt": ""}


def test_erro_inesperado_no_site_aparece_no_estado(sites):
    web = SiteLento(RuntimeError("inesperado"))
    d, botao = sites(web)
    web.responder.set()
    assert ate(botao.isEnabled)
    assert estados(d)["fornecedor1.pt"] == "Falhou: RuntimeError: inesperado"
    assert web.fechado.is_set()


# ---------------------------------------------------------------- arranque e motor Claude
def test_arranque_nao_carrega_o_sdk_do_claude():
    """Era quase todo o tempo de arranque, mesmo com outro motor escolhido. Sem chave, também não é preciso."""
    codigo = ("import sys; import app.ui.main_window; from app.infra.config import Config; "
              "from app.llm.motor import make_provider; make_provider(Config(), 'claude', api_key='k'); sys.exit('anthropic' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, timeout=60).returncode == 0


def test_claude_sem_chave_continua_a_explicar_o_que_falta():
    with pytest.raises(LLMError, match="falta a chave"):
        ClaudeProvider(ClaudeConfig(), None).complete_json("s", "u", {})
