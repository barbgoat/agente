"""Tabela de resultados com checkbox por linha, filtros e cores por estado."""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QInputDialog, QLineEdit, QMenu,
                               QPushButton, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..dominio.modelos import FALTA_CONFIRMAR, IGUAL, MUITO_PARECIDO, NAO_ENCONTRADO, NAO_SERVE, nivel
from ..servicos.validacao import MOTIVOS, OUTRO_MOTIVO, can_reject, can_validate, escrever_referencia, pode_escrever_referencia
from .theme import ACCENT_HOVER, DANGER, MUTED, OK, VIOLET, WARN, icon

# ordem fixa do output
COLS = [
    ("", None), ("Referência", "referencia"), ("Marca", "marca"), ("Fornecedor", "fornecedor"),
    ("Descrição", "descricao"), ("Preço", "preco"), ("Datasheet", "datasheet"), ("Página", "link"),
    ("Resultado", "confianca"), ("Qtd.", "quantidade"), ("Material pedido", "pedido"), ("Motor", "motor"),
    ("Dúvida", "duvida"),
]
C_DESCRICAO, L_DESCRICAO, L_DUVIDA = 4, 180, 150  # a descrição cresce com a janela; mínimos em px
C_MOTOR = [k for _, k in COLS].index("motor")
LARANJA = "#f0883e"
CONF_COLORS = {IGUAL: OK, FALTA_CONFIRMAR: LARANJA, MUITO_PARECIDO: VIOLET, NAO_ENCONTRADO: DANGER}
# os resultados que a tabela mostra e filtra (os Não serve não aparecem: ficam para "N excluídos")
RESULTADOS = (IGUAL, FALTA_CONFIRMAR, MUITO_PARECIDO, NAO_ENCONTRADO)
POR_LER = "A loja ainda não mostrou a referência deste produto: clique duas vezes na linha para a ler na página."
STATE_BG = {"validado": QColor("#12301d"), "rejeitado": QColor("#3a1a1d")}


