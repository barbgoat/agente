"""Os testes que falharam da última vez, para o correr_testes.bat juntar "falhados" a grupos ou áreas.

Lê a memória do pytest (cache_dir do pytest.ini, fora da pasta do projeto) e escreve os nomes das funções numa linha,
separados por " or " (a forma do -k do pytest). Sem falhas guardadas, não escreve nada.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def ultimos_falhados(pasta: Path | None = None) -> list[str]:
    pasta = pasta or Path(os.environ.get("LOCALAPPDATA", "")) / "ArticLab" / "pytest_cache"
    try:
        falhados = json.loads((pasta / "v" / "cache" / "lastfailed").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    nomes = (k.split("::")[-1].split("[")[0] for k, v in falhados.items() if v and "::" in k)
    return list(dict.fromkeys(nomes))


if __name__ == "__main__":
    print(" or ".join(ultimos_falhados()))
