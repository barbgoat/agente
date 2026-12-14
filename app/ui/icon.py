"""Ícone da aplicação (ArticLab)."""
from __future__ import annotations

import sys

from ..infra.config import ROOT

ASSETS_DIR = ROOT / "assets"
ICON_ICO = ASSETS_DIR / "icon.ico"
ICON_PNG = ASSETS_DIR / "icon.png"
APP_ID = "ArticLab.Agent"


def set_windows_app_id() -> None:
    """No Windows, faz a barra de tarefas mostrar o ícone da app em vez do do Python.
    Chamar antes de criar a QApplication."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass


def app_icon():
    """QIcon da aplicação (ICO multi-tamanho no Windows, PNG noutros sistemas)."""
    from PySide6.QtGui import QIcon
    path = ICON_ICO if sys.platform == "win32" and ICON_ICO.exists() else ICON_PNG
    return QIcon(str(path))


def apply_app_icon(app) -> None:
    """Define o ícone para todas as janelas da QApplication."""
    app.setWindowIcon(app_icon())
