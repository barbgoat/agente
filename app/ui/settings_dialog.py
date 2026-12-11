"""Definições: motores de IA (cloud), chaves, sites permitidos e sincronização."""
from __future__ import annotations

import copy

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..config import MOTORES, Config, Site, normalize_domain
from ..llm import LLMError, make_provider
from ..secure_store import delete_api_key, load_api_key, save_api_key
from ..web import WebSearcher
from .theme import DANGER, OK, WARN

CLAUDE_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"]
OPENAI_PRESETS = {
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Together": "https://api.together.xyz/v1",
    "Groq": "https://api.groq.com/openai/v1",
    "Ollama remoto": "http://SERVIDOR:11434/v1",
}


class KeyField(QWidget):
    """Campo de chave: nunca mostra a chave guardada; grava encriptada."""

    def __init__(self, motor: str, parent=None):
        super().__init__(parent)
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
        has = bool(load_api_key(self.motor))
        self.state.setText("Guardada (encriptada)" if has else "Sem chave")
        self.state.setObjectName("PillOk" if has else "PillWarn")
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        self.edit.setPlaceholderText("•••••••• (guardada)" if has else "colar chave da API")

    def save(self) -> None:
        if self.edit.text().strip():
            save_api_key(self.motor, self.edit.text())
            self.edit.clear()
            self.refresh()

    def delete(self) -> None:
        delete_api_key(self.motor)
        self.refresh()


class SettingsDialog(QDialog):
    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Definições")
        self.resize(760, 560)
        self.cfg = copy.deepcopy(cfg)
        tabs = QTabWidget()
        tabs.addTab(self._engines_tab(), "Motores")
        tabs.addTab(self._sites_tab(), "Sites permitidos")
        tabs.addTab(self._sync_tab(), "Rede local")
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Guardar")
        bb.button(QDialogButtonBox.Save).setObjectName("Primary")
        bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(bb)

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
        self.c_effort = QComboBox()
        self.c_effort.addItems(["low", "medium", "high"])
        self.c_effort.setCurrentText(self.cfg.claude.effort)
        self.c_pin, self.c_pout = self._price(self.cfg.claude.preco_input_mtok), self._price(self.cfg.claude.preco_output_mtok)
        f1.addRow("Modelo:", self.c_model)
        f1.addRow("Esforço:", self.c_effort)
        f1.addRow("Chave da API:", KeyField("claude"))
        f1.addRow("Preço USD / milhão tokens (entrada, saída):", self._pair(self.c_pin, self.c_pout))
        b = QPushButton("Testar ligação")
        b.clicked.connect(lambda: self._test("claude"))
        f1.addRow("", b)
        lay.addWidget(g1)

        g2 = QGroupBox("API compatível com OpenAI (OpenRouter, Together, Groq, Ollama remoto…)")
        f2 = QFormLayout(g2)
        self.o_preset = QComboBox()
        self.o_preset.addItems(["(personalizado)"] + list(OPENAI_PRESETS))
        self.o_preset.currentTextChanged.connect(self._preset)
        self.o_name = QLineEdit(self.cfg.openai.nome)
        self.o_url = QLineEdit(self.cfg.openai.base_url)
        self.o_model = QLineEdit(self.cfg.openai.modelo)
        self.o_vmodel = QLineEdit(self.cfg.openai.modelo_visao)
        self.o_vmodel.setPlaceholderText("opcional: modelo com visão, para fotos")
        self.o_vision = QCheckBox("O modelo principal aceita imagens")
        self.o_vision.setChecked(self.cfg.openai.visao)
        self.o_schema = QCheckBox("Endpoint suporta JSON schema (senão usa modo JSON simples)")
        self.o_schema.setChecked(self.cfg.openai.json_schema)
        self.o_pin, self.o_pout = self._price(self.cfg.openai.preco_input_mtok), self._price(self.cfg.openai.preco_output_mtok)
        f2.addRow("Predefinição:", self.o_preset)
        f2.addRow("Nome:", self.o_name)
        f2.addRow("URL base:", self.o_url)
        f2.addRow("Modelo:", self.o_model)
        f2.addRow("Modelo de visão:", self.o_vmodel)
        f2.addRow("", self.o_vision)
        f2.addRow("", self.o_schema)
        f2.addRow("Chave da API:", KeyField("openai"))
        f2.addRow("Preço USD / milhão tokens (entrada, saída):", self._pair(self.o_pin, self.o_pout))
        b2 = QPushButton("Testar ligação")
        b2.clicked.connect(lambda: self._test("openai"))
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
        if name in OPENAI_PRESETS:
            self.o_name.setText(name)
            self.o_url.setText(OPENAI_PRESETS[name])

    def _collect(self) -> None:
        c = self.cfg
        c.motor_padrao = self.default.currentData()
        c.fallback = self.fallback.isChecked()
        c.claude.modelo = self.c_model.currentText().strip()
        c.claude.effort = self.c_effort.currentText()
        c.claude.preco_input_mtok, c.claude.preco_output_mtok = self.c_pin.value(), self.c_pout.value()
        o = c.openai
        o.nome, o.base_url, o.modelo = self.o_name.text().strip(), self.o_url.text().strip(), self.o_model.text().strip()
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

    def _test(self, motor: str) -> None:
        self._collect()
        p = make_provider(self.cfg, motor)
        try:
            r = p.complete_json("Responde só com JSON.", 'Devolve {"ok": true}.',
                                {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
                                max_tokens=2000)
            custo = f", custo {r.custo_usd:.5f} USD" if r.custo_usd else ""
            QMessageBox.information(self, "Teste", f"{p.nome} respondeu em {r.tempo_s:.1f} s ({r.modelo}{custo}).")
        except LLMError as e:
            QMessageBox.warning(self, "Teste", f"Falhou: {e}")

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
        b_test.clicked.connect(self._test_site)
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

    def _test_site(self) -> None:
        i = self.sites.currentRow()
        if i < 0:
            return
        self._collect()
        dom = normalize_domain(self.sites.item(i, 0).text())
        site = next((s for s in self.cfg.sites if s.domain == dom), None)
        if not site:
            return
        cfg = copy.deepcopy(self.cfg)
        cfg.sites = [site]
        web = WebSearcher(cfg)
        try:
            msg = web.test_site(site)
        finally:
            web.close()
        it = QTableWidgetItem(msg)
        it.setToolTip(msg)
        color = OK if msg.startswith("OK") else WARN if msg.startswith("Atenção") else DANGER
        it.setForeground(QColor(color))
        self.sites.setItem(i, 2, it)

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
        self.s_int = QSpinBox()
        self.s_int.setRange(10, 3600)
        self.s_int.setValue(self.cfg.sync.interval_s)
        f.addRow(self.s_on)
        f.addRow("Token partilhado:", self.s_token)
        f.addRow("Porta:", self.s_port)
        f.addRow("Intervalo (s):", self.s_int)
        f.addRow(QLabel("Os PCs encontram-se automaticamente (mDNS). Sem servidor central e sem cloud.\n"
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
