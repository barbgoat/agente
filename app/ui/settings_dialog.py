"""Definições: motores de IA (cloud), chaves, sites permitidos, sincronização e uso (motores e Exa)."""
from __future__ import annotations

import copy
import logging
import re
import threading
import time
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..dominio import parametros
from ..dominio.descoberta_web import contador_texto, PROCURAR_NOS_EXTRA
from ..dominio.modelos import MOTORES, Site
from ..dominio.dominios_web import normalize_domain
from ..dominio.portas import LLMError, LLMResult
from ..servicos.definicoes import ServicoDefinicoes
from ..servicos.uso import DIAS_SOBRECARGA, MIN_PEDIDOS_FAIXA
from .theme import DANGER, OK, TEXT, WARN

log = logging.getLogger("articlab.ui")
DOMINIO = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}")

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
        "limites_dia": (20, 0),  # pedidos por dia ao principal no plano gratuito (dezembro de 2026); a reserva, à parte
        "dica": "Chave gratuita em aistudio.google.com/apikey (conta Google, sem cartão). "
                "No plano gratuito há limite de pedidos por minuto e por dia, e a Google pode usar o texto "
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


def _numero(n: int) -> str:
    """12345 -> "12 345", como se escreve em Portugal."""
    return f"{n:,}".replace(",", " ")


def _media(v: float | None, casas: int = 0) -> str:
    if v is None:
        return "-"
    return _numero(round(v)) if casas == 0 else f"{v:.{casas}f}".replace(".", ",")


def _tabela(colunas: list[str]) -> QTableWidget:
    """Tabela só para ler. Fica com a altura das linhas que tiver: quem desliza é a página."""
    t = QTableWidget(0, len(colunas))
    t.setHorizontalHeaderLabels(colunas)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionMode(QAbstractItemView.NoSelection)
    t.setFocusPolicy(Qt.NoFocus)
    t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return t


def _encher(t: QTableWidget, linhas: list[list[str]], vazia: str = "") -> None:
    """Põe as linhas na tabela (os números à direita). Sem linhas, uma só com o texto `vazia`."""
    t.clearSpans()
    if not linhas:
        linhas = [[vazia] + [""] * (t.columnCount() - 1)]
        t.setRowCount(1)
        t.setSpan(0, 0, 1, t.columnCount())
    t.setRowCount(len(linhas))
    for i, linha in enumerate(linhas):
        for j, v in enumerate(linha):
            it = QTableWidgetItem(v)
            if j:
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(i, j, it)
    t.setFixedHeight(t.horizontalHeader().sizeHint().height() + sum(t.rowHeight(i) for i in range(t.rowCount()))
                     + 2 * t.frameWidth() + 2)


def _nota(texto: str) -> QLabel:
    return QLabel(texto, wordWrap=True, objectName="Hint")


PAGINAS = ("Motores", "Sites permitidos", "Rede local", "Uso")


