"""Regras de dependência entre as camadas de app/, lidas dos imports com ast (incluindo os que estão dentro de funções)."""
import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

# camada -> o que pode importar, além dela própria
PERMITIDO = {
    "dominio": set(),
    "servicos": {"dominio"},
    "extracao": {"dominio"},
    "infra": {"dominio"},
    "dados": {"dominio", "infra"},
    "llm": {"dominio", "infra"},
    "sync": {"dominio", "infra"},
    "fontes": {"dominio", "infra", "extracao"},
    "ui": {"dominio", "servicos"},
}

# Dívida conhecida, a esvaziar com servicos/projetos.py e servicos/definicoes.py. Não acrescentar: a lista tem de
# ser igual ao que existe, por isso uma exceção que deixe de ser precisa também faz falhar o teste.
EXCECOES = {
    ("ui/icon.py", "infra"),
    ("ui/instancia.py", "infra"),
    ("ui/main_window.py", "dados"),
    ("ui/main_window.py", "infra"),
    ("ui/main_window.py", "llm"),
    ("ui/main_window.py", "sync"),
    ("ui/project_view.py", "dados"),
    ("ui/project_view.py", "infra"),
    ("ui/settings_dialog.py", "fontes"),
    ("ui/settings_dialog.py", "infra"),
    ("ui/settings_dialog.py", "llm"),
    ("ui/theme.py", "infra"),
}

# bibliotecas de acesso ao exterior, proibidas no domínio
EXTERIOR = {"anthropic", "bs4", "ctypes", "httpx", "PySide6", "shutil", "socket", "sqlite3", "subprocess", "urllib.request"}


def modulos_importados(codigo: str, pacote: str) -> set[str]:
    """Nomes completos do que o código importa. pacote: onde está o ficheiro, ex: "app.ui"."""
    out = set()
    for n in ast.walk(ast.parse(codigo)):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                partes = pacote.split(".")
                base = ".".join(partes[:len(partes) - n.level + 1] + ([n.module] if n.module else []))
            # "from app import ui" e "from ..servicos import pedidos": o nome importado pode ser um módulo
            out |= {f"{base}.{a.name}" for a in n.names}
    return out


def camadas(codigo: str, camada: str) -> set[str]:
    """Outras camadas de app/ que o código importa."""
    partes = [m.split(".") for m in modulos_importados(codigo, f"app.{camada}")]
    return {p[1] for p in partes if p[0] == "app" and len(p) > 1} - {camada}


def ficheiros() -> list[Path]:
    return sorted((RAIZ / "app").glob("**/*.py"))


def camada_de(f: Path) -> str:
    return f.relative_to(RAIZ / "app").parts[0]


def test_todos_os_modulos_estao_numa_camada():
    soltos = [f.name for f in ficheiros() if f.parent == RAIZ / "app" and f.name != "__init__.py"]
    assert soltos == []
    assert {camada_de(f) for f in ficheiros() if f.parent != RAIZ / "app"} == set(PERMITIDO)


def test_as_camadas_so_importam_o_que_podem():
    violacoes = set()
    for f in ficheiros():
        if f.parent == RAIZ / "app":
            continue
        c = camada_de(f)
        nome = f.relative_to(RAIZ / "app").as_posix()
        violacoes |= {(nome, x) for x in camadas(f.read_text(encoding="utf-8"), c) - PERMITIDO[c]}
    assert violacoes - EXCECOES == set(), "imports proibidos (ficheiro, camada importada)"
    assert EXCECOES - violacoes == set(), "exceções que já não são precisas: tirar da lista"


def test_o_dominio_nao_acede_ao_exterior():
    for f in (RAIZ / "app" / "dominio").glob("*.py"):
        codigo = f.read_text(encoding="utf-8")
        mods = modulos_importados(codigo, "app.dominio")
        assert not [m for m in mods if any(m == x or m.startswith(x + ".") for x in EXTERIOR)], f.name
        chamadas = {n.func.id for n in ast.walk(ast.parse(codigo)) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name)}
        assert "open" not in chamadas, f.name


def test_so_a_interface_usa_o_qt():
    for f in ficheiros():
        mods = modulos_importados(f.read_text(encoding="utf-8"), "app." + camada_de(f))
        assert camada_de(f) == "ui" or not [m for m in mods if m.startswith("PySide6")], f.name


def test_o_que_e_de_um_site_fica_em_fontes():
    """Nenhum endereço ou nome da loja no código das outras camadas (comentários e docstrings podem dar exemplos)."""
    for f in ficheiros():
        if camada_de(f) == "fontes":
            continue
        arvore = ast.parse(f.read_text(encoding="utf-8"))
        docs = {id(n.value) for n in ast.walk(arvore) if isinstance(n, ast.Expr)}
        textos = [n.value for n in ast.walk(arvore)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
        nomes = [n.id for n in ast.walk(arvore) if isinstance(n, ast.Name)]
        assert not [t for t in textos + nomes if "sonepar" in t.lower()], f.name


@pytest.mark.parametrize("codigo, esperado", [
    ("from ..dados.projeto_db import ProjectStore", {"dados"}),
    ("from .. import dados", {"dados"}),
    ("import app.llm.motor as m", {"llm"}),
    ("from app.infra import config", {"infra"}),
    ("def f():\n    from ..sync.lan import SyncService", {"sync"}),
    ("from .theme import icon\nimport json\nfrom ..ui import worker", set()),
])
def test_a_verificacao_apanha_todas_as_formas_de_importar(codigo, esperado):
    assert camadas(codigo, "ui") == esperado
