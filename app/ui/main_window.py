"""Janela principal: barra de menus, projeto aberto e seletor de motor sempre visíveis.

Cada projeto fica numa pasta escolhida pelo utilizador (Novo projeto abre o explorador de ficheiros na pasta dos
projetos, Documentos\\ArticLab\\Projetos). Muda-se de projeto no botão com o nome dele, ao lado dos menus, ou no menu
Ficheiro.
"""
from __future__ import annotations

import html
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QGuiApplication, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
                               QMenu, QMenuBar, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QStackedWidget,
                               QToolButton,
                               QVBoxLayout, QWidget)

from ..dominio.modelos import MOTORES, Projeto, outro_motor
from ..dominio.niveis import NIVEIS
from .project_view import ABAS, ProjectView
from .results_table import encher_motivos
from ..dominio.descoberta_web import contador_texto
from ..servicos.pausa_motor import PAUSA
from ..servicos.uso import estado_do_motor
from .settings_dialog import PAGINAS, SettingsDialog
from .theme import ACCENT, MUTED, OK, icon
from ..dominio.portas import DefinicoesPrograma, Ligacoes, Motor
from ..servicos.definicoes import ServicoDefinicoes
from ..servicos.indices import Indices
from ..servicos.projetos import nome_de_pasta, Projetos

TITULO = "ArticLab · Pesquisa de Referências"


