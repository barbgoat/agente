"""Painel da pesquisa guiada, por baixo do campo de texto. Mostra um passo de cada vez:

  1. Escolher o material
       Elétrico               (Disjuntor) (Diferencial) (Contactor) ...
       Automação              (Relé) (Fonte de alimentação) ...
       Pneumático / mecânico  (Tubo pneumático) (Cilindro pneumático) ...
  2. Depois de escolhido, só as características dele
       Material    (Disjuntor)  Mudar material
       Medidas     Corrente   [ ] 6A [x] 16A ...
       Requisitos  Curva      [ ] curva B [x] curva C ...
       Marca                  [ ] ABB [ ] Hager ...
     Vai pesquisar: disjuntor 16A curva C

Sem material escolhido mas com texto escrito, aparece a linha "Marca", que se junta ao texto.
O texto pesquisado é composto em familias.py e mostrado antes de pesquisar.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .familias import (compor, compor_livre, Familia, familia, FAMILIAS, MARCAS_POR_TIPO, MAX_PESQUISAS, SECOES,
                       TIPOS, total)
from .theme import MUTED, WARN, icon

COL_SECAO, COL_SUB = 84, 150  # larguras das colunas de rótulos (iguais nas duas grelhas: tudo alinhado)


def _linha(widgets, espaco: int = 16) -> QWidget:
    """Uma linha de elementos, alinhada à esquerda."""
    w = QWidget()
    hl = QHBoxLayout(w)
    hl.setContentsMargins(0, 0, 0, 0)
    hl.setSpacing(espaco)
    for x in widgets:
        hl.addWidget(x)
    hl.addStretch()
    return w


def _linha_caixas(opcoes, ao_mudar, espaco: int = 16) -> tuple[QWidget, list[QCheckBox]]:
    caixas = []
    for op in opcoes:
        c = QCheckBox(op)
        c.toggled.connect(ao_mudar)
        caixas.append(c)
    return _linha(caixas, espaco), caixas


def _rotulo(texto: str, secao: bool = False) -> QLabel:
    r = QLabel(texto, objectName="Secao" if secao else "Hint")
    r.setContentsMargins(0, 2, 0, 0)
    return r


class PainelGuiado(QWidget):
    alterado = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fam: Familia | None = None
        self._caixas: dict[str, list[QCheckBox]] = {}
        self._marcas_livres: list[QCheckBox] = []
        self._a_mudar = False
        self._com_texto = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        topo = QGridLayout()
        topo.setHorizontalSpacing(14)
        topo.setVerticalSpacing(8)
        topo.setColumnStretch(1, 1)
        topo.setColumnMinimumWidth(0, COL_SECAO)
        # material: uma linha por tipo
        self.rot_material = _rotulo("Material", True)
        topo.addWidget(self.rot_material, 0, 0, Qt.AlignTop)
        self.botoes: dict[str, QPushButton] = {}
        self.linhas_tipo: dict[str, tuple[QLabel, QWidget]] = {}
        self.b_mudar: dict[str, QPushButton] = {}
        mat = QWidget()
        ml = QGridLayout(mat)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setHorizontalSpacing(12)
        ml.setVerticalSpacing(6)
        ml.setColumnStretch(1, 1)
        ml.setColumnMinimumWidth(0, COL_SUB)
        for i, t in enumerate(TIPOS):
            bs = []
            for f in (f for f in FAMILIAS if f.tipo == t):
                b = QPushButton(f.nome, objectName="Chip")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                b.toggled.connect(lambda on, nome=f.nome: self._escolher(nome if on else None))
                self.botoes[f.nome] = b
                bs.append(b)
            rot = _rotulo(t)
            mudar = QPushButton("Mudar material", objectName="Ghost")
            mudar.clicked.connect(lambda: self.escolher_familia(None))
            mudar.hide()
            self.b_mudar[t] = mudar
            linha = _linha(bs + [mudar], 6)
            ml.addWidget(rot, i, 0, Qt.AlignVCenter)
            ml.addWidget(linha, i, 1)
            self.linhas_tipo[t] = (rot, linha)
        topo.addWidget(mat, 0, 1)
        lay.addLayout(topo)

        # características do material escolhido (ou marcas para o texto livre)
        self.grade_w = QWidget()
        self.grade = QGridLayout(self.grade_w)
        self.grade.setContentsMargins(0, 0, 0, 0)
        self.grade.setHorizontalSpacing(14)
        self.grade.setVerticalSpacing(6)
        self.grade.setColumnStretch(2, 1)
        self.grade.setColumnMinimumWidth(0, COL_SECAO)
        self.grade.setColumnMinimumWidth(1, COL_SUB - 2)  # compensa a diferença de espaçamento entre as grelhas
        lay.addWidget(self.grade_w)

        self.rodape = QWidget()  # a vista do projeto põe-o fora da área que desliza: fica sempre à vista
        base = QHBoxLayout(self.rodape)
        base.setContentsMargins(0, 0, 0, 0)
        self.resumo = QLabel("", objectName="Hint")
        self.resumo.setWordWrap(True)
        self.resumo.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.b_limpar = QPushButton(" Limpar escolhas", objectName="Ghost")
        self.b_limpar.setIcon(icon("reset", MUTED))
        self.b_limpar.clicked.connect(self.limpar)
        base.addWidget(self.resumo, 1)
        base.addWidget(self.b_limpar, 0, Qt.AlignTop)
        lay.addWidget(self.rodape)
        self._montar_grupos()
        self.atualizar_resumo("")

    # ------------------------------------------------------------------ estado
    def familia_atual(self) -> Familia | None:
        return self._fam

    def escolhas(self) -> dict[str, list[str]]:
        return {g: [c.text() for c in cs if c.isChecked()] for g, cs in self._caixas.items()}

    def marcas_livres(self) -> list[str]:
        return [c.text() for c in self._marcas_livres if c.isChecked()]

    def tem_escolhas(self, texto: str = "") -> bool:
        """Há algo marcado que muda a pesquisa? (material escolhido, ou marcas + texto escrito)"""
        return self._fam is not None or bool(self.marcas_livres() and texto.strip())

    def pesquisas(self, extra: str = "") -> list[str]:
        if self._fam is not None:
            return compor(self._fam, self.escolhas(), extra)
        return compor_livre(extra, self.marcas_livres())

    def n_pesquisas(self, extra: str = "") -> int:
        if self._fam is not None:
            return total(self._fam, self.escolhas())
        return len(self.pesquisas(extra))

    def caixa(self, grupo: str, opcao: str) -> QCheckBox | None:
        return next((c for c in self._caixas.get(grupo, []) if c.text() == opcao), None)

    def caixa_marca_livre(self, marca: str) -> QCheckBox | None:
        return next((c for c in self._marcas_livres if c.text() == marca), None)

    # ------------------------------------------------------------------ ações
    def escolher_familia(self, nome: str | None) -> None:
        if nome is None:
            for b in self.botoes.values():
                b.setChecked(False)
        else:
            self.botoes[nome].setChecked(True)

    def limpar(self) -> None:
        self.escolher_familia(None)
        self._montar_grupos()
        self.alterado.emit()

    def _filtrar_materiais(self) -> None:
        """Com um material escolhido só ele fica à vista (e "Mudar material"); sem nenhum, todos."""
        fam = self._fam
        for t, (rot, linha) in self.linhas_tipo.items():
            rot.setVisible(fam is None or fam.tipo == t)
            linha.setVisible(fam is None or fam.tipo == t)
            self.b_mudar[t].setVisible(fam is not None and fam.tipo == t)
        for nome, b in self.botoes.items():
            b.setVisible(fam is None or nome == fam.nome)

    def _escolher(self, nome: str | None) -> None:
        if nome is not None:
            for n, b in self.botoes.items():  # só um material de cada vez
                if n != nome and b.isChecked():
                    b.blockSignals(True)
                    b.setChecked(False)
                    b.blockSignals(False)
        elif self._fam is not None and self.botoes[self._fam.nome].isChecked():
            return
        self._fam = familia(nome) if nome else None
        self._filtrar_materiais()
        self._montar_grupos()
        self.alterado.emit()

    def _montar_grupos(self) -> None:
        while self.grade.count():
            w = self.grade.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.setParent(None)  # sai já do ecrã (senão fica por baixo das linhas novas até ser apagado)
                w.deleteLater()
        self._caixas, self._marcas_livres = {}, []
        mudou = lambda _on: None if self._a_mudar else self.alterado.emit()  # noqa: E731
        if self._fam is None:  # sem material: marcas (por tipo) para juntar ao texto escrito
            vistas: set[str] = set()
            for i, t in enumerate(TIPOS):
                marcas = [m for m in MARCAS_POR_TIPO[t] if m not in vistas]
                vistas.update(marcas)
                if not marcas:
                    continue
                if not self._marcas_livres:
                    self.grade.addWidget(_rotulo("Marca", True), i, 0, Qt.AlignTop)
                self.grade.addWidget(_rotulo(t), i, 1, Qt.AlignTop)
                linha, caixas = _linha_caixas(marcas, mudou)
                self._marcas_livres += caixas
                self.grade.addWidget(linha, i, 2)
            self.grade_w.setVisible(self._com_texto)
            return
        self.grade_w.show()
        i = 0
        for secao in SECOES:
            grupos = [g for g in self._fam.grupos if g.secao == secao]
            for j, g in enumerate(grupos):
                if j == 0:
                    self.grade.addWidget(_rotulo(secao, True), i, 0, Qt.AlignTop)
                if g.nome != secao:  # "Marca" não repete o nome
                    self.grade.addWidget(_rotulo(g.nome), i, 1, Qt.AlignTop)
                linha, caixas = _linha_caixas(g.opcoes, mudou)
                self._caixas[g.nome] = caixas
                self.grade.addWidget(linha, i, 2)
                i += 1

    # ------------------------------------------------------------------ resumo
    def atualizar_resumo(self, extra: str) -> None:
        self.resumo.setStyleSheet("")
        self._com_texto = bool(extra.strip())
        if self._fam is None:
            self.grade_w.setVisible(self._com_texto)  # as marcas só servem para juntar a um texto
            qs = self.pesquisas(extra) if self.marcas_livres() and self._com_texto else []
            self.rodape.setVisible(bool(qs))
            self.resumo.setText(("Vai pesquisar: " if len(qs) == 1 else f"Vai pesquisar {len(qs)} materiais: ")
                                + " · ".join(qs))
            return
        self.rodape.show()
        n = self.n_pesquisas(extra)
        if n > MAX_PESQUISAS:
            self.resumo.setText(f"Assim são {n} pesquisas; o máximo de uma vez é {MAX_PESQUISAS}. "
                                "Desmarque algumas opções.")
            self.resumo.setStyleSheet(f"color: {WARN};")
            return
        qs = self.pesquisas(extra)
        self.resumo.setText(f"Vai pesquisar: {qs[0]}" if n == 1 else
                            f"Vai pesquisar {n} materiais: " + " · ".join(qs))


class AreaGuiada(QScrollArea):
    """O painel guiado dentro de uma área que desliza. Com altura de sobra mostra-se inteiro; com pouca altura
    (ecrã pequeno, janela maximizada num portátil) aparece a barra de deslocamento, em vez de o Qt esmagar as
    linhas dos materiais (a janela maximizada não pode crescer para lá do ecrã)."""

    ALTURA_MINIMA = 96  # cerca de três linhas sempre à vista

    def __init__(self, painel: PainelGuiado, parent=None):
        super().__init__(parent)
        self.painel = painel
        self.setObjectName("AreaGuiada")
        self.setStyleSheet("#AreaGuiada, #AreaGuiada > QWidget > QWidget { background: transparent; }")
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setWidget(painel)
        self._familia = painel.familia_atual()
        # as linhas novas só aparecem no ciclo seguinte (o Qt mostra-as em diferido): medir depois disso
        painel.alterado.connect(lambda: QTimer.singleShot(0, self.reajustar))

    def sizeHint(self) -> QSize:
        """A altura do painel inteiro (o QScrollArea normal limita-a e não a atualiza quando o painel muda)."""
        p = self.painel
        s = p.sizeHint()
        largura = self.viewport().width()
        h = p.heightForWidth(largura) if largura > 0 and p.hasHeightForWidth() else -1
        return QSize(s.width(), (h if h > 0 else s.height()) + 2 * self.frameWidth())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, min(self.sizeHint().height(), self.ALTURA_MINIMA))

    def reajustar(self) -> None:
        self.updateGeometry()          # o cartão volta a repartir a altura pelo painel e pelo histórico
        self.setWidgetResizable(True)  # e a área volta a medir o painel (barra de deslocamento incluída)
        fam = self.painel.familia_atual()
        if fam is not self._familia:
            self._familia = fam
            if fam is not None:  # depois de o cartão repartir a altura
                QTimer.singleShot(0, self.mostrar_escolha)

    def mostrar_escolha(self) -> None:
        """Material escolhido e o painel não cabe inteiro: desliza até à linha desse material, para as medidas,
        requisitos e marca ficarem logo à vista por baixo dela."""
        fam = self.painel.familia_atual()
        barra = self.verticalScrollBar()
        if fam is None or barra.maximum() == 0:
            return
        _rot, linha = self.painel.linhas_tipo[fam.tipo]
        y = linha.mapTo(self.painel, QPoint(0, 0)).y()
        barra.setValue(min(max(0, y - 4), barra.maximum()))