class SettingsDialog(QDialog):
    def __init__(self, definicoes: ServicoDefinicoes, parent=None, aba: int = 0):
        super().__init__(parent)
        self.setWindowTitle("Definições")
        self.cfg = copy.deepcopy(definicoes.cfg)  # só se guarda ao aceitar
        self.definicoes = definicoes
        self.tabs = tabs = QTabWidget()
        # cada página desliza (roda do rato, barra à direita, Page Up/Down): nunca fica maior que o ecrã
        for construir, nome in zip((self._engines_tab, self._sites_tab, self._sync_tab, self._uso_tab), PAGINAS):
            tabs.addTab(_rolavel(construir()), nome)
        tabs.setCurrentIndex(aba)  # os menus da janela abrem logo a página pedida
        # a página Uso lê os contadores sempre que se abre (uma pesquisa pode estar a correr)
        tabs.currentChanged.connect(lambda i: self._mostrar_uso() if PAGINAS[i] == "Uso" else None)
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
        self.o_limite = self._limite(self.cfg.openai.limite_dia)
        self.o_limite_reserva = self._limite(self.cfg.openai.limite_dia_reserva)
        f2.addRow("Pedidos por dia, limite da conta (principal, reserva):",
                  self._pair(self.o_limite, self.o_limite_reserva))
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
    def _limite(v: int) -> QSpinBox:
        """Pedidos por dia que o plano da conta dá a um modelo (0: não indicado). Só para a página Uso."""
        s = QSpinBox()
        s.setRange(0, 1_000_000)
        s.setSpecialValueText("não indicado")
        s.setValue(v)
        s.setToolTip("Os pedidos por dia que o plano da conta dá a este modelo (ex: plano gratuito do Gemini). "
                     "Serve de referência na página Uso: a app não deixa de pedir por causa dele. Quando o serviço "
                     "recusa por limite, a app já passa sozinha para o modelo de reserva.")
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
            self.o_limite.setValue(extra["limites_dia"][0])
            self.o_limite_reserva.setValue(extra["limites_dia"][1])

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
        o.limite_dia, o.limite_dia_reserva = self.o_limite.value(), self.o_limite_reserva.value()
        sites = []
        for i in range(self.sites.rowCount()):
            dom = normalize_domain((self.sites.item(i, 0) or QTableWidgetItem("")).text())
            url = (self.sites.item(i, 1) or QTableWidgetItem("")).text().strip()
            if dom and dom not in [s.domain for s in sites]:
                sites.append(Site(dom, url))
        c.sites = sites
        c.exa.extras = [d for d in self._extras_escritos() if d not in c.exa.sites]  # um predefinido já se pesquisa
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
        # a fase 2 da pesquisa (6.8, sem MRO): os sites extra da Exa, um por linha
        titulo = QLabel("Sites extra (fase 2 da pesquisa, sem MRO)")
        lay.addWidget(titulo)
        lay.addWidget(_nota("Só se pesquisam com a Exa se os sites MRO (predefinidos) não derem nada que sirva, ou com o botão "
                            f"\"{PROCURAR_NOS_EXTRA}\". Escreva só o domínio, ex: mauser.pt. Predefinidos: "
                            + ", ".join(self.cfg.exa.sites) + "."))
        self.extras = QTableWidget(0, 1)
        self.extras.setHorizontalHeaderLabels(["Domínio"])
        self.extras.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.extras.setMinimumHeight(140)
        for s in self.cfg.exa.extras:
            self._add_extra(s)
        lay.addWidget(self.extras)
        row = QHBoxLayout()
        b_add = QPushButton("Adicionar site extra")
        b_add.clicked.connect(lambda: self._add_extra(""))
        b_del = QPushButton("Remover site extra")
        b_del.clicked.connect(lambda: self.extras.removeRow(self.extras.currentRow()))
        for b in (b_add, b_del):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        return w

    def _add_extra(self, dom: str) -> None:
        i = self.extras.rowCount()
        self.extras.insertRow(i)
        self.extras.setItem(i, 0, QTableWidgetItem(dom))
        if not dom:  # linha nova: escreve-se logo nela
            self.extras.setCurrentCell(i, 0)
            self.extras.editItem(self.extras.item(i, 0))

    def _extras_escritos(self) -> list[str]:
        textos = [(self.extras.item(i, 0) or QTableWidgetItem("")).text() for i in range(self.extras.rowCount())]
        return list(dict.fromkeys(d for x in textos if (d := normalize_domain(x))))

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

    # ------------------------------------------------------------------ uso
    def _uso_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.uso_desde = QLabel(wordWrap=True)
        lay.addWidget(self.uso_desde)

        g1 = QGroupBox("Motores: pedidos e tokens")
        l1 = QVBoxLayout(g1)
        # os pedidos de hoje contra o limite por dia (Definições > Motores), do modelo principal e do de reserva
        self.uso_limites: list[tuple[QLabel, QProgressBar]] = []
        for _ in range(2):
            par = QLabel(wordWrap=True), QProgressBar(objectName="BarraUso")
            for x in par:
                l1.addWidget(x)
            self.uso_limites.append(par)
        self.uso_motores = _tabela(["Período", "Pedidos", "Falhados", "Tokens\nde entrada", "Tokens\nde saída",
                                    "Pesquisas\nfeitas", "Tokens por\npesquisa"])
        self.uso_modelos = _tabela(["Modelo", "Pedidos\nhoje", "Tokens\nhoje", "Pedidos\neste mês",
                                    "Tokens\neste mês"])
        l1.addWidget(self.uso_motores)
        l1.addWidget(self.uso_modelos)
        l1.addWidget(_nota("Cada tentativa conta, também as que falham: é o que conta para os limites do serviço (ex: "
                           "pedidos por dia no plano gratuito do Gemini). Tokens por pesquisa: todos os tokens do "
                           "período a dividir pelas pesquisas feitas (contam também as perguntas antes de pesquisar)."))
        lay.addWidget(g1)

        g3 = QGroupBox("A que horas o motor responde melhor")
        l3 = QVBoxLayout(g3)
        self.uso_melhor = QLabel(wordWrap=True)
        self.uso_faixas = _tabela(["Horas", "Pedidos", "Sobrecarregado"])
        l3.addWidget(self.uso_melhor)
        l3.addWidget(self.uso_faixas)
        l3.addWidget(_nota(f"Últimos {DIAS_SOBRECARGA} dias, nas horas deste computador. Sobrecarregado: o serviço não "
                           "deu conta do pedido (erro 503 ou tempo esgotado), o que depende de quem mais o usa. Não "
                           "conta o limite da conta, que se repõe à hora indicada em cima."))
        lay.addWidget(g3)

        g2 = QGroupBox("Pesquisa na Web (Exa)")
        l2 = QVBoxLayout(g2)
        self.uso_exa_limite = QLabel()
        self.uso_exa_barra = QProgressBar(objectName="BarraUso")
        self.uso_exa = _tabela(["Período", "Pesquisas\nna Exa", "Por pesquisa\nfeita"])
        for x in (self.uso_exa_limite, self.uso_exa_barra, self.uso_exa):
            l2.addWidget(x)
        l2.addWidget(_nota("A Exa conta pesquisas, não tokens. Uma pesquisa igual a outra de há menos de "
                           f"{parametros.v().exa_cache_dias} dias não se paga outra vez e não conta."))
        lay.addWidget(g2)
        lay.addStretch()
        self._mostrar_uso()
        return w

    def _mostrar_uso(self) -> None:
        self._collect()  # os limites por dia como estão na página Motores, mesmo ainda por guardar
        r = self.definicoes.uso(self.cfg)
        for i, (texto, barra) in enumerate(self.uso_limites):
            lim = r.limites[i] if i < len(r.limites) else None
            texto.setVisible(lim is not None)
            barra.setVisible(lim is not None)
            if lim is None:
                continue
            repoe = f"repõe às {r.repoe:%H:%M}" if r.repoe else ""
            estado = f"Chegou ao limite; {repoe}." if lim.atingido else f"Faltam {_numero(lim.faltam)}; {repoe}."
            texto.setText(f"{lim.rotulo} ({lim.modelo}): {_numero(lim.usados)} de {_numero(lim.limite)} pedidos hoje. "
                          + estado)
            texto.setStyleSheet(f"color: {DANGER if lim.atingido else WARN if lim.perto else TEXT};")
            barra.setRange(0, lim.limite)
            barra.setValue(min(lim.usados, lim.limite))
        self.uso_desde.setText(
            f"Contado neste computador desde {r.desde:%d/%m/%Y}. Noutro PC com as mesmas chaves, o uso da conta é a "
            "soma dos dois." if r.desde else "Ainda não há nada contado: os números aparecem depois da primeira "
            "pesquisa.")
        _encher(self.uso_motores, [[p, _numero(t.pedidos), _numero(t.falhados), _numero(t.entrada), _numero(t.saida),
                                    _numero(t.pesquisas), _media(t.por_pesquisa(t.tokens))]
                                   for p, t in r.periodos.items()])
        _encher(self.uso_modelos, [[u.modelo, _numero(u.hoje.pedidos), _numero(u.hoje.tokens),
                                    _numero(u.mes.pedidos), _numero(u.mes.tokens)] for u in r.modelos],
                vazia="Ainda sem pedidos aos motores este mês.")
        _encher(self.uso_faixas, [[f"{f.de:02d}h-{f.ate:02d}h", _numero(f.pedidos),
                                   "-" if f.parte is None else f"{round(100 * f.parte)}% ({_numero(f.sobrecarga)})"]
                                  for f in r.faixas])
        melhor = r.melhor_faixa()
        self.uso_melhor.setText(
            f"Menos sobrecargas entre as {melhor.de:02d}h e as {melhor.ate:02d}h "
            f"({round(100 * melhor.parte)}% dos pedidos)." if melhor else
            f"Ainda há poucos pedidos para saber as melhores horas (pelo menos {MIN_PEDIDOS_FAIXA} numa faixa).")
        self.uso_exa_limite.setText(contador_texto(r.exa_mes, r.exa_limite))
        self.uso_exa_barra.setRange(0, max(1, r.exa_limite))
        self.uso_exa_barra.setValue(min(r.exa_mes, r.exa_limite))
        _encher(self.uso_exa, [[p, _numero(t.exa), _media(t.por_pesquisa(t.exa), 1)] for p, t in r.periodos.items()])

    def _accept(self) -> None:
        self._collect()
        if not self.cfg.sites:
            QMessageBox.warning(self, "Definições", "Indique pelo menos um site permitido.")
            return
        if maus := [d for d in self.cfg.exa.extras if not DOMINIO.fullmatch(d)]:
            QMessageBox.warning(self, "Definições", f"Nos sites extra, \"{maus[0]}\" não é um domínio. Escreva, por "
                                                    "exemplo, mauser.pt.")
            return
        if self.cfg.sync.enabled and len(self.cfg.sync.token) < 8:
            QMessageBox.warning(self, "Definições", "O token de sincronização deve ter pelo menos 8 caracteres.")
            return
        self.accept()
