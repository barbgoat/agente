"""Sincronização peer-to-peer na rede local.

- Descoberta dos pares por mDNS (zeroconf), serviço "_refsync._tcp.local.".
- Cada PC tem a sua cópia de todas as bases de projeto e expõe um pequeno servidor HTTP.
- Cada PC puxa dos pares as linhas alteradas desde a última sincronização (cursor = changed_at
  no relógio do par) e aplica-as com last-writer-wins (updated_at). Sem servidor central, sem cloud.
- Apagar um projeto vale só para o PC onde se apaga: não volta a ser recebido, e os outros ficam com a sua cópia.
- Autenticação: token partilhado (cfg.sync.token, guardado encriptado) - cada pedido leva um HMAC com hora,
  e o token nunca circula na rede. Sem token configurado, a sincronização não arranca.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import socket
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from ..infra.config import DATA_DIR, SyncConfig
from ..infra.ficheiros import gravar, ler
from ..dominio.portas import Repositorio
from ..dominio.modelos import SYNC_TABLES

SERVICE = "_refsync._tcp.local."
MAX_SKEW_S = 300
STATE_FILE = DATA_DIR / "sync_estado.json"
log = logging.getLogger(__name__)


def sign(token: str, ts: str, path: str) -> str:
    return hmac.new(token.encode(), f"{ts}\n{path}".encode(), hashlib.sha256).hexdigest()


def verify(token: str, ts: str, path: str, sig: str) -> bool:
    try:
        if abs(time.time() - float(ts)) > MAX_SKEW_S:
            return False
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(sign(token, ts, path), sig or "")


class _State:
    def __init__(self, path: Path = STATE_FILE):
        self.path = Path(path)
        try:
            self.data = json.loads(ler(self.path))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("node_id", str(uuid.uuid4()))
        self.data.setdefault("cursores", {})
        self.lock = threading.Lock()

    @property
    def node_id(self) -> str:
        return self.data["node_id"]

    def cursor(self, peer: str, pid: str) -> float:
        return float(self.data["cursores"].get(peer, {}).get(pid, 0.0))

    def set_cursor(self, peer: str, pid: str, value: float) -> None:
        with self.lock:
            self.data["cursores"].setdefault(peer, {})[pid] = value
            self.save()

    def forget(self, pid: str) -> None:
        """Esquece até onde se recebeu o projeto, de todos os pares: na próxima vez vem completo."""
        with self.lock:
            for cursores in self.data["cursores"].values():
                cursores.pop(pid, None)

    def save(self) -> None:
        gravar(self.path, json.dumps(self.data, indent=1))


def receber_de_novo(pids: list[str], path: Path = STATE_FILE) -> None:
    """Depois de repor projetos com uma cópia: pede-os completos aos outros PCs, que podem ter o que lhe falta."""
    if pids and Path(path).exists():
        estado = _State(path)
        for pid in pids:
            estado.forget(pid)
        estado.save()


def make_handler(store: Repositorio, token: str, node_id: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # silencioso
            pass

        def _send(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not verify(token, self.headers.get("X-Sync-Ts"), self.path, self.headers.get("X-Sync-Sig")):
                return self._send(403, {"erro": "não autorizado"})
            u = urlparse(self.path)
            q = parse_qs(u.query)
            now = time.time()
            if u.path == "/sync/projetos":
                return self._send(200, {"node": node_id, "agora": now,
                                        "projetos": [{"id": p.id, "nome": p.nome} for p in store.list()]})
            if u.path == "/sync/alteracoes":
                pid = (q.get("projeto") or [""])[0]
                try:
                    since = float((q.get("desde") or ["0"])[0])
                except ValueError:
                    return self._send(400, {"erro": "desde inválido"})
                if not store.exists(pid):
                    return self._send(404, {"erro": "projeto"})
                return self._send(200, {"node": node_id, "agora": now,
                                        "alteracoes": store.db(pid).changes_since(since)})
            return self._send(404, {"erro": "caminho"})
    return Handler


class SyncService:
    def __init__(self, store: Repositorio, cfg: SyncConfig, state_path: Path = STATE_FILE,
                 on_event=None, use_mdns: bool = True):
        self.store = store
        self.cfg = cfg
        self.state = _State(state_path)
        self.on_event = on_event or (lambda msg: None)
        self.use_mdns = use_mdns
        self.peers: dict[str, tuple[str, int]] = {}   # node_id -> (ip, porta)
        self._httpd: ThreadingHTTPServer | None = None
        self._zc = None
        self._browser = None
        self._info = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.port = cfg.port

    @property
    def node_id(self) -> str:
        return self.state.node_id

    # ------------------------------------------------------------------ servidor
    def start(self) -> None:
        if not self.cfg.token:
            raise ValueError("Defina um token de sincronização (igual em todos os PCs).")
        self._httpd = ThreadingHTTPServer(("0.0.0.0", self.cfg.port),
                                          make_handler(self.store, self.cfg.token, self.node_id))
        self.port = self._httpd.server_address[1]
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        if self.use_mdns:
            self._start_mdns()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        self.on_event(f"Sincronização ativa na porta {self.port}")

    def stop(self) -> None:
        self._stop.set()
        if self._zc:
            try:
                if self._info:
                    self._zc.unregister_service(self._info)
                self._zc.close()
            except Exception:
                pass
            self._zc = None
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    # ------------------------------------------------------------------ mDNS
    def _start_mdns(self) -> None:
        from zeroconf import ServiceBrowser, ServiceInfo, Zeroconf

        ip = _local_ip()
        self._zc = Zeroconf()
        self._info = ServiceInfo(SERVICE, f"refsync-{self.node_id[:8]}.{SERVICE}",
                                 addresses=[socket.inet_aton(ip)], port=self.port,
                                 properties={"node": self.node_id})
        self._zc.register_service(self._info)
        svc = self

        class Listener:
            def add_service(self, zc, type_, name):
                info = zc.get_service_info(type_, name, 3000)
                if not info:
                    return
                node = (info.properties.get(b"node") or b"").decode()
                if node and node != svc.node_id and info.parsed_addresses():
                    svc.peers[node] = (info.parsed_addresses()[0], info.port)
                    svc.on_event(f"Par encontrado: {info.parsed_addresses()[0]}")

            def update_service(self, zc, type_, name):
                self.add_service(zc, type_, name)

            def remove_service(self, zc, type_, name):
                for node, _ in list(svc.peers.items()):
                    if name.startswith(f"refsync-{node[:8]}"):
                        svc.peers.pop(node, None)

        self._browser = ServiceBrowser(self._zc, SERVICE, Listener())

    # ------------------------------------------------------------------ cliente
    def _get(self, host: str, port: int, path: str) -> dict:
        ts = str(time.time())
        r = httpx.get(f"http://{host}:{port}{path}", timeout=10,
                      headers={"X-Sync-Ts": ts, "X-Sync-Sig": sign(self.cfg.token, ts, path)})
        r.raise_for_status()
        return r.json()

    def pull_from(self, host: str, port: int) -> int:
        """Puxa de um par todas as alterações novas. Devolve nº de linhas aplicadas."""
        info = self._get(host, port, "/sync/projetos")
        peer = info["node"]
        total = 0
        for p in info["projetos"]:
            pid = p["id"]
            if not self.store.valid_id(pid) or self.store.deleted(pid):
                continue
            if not self.store.exists(pid):
                self.state.forget(pid)
            since = self.state.cursor(peer, pid)
            data = self._get(host, port, f"/sync/alteracoes?projeto={pid}&desde={since}")
            try:
                db = self.store.receive(pid)  # cria a base vazia se não existir; o nome chega em "projetos"
                if db is None:  # apagado entretanto
                    continue
                for table in SYNC_TABLES:
                    total += db.merge_rows(table, data["alteracoes"].get(table, []))
            except sqlite3.Error as e:  # base estragada, ou projeto apagado a meio: os outros continuam
                log.warning("rede local, projeto %s: %s", pid, e)
                continue
            self.state.set_cursor(peer, pid, data["agora"] - 1.0)  # margem de 1 s
        return total

    def sync_now(self) -> int:
        total = 0
        for node, (host, port) in list(self.peers.items()):
            try:
                n = self.pull_from(host, port)
                total += n
                if n:
                    self.on_event(f"Recebidas {n} alterações de {host}")
            except (httpx.HTTPError, ValueError, LookupError, sqlite3.Error) as e:  # sqlite3: projeto apagado a meio
                self.on_event(f"Falha a sincronizar com {host}: {type(e).__name__}")
        return total

    def _loop(self) -> None:
        while not self._stop.wait(max(5, self.cfg.interval_s)):
            self.sync_now()


def _local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # não envia nada; só escolhe a interface da LAN
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()
