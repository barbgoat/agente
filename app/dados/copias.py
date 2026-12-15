"""Cópias de segurança dos projetos: data/copias/<id do projeto>/<AAAA-MM-DD>.db

Só se copia um projeto que mudou, e a cópia do dia vai sendo atualizada; as dos dias anteriores ficam como estavam. Estão no
mesmo disco: protegem de ficheiros estragados e de enganos, não da perda do PC.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from ..dominio.modelos import today
from ..infra.ficheiros import trocar

GUARDAR = 7                 # cópias por projeto: os últimos dias em que mudou
APAGADOS_DURANTE_DIAS = 30  # as de um projeto apagado ficam este tempo, para o caso de ter sido engano
_DIA = re.compile(r"\d{4}-\d{2}-\d{2}")


def em_bom_estado(ficheiro: Path) -> dict | None:
    """Dados do projeto (id, nome...) se a base estiver inteira; senão None. Não altera o ficheiro."""
    try:
        with closing(sqlite3.connect(f"{Path(ficheiro).resolve().as_uri()}?mode=ro", uri=True)) as c:
            c.row_factory = sqlite3.Row
            if c.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                return None
            linha = c.execute("SELECT * FROM projetos LIMIT 1").fetchone()
            return dict(linha) if linha else None
    except sqlite3.Error:
        return None


class Copias:
    def __init__(self, pasta: Path):
        self.pasta = Path(pasta)

    def lista(self, pid: str) -> list[Path]:
        """Da mais recente para a mais antiga."""
        return sorted((f for f in (self.pasta / pid).glob("*.db") if _DIA.fullmatch(f.stem)), reverse=True)

    def em_falta(self, pid: str, ficheiro: Path) -> bool:
        """O projeto mudou desde a última cópia?"""
        copias = self.lista(pid)
        return not copias or ficheiro.stat().st_mtime_ns > copias[0].stat().st_mtime_ns

    def fazer(self, pid: str, db) -> None:
        """Copia a base aberta (ProjectDB). A anterior só sai depois de a nova estar feita e verificada."""
        destino = self.pasta / pid / f"{today()}.db"
        destino.parent.mkdir(parents=True, exist_ok=True)
        novo = destino.with_suffix(".tmp")
        try:
            novo.unlink(missing_ok=True)
            db.copy_to(novo)
            if em_bom_estado(novo) is None:
                raise sqlite3.DatabaseError("a cópia não ficou em bom estado")
            trocar(novo, destino)
        finally:
            novo.unlink(missing_ok=True)
        for velha in self.lista(pid)[GUARDAR:]:
            velha.unlink()

    def repor(self, pid: str, ficheiro: Path) -> tuple[str, str] | None:
        """Troca uma base estragada pela cópia mais recente em bom estado e devolve (nome do projeto, dia da cópia).
        A estragada fica ao lado, em projeto.estragada.db. None se não houver cópia: não se mexe em nada."""
        for copia in self.lista(pid):
            info = em_bom_estado(copia)
            if info is None:
                continue
            novo = ficheiro.with_suffix(".tmp")
            shutil.copy2(copia, novo)  # com a data da cópia: não conta como mudança
            shutil.copy2(ficheiro, ficheiro.with_name("projeto.estragada.db"))
            for sufixo in ("-journal", "-wal", "-shm"):  # são da base estragada: aplicados à cópia, estragavam-na
                Path(f"{ficheiro}{sufixo}").unlink(missing_ok=True)
            trocar(novo, ficheiro)
            return info["nome"], copia.stem
        return None

    def limpar_apagados(self, apagados: dict[str, str]) -> None:
        """Tira as cópias dos projetos apagados há muito. apagados: id -> dia."""
        limite = time.strftime("%Y-%m-%d", time.localtime(time.time() - APAGADOS_DURANTE_DIAS * 86400))
        for d in self.pasta.glob("*"):
            dia = apagados.get(d.name)
            if d.is_dir() and isinstance(dia, str) and _DIA.fullmatch(dia) and dia < limite:
                shutil.rmtree(d, ignore_errors=True)
