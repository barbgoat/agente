"""ArticLab: pesquisa de referências (aplicação desktop).

Executar:  .venv\\Scripts\\python main.py
"""
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.config import Config
from app.db import ProjectStore
from app.ui.main_window import MainWindow


ICON = Path(__file__).resolve().parent / "assets" / "icon.ico"


def main() -> int:
    if sys.platform == "win32":
        # ícone próprio na barra de tarefas (em vez do ícone do Python)
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ArticLab.PesquisaReferencias")
    app = QApplication(sys.argv)
    app.setApplicationName("ArticLab")
    from app.ui import theme
    theme.apply(app)
    if ICON.exists():
        app.setWindowIcon(QIcon(str(ICON)))
    cfg = Config.load()
    store = ProjectStore()
    w = MainWindow(cfg, store)
    w.abrir()  # maximizada, a ocupar o ecrã todo (F11: ecrã inteiro sem barras)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
