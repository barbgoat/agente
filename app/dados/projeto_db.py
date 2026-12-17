"""Base de dados SQLite: uma por projeto (<pasta do projeto>/ArticLab/projeto.db, ou data/projetos/<id>/projeto.db).

Tabelas: projetos, referencias, rejeitadas, pedidos, comparacoes (+ chat local e índice FTS5).
Cada linha sincronizável tem:
  updated_at - hora do autor da alteração (decide conflitos: last-writer-wins)
  changed_at - hora local em que a linha mudou nesta máquina (cursor da sincronização)

A janela, as pesquisas e a rede local usam as mesmas bases ao mesmo tempo, cada uma na sua thread. Por isso cada
operação de ProjectDB e de ProjectStore corre até ao fim antes de outra começar (um_de_cada_vez).
"""
from __future__ import annotations

import functools
import inspect
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator

from ..dominio import texto as embeddings
from ..infra.config import PROJECTS_DIR
from ..infra.ficheiros import gravar, ler, trocar
from ..dominio.modelos import NAO_ENCONTRADO, Projeto, SYNC_TABLES, today
from ..dominio.regras import code_in_text
from ..dominio.texto import looks_like_code, norm_ref, sem_acentos
from .copias import Copias, em_bom_estado

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS projetos (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    criado TEXT NOT NULL,
    updated_at REAL NOT NULL,
    changed_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS referencias (
    id TEXT PRIMARY KEY,
    fornecedor TEXT,
    marca TEXT,
    referencia TEXT NOT NULL,
    descricao TEXT,
    datasheet TEXT,
    preco TEXT,
    data TEXT,
    validado INTEGER NOT NULL DEFAULT 1,
    link TEXT,
    confianca TEXT,
    quantidade REAL,
    pedido_original TEXT,
    motor TEXT,
    emb TEXT,
    updated_at REAL NOT NULL,
    changed_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rejeitadas (
    id TEXT PRIMARY KEY,
    referencia TEXT NOT NULL,
    marca TEXT,
    fornecedor TEXT,
    pedido_original TEXT,
    motor TEXT,
    data TEXT,
    motivo TEXT,
    ativa INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL,
    changed_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pedidos (
    id TEXT PRIMARY KEY,
    fornecedor TEXT NOT NULL,
    corpo TEXT NOT NULL,
    data TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'rascunho',
    updated_at REAL NOT NULL,
    changed_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS comparacoes (
    id TEXT PRIMARY KEY,
    grupo TEXT NOT NULL,
    ts REAL NOT NULL,
    pedido TEXT NOT NULL,
    motor TEXT NOT NULL,
    modelo TEXT,
    tempo_s REAL,
    custo_usd REAL,
    n_resultados INTEGER,
    resultados TEXT,
    erro TEXT,
    validados INTEGER NOT NULL DEFAULT 0,
    rejeitados INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    changed_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chat (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    papel TEXT NOT NULL,
    texto TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS referencias_fts USING fts5(
    id UNINDEXED, texto, tokenize = 'unicode61 remove_diacritics 2'
);
"""

REF_FIELDS = ("fornecedor", "marca", "referencia", "descricao", "datasheet", "preco", "data",
              "link", "confianca", "quantidade", "pedido_original", "motor")


def _now2() -> tuple[float, float]:
    t = time.time()
    return t, t


def _tokens(text: str) -> list[str]:
    """Termos normalizados; separa números de unidades ("12mm" -> "12", "mm"; "12x8" -> "12", "8")."""
    t = embeddings.normalize_text(text)
    t = re.sub(r"(?<=\d)(?=[a-z])|(?<=[a-z])(?=\d)", " ", t)
    t = re.sub(r"(?<=\d)x(?=\d)", " ", t)
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)
    out = []
    for w in re.findall(r"[a-z]+|\d+(?:[./]\d+)?", t):
        if w not in out and w not in _STOP:
            out.append(w)
    return out


_STOP = {"de", "do", "da", "dos", "das", "com", "para", "em", "e", "o", "a", "os", "as", "um", "uma", "x"}


def _somar_ao_guardado(antigo: dict, novo: dict) -> tuple[float | None, str | None]:
    """(quantidade, material pedido) de uma referência que já estava guardada e volta a ser validada. Soma-se, para nada
    se perder; se for o mesmo pedido com a mesma quantidade, é a mesma compra validada outra vez."""
    q0, q1 = antigo.get("quantidade"), novo.get("quantidade")
    p0, p1 = (antigo.get("pedido_original") or "").strip(), (novo.get("pedido_original") or "").strip()
    pedidos = [p for p in p0.split(" · ") if p]
    mesmo = p1.lower() in [p.lower() for p in pedidos]
    if p1 and not mesmo:
        pedidos.append(p1)
    if q0 is None or q1 is None or (mesmo and q0 == q1):
        q = q0 if q1 is None else q1
    else:
        q = q0 + q1
    return q, " · ".join(pedidos) or None


def _ref_text(r: dict) -> str:
    return " ".join(str(r.get(k) or "") for k in ("referencia", "marca", "descricao", "pedido_original", "fornecedor"))


def um_de_cada_vez(cls):
    """Cada método da classe espera pela sua vez (self._vez). Vale para todos, para nenhum novo ficar esquecido."""
    def com_vez(f):
        @functools.wraps(f)
        def g(self, *args, **kw):
            with self._vez:
                return f(self, *args, **kw)
        return g

    for nome, f in list(vars(cls).items()):
        if inspect.isfunction(f) and not nome.startswith("__"):
            setattr(cls, nome, com_vez(f))
    return cls


@um_de_cada_vez
class ProjectDB:
    def __init__(self, db_path: Path):
        self._vez = threading.RLock()  # RLock: uns métodos chamam outros
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.executescript(SCHEMA)
            if "motivo" not in {r[1] for r in self.conn.execute("PRAGMA table_info(rejeitadas)")}:
                self.conn.execute("ALTER TABLE rejeitadas ADD COLUMN motivo TEXT")  # base de uma versão anterior
            self.conn.commit()
        except sqlite3.Error:
            self.conn.close()  # senão o ficheiro ficava preso, e no Windows não se podia repor
            raise

    def close(self) -> None:
        self.conn.close()

    def intact(self) -> bool:
        return self.conn.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"

    def copy_to(self, ficheiro: Path) -> None:
        """Cópia completa, com a base aberta."""
        destino = sqlite3.connect(ficheiro)
        try:
            self.conn.backup(destino)
        finally:
            destino.close()

    # ---------------------------------------------------------------- projeto
    def project_info(self) -> dict | None:
        row = self.conn.execute("SELECT * FROM projetos LIMIT 1").fetchone()
        return dict(row) if row else None

    def set_project(self, pid: str, nome: str) -> None:
        self.conn.execute(
            "INSERT INTO projetos(id,nome,criado,updated_at,changed_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET nome=excluded.nome, updated_at=excluded.updated_at, "
            "changed_at=excluded.changed_at", (pid, nome, today(), *_now2()))
        self.conn.commit()

    # ---------------------------------------------------------------- referências
    def save_reference(self, item: dict) -> str:
        """Grava uma referência validada. Mesma ref + mesmo fornecedor -> atualiza a que já lá está: as quantidades somam-se
        e o que o resultado novo não traz (preço, datasheet...) fica como estava."""
        ref = (item.get("referencia") or "").strip()
        if not ref or ref.lower() == NAO_ENCONTRADO:
            raise ValueError("Referência vazia ou 'não encontrado' não pode ser validada")
        existing = None
        for row in self.conn.execute("SELECT * FROM referencias WHERE IFNULL(fornecedor,'')=?",
                                     (item.get("fornecedor") or "",)):
            if norm_ref(row["referencia"]) == norm_ref(ref):
                existing = dict(row)
                break
        rid = existing["id"] if existing else str(uuid.uuid4())
        values = {f: item.get(f) for f in REF_FIELDS}
        values["referencia"] = ref
        if existing and existing["validado"]:  # (uma que foi apagada começa do zero)
            if not values["preco"]:
                values["data"] = existing["data"]  # a data é a do preço
            for f in REF_FIELDS:
                if values[f] in (None, ""):
                    values[f] = existing[f]
            values["quantidade"], values["pedido_original"] = _somar_ao_guardado(existing, item)
        values["data"] = values["data"] or today()
        emb = embeddings.dumps(embeddings.embed(_ref_text(values)))
        self.conn.execute(
            f"INSERT OR REPLACE INTO referencias(id,{','.join(REF_FIELDS)},validado,emb,updated_at,changed_at) "
            f"VALUES(?,{','.join('?' * len(REF_FIELDS))},1,?,?,?)",
            (rid, *[values[f] for f in REF_FIELDS], emb, *_now2()))
        self._index(rid)
        self._unreject(ref)
        self.conn.commit()
        return rid

    def _index(self, rid: str) -> None:
        """Atualiza FTS e embedding de uma referência."""
        row = self.conn.execute("SELECT * FROM referencias WHERE id=?", (rid,)).fetchone()
        self.conn.execute("DELETE FROM referencias_fts WHERE id=?", (rid,))
        if row and row["validado"]:
            r = dict(row)
            texto = _ref_text(r) + " " + norm_ref(r["referencia"])
            self.conn.execute("INSERT INTO referencias_fts(id, texto) VALUES(?,?)", (rid, texto))
            if not r.get("emb"):
                self.conn.execute("UPDATE referencias SET emb=? WHERE id=?",
                                  (embeddings.dumps(embeddings.embed(_ref_text(r))), rid))

    def reindex(self) -> None:
        self.conn.execute("DELETE FROM referencias_fts")
        for (rid,) in self.conn.execute("SELECT id FROM referencias WHERE validado=1").fetchall():
            self._index(rid)
        self.conn.commit()

    def references(self) -> list[dict]:
        rows = [dict(r) for r in self.conn.execute(
            "SELECT * FROM referencias WHERE validado=1 ORDER BY updated_at DESC")]
        for r in rows:
            r.pop("emb", None)
        return rows

    def get_reference(self, rid: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM referencias WHERE id=?", (rid,)).fetchone()
        return dict(row) if row else None

    def update_reference(self, rid: str, **fields) -> None:
        allowed = {k: v for k, v in fields.items() if k in REF_FIELDS}
        if not allowed:
            return
        sets = ",".join(f"{k}=?" for k in allowed)
        self.conn.execute(f"UPDATE referencias SET {sets}, emb=NULL, updated_at=?, changed_at=? WHERE id=?",
                          (*allowed.values(), *_now2(), rid))
        self._index(rid)
        self.conn.commit()

    def delete_reference(self, rid: str) -> None:
        # validado=0 funciona como "apagado" e propaga-se na sincronização
        self.conn.execute("UPDATE referencias SET validado=0, updated_at=?, changed_at=? WHERE id=?", (*_now2(), rid))
        self.conn.execute("DELETE FROM referencias_fts WHERE id=?", (rid,))
        self.conn.commit()

    def search_local(self, text: str, limit: int = 10) -> list[dict]:
        """Pesquisa local sem IA: FTS5 (texto) + embeddings de n-gramas (semelhança). score: 0 a 1; codigo: o texto traz o
        código desta referência. Uma semelhança alta não garante que é a mesma peça: ver dominio/caracteristicas.py."""
        text = (text or "").strip()
        if not text:
            return []
        qtokens = _tokens(text)
        ntext = norm_ref(text)
        qv = embeddings.embed(text)
        candidates: set[str] = set()
        # 1) FTS5: candidatos que partilham algum termo (por prefixo)
        if qtokens:
            q = " OR ".join(f'"{t}"*' for t in qtokens if len(t) >= 2 or t.isdigit())
            try:
                candidates |= {r["id"] for r in self.conn.execute(
                    "SELECT id FROM referencias_fts WHERE referencias_fts MATCH ? ORDER BY bm25(referencias_fts) "
                    "LIMIT 200", (q,))} if q else set()
            except sqlite3.OperationalError:
                pass
        scores: dict[str, float] = {}
        com_codigo: set[str] = set()
        for row in self.conn.execute("SELECT * FROM referencias WHERE validado=1"):
            r = dict(row)
            nr = norm_ref(r["referencia"])
            # 2) o utilizador escreveu o próprio código, inteiro ("2000" numa referência não é o de "calha 2000 mm")
            if nr and (nr == ntext or (len(nr) >= 4 and looks_like_code(r["referencia"]) and code_in_text(nr, text))):
                scores[r["id"]] = 1.0
                com_codigo.add(r["id"])
                continue
            # 3) embeddings (semelhança) + cobertura dos termos pedidos
            sim = embeddings.cosine(qv, embeddings.loads(r["emb"]))
            if r["id"] not in candidates and sim < 0.3:
                continue
            rtokens = set(_tokens(_ref_text(r)))
            cov = sum(1 for t in qtokens if t in rtokens) / len(qtokens) if qtokens else 0.0
            if any(t[0].isdigit() and t not in rtokens for t in qtokens):
                cov *= 0.5  # medidas/calibres diferentes -> não é o mesmo material
            s = 0.7 * cov + 0.3 * sim
            if s > 0.2:
                scores[r["id"]] = s
        out = []
        for rid, s in sorted(scores.items(), key=lambda x: -x[1])[:limit]:
            r = self.get_reference(rid)
            r.pop("emb", None)
            out.append(dict(r, score=round(min(s, 1.0), 3), codigo=rid in com_codigo))
        return out

    # ---------------------------------------------------------------- rejeitadas
    def reject(self, item: dict) -> None:
        ref = (item.get("referencia") or "").strip()
        if not ref or ref.lower() == NAO_ENCONTRADO or norm_ref(ref) in self.rejected_set():
            return
        self.conn.execute(
            "INSERT INTO rejeitadas(id,referencia,marca,fornecedor,pedido_original,motor,data,motivo,ativa,updated_at,"
            "changed_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
            (str(uuid.uuid4()), ref, item.get("marca"), item.get("fornecedor"), item.get("pedido_original")
             or item.get("pedido"), item.get("motor"), today(), item.get("motivo") or None, *_now2()))
        self.conn.commit()

    def _unreject(self, ref: str) -> None:
        for row in self.conn.execute("SELECT id, referencia FROM rejeitadas WHERE ativa=1").fetchall():
            if norm_ref(row["referencia"]) == norm_ref(ref):
                self.conn.execute("UPDATE rejeitadas SET ativa=0, updated_at=?, changed_at=? WHERE id=?",
                                  (*_now2(), row["id"]))

    def unreject(self, ref: str) -> None:
        self._unreject(ref)
        self.conn.commit()

    def rejected(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM rejeitadas WHERE ativa=1 ORDER BY updated_at DESC")]

    def rejected_set(self) -> set[str]:
        return {norm_ref(r["referencia"]) for r in self.conn.execute(
            "SELECT referencia FROM rejeitadas WHERE ativa=1")}

    # ---------------------------------------------------------------- pedidos (rascunhos)
    def save_request(self, fornecedor: str, corpo: str) -> str:
        rid = str(uuid.uuid4())
        self.conn.execute("INSERT INTO pedidos(id,fornecedor,corpo,data,estado,updated_at,changed_at) "
                          "VALUES(?,?,?,?,?,?,?)", (rid, fornecedor, corpo, today(), "rascunho", *_now2()))
        self.conn.commit()
        return rid

    def requests(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM pedidos WHERE estado!='apagado' ORDER BY updated_at DESC")]

    def delete_request(self, rid: str) -> None:
        self.conn.execute("UPDATE pedidos SET estado='apagado', updated_at=?, changed_at=? WHERE id=?", (*_now2(), rid))
        self.conn.commit()

    # ---------------------------------------------------------------- comparações
    def save_comparison(self, grupo: str, pedido: str, motor: str, modelo: str, tempo_s: float,
                        custo_usd: float | None, resultados: list[dict], erro: str | None) -> str:
        cid = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO comparacoes(id,grupo,ts,pedido,motor,modelo,tempo_s,custo_usd,n_resultados,resultados,"
            "erro,validados,rejeitados,updated_at,changed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,0,0,?,?)",
            (cid, grupo, time.time(), pedido, motor, modelo, tempo_s, custo_usd,
             sum(1 for r in resultados if r.get("referencia") != NAO_ENCONTRADO),
             json.dumps(resultados, ensure_ascii=False), erro, *_now2()))
        self.conn.commit()
        return cid

    def mark_comparison(self, cid: str, validado: bool) -> None:
        col = "validados" if validado else "rejeitados"
        self.conn.execute(f"UPDATE comparacoes SET {col}={col}+1, updated_at=?, changed_at=? WHERE id=?",
                          (*_now2(), cid))
        self.conn.commit()

    def comparisons(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT id,grupo,ts,pedido,motor,modelo,tempo_s,custo_usd,n_resultados,erro,validados,rejeitados "
            "FROM comparacoes ORDER BY ts DESC")]

    def engine_stats(self) -> list[dict]:
        """Estatística por motor: comparações + validações/rejeições de todas as pesquisas."""
        stats: dict[str, dict] = {}
        for r in self.conn.execute(
                "SELECT motor, COUNT(*) n, AVG(tempo_s) t, SUM(IFNULL(custo_usd,0)) c, "
                "SUM(validados) v, SUM(rejeitados) rj, SUM(CASE WHEN erro IS NOT NULL THEN 1 ELSE 0 END) e "
                "FROM comparacoes GROUP BY motor"):
            stats[r["motor"]] = {"motor": r["motor"], "comparacoes": r["n"], "tempo_medio_s": r["t"],
                                 "custo_total_usd": r["c"], "erros": r["e"],
                                 "validados_comp": r["v"] or 0, "rejeitados_comp": r["rj"] or 0}
        for motor, n in self.conn.execute("SELECT motor, COUNT(*) FROM referencias WHERE validado=1 "
                                          "AND motor IS NOT NULL GROUP BY motor"):
            stats.setdefault(motor, {"motor": motor})["validados_total"] = n
        for motor, n in self.conn.execute("SELECT motor, COUNT(*) FROM rejeitadas WHERE motor IS NOT NULL "
                                          "GROUP BY motor"):
            stats.setdefault(motor, {"motor": motor})["rejeitados_total"] = n
        for s in stats.values():
            v, rj = s.get("validados_total", 0), s.get("rejeitados_total", 0)
            s["taxa_acerto"] = round(v / (v + rj), 3) if v + rj else None
        return sorted(stats.values(), key=lambda s: s["motor"])

    # ---------------------------------------------------------------- chat
    def add_chat(self, papel: str, texto: str) -> None:
        self.conn.execute("INSERT INTO chat(papel,texto,ts) VALUES(?,?,?)", (papel, texto, time.time()))
        self.conn.commit()

    def chat_history(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT papel, texto, ts FROM chat ORDER BY id")]

    # ---------------------------------------------------------------- sincronização
    def changes_since(self, since: float) -> dict[str, list[dict]]:
        out = {}
        for t in SYNC_TABLES:
            rows = [dict(r) for r in self.conn.execute(f"SELECT * FROM {t} WHERE changed_at > ?", (since,))]
            for r in rows:
                r.pop("changed_at", None)
                r.pop("emb", None)
            out[t] = rows
        return out

    def merge_rows(self, table: str, rows: list[dict]) -> int:
        """Last-writer-wins por updated_at. Devolve nº de linhas aplicadas."""
        if table not in SYNC_TABLES:
            return 0
        cols = [r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")]
        applied = 0
        for row in rows:
            row = {k: v for k, v in row.items() if k in cols and k not in ("changed_at", "emb")}
            if "id" not in row or not isinstance(row.get("updated_at"), (int, float)):
                continue
            cur = self.conn.execute(f"SELECT updated_at FROM {table} WHERE id=?", (row["id"],)).fetchone()
            if cur is not None and cur["updated_at"] >= row["updated_at"]:
                continue
            row["changed_at"] = time.time()
            keys = list(row.keys())
            self.conn.execute(f"INSERT OR REPLACE INTO {table}({','.join(keys)}) VALUES({','.join('?' * len(keys))})",
                              [row[k] for k in keys])
            if table == "referencias":
                self._index(row["id"])
            applied += 1
        self.conn.commit()
        return applied


PASTA_DADOS = "ArticLab"  # dentro da pasta de cada projeto: a base de dados do programa
REVER_PASTA_EM_FALTA_S = 60  # uma pasta inacessível (disco de rede desligado) só se volta a procurar passado este tempo


def _mesma_pasta(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _mesmo_ficheiro(a: Path, b: Path) -> bool:
    """O mesmo ficheiro, mesmo escrito de outra maneira (ex: Z:\\Obra e \\\\servidor\\partilha\\Obra)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return _mesma_pasta(a, b)


def _ler_info(ficheiro: Path) -> dict | None:
    """Dados do projeto (id, nome) de uma base fechada, só a ler. None se não for de um projeto."""
    try:
        with closing(sqlite3.connect(f"{Path(ficheiro).resolve().as_uri()}?mode=ro", uri=True)) as c:
            c.row_factory = sqlite3.Row
            linha = c.execute("SELECT * FROM projetos LIMIT 1").fetchone()
            return dict(linha) if linha else None
    except sqlite3.Error:
        return None


@um_de_cada_vez
class ProjectStore:
    """Gere os projetos: cada um tem a sua pasta e base de dados.

    Um projeto fica na pasta que o utilizador escolher, com a base em <pasta>/ArticLab/projeto.db; os antigos e os que
    chegam de outro PC ficam em <base>/<id>/projeto.db. A pasta dos projetos (Documentos\\ArticLab\\Projetos, dada pelo
    main.py) é onde a escolha de pasta abre. pastas.json guarda a pasta de cada projeto, a pasta onde ficou o último
    criado ou aberto (serve de pasta dos projetos se a outra faltar) e o último aberto.
    Só ficam abertas as bases em uso: as outras abrem-se para ler e fecham-se logo, para não prender as pastas dos
    projetos (o Windows não deixa mudar o nome a uma pasta com um ficheiro aberto).
    Os projetos apagados ficam anotados em apagados.json, para a rede local não os trazer de volta dos outros PCs.
    Uma base estragada não impede de usar as outras: verificar() repõe-na com a cópia mais recente (copias.py).
    """

    def __init__(self, base: Path = PROJECTS_DIR, copias: Path | None = None, pasta_projetos: Path | None = None):
        self._vez = threading.RLock()
        self.base = Path(base)
        self.pasta_projetos = Path(pasta_projetos) if pasta_projetos else None
        self.base.mkdir(parents=True, exist_ok=True)
        self._dbs: dict[str, ProjectDB] = {}
        self.copias = Copias(copias or self.base.parent / "copias")
        self._com_erro: set[str] = set()  # para o registo não repetir o mesmo erro a cada leitura
        self._em_falta: dict[str, float] = {}  # id -> quando a pasta não estava acessível
        self._registo = self._ler_registo()

    @staticmethod
    def valid_id(pid: str) -> bool:
        return bool(re.fullmatch(r"[0-9a-fA-F-]{8,64}", pid or ""))

    def list(self) -> list[Projeto]:
        """Os que abrem, por ordem alfabética. Um estragado não esconde os outros."""
        out = []
        for pid in self._ids():
            try:
                with self._usar(pid) as db:
                    info = db.project_info()
            except sqlite3.Error as e:
                self._registar_erro(pid, e)
                continue
            out.append(self._projeto(pid, info["nome"] if info else pid))
        return sorted(out, key=lambda p: sem_acentos(p.nome))

    def _ids(self) -> Iterator[str]:
        externos = self._registo["pastas"]
        for d in self.base.iterdir():
            if d.is_dir() and self.valid_id(d.name) and d.name not in externos and (d / "projeto.db").exists():
                yield d.name
        for pid in list(externos):
            if self._acessivel(pid):
                yield pid

    # ---------------------------------------------------------------- onde está cada projeto
    def _ler_registo(self) -> dict:
        try:
            dados = json.loads(ler(self.base / "pastas.json"))
        except FileNotFoundError:
            dados = {}
        except (OSError, ValueError) as e:
            log.warning("não consegui ler as pastas dos projetos: %s", type(e).__name__)
            dados = {}
        dados = dados if isinstance(dados, dict) else {}
        pastas = dados.get("pastas") if isinstance(dados.get("pastas"), dict) else {}
        dados["pastas"] = {pid: p for pid, p in pastas.items() if self.valid_id(pid) and isinstance(p, str) and p}
        return dados

    def _gravar_registo(self, obrigatorio: bool = True) -> None:
        try:
            gravar(self.base / "pastas.json", json.dumps(self._registo, indent=1, ensure_ascii=False))
        except OSError as e:
            log.error("não consegui gravar as pastas dos projetos: %s", type(e).__name__)
            if obrigatorio:
                raise

    def _pasta(self, pid: str) -> Path | None:
        p = self._registo["pastas"].get(pid)
        return Path(p) if p else None

    def _dados(self, pid: str) -> Path:
        """A pasta da base de dados do projeto."""
        pasta = self._pasta(pid)
        return pasta / PASTA_DADOS if pasta else self.base / pid

    def _ficheiro(self, pid: str) -> Path:
        return self._dados(pid) / "projeto.db"

    def _projeto(self, pid: str, nome: str) -> Projeto:
        return Projeto(pid, nome, self._dados(pid), self._pasta(pid))

    def _acessivel(self, pid: str) -> bool:
        """A base do projeto está na pasta dele? Se não estiver (disco desligado, pasta mudada de sítio), não se volta a
        procurar durante REVER_PASTA_EM_FALTA_S: um disco de rede desligado atrasava cada pesquisa."""
        if pid in self._dbs:
            return True
        falhou = self._em_falta.get(pid)
        if falhou is not None and time.monotonic() - falhou < REVER_PASTA_EM_FALTA_S:
            return False
        if self._ficheiro(pid).exists():
            self._em_falta.pop(pid, None)
            return True
        self._em_falta[pid] = time.monotonic()
        return False

    def _registar_pasta(self, pid: str, pasta: Path) -> None:
        """Passa a procurar o projeto nesta pasta; a pasta de cima fica anotada, para o caso de faltar a pasta dos
        projetos."""
        antes = dict(self._registo)
        self._registo["pastas"] = {**self._registo["pastas"], pid: str(pasta)}
        self._registo["raiz"] = str(pasta.parent)
        try:
            self._gravar_registo()
        except OSError:
            self._registo = antes
            raise
        self._em_falta.pop(pid, None)

    @contextmanager
    def _usar(self, pid: str) -> Iterator[ProjectDB]:
        """A base do projeto: a que está aberta ou, se nenhuma estiver, uma aberta só para isto e fechada no fim."""
        db = self._dbs.get(pid)
        if db is not None:
            yield db
            return
        db = ProjectDB(self._ficheiro(pid))
        try:
            yield db
        finally:
            db.close()

    def pasta_dos_projetos(self) -> Path | None:
        """Onde os projetos ficam e a escolha de pasta abre: a pasta dos projetos, criada se faltar. Sem ela (ou se não
        se puder criar), a pasta onde ficou o último projeto criado ou aberto."""
        if self.pasta_projetos is not None:
            try:
                self.pasta_projetos.mkdir(parents=True, exist_ok=True)
                return self.pasta_projetos
            except OSError as e:
                log.warning("não consegui criar a pasta dos projetos: %s", type(e).__name__)
        raiz = self._registo.get("raiz")
        return Path(raiz) if isinstance(raiz, str) and raiz and Path(raiz).is_dir() else None

    def lembrar_aberto(self, pid: str) -> None:
        if self._registo.get("ultimo") != pid:
            self._registo["ultimo"] = pid
            self._gravar_registo(obrigatorio=False)

    def ultimo_aberto(self) -> str | None:
        pid = self._registo.get("ultimo")
        return pid if isinstance(pid, str) else None

    def abrir_pasta(self, pasta: Path) -> Projeto | None:
        """O projeto guardado nesta pasta (aceita também a própria subpasta ArticLab). None se a pasta não tiver nenhum.
        Uma cópia da pasta de um projeto que continua no sítio antigo passa a ser um projeto à parte."""
        pasta = Path(pasta)
        if pasta.name.lower() == PASTA_DADOS.lower() and (pasta / "projeto.db").exists():
            pasta = pasta.parent
        ficheiro = pasta / PASTA_DADOS / "projeto.db"
        if not ficheiro.exists():
            return None
        info = _ler_info(ficheiro)
        if info is None or not self.valid_id(info.get("id") or ""):
            raise ValueError("a base de dados desta pasta está estragada ou não é de um projeto do ArticLab.")
        pid, nome = info["id"], info["nome"]
        if self.exists(pid) and not _mesmo_ficheiro(self._ficheiro(pid), ficheiro):
            # o original continua no sítio dele: esta é uma cópia, que fica com o nome da pasta
            pid, nome = str(uuid.uuid4()), pasta.name
            with closing(sqlite3.connect(ficheiro)) as c:
                c.execute("UPDATE projetos SET id=?, nome=?, updated_at=?, changed_at=?", (pid, nome, *_now2()))
                c.commit()
        if not (self._pasta(pid) and _mesma_pasta(self._pasta(pid), pasta)):
            self._registar_pasta(pid, pasta)  # nova, ou mudada de sítio (ou de nome) no explorador
        self._em_falta.pop(pid, None)
        self._desanotar_apagado(pid)
        return self._projeto(pid, nome)

    def mover(self, pid: str, pasta: Path) -> Projeto:
        """Passa o projeto para <pasta>/ArticLab. Copia, verifica a cópia e só depois apaga a base do sítio antigo.
        Quem estava a usar a base fecha-a antes (soltar)."""
        pasta = Path(pasta)
        destino = pasta / PASTA_DADOS / "projeto.db"
        if destino.exists():
            raise FileExistsError(f"a pasta {pasta} já tem um projeto do ArticLab.")
        if not self.exists(pid):
            raise LookupError("O projeto já não existe neste PC.")
        self.soltar(pid)
        antes = self._dados(pid)
        destino.parent.mkdir(parents=True, exist_ok=True)
        novo = destino.with_name("projeto.tmp")
        try:
            with self._usar(pid) as db:
                info = db.project_info()
                db.copy_to(novo)
            if em_bom_estado(novo) is None:
                raise OSError("a cópia não ficou em bom estado")
            trocar(novo, destino)
            self._registar_pasta(pid, pasta)
        except (OSError, sqlite3.Error) as e:
            novo.unlink(missing_ok=True)
            if self._dados(pid) != destino.parent:
                destino.unlink(missing_ok=True)
            if isinstance(e, sqlite3.Error):
                raise OSError(f"a base de dados não se deixou copiar ({e})") from e
            raise
        self._apagar_base(antes)
        return self._projeto(pid, info["nome"] if info else pid)

    def soltar(self, pid: str) -> None:
        """Fecha a base do projeto (ninguém a está a usar): a pasta dele fica livre para mudar de nome ou de sítio."""
        db = self._dbs.pop(pid, None)
        if db:
            db.close()

    def _apagar_base(self, dados: Path) -> None:
        """Apaga a base de dados de um projeto e nada mais: os outros ficheiros da pasta são do utilizador."""
        if _mesma_pasta(dados.parent, self.base):
            shutil.rmtree(dados, ignore_errors=True)
            return
        for sufixo in ("", "-journal", "-wal", "-shm"):
            try:
                (dados / f"projeto.db{sufixo}").unlink(missing_ok=True)
            except OSError as e:
                log.error("não consegui apagar a base antiga do projeto: %s", type(e).__name__)
        try:
            dados.rmdir()  # só se ficou vazia
        except OSError:
            pass

    def _registar_erro(self, pid: str, e: Exception) -> None:
        if pid not in self._com_erro:
            self._com_erro.add(pid)
            log.error("projeto %s: %s", pid, e)

    # ---------------------------------------------------------------- cópias de segurança
    def verificar(self) -> tuple[list[str], list[str]]:
        """No arranque, antes de usar os projetos: repõe as bases estragadas com a cópia mais recente.
        Devolve (avisos para mostrar, ids dos projetos repostos)."""
        avisos, repostos = [], []
        for pid in sorted(self._ids()):
            ficheiro = self._ficheiro(pid)
            estado = self._estado(pid)
            if estado == "bom":
                continue
            if estado == "ocupado":
                avisos.append("Não consegui abrir um projeto. Se outro programa o estiver a usar, feche-o e volte a abrir o "
                              f"ArticLab. O projeto está em {ficheiro.parent}.")
                continue
            db = self._dbs.pop(pid, None)
            if db:
                db.close()
            try:
                reposto = self.copias.repor(pid, ficheiro)
            except OSError as e:
                self._registar_erro(pid, e)
                reposto = None
            if reposto:
                nome, dia = reposto
                self._com_erro.discard(pid)
                repostos.append(pid)
                log.warning("projeto %s reposto com a cópia de %s", pid, dia)
                avisos.append(f"O projeto {nome} estava estragado e foi reposto com a cópia de {dia}. Pode faltar o que "
                              "gravou depois dela.")
            elif estado == "estragado":  # "vazio" sem cópia é normal: ainda está a chegar de outro PC
                avisos.append(f"Um projeto está estragado e não há cópia dele. O ficheiro continua em {ficheiro.parent}.")
        return avisos, repostos

    def _estado(self, pid: str) -> str:
        """"bom", "vazio" (sem os dados do projeto, ex: ficheiro cortado a zero), "estragado" ou "ocupado"."""
        try:
            with self._usar(pid) as db:  # ao abrir, o SQLite desfaz sozinho uma gravação que tenha ficado a meio
                inteira, info = db.intact(), db.project_info()
        except sqlite3.Error as e:
            self._registar_erro(pid, e)
            codigo = getattr(e, "sqlite_errorcode", 0) & 0xFF
            return "estragado" if codigo in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB) else "ocupado"
        return "estragado" if not inteira else "bom" if info else "vazio"

    def copiar(self) -> None:
        """Copia os projetos que mudaram desde a última cópia. O que correr mal fica no registo e não incomoda ninguém."""
        for p in self.list():
            self._copiar(p.id)
        self.copias.limpar_apagados({pid: dia for pid, dia in self._apagados().items() if not self.exists(pid)})

    def _copiar(self, pid: str) -> None:
        try:
            if not self.copias.em_falta(pid, self._ficheiro(pid)):
                return
            with self._usar(pid) as db:
                if db.project_info():
                    self.copias.fazer(pid, db)
        except (OSError, LookupError, sqlite3.Error) as e:
            log.error("cópia do projeto %s: %s", pid, type(e).__name__)

    def create(self, nome: str, pid: str | None = None, pasta: Path | None = None) -> Projeto:
        """Projeto novo. Com pasta, a base fica em <pasta>/ArticLab; sem pasta, na pasta do programa."""
        pid = pid or str(uuid.uuid4())
        if not self.valid_id(pid):
            raise ValueError("id de projeto inválido")
        if pasta is not None:
            pasta = Path(pasta)
            if (pasta / PASTA_DADOS / "projeto.db").exists():
                raise FileExistsError(f"a pasta {pasta} já tem um projeto do ArticLab.")
            (pasta / PASTA_DADOS).mkdir(parents=True, exist_ok=True)
            self._registar_pasta(pid, pasta)
        else:
            (self.base / pid).mkdir(parents=True, exist_ok=True)
        self._abrir(pid).set_project(pid, nome)
        return self._projeto(pid, nome)

    def exists(self, pid: str) -> bool:
        return self.valid_id(pid) and self._ficheiro(pid).exists()

    def db(self, pid: str) -> ProjectDB:
        """Dados de um projeto que existe. Não o cria: uma pesquisa a meio não pode ressuscitar um projeto apagado."""
        if not self.valid_id(pid):
            raise ValueError("id de projeto inválido")
        if pid not in self._dbs and not self.exists(pid):
            raise LookupError("O projeto já não existe neste PC.")
        return self._abrir(pid)

    def receive(self, pid: str) -> ProjectDB | None:
        """Dados de um projeto que vem de outro PC: cria-o se for novo. None se foi apagado neste PC ou se a pasta dele
        não está acessível (disco desligado, ou mudada de sítio: volta quando o projeto for aberto no sítio novo)."""
        if not self.valid_id(pid) or self.deleted(pid):
            return None
        if self._pasta(pid) is not None and not self.exists(pid):
            return None
        return self._abrir(pid)

    def _abrir(self, pid: str) -> ProjectDB:
        if pid not in self._dbs:
            self._dbs[pid] = ProjectDB(self._ficheiro(pid))
        return self._dbs[pid]

    # ---------------------------------------------------------------- apagados
    def _apagados(self) -> dict[str, str]:
        """id -> data em que foi apagado."""
        try:
            dados = json.loads(ler(self.base / "apagados.json"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            log.warning("não consegui ler a lista de projetos apagados: %s", type(e).__name__)
            return {}
        return dados if isinstance(dados, dict) else {}

    def deleted(self, pid: str) -> bool:
        return pid in self._apagados()

    def _anotar_apagado(self, pid: str) -> None:
        try:
            gravar(self.base / "apagados.json", json.dumps({**self._apagados(), pid: today()}, indent=1))
        except OSError as e:
            log.error("não consegui anotar o projeto apagado: %s", type(e).__name__)

    def _desanotar_apagado(self, pid: str) -> None:
        """Foi aberto outra vez (ex: a pasta voltou de uma cópia): a rede local volta a tratar dele."""
        apagados = self._apagados()
        if apagados.pop(pid, None) is not None:
            try:
                gravar(self.base / "apagados.json", json.dumps(apagados, indent=1))
            except OSError as e:
                log.error("não consegui atualizar os projetos apagados: %s", type(e).__name__)

    def delete(self, pid: str) -> None:
        """Apaga neste PC, depois de fazer uma cópia. Os outros PCs ficam com o projeto. Numa pasta escolhida pelo
        utilizador só sai a base de dados: a pasta e os outros ficheiros dela ficam."""
        if self.exists(pid):
            self._copiar(pid)
        self._anotar_apagado(pid)
        self.soltar(pid)
        dados = self._dados(pid)
        if self._registo["pastas"].pop(pid, None) is not None:
            self._gravar_registo(obrigatorio=False)
        self._apagar_base(dados)

    def search_all(self, text: str, limit: int = 10) -> list[dict]:
        """Pesquisa em todas as bases de projetos (referências validadas)."""
        results = []
        for p in self.list():
            try:
                with self._usar(p.id) as db:
                    results += [dict(r, projeto=p.nome) for r in db.search_local(text, limit)]
            except sqlite3.Error as e:
                self._registar_erro(p.id, e)
        results.sort(key=lambda r: -r["score"])
        return results[:limit]

    def rejected_elsewhere(self, pid: str) -> dict[str, list[str]]:
        """Referências (norm_ref) rejeitadas nos outros projetos -> nomes desses projetos."""
        out: dict[str, list[str]] = {}
        for p in self.list():
            if p.id != pid:
                try:
                    with self._usar(p.id) as db:
                        refs = db.rejected_set()
                except sqlite3.Error as e:
                    self._registar_erro(p.id, e)
                    continue
                for ref in refs:
                    out.setdefault(ref, []).append(p.nome)
        return out

    def close_all(self) -> None:
        for db in self._dbs.values():
            db.close()
        self._dbs.clear()
