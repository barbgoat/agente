"""ArticLab: pesquisa de referências (aplicação desktop).

Executar:  .venv\\Scripts\\python main.py
"""
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app.infra.config import DATA_DIR
from app.ui.instancia import InstanciaUnica

ASSETS = Path(__file__).resolve().parent / "assets"
ICON = ASSETS / "icon.ico"
COPIAR_DE_QUANTO_EM_QUANTO_MS = 60 * 60 * 1000  # cópias de segurança dos projetos, com o programa aberto
PROJETOS_EM_DOCUMENTOS = Path("ArticLab", "Projetos")


def pasta_dos_projetos() -> Path:
    """Documentos\\ArticLab\\Projetos: onde ficam os projetos, cada um na sua pasta. Documentos é a pasta que o Windows
    tiver para isso (pode estar noutro disco ou no OneDrive)."""
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    return (Path(docs) if docs else Path.home() / "Documents") / PROJETOS_EM_DOCUMENTOS


def ligacoes():
    """Implementações concretas que os serviços usam. É o único sítio que as escolhe."""
    from app.dados.catalogo_db import Catalogo
    from app.dominio.portas import Ligacoes
    from app.extracao.referencias import page_candidates
    from app.fontes.exa import Exa
    from app.fontes.navegador import Google
    from app.fontes.registo import fonte_para, Leitor
    from app.infra.logs import RegistoMetricas
    from app.infra.perguntas_guardadas import GuardaPerguntas
    from app.infra.uso_exa import UsoExa
    from app.infra.uso_motores import UsoMotores
    from app.llm import prompts
    from app.sync.catalogo import AtualizadorCatalogos
    return Ligacoes(novo_leitor=Leitor, fonte_para=fonte_para, catalogos=AtualizadorCatalogos(Catalogo),
                    candidatos_das_paginas=page_candidates, prompts=prompts, metricas=RegistoMetricas(UsoMotores()),
                    navegador=Google(), descoberta=Exa(), uso_descoberta=UsoExa(), perguntas=GuardaPerguntas())


def definicoes(cfg):
    """Definições do programa, ligadas aos motores, às chaves e à rede local verdadeiros."""
    from app.dominio.portas import LigacoesDefinicoes
    from app.fontes.registo import Leitor
    from app.infra import segredos
    from app.infra.logs import RegistoMetricas
    from app.infra.uso_exa import UsoExa
    from app.infra.uso_motores import UsoMotores
    from app.llm.motor import Engine, make_provider
    from app.servicos.definicoes import ServicoDefinicoes

    def novo_motor(cfg, motor):
        return make_provider(cfg, motor, metricas=RegistoMetricas(UsoMotores()))  # cada pedido conta na página Uso

    def nova_partilha(*args, **kw):
        from app.sync.lan import SyncService  # só se carrega com a rede local ligada
        return SyncService(*args, **kw)
    return ServicoDefinicoes(cfg, LigacoesDefinicoes(novo_motor=novo_motor, com_alternativa=Engine, chaves=segredos,
                                                     novo_leitor=Leitor, nova_partilha=nova_partilha,
                                                     uso_motores=UsoMotores(), uso_descoberta=UsoExa()))


def main() -> int:
    if sys.platform == "win32":
        # ícone próprio na barra de tarefas (em vez do ícone do Python)
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ArticLab.PesquisaReferencias")
    app = QApplication(sys.argv)
    app.setApplicationName("ArticLab")
    instancia = InstanciaUnica(DATA_DIR)
    if not instancia.arrancar():
        return 0  # já estava aberto: a janela veio para a frente

    # depois de saber que é a única janela: dois programas a escrever no mesmo registo impediam a rotação
    from app.infra import logs
    logs.configurar(DATA_DIR / "logs")
    logs.apanhar_excecoes()

    # só agora: carregar a interface demora alguns segundos, e um segundo clique não precisa dela
    from app.infra import segredos
    from app.infra.config import abrir
    from app.dados.projeto_db import ProjectStore
    from app.ui import theme
    theme.apply(app, ASSETS)
    if ICON.exists():
        app.setWindowIcon(QIcon(str(ICON)))
    cfg, aviso = abrir()
    from app.infra.regras import carregar, juntar_lojas, RegrasInvalidas
    try:
        regras, aviso_regras = carregar()  # os números e as listas das regras de pesquisa (regras.toml)
    except RegrasInvalidas as e:
        QMessageBox.critical(None, "ArticLab", str(e))
        instancia.libertar()
        return 1
    juntar_lojas(cfg, regras)  # 7.1: a lista obrigatória está no regras.toml
    segredos.abrir_token(cfg)
    store = ProjectStore(pasta_projetos=pasta_dos_projetos())
    store.pasta_dos_projetos()  # cria-a logo, para estar à vista em Documentos
    avisos, repostos = store.verificar()
    if repostos:
        from app.sync.lan import receber_de_novo
        receber_de_novo(repostos)
    store.copiar()
    w = nova_janela(cfg, store)
    relogio = QTimer(w)
    relogio.timeout.connect(store.copiar)
    relogio.start(COPIAR_DE_QUANTO_EM_QUANTO_MS)
    w.abrir()  # maximizada, a ocupar o ecrã todo (F11: ecrã inteiro sem barras)
    instancia.atender(w.trazer_para_a_frente)
    avisos = [x for x in (aviso, aviso_regras) if x] + avisos
    if avisos:
        QMessageBox.warning(w, "ArticLab", "\n\n".join(avisos))
    codigo = app.exec()
    store.copiar()  # o que se gravou desde a última hora certa
    store.close_all()
    instancia.libertar()
    return codigo


def nova_janela(cfg, repositorio):
    from app.servicos.projetos import Projetos
    from app.ui.main_window import MainWindow
    return MainWindow(definicoes(cfg), Projetos(repositorio), ligacoes(), ASSETS / "icon.png")


if __name__ == "__main__":
    sys.exit(main())
