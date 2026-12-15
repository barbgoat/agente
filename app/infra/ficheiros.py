"""Ler e gravar ficheiros sem o risco de ficarem a meio (falha de luz, disco cheio, programa fechado à força)."""
from __future__ import annotations

import os
import time
from pathlib import Path

TENTATIVAS = 5  # no Windows, o antivírus pode ter o ficheiro preso por um instante (medido: até 40 ms); espera até 0,5 s


def _insistir(fn, *a):
    for i in range(1, TENTATIVAS + 1):
        try:
            return fn(*a)
        except PermissionError:
            if i == TENTATIVAS:
                raise
            time.sleep(0.05 * i)


def ler(ficheiro: Path) -> str:
    return _insistir(Path(ficheiro).read_text, "utf-8-sig")  # -sig: aceita o BOM que alguns programas do Windows põem


def trocar(novo: Path, destino: Path) -> None:
    """Põe `novo` no lugar de `destino`, de uma só vez."""
    _insistir(os.replace, novo, destino)


def gravar(destino: Path, texto: str) -> None:
    """Escreve ao lado e só depois troca: em `destino` está sempre a versão antiga ou a nova, completas."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    novo = destino.with_name(destino.name + ".tmp")
    try:
        with open(novo, "w", encoding="utf-8") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())  # no disco antes da troca
        trocar(novo, destino)
    except OSError:
        novo.unlink(missing_ok=True)
        raise
