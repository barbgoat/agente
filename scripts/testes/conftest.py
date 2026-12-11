import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # raiz do projeto (AGENT)

from app.db import ProjectStore  # noqa: E402

ALLOWED = ["fornecedor1.pt", "fabricante2.com"]


@pytest.fixture
def store(tmp_path):
    s = ProjectStore(tmp_path / "projetos")
    yield s
    s.close_all()


@pytest.fixture
def project(store):
    return store.create("Obra Teste")
