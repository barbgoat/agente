"""Uma só janela do programa: abrir outra vez mostra a que já está aberta (Qt offscreen, pastas temporárias)."""
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from app.infra.config import Config  # noqa: E402
from app.ui.instancia import InstanciaUnica  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402
from main import ligacoes  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def abrir(qapp, tmp_path):
    """Fábrica de arranques do programa nesta pasta."""
    criadas = []

    def criar(pasta=tmp_path):
        criadas.append(InstanciaUnica(pasta))
        return criadas[-1]

    yield criar
    for i in criadas:
        i.libertar()


@pytest.fixture
def janela(qapp, store):
    w = MainWindow(Config(), store, ligacoes())
    w.abrir()
    yield w
    w.close()
    w.deleteLater()
    QApplication.processEvents()


def segundo_clique(pasta, durante=lambda s: None) -> bool:
    """Outro arranque ao mesmo tempo, noutro processo (como no atalho), com a janela aberta a trabalhar.
    durante(segundos) corre desde que o outro processo tenta abrir. Devolve o que o arrancar() deu: a espera
    dele (60 s) é maior do que o limite deste teste, por isso nunca abre só por ter desistido de esperar."""
    codigo = ("import sys; from pathlib import Path; from PySide6.QtCore import QCoreApplication; "
              "a = QCoreApplication([]); from app.ui.instancia import InstanciaUnica; "
              "i = InstanciaUnica(Path(sys.argv[1])); print('pronto', flush=True); "
              "r = i.arrancar(60); i.libertar(); sys.exit(10 if r else 20)")
    p = subprocess.Popen([sys.executable, "-c", codigo, str(pasta)], cwd=RAIZ, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "pronto"
    inicio = time.monotonic()
    while p.poll() is None and time.monotonic() - inicio < 20:
        durante(time.monotonic() - inicio)
        QApplication.processEvents()
        time.sleep(0.005)
    if p.poll() is None:
        p.kill()
    p.stdout.close()
    assert p.wait() in (10, 20), f"o segundo arranque falhou ou ficou à espera (código {p.returncode})"
    return p.returncode == 10


def test_segundo_clique_mostra_a_janela_minimizada(abrir, janela, tmp_path):
    primeira = abrir()
    assert primeira.arrancar()
    primeira.atender(janela.trazer_para_a_frente)
    janela.showMinimized()
    QApplication.processEvents()
    assert janela.isMinimized()
    assert segundo_clique(tmp_path) is False  # não abre outra
    assert not janela.isMinimized() and janela.isMaximized()  # volta como estava
    assert segundo_clique(tmp_path) is False  # e continua a responder


def test_ecra_inteiro_mantem_se(janela):
    janela.alternar_ecra_inteiro()
    assert janela.trazer_para_a_frente()
    assert janela.isFullScreen()


def test_com_as_definicoes_abertas_ativa_as_definicoes(janela):
    d = SettingsDialog(janela.cfg, janela)
    d.setModal(True)
    d.show()
    QApplication.processEvents()
    assert janela.trazer_para_a_frente()
    QApplication.processEvents()
    assert QApplication.activeWindow() is d
    d.close()


def test_com_uma_caixa_do_windows_aberta_ativa_a_janela(janela):
    """Escolher ficheiros abre uma caixa do Windows; a do Qt existe mas é invisível: ativá-la levava o teclado
    para uma janela que não se vê."""
    class Caixa(QDialog):
        ativada = False

        def activateWindow(self):
            self.ativada = True

    d = Caixa(janela)
    d.setAttribute(Qt.WA_DontShowOnScreen)  # é assim que o Qt a marca
    d.setModal(True)
    d.show()
    QApplication.processEvents()
    assert QApplication.activeModalWidget() is d
    assert janela.trazer_para_a_frente()
    assert not d.ativada
    d.close()


def test_clique_enquanto_ainda_esta_a_abrir_espera_pela_janela(abrir, janela, tmp_path):
    primeira = abrir()
    assert primeira.arrancar()
    atendeu = []

    def pronta(segundos):
        if segundos > 1.5 and not atendeu:
            atendeu.append(segundos)
            primeira.atender(janela.trazer_para_a_frente)

    assert segundo_clique(tmp_path, pronta) is False
    assert atendeu


def test_clique_com_a_janela_ocupada_espera_que_acabe(abrir, janela, tmp_path):
    """A janela pode ficar uns segundos sem responder: o clique espera e não abre outra."""
    primeira = abrir()
    assert primeira.arrancar()
    primeira.atender(janela.trazer_para_a_frente)
    ocupada = iter([3.0])
    assert segundo_clique(tmp_path, lambda seg: time.sleep(next(ocupada, 0))) is False


def test_clique_enquanto_esta_a_fechar_abre_uma_janela_nova(abrir, janela, tmp_path):
    primeira = abrir()
    assert primeira.arrancar()
    primeira.atender(janela.trazer_para_a_frente)
    janela.close()
    assert janela.trazer_para_a_frente() is False  # a janela fechada não volta a aparecer
    assert segundo_clique(tmp_path, lambda seg: primeira.libertar() if seg > 0.5 else None) is True
    assert not janela.isVisible()


@pytest.mark.parametrize("com_janela", [True, False])
def test_programa_preso_nao_impede_de_abrir(abrir, com_janela):
    """Preso a arrancar ou com a janela bloqueada: ao fim da espera, o clique no atalho abre outra."""
    primeira = abrir()
    assert primeira.arrancar()
    if com_janela:
        primeira.atender(lambda: True)  # sem processar eventos, nunca responde
    inicio = time.monotonic()
    assert abrir().arrancar(espera_s=0.6) is True
    assert 0.6 <= time.monotonic() - inicio < 5


@pytest.mark.parametrize("com_janela", [True, False])
def test_fechar_a_forca_abre_logo_outra(abrir, tmp_path, com_janela):
    """O processo acabou sem largar o cadeado (falha, ou janela bloqueada fechada pelo Windows) com um clique já à
    espera: esse clique abre a janela nova assim que o outro acaba, sem esperar pelo limite."""
    codigo = ("import os, sys, time; from pathlib import Path; from PySide6.QtCore import QCoreApplication; "
              "a = QCoreApplication([]); from app.ui.instancia import InstanciaUnica; "
              "i = InstanciaUnica(Path(sys.argv[1])); assert i.arrancar(); "
              "sys.argv[2] == 'True' and i.atender(lambda: True); print('pronto', flush=True); "
              "time.sleep(1.5); os._exit(7)")  # bloqueado: nunca processa eventos
    p = subprocess.Popen([sys.executable, "-c", codigo, str(tmp_path), str(com_janela)], cwd=RAIZ,
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "pronto"
    inicio = time.monotonic()
    assert abrir().arrancar(espera_s=30) is True
    assert 1 < time.monotonic() - inicio < 10
    p.stdout.close()
    assert p.wait(10) == 7


def test_pastas_diferentes_sao_programas_diferentes(abrir, tmp_path):
    assert abrir(tmp_path / "a").arrancar() and abrir(tmp_path / "b").arrancar()


def test_main_verifica_antes_de_carregar_a_interface():
    """A interface demora segundos a carregar: é nesse tempo que se volta a clicar no atalho."""
    txt = (RAIZ / "main.py").read_text(encoding="utf-8")
    assert txt.index("instancia.arrancar()") < txt.index("import MainWindow")
    assert txt.index("w.abrir()") < txt.index("instancia.atender(w.trazer_para_a_frente)") < txt.index("app.exec()")
