"""Índice local do catálogo de cada site (um ficheiro SQLite por domínio em data/catalogos/).

Serve para encontrar o artigo certo a partir de palavras, mesmo quando a pesquisa do site é fraca
(ex: a Sonepar faz "OU" entre palavras e ordena pelo código interno). Funciona sem IA:
  1. FTS5 encontra candidatos com qualquer termo (com sinónimos e abreviaturas das lojas);
  2. reordena por cobertura dos termos do pedido, dando mais peso a medidas (16a, 30ma, 2p, 8mm...)
     e penalizando medidas diferentes (pedir 40a e o produto ser 25a);
  3. nos melhores, compara as características uma a uma (caracteristicas.py) e desce os que são outra peça.
Enquanto a loja não confirma a marca de um produto, vale a que se deduz do código ("3rt2016" é Siemens).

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

from ..infra.config import DATA_DIR
from ..dominio.caracteristicas import comparar, falta_palavra, o_que_se_pede, palavras_em_falta
from ..dominio.medidas import (_variantes, _variantes_sem_virgula, chave_marca, marca_do_codigo, marca_reconhecida,
                               MARCAS_COMUNS,
                               partes, PENAL_OUTRA_MARCA, PESO_MARCA_DESCONHECIDA, pontuar, ref_norm, termos_de,
                               tokens)
from ..dominio import parametros
from ..dominio.regras import code_in_text

CATALOGOS_DIR = DATA_DIR / "catalogos"
MAX_IDADE_DIAS = 7
VERSAO_TERMOS = "4"  # muda quando a forma de partir os nomes em termos muda: obriga a refazer o índice
CONFERIR = 120       # quantos dos melhores produtos se comparam característica a característica
MAX_VOLTAS = 4       # novas comparações quando outros sobem para esses lugares
PENAL_DIFERENTE = 0.5  # o nome diz que é outra peça (outra curva, outra cor, um acessório...)
OPCOES_A_VER = 20000  # produtos com as palavras do pedido que se comparam, no máximo, para dar todas as opções

# estado de cada produto no índice
DESCONHECIDO, EXISTE, INEXISTENTE = 0, 1, -1

_COLUNAS = {"nome_curto": "TEXT", "referencia": "TEXT", "ref_norm": "TEXT", "cat": "TEXT",
            "estado": "INTEGER DEFAULT 0", "visto": "REAL"}


class Catalogo:
    def __init__(self, dominio: str, pasta: Path | None = None):
        self.dominio = dominio
        pasta = pasta or CATALOGOS_DIR
        pasta.mkdir(parents=True, exist_ok=True)
        self.path = pasta / (re.sub(r"[^a-z0-9.\-]", "_", dominio.lower()) + ".db")
        self._marcas: set[str] | None = None  # marcas conhecidas (cache)
        self._comuns: dict[str, bool] = {}  # primeira palavra de uma marca -> é uma palavra comum (2.7)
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
        self._marcas, self._comuns = None, {}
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

    def categorias_por_ler(self, max_dias: float = MAX_IDADE_DIAS) -> list[str]:
        """Categorias cuja listagem nunca se leu até ao fim, ou há mais de max_dias: primeiro as que já vão a meio, depois
        as nunca lidas, depois as mais antigas."""
        limite = time.time() - max_dias * 86400
        with self._lock:
            rows = self.conn.execute(
                "SELECT p.cat FROM (SELECT DISTINCT cat FROM produtos WHERE cat IS NOT NULL AND cat != '') p "
                "LEFT JOIN categorias c ON c.cat = p.cat WHERE c.completa_em IS NULL OR c.completa_em < ? "
                "ORDER BY (c.cat IS NOT NULL AND c.completa_em IS NULL) DESC, c.completa_em IS NOT NULL, c.completa_em",
                (limite,)).fetchall()
        return [r[0] for r in rows]

    def estado(self) -> dict:
        """Para mostrar: produtos, quantos têm referência do fabricante, categorias lidas e quando se refez a lista."""
        with self._lock:
            total, com_ref = self.conn.execute(
                "SELECT COUNT(*), SUM(referencia IS NOT NULL AND referencia != '') FROM produtos "
                "WHERE COALESCE(estado, 0) >= 0").fetchone()
            cats = self.conn.execute("SELECT COUNT(DISTINCT cat) FROM produtos WHERE cat IS NOT NULL AND cat != ''"
                                     ).fetchone()[0]
            lidas = self.conn.execute("SELECT COUNT(*) FROM categorias WHERE completa_em IS NOT NULL").fetchone()[0]
        return {"produtos": total or 0, "com_referencia": com_ref or 0, "categorias": cats, "categorias_lidas": lidas,
                "atualizado_em": self.atualizado_em()}

    def guardar_listagem(self, cat: str, pagina: int, entradas: list, tem_mais: bool) -> int:
        """Guarda uma página da listagem de uma categoria. Na última página, os produtos da categoria que não
        apareceram em nenhuma página desta passagem ficam marcados como inexistentes."""
        self._marcas, self._comuns = None, {}  # pode haver marcas novas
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
        """Marcas nomeadas no texto ("contactor 9A Schneider" -> ["schneider"]), também com um pequeno erro."""
        marcas = self.marcas_para(texto)
        return [m for t in tokens(texto) if (m := marca_reconhecida(t, marcas))]

    def marcas_para(self, texto: str) -> set[str]:
        """As marcas conhecidas, sem as que o texto só nomeia por uma palavra comum (2.7): "LED" em "projetor LED" não
        é a marca Led Group."""
        marcas = self.marcas()
        comuns = {t for t in tokens(texto) if t in marcas and t not in MARCAS_COMUNS and self._palavra_comum(t)}
        return marcas - comuns if comuns else marcas

    def _palavra_comum(self, chave: str) -> bool:
        """A primeira palavra de uma marca está no nome de muitos produtos de outras marcas (regras.toml,
        marca_palavra_comum)."""
        if chave not in self._comuns:
            limite = parametros.v().marca_palavra_comum
            with self._lock:
                rows = self.conn.execute(
                    "SELECT p.marca FROM produtos_fts JOIN produtos p ON p.rowid = produtos_fts.rowid "
                    "WHERE produtos_fts MATCH ? LIMIT ?", (f'"{chave}"', limite * 50)).fetchall()
            self._comuns[chave] = sum(1 for r in rows if chave_marca(r[0]) != chave) >= limite
        return self._comuns[chave]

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
        marcas_pedidas, marcas = self.marcas_em(texto), self.marcas_para(texto)
        o_que = o_que_se_pede(texto)  # vale o dobro: uma fonte sem tensão no nome ganha a um telerruptor de 230 V
        termos = list(dict.fromkeys(v for t in pt for v in _variantes(t) + _variantes_sem_virgula(t)))
        consulta = " OR ".join(f'"{v}"' + ("*" if len(v) >= 4 and not v[0].isdigit() else "") for v in termos)
        with self._lock:
            rows = self.conn.execute(
                "SELECT p.*, bm25(produtos_fts) AS b "
                "FROM produtos_fts JOIN produtos p ON p.rowid = produtos_fts.rowid "
                "WHERE produtos_fts MATCH ? AND COALESCE(p.estado, 0) >= 0 ORDER BY b LIMIT ?",
                # com marca, mais candidatos: quase nenhum nome a diz, e os certos podem vir longe nesta primeira ordem
                (consulta, candidatos * (3 if marcas_pedidas else 1))).fetchall()
        out = []
        for r in rows:
            # (a marca pode ter sido aprendida depois de os termos se guardarem)
            prod = set(r["termos"].split()) | set(tokens(r["nome"])) | set(tokens(r["marca"] or ""))
            prod |= partes(prod)
            sc = pontuar(pt, prod, so_endereco=r["estado"] != EXISTE, principal=o_que)
            if marcas_pedidas and not r["marca"] and not any(m in prod for m in marcas_pedidas):
                deduzida = marca_do_codigo(r["nome"])
                if deduzida in marcas_pedidas:
                    sc = pontuar(pt, prod | {deduzida}, so_endereco=r["estado"] != EXISTE, principal=o_que)
                elif deduzida:
                    sc *= PENAL_OUTRA_MARCA
                else:
                    # marca ainda desconhecida: neutro, conta só o resto do pedido, um pouco abaixo dos que são de certeza
                    # da marca pedida
                    resto = [t for t in pt if t not in marcas_pedidas]
                    sc = pontuar(resto, prod, so_endereco=r["estado"] != EXISTE, principal=o_que) * PESO_MARCA_DESCONHECIDA
            elif sc > 0 and marcas_pedidas:
                da_marca = set(tokens(r["marca"])) if r["marca"] else prod
                if not any(m in da_marca for m in marcas_pedidas):
                    sc *= PENAL_OUTRA_MARCA  # pediu Schneider e o produto é de outra marca
            if sc > 0:
                d = self._linha(r, sc)
                d["_b"] = r["b"]
                d["_sem_o_que"] = bool(o_que) and falta_palavra(o_que, prod)
                out.append(d)
        def ordem(x):  # empate: o que diz ser o que se pede, o que confirma mais do pedido, os que as listagens confirmaram
            return (-x["score"], x["_sem_o_que"], x.get("_falta", 0), -(x["estado"] or 0), x["_b"])
        out.sort(key=ordem)
        com_virgula = bool(re.search(r"\d[.,]\d", texto))  # os nomes tirados do endereço perderam a vírgula: "1,6 A" é "16 a"
        vistos: set[str] = set()
        for _ in range(MAX_VOLTAS):  # os que sobem depois de os de cima descerem também se comparam
            novos = [x for x in out[:max(CONFERIR, limite)] if x["url"] not in vistos]
            if not novos:
                break
            for x in novos:
                vistos.add(x["url"])
                if x["estado"] != EXISTE and com_virgula:
                    continue
                c = comparar(texto, x["nome"], marca=x["marca"] or None, marcas=marcas)
                if c.diferentes:
                    x["score"] = round(x["score"] * PENAL_DIFERENTE, 3)
                # empate: primeiro o que confirma mais do pedido (E27 e 10 W, não só 10 W), depois o que muda menos (5.3)
                x["_falta"] = len(c.em_falta) + len(c.muda) / 10
            out.sort(key=ordem)
        for x in out:
            x.pop("_b")
            x.pop("_falta", None)
            x.pop("_sem_o_que")
        return out[:limite]

    def opcoes(self, texto: str, limite: int = 10000) -> tuple[list[dict], int]:
        """Todas as opções: os produtos que têm as palavras do pedido (ou outras formas delas) e cujo nome não contradiz
        nem deixa por saber nada do que se pede (medidas, cor, marca...). Primeiro os mais parecidos e os que dizem logo
        ser o que se pede ("Cabo ..." antes de "Bucin para cabo"). Devolve (até `limite` opções, quantas há ao todo).
        Um pedido só de medidas ou de marca não tem opções: não diz o que é."""
        palavras = palavras_em_falta(texto, "", minimo=3)
        pt = tokens(texto)
        if not palavras or not pt:
            return [], 0
        o_que = o_que_se_pede(texto) or palavras[0]

        def formas(w: str) -> str:
            raiz = w[:max(4, len(w) - 2)]
            vs = dict.fromkeys([*(_variantes(w)), raiz] if len(w) >= 4 else _variantes(w))
            return "(" + " OR ".join(f'"{v}"' + ("*" if len(v) >= 4 else "") for v in vs) + ")"
        consulta = " AND ".join(formas(w) for w in palavras)
        marcas = self.marcas_para(texto)
        with self._lock:
            rows = self.conn.execute(
                "SELECT p.*, bm25(produtos_fts) AS b FROM produtos_fts JOIN produtos p ON p.rowid = produtos_fts.rowid "
                "WHERE produtos_fts MATCH ? AND COALESCE(p.estado, 0) >= 0 ORDER BY b LIMIT ?",
                (consulta, OPCOES_A_VER)).fetchall()
        com_virgula = bool(re.search(r"\d[.,]\d", texto))
        principal = set(_variantes(o_que))
        out = []
        for r in rows:
            prod = set(r["termos"].split()) | set(tokens(r["nome"])) | set(tokens(r["marca"] or ""))
            prod |= partes(prod)
            if any(falta_palavra(w, prod) for w in palavras):
                continue
            if r["estado"] != EXISTE and com_virgula:
                continue  # o nome tirado do endereço perdeu a vírgula: não se sabe se é 2,5 ou 25
            if not comparar(texto, r["nome"], marca=r["marca"] or None, marcas=marcas).cumpre:
                continue
            d = self._linha(r, pontuar(pt, prod, so_endereco=r["estado"] != EXISTE, principal=o_que))
            primeira = next(iter(tokens(r["nome"])), "")
            d["_ordem"] = (-round(d["score"], 2), not (primeira in principal or primeira.startswith(o_que[:4])),
                           r["estado"] != EXISTE, r["b"])
            out.append(d)
        out.sort(key=lambda x: x["_ordem"])
        for x in out:
            x.pop("_ordem")
        return out[:limite], len(out)

    def por_referencia(self, ref: str, limite: int = 5) -> list[dict]:
        """Produtos cuja referência do fabricante (lida nas listagens) é este código, sem separadores."""
        rn = ref_norm(ref)
        if len(rn) < 3:
            return []
        with self._lock:
            rows = self.conn.execute("SELECT * FROM produtos WHERE ref_norm=? AND COALESCE(estado, 0) >= 0 "
                                     "LIMIT ?", (rn, limite)).fetchall()
        return [self._linha(r, 2.0) for r in rows]

    def por_codigo(self, codigo: str, limite: int = 8) -> list[dict]:
        """Produtos com este código: a referência, o código da loja ou o que vem no nome (score 2). Se não houver nenhum, os
        que começam por ele (score 1): o código pode não estar completo."""
        rn = ref_norm(codigo)
        if len(rn) < 3:
            return []
        with self._lock:
            rows = self.conn.execute("SELECT * FROM produtos WHERE (ref_norm=? OR codigo_loja=?) AND COALESCE(estado, 0) >= 0 "
                                     "LIMIT ?", (rn, codigo.strip(), limite)).fetchall()
            if rows:
                return [self._linha(r, 2.0) for r in rows]
            if len(rn) < 4:
                return []
            termo = max(tokens(codigo.replace(" ", "")), key=len, default="")
            rows = self.conn.execute("SELECT * FROM produtos WHERE ref_norm > ? AND ref_norm < ? AND COALESCE(estado, 0) >= 0 "
                                     "LIMIT 50", (rn, rn + "{")).fetchall()
            if termo:
                rows += self.conn.execute(
                    "SELECT p.* FROM produtos_fts JOIN produtos p ON p.rowid = produtos_fts.rowid "
                    "WHERE produtos_fts MATCH ? AND COALESCE(p.estado, 0) >= 0 LIMIT 400", (f'"{termo}"*',)).fetchall()
        unicos = {r["url"]: r for r in rows}.values()
        certos = [r for r in unicos if code_in_text(rn.upper(), r["nome"])]
        if certos:
            return [self._linha(r, 2.0) for r in certos[:limite]]
        comecam = [r for r in unicos if (r["ref_norm"] or ref_norm(r["nome"])).startswith(rn)]
        return [self._linha(r, 1.0) for r in sorted(comecam, key=lambda r: r["nome"])[:limite]]
