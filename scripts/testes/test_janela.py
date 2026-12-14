"""Janela principal: abre maximizada, F11 (ecrã inteiro), menus no topo à esquerda e nada esmagado em ecrãs
de portátil (Qt offscreen)."""
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLineEdit, QToolButton, QWidget  # noqa: E402

from app.infra.config import Config  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402
from main import ligacoes  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
# altura útil de uma janela maximizada: portátil 1366x768 e 1920x1080 a 125% (sem barra de tarefas nem título)
PORTATIL_768 = (1366, 689)
PORTATIL_1080_125 = (1536, 785)
ECRA_1080 = (1920, 1009)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def processar(n: int = 40) -> None:
    for _ in range(n):
        QApplication.processEvents()


@pytest.fixture
def janela(qapp, store):
    """Fábrica: janela com um projeto aberto, já mostrada com o tamanho pedido (como uma janela maximizada,
    que não pode crescer para lá do ecrã)."""
    abertas = []

    def criar(tamanho=None, com_projeto=True):
        w = MainWindow(Config(), store, ligacoes())
        if com_projeto:
            p = store.create(f"Obra {len(abertas) + 1}")
            w.reload_projects(p.id)
        if tamanho:
            w.setFixedSize(*tamanho)
            w.show()
            processar()
        abertas.append(w)
        return w

    yield criar
    for w in abertas:
        w.close()
        w.deleteLater()
    processar(5)


def acao(w: MainWindow, menu: str, texto: str):
    m = next(m for m in w.menus if m.title().replace("&", "") == menu)
    return next(a for a in m.actions() if a.text() == texto)


def esmagados(raiz: QWidget) -> list[str]:
    """Botões, caixas e campos visíveis com menos altura do que o mínimo que precisam para se lerem."""
    maus = []
    for c in raiz.findChildren(QWidget):
        if not isinstance(c, (QAbstractButton, QLineEdit, QComboBox)) or not c.isVisible():
            continue
        if isinstance(c, QToolButton) and isinstance(c.parent(), QLineEdit):
            continue  # a lupa dentro da caixa de texto é pequena de propósito
        if c.height() < c.minimumSizeHint().height():
            maus.append(f"{type(c).__name__} {getattr(c, 'text', lambda: '')()!r}: {c.height()} px")
    return maus


# ---------------------------------------------------------------- arranque e ecrã inteiro
def test_atalho_do_ambiente_de_trabalho_abre_maximizada(janela):
    assert "w.abrir()" in (RAIZ / "main.py").read_text(encoding="utf-8")  # o main.py usa o arranque maximizado
    w = janela()
    w.abrir()
    processar()
    assert w.isMaximized()


def test_f11_alterna_ecra_inteiro_e_volta_a_maximizada(janela):
    w = janela()
    w.abrir()
    processar()
    assert w.a_ecra.shortcut().toString() == "F11"
    w.a_ecra.trigger()
    processar()
    assert w.isFullScreen() and w.a_ecra.isChecked()
    assert "F11" in w.statusBar().currentMessage()  # diz como sair
    w.a_ecra.trigger()
    processar()
    assert not w.isFullScreen() and w.isMaximized() and not w.a_ecra.isChecked()


def test_em_janela_cabe_num_portatil_de_768(janela):
    """A altura mínima da janela tem de caber no ecrã: antes passava dos 1000 px e, maximizada, o Qt esmagava
    as linhas do painel guiado."""
    w = janela()
    w.vista().guiado.escolher_familia("Sensor indutivo")  # o material com mais linhas
    processar()
    assert w.minimumSizeHint().height() <= PORTATIL_768[1]


# ---------------------------------------------------------------- menus
def test_menus_no_topo_a_esquerda_como_no_vscode(janela):
    w = janela(PORTATIL_1080_125)
    assert [m.title().replace("&", "") for m in w.menus] == ["Ficheiro", "Pesquisa", "Resultados", "Ver",
                                                             "Definições", "Ajuda"]
    barra = w.barra_menus.mapTo(w, QPoint(0, 0))
    motor = w.engine_box.mapTo(w, QPoint(0, 0))
    assert barra.y() < 40 and barra.x() < 250  # em cima, à esquerda (logo a seguir ao logótipo)
    assert barra.x() + w.barra_menus.width() < motor.x()  # o motor fica à direita, na mesma linha
    for m in w.menus:  # Alt+letra abre cada menu
        assert "&" in m.title()


def test_textos_dos_menus_seguem_as_regras(janela):
    w = janela()
    textos = [m.title() for m in w.menus]
    for m in w.menus + [w.menu_motor]:
        textos += [a.text() for a in m.actions()] + [a.statusTip() for a in m.actions()]
    for t in textos:
        assert "—" not in t and not re.search(r"\b(IA|Agente)\b", t), t
        assert not any(0x2600 <= ord(c) <= 0x27BF or ord(c) >= 0x1F000 for c in t), t  # sem emojis


