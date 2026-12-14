"""Teste da interface (Qt offscreen) com motores e sites simulados."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.llm.motor import Engine  # noqa: E402
from app.servicos.pesquisa import Searcher  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.project_view import ProjectView  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402

from .fakes import FakeProvider, fake_site_transport, make_cfg  # noqa: E402
from main import definicoes, ligacoes, nova_janela  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def wait(view, timeout=15):
    end = time.time() + timeout
    while view.worker and view.worker.isRunning() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.02)
    for _ in range(20):
        QApplication.processEvents()


@pytest.fixture
def win(qapp, store, monkeypatch):
    cfg = make_cfg()
    claude, other = FakeProvider("claude", "Claude"), FakeProvider("openai", "OpenRouter", vision=False, extraction={
        "resultados": [{"referencia": "não encontrado", "fonte": 0, "confianca": "não encontrado",
                        "duvida": "Não encontro."}]})
    monkeypatch.setattr(MainWindow, "current_engine",
                        lambda self: Engine(claude if self.engine_box.currentData() == "claude" else other))
    monkeypatch.setattr(MainWindow, "all_engines", lambda self: [Engine(claude), Engine(other)])
    monkeypatch.setattr(ProjectView, "_searcher", lambda self, wk: Searcher(
        self.cfg, self.store, self.project.id, ligacoes(), web=WebSearcher(self.cfg, transport=fake_site_transport()),
        progress=wk.progress.emit))
    w = nova_janela(cfg, store)
    p = store.create("Obra UI")
    w.reload_projects(p.id)
    yield w
    w.close()


def test_full_flow(win, store, tmp_path):
    v = win.views[win.plist.currentItem().data(Qt.UserRole)]
    assert win.engine_box.count() == 2  # seletor de motor visível com os dois motores
    assert not v.btn_photo.isEnabled()  # foto só depois de uma pesquisa falhar

    v.input.setText("10 x tubo pneumático 12 mm")
    v.send()
    wait(v)
    assert v.t_main.rows and v.t_main.rows[0]["referencia"] == "PUN-12X2-BL"
    assert v.t_main.rows[0]["quantidade"] == 10
    assert "PUN-12X2-BL" in v.chat.toPlainText()

    # validação individual: marcar a checkbox e gravar
    v.t_main.table.item(0, 0).setCheckState(Qt.Checked)
    v.validate_checked()
    assert v.db.references()[0]["referencia"] == "PUN-12X2-BL"
    assert v.t_main.rows[0]["_estado"] == "validado"

    # filtros
    v.t_main.f_text.setText("inexistente")
    assert v.t_main.visible_rows() == []
    v.t_main.f_text.setText("")

    # rascunhos: item validado sem preço? (tem preço) -> nenhum rascunho
    v.db.update_reference(v.db.references()[0]["id"], preco=None)
    v.generate_drafts()
    assert v.req_list.count() == 1 and "PUN-12X2-BL" in v.req_text.toPlainText()

    # modo comparação: duas tabelas lado a lado
    v.chk_compare.setChecked(True)
    v.input.setText("tubo 8 mm")
    v.send()
    wait(v)
    assert not v.t_cmp.isHidden() and v.t_cmp.rows
    assert "OpenRouter" in v.t_cmp.header.text() or "openai" in v.t_cmp.header.text().lower() or "USD" in v.t_cmp.header.text()
    v._refresh_comp()
    assert v.comp_table.rowCount() == 2 and v.stats_table.rowCount() == 2

    # exportação
    from app.servicos.exportacao import export
    out = tmp_path / "r.xlsx"
    export(v.t_main.visible_rows(), out)
    assert out.exists()


def test_photo_button_only_after_failure_and_with_vision(win):
    v = win.views[win.plist.currentItem().data(Qt.UserRole)]
    win.engine_box.setCurrentIndex(1)  # motor sem visão, que não encontra nada
    v.input.setText("peça rara xyz")
    v.send()
    wait(v)
    assert v.last_failed is not None
    assert not v.btn_photo.isEnabled() and "não suporta imagens" in v.btn_photo.toolTip()
    win.engine_box.setCurrentIndex(0)  # Claude (com visão)
    assert v.btn_photo.isEnabled()


def test_qt_texts_in_european_portuguese(qapp):
    from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

    from app.ui.theme import _PtPt
    base = QTranslator()
    assert base.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.TranslationsPath))
    tr = _PtPt(base)
    qapp.installTranslator(tr)
    try:
        assert QCoreApplication.translate("QLineEdit", "Delete") == "Eliminar"   # pt_BR diria "Excluir"
        assert QCoreApplication.translate("QPlatformTheme", "Save") == "Guardar"  # pt_BR diria "Salvar"
        assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Sim"
        # sem tradução: tem de ficar o texto original, nunca vazio
        assert QCoreApplication.translate("Qualquer", "Texto sem tradução") == "Texto sem tradução"
    finally:
        qapp.removeTranslator(tr)


def test_search_without_engine_uses_local_db_and_sites(win, monkeypatch):
    v = win.views[win.plist.currentItem().data(Qt.UserRole)]
    monkeypatch.setattr(MainWindow, "current_engine", lambda self: None)
    monkeypatch.setattr(MainWindow, "missing_engines", lambda self: "Claude: falta a chave da API")
    v.db.save_reference({"referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt",
                         "descricao": "Tubo pneumático PU 12 mm azul", "validado": 1})
    v.input.setText("tubo pneumático PU 12 mm azul")
    v.send()
    wait(v)
    txt = v.chat.toPlainText()
    assert "Nenhum motor pronto (Claude: falta a chave da API)" in txt and "confirme" in txt
    assert v.t_main.rows[-1]["referencia"] == "PUN-12X2-BL"  # a base local funciona sem chaves
    v.input.setText("XYZ-999 inexistente")
    v.send()
    wait(v)
    assert v.t_main.rows[-1]["referencia"] == "não encontrado"
    assert not v.btn_photo.isEnabled() and "motor com chave" in v.btn_photo.toolTip()


def test_gemini_preset_fills_free_model(qapp):
    from app.infra.config import Config
    from app.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(definicoes(Config()))
    d.o_preset.setCurrentText("Google Gemini (gratuito)")
    assert d.o_url.text().startswith("https://generativelanguage.googleapis.com/")
    assert d.o_model.text() == "gemini-3.8-flash" and d.o_vision.isChecked()
    assert d.o_reserva.text() == "gemini-3.5-flash-lite"
    assert d.o_pin.value() == 0 and d.o_pout.value() == 0
    assert "aistudio.google.com/apikey" in d.o_dica.text() and not d.o_dica.isHidden()
    d.o_preset.setCurrentText("Groq")  # as outras predefinições não mexem no modelo
    assert d.o_model.text() == "gemini-3.8-flash" and d.o_dica.isHidden()
    d.deleteLater()


def test_settings_pages_scroll_and_fit_screen(qapp):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QScrollArea, QTabWidget
    from app.infra.config import Config
    from app.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(definicoes(Config()))
    tabs = d.findChild(QTabWidget)
    assert all(isinstance(tabs.widget(i), QScrollArea) for i in range(tabs.count()))
    assert d.height() <= QGuiApplication.primaryScreen().availableGeometry().height()
    d.deleteLater()


def test_guided_search_sends_composed_items(win, monkeypatch):
    v = win.views[win.plist.currentItem().data(Qt.UserRole)]
    enviados = []
    monkeypatch.setattr(v, "search", lambda itens: enviados.append(itens))
    assert v.chk_guiada.isChecked() and v.guiado.isVisibleTo(v)
    v.guiado.escolher_familia("Disjuntor")
    v.guiado.caixa("Corrente", "16A").setChecked(True)
    v.guiado.caixa("Corrente", "20A").setChecked(True)
    assert v.btn_send.text().strip() == "Pesquisar (2)"
    v.input.setText("10 x Hager")
    v.send()
    assert enviados == [[{"descricao": "disjuntor 16A Hager", "quantidade": 10.0},
                         {"descricao": "disjuntor 20A Hager", "quantidade": 10.0}]]
    v.chk_guiada.setChecked(False)  # desligada: volta ao texto livre
    assert not v.guiado.isVisibleTo(v) and v.btn_send.text().strip() == "Pesquisar"
    v.input.setText("tomada schuko")
    v.send()
    assert enviados[-1] == [{"descricao": "tomada schuko", "quantidade": None}]
