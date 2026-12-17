"""Tema escuro ArticLab (cores do logótipo) e ícones vetoriais."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QLibraryInfo, QRectF, Qt, QTranslator
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

# ------------------------------------------------------------------ cores
BG = "#0b0f14"          # fundo da janela
SURFACE = "#121821"     # painéis / cartões
SURFACE_2 = "#18202b"   # campos, cabeçalhos
BORDER = "#243041"
TEXT = "#e6edf3"
MUTED = "#8b98a9"
ACCENT = "#1e9bff"      # azul do "A"
ACCENT_HOVER = "#47afff"
ACCENT_SOFT = "#0f2d4a"
OK = "#3fb950"
OK_FUNDO = "#10301c"    # etiqueta "Pronto" e interruptores ligados (ex: Web (Exa))
OK_BORDA = "#1f6f3a"
WARN = "#e3b341"
DANGER = "#f85149"
VIOLET = "#a371f7"

# ------------------------------------------------------------------ ícones (traço 24x24)
_PATHS = {
    "search": '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>'
            '<path d="M16 13H8"/><path d="M16 17H8"/>',
    "camera": '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3z"/>'
              '<circle cx="12" cy="13" r="3"/>',
    "settings": '<path d="M21 4h-7M10 4H3M21 12h-9M8 12H3M21 20h-5M12 20H3"/>'
                '<path d="M14 2v4M8 10v4M16 18v4"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "trash": '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/>'
             '<path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
    "plus": '<path d="M5 12h14M12 5v14"/>',
    "pencil": '<path d="M17 3a2.85 2.85 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
    "copy": '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2"/>',
    "folder": '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9l-.8-1.2A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2z"/>',
    "reset": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
    "mail": '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-9 5.7a2 2 0 0 1-2 0L2 7"/>',
    "eye": '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7"/><circle cx="12" cy="12" r="3"/>',
    "network": '<path d="M5 13a10 10 0 0 1 14 0M8.5 16.5a5 5 0 0 1 7 0M2 8.8a15 15 0 0 1 20 0"/><path d="M12 20h.01"/>',
    "link": '<path d="M15 3h6v6M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h3"/>',
    "chevron": '<path d="m6 9 6 6 6-6"/>',
    "chevron-up": '<path d="m18 15-6-6-6 6"/>',
    "chevron-right": '<path d="m9 18 6-6-6-6"/>',
    "chevron-left": '<path d="m15 18-6-6 6-6"/>',
}


def _svg(name: str, color: str, width: float = 2) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round">{_PATHS[name]}</svg>').encode()


def _pixmap(name: str, color: str, size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(_svg(name, color))).render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


@lru_cache(maxsize=None)
def icon(name: str, color: str = TEXT) -> QIcon:
    ic = QIcon()
    for s in (16, 20, 24, 32, 48):
        ic.addPixmap(_pixmap(name, color, s), QIcon.Normal)
        ic.addPixmap(_pixmap(name, "#4a5566", s), QIcon.Disabled)
    return ic


def _asset(name: str, svg: bytes, pasta: Path) -> str:
    """Grava um SVG auxiliar do QSS (setas, visto) e devolve o caminho em formato url()."""
    d = pasta / "ui"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.svg"
    if not f.exists() or f.read_bytes() != svg:
        f.write_bytes(svg)
    return f.as_posix()


# ------------------------------------------------------------------ folha de estilo
def stylesheet(assets: Path) -> str:
    chevron = _asset("chevron", _svg("chevron", MUTED), assets)
    chevron_up = _asset("chevron-up", _svg("chevron-up", MUTED), assets)
    check = _asset("check", _svg("check", "#ffffff", 3), assets)
    check_menu = _asset("check-menu", _svg("check", ACCENT, 3), assets)
    chevron_right = _asset("chevron-right", _svg("chevron-right", MUTED), assets)
    return f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif; font-size: 10pt; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; border-radius: 6px; }}

/* cabeçalho: logótipo e menus à esquerda (como no VS Code), motor à direita */
QMenuBar {{ background: transparent; padding: 0; spacing: 2px; }}
QMenuBar::item {{ background: transparent; color: #c3ceda; padding: 6px 10px; border-radius: 6px; }}
QMenuBar::item:selected {{ background: {SURFACE_2}; color: {TEXT}; }}
QMenuBar::item:pressed {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
#TopBar {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#Brand {{ font-size: 14pt; font-weight: 700; }}
#BrandAccent {{ font-size: 14pt; font-weight: 700; color: {ACCENT}; }}
#BrandSub {{ color: {MUTED}; }}
#FieldLabel {{ color: {MUTED}; }}
#Pill {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 11px; padding: 2px 10px; color: {MUTED}; }}
#PillOk {{ background: {OK_FUNDO}; border: 1px solid {OK_BORDA}; border-radius: 11px; padding: 2px 10px; color: {OK}; }}
/* interruptor da barra de cima (Web (Exa)): ligado, fica verde como a etiqueta "Pronto" */
QPushButton#Interruptor {{ background: transparent; border: 1px solid transparent; border-radius: 11px;
    padding: 2px 10px; color: {MUTED}; }}
QPushButton#Interruptor:hover {{ background: {SURFACE_2}; border-color: {BORDER}; color: {TEXT}; }}
QPushButton#Interruptor:checked {{ background: {OK_FUNDO}; border-color: {OK_BORDA}; color: {OK}; }}
QPushButton#Interruptor:checked:hover {{ border-color: {OK}; }}
#PillWarn {{ background: #332611; border: 1px solid #6b4f12; border-radius: 11px; padding: 2px 10px; color: {WARN}; }}
QToolButton#Projeto {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 4px 24px 4px 8px; color: {TEXT}; }}
QToolButton#Projeto:hover {{ border-color: {ACCENT}; }}
QToolButton#Projeto:disabled {{ color: {MUTED}; }}
QToolButton#Projeto::menu-indicator {{ image: url("{chevron}"); width: 12px; height: 12px;
    subcontrol-origin: padding; subcontrol-position: center right; right: 6px; }}

/* barra lateral: a pesquisa */
#Sidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
#SectionTitle {{ color: {MUTED}; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px; }}
#Sidebar QPushButton#Chip {{ padding: 4px 11px; border-radius: 12px; }}

/* cartões */
#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
#CardTitle {{ font-weight: 600; font-size: 11pt; }}
#Hint {{ color: {MUTED}; }}
#Mensagem {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 12px; }}
#Secao {{ color: {TEXT}; font-weight: 600; }}
#EmptyTitle {{ font-size: 16pt; font-weight: 600; }}

/* botões */
QPushButton {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; background: #1c2633; }}
QPushButton:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton:disabled {{ color: #4a5566; border-color: #1c2430; background: {SURFACE}; }}
QPushButton#Primary {{ background: {ACCENT}; border: 1px solid {ACCENT}; color: #ffffff; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#Primary:disabled {{ background: #17324d; border-color: #17324d; color: #6d8aa6; }}
QPushButton#Danger:hover {{ border-color: {DANGER}; color: {DANGER}; }}
QPushButton#Ghost {{ background: transparent; border: none; padding: 6px 8px; color: {MUTED}; }}
QPushButton#Ghost:checked {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QPushButton#Ghost:disabled {{ color: #4a5566; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#Chip {{ border-radius: 14px; padding: 5px 14px; color: {MUTED}; }}
QPushButton#Chip:hover {{ color: {TEXT}; }}
QPushButton#Chip:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TEXT}; font-weight: 600; }}
QPushButton#Ghost:hover {{ color: {TEXT}; background: {SURFACE_2}; }}
#Segmentos {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 10px; }}
QPushButton#Segmento {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 2px 10px;
    color: {MUTED}; font-size: 8pt; }}
QPushButton#Segmento:hover {{ color: {TEXT}; border-color: {BORDER}; }}
QPushButton#Segmento:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; color: {TEXT}; }}
QPushButton#Segmento:checked:disabled {{ border-color: {BORDER}; color: {MUTED}; }}

/* campos */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 10px;
    selection-background-color: {ACCENT}; selection-color: #ffffff; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit#BigInput {{ padding: 10px 14px; font-size: 11pt; border-radius: 10px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 14px; height: 14px; }}
QAbstractSpinBox {{ padding-right: 24px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 22px;
    border: none; background: transparent; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
QAbstractSpinBox::up-arrow {{ image: url("{chevron_up}"); width: 11px; height: 11px; }}
QAbstractSpinBox::down-arrow {{ image: url("{chevron}"); width: 11px; height: 11px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: #223044; border-radius: 4px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_SOFT};
    outline: 0; padding: 4px; }}
QTextBrowser {{ background: transparent; border: none; }}

/* caixas de verificação */
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator, QTableView::indicator {{ width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #3a475a; background: {SURFACE_2}; }}
QCheckBox::indicator:hover, QTableView::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT};
    image: url("{check}"); }}

/* separadores */
QTabWidget::pane {{ border: none; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 9px 16px; border: none;
    border-bottom: 2px solid transparent; margin-right: 4px; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; font-weight: 600; }}

/* tabelas */
QTableView, QTableWidget {{ background: {SURFACE}; alternate-background-color: #151c26; border: none;
    gridline-color: transparent; selection-background-color: {ACCENT_SOFT}; selection-color: {TEXT}; outline: 0; }}
QTableView::item {{ padding: 4px 6px; border-bottom: 1px solid #1a2230; }}
QHeaderView {{ background: {SURFACE}; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
    padding: 8px 6px; font-weight: 600; }}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}
QListWidget {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; outline: 0; }}
QListWidget::item {{ padding: 8px; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}

/* barras de deslocamento */
QScrollBar:vertical {{ background: #111923; width: 12px; margin: 2px; border-radius: 5px; }}
QScrollBar:horizontal {{ background: #111923; height: 12px; margin: 2px; border-radius: 5px; }}
QScrollBar::handle {{ background: #3d4e66; border-radius: 5px; min-height: 36px; min-width: 36px; }}
QScrollBar::handle:hover {{ background: #5a7090; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:vertical {{ height: 10px; }}
QSplitter::handle:horizontal {{ width: 10px; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 10px; margin-top: 14px; padding: 12px 10px 10px 10px;
    background: {SURFACE}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {TEXT}; font-weight: 600; }}
QProgressBar#BarraUso {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 6px; min-height: 14px;
    max-height: 14px; text-align: center; color: {TEXT}; font-size: 8pt; }}
QProgressBar#BarraUso::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QProgressBar#BarraExa {{ background: {SURFACE_2}; border: none; border-radius: 4px; min-height: 9px; max-height: 9px;
    text-align: center; color: {TEXT}; font-size: 6pt; }}
QProgressBar#BarraExa::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 28px 6px 28px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; }}
QMenu::item:disabled {{ color: #4a5566; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 8px; }}
QMenu::indicator:checked {{ image: url("{check_menu}"); }}
QMenu::right-arrow {{ image: url("{chevron_right}"); width: 12px; height: 12px; right: 8px; }}
QStatusBar {{ background: {SURFACE}; color: {MUTED}; border-top: 1px solid {BORDER}; padding-left: 10px; }}
QStatusBar::item {{ border: none; }}
QMessageBox, QInputDialog {{ background: {SURFACE}; }}
"""


