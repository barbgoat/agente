"""Pipeline de pesquisa (igual para todos os motores):

1. base de dados local (FTS5 + embeddings) - sempre primeiro, sem IA;
2. motor de IA gera termos de pesquisa (exceto no nível LOW), enquanto a app já pesquisa o pedido nos sites;
3. a app pesquisa nos sites permitidos e lê as páginas de produto;
4. motor de IA escolhe as referências, citando a fonte;
5. validação anti-invenção (postprocess).

O nível escolhido (niveis.py) decide quanto esforço se põe em cada passo.
"""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from . import prompts
from .infra.config import Config
from .dados.projeto_db import ProjectStore
from .dominio.modelos import NAO_ENCONTRADO, today
from .dominio.texto import code_norm, looks_like_code, norm_ref, terms
from .dados.catalogo_db import Catalogo
from .dominio.medidas import chave_marca, PENAL_OUTRA_MARCA, simplify_query
from .dominio.regras import (candidate, EXTRACTION_SCHEMA, not_found, PHOTO_SCHEMA, postprocess, QUERIES_SCHEMA,
                             rank_candidates)
from .extrator import as_written, page_candidates
from .fontes import fonte_para
from .dominio.portas import Image, LLMError
from .llm import Engine
from .dominio.niveis import NIVEIS
from .infra.http import Page, PAGINAS_EM_PARALELO, WebSearcher

Progress = Callable[[str], None]
MAX_CONSULTAS = 5  # pedido original + até 4 termos gerados (incl. códigos prováveis, a confirmar no site)
ORCAMENTO_LISTAGENS_S = 8.0  # tempo máximo, por pesquisa, a completar o índice com as listagens do site
ORCAMENTO_FUNDO_S = 20.0  # idem, em segundo plano, depois de mostrar os resultados
CATEGORIAS_POR_PESQUISA = 3


def _seguro(fn, *a):
    """Uma página que falha não estraga as outras."""
    try:
        return fn(*a)
    except Exception:
        return None


_CATALOGOS: dict[str, Catalogo] = {}  # um índice aberto por domínio, partilhado
_CAT_LOCK = threading.Lock()


@dataclass
class ItemResult:
    pedido: str
    quantidade: float | None
    resultados: list[dict] = field(default_factory=list)
    motor: str | None = None
    modelo: str | None = None
    tempo_llm_s: float = 0.0
    tempo_total_s: float = 0.0
    custo_usd: float | None = None
    consultas: list[str] = field(default_factory=list)
    n_paginas: int = 0
    resumo: str = ""
    avisos: list[str] = field(default_factory=list)
    erro: str | None = None
    comparacao_id: str | None = None

    @property
    def encontrado(self) -> bool:
        return any(r["referencia"] != NAO_ENCONTRADO for r in self.resultados)


