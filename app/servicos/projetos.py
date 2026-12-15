"""Projetos: listar, criar, abrir, mudar de pasta, mudar o nome e apagar. Os dados de cada um (referências, chat...)
vêm em dados().

Cada projeto fica na pasta que o utilizador escolher (a base de dados do programa vai para a subpasta ArticLab); os
antigos continuam na pasta do programa até serem mudados de pasta.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..dominio.modelos import Projeto
from ..dominio.portas import Repositorio, RepositorioProjeto

_PROIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def nome_de_pasta(nome: str) -> str:
    """O nome do projeto como nome de pasta do Windows: sem os caracteres proibidos, nem ponto ou espaço no fim."""
    limpo = " ".join(_PROIBIDOS.sub(" ", nome).split()).rstrip(". ")[:120].rstrip(". ")
    if not limpo:
        return "Projeto"
    return limpo + "_" if limpo.lower() in _RESERVADOS else limpo


class Projetos:
    def __init__(self, repositorio: Repositorio):
        self.repositorio = repositorio

    def lista(self) -> list[Projeto]:
        """Por ordem alfabética."""
        return self.repositorio.list()

    def obter(self, pid: str) -> Projeto:
        return next(p for p in self.lista() if p.id == pid)

    def criar(self, nome: str, pasta: Path | None = None) -> Projeto:
        return self.repositorio.create(nome, pasta=pasta)

    def abrir_pasta(self, pasta: Path) -> Projeto | None:
        """O projeto que está nesta pasta (None se não tiver nenhum)."""
        return self.repositorio.abrir_pasta(pasta)

    def mover(self, pid: str, pasta: Path) -> Projeto:
        return self.repositorio.mover(pid, pasta)

    def soltar(self, pid: str) -> None:
        """Ninguém está a usar o projeto: fecha a base, para a pasta dele poder mudar de nome ou de sítio."""
        self.repositorio.soltar(pid)

    def pasta_dos_projetos(self) -> Path | None:
        return self.repositorio.pasta_dos_projetos()

    def lembrar_aberto(self, pid: str) -> None:
        self.repositorio.lembrar_aberto(pid)

    def ultimo_aberto(self) -> str | None:
        return self.repositorio.ultimo_aberto()

    def mudar_nome(self, pid: str, nome: str) -> None:
        self.dados(pid).set_project(pid, nome)

    def apagar(self, pid: str) -> None:
        self.repositorio.delete(pid)

    def dados(self, pid: str) -> RepositorioProjeto:
        return self.repositorio.db(pid)

    def fechar(self) -> None:
        self.repositorio.close_all()
