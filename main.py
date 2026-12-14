"""ArticLab: pesquisa de referências (aplicação desktop).

Executar:  .venv\\Scripts\\python main.py
"""
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.ui.instancia import InstanciaUnica


ICON = Path(__file__).resolve().parent / "assets" / "icon.ico"


def ligacoes():
    """Implementações concretas que os serviços usam. É o único sítio que as escolhe."""
    from app.dados.catalogo_db import Catalogo
    from app.dominio.portas import Ligacoes
    from app.extracao.referencias import page_candidates
    from app.fontes.leitor import WebSearcher
    from app.fontes.registo import fonte_para
    from app.llm import prompts
    from app.sync.catalogo import AtualizadorCatalogos
    return Ligacoes(novo_leitor=WebSearcher, fonte_para=fonte_para, catalogos=AtualizadorCatalogos(Catalogo),
                    candidatos_das_paginas=page_candidates, prompts=prompts)


def main() -> int:
    if sys.platform == "win32":
        # ícone próprio na barra de tarefas (em vez do ícone do Python)
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ArticLab.PesquisaReferencias")
    app = QApplication(sys.argv)
    app.setApplicationName("ArticLab")
    instancia = InstanciaUnica()
    if not instancia.arrancar():
        return 0  # já estava aberto: a janela veio para a frente

    # só agora: carregar a interface demora alguns segundos, e um segundo clique não precisa dela
    from app.infra.config import Config
    from app.dados.projeto_db import ProjectStore
    from app.ui import theme
    from app.ui.main_window import MainWindow
    theme.apply(app)
    if ICON.exists():
        app.setWindowIcon(QIcon(str(ICON)))
    cfg = Config.load()
    store = ProjectStore()
    w = MainWindow(cfg, store, ligacoes())
    w.abrir()  # maximizada, a ocupar o ecrã todo (F11: ecrã inteiro sem barras)
    instancia.atender(w.trazer_para_a_frente)
    codigo = app.exec()
    instancia.libertar()
    return codigo


if __name__ == "__main__":
    sys.exit(main())
