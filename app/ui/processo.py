"""Janela "Como se chegou a este resultado": o que se entendeu do pedido, onde e com que termos se procurou, cada medida
(pedido, encontrado, estado, link) e porque ficou com aquela confiança."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView, QLabel, QScrollArea,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..dominio.caracteristicas import comparar, CONFERE, entender, NAO_CONFERE
from ..dominio.modelos import NAO_ENCONTRADO
from .theme import ACCENT_HOVER, DANGER, MUTED, OK, WARN

CORES = {CONFERE: OK, NAO_CONFERE: DANGER}


def medidas_da_linha(r: dict) -> list[list[str]]:
    """As medidas comparadas desta linha; as opções (e as linhas de versões antigas) comparam-se agora, pelo nome."""
    if r.get("medidas") is not None:
        return r["medidas"]
    if not r.get("pedido") or r.get("referencia") == NAO_ENCONTRADO:
        return []
    c = comparar(r["pedido"], f"{r.get('descricao') or ''} {r.get('referencia') or ''}", marca=r.get("marca") or None)
    return [list(m) for m in c.medidas]


def _titulo(texto: str) -> QLabel:
    return QLabel(f"<b>{html.escape(texto)}</b>", textFormat=Qt.RichText)


def _texto(texto: str, cor: str | None = None) -> QLabel:
    lb = QLabel(html.escape(texto).replace("\n", "<br>"), textFormat=Qt.RichText, wordWrap=True)
    lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if cor:
        lb.setStyleSheet(f"color: {cor};")
    return lb


class ProcessoDialog(QDialog):
    def __init__(self, r: dict, processo: dict | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Como se chegou a este resultado")
        self.link = r.get("link")
        corpo = QWidget()
        lay = QVBoxLayout(corpo)
        ref = r.get("referencia") or "n/d"
        lay.addWidget(_texto(f"{r.get('pedido') or ''}  ·  {ref}  ·  {r.get('confianca') or 'n/d'}"))
        if r.get("alerta"):
            aviso = _texto(r["alerta"], DANGER)
            aviso.setStyleSheet(f"color: {DANGER}; font-weight: bold;")
            lay.addWidget(aviso)

        # 1. o que se entendeu do pedido
        lay.addWidget(_titulo("1. O que se entendeu do pedido"))
        ent = (processo or {}).get("entendido") or (entender(r["pedido"]) if r.get("pedido") else {})
        medidas = ent.get("medidas") or []
        lay.addWidget(_texto("\n".join([
            f"Tipo: {ent.get('tipo') or 'n/d'}",
            f"Marca: {', '.join(ent.get('marcas') or []) or 'n/d'}",
            *([f"Código: {ent['codigo']}"] if ent.get("codigo") else []),
            "Medidas: " + ("; ".join(medidas) if medidas else "nenhuma reconhecida"),
        ])))

        # 2. sites e termos
        lay.addWidget(_titulo("2. Sites e termos pesquisados"))
        if processo:
            linhas = [f"Termos: {'; '.join(processo.get('termos') or []) or 'n/d'}",
                      f"Motor: {processo.get('motor') or 'n/d'}"]
            for site, feito in (processo.get("sites") or {}).items():
                linhas.append(f"{site}:")
                linhas += [f"    {x}" for x in feito]
            if processo.get("sem_motor"):
                linhas.append("Sem motor, de outro material:")
                linhas += [f"    {x}" for x in processo["sem_motor"]]
            if processo.get("opcoes_escondidas"):
                linhas.append("Opções do catálogo:")
                linhas += [f"    {x}" for x in processo["opcoes_escondidas"]]
            if processo.get("fichas"):
                linhas.append("Fichas técnicas:")
                linhas += [f"    {x}" for x in processo["fichas"]]
            if processo.get("exa"):
                linhas.append("Pesquisa na Web (Exa):")
                linhas += [f"    {x}" for x in processo["exa"]]
            lay.addWidget(_texto("\n".join(linhas)))
        else:
            lay.addWidget(_texto("Não registado: esta linha vem de uma pesquisa anterior a esta versão, ou de uma "
                                 "comparação de motores.", MUTED))

        # 3. cada medida
        lay.addWidget(_titulo("3. Cada medida"))
        linhas = medidas_da_linha(r)
        if linhas:
            t = QTableWidget(len(linhas), 5)
            t.setHorizontalHeaderLabels(["Medida", "Pedido", "Encontrado", "Estado", "Link"])
            t.verticalHeader().hide()
            t.setEditTriggers(QAbstractItemView.NoEditTriggers)
            t.setSelectionBehavior(QAbstractItemView.SelectRows)
            for i, (medida, pedido, encontrado, estado) in enumerate(linhas):
                for c, v in enumerate((medida, pedido, encontrado or "n/d", estado)):
                    it = QTableWidgetItem(v)
                    it.setToolTip(v)
                    if c == 3:
                        it.setForeground(QColor(CORES.get(estado, WARN)))
                    t.setItem(i, c, it)
                lk = QTableWidgetItem("Abrir" if self.link else "n/d")
                if self.link:
                    lk.setForeground(QColor(ACCENT_HOVER))
                    lk.setToolTip(self.link)
                t.setItem(i, 4, lk)
            t.cellDoubleClicked.connect(lambda _r, c: c == 4 and self.link and QDesktopServices.openUrl(QUrl(self.link)))
            h = t.horizontalHeader()
            h.setSectionResizeMode(QHeaderView.ResizeToContents)
            h.setSectionResizeMode(2, QHeaderView.Stretch)
            t.setMinimumHeight(min(60 + 30 * len(linhas), 260))
            lay.addWidget(t)
            if r.get("medidas") is None:
                lay.addWidget(_texto("Comparado agora só com o nome do produto: a página não foi lida.", MUTED))
        else:
            lay.addWidget(_texto("O pedido não diz medidas, marca ou números para comparar.", MUTED))

        # 4. porquê esta confiança
        lay.addWidget(_titulo("4. Porque ficou com esta confiança"))
        lay.addWidget(_texto(r.get("porque") or "Não registado (pesquisa anterior a esta versão)."
                             + (f"\nDúvida: {r['duvida']}" if r.get("duvida") and not r.get("porque") else "")))
        lay.addStretch()

        rolar = QScrollArea(widgetResizable=True)
        rolar.setWidget(corpo)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Fechar")
        bb.rejected.connect(self.reject)
        fora = QVBoxLayout(self)
        fora.addWidget(rolar)
        fora.addWidget(bb)
        ecra = (parent.screen() if parent is not None else QGuiApplication.primaryScreen()).availableGeometry()
        self.resize(min(760, ecra.width() - 40), min(640, int(ecra.height() * 0.9)))
