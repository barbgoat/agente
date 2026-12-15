"""Painel da pesquisa guiada, na barra lateral, por baixo da caixa de pesquisa. Mostra um passo de cada vez, com
tudo por ordem alfabética (tipos, materiais, secções, grupos e marcas; as medidas ficam da menor para a maior):

  1. Escolher o material
       Automação
         (Botão / sinalizador) (Fonte de alimentação) (Relé) ...
       Elétrico
         (Contactor) (Diferencial) (Disjuntor) ...
       Pneumático / mecânico
         (Cilindro pneumático) (Eletroválvula) ...
  2. Depois de escolhido, só as características dele
       Material   (Disjuntor)  Mudar material
       Marca      [ ] ABB [ ] Hager ...
       Medidas    Corrente  [ ] 6A [x] 16A ...
       Requisitos Curva     [ ] curva B [x] curva C ...
     Vai pesquisar: disjuntor 16A curva C

Os botões e as caixas passam à linha seguinte quando não cabem na largura da barra (Fluxo).
Sem material escolhido mas com texto escrito, aparece a secção "Marca", que se junta ao texto.
O texto pesquisado é composto em familias.py (pela ordem em que as lojas escrevem) e mostrado antes de pesquisar.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from ..dominio.texto import sem_acentos
from .familias import (compor, compor_livre, Familia, familia, FAMILIAS, MARCA, MARCAS_POR_TIPO, MAX_PESQUISAS,
                       SECOES, TIPOS, total)
from .theme import MUTED, WARN, icon


def alfabetica(textos) -> list[str]:
    """Por ordem alfabética, sem contar acentos nem maiúsculas (Automação, Elétrico, Pneumático)."""
    return sorted(textos, key=sem_acentos)


class Fluxo(QLayout):
    """Elementos lado a lado que passam à linha seguinte quando não cabem, como as palavras de um texto."""

    def __init__(self, parent=None, espaco_h: int = 6, espaco_v: int = 6):
        super().__init__(parent)
        self._itens = []
        self._h, self._v = espaco_h, espaco_v
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._itens.append(item)

    def count(self) -> int:
        return len(self._itens)

    def itemAt(self, i: int):
        return self._itens[i] if 0 <= i < len(self._itens) else None

    def takeAt(self, i: int):
        return self._itens.pop(i) if 0 <= i < len(self._itens) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, largura: int) -> int:
        return self._arrumar(QRect(0, 0, largura, 0), so_medir=True)

    def setGeometry(self, r: QRect) -> None:
        super().setGeometry(r)
        self._arrumar(r, so_medir=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        s = QSize()
        for it in self._itens:
            if not it.isEmpty():
                s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _arrumar(self, r: QRect, so_medir: bool) -> int:
        m = self.contentsMargins()
        area = r.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, alt = area.x(), area.y(), 0
        for it in self._itens:
            if it.isEmpty():  # escondido
                continue
            s = it.sizeHint()
            if x + s.width() > area.x() + area.width() and alt > 0:
                x, y, alt = area.x(), y + alt + self._v, 0
            if not so_medir:
                it.setGeometry(QRect(QPoint(x, y), s))
            x += s.width() + self._h
            alt = max(alt, s.height())
        return y + alt - r.y() + m.bottom()


def _fluxo(widgets, espaco_h: int = 6, espaco_v: int = 4) -> QWidget:
    w = QWidget()
    f = Fluxo(w, espaco_h, espaco_v)
    for x in widgets:
        f.addWidget(x)
    return w


def _caixas(opcoes, ao_mudar) -> tuple[QWidget, list[QCheckBox]]:
    caixas = []
    for op in opcoes:
        c = QCheckBox(op)
        c.toggled.connect(ao_mudar)
        caixas.append(c)
    return _fluxo(caixas, 14, 6), caixas


def _rotulo(texto: str, secao: bool = False) -> QLabel:
    r = QLabel(texto, objectName="Secao" if secao else "Hint")
    if secao:
        r.setContentsMargins(0, 4, 0, 0)  # um pouco de ar antes de cada secção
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
        lay.setSpacing(6)

        # material: os tipos e, em cada um, os seus materiais
        self.rot_material = _rotulo("Material", True)
        lay.addWidget(self.rot_material)
        self.botoes: dict[str, QPushButton] = {}
        self.linhas_tipo: dict[str, tuple[QLabel, QWidget]] = {}
        self.b_mudar: dict[str, QPushButton] = {}
        for t in alfabetica(TIPOS):
            bs = []
            for nome in alfabetica(f.nome for f in FAMILIAS if f.tipo == t):
                b = QPushButton(nome, objectName="Chip")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                b.toggled.connect(lambda on, nome=nome: self._escolher(nome if on else None))
                self.botoes[nome] = b
                bs.append(b)
            rot = _rotulo(t)
            mudar = QPushButton("Mudar material", objectName="Ghost")
            mudar.clicked.connect(lambda: self.escolher_familia(None))
            mudar.hide()
            self.b_mudar[t] = mudar
            linha = _fluxo(bs + [mudar])
            lay.addWidget(rot)
            lay.addWidget(linha)
            self.linhas_tipo[t] = (rot, linha)

        # características do material escolhido (ou marcas para o texto livre)
        self.grade_w = QWidget()
        self.grade = QVBoxLayout(self.grade_w)
        self.grade.setContentsMargins(0, 6, 0, 0)
        self.grade.setSpacing(6)
        lay.addWidget(self.grade_w)

        self.rodape = QWidget()  # a vista do projeto põe-o fora da área que desliza: fica sempre à vista
        base = QVBoxLayout(self.rodape)
        base.setContentsMargins(0, 0, 0, 0)
        base.setSpacing(2)
        self.resumo = QLabel("", objectName="Hint")
        self.resumo.setWordWrap(True)
        self.resumo.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.b_limpar = QPushButton(" Limpar escolhas", objectName="Ghost")
        self.b_limpar.setIcon(icon("reset", MUTED))
        self.b_limpar.clicked.connect(self.limpar)
        base.addWidget(self.resumo)
        base.addWidget(self.b_limpar, 0, Qt.AlignLeft)
        lay.addWidget(self.rodape)
        lay.addStretch(1)  # com altura a mais, o espaço fica em baixo (e não entre as linhas)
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
            rot.setVisible(fam is None)  # com o material escolhido, o tipo já não interessa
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
            for t in alfabetica(TIPOS):
                marcas = alfabetica(m for m in MARCAS_POR_TIPO[t] if m not in vistas)
                vistas.update(marcas)
                if not marcas:
                    continue
                if not self._marcas_livres:
                    self.grade.addWidget(_rotulo("Marca", True))
                self.grade.addWidget(_rotulo(t))
                linha, caixas = _caixas(marcas, mudou)
                self._marcas_livres += caixas
                self.grade.addWidget(linha)
            self.grade_w.setVisible(self._com_texto)
            return
        self.grade_w.show()
        for secao in alfabetica(SECOES):
            grupos = [g for g in self._fam.grupos if g.secao == secao]
            if grupos:
                self.grade.addWidget(_rotulo(secao, True))
            for g in sorted(grupos, key=lambda g: sem_acentos(g.nome)):
                if g.nome != secao:  # "Marca" não repete o nome
                    self.grade.addWidget(_rotulo(g.nome))
                # as marcas por ordem alfabética; as medidas e o resto como estão (da menor para a maior)
                linha, caixas = _caixas(alfabetica(g.opcoes) if g.secao == MARCA else g.opcoes, mudou)
                self._caixas[g.nome] = caixas
                self.grade.addWidget(linha)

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
    """O painel guiado dentro de uma área que desliza na vertical. Com altura de sobra mostra-se inteiro; com pouca
    altura (ecrã pequeno, janela maximizada num portátil) aparece a barra de deslocamento, em vez de o Qt esmagar as
    linhas dos materiais (a janela maximizada não pode crescer para lá do ecrã). Na horizontal nunca desliza: os
    botões passam à linha seguinte."""

    ALTURA_MINIMA = 96  # cerca de três linhas sempre à vista

    def __init__(self, painel: PainelGuiado, parent=None):
        super().__init__(parent)
        self.painel = painel
        self.setObjectName("AreaGuiada")
        self.setStyleSheet("#AreaGuiada, #AreaGuiada > QWidget > QWidget { background: transparent; }")
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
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
        self.updateGeometry()          # a barra volta a repartir a altura pelo painel e pelo resto
        self.setWidgetResizable(True)  # e a área volta a medir o painel (barra de deslocamento incluída)
        fam = self.painel.familia_atual()
        if fam is not self._familia:
            self._familia = fam
            if fam is not None:  # depois de a barra repartir a altura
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
