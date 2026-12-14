"""Seletor do nível de pesquisa: LOW, MEDIUM ou HIGH (o que cada um faz está em niveis.py)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton

from ..dominio.niveis import NIVEIS


class SeletorNivel(QFrame):
    """Três botões colados; só um fica marcado."""
    escolhido = Signal(str)  # só quando é o utilizador a mudar

    def __init__(self, atual: str, parent=None):
        super().__init__(parent, objectName="Segmentos")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        grupo = QButtonGroup(self)
        self.botoes: dict[str, QPushButton] = {}
        for n in NIVEIS.values():
            b = QPushButton(f"{n.nome}\n{n.resumo}", objectName="Segmento", checkable=True, toolTip=n.descricao)
            b.setAccessibleName(f"Nível de pesquisa {n.nome}, {n.resumo}")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=n.id: self.escolhido.emit(i))
            grupo.addButton(b)
            lay.addWidget(b)
            self.botoes[n.id] = b
        self.mostrar(atual)

    def mostrar(self, nivel: str) -> None:
        self.botoes[nivel].setChecked(True)
