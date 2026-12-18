"""Lê o regras.toml (os números e as listas das regras de pesquisa) e entrega-o ao domínio (dominio/parametros.py).

Se o ficheiro faltar ou tiver um erro, usa a última cópia boa (data/regras_ok.toml) e devolve um aviso; sem cópia boa,
falha com a explicação (não se pesquisa com números que ninguém escolheu).
"""
from __future__ import annotations

import logging
import tomllib
from dataclasses import fields
from pathlib import Path

from ..dominio import parametros
from ..dominio.dominios_web import normalize_domain
from ..dominio.parametros import Excecao, FIXA, FLEXIVEL, MINIMA, Regras, Valores
from ..dominio.texto import sem_acentos
from .config import DATA_DIR, ROOT

log = logging.getLogger(__name__)

REGRAS_PATH = ROOT / "regras.toml"
COPIA_BOA = DATA_DIR / "regras_ok.toml"
_TIPOS = {"fixa": FIXA, "minima": MINIMA, "flexivel": FLEXIVEL}


class RegrasInvalidas(ValueError):
    pass


def _tuplo(x, onde: str) -> tuple[str, ...]:
    if not isinstance(x, list) or not all(isinstance(i, str) for i in x):
        raise RegrasInvalidas(f"{onde}: tem de ser uma lista de textos")
    return tuple(x)


def _tipos(d: dict, onde: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for chave, tipo in _TIPOS.items():
        for nome in _tuplo(d.get(chave, []), f"{onde}.{chave}"):
            if nome in out:
                raise RegrasInvalidas(f"{onde}: \"{nome}\" está em mais do que um tipo")
            out[nome] = tipo
    return out


def interpretar(texto: str) -> Regras:
    """O conteúdo do regras.toml -> Regras. RegrasInvalidas com o que está mal."""
    try:
        d = tomllib.loads(texto)
    except tomllib.TOMLDecodeError as e:
        raise RegrasInvalidas(f"o ficheiro tem um erro de escrita ({e})") from e
    vals = d.get("valores") or {}
    faltam = [f.name for f in fields(Valores) if f.name not in vals]
    if faltam:
        raise RegrasInvalidas(f"faltam valores: {', '.join(faltam)}")
    a_mais = sorted(set(vals) - {f.name for f in fields(Valores)})
    if a_mais:
        raise RegrasInvalidas(f"valores desconhecidos: {', '.join(a_mais)}")
    for nome, x in vals.items():
        if not isinstance(x, (int, float)) or isinstance(x, bool) or x < 0:
            raise RegrasInvalidas(f"{nome}: tem de ser um número igual ou maior do que zero")
    valores = Valores(**vals)
    limites = dict(d.get("limites") or {})
    for car, nome in limites.items():
        if nome not in vals:
            raise RegrasInvalidas(f"limites.{car}: \"{nome}\" não está em [valores]")
    excecoes = []
    for nome, e in (d.get("excecoes") or {}).items():
        lim = dict(e.get("limites") or {})
        mx = e.get("maximo_vezes", "")
        for x in (*lim.values(), *([mx] if mx else [])):
            if x not in vals:
                raise RegrasInvalidas(f"excecoes.{nome}: \"{x}\" não está em [valores]")
        excecoes.append(Excecao(nome, _tuplo(e.get("palavras", []), f"excecoes.{nome}.palavras"),
                                _tipos(e, f"excecoes.{nome}"), lim, mx))
    marcas = d.get("marcas") or {}
    tele = marcas.get("telemecanique") or {}
    pedido = d.get("pedido") or {}
    estado = d.get("estado") or {}
    exa = d.get("exa") or {}
    exa_marcas = exa.get("marcas") or {}
    if not isinstance(exa_marcas, dict) or not all(isinstance(s, str) and s.strip() for s in exa_marcas.values()):
        raise RegrasInvalidas("exa.marcas: cada marca tem de ter um site (um texto)")
    return Regras(
        valores=valores, tipos=_tipos(d.get("tipos") or {}, "tipos"), limites=limites, excecoes=tuple(excecoes),
        marcas_antigas={k.lower(): v for k, v in (marcas.get("antigas") or {}).items()},
        telemecanique_comando=_tuplo(tele.get("comando", []), "marcas.telemecanique.comando"),
        telemecanique_sensores=_tuplo(tele.get("sensores", []), "marcas.telemecanique.sensores"),
        lugares_e_usos=_tuplo(pedido.get("lugares_e_usos", []), "pedido.lugares_e_usos"),
        medidas_de_comprimento={k: _tuplo(x, f"pedido.medidas_de_comprimento.{k}")
                                for k, x in (pedido.get("medidas_de_comprimento") or {}).items()},
        estado={k: _tuplo(x, f"estado.{k}") for k, x in estado.items()},
        fornecedores_habituais=_tuplo((d.get("ordem") or {}).get("fornecedores_habituais", []),
                                      "ordem.fornecedores_habituais"),
        exa_lojas=tuple(normalize_domain(s) for s in _tuplo(exa.get("lojas", []), "exa.lojas")),
        exa_marcas={sem_acentos(k).strip().lower(): normalize_domain(s) for k, s in exa_marcas.items()},
        aparelhos=tuple(" ".join(sem_acentos(a).lower().split())
                        for a in _tuplo(pedido.get("aparelhos", []), "pedido.aparelhos")))


def carregar(caminho: Path = REGRAS_PATH, copia: Path = COPIA_BOA) -> tuple[Regras, str | None]:
    """Lê o ficheiro, entrega-o ao domínio e guarda-o como cópia boa. (regras, aviso): aviso se valeu a cópia boa."""
    try:
        texto = caminho.read_text(encoding="utf-8")
        regras = interpretar(texto)
    except (OSError, UnicodeDecodeError, RegrasInvalidas) as e:
        motivo = "não existe" if isinstance(e, FileNotFoundError) else str(e) if isinstance(e, RegrasInvalidas) \
            else "não se conseguiu ler"
        try:
            regras = interpretar(copia.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, RegrasInvalidas):
            raise RegrasInvalidas(f"O {caminho.name} {motivo}, e não há uma cópia boa anterior. Reponha o ficheiro "
                                  "(vem com o programa) antes de pesquisar.") from e
        log.warning("regras.toml: %s; uso a última cópia boa", motivo)
        parametros.definir(regras)
        return regras, (f"O {caminho.name} {motivo}: estou a usar a última versão boa. Corrija-o para as alterações "
                        "contarem.")
    parametros.definir(regras)
    try:
        if not copia.exists() or copia.read_text(encoding="utf-8") != texto:
            copia.parent.mkdir(parents=True, exist_ok=True)
            copia.write_text(texto, encoding="utf-8")
    except OSError as e:  # sem a cópia, a app funciona na mesma
        log.warning("não consegui guardar a cópia boa do regras.toml: %s", type(e).__name__)
    return regras, None


def juntar_lojas(cfg, regras: Regras) -> None:
    """7.1: as lojas obrigatórias do regras.toml pesquisam-se sempre, mesmo que faltem em config.json > exa > sites (que a
    app regrava com a lista que tinha ao abrir). Um site obrigatório não é também extra."""
    cfg.exa.sites += [s for s in regras.exa_lojas if s not in cfg.exa.sites]
    cfg.exa.extras = [s for s in cfg.exa.extras if s not in regras.exa_lojas]
