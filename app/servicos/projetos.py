"""Projetos: listar, criar, mudar o nome e apagar. Os dados de cada um (referências, chat...) vêm em dados()."""
from __future__ import annotations

from ..dominio.modelos import Projeto
from ..dominio.portas import Repositorio, RepositorioProjeto


class Projetos:
    def __init__(self, repositorio: Repositorio):
        self.repositorio = repositorio

    def lista(self) -> list[Projeto]:
        return self.repositorio.list()

    def obter(self, pid: str) -> Projeto:
        return next(p for p in self.lista() if p.id == pid)

    def criar(self, nome: str) -> Projeto:
        return self.repositorio.create(nome)

    def mudar_nome(self, pid: str, nome: str) -> None:
        self.dados(pid).set_project(pid, nome)

    def apagar(self, pid: str) -> None:
        self.repositorio.delete(pid)

    def dados(self, pid: str) -> RepositorioProjeto:
        return self.repositorio.db(pid)

    def fechar(self) -> None:
        self.repositorio.close_all()
