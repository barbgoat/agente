import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # raiz do projeto (AGENT)

from app.infra.config import Config  # noqa: E402
from app.dados.projeto_db import ProjectStore  # noqa: E402

ALLOWED = ["fornecedor1.pt", "fabricante2.com"]


@pytest.fixture(autouse=True)
def config_verdadeira_intocada(tmp_path, monkeypatch):
    """Nenhum teste grava no config.json do programa (ex: ao mudar de nível na janela)."""
    gravar = Config.save
    monkeypatch.setattr(Config, "save", lambda self, path=tmp_path / "config.json": gravar(self, path))


@pytest.fixture
def store(tmp_path):
    s = ProjectStore(tmp_path / "projetos")
    yield s
    s.close_all()


@pytest.fixture
def project(store):
    return store.create("Obra Teste")
