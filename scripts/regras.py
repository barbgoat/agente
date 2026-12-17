"""REGRAS.md e regras.toml: atualiza a tabela "Valores atuais" do fim do REGRAS.md e lista as regras sem teste.

Correr depois de mudar um valor no regras.toml:  .venv\\Scripts\\python scripts\\regras.py
Um teste (test_regras_ficheiro__tabela_do_regras_md_em_dia) falha se a tabela não estiver em dia.

Cada teste de uma regra de pesquisa diz, no docstring, o número da regra que prova: "(regra 3.11)" ou
"(regras 3.11, 3.12)". As regras do REGRAS.md que nenhum teste cita aparecem como "sem teste".
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REGRAS_MD = RAIZ / "REGRAS.md"
REGRAS_TOML = RAIZ / "regras.toml"
CONFIG = RAIZ / "config.json"
TESTES = RAIZ / "scripts" / "testes" / "test_articlab.py"
TITULO = "## Valores atuais"
_UNIDADE = (("_pct", " %"), ("_s", " s"), ("_k", " K"), ("_dias", " dias"), ("_mb", " MB"), ("_minutos", " min"))


def _corpo(md: str) -> str:
    return md.split(TITULO)[0]


def numeros_das_regras(md: str) -> list[str]:
    """Os números das regras, pela ordem do documento ("1.1", ..., "10.4")."""
    return re.findall(r"^(\d+\.\d+) ", _corpo(md), re.M)


def _regras_de_cada_nome(md: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for bloco in re.split(r"(?=^\d+\.\d+ )", _corpo(md), flags=re.M):
        m = re.match(r"(\d+\.\d+) ", bloco)
        if not m:
            continue
        for nome in re.findall(r"`([a-z][a-z0-9_]*)`", bloco):
            out.setdefault(nome, [])
            if m[1] not in out[nome]:
                out[nome].append(m[1])
    return out


def _valor(nome: str, x) -> str:
    n = f"{x:g}" if isinstance(x, (int, float)) else str(x)
    return n + next((u for suf, u in _UNIDADE if nome.endswith(suf)), "")


def tabela(md: str, valores: dict, limite_exa) -> str:
    """A secção "Valores atuais", pela ordem do regras.toml (e o limite mensal da Exa, do config.json)."""
    regras = _regras_de_cada_nome(md)
    linhas = [TITULO, "",
              "Gerada a partir do `regras.toml` (e do `config.json`, para o limite da Exa) pelo `scripts\\regras.py`. "
              "Não se edita à\nmão.", "", "| Nome | Valor | Regras |", "|---|---|---|"]
    todos = dict(valores)
    if "exa_limite_mensal" in regras:  # fica no config.json: entra a seguir a exa_cache_dias
        novos = {}
        for k, x in todos.items():
            novos[k] = x
            if k == "exa_cache_dias":
                novos["exa_limite_mensal"] = f"{limite_exa} (config.json)"
        todos = novos
    for nome, x in todos.items():
        linhas.append(f"| `{nome}` | {_valor(nome, x)} | {', '.join(regras.get(nome, [])) or '-'} |")
    return "\n".join(linhas) + "\n"


def documento_em_dia(md: str, toml_texto: str, config_texto: str) -> str:
    """O REGRAS.md com a tabela do fim gerada de novo."""
    valores = tomllib.loads(toml_texto)["valores"]
    limite = json.loads(config_texto).get("exa", {}).get("limite_mensal", "")
    return _corpo(md) + tabela(md, valores, limite)


def regras_citadas(testes: str) -> set[str]:
    """Os números de regra que os testes citam: "(regra 3.11)", "(regras 3.11, 3.12 e 4.1)"."""
    out: set[str] = set()
    for m in re.finditer(r"\bregras?\s+((?:\d+\.\d+)(?:\s*(?:,|e)\s*\d+\.\d+)*)", testes):
        out.update(re.findall(r"\d+\.\d+", m[1]))
    return out


def sem_teste(md: str, testes: str) -> list[str]:
    citadas = regras_citadas(testes)
    return [n for n in numeros_das_regras(md) if n not in citadas]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    md = REGRAS_MD.read_text(encoding="utf-8")
    novo = documento_em_dia(md, REGRAS_TOML.read_text(encoding="utf-8"), CONFIG.read_text(encoding="utf-8"))
    if novo != md:
        REGRAS_MD.write_text(novo, encoding="utf-8", newline="\n")
        print("REGRAS.md: tabela dos valores atualizada.")
    else:
        print("REGRAS.md: a tabela dos valores já estava em dia.")
    falta = sem_teste(novo, TESTES.read_text(encoding="utf-8"))
    print(f"Regras sem teste ({len(falta)}): {', '.join(falta) if falta else 'nenhuma'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