class _PtPt(QTranslator):
    """O Qt só traz tradução completa do Brasil (pt_BR): troca os termos que mudam em Portugal."""
    TROCAS = {"Excluir": "Eliminar", "Salvar": "Guardar", "Salvar tudo": "Guardar tudo",
              "Salvar Tudo": "Guardar tudo", "Não salvar": "Não guardar", "Não Salvar": "Não guardar",
              "Recor&tar": "Cor&tar", "Copiar localização do &link": "Copiar endereço do &link"}

    def __init__(self, base: QTranslator, parent=None):
        super().__init__(parent)
        self._base = base

    def translate(self, context, source, disambiguation=None, n=-1):
        t = self._base.translate(context, source, disambiguation, n)
        return self.TROCAS.get(t, t) or None  # None = sem tradução: o Qt mostra o texto original

    def isEmpty(self) -> bool:
        return self._base.isEmpty()


def apply(app, assets: Path) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, c in ((QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, SURFACE_2),
                    (QPalette.AlternateBase, SURFACE), (QPalette.Text, TEXT), (QPalette.Button, SURFACE_2),
                    (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#ffffff"),
                    (QPalette.ToolTipBase, SURFACE_2), (QPalette.ToolTipText, TEXT), (QPalette.Link, ACCENT_HOVER),
                    (QPalette.PlaceholderText, "#5d6b7d")):
        pal.setColor(role, QColor(c))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#4a5566"))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(assets))
    # botões padrão do Qt (Sim/Não, Cancelar…) em português de Portugal em vez de inglês
    base = QTranslator(app)
    if base.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(_PtPt(base, app))
