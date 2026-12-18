"""Tabela de resultados: uma caixa por linha (Guardar e Rejeitar trabalham com as marcadas), o resultado como etiqueta
de cor, os links como ícones e só as colunas que ajudam (as outras no menu Colunas)."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon,
                           QPainter, QPen)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QHBoxLayout, QHeaderView, QLabel, QInputDialog,
                               QLineEdit, QMenu, QPushButton, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate,
                               QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..dominio.modelos import (FALTA_CONFIRMAR, IGUAL, MOTOR_DE_BUSCA, MRO, MUITO_PARECIDO, NAO_ENCONTRADO, NAO_SERVE,
                               nivel, SEM_MRO, seccao_da_linha)
from ..servicos.validacao import MOTIVOS, OUTRO_MOTIVO, can_reject, can_validate, escrever_referencia, pode_escrever_referencia
from .theme import ACCENT_HOVER, DANGER, MUTED, OK, SURFACE_2, TEXT, VIOLET, WARN, icon

# a ordem das colunas. Material pedido e Qtd. só aparecem numa lista de materiais; Dúvida e Motor, a pedido (menu
# Colunas) ou ao comparar os motores. A dúvida vê-se também na dica do resultado e no "Porquê?".
COLS = [
    ("", None), ("Material pedido", "pedido"), ("Qtd.", "quantidade"), ("Resultado", "confianca"),
    ("Referência", "referencia"), ("Descrição", "descricao"), ("Marca", "marca"), ("Preço", "preco"),
    ("Fornecedor", "fornecedor"), ("Links", "link"), ("Dúvida", "duvida"), ("Motor", "motor"),
]
CHAVES = [k for _, k in COLS]
C_RESULTADO, C_REFERENCIA, C_DESCRICAO, C_LINKS, C_MOTOR = (
    CHAVES.index(k) for k in ("confianca", "referencia", "descricao", "link", "motor"))
# larguras em px; a da descrição é o mínimo (fica com o espaço livre). Por omissão cabem num portátil com a pesquisa à vista
LARGURAS = [36, 160, 48, 118, 130, 180, 96, 80, 104, 56, 220, 100]
L_DESCRICAO = LARGURAS[C_DESCRICAO]
NO_MENU = ("pedido", "quantidade", "marca", "preco", "fornecedor", "link", "duvida", "motor")  # menu Colunas
LARANJA = "#f0883e"
CONF_COLORS = {IGUAL: OK, FALTA_CONFIRMAR: LARANJA, MUITO_PARECIDO: VIOLET, NAO_ENCONTRADO: DANGER}
# os resultados que a tabela mostra e filtra (os Não serve não aparecem: ficam para "N excluídos")
RESULTADOS = (IGUAL, FALTA_CONFIRMAR, MUITO_PARECIDO, NAO_ENCONTRADO)
# 6.8: as secções da tabela, uma por fase da pesquisa, pela ordem em que se fazem
SECCOES = {MRO: "Fase 1  ·  MRO", SEM_MRO: "Fase 2  ·  Sem MRO", MOTOR_DE_BUSCA: "Fase 3  ·  Motor de busca"}
POR_LER = "A loja ainda não mostrou a referência deste produto: clique duas vezes na linha para a ler na página."
SO_REJEITAR = "Sem referência: marcada, conta só para Rejeitar"
SEM_MOTIVO = "Sem motivo"
MOTIVOS_MENU = (*MOTIVOS, OUTRO_MOTIVO, SEM_MOTIVO)
STATE_BG = {"validado": QColor("#12301d"), "rejeitado": QColor("#3a1a1d")}


def encher_motivos(m: QMenu, escolher) -> None:
    """Os motivos para rejeitar: iguais no botão direito, no botão por baixo da tabela e no menu Resultados."""
    for motivo in MOTIVOS_MENU:
        a = QAction(motivo, m)
        a.triggered.connect(lambda _=False, mo=motivo: escolher(mo))
        m.addAction(a)


def _cor(idx) -> QColor:
    b = idx.data(Qt.ForegroundRole)
    return b.color() if isinstance(b, QBrush) else QColor(b) if b else QColor(MUTED)


class _Celula(QStyledItemDelegate):
    def _fundo(self, p, opt, idx) -> QStyleOptionViewItem:
        """Desenha o fundo da célula (estado, seleção) sem texto nem ícone; devolve as opções com o texto e o ícone."""
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        limpo = QStyleOptionViewItem(o)
        limpo.text = ""
        limpo.icon = QIcon()
        estilo = o.widget.style() if o.widget else QApplication.style()
        estilo.drawControl(QStyle.CE_ItemViewItem, limpo, p, o.widget)
        return o


class Etiqueta(_Celula):
    """O resultado como etiqueta de cor: Igual a verde, Falta confirmar a laranja, Muito parecido a violeta, Não
    encontrado a vermelho (com o olho, se o pedido pode estar errado)."""

    def paint(self, p, opt, idx) -> None:
        o = self._fundo(p, opt, idx)
        if not o.text:
            return
        cor = _cor(idx)
        f = QFont(o.font)
        if f.pointSizeF() > 0:
            f.setPointSizeF(max(7.0, f.pointSizeF() - 1))
        f.setWeight(QFont.DemiBold)
        fm = QFontMetrics(f)
        area = o.rect.adjusted(6, 0, -6, 0)
        h = min(area.height() - 8, fm.height() + 6)
        lado = 0 if o.icon.isNull() else 14
        largura = min(area.width(), fm.horizontalAdvance(o.text) + 16 + (lado + 4 if lado else 0))
        caixa = QRectF(area.x(), area.center().y() - h / 2 + 1, largura, h)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        fundo, borda = QColor(cor), QColor(cor)
        fundo.setAlpha(40)
        borda.setAlpha(140)
        p.setPen(QPen(borda, 1))
        p.setBrush(fundo)
        p.drawRoundedRect(caixa.adjusted(0.5, 0.5, -0.5, -0.5), h / 2, h / 2)
        x = caixa.x() + 8
        if lado:
            o.icon.paint(p, QRect(int(x), int(caixa.center().y() - lado / 2), lado, lado))
            x += lado + 4
        resto = int(caixa.right() - 8 - x)
        p.setFont(f)
        p.setPen(cor)
        p.drawText(QRectF(x, caixa.y(), resto, h), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(o.text, Qt.ElideRight, resto))
        p.restore()


class Links(_Celula):
    """Página e datasheet: um ícone cada, sempre no mesmo sítio; um clique abre."""
    ALVOS = (("link", "link"), ("datasheet", "file"))  # (chave, ícone)
    LADO, PASSO = 16, 24

    def __init__(self, tabela: "ResultsTable"):
        super().__init__(tabela.table)
        self.tabela = tabela
        self._ultimo = ("", 0.0)
        self._icones = {k: icon(nome, ACCENT_HOVER) for k, nome in self.ALVOS}

    def alvos(self, rect: QRect, r: dict) -> list[tuple[QRect, str]]:
        y = rect.center().y() - self.LADO // 2 + 1
        return [(QRect(rect.x() + 8 + i * self.PASSO, y, self.LADO, self.LADO), k)
                for i, (k, _) in enumerate(self.ALVOS) if r.get(k)]

    def paint(self, p, opt, idx) -> None:
        self._fundo(p, opt, idx)
        if idx.row() >= len(self.tabela.rows):
            return  # o título de uma secção
        for caixa, k in self.alvos(opt.rect, self.tabela.rows[idx.row()]):
            self._icones[k].paint(p, caixa)

    def editorEvent(self, ev, model, opt, idx) -> bool:
        if ev.type() not in (QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) or ev.button() != Qt.LeftButton:
            return False
        if idx.row() >= len(self.tabela.rows):
            return False
        r = self.tabela.rows[idx.row()]
        pos = ev.position().toPoint()
        chave = next((k for caixa, k in self.alvos(opt.rect, r) if caixa.adjusted(-4, -8, 4, 8).contains(pos)), None)
        if chave is None:
            return False
        agora = time.monotonic()
        repetido = r[chave] == self._ultimo[0] and agora - self._ultimo[1] < QApplication.doubleClickInterval() / 1000
        if ev.type() == QEvent.MouseButtonRelease and not repetido:  # o duplo clique não abre duas vezes
            self._ultimo = (r[chave], agora)
            self.tabela.abrir(r[chave])
        return True


class ResultsTable(QWidget):
    selection_changed = Signal()
    mudou = Signal()  # linhas, caixas marcadas ou seleção: para os botões por baixo da tabela

    def __init__(self, titulo: str = "", parent=None, fases: bool = False):
        """fases: divide a tabela numa secção por fase da pesquisa (6.8). Os títulos das secções são as últimas linhas da
        tabela do Qt, postas no sítio só à vista: a linha i da tabela é sempre self.rows[i]."""
        super().__init__(parent)
        self.fases = fases
        self.rows: list[dict] = []
        self._escolha: dict[str, bool] = {}  # colunas mostradas ou escondidas à mão (menu Colunas)
        self._comparar = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.header = QLabel(titulo, objectName="CardTitle")
        self.header.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)  # um título comprido não alarga a janela
        self.b_colunas = QPushButton("Colunas", objectName="Ghost")
        self.b_colunas.setToolTip("Mostrar ou esconder colunas (Material pedido, Dúvida, Motor...)")
        self.menu_colunas = QMenu(self.b_colunas)
        self.a_colunas: dict[str, QAction] = {}
        for nome, k in COLS:
            if k in NO_MENU:
                a = QAction(nome, self.menu_colunas, checkable=True)
                a.toggled.connect(lambda on, k=k: self._escolher_coluna(k, on))
                self.menu_colunas.addAction(a)
                self.a_colunas[k] = a
        self.menu_colunas.aboutToShow.connect(self._marcar_menu_colunas)
        self.b_colunas.setMenu(self.menu_colunas)
        self.b_filtros = QPushButton("Filtrar", objectName="Ghost", checkable=True)
        self.b_filtros.setToolTip("Mostrar ou esconder os filtros (ao esconder, voltam a ver-se todas as linhas)")
        self.b_filtros.toggled.connect(self._mostrar_filtros)
        topo = QHBoxLayout()
        topo.addWidget(self.header, 1)
        topo.addWidget(self.b_colunas)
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
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)  # escolher várias: com as caixas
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
        h.setContextMenuPolicy(Qt.CustomContextMenu)
        h.customContextMenuRequested.connect(lambda pos: self.menu_colunas.exec(h.mapToGlobal(pos)))
        for i, w in enumerate(LARGURAS):
            self.table.setColumnWidth(i, w)
        self._etiqueta = Etiqueta(self.table)
        self._links = Links(self)
        self.table.setItemDelegateForColumn(C_RESULTADO, self._etiqueta)
        self.table.setItemDelegateForColumn(C_LINKS, self._links)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.cellDoubleClicked.connect(self._open_cell)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.table.itemSelectionChanged.connect(self.mudou)
        self.table.itemChanged.connect(lambda it: it.column() == 0 and self.mudou.emit())
        self.vazio = QLabel("Os resultados aparecem aqui.\nResponda às perguntas à esquerda ou escreva o que procura.",
                            objectName="Hint", alignment=Qt.AlignCenter)
        self.pilha = QStackedWidget()
        self.pilha.addWidget(self.vazio)
        self.pilha.addWidget(self.table)
        lay.addWidget(self.pilha, 1)
        self.on_validate = None   # callbacks definidos pela vista do projeto
        self.on_reject = None
        self.on_ler = None        # lê na loja a referência das opções que ainda não a têm
        self.on_avaliar = None    # junta a linha aos casos da avaliação (menu: "Juntar à avaliação")
        self.on_processo = None   # mostra como se chegou a uma linha (o que se entendeu, onde se procurou, cada medida)
        self.pedir_referencia = self._pedir_referencia  # nos testes, substitui-se a caixa de texto
        self.pedir_motivo = self._pedir_motivo
        self.abrir = lambda url: QDesktopServices.openUrl(QUrl(url))  # nos testes, não abre o navegador
        self.engine_name = None   # motor -> nome legível (ex: "openai" -> "OpenRouter")
        self._aplicar_colunas()
        self._atualizar_vazio()

    # ------------------------------------------------------------------ colunas
    def _automatica(self, k: str) -> bool:
        """Sem escolha à mão: as colunas que ajudam com estas linhas."""
        if k == "pedido":
            return len({r.get("pedido") for r in self.rows}) > 1  # uma lista de materiais
        if k == "quantidade":
            return any(r.get("quantidade") is not None for r in self.rows)
        if k == "motor":
            return self._comparar
        return k != "duvida"

    def coluna_visivel(self, k: str) -> bool:
        return not self.table.isColumnHidden(CHAVES.index(k))

    def _aplicar_colunas(self) -> None:
        for k in NO_MENU:
            self.table.setColumnHidden(CHAVES.index(k), not self._escolha.get(k, self._automatica(k)))
        self._marcar_menu_colunas()  # o menu mostra sempre o que se vê
        self._alargar_descricao()

    def _escolher_coluna(self, k: str, on: bool) -> None:
        if self.coluna_visivel(k) != on:
            self._escolha[k] = on
            self._aplicar_colunas()

    def _marcar_menu_colunas(self) -> None:
        for k, a in self.a_colunas.items():
            a.blockSignals(True)
            a.setChecked(self.coluna_visivel(k))
            a.blockSignals(False)

    def mostrar_motor(self, on: bool) -> None:
        self._comparar = on
        self._aplicar_colunas()

    # ------------------------------------------------------------------ dados
    def clear(self) -> None:
        self.rows = []
        self.table.clearSpans()
        self.table.setRowCount(0)
        self._aplicar_colunas()
        self._atualizar_vazio()

    def _atualizar_vazio(self) -> None:
        self.pilha.setCurrentWidget(self.table if self.rows else self.vazio)
        self.b_filtros.setVisible(bool(self.rows))
        self.b_colunas.setVisible(bool(self.rows))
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
        """O espaço livre vai para a descrição. A última coluna à vista estica-se: conta com a largura dela."""
        visiveis = [c for c in range(len(COLS)) if not self.table.isColumnHidden(c)]
        ultima = visiveis[-1]
        outras = sum(LARGURAS[c] if c == ultima else self.table.columnWidth(c) for c in visiveis if c != C_DESCRICAO)
        reserva = self.table.verticalScrollBar().sizeHint().width() + 2 * self.table.frameWidth()
        self.table.setColumnWidth(C_DESCRICAO, max(L_DESCRICAO, self.pilha.width() - outras - reserva))

    def _tirar_seccoes(self) -> None:
        """Só as linhas dos resultados, pela ordem de self.rows."""
        if self.fases:
            self.table.clearSpans()
            self.table.setRowCount(len(self.rows))

    def _por_seccoes(self) -> None:
        """Os títulos das fases e, à vista, as linhas de cada uma a seguir ao seu título."""
        if not self.fases or not self.rows:
            return
        n = len(self.rows)
        self.table.setRowCount(n + len(SECCOES))
        ordem = []
        for i, (fase, titulo) in enumerate(SECCOES.items(), n):
            it = QTableWidgetItem(titulo)
            it.setFlags(Qt.ItemIsEnabled)  # não se escolhe nem se marca
            it.setForeground(QColor(TEXT))
            it.setBackground(QColor(SURFACE_2))
            f = it.font()
            f.setBold(True)
            it.setFont(f)
            self.table.setItem(i, 0, it)
            self.table.setSpan(i, 0, 1, len(COLS))
            ordem += [i, *(k for k, r in enumerate(self.rows) if seccao_da_linha(r) == fase)]
        cab = self.table.verticalHeader()
        for visual, logica in enumerate(ordem):
            if cab.visualIndex(logica) != visual:
                cab.moveSection(cab.visualIndex(logica), visual)

    def sem_linhas(self) -> dict | None:
        """Pesquisou-se e não há nenhuma linha à vista: a do "não encontrado", para o "Porquê?"."""
        if not self.fases or any(r.get("referencia") != NAO_ENCONTRADO for r in self.rows):
            return None
        return self.rows[-1] if self.rows else None

    def add_results(self, results: list[dict]) -> None:
        self._tirar_seccoes()
        for r in results:
            r.setdefault("_estado", None)
            self.rows.append(r)
            self._add_row(r)
        self._por_seccoes()
        self.apply_filter()
        self._aplicar_colunas()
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
        if can_reject(r):  # a caixa escolhe a linha: Guardar e Rejeitar trabalham com as marcadas
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Unchecked)
            if not can_validate(r):
                chk.setToolTip(SO_REJEITAR)
        else:
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(i, 0, chk)
        for c, (_, key) in enumerate(COLS[1:], 1):
            self.table.setItem(i, c, self._celula(r, key))
        self._paint(i)

    def _celula(self, r: dict, key: str) -> QTableWidgetItem:
        v = r.get(key)
        if key == "confianca":
            v = nivel(v)  # os registos antigos ("provável", "alternativa"): o nome de hoje (4.12)
        elif key == "link":
            v = None  # os ícones desenha-os o delegado Links
        elif key == "referencia" and not v:
            # o código da loja diz-se que é da loja: não é a referência do fabricante (1.7)
            v = f"Loja: {r['codigo_loja']}" if r.get("origem") == "exa" and r.get("codigo_loja") else "n/d"
        elif key == "quantidade" and v is not None:
            v = f"{v:g}"
        elif key == "motor" and r.get("origem") == "local":
            v = "base local"
        elif key == "motor" and v and self.engine_name:
            v = self.engine_name(v)
        item = QTableWidgetItem("" if v is None else str(v))
        if key in ("marca", "fornecedor", "descricao", "duvida", "pedido") and v:
            item.setToolTip(str(v))
        elif key == "preco" and v:
            item.setToolTip(f"{v}, visto em {r['data']}" if r.get("data") else str(v))
        elif key == "link":
            item.setToolTip("\n".join(f"{nome}: {r[k]}" for nome, k in (("Página", "link"), ("Datasheet", "datasheet"))
                                      if r.get(k)))
        elif key == "confianca":
            item.setForeground(QColor(CONF_COLORS.get(v, MUTED)))
            item.setToolTip("\n".join(x for x in (r.get("alerta"), r.get("porque"),
                                                  r.get("duvida") and f"Dúvida: {r['duvida']}") if x))
            if r.get("alerta"):  # o código ou a medida do pedido pode estar errado
                item.setForeground(QColor(DANGER))
                item.setIcon(icon("eye", DANGER))
        if key == "duvida" and r.get("alerta"):
            item.setForeground(QColor(DANGER))
            item.setToolTip(r["alerta"])
            f = item.font()
            f.setBold(True)
            item.setFont(f)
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
        return item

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

    def _pedir_motivo(self, r: dict | None) -> str | None:
        texto, ok = QInputDialog.getText(self, "Rejeitar", "Porque não serve?")
        return texto if ok else None

    def motivo(self, escolhido: str, r: dict | None = None) -> str | None:
        """O motivo a gravar: "Outro motivo..." pede o texto (cancelado ou vazio: None, não se rejeita); "Sem motivo"
        fica vazio."""
        if escolhido == OUTRO_MOTIVO:
            return " ".join((self.pedir_motivo(r) or "").split()) or None
        return "" if escolhido == SEM_MOTIVO else escolhido

    def _rejeitar(self, r: dict, escolhido: str) -> None:
        motivo = self.motivo(escolhido, r)
        if motivo is None:
            return  # cancelou: não se rejeita
        r["motivo"] = motivo
        if self.on_reject:
            self.on_reject([r])

    def mark(self, r: dict, estado: str) -> None:
        r["_estado"] = estado
        self._paint(self.rows.index(r))
        self.apply_filter()
        self.mudou.emit()

    def remover(self, linhas: list[dict]) -> None:
        """Tira estas linhas da tabela (ex: o "não encontrado" de um material que a pesquisa na Web encontrou)."""
        self._tirar_seccoes()
        for r in linhas:
            i = next((k for k, x in enumerate(self.rows) if x is r), None)
            if i is not None:
                self.rows.pop(i)
                self.table.removeRow(i)
        self._por_seccoes()
        self.apply_filter()
        self._aplicar_colunas()
        self._atualizar_vazio()

    def checked(self) -> list[dict]:
        """As linhas com a caixa marcada (ainda nem guardadas nem rejeitadas)."""
        return [r for i, r in enumerate(self.rows)
                if not r.get("_estado") and self.table.item(i, 0).checkState() == Qt.Checked]

    def selected(self) -> list[dict]:
        idx = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.rows[i] for i in idx if i < len(self.rows)]

    def visible_rows(self) -> list[dict]:
        return [r for i, r in enumerate(self.rows) if not self.table.isRowHidden(i)]

    # ------------------------------------------------------------------ filtros
    def apply_filter(self) -> None:
        text = self.f_text.text().strip().lower()
        conf = self.f_conf.currentText() if self.f_conf.currentIndex() > 0 else None
        state = self.f_state.currentIndex()
        # com secções, um "não encontrado" é a secção vazia; numa lista de materiais fica, para se saber qual faltou
        so_um = self.fases and not conf and len({r.get("pedido") for r in self.rows}) <= 1
        for i, r in enumerate(self.rows):
            hay = " ".join(str(r.get(k) or "") for k in ("referencia", "marca", "fornecedor", "descricao",
                                                          "pedido", "duvida")).lower()
            ok = (not text or text in hay) and (not conf or nivel(r.get("confianca")) == conf)
            ok = ok and nivel(r.get("confianca")) != NAO_SERVE and not r.get("excluido")
            ok = ok and (self.ver_mais or not r.get("mais"))
            ok = ok and not (so_um and r.get("referencia") == NAO_ENCONTRADO)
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
        if col == C_LINKS or row >= len(self.rows):
            return  # os ícones abrem com um clique (delegado Links)
        r = self.rows[row]
        if self._por_ler([r]) and self.on_ler:
            self.on_ler([r])

    @staticmethod
    def _por_ler(linhas: list[dict]) -> list[dict]:
        # as páginas de fabricantes (pesquisa na Web) não são lojas: a referência não se lê assim
        return [r for r in linhas if not r.get("referencia") and r.get("link") and not r.get("_estado")
                and r.get("origem") != "exa"]

    def _menu(self, pos) -> None:
        row = self.table.rowAt(pos.y())
        if not 0 <= row < len(self.rows):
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
            encher_motivos(sub, lambda mo: self._rejeitar(r, mo))
        for label, key in (("Abrir página de origem", "link"), ("Abrir datasheet", "datasheet")):
            if r.get(key):
                a = QAction(icon("link"), label, m)
                a.triggered.connect(lambda _=False, u=r[key]: self.abrir(u))
                m.addAction(a)
        marcadas = self.checked()
        por_ler = self._por_ler(marcadas if r in marcadas else [r])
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