class ResultsTable(QWidget):
    selection_changed = Signal()
    mudou = Signal()  # linhas, caixas marcadas ou seleção: para os botões por baixo da tabela

    def __init__(self, titulo: str = "", parent=None):
        super().__init__(parent)
        self.rows: list[dict] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.header = QLabel(titulo, objectName="CardTitle")
        self.header.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)  # um título comprido não alarga a janela
        self.b_filtros = QPushButton("Filtrar", objectName="Ghost", checkable=True)
        self.b_filtros.setToolTip("Mostrar ou esconder os filtros (ao esconder, voltam a ver-se todas as linhas)")
        self.b_filtros.toggled.connect(self._mostrar_filtros)
        topo = QHBoxLayout()
        topo.addWidget(self.header, 1)
        topo.addWidget(self.b_filtros)
        lay.addLayout(topo)

        self.filtros = QWidget()
        filt = QHBoxLayout(self.filtros)
        filt.setContentsMargins(0, 0, 0, 0)
        self.f_text = QLineEdit(placeholderText="Filtrar por referência, marca, descrição ou fornecedor")
        self.f_text.addAction(icon("search", MUTED), QLineEdit.LeadingPosition)
        self.f_conf = QComboBox()
        self.f_conf.addItems(["Todos os resultados", *RESULTADOS])
        self.f_state = QComboBox()
        self.f_state.addItems(["Todos os estados", "Por validar", "Validados", "Rejeitados"])
        filt.addWidget(self.f_text, 1)
        filt.addWidget(self.f_conf)
        filt.addWidget(self.f_state)
        # 5.6: no máximo `por_grupo` linhas por grupo; as outras com "Mais N"
        self.ver_mais = False
        self.b_mais = QPushButton()
        self.b_mais.setToolTip("Mostrar as outras linhas de cada grupo")
        self.b_mais.clicked.connect(self._alternar_mais)
        self.b_mais.hide()
        filt.addWidget(self.b_mais)
        self.f_text.textChanged.connect(self.apply_filter)
        self.f_conf.currentIndexChanged.connect(self.apply_filter)
        self.f_state.currentIndexChanged.connect(self.apply_filter)
        self.filtros.hide()
        lay.addWidget(self.filtros)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels([c[0] for c in COLS])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setStretchLastSection(True)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, w in enumerate([36, 130, 100, 112, 180, 158, 88, 76, 96, 48, 170, 90]):
            self.table.setColumnWidth(i, w)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.cellDoubleClicked.connect(self._open_cell)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.table.itemSelectionChanged.connect(self.mudou)
        self.table.itemChanged.connect(lambda it: it.column() == 0 and self.mudou.emit())
        self.table.setColumnHidden(C_MOTOR, True)  # só interessa ao comparar
        self.vazio = QLabel("Os resultados aparecem aqui.\nResponda às perguntas à esquerda ou escreva o que procura.",
                            objectName="Hint", alignment=Qt.AlignCenter)
        self.pilha = QStackedWidget()
        self.pilha.addWidget(self.vazio)
        self.pilha.addWidget(self.table)
        lay.addWidget(self.pilha, 1)
        self._atualizar_vazio()
        self.on_validate = None   # callbacks definidos pela vista do projeto
        self.on_reject = None
        self.on_ler = None        # lê na loja a referência das opções que ainda não a têm
        self.on_avaliar = None    # junta a linha aos casos da avaliação (menu: "Juntar à avaliação")
        self.on_processo = None   # mostra como se chegou a uma linha (o que se entendeu, onde se procurou, cada medida)
        self.pedir_referencia = self._pedir_referencia  # nos testes, substitui-se a caixa de texto
        self.pedir_motivo = self._pedir_motivo
        self.engine_name = None   # motor -> nome legível (ex: "openai" -> "OpenRouter")

    # ------------------------------------------------------------------ dados
    def clear(self) -> None:
        self.rows = []
        self.table.setRowCount(0)
        self._atualizar_vazio()

    def _atualizar_vazio(self) -> None:
        self.pilha.setCurrentWidget(self.table if self.rows else self.vazio)
        self.b_filtros.setVisible(bool(self.rows))
        if not self.rows:
            self.b_filtros.setChecked(False)
        self.mudou.emit()

    def _mostrar_filtros(self, on: bool) -> None:
        self.filtros.setVisible(on)
        if on:
            self.f_text.setFocus()
        else:  # nunca ficam linhas escondidas por um filtro que não se vê
            self.f_text.clear()
            self.f_conf.setCurrentIndex(0)
            self.f_state.setCurrentIndex(0)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._alargar_descricao()

    def _alargar_descricao(self) -> None:
        """Em ecrãs largos, o espaço livre vai para a descrição (a última coluna fica com o que precisa)."""
        outras = sum(self.table.columnWidth(c) for c in range(len(COLS) - 1)
                     if c != C_DESCRICAO and not self.table.isColumnHidden(c))
        self.table.setColumnWidth(C_DESCRICAO, max(L_DESCRICAO, self.pilha.width() - outras - L_DUVIDA))

    def mostrar_motor(self, on: bool) -> None:
        self.table.setColumnHidden(C_MOTOR, not on)
        self._alargar_descricao()

    def add_results(self, results: list[dict]) -> None:
        for r in results:
            r.setdefault("_estado", None)
            self.rows.append(r)
            self._add_row(r)
        self.apply_filter()
        self._atualizar_vazio()

    def _add_row(self, r: dict) -> None:
        i = self.table.rowCount()
        self.table.insertRow(i)
        self._preencher(i, r)

    def atualizar(self, linhas: list[dict]) -> None:
        """Volta a mostrar estas linhas (ex: a referência foi lida na página da loja)."""
        for r in linhas:
            if r in self.rows:
                self._preencher(self.rows.index(r), r)
        self.apply_filter()
        self.mudou.emit()

    def _preencher(self, i: int, r: dict) -> None:
        chk = QTableWidgetItem()
        if can_validate(r):
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Unchecked)
        else:
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(i, 0, chk)
        for c, (_, key) in enumerate(COLS[1:], 1):
            v = r.get(key)
            if key == "preco" and v:
                v = f"{v} ({r.get('data') or ''})".replace(" ()", "")
            elif key in ("link", "datasheet") and v:
                v = "Abrir"
            elif key == "referencia" and not v:
                v = "n/d"
            elif key == "quantidade" and v is not None:
                v = f"{v:g}"
            elif key == "motor" and r.get("origem") == "local":
                v = "base local"
            elif key == "motor" and v and self.engine_name:
                v = self.engine_name(v)
            if key == "confianca":
                v = nivel(v)  # os registos antigos ("provável", "alternativa"): o nome de hoje (4.12)
            item = QTableWidgetItem("" if v is None else str(v))
            if key in ("link", "datasheet") and r.get(key):
                item.setToolTip(r[key])
                item.setIcon(icon("link", ACCENT_HOVER))
                item.setForeground(QColor(ACCENT_HOVER))
            if key == "confianca":
                item.setForeground(QColor(CONF_COLORS.get(nivel(r.get("confianca")), MUTED)))
                if r.get("porque"):
                    item.setToolTip(r["porque"])
            if key in ("marca", "fornecedor", "descricao", "preco", "duvida", "pedido") and v:
                item.setToolTip(str(v))
            if r.get("alerta") and key in ("confianca", "duvida"):  # o código ou a medida do pedido pode estar errado
                item.setForeground(QColor(DANGER))
                item.setToolTip(r["alerta"])
                f = item.font()
                f.setBold(True)
                item.setFont(f)
                if key == "confianca":
                    item.setIcon(icon("eye", DANGER))
            if key == "referencia":
                f = item.font()
                f.setBold(True)
                item.setFont(f)
                if r.get("verificado") is False:
                    item.setForeground(QColor(WARN))
                    item.setToolTip("Código não confirmado nas fontes consultadas")
                elif r.get("referencia") == NAO_ENCONTRADO:
                    item.setForeground(QColor(MUTED))
                elif not r.get("referencia"):
                    item.setForeground(QColor(MUTED))
                    item.setToolTip(r.get("duvida") or "" if r.get("origem") == "exa" else POR_LER)
            self.table.setItem(i, c, item)
        self._paint(i)

    def _paint(self, i: int) -> None:
        r = self.rows[i]
        bg = STATE_BG.get(r.get("_estado"))
        for c in range(self.table.columnCount()):
            it = self.table.item(i, c)
            if it:
                it.setBackground(bg if bg else QColor(0, 0, 0, 0))
        chk = self.table.item(i, 0)
        if r.get("_estado") and chk:
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setData(Qt.CheckStateRole, None)
            ok = r["_estado"] == "validado"
            chk.setIcon(icon("check", OK) if ok else icon("x", DANGER))
            chk.setToolTip("Guardada na base de dados" if ok else "Rejeitada")

    def _pedir_referencia(self, r: dict) -> str | None:
        texto, ok = QInputDialog.getText(self, "Guardar referência", "Referência vista na página (ex.: a do fabricante):")
        return texto if ok else None

    def _guardar_escrita(self, r: dict) -> None:
        """Linha sem referência: o utilizador escreve o código que viu na página, e guarda-se como as outras."""
        if escrever_referencia(r, self.pedir_referencia(r) or ""):
            self.atualizar([r])
            if self.on_validate:
                self.on_validate([r])

    def _pedir_motivo(self, r: dict) -> str | None:
        texto, ok = QInputDialog.getText(self, "Rejeitar", "Porque não serve?")
        return texto if ok else None

    def _rejeitar(self, r: dict, motivo: str) -> None:
        if motivo == OUTRO_MOTIVO:
            motivo = " ".join((self.pedir_motivo(r) or "").split())
            if not motivo:
                return  # cancelou: não se rejeita
        r["motivo"] = "" if motivo == "Sem motivo" else motivo
        if self.on_reject:
            self.on_reject([r])

    def mark(self, r: dict, estado: str) -> None:
        r["_estado"] = estado
        self._paint(self.rows.index(r))
        self.apply_filter()
        self.mudou.emit()

    def remover(self, linhas: list[dict]) -> None:
        """Tira estas linhas da tabela (ex: o "não encontrado" de um material que a pesquisa na Web encontrou)."""
        for r in linhas:
            i = next((k for k, x in enumerate(self.rows) if x is r), None)
            if i is not None:
                self.rows.pop(i)
                self.table.removeRow(i)
        self._atualizar_vazio()

    def checked(self) -> list[dict]:
        return [r for i, r in enumerate(self.rows)
                if not r.get("_estado") and self.table.item(i, 0).checkState() == Qt.Checked]

    def selected(self) -> list[dict]:
        idx = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.rows[i] for i in idx]

    def visible_rows(self) -> list[dict]:
        return [r for i, r in enumerate(self.rows) if not self.table.isRowHidden(i)]

    # ------------------------------------------------------------------ filtros
    def apply_filter(self) -> None:
        text = self.f_text.text().strip().lower()
        conf = self.f_conf.currentText() if self.f_conf.currentIndex() > 0 else None
        state = self.f_state.currentIndex()
        for i, r in enumerate(self.rows):
            hay = " ".join(str(r.get(k) or "") for k in ("referencia", "marca", "fornecedor", "descricao",
                                                          "pedido", "duvida")).lower()
            ok = (not text or text in hay) and (not conf or nivel(r.get("confianca")) == conf)
            ok = ok and nivel(r.get("confianca")) != NAO_SERVE and not r.get("excluido")
            ok = ok and (self.ver_mais or not r.get("mais"))
            if state == 1:
                ok = ok and not r.get("_estado")
            elif state == 2:
                ok = ok and r.get("_estado") == "validado"
            elif state == 3:
                ok = ok and r.get("_estado") == "rejeitado"
            self.table.setRowHidden(i, not ok)
        n_mais = sum(1 for r in self.rows if r.get("mais") and not r.get("excluido"))
        self.b_mais.setText("Mostrar menos" if self.ver_mais else f"Mais {n_mais}")
        self.b_mais.setVisible(n_mais > 0)

    def _alternar_mais(self) -> None:
        self.ver_mais = not self.ver_mais
        self.apply_filter()

    # ------------------------------------------------------------------ interação
    def _open_cell(self, row: int, col: int) -> None:
        r = self.rows[row]
        key = COLS[col][1]
        url = r.get(key) if key in ("link", "datasheet") else None
        if url:
            QDesktopServices.openUrl(QUrl(url))
        elif self._por_ler([r]) and self.on_ler:
            self.on_ler([r])

    @staticmethod
    def _por_ler(linhas: list[dict]) -> list[dict]:
        # as páginas de fabricantes (pesquisa na Web) não são lojas: a referência não se lê assim
        return [r for r in linhas if not r.get("referencia") and r.get("link") and not r.get("_estado")
                and r.get("origem") != "exa"]

    def _menu(self, pos) -> None:
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        m = QMenu(self)
        self._preencher_menu(m, self.rows[row])
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _preencher_menu(self, m: QMenu, r: dict) -> None:
        if can_validate(r) and not r.get("_estado"):
            a = QAction(icon("check", OK), "Guardar esta referência", m)
            a.triggered.connect(lambda: self.on_validate and self.on_validate([r]))
            m.addAction(a)
        if self.on_avaliar and r.get("pedido") and r.get("referencia") and r["referencia"] != NAO_ENCONTRADO:
            v = QAction(icon("plus"), "Juntar à avaliação", m)
            v.setToolTip("Junta este pedido e esta referência aos casos da avaliação da pesquisa (avaliacao.csv)")
            v.triggered.connect(lambda: self.on_avaliar(r))
            m.addAction(v)
        if pode_escrever_referencia(r) and not r.get("_estado"):
            e = QAction(icon("check", OK), "Guardar, escrevendo a referência...", m)
            e.setToolTip("A página não deu o código: escreva o que viu nela (ex.: a referência do fabricante)")
            e.triggered.connect(lambda: self._guardar_escrita(r))
            m.addAction(e)
        if can_reject(r) and not r.get("_estado"):  # com o motivo: fica registado (e vai para a avaliação)
            sub = m.addMenu(icon("x", DANGER), "Rejeitar (não voltar a sugerir)")
            for motivo in (*MOTIVOS, OUTRO_MOTIVO, "Sem motivo"):
                b = QAction(motivo, sub)
                b.triggered.connect(lambda _=False, mo=motivo: self._rejeitar(r, mo))
                sub.addAction(b)
        for label, key in (("Abrir página de origem", "link"), ("Abrir datasheet", "datasheet")):
            if r.get(key):
                a = QAction(icon("link"), label, m)
                a.triggered.connect(lambda _=False, u=r[key]: QDesktopServices.openUrl(QUrl(u)))
                m.addAction(a)
        por_ler = self._por_ler(self.selected() if r in self.selected() else [r])
        if por_ler and self.on_ler:
            texto = "Ler a referência na loja" + (f" ({len(por_ler)})" if len(por_ler) > 1 else "")
            a = QAction(icon("search"), texto, m)
            a.triggered.connect(lambda: self.on_ler(por_ler))
            m.addAction(a)
        if self.on_processo and r.get("pedido"):
            a = QAction(icon("eye"), "Ver como foi decidido", m)
            a.triggered.connect(lambda: self.on_processo(r))
            m.addAction(a)
        c = QAction(icon("copy"), "Copiar referência", m)
        c.triggered.connect(lambda: QGuiApplication.clipboard().setText(r.get("referencia") or ""))
        m.addAction(c)
