"""A pasta do programa e as camadas (ver dominio/portas.py)."""
from pathlib import Path

import pytest

from app.infra import config
from app.llm import prompts
from app.llm.claude import ClaudeProvider
from app.llm.motor import Engine
from main import ligacoes
from app.dados.catalogo_db import Catalogo
from app.dados.projeto_db import ProjectDB, ProjectStore
from app.dominio import portas
from app.fontes.base import Fonte
from app.fontes.registo import MODULOS

RAIZ = Path(__file__).resolve().parents[2]


def test_leitor_motor_e_ligacoes_cumprem_as_portas():
    lig = ligacoes()
    leitor = lig.novo_leitor(config.Config())
    motor = Engine(ClaudeProvider(config.ClaudeConfig(), None))
    for porta, objeto in ((portas.LeitorWeb, leitor), (portas.Motor, motor), (portas.Definicoes, config.Config()),
                           (portas.Catalogos, lig.catalogos)):
        membros = {n for n in vars(porta) if not n.startswith("_")} | set(porta.__annotations__)
        assert not [n for n in membros if not hasattr(objeto, n)]
    assert isinstance(lig.fonte_para(config.Site("loja.sonepar.pt"), leitor), MODULOS["loja.sonepar.pt"])
    leitor.close()


def test_dados_encontrados_a_partir_do_modulo_de_configuracao():
    """Se o módulo mudar de pasta e a raiz ficar errada, a app abre sem projetos, chaves nem definições."""
    assert config.ROOT == RAIZ
    assert config.DATA_DIR == RAIZ / "data"
    assert config.PROJECTS_DIR == RAIZ / "data" / "projetos"
    assert config.CONFIG_PATH == RAIZ / "config.json"
    assert (config.PROMPTS_DIR / "sistema.txt").is_file()


@pytest.mark.parametrize("onde", ["app/config.py", "app/infra/config.py", "app/a/b/c/config.py"])
def test_raiz_nao_depende_da_profundidade(tmp_path, onde):
    (tmp_path / "main.py").touch()
    f = tmp_path / onde
    f.parent.mkdir(parents=True)
    f.touch()
    assert config.raiz(f) == tmp_path.resolve()


def test_raiz_desconhecida_da_erro_em_vez_de_usar_outra_pasta(tmp_path):
    with pytest.raises(RuntimeError):
        config.raiz(tmp_path / "app" / "config.py")


@pytest.mark.parametrize("porta, classe", [
    (portas.Catalogo, Catalogo), (portas.RepositorioProjeto, ProjectDB), (portas.Repositorio, ProjectStore),
    (portas.Fonte, Fonte), (portas.Prompts, prompts), (portas.MotorLLM, ClaudeProvider), *((portas.Fonte, c) for c in MODULOS.values())])
def test_implementacoes_cumprem_as_portas(porta, classe):
    membros = {n for n in vars(porta) if not n.startswith("_")} | set(porta.__annotations__)
    assert membros and not [n for n in membros if not hasattr(classe, n)]