def _mesma(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _dentro(a: Path, b: Path) -> bool:
    """a fica dentro de b (em qualquer nível)?"""
    return Path(os.path.abspath(b)) in Path(os.path.abspath(a)).parents


def _local(onde) -> Path | None:
    p = QStandardPaths.writableLocation(onde)
    return Path(p) if p else None


def _documentos() -> Path:
    return _local(QStandardPaths.DocumentsLocation) or Path.home()


def _pasta_geral(p: Path) -> bool:
    """Uma pasta que não é de um projeto: a raiz de um disco, a pasta do utilizador, Documentos, Ambiente de trabalho
    ou Transferências."""
    gerais = [_local(x) for x in (QStandardPaths.HomeLocation, QStandardPaths.DesktopLocation,
                                  QStandardPaths.DocumentsLocation, QStandardPaths.DownloadLocation)]
    return p.parent == p or any(g is not None and _mesma(p, g) for g in gerais)


class MainWindow(QMainWindow):
    sync_event = Signal(str)

    def __init__(self, definicoes: ServicoDefinicoes, projetos: Projetos, ligacoes: Ligacoes, logotipo: Path):
        super().__init__()
        self.definicoes = definicoes
        self.projetos = projetos
        self.ligacoes = ligacoes
        self.views: dict[str, ProjectView] = {}
        self.atual: str | None = None               # o projeto aberto
        self._ids_conhecidos: set[str] = set()
        self._painel_visivel = True                 # a barra da pesquisa (Ctrl+B)
        self._ocupado = False                       # a meio de uma pesquisa não se muda de projeto
        self.sync = None
        self.setWindowTitle(TITULO)
        # tamanho em janela (ao sair de maximizada): nunca maior do que o ecrã
        ecra = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, ecra.width() - 40), min(880, ecra.height() - 60))

        # ---- cabeçalho numa só linha (como no VS Code): logótipo e menus à esquerda, motor à direita
        top = QWidget(objectName="TopBar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 7, 16, 7)
        tl.setSpacing(10)
        marca = "ArticLab: pesquisa de referências de material elétrico e pneumático"
        logo = QLabel(toolTip=marca)
        if logotipo.exists():
            logo.setPixmap(QPixmap(str(logotipo)).scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        tl.addWidget(logo)
        name = QHBoxLayout()
        name.setSpacing(0)
        name.addWidget(QLabel("Artic", objectName="Brand", toolTip=marca))
        name.addWidget(QLabel("Lab", objectName="BrandAccent", toolTip=marca))
        tl.addLayout(name)
        tl.addSpacing(8)
        self.barra_menus = QMenuBar(top)  # na linha do logótipo, e não numa barra própria por cima
        self.barra_menus.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)  # não estica: o projeto vem logo a seguir
        tl.addWidget(self.barra_menus, 0, Qt.AlignVCenter)
        tl.addSpacing(6)
        # o projeto aberto: clicar mostra os outros (por ordem alfabética) e as ações de criar e abrir
        self.b_projeto = QToolButton(objectName="Projeto")
        self.b_projeto.setIcon(icon("folder", ACCENT))
        self.b_projeto.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.b_projeto.setPopupMode(QToolButton.InstantPopup)
        self.b_projeto.setCursor(Qt.PointingHandCursor)
        self.menu_projeto = QMenu(self.b_projeto)
        self.menu_projeto.setToolTipsVisible(True)
        self.menu_projeto.aboutToShow.connect(lambda: self._preencher_projetos(self.menu_projeto, acoes=True))
        self.b_projeto.setMenu(self.menu_projeto)
        tl.addWidget(self.b_projeto, 0, Qt.AlignVCenter)
        tl.addStretch()
        tl.addWidget(QLabel("Motor", objectName="FieldLabel"))
        self.engine_box = QComboBox()
        self.engine_box.setMinimumWidth(170)
        self.engine_box.currentIndexChanged.connect(self._engine_changed)
        tl.addWidget(self.engine_box)
        self.engine_status = QLabel(objectName="Pill")
        tl.addWidget(self.engine_status, 0, Qt.AlignVCenter)
        self.uso_motor = QLabel(objectName="Hint")  # "Faltam 8 de 20": só com o limite por dia indicado
        tl.addWidget(self.uso_motor, 0, Qt.AlignVCenter)
        # pesquisa na Web (Exa): liga e desliga logo, para todos os projetos (fica no config.json)
        self.b_exa = QPushButton(" Web (Exa)", objectName="Interruptor", checkable=True)
        self.b_exa.toggled.connect(self._cor_exa)  # ligada: verde, como o "Pronto" do motor
        self.b_exa.setChecked(self.cfg.exa.ativo)
        self._cor_exa(self.b_exa.isChecked())
        self.b_exa.setToolTip("Pesquisa na Web (Exa), nos sites de fabricantes. Marcado: ligada (gasta pesquisas do "
                              "limite do mês). Desmarcado: desligada.")
        self.b_exa.clicked.connect(self.mudar_exa)
        exa = QWidget()
        el_exa = QVBoxLayout(exa)
        el_exa.setContentsMargins(0, 0, 0, 0)
        el_exa.setSpacing(2)
        el_exa.addWidget(self.b_exa)
        self.barra_exa = QProgressBar(objectName="BarraExa")  # quanto do limite do mês já se gastou
        self.barra_exa.setRange(0, 100)
        self.barra_exa.setTextVisible(False)  # o número fica no botão, por extenso (a 6 pt não se lia)
        el_exa.addWidget(self.barra_exa)
        tl.addWidget(exa, 0, Qt.AlignVCenter)
        self.sync_label = QLabel("", objectName="Pill")  # só aparece com a rede local ligada
        tl.addWidget(self.sync_label, 0, Qt.AlignVCenter)
        self._fill_engines()
        self._relogio_uso = QTimer(self, interval=60_000, timeout=self.atualizar_uso)
        self._relogio_uso.start()

        # ---- conteúdo: o projeto aberto (pesquisa à esquerda, resultados à direita) ou, sem nenhum, como começar
        self.stack = QStackedWidget()
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch()
        big = QLabel()
        if logotipo.exists():
            big.setPixmap(QPixmap(str(logotipo)).scaled(120, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        big.setAlignment(Qt.AlignCenter)
        el.addWidget(big)
        t = QLabel("Nenhum projeto aberto", objectName="EmptyTitle")
        t.setAlignment(Qt.AlignCenter)
        el.addWidget(t)
        s = QLabel("Cada projeto fica na sua pasta. Crie um projeto novo ou abra a pasta de um projeto.",
                   objectName="Hint")
        s.setAlignment(Qt.AlignCenter)
        el.addWidget(s)
        botoes = QHBoxLayout()
        botoes.setSpacing(10)
        botoes.addStretch()
        b_novo = QPushButton(" Novo projeto", objectName="Primary")
        b_novo.setIcon(icon("plus", "#ffffff"))
        b_novo.clicked.connect(self.new_project)
        b_abrir = QPushButton(" Abrir projeto")
        b_abrir.setIcon(icon("folder"))
        b_abrir.clicked.connect(self.open_project)
        botoes.addWidget(b_novo)
        botoes.addWidget(b_abrir)
        botoes.addStretch()
        el.addSpacing(8)
        el.addLayout(botoes)
        el.addStretch()
        self.stack.addWidget(self.empty)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        top.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        cl.addWidget(top)
        cl.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self._criar_menus()
        self.statusBar().showMessage("Pronto.")
        self.sync_event.connect(self._on_sync_event)
        self.reload_projects()
        self.start_sync()
        # os índices dos sites mantêm-se em dia em segundo plano, como num motor de busca
        self.indices = Indices(lambda: self.cfg, ligacoes)
        self.indices.iniciar()

    @property
    def cfg(self) -> DefinicoesPrograma:
        return self.definicoes.cfg

    # ------------------------------------------------------------------ motores
    def engine_name(self, motor: str | None) -> str:
        return self.definicoes.nome_motor(motor)

    def _fill_engines(self) -> None:
        self.engine_box.blockSignals(True)
        cur = self.engine_box.currentData() or self.cfg.motor_padrao
        self.engine_box.clear()
        for i, m in enumerate(MOTORES):
            p = self.definicoes.motor(m)
            self.engine_box.addItem(self.engine_name(m), m)
            self.engine_box.setItemData(i, f"Modelo: {p.modelo}", Qt.ToolTipRole)
        self.engine_box.setCurrentIndex(MOTORES.index(cur))
        self.engine_box.blockSignals(False)
        self._engine_changed()

    @staticmethod
    def _pill(lbl: QLabel, text: str, kind: str = "Pill", tip: str = "") -> None:
        lbl.setText(text)
        lbl.setToolTip(tip)
        lbl.setObjectName(kind)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)
        lbl.setVisible(bool(text))

    def _engine_changed(self, *_):
        m = self.engine_box.currentData()
        p = self.definicoes.motor(m) if m else None
        if p is not None:
            # numa só etiqueta: está pronto? O resto (modelo, fotos, reserva) lê-se com o rato em cima
            alt = self.engine_name(outro_motor(m)) if self.cfg.fallback else ""
            dica = "\n".join([f"Modelo: {p.modelo}",
                              "Lê fotos: sim" if p.supports_vision() else "Lê fotos: não",
                              f"Motor de reserva: {alt or 'nenhum'}"])
            self.engine_box.setToolTip(dica)
            if p.configured():
                self._dica_motor = dica
                self.atualizar_uso()
            else:
                self.uso_motor.hide()
                falta = p.falta() or "não configurado"
                self._pill(self.engine_status, falta[0].upper() + falta[1:], "PillWarn",
                           "Abra as Definições para completar a configuração deste motor.")
        for v in self.views.values():
            v.update_photo_button()

    def current_engine(self) -> Motor | None:
        return self.definicoes.motor_a_usar(self.engine_box.currentData())

    def all_engines(self) -> list[Motor]:
        return self.definicoes.motores_prontos()

    def missing_engines(self) -> str:
        return self.definicoes.motores_em_falta()

    def mudar_nivel(self, nivel: str) -> None:
        """Nível de pesquisa (LOW, MEDIUM, HIGH): vale para todos os projetos e fica guardado."""
        self.definicoes.mudar_nivel(nivel)
        for v in self.views.values():
            v.nivel.mostrar(nivel)
        self.statusBar().showMessage(NIVEIS[nivel].descricao, 8000)
        self._atualizar_menus()

    def atualizar_uso(self) -> None:
        """A barra de cima: o motor (pronto, sobrecarregado ou no limite do dia, e quantos pedidos faltam) e a parte
        do limite do mês da Exa já gasta. Volta a ver-se depois de cada pesquisa e de minuto a minuto."""
        try:
            r = self.definicoes.uso()
        except Exception:  # a contagem é só uma referência: nunca impede a janela de abrir
            return
        m = self.engine_box.currentData()
        p = self.definicoes.motor(m) if m else None
        if p is not None and p.configured():
            e = estado_do_motor(r, p.modelo, PAUSA.ativa())
            dica = "\n".join(x for x in (e.dica, getattr(self, "_dica_motor", "")) if x)
            self._pill(self.engine_status, e.texto, "PillWarn" if e.aviso else "PillOk", dica)
            self.uso_motor.setText(e.contagem)
            self.uso_motor.setToolTip(dica)
            self.uso_motor.setVisible(bool(e.contagem))
        self.barra_exa.setValue(round(100 * r.exa_parte))
        self.barra_exa.setToolTip(contador_texto(r.exa_mes, r.exa_limite))
        self.b_exa.setText(f" Web (Exa)  {r.exa_mes}/{r.exa_limite}" if r.exa_limite else " Web (Exa)")

    def _cor_exa(self, ativo: bool) -> None:
        self.b_exa.setIcon(icon("network", OK if ativo else MUTED))

    def mudar_exa(self, ativo: bool) -> None:
        """Pesquisa na Web (Exa) ligada ou desligada: vale para todos os projetos e fica guardado."""
        self.definicoes.mudar_exa(ativo)
        self.b_exa.setChecked(ativo)
        self.statusBar().showMessage(
            "Pesquisa na Web (Exa) ligada: gasta pesquisas do limite do mês." if ativo else
            "Pesquisa na Web (Exa) desligada.", 8000)
        self._atualizar_menus()

    def set_busy(self, on: bool) -> None:
        self._ocupado = on
        self.engine_box.setEnabled(not on)
        self.b_projeto.setEnabled(not on)
        self.statusBar().showMessage("A pesquisar…" if on else "Pronto.")
        if not on:
            self.atualizar_uso()
        self._atualizar_menus()

    # ------------------------------------------------------------------ menus (no topo, à esquerda)
    def _acao(self, menu: QMenu, texto: str, fn, atalho: str = "", dica: str = "",
              marcavel: bool = False) -> QAction:
        a = QAction(texto, self)
        if atalho:
            a.setShortcut(QKeySequence(atalho))
        if dica:
            a.setStatusTip(dica)  # aparece na barra de estado ao passar o rato
        a.setCheckable(marcavel)
        a.triggered.connect(lambda *_: fn())
        menu.addAction(a)
        return a

    def _criar_menus(self) -> None:
        mb = self.barra_menus
        na = self._na_vista
        self.menus: list[QMenu] = []
        self._de_projeto: list[QAction] = []  # só fazem sentido com um projeto aberto

        def menu(titulo: str) -> QMenu:
            m = mb.addMenu(titulo)
            m.aboutToShow.connect(self._atualizar_menus)
            self.menus.append(m)
            return m

        def proj(a: QAction) -> QAction:
            self._de_projeto.append(a)
            return a

        m = menu("&Ficheiro")
        self.a_novo = self._acao(m, "Novo projeto…", self.new_project, "Ctrl+N",
                                 "Escolher ou criar a pasta do projeto, na pasta dos projetos")
        self.a_abrir = self._acao(m, "Abrir projeto…", self.open_project, "Ctrl+Shift+O",
                                  "Abrir o projeto de uma pasta")
        self.menu_projetos = m.addMenu("Projetos")
        self.menu_projetos.setToolTipsVisible(True)
        self.menu_projetos.aboutToShow.connect(lambda: self._preencher_projetos(self.menu_projetos))
        self.a_pasta = proj(self._acao(m, "Abrir a pasta do projeto", self.abrir_pasta_do_projeto,
                                       dica="Mostrar a pasta do projeto no explorador de ficheiros"))
        self.a_mudar_pasta = proj(self._acao(m, "Mudar o projeto de pasta…", self.mudar_pasta,
                                             dica="Passar o projeto para outra pasta"))
        m.addSeparator()
        proj(self._acao(m, "Renomear projeto…", self.rename_project))
        self.a_apagar = proj(self._acao(m, "Apagar projeto…", self.delete_project))
        m.addSeparator()
        self.a_importar = proj(self._acao(
            m, "Importar orçamento…", lambda: na(ProjectView.load_budget, 0, livre=True), "Ctrl+O",
            "Pesquisar todas as linhas de um ficheiro de orçamento (.txt)"))
        proj(self._acao(m, "Exportar resultados…", lambda: na(ProjectView.export_results), "Ctrl+E",
                        "Guardar a tabela de resultados em Excel, CSV ou PDF"))
        proj(self._acao(m, "Exportar referências guardadas…", lambda: na(ProjectView.export_db),
                        dica="Guardar a base de dados do projeto em Excel, CSV ou PDF"))
        m.addSeparator()
        self._acao(m, "Sair", self.close, "Ctrl+Q")

        m = menu("&Pesquisa")
        proj(self._acao(m, "Nova pesquisa", lambda: na(ProjectView.focar_pesquisa), "Ctrl+F",
                        "Ir para a caixa de pesquisa"))
        self.a_foto = proj(self._acao(m, "Pesquisar por foto…", lambda: na(ProjectView.photo, 0, livre=True),
                                      dica="Disponível quando a pesquisa por descrição não encontra o material"))
        m.addSeparator()
        self.a_recomecar = proj(self._acao(m, "Recomeçar as perguntas", lambda: na(lambda v: v.conversa.recomecar(), 0),
                                           "Ctrl+G", "Volta à primeira pergunta da conversa"))
        m.addSeparator()
        self.menu_nivel = m.addMenu("Nível de pesquisa")
        grupo = QActionGroup(self)  # só um marcado de cada vez
        self.a_niveis: dict[str, QAction] = {}
        for i, n in enumerate(NIVEIS.values()):
            a = self._acao(self.menu_nivel, f"{n.nome} ({n.resumo})", lambda i=n.id: self.mudar_nivel(i),
                           f"Ctrl+Shift+{i + 1}", n.descricao, True)
            grupo.addAction(a)
            self.a_niveis[n.id] = a
        self.a_comparar = proj(self._acao(m, "Comparar os dois motores lado a lado",
                                          lambda: na(lambda v: v.chk_compare.toggle(), 0), marcavel=True))
        self.a_web = proj(self._acao(m, "Procurar nos sites mesmo que já exista na base local",
                                     lambda: na(lambda v: v.chk_web.toggle(), 0), marcavel=True))
        self.a_exa = self._acao(m, "Pesquisa na Web (Exa)", lambda: self.mudar_exa(not self.cfg.exa.ativo),
                                dica="Liga ou desliga a pesquisa nos sites de fabricantes (gasta pesquisas do limite "
                                     "do mês)", marcavel=True)

        m = menu("&Resultados")
        proj(self._acao(m, "Guardar marcadas", lambda: na(ProjectView.validate_checked, 0), "Ctrl+S",
                        "Grava na base de dados as referências com a caixa marcada"))
        rejeitar = m.addMenu("Rejeitar marcadas")  # as linhas com a caixa marcada, com o motivo
        proj(rejeitar.menuAction())
        encher_motivos(rejeitar, lambda mo: na(lambda v: v.reject_checked(mo), 0))
        proj(self._acao(m, "Limpar resultados", lambda: na(ProjectView.clear_results, 0)))
        m.addSeparator()
        proj(self._acao(m, "Gerar pedidos de preço", lambda: na(ProjectView.generate_drafts, 2),
                        dica="Um rascunho por fornecedor, para copiar: a aplicação nunca envia emails"))

        m = menu("&Ver")
        for i, nome in enumerate(ABAS):
            proj(self._acao(m, nome, lambda i=i: na(lambda v: None, i), f"Ctrl+{i + 1}"))
        m.addSeparator()
        self.a_painel = self._acao(m, "Barra da pesquisa", self.alternar_painel, "Ctrl+B",
                                   "Esconder a pesquisa à esquerda, para os resultados ficarem com a largura toda", True)
        self.a_ecra = self._acao(m, "Ecrã inteiro", self.alternar_ecra_inteiro, "F11",
                                 "Sem barra de título nem barra de tarefas (F11 outra vez para sair)", True)

        m = menu("&Definições")
        for i, nome in enumerate(PAGINAS):
            self._acao(m, f"{nome}…", lambda i=i: self.open_settings(i), "Ctrl+," if i == 0 else "")
        self._acao(m, "Catálogos dos sites…", self.mostrar_catalogos,
                   dica="O que já está guardado de cada site; atualiza-se sozinho com o programa aberto")
        m.addSeparator()
        self.menu_motor = m.addMenu("Motor a usar")
        grupo = QActionGroup(self)  # só um marcado de cada vez
        self.a_motores: dict[str, QAction] = {}
        for mo in MOTORES:
            a = QAction(self.engine_name(mo), self, checkable=True)
            a.triggered.connect(lambda _=False, mo=mo: self.engine_box.setCurrentIndex(MOTORES.index(mo)))
            grupo.addAction(a)
            self.menu_motor.addAction(a)
            self.a_motores[mo] = a

        m = menu("&Ajuda")
        self._acao(m, "Atalhos de teclado", self.mostrar_atalhos, "F1")
        self._acao(m, "Sobre o ArticLab", self.sobre)
        self._atualizar_menus()

    def _atualizar_menus(self) -> None:
        """Ativa e marca as ações conforme o projeto aberto (ao abrir um menu e quando o estado muda)."""
        if not hasattr(self, "a_motores"):
            return  # ainda a construir a janela
        v = self.vista()
        for a in self._de_projeto:
            a.setEnabled(v is not None)
        if v is not None:
            livre = not (v.ocupado() or self._ocupado)
            for a in (self.a_importar, self.a_mudar_pasta, self.a_apagar):
                a.setEnabled(livre)
            self.a_foto.setEnabled(livre and v.btn_photo.isEnabled())
            for a, chk in ((self.a_comparar, v.chk_compare), (self.a_web, v.chk_web)):
                a.setChecked(chk.isChecked())
        for a in (self.a_novo, self.a_abrir, self.menu_projetos.menuAction()):
            a.setEnabled(not self._ocupado)  # a meio de uma pesquisa não se muda de projeto
        self.a_painel.setChecked(self._painel_visivel)
        self.a_ecra.setChecked(self.isFullScreen())
        atual = self.engine_box.currentData()
        for mo, a in self.a_motores.items():
            a.setText(self.engine_name(mo))  # o nome muda se trocar de predefinição nas Definições
            a.setChecked(mo == atual)
        self.menu_motor.setEnabled(self.engine_box.isEnabled())
        self.a_exa.setChecked(self.cfg.exa.ativo)
        for n, a in self.a_niveis.items():
            a.setChecked(n == self.cfg.nivel)
            a.setEnabled(self.engine_box.isEnabled())  # a meio de uma pesquisa não muda

    def vista(self) -> ProjectView | None:
        w = self.stack.currentWidget()
        return w if isinstance(w, ProjectView) else None

    def _na_vista(self, fn, aba: int | None = None, livre: bool = False) -> None:
        """Aplica fn ao projeto aberto (mudando antes para o separador aba). livre: só sem pesquisa a decorrer."""
        v = self.vista()
        if v is None:
            self.statusBar().showMessage("Crie ou escolha um projeto primeiro.", 4000)
            return
        if livre and v.ocupado():
            self.statusBar().showMessage("Aguarde: há uma pesquisa a decorrer.", 4000)
            return
        if aba is not None:
            v.tabs.setCurrentIndex(aba)
        fn(v)

    # ------------------------------------------------------------------ janela
    def abrir(self) -> None:
        """Arranque (atalho do ambiente de trabalho): maximizada, a ocupar o ecrã todo."""
        self.showMaximized()

    def trazer_para_a_frente(self) -> bool:
        """O atalho foi aberto outra vez: mostra esta janela, tal como estava. False se já foi fechada."""
        if not self.isVisible():
            return False
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)  # volta a maximizada ou em janela
        # com uma caixa aberta (Definições, avisos) é nela que se pode escrever. As de escolher ficheiros são do
        # Windows: o Qt só lhes conhece uma janela invisível, por isso aí ativa-se a principal, que as traz consigo
        caixa = QApplication.activeModalWidget()
        alvo = self if caixa is None or caixa.testAttribute(Qt.WA_DontShowOnScreen) else caixa
        self.raise_()
        alvo.raise_()
        alvo.activateWindow()
        return True

    def alternar_ecra_inteiro(self) -> None:
        """F11: ecrã inteiro, sem barras; F11 outra vez volta ao que estava (maximizada ou em janela)."""
        self.setWindowState(self.windowState() ^ Qt.WindowFullScreen)
        if self.isFullScreen():
            self.statusBar().showMessage("Ecrã inteiro. Prima F11 para sair.", 6000)
        self._atualizar_menus()

    def mostrar_painel(self, on: bool) -> None:
        """A barra da pesquisa, à esquerda, em todos os projetos (Ctrl+B esconde e mostra, como no VS Code)."""
        self._painel_visivel = on
        for v in self.views.values():
            v.mostrar_painel(on)
        self._atualizar_menus()

    def alternar_painel(self) -> None:
        self.mostrar_painel(not self._painel_visivel)

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange:
            self._atualizar_menus()

    def texto_atalhos(self) -> str:
        linhas = [("Enter", "Pesquisar", "Caixa de pesquisa"), ("Alt", "Abrir os menus pelo teclado", "")]
        for m in self.menus:
            for a in m.actions():
                if not a.shortcut().isEmpty():
                    linhas.append((a.shortcut().toString(QKeySequence.NativeText), a.text().rstrip("…"),
                                   m.title().replace("&", "")))
        corpo = "".join(f"<tr><td style='padding:3px 18px 3px 0'><b>{html.escape(k)}</b></td>"
                        f"<td style='padding-right:18px'>{html.escape(t)}</td>"
                        f"<td style='color:{MUTED}'>{html.escape(m)}</td></tr>" for k, t, m in linhas)
        return f"<table cellspacing='0'>{corpo}</table>"

    def mostrar_atalhos(self) -> None:
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Atalhos de teclado")
        caixa.setTextFormat(Qt.RichText)
        caixa.setText(self.texto_atalhos())
        caixa.exec()

    def mostrar_catalogos(self) -> None:
        linhas = self.indices.estado()
        texto = ("<br>".join(html.escape(x) for x in linhas) if linhas else
                 "Ainda não há catálogos guardados: o primeiro faz-se na primeira pesquisa.")
        QMessageBox.information(
            self, "Catálogos dos sites",
            f"{texto}<br><br>Com o programa aberto, os catálogos atualizam-se sozinhos, em segundo plano: a lista de "
            "produtos uma vez por semana e, aos poucos, a referência e a marca de cada produto. Param sempre que há uma "
            "pesquisa.")

    def sobre(self) -> None:
        QMessageBox.about(self, "Sobre o ArticLab",
                          "<b>ArticLab</b> · Pesquisa de Referências<br>Material elétrico e pneumático.<br><br>"
                          "Só pesquisa: não compra nem envia emails. Contacta apenas os sites permitidos e o motor "
                          "escolhido. Os projetos ficam guardados neste PC (e nos PCs da rede local, se a "
                          "partilha estiver ligada).")

    # ------------------------------------------------------------------ projetos
    def reload_projects(self, select: str | None = None) -> None:
        """Abre o projeto `select` ou, sem ele, o que está aberto, o último aberto ou o primeiro por ordem alfabética.
        Fecha os que deixaram de existir (apagados, ou com a pasta inacessível)."""
        ids = [p.id for p in self.projetos.lista()]
        self._ids_conhecidos = set(ids)
        for pid in [pid for pid, v in self.views.items() if pid not in self._ids_conhecidos and not v.ocupado()]:
            self._fechar_vista(pid)
        pid = next((x for x in (select, self.atual, self.projetos.ultimo_aberto()) if x in self._ids_conhecidos),
                   ids[0] if ids else None)
        self._mostrar(pid)

    def _mostrar(self, pid: str | None) -> None:
        if pid is None:
            self.atual = None
            self.stack.setCurrentWidget(self.empty)
        else:
            if pid not in self.views:
                v = ProjectView(self.projetos.obter(pid), self.projetos, self)
                v.mostrar_painel(self._painel_visivel)
                self.views[pid] = v
                self.stack.addWidget(v)
            self.stack.setCurrentWidget(self.views[pid])
            if pid != self.atual:
                self.projetos.lembrar_aberto(pid)  # é este que abre da próxima vez
            self.atual = pid
        self._mostrar_projeto()
        self._atualizar_menus()

    def _mostrar_projeto(self) -> None:
        """O nome do projeto aberto no botão ao lado dos menus e no título da janela (barra de tarefas)."""
        v = self.vista()
        if v is None:
            self.b_projeto.setText("Sem projeto")
            self.b_projeto.setToolTip("Criar ou abrir um projeto")
            self.setWindowTitle(TITULO)
            return
        p = v.project
        self.b_projeto.setText(self.b_projeto.fontMetrics().elidedText(p.nome, Qt.ElideRight, 240))
        self.b_projeto.setToolTip(f"Projeto aberto: {p.nome}\nPasta: {p.pasta or 'na pasta do programa'}\n"
                                  "Clique para mudar de projeto.")
        self.setWindowTitle(f"{p.nome} · ArticLab")

    def _preencher_projetos(self, menu: QMenu, acoes: bool = False) -> None:
        """Os projetos por ordem alfabética, com o aberto marcado; no botão do projeto, também criar e abrir."""
        menu.clear()
        projetos = self.projetos.lista()
        for p in projetos:
            a = menu.addAction(p.nome)
            a.setCheckable(True)
            a.setChecked(p.id == self.atual)
            a.setToolTip(str(p.pasta) if p.pasta else "Na pasta do programa")
            a.setEnabled(not self._ocupado)
            a.triggered.connect(lambda _=False, pid=p.id: self.reload_projects(pid))
        if not projetos:
            menu.addAction("Ainda não há projetos").setEnabled(False)
        if acoes:
            menu.addSeparator()
            for a in (self.a_novo, self.a_abrir, self.a_pasta):
                menu.addAction(a)

    def _fechar_vista(self, pid: str) -> None:
        v = self.views.pop(pid, None)
        if v is not None:
            v.close_web()
            self.stack.removeWidget(v)
            v.deleteLater()
        self.projetos.soltar(pid)  # a pasta do projeto fica livre

    def _pasta_de_projetos(self, pasta: Path) -> bool:
        """A pasta dos projetos, uma pasta acima dela (ex: Documentos\\ArticLab) ou uma pasta geral (Documentos,
        Ambiente de trabalho...): não é a pasta de um projeto, é onde se cria uma."""
        raiz = self.projetos.pasta_dos_projetos()
        return _pasta_geral(pasta) or (raiz is not None and (_mesma(pasta, raiz) or _dentro(raiz, pasta)))

    def _pedir_pasta_nova(self, pasta: Path, nome: str = "") -> tuple[Path, str] | None:
        """Pede o nome do projeto: fica numa pasta nova, com esse nome, dentro desta."""
        nome, ok = QInputDialog.getText(self, "Pasta do projeto",
                                        f"Nome do projeto (fica numa pasta nova, dentro de {pasta}):", text=nome)
        if not ok or not nome.strip():
            return None
        return pasta / nome_de_pasta(nome.strip()), nome.strip()

    def _escolher_pasta(self, titulo: str, nome: str = "") -> tuple[Path, str] | None:
        """O explorador de ficheiros, aberto na pasta dos projetos. Devolve (pasta escolhida, nome do projeto).
        Se a escolhida for a própria pasta dos projetos (ou uma acima dela, ou uma pasta geral, como Documentos), pede
        o nome e o projeto fica numa pasta nova lá dentro: cada projeto na sua pasta."""
        inicio = self.projetos.pasta_dos_projetos() or _documentos()
        escolhida = QFileDialog.getExistingDirectory(self, titulo, str(inicio))
        if not escolhida:
            return None
        pasta = Path(escolhida)
        return self._pedir_pasta_nova(pasta, nome) if self._pasta_de_projetos(pasta) else (pasta, pasta.name)

    def _abrir_ou_criar(self, pasta: Path, nome: str) -> Projeto:
        """O projeto que a pasta já tem (com um aviso) ou um novo, criado nela."""
        p = self.projetos.abrir_pasta(pasta)
        if p is not None:
            self.statusBar().showMessage(f"A pasta {pasta} já tinha o projeto {p.nome}: ficou aberto.", 8000)
            return p
        return self.projetos.criar(nome, pasta)

    def new_project(self) -> None:
        """Abre o explorador de ficheiros na pasta dos projetos: o projeto fica na pasta escolhida (ou numa nova)."""
        escolha = self._escolher_pasta("Novo projeto: escolha a pasta do projeto ou crie uma nova")
        if escolha is None:
            return
        pasta, nome = escolha
        try:
            p = self._abrir_ou_criar(pasta, nome)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Novo projeto", f"Não consegui criar o projeto na pasta {pasta}: {e}")
            return
        self.reload_projects(p.id)

    def open_project(self) -> None:
        inicio = self.projetos.pasta_dos_projetos() or _documentos()
        escolhida = QFileDialog.getExistingDirectory(self, "Abrir projeto: escolha a pasta do projeto", str(inicio))
        if not escolhida:
            return
        pasta = Path(escolhida)
        try:
            p = self.projetos.abrir_pasta(pasta)
            if p is None:
                geral = self._pasta_de_projetos(pasta)  # ex: a pasta dos projetos, em vez da de um deles
                texto = (f"Escolheu a pasta {pasta}, e não a pasta de um projeto.\nCriar um projeto novo, numa pasta "
                         "dentro desta?" if geral else
                         f"A pasta {pasta} ainda não tem um projeto do ArticLab.\nCriar um projeto nesta pasta?")
                if QMessageBox.question(self, "Abrir projeto", texto) != QMessageBox.Yes:
                    return
                escolha = self._pedir_pasta_nova(pasta) if geral else (pasta, pasta.name)
                if escolha is None:
                    return
                p = self._abrir_ou_criar(*escolha)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Abrir projeto", f"Não consegui abrir o projeto da pasta {pasta}: {e}")
            return
        self.reload_projects(p.id)

    def abrir_pasta_do_projeto(self) -> None:
        v = self.vista()
        if v is None:
            return
        if v.project.pasta is None:
            if QMessageBox.question(self, "Pasta do projeto",
                                    f"O projeto {v.project.nome} está guardado na pasta do programa, e não numa pasta "
                                    "sua.\nQuer escolher uma pasta para ele?") == QMessageBox.Yes:
                self.mudar_pasta()
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(v.project.pasta)))

    def mudar_pasta(self) -> None:
        """Passa o projeto aberto para outra pasta (ex: um projeto antigo, guardado na pasta do programa)."""
        v = self.vista()
        if v is None or self._esperar(v):
            return
        p = v.project
        escolha = self._escolher_pasta(f"Escolha a pasta do projeto {p.nome}", p.nome)
        if escolha is None or (p.pasta is not None and _mesma(escolha[0], p.pasta)):
            return
        pasta = escolha[0]
        self._fechar_vista(p.id)
        try:
            self.projetos.mover(p.id, pasta)
            self.statusBar().showMessage(f"O projeto {p.nome} está agora na pasta {pasta}.", 8000)
        except (OSError, LookupError) as e:
            QMessageBox.warning(self, "Mudar o projeto de pasta", f"Não consegui passar o projeto para {pasta}: {e}\n"
                                "O projeto continua onde estava.")
        self.reload_projects(p.id)

    def _esperar(self, v: ProjectView) -> bool:
        if v.ocupado():
            self.statusBar().showMessage("Aguarde: há uma pesquisa a decorrer.", 4000)
        return v.ocupado()

    def rename_project(self) -> None:
        v = self.vista()
        if v is None:
            return
        nome, ok = QInputDialog.getText(self, "Renomear projeto", "Novo nome (a pasta do projeto fica como está):",
                                        text=v.project.nome)
        if ok and nome.strip():
            self.projetos.mudar_nome(v.project.id, nome.strip())
            v.project.nome = nome.strip()
            self._mostrar_projeto()

    def delete_project(self) -> None:
        v = self.vista()
        if v is None or self._esperar(v):
            return
        p = v.project
        onde = (f"\nSai só a base de dados do programa: a pasta {p.pasta} e os seus outros ficheiros ficam."
                if p.pasta else "")
        if QMessageBox.question(self, "Apagar projeto", f"Apagar o projeto {p.nome} neste PC?{onde}\n"
                                "Fica uma cópia de segurança durante 30 dias.") != QMessageBox.Yes:
            return
        self._fechar_vista(p.id)
        self.projetos.apagar(p.id)
        self.atual = None
        self.reload_projects()

    # ------------------------------------------------------------------ definições
    def open_settings(self, aba: int = 0) -> None:
        dlg = SettingsDialog(self.definicoes, self, aba)
        if dlg.exec():
            try:
                self.definicoes.guardar(dlg.cfg)
            except OSError as e:
                QMessageBox.warning(self, "Definições", f"Não consegui guardar tudo: {e}")
            self._fill_engines()
            self.restart_sync()

    # ------------------------------------------------------------------ sincronização P2P
    def start_sync(self) -> None:
        if not self.definicoes.partilha_ligada():
            self._pill(self.sync_label, "")
            return
        try:
            self.sync = self.definicoes.iniciar_partilha(self.projetos.repositorio, self.sync_event.emit)
        except (OSError, ValueError) as e:
            self.sync = None
            self._pill(self.sync_label, "Rede local com erro", "PillWarn", str(e))

    def restart_sync(self) -> None:
        if self.sync:
            self.sync.stop()
            self.sync = None
        self.start_sync()

    def _on_sync_event(self, msg: str) -> None:
        n = len(self.sync.peers) if self.sync else 0
        self._pill(self.sync_label, f"Rede local: {n} PC(s)", "PillOk", msg)
        if msg.startswith("Recebidas"):
            if {p.id for p in self.projetos.lista()} != self._ids_conhecidos:
                self.reload_projects()  # chegou um projeto novo de outro PC: fica no menu Projetos
            for v in self.views.values():
                QTimer.singleShot(0, v.refresh_all)

    def closeEvent(self, e) -> None:
        self.indices.parar()
        if self.sync:
            self.sync.stop()
        for v in self.views.values():
            if v.worker and v.worker.isRunning():
                v.worker.wait(3000)
            v.close_web()
        self.projetos.fechar()
        super().closeEvent(e)
