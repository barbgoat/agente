"""Janela principal: barra de menus, caixas de projeto e seletor de motor sempre visível."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMenuBar, QMessageBox, QPushButton,
                               QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from ..dominio.modelos import MOTORES, outro_motor
from ..dominio.niveis import NIVEIS
from .project_view import ABAS, ProjectView
from .settings_dialog import PAGINAS, SettingsDialog
from .theme import ACCENT, MUTED, icon
from ..dominio.portas import DefinicoesPrograma, Ligacoes, Motor
from ..servicos.definicoes import ServicoDefinicoes
from ..servicos.indices import Indices
from ..servicos.projetos import Projetos

NAME_ROLE = Qt.UserRole + 1


class MainWindow(QMainWindow):
    sync_event = Signal(str)

    def __init__(self, definicoes: ServicoDefinicoes, projetos: Projetos, ligacoes: Ligacoes, logotipo: Path):
        super().__init__()
        self.definicoes = definicoes
        self.projetos = projetos
        self.ligacoes = ligacoes
        self.views: dict[str, ProjectView] = {}
        self.sync = None
        self.setWindowTitle("ArticLab · Pesquisa de Referências")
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
        tl.addWidget(self.barra_menus, 0, Qt.AlignVCenter)
        tl.addStretch()
        tl.addWidget(QLabel("Motor", objectName="FieldLabel"))
        self.engine_box = QComboBox()
        self.engine_box.setMinimumWidth(170)
        self.engine_box.currentIndexChanged.connect(self._engine_changed)
        tl.addWidget(self.engine_box)
        self.engine_status = QLabel(objectName="Pill")
        tl.addWidget(self.engine_status, 0, Qt.AlignVCenter)
        self.sync_label = QLabel("", objectName="Pill")  # só aparece com a rede local ligada
        tl.addWidget(self.sync_label, 0, Qt.AlignVCenter)
        self._fill_engines()

        # ---- barra lateral: projetos
        left = QWidget(objectName="Sidebar")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 16, 12, 12)
        ll.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel("PROJETOS", objectName="SectionTitle"))
        head.addStretch()
        ll.addLayout(head)
        self.plist = QListWidget()
        self.plist.setIconSize(QSize(18, 18))
        self.plist.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plist.setTextElideMode(Qt.ElideRight)
        self.plist.currentItemChanged.connect(self._select_project)
        self.plist.itemDoubleClicked.connect(lambda _: self.rename_project())
        ll.addWidget(self.plist)
        b_new = QPushButton(" Novo projeto", objectName="Primary")
        b_new.setIcon(icon("plus", "#ffffff"))
        b_new.clicked.connect(self.new_project)
        ll.addWidget(b_new)
        row = QHBoxLayout()
        b_ren = QPushButton(" Renomear", objectName="Ghost")
        b_ren.setIcon(icon("pencil", MUTED))
        b_ren.clicked.connect(self.rename_project)
        b_del = QPushButton(" Apagar", objectName="Ghost")
        b_del.setIcon(icon("trash", MUTED))
        b_del.clicked.connect(self.delete_project)
        row.addWidget(b_ren)
        row.addWidget(b_del)
        ll.addLayout(row)

        # ---- conteúdo
        self.stack = QStackedWidget()
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch()
        big = QLabel()
        if logotipo.exists():
            big.setPixmap(QPixmap(str(logotipo)).scaled(120, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        big.setAlignment(Qt.AlignCenter)
        el.addWidget(big)
        t = QLabel("Sem projetos ainda", objectName="EmptyTitle")
        t.setAlignment(Qt.AlignCenter)
        el.addWidget(t)
        s = QLabel("Crie um projeto na barra lateral para começar a pesquisar referências.", objectName="Hint")
        s.setAlignment(Qt.AlignCenter)
        el.addWidget(s)
        el.addStretch()
        self.stack.addWidget(self.empty)
        split = QSplitter()
        split.setHandleWidth(1)
        split.addWidget(left)
        split.addWidget(self.stack)
        split.setSizes([210, 1230])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)  # a lista esconde-se pelo menu Ver (Ctrl+B), não por engano
        self.left = left

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        top.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        cl.addWidget(top)
        cl.addWidget(split, 1)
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
                self._pill(self.engine_status, "Pronto", "PillOk", dica)
            else:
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

    def set_busy(self, on: bool) -> None:
        self.engine_box.setEnabled(not on)
        self.plist.setEnabled(not on)
        self.statusBar().showMessage("A pesquisar…" if on else "Pronto.")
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
        self._acao(m, "Novo projeto…", self.new_project, "Ctrl+N")
        proj(self._acao(m, "Renomear projeto…", self.rename_project))
        proj(self._acao(m, "Apagar projeto…", self.delete_project))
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
        self.a_guiada = proj(self._acao(m, "Pesquisa guiada", lambda: na(lambda v: v.chk_guiada.toggle(), 0),
                                        "Ctrl+G", "Escolher o material e marcar as características", True))
        proj(self._acao(m, "Limpar escolhas da pesquisa guiada", lambda: na(lambda v: v.guiado.limpar(), 0)))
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

        m = menu("&Resultados")
        proj(self._acao(m, "Guardar marcadas", lambda: na(ProjectView.validate_checked, 0), "Ctrl+S",
                        "Grava na base de dados as referências com a caixa marcada"))
        proj(self._acao(m, "Rejeitar selecionadas", lambda: na(ProjectView.reject_selected, 0),
                        dica="As linhas selecionadas deixam de ser sugeridas"))
        proj(self._acao(m, "Limpar resultados", lambda: na(ProjectView.clear_results, 0)))
        m.addSeparator()
        proj(self._acao(m, "Gerar pedidos de preço", lambda: na(ProjectView.generate_drafts, 2),
                        dica="Um rascunho por fornecedor, para copiar: a aplicação nunca envia emails"))

        m = menu("&Ver")
        for i, nome in enumerate(ABAS):
            proj(self._acao(m, nome, lambda i=i: na(lambda v: None, i), f"Ctrl+{i + 1}"))
        m.addSeparator()
        self.a_lista = self._acao(m, "Lista de projetos", self.alternar_lista_projetos, "Ctrl+B", marcavel=True)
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
            livre = not v.ocupado()
            self.a_importar.setEnabled(livre)
            self.a_foto.setEnabled(livre and v.btn_photo.isEnabled())
            for a, chk in ((self.a_guiada, v.chk_guiada), (self.a_comparar, v.chk_compare),
                           (self.a_web, v.chk_web)):
                a.setChecked(chk.isChecked())
        self.a_lista.setChecked(not self.left.isHidden())
        self.a_ecra.setChecked(self.isFullScreen())
        atual = self.engine_box.currentData()
        for mo, a in self.a_motores.items():
            a.setText(self.engine_name(mo))  # o nome muda se trocar de predefinição nas Definições
            a.setChecked(mo == atual)
        self.menu_motor.setEnabled(self.engine_box.isEnabled())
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

    def alternar_lista_projetos(self) -> None:
        self.left.setVisible(self.left.isHidden())
        self._atualizar_menus()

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
        cur = select or (self.plist.currentItem().data(Qt.UserRole) if self.plist.currentItem() else None)
        self.plist.blockSignals(True)
        self.plist.clear()
        for p in self.projetos.lista():
            it = QListWidgetItem(icon("folder", ACCENT), p.nome)
            it.setData(Qt.UserRole, p.id)
            it.setData(NAME_ROLE, p.nome)
            self.plist.addItem(it)
            if p.id == cur:
                self.plist.setCurrentItem(it)
        self.plist.blockSignals(False)
        if self.plist.currentItem() is None and self.plist.count():
            self.plist.setCurrentRow(0)
        self._select_project(self.plist.currentItem(), None)

    def _select_project(self, cur, _prev) -> None:
        if cur is None:
            self.stack.setCurrentWidget(self.empty)
        else:
            pid = cur.data(Qt.UserRole)
            if pid not in self.views:
                p = self.projetos.obter(pid)
                self.views[pid] = ProjectView(p, self.projetos, self)
                self.stack.addWidget(self.views[pid])
            self.stack.setCurrentWidget(self.views[pid])
        self._atualizar_menus()

    def new_project(self) -> None:
        nome, ok = QInputDialog.getText(self, "Novo projeto", "Nome do projeto:")
        if ok and nome.strip():
            p = self.projetos.criar(nome.strip())
            self.reload_projects(p.id)

    def rename_project(self) -> None:
        it = self.plist.currentItem()
        if not it:
            return
        pid = it.data(Qt.UserRole)
        nome, ok = QInputDialog.getText(self, "Renomear", "Novo nome:", text=it.data(NAME_ROLE))
        if ok and nome.strip():
            self.projetos.mudar_nome(pid, nome.strip())
            if pid in self.views:
                self.views[pid].project.nome = nome.strip()
            self.reload_projects(pid)

    def delete_project(self) -> None:
        it = self.plist.currentItem()
        if not it:
            return
        if QMessageBox.question(self, "Apagar projeto",
                                f"Apagar o projeto {it.data(NAME_ROLE)} e a sua base de dados neste PC?\n"
                                "Fica uma cópia de segurança durante 30 dias.") != QMessageBox.Yes:
            return
        pid = it.data(Qt.UserRole)
        v = self.views.pop(pid, None)
        if v:
            v.close_web()
            self.stack.removeWidget(v)
            v.deleteLater()
        self.projetos.apagar(pid)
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
            existing = {self.plist.item(i).data(Qt.UserRole) for i in range(self.plist.count())}
            if {p.id for p in self.projetos.lista()} != existing:
                self.reload_projects()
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
