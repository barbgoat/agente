"""Índice local do catálogo de cada site (um ficheiro SQLite por domínio em data/catalogos/).

Serve para encontrar o artigo certo a partir de palavras, mesmo quando a pesquisa do site é fraca
(ex: a Sonepar faz "OU" entre palavras e ordena pelo código interno). Funciona sem IA:
  1. FTS5 encontra candidatos com qualquer termo (com sinónimos e abreviaturas das lojas);
  2. reordena por cobertura dos termos do pedido, dando mais peso a medidas (16a, 30ma, 2p, 8mm...)
     e penalizando medidas diferentes (pedir 40a e o produto ser 25a).

O índice tem duas camadas:
  - a lista completa (ex: mapa do site), às vezes com nomes abreviados e produtos que já não existem;
  - o que as listagens de categoria mostram (nome completo, marca, referência do fabricante), guardado
    aos poucos, só nas categorias das pesquisas feitas. Uma categoria lida até ao fim marca como
    inexistentes os produtos que não apareceram nela.
O índice é independente dos projetos e de cada fonte: recebe EntradaCatalogo de qualquer módulo.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Iterable

from ..config import DATA_DIR
from ..embeddings import normalize_text

CATALOGOS_DIR = DATA_DIR / "catalogos"
MAX_IDADE_DIAS = 7
VERSAO_TERMOS = "4"  # muda quando a forma de partir os nomes em termos muda: obriga a refazer o índice

# marcas do ramo (além das que as listagens mostram): se o pedido nomeia uma, as outras marcas descem
MARCAS_COMUNS = frozenset((
    "abb", "schneider", "hager", "legrand", "siemens", "efapel", "nexans", "prysmian", "omron", "phoenix",
    "finder", "weidmuller", "sick", "festo", "smc", "parker", "camozzi", "norgren", "eaton", "ifm", "pepperl",
    "chint", "gewiss", "simon", "jung", "niessen", "wago", "ledvance", "philips", "osram", "lovato", "socomec",
    "fluke", "rittal", "obo", "unex", "aiscan", "solera", "bticino", "delta", "danfoss", "mitsubishi",
    "mean", "top",  # Mean Well, Top Cable
))
PENAL_OUTRA_MARCA = 0.35        # marca conhecida e diferente da pedida
PESO_MARCA_DESCONHECIDA = 0.9   # ainda não se sabe a marca: não se castiga, mas fica abaixo das certas

# estado de cada produto no índice
DESCONHECIDO, EXISTE, INEXISTENTE = 0, 1, -1

# abreviaturas usadas pelas lojas (o pedido "disjuntor" também encontra "disj")
SINONIMOS: dict[str, tuple[str, ...]] = {
    "disjuntor": ("disj", "disjunt", "mcb"),
    "diferencial": ("dif", "difer", "rccb"),
    "interruptor": ("int", "interr"),
    "contactor": ("contator", "cont", "contact"),
    "contator": ("contactor", "cont"),
    "rele": ("relé", "reles", "relay"),
    "tomada": ("tom",),
    "cabo": ("cab", "fio"),
    "fio": ("cabo", "condutor"),  # as lojas chamam "cabo" e "fio" ao mesmo condutor (ex: H07V-K)
    "caixa": ("cx",),
    "tubo": ("tub",),
    "valvula": ("valv", "electrovalvula", "eletrovalvula"),
    "fusivel": ("fus", "fusiveis"),
    "transformador": ("transf", "trafo"),
    "terminal": ("term",),
    "branco": ("br", "bco"),
    "preto": ("pr", "pto"),
    "cinzento": ("cinz", "cz"),
    # corrente contínua / alternada: as lojas portuguesas escrevem "24Vcc" e "230Vca"
    "dc": ("cc",), "cc": ("dc",), "ac": ("ca",), "ca": ("ac",),
}
_UNIT = r"(?:mm2|mm|cm|kva|kv|kw|ka|ma|va|v|w|a|p|m|pol|bar|hz|na|nf|no|nc)"
_JUNTA = re.compile(rf"(\d+(?:[.,]\d+)?)\s+({_UNIT})\b")
# secção de cabos: "3G2,5", "3 x 2.5 mm2" -> "3g25" (os endereços das lojas tiram a vírgula: "3g25")
_CONDUTOR = re.compile(r"\b(\d{1,2})\s*([xg])\s*(\d{1,3})(?:[.,](\d{1,2}))?(?:\s*mm2)?\b")
_KV = re.compile(r"\b0[.,]?6\s*/\s*1\s*kv\b")             # "0,6/1kV" -> "061kv" (como no endereço)
_TOKEN = re.compile(rf"\d{{1,2}}[xg]\d+\b|\d+(?:[.,]\d+)?{_UNIT}?\b|[a-z]+\d[a-z0-9]*|[a-z]{{2,}}")
_CURVA = re.compile(r"\bcurva\s+([a-dkz])\b")          # "curva c" -> "curvac" (a letra conta)
_TIPO = re.compile(r"\btipo\s+(ac|a|f|b|s|g)\b")         # diferencial "tipo a" -> "tipoa" (a letra conta)
_CLASSE = re.compile(r"(curva|tipo)(ac|[a-dfgksz])$")
_TENSAO = re.compile(r"(\d)\s*v\s*(dc|cc|ac|ca)\b")   # "24 vdc", "24vcc" -> "24v dc", "24v cc"
_DECIMAL = re.compile(rf"(\d+)\.(\d+)({_UNIT})?")
# designações de cabo: "H07V-K", "h05vv f", "RV-K", "RZ1-K" -> um termo só ("h07vk"): a letra final conta
_CABO_HAR = re.compile(r"\b([a-z]\d{2}[a-z]{1,4})[\s-]([a-z])\b")
_CABO_NAC = re.compile(r"\b(rv|xv|vv|rz1|lsvav|xg|rvfv)[\s-]([kfur])\b")


def tokens(texto: str) -> list[str]:
    """Termos de pesquisa: palavras (sem acentos) e medidas com unidade juntas ("16 A" -> "16a")."""
    t = normalize_text(texto.replace("-", " ")).replace("+", " ")
    t = _CABO_NAC.sub(r"\1\2", _CABO_HAR.sub(r"\1\2", t))
    t = _KV.sub("061kv", t)
    t = _CONDUTOR.sub(lambda m: f"{m[1]}{m[2]}{m[3]}{m[4] or ''}", t)
    t = _CURVA.sub(r"curva\1", t)
    t = _TIPO.sub(r"tipo\1", t)
    t = _TENSAO.sub(r"\1v \2", t)
    t = _JUNTA.sub(r"\1\2", t)
    out = []
    for w in _TOKEN.findall(t):
        w = w.replace(",", ".")
        if w not in out:
            out.append(w)
    return out


def _unidade(tok: str) -> str | None:
    m = re.fullmatch(rf"\d+(?:\.\d+)?({_UNIT})", tok)
    return m.group(1) if m else None


PESO_SEM_VIRGULA = 0.6  # "2,5" encontrado como "25" num nome tirado do endereço: pode ser 2,5 ou 25


def _variantes(tok: str) -> tuple[str, ...]:
    """Formas que contam como o mesmo termo, em qualquer nome."""
    base = (tok,) + SINONIMOS.get(tok, ())
    m = re.fullmatch(r"(\d+(?:\.\d+)?)mm2", tok)
    if m:  # secções: as lojas escrevem muitas vezes "H07V-K 2,5" ou "FV 25", sem "mm2"
        base += (m[1],)
    return tuple(dict.fromkeys(base))


def _variantes_sem_virgula(tok: str) -> tuple[str, ...]:
    """"2.5mm2" -> "25mm2", "25": só valem em nomes tirados do endereço, onde a vírgula se perdeu."""
    m = _DECIMAL.fullmatch(tok)
    return (m[1] + m[2] + (m[3] or ""), m[1] + m[2]) if m else ()


def _tem(prod_toks: set[str], variantes) -> bool:
    return any(v in prod_toks or (len(v) >= 4 and not v[0].isdigit() and not _CLASSE.fullmatch(v)
                                  and any(p.startswith(v) for p in prod_toks))
               for v in variantes)  # "tipoa" não é o início de "tipoac": as classes comparam-se inteiras


def pontuar(pedido_toks: list[str], prod_toks: set[str], so_endereco: bool = True) -> float:
    """0..1: cobertura dos termos do pedido (medidas valem o dobro); medidas diferentes penalizam.
    so_endereco: o nome do produto veio só do endereço (sem vírgulas): "2,5" pode lá estar como "25".
    Com o nome completo da loja, 2,5 e 25 são medidas diferentes."""
    if not pedido_toks:
        return 0.0
    total = ganho = 0.0
    penal = 1.0
    unidades_prod = {_unidade(t) for t in prod_toks} - {None}
    for t in pedido_toks:
        peso = 2.0 if _unidade(t) else 1.0
        total += peso
        if _tem(prod_toks, _variantes(t)):
            ganho += peso
        elif so_endereco and _tem(prod_toks, _variantes_sem_virgula(t)):
            ganho += peso * PESO_SEM_VIRGULA
        elif _unidade(t) and _unidade(t) in unidades_prod:
            penal *= 0.5  # pediu 40a e o produto diz 25a: provavelmente não é este
        elif _CLASSE.fullmatch(t) and any(_CLASSE.fullmatch(p) and p.startswith(_CLASSE.fullmatch(t)[1])
                                          for p in prod_toks):
            penal *= 0.5  # pediu curva C e o produto é curva D; tipo A e o produto é tipo AC
    return ganho / total * penal


def ref_norm(ref: str | None) -> str:
    return re.sub(r"[^0-9a-z]", "", (ref or "").lower())


def chave_marca(marca: str | None) -> str:
    """"Schneider Electric" -> "schneider", "Phoenix Contact" -> "phoenix" (o 1.º termo identifica a marca)."""
    t = tokens(marca or "")
    return t[0] if t else ""


def termos_de(nome: str, nome_curto: str = "", marca: str = "", categoria: str = "", referencia: str = "") -> str:
    toks = tokens(f"{nome} {nome_curto} {marca or ''} {categoria or ''} {referencia or ''}")
    rn = ref_norm(referencia)
    if rn and rn not in toks:
        toks.append(rn)
    return " ".join(toks)


_COLUNAS = {"nome_curto": "TEXT", "referencia": "TEXT", "ref_norm": "TEXT", "cat": "TEXT",
            "estado": "INTEGER DEFAULT 0", "visto": "REAL"}


class Catalogo:
    def __init__(self, dominio: str, pasta: Path | None = None):
        self.dominio = dominio
        pasta = pasta or CATALOGOS_DIR
        pasta.mkdir(parents=True, exist_ok=True)
        self.path = pasta / (re.sub(r"[^a-z0-9.\-]", "_", dominio.lower()) + ".db")
        self._marcas: set[str] | None = None  # marcas conhecidas (cache)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS produtos(url TEXT PRIMARY KEY, nome TEXT, codigo_loja TEXT,
                    categoria TEXT, marca TEXT, termos TEXT);
                CREATE VIRTUAL TABLE IF NOT EXISTS produtos_fts USING fts5(termos, content='produtos',
                    content_rowid='rowid', tokenize="unicode61 remove_diacritics 2 tokenchars '.'");
                CREATE TABLE IF NOT EXISTS meta(chave TEXT PRIMARY KEY, valor TEXT);
                CREATE TABLE IF NOT EXISTS categorias(cat TEXT PRIMARY KEY, proxima INTEGER, inicio REAL,
                    completa_em REAL);
            """)
            existentes = {r[1] for r in self.conn.execute("PRAGMA table_info(produtos)")}
            em_falta = [c for c in _COLUNAS if c not in existentes]
            for c in em_falta:  # índice de uma versão anterior: acrescenta as colunas novas
                self.conn.execute(f"ALTER TABLE produtos ADD COLUMN {c} {_COLUNAS[c]}")
            versao = self.conn.execute("SELECT valor FROM meta WHERE chave='versao_termos'").fetchone()
            if "cat" in em_falta or (versao and versao[0] != VERSAO_TERMOS) or (not versao and not em_falta
                                                                               and self.total()):
                # índice de outra versão: refaz na próxima pesquisa (o que as listagens mostraram mantém-se)
                self.conn.execute("DELETE FROM meta WHERE chave='atualizado'")
            self.conn.executescript("""
                CREATE INDEX IF NOT EXISTS i_prod_ref ON produtos(ref_norm);
                CREATE INDEX IF NOT EXISTS i_prod_cat ON produtos(cat);
                CREATE INDEX IF NOT EXISTS i_prod_cod ON produtos(codigo_loja);
            """)
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---------------------------------------------------------------- estado
    def total(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0]

    def atualizado_em(self) -> float | None:
        r = self.conn.execute("SELECT valor FROM meta WHERE chave='atualizado'").fetchone()
        return float(r[0]) if r else None

    def precisa_atualizar(self, max_dias: float = MAX_IDADE_DIAS) -> bool:
        t = self.atualizado_em()
        return not self.total() or t is None or time.time() - t > max_dias * 86400

    # ---------------------------------------------------------------- construção (lista completa)
    def substituir(self, entradas: Iterable, progress=None) -> int:
        """Substitui a lista completa pelas entradas dadas (EntradaCatalogo). Só troca no fim, se correr bem.
        O que as listagens já mostraram (nome completo, marca, referência, inexistente) mantém-se."""
        with self._lock:
            antigos = {r["url"]: r for r in self.conn.execute(
                "SELECT url, nome, codigo_loja, categoria, marca, referencia, cat, estado, visto, nome_curto "
                "FROM produtos WHERE estado != 0")}
        linhas, vistos = [], set()
        for e in entradas:
            a = antigos.get(e.url)
            if a is not None:
                nome, marca, ref = a["nome"], a["marca"] or e.marca, a["referencia"] or e.referencia
                categoria, estado, visto = a["categoria"] or e.categoria, a["estado"], a["visto"]
            else:
                nome, marca, ref, categoria, estado, visto = (e.nome, e.marca, e.referencia, e.categoria,
                                                              e.estado, None)
            # com o nome completo (listagem), o abreviado não entra: "16-a" no endereço pode ser "1,6 A"
            curto = "" if estado == EXISTE and nome != e.nome else e.nome
            linhas.append((e.url, nome, e.codigo_loja, categoria, marca,
                           termos_de(nome, curto if curto != nome else "", marca, categoria, ref),
                           e.nome, ref, ref_norm(ref), e.cat, estado, visto))
            vistos.add(e.url)
            if progress and len(linhas) % 20000 == 0:
                progress(f"Catálogo {self.dominio}: {len(linhas)} produtos lidos…")
        if not linhas:
            raise RuntimeError(f"O catálogo de {self.dominio} veio vazio; mantive o anterior.")
        self._marcas = None
        for url, a in antigos.items():  # vistos nas listagens mas que a lista completa não traz
            if url not in vistos and a["estado"] == EXISTE:
                linhas.append((url, a["nome"], a["codigo_loja"], a["categoria"], a["marca"],
                               termos_de(a["nome"], "", a["marca"], a["categoria"], a["referencia"]),
                               a["nome_curto"], a["referencia"], ref_norm(a["referencia"]), a["cat"],
                               EXISTE, a["visto"]))
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM produtos")
            self.conn.executemany(
                "INSERT OR REPLACE INTO produtos(url, nome, codigo_loja, categoria, marca, termos, nome_curto, "
                "referencia, ref_norm, cat, estado, visto) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", linhas)
            self.conn.execute("INSERT INTO produtos_fts(produtos_fts) VALUES('rebuild')")
            self.conn.execute("INSERT OR REPLACE INTO meta VALUES('atualizado', ?)", (str(time.time()),))
            self.conn.execute("INSERT OR REPLACE INTO meta VALUES('versao_termos', ?)", (VERSAO_TERMOS,))
        return len(linhas)

    def atualizar(self, fonte, progress=None) -> int:
        return self.substituir(fonte.catalogo(progress=progress), progress=progress)

    # ---------------------------------------------------------------- listagens de categoria
    def proxima_pagina(self, cat: str, max_dias: float = MAX_IDADE_DIAS) -> int | None:
        """Página da listagem a ler a seguir; None se a categoria já foi lida toda há pouco tempo."""
        r = self.conn.execute("SELECT proxima, completa_em FROM categorias WHERE cat=?", (cat,)).fetchone()
        if r is None:
            return 1
        if r["completa_em"] and time.time() - r["completa_em"] < max_dias * 86400:
            return None
        return r["proxima"] or 1

    def guardar_listagem(self, cat: str, pagina: int, entradas: list, tem_mais: bool) -> int:
        """Guarda uma página da listagem de uma categoria. Na última página, os produtos da categoria que não
        apareceram em nenhuma página desta passagem ficam marcados como inexistentes."""
        self._marcas = None  # pode haver marcas novas
        agora = time.time()
        n = 0
        with self._lock, self.conn:
            c = self.conn.execute("SELECT inicio FROM categorias WHERE cat=?", (cat,)).fetchone()
            inicio = agora if (pagina == 1 or c is None or c["inicio"] is None) else c["inicio"]
            for e in entradas:
                n += self._upsert(e, cat, agora)
            if tem_mais:
                self.conn.execute("INSERT OR REPLACE INTO categorias VALUES (?,?,?,NULL)", (cat, pagina + 1, inicio))
            else:
                vistos = self.conn.execute("SELECT COUNT(*) FROM produtos WHERE cat=? AND visto>=?",
                                           (cat, inicio)).fetchone()[0]
                if vistos:  # nunca marca a categoria inteira como inexistente por uma listagem vazia
                    self.conn.execute("UPDATE produtos SET estado=? WHERE cat=? AND (visto IS NULL OR visto<?)",
                                      (INEXISTENTE, cat, inicio))
                self.conn.execute("INSERT OR REPLACE INTO categorias VALUES (?,?,?,?)", (cat, 1, inicio, agora))
        return n

    def _upsert(self, e, cat: str, agora: float) -> int:
        r = None
        if e.codigo_loja:
            r = self.conn.execute("SELECT rowid, * FROM produtos WHERE codigo_loja=?", (e.codigo_loja,)).fetchone()
        if r is None:
            r = self.conn.execute("SELECT rowid, * FROM produtos WHERE url=?", (e.url,)).fetchone()
        if r is None:
            termos = termos_de(e.nome, "", e.marca, e.categoria, e.referencia)
            cur = self.conn.execute(
                "INSERT INTO produtos(url, nome, codigo_loja, categoria, marca, termos, nome_curto, referencia, "
                "ref_norm, cat, estado, visto) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (e.url, e.nome, e.codigo_loja, e.categoria, e.marca, termos, "", e.referencia,
                 ref_norm(e.referencia), cat, EXISTE, agora))
            self.conn.execute("INSERT INTO produtos_fts(rowid, termos) VALUES (?,?)", (cur.lastrowid, termos))
            return 1
        nome = e.nome or r["nome"]
        marca = e.marca or r["marca"]
        categoria = e.categoria or r["categoria"]
        ref = e.referencia or r["referencia"]
        termos = termos_de(nome, "" if e.nome else (r["nome_curto"] or ""), marca, categoria, ref)
        if termos != r["termos"]:
            self.conn.execute("INSERT INTO produtos_fts(produtos_fts, rowid, termos) VALUES('delete', ?, ?)",
                              (r["rowid"], r["termos"]))
            self.conn.execute("INSERT INTO produtos_fts(rowid, termos) VALUES (?,?)", (r["rowid"], termos))
        self.conn.execute(
            "UPDATE produtos SET nome=?, marca=?, categoria=?, referencia=?, ref_norm=?, termos=?, cat=?, "
            "estado=?, visto=? WHERE rowid=?",
            (nome, marca, categoria, ref, ref_norm(ref), termos, r["cat"] or cat, EXISTE, agora, r["rowid"]))
        return 1

    def aprender_marca(self, url: str, marca: str) -> None:
        """Marca lida na página do produto, para produtos que só se conheciam pelo endereço."""
        if not marca:
            return
        with self._lock, self.conn:
            self.conn.execute("UPDATE produtos SET marca=? WHERE url=? AND (marca IS NULL OR marca='')", (marca, url))
        self._marcas = None

    def marcas_em(self, texto: str) -> list[str]:
        """Marcas nomeadas no texto ("contactor 9A Schneider" -> ["schneider"])."""
        return [t for t in tokens(texto) if t in self.marcas()]

    def marcar_inexistente(self, url: str) -> None:
        """A página do produto já não existe (ex: HTTP 404): deixa de aparecer nas pesquisas."""
        with self._lock, self.conn:
            self.conn.execute("UPDATE produtos SET estado=? WHERE url=?", (INEXISTENTE, url))

    # ---------------------------------------------------------------- pesquisa
    @staticmethod
    def _linha(r, score: float) -> dict:
        return {"url": r["url"], "nome": r["nome"], "codigo_loja": r["codigo_loja"], "categoria": r["categoria"],
                "marca": r["marca"], "referencia": r["referencia"], "cat": r["cat"], "estado": r["estado"],
                "score": round(score, 3)}

    def marcas(self) -> set[str]:
        if self._marcas is None:
            with self._lock:
                vistas = {chave_marca(r[0]) for r in self.conn.execute(
                    "SELECT DISTINCT marca FROM produtos WHERE marca IS NOT NULL AND marca != ''")}
            self._marcas = (vistas | MARCAS_COMUNS) - {""}
        return self._marcas

    def pesquisar(self, texto: str, limite: int = 20, candidatos: int = 3000) -> list[dict]:
        pt = tokens(texto)
        if not pt:
            return []
        marcas_pedidas = self.marcas_em(texto)
        termos = list(dict.fromkeys(v for t in pt for v in _variantes(t) + _variantes_sem_virgula(t)))
        consulta = " OR ".join(f'"{v}"' + ("*" if len(v) >= 4 and not v[0].isdigit() else "") for v in termos)
        with self._lock:
            rows = self.conn.execute(
                "SELECT p.*, bm25(produtos_fts) AS b "
                "FROM produtos_fts JOIN produtos p ON p.rowid = produtos_fts.rowid "
                "WHERE produtos_fts MATCH ? AND COALESCE(p.estado, 0) >= 0 ORDER BY b LIMIT ?",
                (consulta, candidatos)).fetchall()
        out = []
        for r in rows:
            prod = set(r["termos"].split())
            sc = pontuar(pt, prod, so_endereco=r["estado"] != EXISTE)
            if marcas_pedidas and not r["marca"] and not any(m in prod for m in marcas_pedidas):
                # marca ainda desconhecida (nome tirado do endereço): neutro, conta só o resto do pedido,
                # um pouco abaixo dos que são de certeza da marca pedida
                resto = [t for t in pt if t not in marcas_pedidas]
                sc = pontuar(resto, prod, so_endereco=r["estado"] != EXISTE) * PESO_MARCA_DESCONHECIDA
            elif sc > 0 and marcas_pedidas:
                da_marca = set(tokens(r["marca"])) if r["marca"] else prod
                if not any(m in da_marca for m in marcas_pedidas):
                    sc *= PENAL_OUTRA_MARCA  # pediu Schneider e o produto é de outra marca
            if sc > 0:
                d = self._linha(r, sc)
                d["_b"] = r["b"]
                out.append(d)
        # empate: primeiro os que as listagens confirmaram que existem
        out.sort(key=lambda x: (-x["score"], -(x["estado"] or 0), x["_b"]))
        for x in out:
            x.pop("_b")
        return out[:limite]

    def por_referencia(self, ref: str, limite: int = 5) -> list[dict]:
        """Produtos cuja referência do fabricante (lida nas listagens) é este código, sem separadores."""
        rn = ref_norm(ref)
        if len(rn) < 3:
            return []
        with self._lock:
            rows = self.conn.execute("SELECT * FROM produtos WHERE ref_norm=? AND COALESCE(estado, 0) >= 0 "
                                     "LIMIT ?", (rn, limite)).fetchall()
        return [self._linha(r, 2.0) for r in rows]
