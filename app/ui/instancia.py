"""Uma só janela do programa: abrir outra vez traz para a frente a que já está aberta.

Um cadeado na pasta de dados diz se o programa já está a correr, e um canal local (só deste utilizador do
Windows) leva o pedido até à janela aberta. Cada pasta do programa tem o seu cadeado e o seu canal.
"""
from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QLockFile, QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from ..infra.config import DATA_DIR

PEDIDO = b"mostrar\n"
RESPOSTA = b"ok\n"
# Quanto esperar pela janela que já existe: tem de chegar para um arranque a frio (já passou dos 30 s) e para
# quando ela está ocupada.
ESPERA_S = 180.0


class InstanciaUnica(QObject):
    def __init__(self, pasta: Path = DATA_DIR):
        super().__init__()
        pasta = Path(pasta).resolve()
        pasta.mkdir(parents=True, exist_ok=True)
        self.nome = "ArticLab-" + hashlib.sha256(str(pasta).lower().encode()).hexdigest()[:16]
        self._cadeado = QLockFile(str(pasta / "programa.lock"))
        self._cadeado.setStaleLockTime(0)  # não caduca com o tempo; se o programa for abaixo, o Qt deteta-o
        self._servidor: QLocalServer | None = None
        self._mostrar: Callable[[], bool] | None = None

    def arrancar(self, espera_s: float = ESPERA_S) -> bool:
        """True: este processo abre a janela. False: já havia uma, que veio para a frente.

        Enquanto a outra está a abrir ou ocupada, espera que responda. Se ela fechar, ou nunca responder, abre
        uma nova: um clique no atalho nunca fica sem janela."""
        fim = time.monotonic() + espera_s
        while not self._cadeado.tryLock(0):
            if self._pedir_para_mostrar(max(0.0, fim - time.monotonic())):
                return False
            if time.monotonic() >= fim:
                break
            time.sleep(0.1)
        return True

    def atender(self, mostrar: Callable[[], bool]) -> None:
        """Já há janela: passa a responder aos novos cliques no atalho. mostrar() devolve False se ela já fechou."""
        self._mostrar = mostrar
        QLocalServer.removeServer(self.nome)
        self._servidor = QLocalServer(self)
        self._servidor.setSocketOptions(QLocalServer.UserAccessOption)
        self._servidor.newConnection.connect(self._nova_ligacao)
        self._servidor.listen(self.nome)

    def libertar(self) -> None:
        """Ao sair: a partir daqui, um novo clique no atalho abre uma janela nova."""
        if self._servidor:
            self._servidor.close()
            self._servidor = None
        self._cadeado.unlock()

    # ------------------------------------------------------------------ quem chega depois
    def _pedir_para_mostrar(self, espera_s: float) -> bool:
        s = QLocalSocket()
        s.connectToServer(self.nome)
        if not s.waitForConnected(300):
            return False  # ainda não há janela
        if sys.platform == "win32":
            # o Windows só deixa vir para a frente quem o utilizador acabou de abrir: passa essa vez à outra janela
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        s.write(PEDIDO)
        s.flush()
        respondeu = s.waitForReadyRead(int(espera_s * 1000)) and bytes(s.readAll().data()) == RESPOSTA
        s.abort()
        return respondeu

    # ------------------------------------------------------------------ quem já está aberto
    def _nova_ligacao(self) -> None:
        while self._servidor and (s := self._servidor.nextPendingConnection()):
            s.disconnected.connect(s.deleteLater)
            s.readyRead.connect(lambda s=s: self._ler(s))
            if s.bytesAvailable():  # o pedido pode ter chegado antes da ligação ser aceite
                self._ler(s)

    def _ler(self, s: QLocalSocket) -> None:
        if not s.canReadLine() or bytes(s.readLine().data()) != PEDIDO:
            return
        if self._mostrar():
            s.write(RESPOSTA)
            s.flush()
        else:
            s.abort()  # a janela já fechou: quem pediu volta a tentar e abre uma nova