class Searcher:
    def __init__(self, cfg: Config, store: ProjectStore, project_id: str, web: WebSearcher | None = None,
                 progress: Progress | None = None):
        self.cfg = cfg
        self.store = store
        self.pid = project_id
        self.db = store.db(project_id)
        self.web = web or WebSearcher(cfg)
        self.progress = progress or (lambda m: None)
        self.nivel = NIVEIS[cfg.nivel]
        self.paginas = cfg.web.paginas_por_site * self.nivel.vezes_paginas
        self._por_completar: list[tuple] = []  # (fonte, catálogo, categorias) a completar depois de responder

    # ------------------------------------------------------------------ local
    def local_candidates(self, pedido: str) -> list[dict]:
        rej = self.db.rejected_set()
        return [r for r in self.store.search_all(pedido, limit=8) if norm_ref(r["referencia"]) not in rej]

    def _local_results(self, pedido: str, qty, hits: list[dict]) -> list[dict]:
        out = []
        for i, h in enumerate(hits[: 1 + self.cfg.max_alternativas]):
            out.append({
                "pedido": pedido, "quantidade": qty, "referencia": h["referencia"], "marca": h.get("marca"),
                "fornecedor": h.get("fornecedor"), "descricao": h.get("descricao"), "preco": h.get("preco"),
                "data": h.get("data") if h.get("preco") else None, "datasheet": h.get("datasheet"),
                "link": h.get("link"), "confianca": ("exato" if h["score"] >= 1.0 else "provável") if i == 0
                else "alternativa", "duvida": f"Da base local (projeto {h.get('projeto')}, semelhança {h['score']:.0%}).",
                "origem": "local", "verificado": True, "motor": None,
            })
        return out


    # ------------------------------------------------------------------ catálogos dos sites
    def _catalogo(self, fonte, res: "ItemResult"):
        """Índice local do site (se o módulo do site o suportar). Constrói/atualiza quando preciso."""
        if not fonte.tem_catalogo:
            return None
        with _CAT_LOCK:
            cat = _CATALOGOS.get(fonte.dominio)
            if cat is None:
                cat = _CATALOGOS[fonte.dominio] = Catalogo(fonte.dominio)
            if cat.precisa_atualizar():
                self.progress(f"A preparar o catálogo de {fonte.dominio} (na 1.ª vez e uma vez por semana)…")
                try:
                    cat.atualizar(fonte, progress=self.progress)
                except Exception as e:
                    if not cat.total():
                        res.avisos.append(f"{fonte.dominio}: não consegui ler o catálogo ({type(e).__name__}); "
                                          "usei a pesquisa do site.")
                        return None
                    res.avisos.append(f"{fonte.dominio}: não consegui atualizar o catálogo; usei o anterior.")
        return cat

    @staticmethod
    def _categorias(fonte, hits: list[dict]) -> dict[str, str]:
        """Categorias dos melhores candidatos {código: nome}, pela ordem deles."""
        cats: dict[str, str] = {}
        for h in hits:
            c = h.get("cat") or fonte.categoria_de(h["url"])
            if c and (c not in cats or cats[c] == c):
                cats[c] = h.get("categoria") or c
        return dict(list(cats.items())[:CATEGORIAS_POR_PESQUISA])

    @staticmethod
    def _completar(fonte, cat: Catalogo, cats: dict[str, str], fim: float, progress: Progress,
                   parar: threading.Event) -> bool:
        """Lê as listagens destas categorias (nome completo, marca e referência do fabricante) até à hora fim
        (time.monotonic). O que ficar por ler continua na próxima pesquisa."""
        mudou = False
        with ThreadPoolExecutor(PAGINAS_EM_PARALELO) as ex:
            for c, nome in cats.items():
                while time.monotonic() < fim and not parar.is_set():
                    pag = cat.proxima_pagina(c)
                    if pag is None:
                        break
                    progress(f"A completar o catálogo de {fonte.dominio} ({nome}, página {pag})…")
                    paginas = list(range(pag, pag + PAGINAS_EM_PARALELO))
                    futuros = [ex.submit(fonte.listar_categoria, c, n) for n in paginas]
                    acabou = False
                    for n, f in zip(paginas, futuros):
                        try:
                            entradas, tem_mais = f.result()
                        except Exception:  # o site falhou: fica para a próxima pesquisa
                            acabou = True
                            break
                        cat.guardar_listagem(c, n, entradas, tem_mais)
                        mudou = True
                        if not tem_mais:
                            acabou = True
                            break
                    if acabou and cat.proxima_pagina(c) is not None:
                        break  # falha: não insiste nesta categoria nesta pesquisa
        return mudou

    def completar_catalogo(self, parar: threading.Event) -> None:
        """Depois de mostrar os resultados, em segundo plano: completa o catálogo nas categorias das pesquisas feitas,
        para as próximas. Pára quando `parar` for ligado (ex: começou outra pesquisa)."""
        fim = time.monotonic() + ORCAMENTO_FUNDO_S
        while self._por_completar and not parar.is_set():
            fonte, cat, cats = self._por_completar.pop(0)
            try:
                self._completar(fonte, cat, cats, fim, lambda m: None, parar)
            except Exception:  # o índice continua a servir tal como estava
                pass

    def _catalog_hits(self, fonte, cat: Catalogo, termos: str, limite: int) -> list[dict]:
        """Melhores produtos do índice. Se a fonte souber listar categorias, completa o índice nas categorias deles:
        já (nível HIGH) ou depois de responder."""
        hits = cat.pesquisar(termos, limite=max(limite, 10))
        if hits and fonte.tem_listagens:
            cats = self._categorias(fonte, hits)
            if not self.nivel.catalogo_antes:
                self._por_completar.append((fonte, cat, cats))
                return hits[:limite]
            try:
                if self._completar(fonte, cat, cats, time.monotonic() + ORCAMENTO_LISTAGENS_S, self.progress,
                                   threading.Event()):
                    hits = cat.pesquisar(termos, limite=max(limite, 10))
            except Exception:  # o índice continua a servir tal como estava
                pass
        return hits[:limite]

    def _catalog_pages(self, pedido: str, res: "ItemResult") -> list[Page]:
        """Páginas dos melhores produtos do catálogo de cada site (fontes extra para o motor)."""
        termos = simplify_query(pedido)
        if looks_like_code(termos):
            return []
        out = []
        for site in self.cfg.sites:
            fonte = fonte_para(site, self.web)
            cat = self._catalogo(fonte, res)
            if cat is None:
                continue
            urls = [h["url"] for h in self._catalog_hits(fonte, cat, termos, self.paginas)]
            for url, p in zip(urls, self.web.ler_paginas(urls, self.progress)):
                if not p.erro:
                    out.append(p)
                elif p.erro in ("HTTP 404", "HTTP 410"):
                    cat.marcar_inexistente(url)
        return out

    # ------------------------------------------------------------------ uma pesquisa
    def search_without_engine(self, pedido: str, quantidade: float | None = None,
                              force_web: bool = False) -> ItemResult:
        """Sem motor configurado: base local e depois os sites, lendo as referências tal como as lojas as
        escrevem nas páginas de produto ("Ref. fabricante", schema.org). Não adivinha nada."""
        t0 = time.perf_counter()
        res = ItemResult(pedido=pedido, quantidade=quantidade, motor=None, modelo="")
        self.progress(f"Base local: {pedido}")
        strong = [h for h in self.local_candidates(pedido) if h["score"] >= self.cfg.limiar_local]
        if strong and not force_web:
            res.resultados = self._local_results(pedido, quantidade, strong)
            res.resumo = "Encontrado na base de dados local."
            res.tempo_total_s = round(time.perf_counter() - t0, 2)
            return res
        termos = simplify_query(pedido)  # "disjuntor de um polo de 16 amperes" -> "disjuntor 1P 16A"
        res.consultas = [termos]
        cands, sites_web, n_pag = [], [], 0
        e_codigo = looks_like_code(termos)
        for site in self.cfg.sites:
            fonte = fonte_para(site, self.web)
            cat = self._catalogo(fonte, res)
            if e_codigo:  # códigos: o índice só ajuda se já conhecer esta referência; a loja pesquisa na mesma
                sites_web.append(site)
                hits = cat.por_referencia(termos) if cat is not None else []
            elif cat is None:
                sites_web.append(site)
                continue
            else:
                hits = self._catalog_hits(fonte, cat, termos, self.paginas + 2)
                if not hits:
                    res.avisos.append(f"{site.domain}: nenhum produto do catálogo tem estas palavras.")
            marcas_pedidas = cat.marcas_em(termos) if cat is not None else []
            if hits:
                self.progress(f"A ler {len(hits)} páginas de produto de {site.domain}")
            with ThreadPoolExecutor(PAGINAS_EM_PARALELO) as ex:
                prods = list(ex.map(lambda h: _seguro(fonte.ler_produto, h["url"]), hits))
            for h, prod in zip(hits, prods):
                n_pag += 1
                if prod is not None and prod.inexistente:
                    cat.marcar_inexistente(h["url"])  # já não existe na loja: não volta a aparecer
                    continue
                nota = f"encontrado no catálogo de {site.domain}"
                if prod and prod.referencia:
                    nome, ref, marca, link = prod.nome or h["nome"], prod.referencia, prod.marca, prod.url
                    lista = h.get("referencia") or ""
                    if len(code_norm(lista)) > len(code_norm(ref)) and code_norm(lista).startswith(code_norm(ref)):
                        ref = lista  # a página cortou a referência (ex: numa vírgula); a listagem tem-na toda
                    datasheet, preco = prod.datasheet, prod.preco
                    if prod.ref_da_ficha:
                        nota += ", referência lida na ficha técnica"
                elif h.get("referencia"):  # a página não abriu ou não mostra: vale a listagem da loja
                    nome, ref, marca, link = h["nome"], h["referencia"], h.get("marca"), h["url"]
                    datasheet = prod.datasheet if prod else None
                    preco = prod.preco if prod else None
                    nota += ", referência da listagem da loja"
                else:
                    continue
                score = 2.0 if e_codigo else h["score"]
                if prod and prod.marca and not h.get("marca"):
                    cat.aprender_marca(h["url"], prod.marca)  # da próxima vez já se sabe a marca
                if marcas_pedidas and marca and chave_marca(marca) not in marcas_pedidas and not e_codigo:
                    score *= PENAL_OUTRA_MARCA  # pediu outra marca: fica como alternativa
                    nota += f", marca {marca} (diferente da pedida)"
                cands.append(candidate(termos, quantidade, as_written(ref, nome), marca or None, site.domain,
                                       nome, link, datasheet, preco, score, nota=nota))
        if sites_web:
            pages = self.web.search(res.consultas, progress=self.progress, pedido=termos, sites=sites_web,
                                    paginas=self.paginas)
            n_pag += len(pages)
            res.avisos += [a for a in self.web.avisos if a not in res.avisos]
            cands += page_candidates(pages, termos, quantidade)
        res.n_paginas = n_pag
        res.resultados = rank_candidates(cands, termos, self.cfg.max_alternativas, self.db.rejected_set())
        for r in res.resultados:
            r["pedido"] = pedido
        if not res.resultados:
            motivo = ("As páginas encontradas não mostram a referência do fabricante." if n_pag else
                      "Sem resultados nos sites permitidos.")
            res.resultados = [not_found(pedido, quantidade, motivo, None)]
        res.tempo_total_s = round(time.perf_counter() - t0, 2)
        return res

    def _termos(self, pedido: str, call, ex: ThreadPoolExecutor, res: "ItemResult") -> list[str]:
        """Termos a pesquisar nos sites: o pedido e, conforme o nível, os que o motor propõe."""
        consultas = [pedido]

        def juntar(q) -> None:
            q = " ".join(str(q).split())[:80]
            if q and q.lower() not in [c.lower() for c in consultas]:
                consultas.append(q)

        if not self.nivel.termos_do_motor:
            juntar(simplify_query(pedido))
            return consultas
        adiantado = ex.submit(self.web.adiantar, pedido)  # o pedido pesquisa-se sempre: não espera pelo motor
        try:
            self.progress("A preparar termos de pesquisa…")
            for q in call(prompts.system(), prompts.render("consultas", pedido=pedido), QUERIES_SCHEMA,
                          simples=True).get("consultas", []):
                juntar(q)
        except LLMError as e:
            res.avisos.append(f"Termos de pesquisa: {e}")
        adiantado.exception()  # espera que acabe, para não pedir a mesma página duas vezes
        return consultas[:MAX_CONSULTAS]

    def search_item(self, engine: Engine, pedido: str, quantidade: float | None = None,
                    force_web: bool = False) -> ItemResult:
        t0 = time.perf_counter()
        res = ItemResult(pedido=pedido, quantidade=quantidade, motor=engine.motor, modelo=engine.primary.modelo)
        self.progress(f"Base local: {pedido}")
        hits = self.local_candidates(pedido)
        strong = [h for h in hits if h["score"] >= self.cfg.limiar_local]
        if strong and not force_web:
            res.resultados = self._local_results(pedido, quantidade, strong)
            res.motor = None
            res.resumo = "Encontrado na base de dados local."
            res.tempo_total_s = round(time.perf_counter() - t0, 2)
            return res

        costs: list[float] = []

        def call(system: str, user: str, schema: dict, simples: bool = False):
            r = engine.complete_json(system, user, schema, simples=simples)
            res.tempo_llm_s += r.tempo_s
            res.modelo, res.motor = r.modelo, r.motor
            if r.custo_usd is not None:
                costs.append(r.custo_usd)
            if r.aviso:
                res.avisos.append(r.aviso)
            return r.data

        with ThreadPoolExecutor(2) as ex:  # o catálogo só depende do pedido: lê-se enquanto se trata do resto
            do_catalogo = ex.submit(self._catalog_pages, pedido, res)
            res.consultas = self._termos(pedido, call, ex, res)
            pages = self.web.search(res.consultas, progress=self.progress, pedido=pedido, paginas=self.paginas)
            vistas = {p.url for p in pages}
            pages += [p for p in do_catalogo.result() if p.url not in vistas]
        res.n_paginas = len(pages)
        res.avisos += [a for a in self.web.avisos if a not in res.avisos]
        sources = self._build_sources(hits, pages, pedido)
        if not sources:
            res.resultados = [not_found(pedido, quantidade, "Sem resultados nos sites permitidos.", engine.motor)]
            res.tempo_total_s = round(time.perf_counter() - t0, 2)
            res.custo_usd = round(sum(costs), 6) if costs else None
            return res

        try:
            self.progress("A analisar resultados…")
            user = prompts.render(
                "extracao", pedido=pedido, quantidade=quantidade if quantidade is not None else "não indicada",
                data=today(), fontes="\n\n".join(f"[{i}] {s['bloco']}" for i, s in enumerate(sources, 1)))
            data = call(prompts.system(), user, EXTRACTION_SCHEMA)
            res.resumo = str(data.get("resumo") or "")[:300]
            res.resultados = postprocess(
                data.get("resultados", []), pedido=pedido, quantidade=quantidade, sources=sources,
                allowed=self.cfg.allowed_domains, rejected=self.db.rejected_set(),
                max_alt=self.cfg.max_alternativas, motor=res.motor)
        except LLMError as e:
            res.erro = str(e)
            res.resultados = [not_found(pedido, quantidade, f"Erro do motor: {e}", engine.motor)]
        res.custo_usd = round(sum(costs), 6) if costs else None
        res.tempo_total_s = round(time.perf_counter() - t0, 2)
        return res

    def _build_sources(self, hits: list[dict], pages: list[Page], pedido: str = "") -> list[dict]:
        sources = []
        for h in hits[:5]:
            texto = " ".join(str(h.get(k) or "") for k in ("referencia", "marca", "descricao", "fornecedor", "preco"))
            sources.append({"tipo": "local", "url": h.get("link"), "fornecedor": h.get("fornecedor"),
                            "texto": texto, "pdfs": [h["datasheet"]] if h.get("datasheet") else [], "ref": h,
                            "bloco": f"[LOCAL] Referência: {h['referencia']} | Marca: {h.get('marca')} | "
                                     f"Descrição: {h.get('descricao')} | Fornecedor: {h.get('fornecedor')} | "
                                     f"Preço: {h.get('preco')} | Link: {h.get('link')}"})
        qt = terms(pedido)
        for p in pages:
            bloco = p.as_source(qt)
            sources.append({"tipo": "web", "url": p.url, "fornecedor": p.domain, "pdfs": p.pdfs,
                            "texto": bloco, "ref": None, "bloco": bloco})
        return sources

    # ------------------------------------------------------------------ várias linhas (orçamento)
    def search_items(self, engine: Engine, itens: list[dict], force_web: bool = False,
                     on_item: Callable[[ItemResult], None] | None = None) -> list[ItemResult]:
        out = []
        for i, it in enumerate(itens, 1):
            self.progress(f"[{i}/{len(itens)}] {it['descricao']}")
            r = self.search_item(engine, it["descricao"], it.get("quantidade"), force_web)
            out.append(r)
            if on_item:
                on_item(r)
        return out

    # ------------------------------------------------------------------ comparação
    def compare_item(self, engines: list[Engine], pedido: str, quantidade: float | None = None) -> list[ItemResult]:
        """Mesma pesquisa em cada motor (sem fallback). As páginas web ficam em cache, por isso
        o tempo de resposta comparado é o tempo do motor de IA (tempo_llm_s)."""
        grupo = str(uuid.uuid4())
        out = []
        for eng in engines:
            eng = Engine(eng.primary, None, False)
            self.progress(f"Comparação: {eng.primary.nome}")
            r = self.search_item(eng, pedido, quantidade, force_web=True)
            r.comparacao_id = self.db.save_comparison(grupo, pedido, eng.primary.motor, r.modelo or "",
                                                      r.tempo_llm_s, r.custo_usd, r.resultados, r.erro)
            for x in r.resultados:
                x["comparacao_id"] = r.comparacao_id
            out.append(r)
        return out

    # ------------------------------------------------------------------ foto (último recurso)
    def describe_photo(self, engine: Engine, image: Image, contexto: str = "") -> tuple[dict, list[str]]:
        if not engine.supports_vision():
            raise LLMError("O motor selecionado não suporta imagens.")
        self.progress("A analisar a foto…")
        r = engine.complete_json(prompts.system(), prompts.render("foto", contexto=contexto or "(nenhum)"),
                                 PHOTO_SCHEMA, image=image)
        avisos = [r.aviso] if r.aviso else []
        return r.data, avisos

    def search_photo(self, engine: Engine, image: Image, contexto: str = "",
                     quantidade: float | None = None) -> tuple[dict, ItemResult]:
        desc, avisos = self.describe_photo(engine, image, contexto)
        partes = [desc.get("descricao_pesquisa") or desc.get("tipo") or contexto]
        for c in desc.get("codigos") or []:
            if c and c not in partes[0]:
                partes.append(c)
        pedido = " ".join(p for p in partes if p).strip()[:200] or contexto
        res = self.search_item(engine, pedido, quantidade, force_web=False)
        res.avisos = avisos + res.avisos
        return desc, res
