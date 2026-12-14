"""Guarda as chaves das APIs e o token da rede local neste PC, encriptados.

Windows: DPAPI (CryptProtectData), ligada à conta do utilizador do Windows -
só esse utilizador, nesta máquina, consegue desencriptar.
Outros sistemas: Fernet (cryptography) com chave local em ficheiro com permissões 600.
"""
from __future__ import annotations

import base64
import logging
import os
import sys
from pathlib import Path

from .config import Config, DATA_DIR

log = logging.getLogger(__name__)
PARTILHA = "partilha"  # o token da rede local guarda-se como as chaves dos motores, em chave_partilha.bin
_ENTROPY = b"pesquisa-referencias-material-eletrico"


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(data: bytes) -> _Blob:
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))

    def _dpapi(data: bytes, protect: bool) -> bytes:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        src, ent, out = _blob(data), _blob(_ENTROPY), _Blob()
        fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        ok = fn(ctypes.byref(src), None if not protect else "api", ctypes.byref(ent),
                None, None, 0x1, ctypes.byref(out))  # 0x1 = CRYPTPROTECT_UI_FORBIDDEN
        if not ok:
            raise OSError("DPAPI falhou")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            kernel32.LocalFree(out.pbData)

    def _encrypt(data: bytes) -> bytes:
        return b"DPAPI1" + _dpapi(data, True)

    def _decrypt(blob: bytes) -> bytes:
        if not blob.startswith(b"DPAPI1"):
            raise ValueError("formato desconhecido")
        return _dpapi(blob[6:], False)

else:
    from cryptography.fernet import Fernet

    _FERNET_KEY = DATA_DIR / ".fernet.key"

    def _fernet() -> Fernet:
        if not _FERNET_KEY.exists():
            _FERNET_KEY.parent.mkdir(parents=True, exist_ok=True)
            _FERNET_KEY.write_bytes(Fernet.generate_key())
            os.chmod(_FERNET_KEY, 0o600)
        return Fernet(_FERNET_KEY.read_bytes())

    def _encrypt(data: bytes) -> bytes:
        return b"FERNET1" + _fernet().encrypt(data)

    def _decrypt(blob: bytes) -> bytes:
        if not blob.startswith(b"FERNET1"):
            raise ValueError("formato desconhecido")
        return _fernet().decrypt(blob[7:])


def key_path(motor: str) -> Path:
    if motor not in ("claude", "openai", PARTILHA):
        raise ValueError("motor desconhecido")
    return DATA_DIR / f"chave_{motor}.bin"


def save_api_key(motor: str, key: str, path: Path | None = None) -> None:
    path = path or key_path(motor)
    key = key.strip()
    if not key:
        raise ValueError("chave vazia")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64encode(_encrypt(key.encode("utf-8"))))
    if sys.platform != "win32":
        os.chmod(path, 0o600)


def load_api_key(motor: str, path: Path | None = None) -> str | None:
    path = path or key_path(motor)
    if not path.exists():
        return None
    try:
        return _decrypt(base64.b64decode(path.read_bytes())).decode("utf-8")
    except Exception:
        return None


def delete_api_key(motor: str, path: Path | None = None) -> None:
    path = path or key_path(motor)
    if path.exists():
        path.unlink()


def abrir_token(cfg: Config) -> None:
    """Põe em cfg o token da rede local. Se ainda estiver escrito no config.json (versões antigas, ou posto lá à
    mão), passa-o para o ficheiro encriptado e tira-o de lá."""
    if cfg.sync.token:
        try:
            save_api_key(PARTILHA, cfg.sync.token)
            cfg.save()
            log.info("token da rede local passado do config.json para o ficheiro encriptado")
        except (OSError, ValueError) as e:
            log.error("não consegui encriptar o token da rede local: %s", type(e).__name__)
        return
    cfg.sync.token = load_api_key(PARTILHA) or ""
    if cfg.sync.enabled and not cfg.sync.token:
        log.warning("rede local ligada, mas sem token que se consiga ler")
