"""Execução de tarefas longas fora da thread da interface."""
from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal


log = logging.getLogger("articlab.ui")


class Worker(QThread):
    progress = Signal(str)
    parcial = Signal(object)  # os resultados sem motor de um pedido, antes da resposta final (nível LOW)
    item = Signal(object)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[["Worker"], Any], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn(self))
        except Exception as e:  # noqa: BLE001 - mostrado ao utilizador
            traceback.print_exc()
            log.error("tarefa interrompida", exc_info=True)
            self.failed.emit(f"{type(e).__name__}: {e}")
