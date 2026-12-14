"""Definições: motores de IA (cloud), chaves, sites permitidos e sincronização."""
from __future__ import annotations

import copy
import logging
import threading
import time
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from ..dominio.modelos import MOTORES, Site
from ..dominio.dominios_web import normalize_domain
from ..dominio.portas import LLMError, LLMResult
from ..servicos.definicoes import ServicoDefinicoes
from .theme import DANGER, OK, WARN

log = logging.getLogger("articlab.ui")

CLAUDE_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"]
OPENAI_PRESETS = {
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Together": "https://api.together.xyz/v1",
    "Groq": "https://api.groq.com/openai/v1",
    "Ollama remoto": "http://SERVIDOR:11434/v1",
    "Google Gemini (gratuito)": "https://generativelanguage.googleapis.com/v1beta/openai/",
}
# o que cada predefinição preenche além do URL (as outras só mudam nome e URL)
OPENAI_PRESET_EXTRA = {
    "Google Gemini (gratuito)": {
        "nome": "Google Gemini", "modelo": "gemini-3.8-flash", "modelo_reserva": "gemini-3.5-flash-lite",
        "modelo_visao": "", "visao": True,
        "json_schema": True, "precos": (0.0, 0.0),
        "dica": "Chave gratuita em aistudio.google.com/apikey (conta Google, sem cartão). "
                "No plano gratuito há limite de pedidos por minuto e a Google pode usar o texto "
                "das pesquisas para melhorar os seus produtos.",
    },
}


class KeyField(QWidget):
    """Campo de chave: nunca mostra a chave guardada; grava encriptada."""

    def __init__(self, motor: str, definicoes: ServicoDefinicoes, parent=None):
        super().__init__(parent)
        self.definicoes = definicoes
        self.motor = motor
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        self.state = QLabel()
        b_save = QPushButton("Guardar", objectName="Primary")
        b_save.clicked.connect(self.save)
        b_del = QPushButton("Apagar")
        b_del.clicked.connect(self.delete)
        for w in (self.edit, b_save, b_del, self.state):
            lay.addWidget(w)
        self.refresh()

    def refresh(self) -> None:
        has = self.definicoes.tem_chave(self.motor)
        self.state.setText("Guardada (encriptada)" if has else "Sem chave")
        self.state.setObjectName("PillOk" if has else "PillWarn")
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        self.edit.setPlaceholderText("•••••••• (guardada)" if has else "colar chave da API")

    def save(self) -> None:
        if self.edit.text().strip():
            self.definicoes.guardar_chave(self.motor, self.edit.text())
            self.edit.clear()
            self.refresh()

    def delete(self) -> None:
        self.definicoes.apagar_chave(self.motor)
        self.refresh()


def _rolavel(w: QWidget) -> QScrollArea:
    """Envolve uma página numa área com barra de deslocamento vertical."""
    sa = QScrollArea()
    sa.setObjectName("Rolavel")
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.setStyleSheet("#Rolavel, #Rolavel > QWidget > QWidget { background: transparent; }")
    sa.setWidget(w)
    return sa


PAGINAS = ("Motores", "Sites permitidos", "Rede local")