def test_definicoes_no_menu_abrem_a_pagina_certa(janela, monkeypatch):
    w = janela()
    abertas = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: abertas.append(self.tabs.currentIndex()) or 0)
    motores = acao(w, "Definições", "Motores…")
    assert motores.shortcut().toString() == "Ctrl+,"  # como no VS Code
    motores.trigger()
    acao(w, "Definições", "Sites permitidos…").trigger()
    acao(w, "Definições", "Rede local…").trigger()
    assert abertas == [0, 1, 2]


def test_motor_a_usar_no_menu(janela):
    w = janela()
    w._atualizar_menus()
    assert [a.text() for a in w.menu_motor.actions()] == [w.engine_name(m) for m in ("claude", "openai")]
    w.a_motores["openai"].trigger()
    assert w.engine_box.currentData() == "openai"
    w._atualizar_menus()
    assert w.a_motores["openai"].isChecked() and not w.a_motores["claude"].isChecked()


def test_menus_atuam_no_projeto_aberto(janela):
    w = janela()
    v = w.vista()
    assert v.chk_guiada.isChecked()
    w.a_guiada.trigger()  # Ctrl+G
    assert not v.chk_guiada.isChecked() and not v.guiado.isVisibleTo(v)
    w.a_guiada.trigger()
    assert v.chk_guiada.isChecked()
    acao(w, "Ver", "Base de dados").trigger()  # Ctrl+2
    assert v.tabs.currentIndex() == 1
    acao(w, "Pesquisa", "Nova pesquisa").trigger()  # Ctrl+F: volta à caixa de pesquisa
    assert v.tabs.currentIndex() == 0
    w.a_comparar.trigger()
    assert v.chk_compare.isChecked()
    w.a_lista.trigger()  # Ctrl+B: esconde e mostra a lista de projetos
    assert w.left.isHidden()
    w.a_lista.trigger()
    assert not w.left.isHidden()


def test_sem_projeto_as_acoes_do_projeto_ficam_inativas(janela):
    w = janela(com_projeto=False)
    w._atualizar_menus()
    assert w.vista() is None
    assert not acao(w, "Ficheiro", "Exportar resultados…").isEnabled()
    assert acao(w, "Ficheiro", "Novo projeto…").isEnabled()
    acao(w, "Ficheiro", "Exportar resultados…").trigger()  # desativada: não faz nada nem rebenta


def test_ajuda_lista_os_atalhos(janela):
    t = janela().texto_atalhos()
    for k in ("F11", "Ctrl+,", "Ctrl+G", "Ctrl+N", "Ctrl+B", "Enter"):
        assert k in t, k
    assert "Ecrã inteiro" in t and "—" not in t


# ---------------------------------------------------------------- nada esmagado com a janela maximizada
@pytest.mark.parametrize("tamanho", [PORTATIL_768, PORTATIL_1080_125, ECRA_1080])
def test_painel_guiado_nunca_fica_esmagado(janela, tamanho):
    w = janela(tamanho)
    v = w.vista()
    for fam in ("Sensor indutivo", "Disjuntor", "Tubo pneumático"):
        v.guiado.escolher_familia(fam)
        processar()
        assert esmagados(w) == [], (fam, esmagados(w))
        assert v.guiado.height() >= v.guiado.minimumSizeHint().height()
        # o material escolhido fica à vista (o painel desliza até ele quando não cabe tudo)
        chip = v.guiado.botoes[fam]
        topo = chip.mapTo(v.guiado_area.viewport(), QPoint(0, 0)).y()
        assert 0 <= topo and topo + chip.height() <= v.guiado_area.viewport().height(), fam


def test_ecra_grande_mostra_o_painel_inteiro(janela):
    w = janela(ECRA_1080)
    v = w.vista()
    v.guiado.escolher_familia("Disjuntor")
    processar()
    assert v.guiado_area.verticalScrollBar().maximum() == 0  # sem barra: cabe tudo
    v.divisor.focar_resultados()  # mesmo depois de pesquisar
    processar()
    assert v.guiado_area.verticalScrollBar().maximum() == 0


def test_pesquisar_da_altura_aos_resultados(janela, monkeypatch):
    w = janela(PORTATIL_1080_125)
    v = w.vista()
    monkeypatch.setattr(v, "_run", lambda *a, **k: None)  # só a disposição interessa aqui
    v.guiado.escolher_familia("Disjuntor")
    processar()
    cima, baixo = v.divisor.sizes()
    v.search([{"descricao": "disjuntor 16A", "quantidade": None}])
    processar()
    cima2, baixo2 = v.divisor.sizes()
    assert baixo2 > baixo and baixo2 >= 0.45 * (cima2 + baixo2) - 2
    assert esmagados(w) == []
