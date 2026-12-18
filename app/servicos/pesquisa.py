"""Pipeline de pesquisa (igual para todos os motores):

1. base de dados local (FTS5 + embeddings) - sempre primeiro, sem IA. Só responde sozinha se for o código pedido, ou se
   nada no que está guardado contradisser o pedido (medidas, cor, marca, tipo...); confirma-se na página da loja;
2. motor de IA gera termos de pesquisa (exceto no nível LOW), enquanto a app já pesquisa o pedido nos sites;
3. a app procura nos sites permitidos e lê as páginas de produto: um código procura-se no catálogo guardado e na pesquisa
   da loja; palavras procuram-se no catálogo guardado (a pesquisa da loja só serve códigos), e na loja só se o site não
   tiver catálogo ou o catálogo não tiver nada;
4. motor de IA escolhe as referências, citando a fonte;
5. validação anti-invenção (postprocess).

Se o motor falhar no passo 4, as referências leem-se diretamente das páginas, como quando não há motor.

O nível escolhido (niveis.py) decide quanto esforço se põe em cada passo.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Callable

from ..dominio.confirmacao import comparar_preco
from ..dominio import parametros
from ..dominio.descoberta_web import (BOTAO, DESLIGADA, FASE_MOTOR, FASE_SEM_MRO, mensagem_a_confirmar, mensagem_do_vago,
                                      mensagem_dos_extras, NAO, nome_da_fase, PESQUISAR_NA_MESMA, PROCURAR_NOS_EXTRA,
                                      PROCURAR_TAMBEM, quando_chamar, sem_resultado_bom)
from ..dominio.essenciais import o_que_falta
from ..dominio.dominios_web import matching_domain
from ..dominio.modelos import FALTA_CONFIRMAR, IGUAL, MOTOR_DE_BUSCA, NAO_ENCONTRADO, NAO_SERVE, nivel, Site, today
from ..dominio.caracteristicas import (comparar, CONFERE, entender, forte_primeiro, palavras_em_falta, POR_CONFIRMAR,
                                       tem_o_produto_do_para)
from ..dominio.fichas import aplicar_ficha, confirmar_na_ficha
from ..dominio.tipos import do_mesmo_tipo, e_do_tipo, tipo_do_pedido, tipo_do_produto, um
from .pausa_motor import mensagem_da_pausa, PAUSA
from ..dominio.texto import sem_acentos
from ..dominio.texto import as_written, code_norm, codigo_no_pedido, codigos_em, looks_like_code, norm_ref, terms
from ..dominio.medidas import chave_marca, PENAL_OUTRA_MARCA, simplify_query
from ..dominio.regras import (candidate, code_in_text, com_processo, decidir, EXTRACTION_SCHEMA, not_found, ordenar,
                              PHOTO_SCHEMA, postprocess, QUERIES_SCHEMA, rank_candidates)
from ..dominio.portas import (Catalogo, Definicoes, Image, LeitorWeb, Ligacoes, LLMError, MetricaPesquisa, Motor,
                              MotorSobrecarregado, Pagina, Repositorio)
from ..dominio.niveis import NIVEIS, PAGINAS_EM_PARALELO
from .pesquisa_web import PesquisaWeb, ResultadoWeb

log = logging.getLogger("articlab.pesquisa")

Progress = Callable[[str], None]
CATEGORIAS_POR_PESQUISA = 3
MAX_OPCOES = 10000  # opções por pedido, de todos os sites juntos (a tabela aguenta bem; filtra-se lá)
LER_DE_UMA_VEZ = 30  # páginas de opções lidas de uma vez, a pedido (Ler a referência na loja)


class MotorDemorou(LLMError):
    """O motor não respondeu no tempo total do nível (LOW): ficam os resultados sem motor."""


def _no_tempo(fn, limite_s: float):
    """fn() numa thread à parte, à espera no máximo limite_s. Se passar, MotorDemorou; a thread acaba sozinha e a
    resposta dela já não conta (não se pode interromper um pedido HTTP a meio)."""
    saida: dict = {}

    def correr() -> None:
        try:
            saida["r"] = fn()
        except BaseException as e:  # noqa: BLE001 - volta a ser levantada em quem espera
            saida["e"] = e
    t = threading.Thread(target=correr, daemon=True)
    t.start()
    t.join(max(0.0, limite_s))
    if t.is_alive():
        raise MotorDemorou(f"o motor não respondeu em {limite_s:g} s")
    if "e" in saida:
        raise saida["e"]
    return saida["r"]


def _seguro(fn, *a):
    """Uma página que falha não estraga as outras."""
    try:
        return fn(*a)
    except Exception:
        return None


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
    n_opcoes: int = 0  # quantos produtos dos sites correspondem ao pedido, ao todo (as opções)
    # como se chegou aos resultados: {"entendido": {tipo, marcas, medidas}, "termos": [...], "sites": {domínio: [...]}}
    processo: dict = field(default_factory=dict)
    # pesquisa na Web (Exa): {"botao", "mensagem"} se ficou à espera de um clique (só "a confirmar", ou pedido vago);
    # {"contador"} se se procurou; {"na_web": True} nas respostas dos botões
    web: dict = field(default_factory=dict)
    motor_pausado: bool = False  # o motor está sobrecarregado: os resultados foram lidos sem ele ("Tentar agora")
    # opções do catálogo escondidas por serem de outro tipo de material que o pedido (mostram-se a pedido)
    escondidas: list[dict] = field(default_factory=list)
    # sem resultado exato nem provável e a pesquisa na Web desligada: o aviso que diz onde se liga (a janela mostra-o
    # uma vez por pesquisa, não uma vez por material)
    exa_desligada: str = ""

    @property
    def encontrado(self) -> bool:
        return any(r["referencia"] != NAO_ENCONTRADO for r in self.resultados)


class Searcher:
    def __init__(self, cfg: Definicoes, store: Repositorio, project_id: str, ligacoes: Ligacoes,
                 web: LeitorWeb | None = None, progress: Progress | None = None,
                 parcial: Callable[["ItemResult"], None] | None = None):
        """parcial: recebe os resultados sem motor de um pedido, antes de o motor responder (nível LOW); a resposta final
        do mesmo pedido substitui-os."""
        self.cfg = cfg
        self.store = store
        self.pid = project_id
        self.db = store.db(project_id)
        self.lig = ligacoes
        self.web = web or ligacoes.novo_leitor(cfg)
        self.progress = progress or (lambda m: None)
        self.parcial = parcial or (lambda r: None)
        self.nivel = NIVEIS[cfg.nivel]
        self.paginas = cfg.web.paginas_por_site * self.nivel.vezes_paginas
        self._por_completar: list[tuple] = []  # (fonte, catálogo, categorias) a completar depois de responder
        self._web_aberta: PesquisaWeb | None = None

    # ------------------------------------------------------------------ o processo
    @staticmethod
    def _anotar(res: "ItemResult", dominio: str, texto: str) -> None:
        """Regista o que se fez num site, para se ver depois como se chegou ao resultado."""
        res.processo.setdefault("sites", {}).setdefault(dominio, []).append(texto)

    def _na_loja(self, res: "ItemResult", consultas: list[str], sites: list[Site], **kw) -> list[Pagina]:
        """Pesquisa da loja (web.search), registada no processo."""
        for s in sites:
            self._anotar(res, s.domain, f"Pesquisa da loja: {'; '.join(consultas)}")
        return self.web.search(consultas, progress=self.progress, sites=sites, paginas=self.paginas, **kw)

    def _processo(self, res: "ItemResult") -> None:
        """Completa o processo: o que se entendeu do pedido, os termos e os sites (os não consultados, com o motivo)."""
        p = res.processo
        so_exa = bool(res.web.get("contador")) and res.web.get("fase") != FASE_MOTOR  # a fase 3 não se fez
        p["pedido"] = res.pedido
        p["entendido"] = {**entender(res.pedido), "codigo": codigo_no_pedido(res.pedido)}
        p["termos"] = list(res.consultas)
        p["motor"] = res.motor or "sem motor"
        sites = p.setdefault("sites", {})
        e_codigo = bool(codigo_no_pedido(res.pedido))
        local = any(r.get("origem") == "local" for r in res.resultados) and not res.consultas
        for s in self.cfg.sites:
            if sites.get(s.domain):
                continue
            fonte = self.lig.fonte_para(s, self.web)
            if so_exa:
                motivo = "a Exa já deu um Igual, e o motor de busca (fase 3) só se faz sem ele"
            elif local:
                motivo = "a base local já tinha uma referência guardada que serve (confirmada na loja)"
            elif not fonte.tem_pesquisa and fonte.catalogo_de_codigos != e_codigo:
                motivo = "só se procura por " + ("palavras, não por código" if e_codigo else "código, não por palavras")
            else:
                motivo = "não foi preciso com estes termos"
            sites[s.domain] = [f"Não consultado: {motivo}."]

    # ------------------------------------------------------------------ local
    def local_candidates(self, pedido: str) -> list[dict]:
        rej = self.db.rejected_set()
        return [r for r in self.store.search_all(pedido, limit=8) if norm_ref(r["referencia"]) not in rej]

    @staticmethod
    def _comparar_local(pedido: str, h: dict):
        """Compara o pedido com o que está guardado (a descrição; o pedido com que foi guardado só confirma)."""
        return comparar(pedido, f"{h.get('descricao') or ''} {h.get('referencia') or ''}",
                        pagina=h.get("pedido_original") or "", marca=h.get("marca") or None)

    def _serve_sozinha(self, pedido: str, codigo: str | None, h: dict) -> bool:
        """Uma referência guardada responde sem ir aos sites: é o código pedido, ou é parecida e nada a contradiz."""
        if h.get("codigo"):
            return True
        if codigo or h["score"] < self.cfg.limiar_local:
            return False  # pediu um código e não é este: os sites dizem qual é
        guardado = " ".join(str(h.get(k) or "") for k in ("descricao", "marca", "referencia", "pedido_original"))
        c = self._comparar_local(pedido, h)  # só com Igual (6.2): tudo confere (os números soltos também)
        return c.cumpre and all(m[3] == CONFERE for m in c.medidas) and not palavras_em_falta(pedido, guardado)

    def _local_results(self, pedido: str, qty, hits: list[dict]) -> list[dict]:
        out = []
        for i, h in enumerate(hits[: 1 + self.cfg.max_alternativas]):
            c = self._comparar_local(pedido, h)
            # o resultado vem das características (decidir); a semelhança das palavras só ordena
            decisao = decidir(codigo_no_pedido(pedido), bool(h.get("codigo")), False, 0, False, c, "",
                              h["referencia"], f"{h.get('descricao') or ''} {h.get('referencia') or ''}")
            duvida = f"Da base local (projeto {h.get('projeto')}, semelhança {h['score']:.0%})."
            if decisao["duvida"]:
                duvida += " " + decisao["duvida"]
            out.append({
                "pedido": pedido, "quantidade": qty, "referencia": h["referencia"], "marca": h.get("marca"),
                "fornecedor": h.get("fornecedor"), "descricao": h.get("descricao"), "preco": h.get("preco"),
                "data": h.get("data") if h.get("preco") else None, "datasheet": h.get("datasheet"),
                "link": h.get("link"), "confianca": decisao["confianca"], "duvida": duvida,
                "origem": "local", "verificado": True, "motor": None, "este": bool(h.get("codigo")),
            })
            com_processo(out[-1], c, decisao)
        return ordenar(out)

    def _confirmar_na_loja(self, guardadas: list[dict], avisos: list[str]) -> list[dict]:
        """As referências guardadas que a loja ainda tem, com o preço de agora e o resultado da confirmação em "nota".
        Só sai da lista a que a loja diz que já não existe: sem rede, fica como estava guardada. Não altera a base."""
        def ler(r: dict):
            dominio = matching_domain(r.get("link") or "", self.cfg.allowed_domains)
            if not dominio:
                return None
            site = next(s for s in self.cfg.sites if s.domain == dominio)
            return self.lig.fonte_para(site, self.web).ler_produto(r["link"])

        if not guardadas:
            return []
        self.progress("A confirmar na loja o que está guardado…")
        ex = ThreadPoolExecutor(PAGINAS_EM_PARALELO)
        futuros = [ex.submit(_seguro, ler, r) for r in guardadas]
        wait(futuros, timeout=parametros.v().base_espera_s)  # 6.2
        ex.shutdown(wait=False, cancel_futures=True)
        out = []
        for r, f in zip(guardadas, futuros):
            prod = f.result() if f.done() and not f.cancelled() else None
            if prod is not None and prod.inexistente:
                aviso = f"{r['referencia']}: a página guardada já não existe em {prod.fonte}."
                if aviso not in avisos:
                    avisos.append(aviso)
                continue
            r = dict(r)
            nref = norm_ref(r["referencia"])
            if prod is None:
                r["nota"] = ("Não foi possível confirmar na loja." if r.get("link") else
                             "Sem página da loja para confirmar.")
            elif nref != norm_ref(prod.referencia or "") and not code_in_text(nref, f"{prod.nome} {prod.texto}"):
                r["nota"] = "A página da loja já não mostra esta referência: confirme no link."
            else:
                r["nota"] = "Confirmada na loja."
                antes, data = r.get("preco"), r.get("data")
                estado = comparar_preco(antes, prod.preco, prod.texto)
                if estado in ("mudou", "novo"):
                    r["preco"] = prod.preco
                if estado == "mudou":
                    r["nota"] += f" O preço mudou: estava guardado {antes} ({data})."
                    avisos.append(f"{r['referencia']}: o preço mudou de {antes} ({data}) para {prod.preco}.")
                if estado == "sem preço":
                    r["nota"] += f" A página não mostra o preço: é o de {data}." if antes else ""
                else:
                    r["data"] = today()
            out.append(r)
        return out

    def _da_base_local(self, res: ItemResult, metrica: MetricaPesquisa, hits: list[dict]) -> list[dict]:
        """Responde com as referências guardadas parecidas com o pedido, se a loja ainda as tiver (res.resultados fica
        preenchido). Devolve os hits sem as que já não existem, para a pesquisa continuar com eles."""
        codigo = codigo_no_pedido(res.pedido)
        fortes = [h for h in hits if self._serve_sozinha(res.pedido, codigo, h)]
        if any(h.get("codigo") for h in fortes):
            fortes = [h for h in fortes if h.get("codigo")]
        fortes = fortes[: 1 + self.cfg.max_alternativas]
        vivas = self._confirmar_na_loja(fortes, res.avisos)
        for h in hits[:5]:
            self._anotar(res, "base local", f"{h['referencia']} (projeto {h.get('projeto')}, semelhança {h['score']:.0%})"
                         + (": serve sozinha" if h in fortes else ""))
        if vivas:
            res.resultados = self._local_results(res.pedido, res.quantidade, vivas)
            for r, h in zip(res.resultados, vivas):
                r["duvida"] += f" {h['nota']}"
            metrica.n_fontes = len(vivas)
            res.motor = None
            res.resumo = "Encontrado na base de dados local."
        ids = {h["id"] for h in vivas}
        mortas = {h["id"] for h in fortes} - ids
        # o que contradiz o pedido (outra medida, outra cor, outra marca...) também não vai ao motor como fonte
        return [h for h in hits if h["id"] not in mortas
                and (h.get("codigo") or not self._comparar_local(res.pedido, h).diferentes)]

    # ------------------------------------------------------------------ catálogos dos sites
    @staticmethod
    def _categorias(fonte, hits: list[dict]) -> dict[str, str]:
        """Categorias dos melhores candidatos {código: nome}, pela ordem deles."""
        cats: dict[str, str] = {}
        for h in hits:
            c = h.get("cat") or fonte.categoria_de(h["url"])
            if c and (c not in cats or cats[c] == c):
                cats[c] = h.get("categoria") or c
        return dict(list(cats.items())[:CATEGORIAS_POR_PESQUISA])

    def completar_catalogo(self, parar: threading.Event) -> None:
        """Depois de mostrar os resultados, em segundo plano: completa o catálogo nas categorias das pesquisas feitas,
        para as próximas. Pára quando `parar` for ligado (ex: começou outra pesquisa)."""
        self.lig.catalogos.completar_depois(self._por_completar, parar)

    def _catalog_hits(self, fonte, cat: Catalogo, termos: str, limite: int,
                      completar: bool = True) -> list[dict]:
        """Melhores produtos do índice. Se a fonte souber listar categorias, completa o índice nas categorias deles:
        já (nível HIGH) ou depois de responder. completar=False: só consulta."""
        hits = [h for h in cat.pesquisar(termos, limite=max(limite, 10)) if h["score"] > fonte.semelhanca_minima]
        if hits and completar and fonte.tem_listagens:
            cats = self._categorias(fonte, hits)
            if not self.nivel.catalogo_antes:
                self._por_completar.append((fonte, cat, cats))
                return hits[:limite]
            try:
                if self.lig.catalogos.completar_agora(fonte, cat, cats, self.progress):
                    hits = cat.pesquisar(termos, limite=max(limite, 10))
            except Exception:  # o índice continua a servir tal como estava
                pass
        return hits[:limite]

    def _sites_com_pesquisa(self) -> list[Site]:
        """Os outros só se procuram no catálogo guardado: pedem aos programas que não usem a pesquisa deles."""
        return [s for s in self.cfg.sites if self.lig.fonte_para(s, self.web).tem_pesquisa]

    def _avisos_do_que_nao_se_procura(self, e_codigo: bool) -> list[str]:
        """Sites que não podiam encontrar este pedido, por só terem o catálogo guardado."""
        fontes = [self.lig.fonte_para(s, self.web) for s in self.cfg.sites]
        return [f"{f.dominio}: só se procura por " + ("palavras, não por código." if e_codigo else "código, não por palavras.")
                for f in fontes if not f.tem_pesquisa and f.catalogo_de_codigos != e_codigo]

    @staticmethod
    def _por_codigos(cat: Catalogo, pedido: str) -> list[dict]:
        """Produtos do catálogo cujo código vem escrito no pedido, inteiro."""
        hits = {h["url"]: h for c in codigos_em(pedido) for h in cat.por_referencia(c)}
        return list(hits.values())[:5]

    def _catalog_pages(self, pedido: str, res: "ItemResult", codigo: str | None = None, ja: set[str] | None = None,
                       limite: int | None = None, servidos: set[str] | None = None) -> list[Pagina]:
        """Páginas dos melhores produtos do catálogo de cada site (fontes para o motor). codigo: o do pedido, procura-se
        esse. ja: endereços já lidos. limite: páginas por site. servidos: recebe os domínios onde o catálogo encontrou
        alguma coisa (com código, esse código)."""
        termos = simplify_query(pedido)
        ja = ja if ja is not None else set()
        out = []
        for site in self.cfg.sites:
            fonte = self.lig.fonte_para(site, self.web)
            cat = self.lig.catalogos.abrir(fonte, self.progress, res.avisos)
            if cat is None:
                continue
            if codigo:
                hits = cat.por_codigo(codigo)
            elif fonte.catalogo_de_codigos:
                hits = self._por_codigos(cat, pedido)
            else:
                hits = self._catalog_hits(fonte, cat, termos, limite or self.paginas)
                hits = [h for h in hits if tem_o_produto_do_para(pedido, h.get("nome") or "")] or hits  # 2.15
            self._anotar(res, site.domain, f"Catálogo guardado ({codigo or termos}): "
                         + (f"{len(hits)} produto(s) parecido(s)" if hits else "nada parecido"))
            if servidos is not None and (not codigo and hits or any(
                    norm_ref(h.get("referencia") or "") == norm_ref(codigo) or h.get("codigo_loja") == codigo
                    for h in hits)):
                servidos.add(site.domain)  # com código, só se for a referência de um produto (não "S7-1200" num nome)
            urls = [h["url"] for h in hits if h["url"] not in ja][: limite or len(hits)]
            ja.update(urls)
            for url, p in zip(urls, self.web.ler_paginas(urls, self.progress)):
                if not p.erro:
                    out.append(fonte.afinar(p))
                elif p.erro in ("HTTP 404", "HTTP 410"):
                    cat.marcar_inexistente(url)
        return out

    # ------------------------------------------------------------------ uma pesquisa
    def _registada(self, pedido: str, fazer: Callable[[MetricaPesquisa], ItemResult],
                   opcoes: bool = True, quantidade: float | None = None) -> ItemResult:
        """Faz a pesquisa e regista o resumo dela, mesmo que falhe. 6.8: primeiro a Exa (fase 1, MRO, e, se não chegar,
        fase 2, sem MRO); o motor de busca (fazer: a base, as lojas e o motor) é a fase 3, só sem um Igual da Exa.
        opcoes: falso na comparação de motores, que compara só o motor de busca."""
        metricas = self.lig.metricas
        with self.lig.catalogos.em_pesquisa(), metricas.em_pesquisa() as pid:  # o varrimento de fundo espera
            m = MetricaPesquisa(id=pid, nivel=self.nivel.id, material=pedido, resultado="erro")
            t0 = time.perf_counter()
            try:
                web = self._fases_da_exa(pedido, quantidade) if opcoes else None
                if web is not None and quando_chamar(web.resultados) == NAO:
                    res = web  # a Exa deu um Igual: a fase 3 não se faz
                    res.processo.setdefault("exa", []).append(
                        f"{nome_da_fase(FASE_MOTOR)}: não feita, porque a Exa já deu um Igual.")
                else:
                    self.progress(f"{nome_da_fase(FASE_MOTOR)}: {pedido}")
                    res = fazer(m)
                    self._rejeitadas_noutros(res)
                    self._confirmar_nas_fichas(res)
                    if opcoes:
                        self._juntar_opcoes(res)
                    for r in res.resultados:
                        r.setdefault("seccao", MOTOR_DE_BUSCA)
                    if web is not None:
                        self._juntar_fases(res, web)
                    elif opcoes and not self.pesquisa_web().ligada() and quando_chamar(res.resultados) != NAO \
                            and not res.erro:  # sem resultado bom: diz onde se liga a pesquisa na Web
                        res.exa_desligada = sem_resultado_bom(res.pedido)
                res.resultados = ordenar(res.resultados)
                self._processo(res)
                if not res.encontrado:
                    res.avisos += self._avisos_do_que_nao_se_procura(bool(codigo_no_pedido(pedido)))
                if not res.erro and res.resultados:
                    m.resultado = res.resultados[0]["confianca"]
                m.custo_usd = res.custo_usd
                return res
            finally:
                m.tempo_total_s = time.perf_counter() - t0
                metricas.pesquisa(m)

    def _rejeitadas_noutros(self, res: ItemResult) -> None:
        """O que foi rejeitado noutro projeto ainda pode servir neste: aparece, mas no fim e com a nota. (As rejeitadas
        neste projeto nunca chegam aqui.)"""
        outros = self.store.rejected_elsewhere(self.pid)
        if not outros:
            return
        daqui = {norm_ref(r["referencia"]) for r in self.db.references()}  # validadas aqui: já se decidiu que servem
        antes, depois = [], []
        for r in res.resultados:
            nref = norm_ref(r["referencia"])
            if nref not in outros or nref in daqui:
                antes.append(r)
                continue
            nomes = outros[nref]
            r["duvida"] = " ".join(x for x in (
                f"Rejeitada {'no projeto' if len(nomes) == 1 else 'nos projetos'} {', '.join(nomes)}.", r["duvida"]) if x)
            # se o pedido é o próprio código, continua a ser a resposta certa: só leva a nota
            (antes if code_in_text(nref, res.pedido) else depois).append(r)
        for r in depois:  # no fim de tudo (10.2), com o resultado que tinham
            r["rejeitada_noutro"] = True
            r["porque"] = f"Rejeitada noutro projeto. {r.get('porque') or ''}".strip()
        res.resultados = ordenar(antes + depois)

    # ------------------------------------------------------------------ fichas técnicas
    def _confirmar_nas_fichas(self, res: ItemResult, so_da_web: bool = False) -> None:
        """Nos resultados (não nas opções) com medidas por confirmar e ficha técnica: lê a ficha e confirma nela o que
        puder (dominio/fichas.py). Uma ficha que falha não estraga as outras nem a resposta: fica a nota no processo.
        As fichas das páginas de fabricantes (pesquisa na Web) leem-se com o leitor desses sites. so_da_web: só essas."""
        linhas = [r for r in res.resultados if not r.get("opcao") and r.get("confianca") not in (NAO_ENCONTRADO, NAO_SERVE)
                  and r.get("datasheet")
                  and any(m[3] == POR_CONFIRMAR for m in r.get("medidas") or [])
                  and (not so_da_web or r.get("origem") == "exa")]
        if not linhas:
            return

        def ler(r: dict):
            if r.get("origem") == "exa":
                return self.pesquisa_web().ler_ficha(r["datasheet"])
            dominio = matching_domain(r["datasheet"], self.cfg.allowed_domains)
            site = next((s for s in self.cfg.sites if s.domain == dominio), None) if dominio else None
            return self.lig.fonte_para(site, self.web).ler_ficha(r["datasheet"]) if site else None

        self.progress("A ler as fichas técnicas…")
        ex = ThreadPoolExecutor(PAGINAS_EM_PARALELO)
        futuros = [ex.submit(_seguro, ler, r) for r in linhas]
        wait(futuros, timeout=parametros.v().ficha_espera_s)  # 3.23
        ex.shutdown(wait=False, cancel_futures=True)
        notas = res.processo.setdefault("fichas", [])
        for r, f in zip(linhas, futuros):
            ficha = f.result() if f.done() and not f.cancelled() else None
            ref = r.get("referencia") or ""
            if ficha is None or ficha.erro:
                motivo = ficha.erro if ficha is not None else (f"fora dos sites permitidos, ou mais de "
                                                               f"{parametros.v().ficha_espera_s:g} s à espera")
                notas.append(f"{ref}: ficha técnica não lida ({motivo}).")
                continue
            na_ficha = confirmar_na_ficha(res.pedido, r.get("descricao") or "", ref, ficha.paginas)
            aplicar_ficha(r, na_ficha)
            confirmadas = sum(a.estado == CONFERE for a in na_ficha.achados.values())
            varios = sum(a.varios for a in na_ficha.achados.values())
            outro = len(na_ficha.achados) - confirmadas - varios
            notas.append(f"{ref}: ficha técnica lida ({len(ficha.paginas)} pág.). " + (
                na_ficha.aviso or f"{confirmadas} medida(s) confirmada(s), {outro} com outro valor na ficha"
                + (f", {varios} com vários valores conforme a tensão." if varios else ".")))

    # ------------------------------------------------------------------ todas as opções
    def _juntar_opcoes(self, res: ItemResult) -> None:
        """Todas as opções: os produtos do catálogo completo de cada site que correspondem ao pedido, a seguir à resposta
        e antes das alternativas (que são diferentes do pedido). Um pedido com código já tem a resposta: não leva."""
        if res.erro or codigo_no_pedido(res.pedido):
            return
        t0 = time.perf_counter()
        self.progress("A juntar todas as opções dos sites…")
        ja = {norm_ref(r["referencia"]) for r in res.resultados if r["referencia"] != NAO_ENCONTRADO}
        links = {r.get("link") for r in res.resultados if r.get("link")}
        rejeitadas = self.db.rejected_set()
        achadas: list[tuple] = []
        escondidas = 0  # as que correspondem mas não se mostram (para além do limite)
        for site in self.cfg.sites:
            fonte = self.lig.fonte_para(site, self.web)
            if fonte.catalogo_de_codigos:
                continue
            try:
                cat = self.lig.catalogos.abrir(fonte, self.progress, res.avisos)
                hits, n = cat.opcoes(res.pedido, MAX_OPCOES) if cat is not None else ([], 0)
            except Exception:  # um catálogo com problemas não estraga a resposta
                log.warning("opções de %s", site.domain, exc_info=True)
                continue
            escondidas += n - len(hits)
            hits = [h for h in hits if h["score"] > fonte.semelhanca_minima]
            self._anotar(res, site.domain, f"Todas as opções no catálogo guardado: {len(hits)} produto(s)")
            for i, h in enumerate(hits):
                ref = h.get("referencia") or ""
                if h["url"] in links or (ref and (norm_ref(ref) in ja or norm_ref(ref) in rejeitadas)):
                    continue
                if ref:
                    ja.add(norm_ref(ref))
                achadas.append(((-round(h["score"], 2), not ref, i), site.domain, h, ref))
        achadas.sort(key=lambda x: x[0])
        tipo = tipo_do_pedido(res.pedido)
        sem_tipo: list[tuple] = []
        if tipo is not None:  # o tipo de material: os de outro tipo escondem-se, os que não o dizem vão para o fim
            classe = {id(a): self._classe_da_opcao(tipo, a[2]) for a in achadas}
            res.escondidas = [self._opcao(res, d, h, ref, f" Escondida: o nome diz que não é {um(tipo.nome)}.")
                              for a in achadas if classe[id(a)] == "outro" for _, d, h, ref in [a]]
            sem_tipo = [a for a in achadas if classe[id(a)] == "?"]
            achadas = [a for a in achadas if classe[id(a)] == "mesmo"] + sem_tipo
        escondidas += max(0, len(achadas) - MAX_OPCOES)
        vistas = achadas[:MAX_OPCOES]
        nota_tipo = f" O nome não diz se é {um(tipo.nome)}: confirme no link." if tipo else ""
        opcoes = [self._opcao(res, d, h, ref, nota_tipo if a in sem_tipo else "")
                  for a in vistas for _, d, h, ref in [a]]
        if res.escondidas:
            texto = f"{len(res.escondidas)} {'opção' if len(res.escondidas) == 1 else 'opções'} de outro tipo " \
                    f"{'escondida' if len(res.escondidas) == 1 else 'escondidas'}"
            res.processo["opcoes_escondidas"] = [f"{texto}, porque o nome diz outro material: "
                                                 + ", ".join((r["descricao"] or r["link"])[:60] for r in res.escondidas[:6])
                                                 + (", ..." if len(res.escondidas) > 6 else "")]
        if not opcoes:
            return
        total = len(opcoes) + escondidas
        res.n_opcoes += total  # as da pesquisa na Web já lá estão
        if escondidas:
            res.avisos.append(f"Há {total} produtos nos sites que correspondem a \"{res.pedido}\": mostram-se os "
                              f"{len(opcoes)} mais parecidos. Acrescente ao pedido uma medida, a marca ou o tipo para afinar.")
        achados = [r for r in res.resultados if r["referencia"] != NAO_ENCONTRADO]  # um "não encontrado" deixa de o ser
        n_sem_tipo = sum(1 for a in vistas if a in sem_tipo)
        for r in opcoes[len(opcoes) - n_sem_tipo:]:
            r["sem_tipo"] = True  # as que não dizem o tipo: no fim do grupo
        res.resultados = ordenar(achados + opcoes)
        res.tempo_total_s = round(res.tempo_total_s + time.perf_counter() - t0, 2)

    @staticmethod
    def _opcao(res: ItemResult, dominio: str, h: dict, ref: str, nota: str = "") -> dict:
        """Uma linha de opção, de um produto do catálogo guardado do site."""
        return {
            "pedido": res.pedido, "quantidade": res.quantidade, "referencia": ref, "marca": h.get("marca") or None,
            "fornecedor": dominio, "descricao": (h.get("nome") or "")[:160] or None, "preco": None, "data": None,
            "datasheet": None, "link": h["url"], "confianca": FALTA_CONFIRMAR, "opcao": True, "origem": "catalogo",
            "verificado": True, "motor": None, "porque": "Falta confirmar: produto do catálogo guardado do site que corresponde às palavras do pedido. "
            "Não foi comparado medida a medida com a página: confirme no link." + nota, "duvida": None if ref else
            "A loja ainda não mostrou a referência: clique duas vezes na linha para a ler na página.",
        }

    @staticmethod
    def _classe_da_opcao(tipo, h: dict) -> str:
        """"mesmo": o nome diz que é do tipo pedido; "outro": diz que é de outro tipo (ou o que faz dele outra coisa,
        ex: "fechadura" num cilindro); "?": não diz o tipo."""
        nome, marca = h.get("nome") or "", h.get("marca")
        do_produto = tipo_do_produto(nome, marca)
        if do_produto is not None:  # um subtipo é do tipo geral; o tipo geral, a quem pede um subtipo, fica por saber
            return do_mesmo_tipo(tipo, do_produto)
        if not e_do_tipo(tipo, nome, "", marca) and tipo.nao and \
                tipo.nao.search(" ".join(sem_acentos(f"{marca or ''} {nome}").split())):
            return "outro"
        return "?"

    # ------------------------------------------------------------------ pesquisa na Web (Exa)
    def pesquisa_web(self) -> PesquisaWeb:
        if self._web_aberta is None:
            self._web_aberta = PesquisaWeb(self.cfg, self.lig, self.progress)
        return self._web_aberta

    def fechar(self) -> None:
        """Fecha o leitor das páginas de fabricantes (o das lojas é partilhado: fecha-o quem o criou)."""
        if self._web_aberta is not None:
            self._web_aberta.fechar()

    def _fases_da_exa(self, pedido: str, quantidade: float | None) -> ItemResult | None:
        """6.8: as fases 1 (MRO) e 2 (sem MRO), antes do motor de busca. None: a Exa está desligada."""
        if not self.pesquisa_web().ligada():
            return None
        res = ItemResult(pedido=pedido, quantidade=quantidade, motor=None, modelo="")
        self._na_web(res)
        return res

    def _juntar_fases(self, res: ItemResult, web: ItemResult) -> None:
        """6.8: junta ao motor de busca (fase 3) o que a Exa deu antes. Um "não encontrado" deixa de o ser; a mesma
        referência (ou o mesmo link) fica uma vez, na fase que a encontrou primeiro, salvo se o motor de busca a dá
        Igual (da base, por exemplo)."""
        iguais = {norm_ref(r["referencia"]) for r in res.resultados
                  if r.get("referencia") and r["referencia"] != NAO_ENCONTRADO and nivel(r.get("confianca")) == IGUAL}
        exa = [r for r in web.resultados if r["referencia"] != NAO_ENCONTRADO
               and not (r.get("referencia") and norm_ref(r["referencia"]) in iguais)]
        refs = {norm_ref(r["referencia"]) for r in exa if r.get("referencia")}
        links = {r["link"] for r in exa if r.get("link")}
        fica = [r for r in res.resultados if not (exa and r["referencia"] == NAO_ENCONTRADO)
                and not (r.get("referencia") and r["referencia"] != NAO_ENCONTRADO and norm_ref(r["referencia"]) in refs)
                and not (r.get("link") and r["link"] in links)]
        res.resultados = exa + fica
        res.n_opcoes += sum(1 for r in exa if r.get("opcao"))
        res.avisos += [a for a in web.avisos if a not in res.avisos]
        if "exa" in web.processo:
            res.processo["exa"] = web.processo["exa"]
        res.web = {**web.web, "fase": FASE_MOTOR} if web.web.get("contador") else dict(web.web)
        if res.erro and exa:
            res.avisos.append(f"O motor falhou: {res.erro.rstrip('. ')}. Os resultados de \"{res.pedido}\" vieram da "
                              "pesquisa na Web, sem motor: confirme-os no link.")
            res.erro, res.motor, res.modelo = None, None, ""

    def _na_web(self, res: ItemResult) -> None:
        """A pesquisa na Web sobre o que res já tem: nada, se já há um Igual; só "a confirmar": não se gasta sozinha, fica
        o botão. Pedido vago: não se gasta, diz-se o que falta e fica o botão "Procurar em MRO". Na pesquisa, res chega
        vazio: a Exa é a fase 1 (6.8)."""
        web = self.pesquisa_web()
        decisao = quando_chamar(res.resultados)
        if not web.ligada():  # o motor ter falhado não impede: a Web não depende dele
            if decisao != NAO and not res.erro:  # sem resultado bom: diz onde se liga a pesquisa na Web
                res.exa_desligada = sem_resultado_bom(res.pedido)
            return
        if decisao == NAO:
            return
        if decisao == BOTAO:
            res.web = {"botao": PROCURAR_TAMBEM, "mensagem": mensagem_a_confirmar()}
            return
        falta = o_que_falta(res.pedido)
        if falta is not None and falta.falta:
            res.web = {"botao": PESQUISAR_NA_MESMA, "mensagem": mensagem_do_vago(falta.falta, falta.convem)}
            res.processo["exa"] = [res.web["mensagem"]]
            return
        w = web.procurar(res.pedido, res.quantidade, self._ja(res.resultados), self.db.rejected_set(),
                         self.cfg.max_alternativas)
        self._juntar_da_web(res, w)
        self._botao_dos_extras(res, w)
        if res.erro and (w.linhas or w.opcoes):
            res.avisos.append(f"O motor falhou: {res.erro.rstrip('. ')}. Os resultados de \"{res.pedido}\" vieram da "
                              "pesquisa na Web, sem motor: confirme-os no link.")
            res.erro, res.motor, res.modelo = None, None, ""
        self._confirmar_nas_fichas(res, so_da_web=True)

    @staticmethod
    def _ja(linhas: list[dict]) -> set[str]:
        return {norm_ref(r["referencia"]) for r in linhas if r.get("referencia") and r["referencia"] != NAO_ENCONTRADO}

    @staticmethod
    def _juntar_da_web(res: ItemResult, w: ResultadoWeb) -> None:
        """Os resultados da Web com nível juntam-se aos das lojas, pela ordem dos níveis; as opções da Web vão a seguir.
        Um "não encontrado" deixa de o ser."""
        res.avisos += [a for a in w.avisos if a not in res.avisos]
        res.processo["exa"] = w.processo + [w.contador]
        res.web = {"contador": w.contador, "fase": w.fase}
        if not (w.linhas or w.opcoes):
            return
        antes = [r for r in res.resultados if r["referencia"] != NAO_ENCONTRADO]
        res.resultados = ordenar(antes + w.linhas + w.opcoes)  # a ordem da secção 5
        res.n_opcoes += len(w.opcoes)

    def _botao_dos_extras(self, res: ItemResult, w: ResultadoWeb) -> None:
        """6.8: a fase 1 (MRO) fez-se sem dar um Igual, a 2 não se fez e há sites extra: fica o botão para a fase 2."""
        if w.faltam_extras:
            res.web.update(botao=PROCURAR_NOS_EXTRA, so_fase=FASE_SEM_MRO,
                           mensagem=mensagem_dos_extras(self.pesquisa_web().extras, bool(w.linhas or w.opcoes)))

    def procurar_na_web(self, pedido: str, quantidade: float | None = None, ja: set[str] | None = None,
                        fase: int | None = None) -> ItemResult:
        """Os botões "Procurar em MRO" e "Procurar sem MRO": a pesquisa na Web deste pedido, já. ja: as
        referências (normalizadas) que já estão na tabela para este pedido, para não se repetirem. Sem nada encontrado,
        não há linhas (o "não encontrado" das lojas já está na tabela). fase: só essa."""
        t0 = time.perf_counter()
        res = ItemResult(pedido=pedido, quantidade=quantidade, motor=None, modelo="", web={"na_web": True})
        web = self.pesquisa_web()
        if not web.ligada():
            res.avisos.append(DESLIGADA)
            return res
        w = web.procurar(pedido, quantidade, ja or set(), self.db.rejected_set(), self.cfg.max_alternativas,
                         fase)
        res.resultados = ordenar(w.linhas + w.opcoes)
        res.n_opcoes = len(w.opcoes)
        res.avisos = list(w.avisos)
        res.web = {"na_web": True, "contador": w.contador, "fase": w.fase}
        self._botao_dos_extras(res, w)
        res.processo = {"pedido": pedido, "entendido": {**entender(pedido), "codigo": codigo_no_pedido(pedido)},
                        "termos": [pedido], "motor": "sem motor", "exa": w.processo + [w.contador]}
        self._confirmar_nas_fichas(res, so_da_web=True)
        res.tempo_total_s = round(time.perf_counter() - t0, 2)
        return res

    def ler_opcoes(self, linhas: list[dict]) -> list[dict]:
        """Lê na página da loja a referência (e marca, preço, ficha) das opções que ainda não a têm; altera as linhas
        recebidas. Uma página que já não existe sai do catálogo e a linha diz isso. Devolve as linhas lidas."""
        lidas = [r for r in linhas if not r.get("referencia") and r.get("link")][:LER_DE_UMA_VEZ]

        def ler(r: dict):
            dominio = matching_domain(r["link"], self.cfg.allowed_domains)
            site = next((s for s in self.cfg.sites if s.domain == dominio), None)
            if site is None:
                return None, None
            fonte = self.lig.fonte_para(site, self.web)
            return fonte, fonte.ler_produto(r["link"])

        self.progress(f"A ler {len(lidas)} página(s) de produto…")
        with ThreadPoolExecutor(PAGINAS_EM_PARALELO) as ex:
            lidos = list(ex.map(lambda r: _seguro(ler, r) or (None, None), lidas))
        for r, (fonte, prod) in zip(lidas, lidos):
            if prod is not None and prod.inexistente:
                cat = self.lig.catalogos.abrir(fonte, self.progress, [])
                if cat is not None:
                    cat.marcar_inexistente(r["link"])
                r["duvida"] = "Este produto já não existe na loja."
            elif prod is None or not prod.referencia:
                r["duvida"] = "A página não mostra a referência: confirme no link."
            else:
                r["referencia"] = as_written(prod.referencia, prod.nome or r.get("descricao") or "")
                r["marca"] = prod.marca or r.get("marca")
                r["descricao"] = (prod.nome or r.get("descricao") or "")[:160] or None
                r["preco"], r["data"] = prod.preco, today() if prod.preco else None
                r["datasheet"] = prod.datasheet
                r["duvida"] = "Referência lida na página da loja." + (f" Estado: {prod.estado}." if prod.estado else "")
                if prod.marca:
                    cat = self.lig.catalogos.abrir(fonte, self.progress, [])
                    if cat is not None:
                        cat.aprender_marca(r["link"], prod.marca)
        return lidas

    def search_without_engine(self, pedido: str, quantidade: float | None = None,
                              force_web: bool = False) -> ItemResult:
        return self._registada(pedido, lambda m: self._sem_motor(m, pedido, quantidade, force_web), quantidade=quantidade)

    def _sem_motor(self, metrica: MetricaPesquisa, pedido: str, quantidade: float | None,
                   force_web: bool, completar: bool = True) -> ItemResult:
        """Sem motor (nenhum configurado, ou falhou): base local e depois os sites, lendo as referências tal como as
        lojas as escrevem nas páginas de produto ("Ref. fabricante", schema.org). Não adivinha nada.
        completar: ver _catalog_hits."""
        t0 = time.perf_counter()
        res = ItemResult(pedido=pedido, quantidade=quantidade, motor=None, modelo="")
        self.progress(f"Base local: {pedido}")
        if not force_web:
            self._da_base_local(res, metrica, self.local_candidates(pedido))
        if res.resultados:
            res.tempo_total_s = round(time.perf_counter() - t0, 2)
            return res
        termos = simplify_query(pedido)  # "disjuntor de um polo de 16 amperes" -> "disjuntor 1P 16A"
        codigo = codigo_no_pedido(pedido)
        res.consultas = [codigo or termos]
        cands, n_pag = self._procurar_sem_motor(pedido, termos, codigo, quantidade, res, completar)
        ncod = norm_ref(codigo or "")
        e_referencia = any(c["_este"] or norm_ref(c["referencia"]).startswith(ncod) for c in cands)
        if codigo and not e_referencia and set(terms(pedido)) - set(terms(codigo)):
            # não é a referência de nenhum produto (ex: "S7-1200" é uma gama): o resto do pedido diz o que é
            res.avisos.append(f"Nenhum produto tem {codigo} como referência: procurou-se também pelas palavras do "
                              "pedido." if cands else
                              f"Nenhum site mostra o código {codigo}: procurou-se pelas palavras do pedido.")
            res.consultas.append(termos)
            mais, n = self._procurar_sem_motor(pedido, termos, None, quantidade, res, completar)
            cands, n_pag = mais or cands, n_pag + n  # os do "código" só valiam por o terem no nome
        res.n_paginas = metrica.n_fontes = n_pag
        fora: list[str] = []
        motivos: list[str] = []  # 7.6: os que dizem o tipo e nada do que o pedido pede
        res.resultados = rank_candidates(cands, pedido, self.cfg.max_alternativas, self.db.rejected_set(), fora=fora,
                                         motivos=motivos)
        for r in res.resultados:
            r["pedido"] = pedido
        if fora:
            tipo = tipo_do_pedido(pedido)
            res.processo["sem_motor"] = [f"Tirados por não serem {um(tipo.nome) if tipo else 'do material pedido'}: "
                                         f"{', '.join(fora[:6])}{', ...' if len(fora) > 6 else ''}."]
            res.processo["sem_motor"] += [f"{m}; não se mostra." for m in motivos]
        if not res.resultados:
            tipo = tipo_do_pedido(pedido)
            motivo = (f"Os produtos encontrados não são do material pedido{f' ({tipo.nome})' if tipo else ''}." if fora
                      else "As páginas encontradas não mostram a referência do fabricante." if n_pag else
                      "Sem resultados nos sites permitidos.")
            res.resultados = [not_found(pedido, quantidade, motivo, None)]
        res.tempo_total_s = round(time.perf_counter() - t0, 2)
        return res

    def _procurar_sem_motor(self, pedido: str, termos: str, codigo: str | None, quantidade: float | None,
                            res: "ItemResult", completar: bool) -> tuple[list[dict], int]:
        """Candidatos lidos das páginas de produto dos sites, e quantas páginas se leram. codigo: procura-se esse
        (catálogo e pesquisa da loja); sem código, as palavras no catálogo, e na loja só onde o catálogo não ajuda."""
        cands, sites_web, n_pag = [], [], 0
        e_codigo = bool(codigo)
        for site in self.cfg.sites:
            fonte = self.lig.fonte_para(site, self.web)
            cat = self.lig.catalogos.abrir(fonte, self.progress, res.avisos)
            if fonte.catalogo_de_codigos:
                hits = self._por_codigos(cat, pedido) if cat is not None else []
            elif e_codigo:  # códigos: o catálogo só ajuda se já conhecer este código; a loja pesquisa na mesma
                if fonte.tem_pesquisa:
                    sites_web.append(site)
                hits = cat.por_codigo(codigo) if cat is not None else []
            elif cat is None:
                if fonte.tem_pesquisa:
                    sites_web.append(site)
                continue
            else:
                hits = self._catalog_hits(fonte, cat, termos, self.paginas + 2, completar)
                # 2.15: os que dizem o produto do "para" no nome; se nenhum diz, a página é que o pode dizer
                hits = [h for h in hits if tem_o_produto_do_para(pedido, h.get("nome") or "")] or hits
                if not hits and fonte.tem_pesquisa:  # a pesquisa da loja é fraca com palavras, mas é o que resta
                    sites_web.append(site)
            marcas_pedidas = cat.marcas_em(termos) if cat is not None else []
            if cat is not None:
                self._anotar(res, site.domain, f"Catálogo guardado ({codigo or termos}): "
                             + (f"{len(hits)} produto(s) parecido(s)" if hits else "nada parecido"))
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
                    if fonte.tem_listagens and len(code_norm(lista)) > len(code_norm(ref)) and code_norm(lista).startswith(code_norm(ref)):
                        ref = lista  # a página cortou a referência (ex: numa vírgula); a listagem tem-na toda
                    datasheet, preco = prod.datasheet, prod.preco
                    if prod.ref_da_ficha:
                        nota += ", referência lida na ficha técnica"
                elif h.get("referencia") and fonte.tem_listagens:  # a página não abriu ou não mostra: vale a listagem da loja
                    nome, ref, marca, link = h["nome"], h["referencia"], h.get("marca"), h["url"]
                    datasheet = prod.datasheet if prod else None
                    preco = prod.preco if prod else None
                    nota += ", referência da listagem da loja"
                else:
                    continue
                score = h["score"]
                este = e_codigo and (norm_ref(ref) == norm_ref(codigo) or h.get("codigo_loja") == codigo)
                if prod and prod.marca and not h.get("marca"):
                    cat.aprender_marca(h["url"], prod.marca)  # da próxima vez já se sabe a marca
                if marcas_pedidas and marca and chave_marca(marca) not in marcas_pedidas and not e_codigo:
                    score *= PENAL_OUTRA_MARCA  # pediu outra marca: fica como alternativa
                    nota += f", marca {marca} (diferente da pedida)"
                cands.append(candidate(termos, quantidade, as_written(ref, nome), marca or None, site.domain,
                                       nome, link, datasheet, preco, score, nota=nota,
                                       estado=prod.estado if prod else "", e_este=este,
                                       texto=(prod.texto_produto or "") if prod else "", lida=prod is not None))
        if sites_web:
            pages = self._na_loja(res, [codigo or termos], sites_web, pedido=codigo or termos)
            n_pag += len(pages)
            res.avisos += [a for a in self.web.avisos if a not in res.avisos]
            cands += self.lig.candidatos_das_paginas(pages, codigo or termos, quantidade)
        return cands, n_pag

    def _termos(self, pedido: str, call, ex: ThreadPoolExecutor, res: "ItemResult", primeira: str | None = None,
                adiantar: list[Site] | None = None) -> list[str]:
        """Termos a pesquisar nos sites: primeira (por omissão o pedido) e, conforme o nível, os que o motor propõe.
        adiantar: sites onde a primeira já se pesquisa enquanto o motor pensa."""
        consultas = [primeira or forte_primeiro(pedido)]  # 2.15: o modelo do pedido à frente

        def juntar(q) -> None:
            q = " ".join(str(q).split())[:80]
            if q and not looks_like_code(q) and not tem_o_produto_do_para(pedido, q):
                return  # 2.15: um termo do motor sem o modelo do pedido ("caixa preta") traz outros produtos
            if q and q.lower() not in [c.lower() for c in consultas]:
                consultas.append(q)

        if not self.nivel.termos_do_motor:
            juntar(simplify_query(pedido))
            return consultas
        sites = self._sites_com_pesquisa() if adiantar is None else adiantar
        # a primeira pesquisa-se sempre: não espera pelo motor
        for s in sites:
            self._anotar(res, s.domain, f"Pesquisa da loja: {consultas[0]}")
        adiantado = ex.submit(self.web.adiantar, consultas[0], sites) if sites else None
        try:
            self.progress("A preparar termos de pesquisa…")
            for q in call(self.lig.prompts.system(), self.lig.prompts.render("consultas", pedido=pedido), QUERIES_SCHEMA,
                          simples=True).get("consultas", []):
                juntar(q)
        except LLMError as e:
            if not isinstance(e, MotorSobrecarregado):  # a sobrecarga tem o seu aviso, no fim
                res.avisos.append(f"Termos de pesquisa: {e}")
            juntar(simplify_query(pedido))  # sem os termos do motor, pelo menos as palavras como as lojas escrevem
        if adiantado is not None:
            adiantado.exception()  # espera que acabe, para não pedir a mesma página duas vezes
        return consultas[:1 + parametros.v().motor_termos]  # o pedido e os termos do motor (6.5)

    def search_item(self, engine: Motor, pedido: str, quantidade: float | None = None,
                    force_web: bool = False, recuperar: bool = True, opcoes: bool = True) -> ItemResult:
        """recuperar: se o motor falhar, dá os resultados que se leem das páginas sem ele. opcoes: juntar todas as
        opções dos sites (não na comparação de motores, que compara só as respostas)."""
        return self._registada(pedido, lambda m: self._com_motor(m, engine, pedido, quantidade, force_web, recuperar),
                               opcoes, quantidade)

    def _com_motor(self, metrica: MetricaPesquisa, engine: Motor, pedido: str, quantidade: float | None,
                   force_web: bool, recuperar: bool) -> ItemResult:
        if recuperar and PAUSA.ativa():  # sobrecarregado há pouco: nem se tenta, para não esperar por ele outra vez
            res = self._sem_motor(metrica, pedido, quantidade, force_web)
            res.motor_pausado = True
            res.avisos.insert(0, mensagem_da_pausa())
            return res
        t0 = time.perf_counter()
        res = ItemResult(pedido=pedido, quantidade=quantidade, motor=engine.motor, modelo=engine.primary.modelo)
        self.progress(f"Base local: {pedido}")
        hits = self.local_candidates(pedido)
        if not force_web:
            hits = self._da_base_local(res, metrica, hits)
        if res.resultados:
            res.tempo_total_s = round(time.perf_counter() - t0, 2)
            return res

        costs: list[float] = []

        def call(system: str, user: str, schema: dict, simples: bool = False):
            if recuperar and PAUSA.ativa():  # desistiu-se dele noutro pedido desta pesquisa: não se espera outra vez
                raise MotorSobrecarregado(mensagem_da_pausa())
            metrica.modelo, inicio = engine.primary.modelo, time.perf_counter()
            try:
                if fim_motor is None:
                    r = engine.complete_json(system, user, schema, simples=simples)
                else:  # LOW: o tempo que sobra dos 15 s
                    r = _no_tempo(lambda: engine.complete_json(system, user, schema, simples=simples),
                                  fim_motor - time.monotonic())
            except MotorSobrecarregado:
                if recuperar:  # na comparação de motores não: compara-se o que cada um faz
                    PAUSA.pausar()
                    res.motor_pausado = True
                raise
            finally:
                metrica.tempo_motor_s += time.perf_counter() - inicio
            metrica.modelo, metrica.fallback = r.modelo, metrica.fallback or r.fallback
            metrica.tokens_in = (metrica.tokens_in or 0) + r.tokens_in
            metrica.tokens_out = (metrica.tokens_out or 0) + r.tokens_out
            res.tempo_llm_s += r.tempo_s
            res.modelo, res.motor = r.modelo, r.motor
            if r.custo_usd is not None:
                costs.append(r.custo_usd)
            if r.aviso:
                res.avisos.append(r.aviso)
            return r.data

        # LOW: os resultados sem motor mostram-se já; o motor tem depois, no total, motor_total_s para os melhorar
        previa = None
        total_s = self.nivel.motor_total_s if recuperar else None
        if total_s:
            self.progress(f"A ler as páginas sem motor: {pedido}")
            try:
                previa = self._sem_motor(metrica, pedido, quantidade, force_web=True, completar=False)
            except Exception:  # sem a prévia, segue-se como nos outros níveis
                log.error("resultados sem motor (LOW)", exc_info=True)
            if previa is not None and previa.encontrado:
                self.parcial(previa)
                self.progress(f"Resultados sem motor à vista; o motor tem até {total_s:g} s para os melhorar…")
        fim_motor = None if not total_s else time.monotonic() + total_s

        codigo = codigo_no_pedido(pedido)
        lidos: set[str] = set()
        servidos: set[str] = set()  # sites cujo catálogo tem o que se pede
        com_pesquisa = self._sites_com_pesquisa()
        with ThreadPoolExecutor(2) as ex:  # o catálogo só depende do pedido: lê-se enquanto se trata do resto
            do_catalogo = ex.submit(self._catalog_pages, pedido, res, codigo, lidos, None, servidos)
            if codigo:
                do_cat = do_catalogo.result()
                if servidos:
                    res.consultas = [codigo]  # o catálogo já conhece o código: chega pesquisá-lo na loja
                else:
                    res.consultas = self._termos(pedido, call, ex, res, codigo, com_pesquisa)
                pages = self._na_loja(res, res.consultas, com_pesquisa, pedido=codigo)
            else:
                # nos sites sem catálogo, o pedido já se pesquisa na loja enquanto o motor pensa
                sem_lista = [s for s in com_pesquisa if not self.lig.fonte_para(s, self.web).tem_catalogo]
                res.consultas = self._termos(pedido, call, ex, res, adiantar=sem_lista)
                do_cat = do_catalogo.result()
                # a pesquisa das lojas é fraca com palavras: só os códigos que o motor propôs, e as palavras só nos sites
                # cujo catálogo não tem nada
                codigos = [q for q in res.consultas if looks_like_code(q)]
                palavras = [q for q in res.consultas if not looks_like_code(q)]
                sem_cat = [s for s in com_pesquisa if s.domain not in servidos]
                com_cat = [s for s in com_pesquisa if s.domain in servidos]
                pages = []
                if sem_cat:
                    pages += self._na_loja(res, res.consultas, sem_cat, pedido=pedido)
                    avisos = list(self.web.avisos)
                else:
                    avisos = []
                if codigos and com_cat:
                    pages += self._na_loja(res, codigos, com_cat, pedido=pedido)
                    avisos += self.web.avisos
                self.web.avisos = avisos
                for q in palavras[1:]:  # os outros termos do motor, no catálogo
                    do_cat += self._catalog_pages(q, res, None, lidos, max(1, self.paginas // 2))
            vistas = {p.url for p in pages}
            pages += [p for p in do_cat if p.url not in vistas]
        res.n_paginas = len(pages)
        res.avisos += [a for a in self.web.avisos if a not in res.avisos]
        sources = self._build_sources(hits, pages, pedido)
        metrica.n_fontes = len(sources)
        if not sources:
            res.resultados = [not_found(pedido, quantidade, "Sem resultados nos sites permitidos.", engine.motor)]
            res.tempo_total_s = round(time.perf_counter() - t0, 2)
            res.custo_usd = round(sum(costs), 6) if costs else None
            return res

        try:
            self.progress("A analisar resultados…")
            user = self.lig.prompts.render(
                "extracao", pedido=pedido, quantidade=quantidade if quantidade is not None else "não indicada",
                data=today(), fontes="\n\n".join(f"[{i}] {s['bloco']}" for i, s in enumerate(sources, 1)))
            data = call(self.lig.prompts.system(), user, EXTRACTION_SCHEMA)
            res.resumo = str(data.get("resumo") or "")[:300]
            res.resultados = postprocess(
                data.get("resultados", []), pedido=pedido, quantidade=quantidade, sources=sources,
                allowed=self.cfg.allowed_domains, rejected=self.db.rejected_set(),
                max_alt=self.cfg.max_alternativas, motor=res.motor)
            self._confirmar_locais(res)
        except LLMError as e:
            metrica.motor_falhou = True
            if isinstance(e, MotorDemorou) and previa is not None:  # LOW: ficam os resultados sem motor, já à vista
                res.avisos += [a for a in previa.avisos if a not in res.avisos]
                res.avisos.append(f"O motor não respondeu em {total_s:g} s (nível LOW): os resultados de "
                                  f"\"{pedido}\" foram lidos diretamente das páginas, sem motor. Confirme-os no link.")
                res.resultados, res.n_paginas = previa.resultados, previa.n_paginas
                if previa.processo.get("sem_motor"):
                    res.processo["sem_motor"] = previa.processo["sem_motor"]
                res.erro, res.motor, res.modelo = None, None, ""
                res.custo_usd = round(sum(costs), 6) if costs else None
                res.tempo_total_s = round(time.perf_counter() - t0, 2)
                return res
            res.erro = str(e)
            res.resultados = [not_found(pedido, quantidade, f"Erro do motor: {e}", engine.motor)]
            if res.motor_pausado:
                res.avisos.insert(0, mensagem_da_pausa())
            if recuperar:
                self._recuperar(metrica, res)
        res.custo_usd = round(sum(costs), 6) if costs else None
        res.tempo_total_s = round(time.perf_counter() - t0, 2)
        return res

    def _confirmar_locais(self, res: ItemResult) -> None:
        """O motor também pode escolher referências guardadas: confirma-as na loja, como as da resposta direta."""
        locais = [r for r in res.resultados if r["origem"] == "local"]
        vivas = {r["referencia"]: r for r in self._confirmar_na_loja(locais, res.avisos)}
        out = []
        for r in res.resultados:
            if r["origem"] == "local":
                r = vivas.get(r["referencia"])
                if r is None:
                    continue
                r["duvida"] = " ".join(x for x in (f"Da base local. {r.pop('nota')}", r["duvida"]) if x)
            out.append(r)
        res.resultados = out or [not_found(res.pedido, res.quantidade, "A página guardada já não existe na loja.",
                                           res.motor)]

    def _recuperar(self, metrica: MetricaPesquisa, res: ItemResult) -> None:
        """O motor falhou com as páginas já lidas (ficam em memória): lê delas as referências sem ele. Se nada se
        encontrar, res fica como estava, com o erro do motor."""
        self.progress("O motor falhou. A ler as referências diretamente das páginas…")
        try:
            sem = self._sem_motor(metrica, res.pedido, res.quantidade, force_web=True, completar=False)
        except Exception:  # a falha a mostrar continua a ser a do motor
            log.error("pesquisa sem motor, depois de ele falhar", exc_info=True)
            return
        res.avisos += [a for a in sem.avisos if a not in res.avisos]
        if sem.processo.get("sem_motor"):
            res.processo["sem_motor"] = sem.processo["sem_motor"]
        if not sem.encontrado:
            if res.motor_pausado:  # o aviso da sobrecarga já diz o que se passa; segue sem motor (e para a Web)
                res.erro, res.motor, res.modelo = None, None, ""
                res.resultados = sem.resultados
                return
            motivo = (sem.resultados[0].get("duvida") or "") if sem.resultados else ""
            if motivo.startswith("Os produtos encontrados não são"):  # diz-se porque não há resultados sem ele
                r = res.resultados[0]
                r["duvida"] = " ".join(x for x in (r.get("duvida"), f"Sem motor: {motivo}") if x)
            return
        if not res.motor_pausado:  # sobrecarregado: o aviso da pausa já diz que os resultados são sem motor
            res.avisos.append(f"O motor falhou: {(res.erro or '').rstrip('. ')}. Os resultados de \"{res.pedido}\" "
                              "foram lidos diretamente das páginas, sem motor: confirme-os no link.")
        res.resultados, res.n_paginas = sem.resultados, sem.n_paginas
        res.erro, res.motor, res.modelo = None, None, ""

    def _build_sources(self, hits: list[dict], pages: list[Pagina], pedido: str = "") -> list[dict]:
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
                            "texto": bloco, "ref": None, "bloco": bloco, "lista": p.is_search,
                            "medidas": p.texto_produto or "",  # as medidas só no que é do produto
                            "nome": (p.titulo or "").split("|")[0], "estado": p.estado})
        return sources

    # ------------------------------------------------------------------ várias linhas (orçamento)
    def search_items(self, engine: Motor, itens: list[dict], force_web: bool = False,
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
    def compare_item(self, engines: list[Motor], pedido: str, quantidade: float | None = None) -> list[ItemResult]:
        """Mesma pesquisa em cada motor (sem fallback, nem para o modo sem motor). As páginas web ficam em cache, por isso
        o tempo de resposta comparado é o tempo do motor de IA (tempo_llm_s)."""
        grupo = str(uuid.uuid4())
        out = []
        for eng in engines:
            eng = eng.sem_alternativa()
            self.progress(f"Comparação: {eng.primary.nome}")
            r = self.search_item(eng, pedido, quantidade, force_web=True, recuperar=False, opcoes=False)
            r.comparacao_id = self.db.save_comparison(grupo, pedido, eng.primary.motor, r.modelo or "",
                                                      r.tempo_llm_s, r.custo_usd, r.resultados, r.erro)
            for x in r.resultados:
                x["comparacao_id"] = r.comparacao_id
            out.append(r)
        return out

    # ------------------------------------------------------------------ foto (último recurso)
    def describe_photo(self, engine: Motor, image: Image, contexto: str = "") -> tuple[dict, list[str]]:
        if not engine.supports_vision():
            raise LLMError("O motor selecionado não suporta imagens.")
        self.progress("A analisar a foto…")
        r = engine.complete_json(self.lig.prompts.system(), self.lig.prompts.render("foto", contexto=contexto or "(nenhum)"),
                                 PHOTO_SCHEMA, image=image)
        avisos = [r.aviso] if r.aviso else []
        return r.data, avisos

    def search_photo(self, engine: Motor, image: Image, contexto: str = "",
                     quantidade: float | None = None) -> tuple[dict, ItemResult]:
        with self.lig.metricas.em_pesquisa():  # o pedido da foto e a pesquisa ficam com o mesmo id
            return self._pela_foto(engine, image, contexto, quantidade)

    def _pela_foto(self, engine: Motor, image: Image, contexto: str,
                   quantidade: float | None) -> tuple[dict, ItemResult]:
        desc, avisos = self.describe_photo(engine, image, contexto)
        partes = [desc.get("descricao_pesquisa") or desc.get("tipo") or contexto]
        for c in desc.get("codigos") or []:
            if c and c not in partes[0]:
                partes.append(c)
        pedido = " ".join(p for p in partes if p).strip()[:200] or contexto
        res = self.search_item(engine, pedido, quantidade, force_web=False)
        res.avisos = avisos + res.avisos
        return desc, res