class SettingsDialog(QDialog):
    def __init__(self, definicoes: ServicoDefinicoes, parent=None, aba: int = 0):
        super().__init__(parent)
        self.setWindowTitle("Definições")
        self.cfg = copy.deepcopy(definicoes.cfg)  # só se guarda ao aceitar
        self.definicoes = definicoes
        self.tabs = tabs = QTabWidget()
        # cada página desliza (roda do rato, barra à direita, Page Up/Down): nunca fica maior que o ecrã
        for construir, nome in zip((self._engines_tab, self._sites_tab, self._sync_tab), PAGINAS):
            tabs.addTab(_rolavel(construir()), nome)
        tabs.setCurrentIndex(aba)  # os menus da janela abrem logo a página pedida
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Guardar")
        bb.button(QDialogButtonBox.Save).setObjectName("Primary")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(bb)
        ecra = (parent.screen() if parent is not None else QGuiApplication.primaryScreen()).availableGeometry()
        self.resize(min(800, ecra.width() - 40), min(720, int(ecra.height() * 0.9)))

    # ------------------------------------------------------------------ motores
    def _engines_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QFormLayout()
        self.default = QComboBox()
        self.default.addItem("Claude", "claude")
        self.default.addItem("Compatível OpenAI", "openai")
        self.default.setCurrentIndex(MOTORES.index(self.cfg.motor_padrao))
        self.fallback = QCheckBox("Se o motor escolhido falhar, usar o outro (com aviso)")
        self.fallback.setChecked(self.cfg.fallback)
        top.addRow("Motor padrão:", self.default)
        top.addRow("", self.fallback)
        lay.addLayout(top)

        g1 = QGroupBox("Claude (API da Anthropic, pago por uso)")
        f1 = QFormLayout(g1)
        self.c_model = QComboBox()
        self.c_model.setEditable(True)
        self.c_model.addItems(CLAUDE_MODELS)
        self.c_model.setCurrentText(self.cfg.claude.modelo)
        self.c_pin, self.c_pout = self._price(self.cfg.claude.preco_input_mtok), self._price(self.cfg.claude.preco_output_mtok)
        f1.addRow("Modelo:", self.c_model)
        f1.addRow("Chave da API:", KeyField("claude", self.definicoes))
        f1.addRow("Preço USD / milhão tokens (entrada, saída):", self._pair(self.c_pin, self.c_pout))
        b = QPushButton("Testar ligação")
        b.clicked.connect(lambda: self._test("claude", b))
        f1.addRow("", b)
        lay.addWidget(g1)

        g2 = QGroupBox("API compatível com OpenAI (Gemini, OpenRouter, Together, Groq, Ollama remoto…)")
        f2 = QFormLayout(g2)
        self.o_preset = QComboBox()
        self.o_preset.addItems(["(personalizado)"] + list(OPENAI_PRESETS))
        self.o_preset.currentTextChanged.connect(self._preset)
        self.o_name = QLineEdit(self.cfg.openai.nome)
        self.o_url = QLineEdit(self.cfg.openai.base_url)
        self.o_model = QLineEdit(self.cfg.openai.modelo)
        self.o_reserva = QLineEdit(self.cfg.openai.modelo_reserva)
        self.o_reserva.setPlaceholderText("opcional: modelo rápido, para o nível LOW e se o principal falhar")
        self.o_vmodel = QLineEdit(self.cfg.openai.modelo_visao)
        self.o_vmodel.setPlaceholderText("opcional: modelo com visão, para fotos")
        self.o_vision = QCheckBox("O modelo principal aceita imagens")
        self.o_vision.setChecked(self.cfg.openai.visao)
        self.o_schema = QCheckBox("Endpoint suporta JSON schema (senão usa modo JSON simples)")
        self.o_schema.setChecked(self.cfg.openai.json_schema)
        self.o_pin, self.o_pout = self._price(self.cfg.openai.preco_input_mtok), self._price(self.cfg.openai.preco_output_mtok)
        self.o_dica = QLabel("")
        self.o_dica.setWordWrap(True)
        self.o_dica.setVisible(False)
        f2.addRow("Predefinição:", self.o_preset)
        f2.addRow("", self.o_dica)
        f2.addRow("Nome:", self.o_name)
        f2.addRow("URL base:", self.o_url)
        f2.addRow("Modelo:", self.o_model)
        f2.addRow("Modelo de reserva:", self.o_reserva)
        f2.addRow("Modelo de visão:", self.o_vmodel)
        f2.addRow("", self.o_vision)
        f2.addRow("", self.o_schema)
        f2.addRow("Chave da API:", KeyField("openai", self.definicoes))
        f2.addRow("Preço USD / milhão tokens (entrada, saída):", self._pair(self.o_pin, self.o_pout))
        b2 = QPushButton("Testar ligação")
        b2.clicked.connect(lambda: self._test("openai", b2))
        f2.addRow("", b2)
        lay.addWidget(g2)
        lay.addStretch()
        return w

    @staticmethod
    def _price(v: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setDecimals(3)
        s.setRange(0, 1000)
        s.setValue(v)
        return s

    @staticmethod
    def _pair(a, b) -> QWidget:
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(a)
        l.addWidget(b)
        return w

    def _preset(self, name: str) -> None:
        extra = OPENAI_PRESET_EXTRA.get(name, {})
        self.o_dica.setText(extra.get("dica", ""))
        self.o_dica.setVisible(bool(extra.get("dica")))
        if name in OPENAI_PRESETS:
            self.o_name.setText(extra.get("nome", name))
            self.o_url.setText(OPENAI_PRESETS[name])
        if extra:
            self.o_model.setText(extra["modelo"])
            self.o_reserva.setText(extra.get("modelo_reserva", ""))
            self.o_vmodel.setText(extra["modelo_visao"])
            self.o_vision.setChecked(extra["visao"])
            self.o_schema.setChecked(extra["json_schema"])
            self.o_pin.setValue(extra["precos"][0])
            self.o_pout.setValue(extra["precos"][1])

    def _collect(self) -> None:
        c = self.cfg
        c.motor_padrao = self.default.currentData()
        c.fallback = self.fallback.isChecked()
        c.claude.modelo = self.c_model.currentText().strip()
        c.claude.preco_input_mtok, c.claude.preco_output_mtok = self.c_pin.value(), self.c_pout.value()
        o = c.openai
        o.nome, o.base_url, o.modelo = self.o_name.text().strip(), self.o_url.text().strip(), self.o_model.text().strip()
        o.modelo_reserva = self.o_reserva.text().strip()
        o.modelo_visao, o.visao, o.json_schema = self.o_vmodel.text().strip(), self.o_vision.isChecked(), self.o_schema.isChecked()
        o.preco_input_mtok, o.preco_output_mtok = self.o_pin.value(), self.o_pout.value()
        sites = []
        for i in range(self.sites.rowCount()):
            dom = normalize_domain((self.sites.item(i, 0) or QTableWidgetItem("")).text())
            url = (self.sites.item(i, 1) or QTableWidgetItem("")).text().strip()
            if dom and dom not in [s.domain for s in sites]:
                sites.append(Site(dom, url))
        c.sites = sites
        c.sync.enabled = self.s_on.isChecked()
        c.sync.port = self.s_port.value()
        c.sync.token = self.s_token.text().strip()
        c.sync.interval_s = self.s_int.value()

    def _em_segundo_plano(self, botao: QPushButton, tarefa: Callable[[], object],
                          ao_acabar: Callable[[object], None]) -> None:
        """Corre tarefa() fora da janela (um serviço ou um site pode levar minutos a responder) e entrega o resultado,
        ou a exceção, a ao_acabar. O botão conta os segundos; fechar as Definições abandona o teste."""
        resultado: list[object] = []

        def correr() -> None:
            try:
                resultado.append(tarefa())
            except Exception as e:  # noqa: BLE001 - mostrado ao utilizador
                log.warning("teste de ligação falhou", exc_info=True)
                resultado.append(e)

        texto, inicio = botao.text(), time.monotonic()
        relogio = QTimer(self)

        def ver() -> None:
            if not resultado:
                botao.setText(f"A testar… {int(time.monotonic() - inicio)} s")
                return
            relogio.stop()
            botao.setText(texto)
            botao.setEnabled(True)
            ao_acabar(resultado[0])

        relogio.timeout.connect(ver)
        self.finished.connect(relogio.stop)
        botao.setEnabled(False)
        ver()
        relogio.start(200)
        # daemon: um teste ainda à espera não impede o programa de fechar
        threading.Thread(target=correr, daemon=True).start()

    def _test(self, motor: str, botao: QPushButton) -> None:
        """Faz um pedido mínimo ao motor."""
        self._collect()
        nome, testar = self.definicoes.teste_motor(self.cfg, motor)
        self._em_segundo_plano(botao, testar, lambda r: self._mostrar_teste(nome, r))

    def _mostrar_teste(self, nome: str, r: LLMResult | Exception) -> None:
        if isinstance(r, Exception):
            erro = str(r) if isinstance(r, LLMError) else f"{type(r).__name__}: {r}"
            QMessageBox.warning(self, "Teste", f"Falhou: {erro}")
            return
        custo = f", custo {r.custo_usd:.5f} USD" if r.custo_usd else ""
        QMessageBox.information(self, "Teste", f"{nome} respondeu em {r.tempo_s:.1f} s ({r.modelo}{custo}).")

    # ------------------------------------------------------------------ sites
    def _sites_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("A aplicação só pesquisa nestes domínios. URL de pesquisa: deixe vazio para detetar "
                             "automaticamente, ou indique com {q}, ex: https://www.loja.pt/pesquisa?q={q}"))
        self.sites = QTableWidget(0, 3)
        self.sites.setHorizontalHeaderLabels(["Domínio", "URL de pesquisa (opcional)", "Estado"])
        self.sites.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for s in self.cfg.sites:
            self._add_site(s.domain, s.search_url)
        lay.addWidget(self.sites)
        row = QHBoxLayout()
        b_add = QPushButton("Adicionar")
        b_add.clicked.connect(lambda: self._add_site("", ""))
        b_del = QPushButton("Remover")
        b_del.clicked.connect(lambda: self.sites.removeRow(self.sites.currentRow()))
        b_test = QPushButton("Testar site selecionado")
        b_test.clicked.connect(lambda: self._test_site(b_test))
        for b in (b_add, b_del, b_test):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(QLabel("Nota: sites com proteção anti-robô (ex: Cloudflare) ou que só mostram produtos com "
                             "JavaScript não podem ser pesquisados. Use \"Testar\" para confirmar."))
        return w

    def _add_site(self, dom: str, url: str) -> None:
        i = self.sites.rowCount()
        self.sites.insertRow(i)
        self.sites.setItem(i, 0, QTableWidgetItem(dom))
        self.sites.setItem(i, 1, QTableWidgetItem(url))
        self.sites.setItem(i, 2, QTableWidgetItem(""))

    def _test_site(self, botao: QPushButton) -> None:
        i = self.sites.currentRow()
        if i < 0:
            return
        self._collect()
        dom = normalize_domain(self.sites.item(i, 0).text())
        site = next((s for s in self.cfg.sites if s.domain == dom), None)
        if not site:
            return
        testar = self.definicoes.teste_site(self.cfg, site)
        self.sites.setItem(i, 2, QTableWidgetItem("A testar…"))
        self._em_segundo_plano(botao, testar, lambda r: self._estado_site(dom, r))

    def _estado_site(self, dom: str, r: str | Exception) -> None:
        """Escreve o resultado na linha do site, que pode ter mudado de lugar ou sido removida durante o teste."""
        msg = f"Falhou: {type(r).__name__}: {r}" if isinstance(r, Exception) else r
        for i in range(self.sites.rowCount()):
            if normalize_domain((self.sites.item(i, 0) or QTableWidgetItem("")).text()) == dom:
                it = QTableWidgetItem(msg)
                it.setToolTip(msg)
                color = OK if msg.startswith("OK") else WARN if msg.startswith("Atenção") else DANGER
                it.setForeground(QColor(color))
                self.sites.setItem(i, 2, it)
                return

    # ------------------------------------------------------------------ sincronização
    def _sync_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.s_on = QCheckBox("Partilhar projetos com outros PCs da rede local")
        self.s_on.setChecked(self.cfg.sync.enabled)
        self.s_port = QSpinBox()
        self.s_port.setRange(1024, 65535)
        self.s_port.setValue(self.cfg.sync.port)
        self.s_token = QLineEdit(self.cfg.sync.token)
        self.s_token.setPlaceholderText("palavra-passe igual em todos os PCs")
        self.s_token.setEchoMode(QLineEdit.Password)
        mostrar = QCheckBox("Mostrar")
        mostrar.toggled.connect(lambda on: self.s_token.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        linha_token = QHBoxLayout()
        linha_token.addWidget(self.s_token, 1)
        linha_token.addWidget(mostrar)
        self.s_int = QSpinBox()
        self.s_int.setRange(10, 3600)
        self.s_int.setValue(self.cfg.sync.interval_s)
        f.addRow(self.s_on)
        f.addRow("Token partilhado:", linha_token)
        f.addRow("Porta:", self.s_port)
        f.addRow("Intervalo (s):", self.s_int)
        f.addRow(QLabel("O token fica encriptado neste PC. Use Mostrar para o copiar para outro PC.\n"
                        "Os PCs encontram-se automaticamente (mDNS). Sem servidor central e sem cloud.\n"
                        "A firewall do Windows pode pedir autorização na primeira vez."))
        return w

    def _accept(self) -> None:
        self._collect()
        if not self.cfg.sites:
            QMessageBox.warning(self, "Definições", "Indique pelo menos um site permitido.")
            return
        if self.cfg.sync.enabled and len(self.cfg.sync.token) < 8:
            QMessageBox.warning(self, "Definições", "O token de sincronização deve ter pelo menos 8 caracteres.")
            return
        self.accept()
