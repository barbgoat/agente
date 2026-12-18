"""Todos os testes do ArticLab, num só ficheiro. Usam sites e motores simulados: não gastam créditos nem precisam de rede.

Correr:  scripts\\correr_testes.bat rapida     nível 1: só as regras da pesquisa, a cada mudança
         scripts\\correr_testes.bat pesquisa   nível 2: um grupo (regras, pesquisa, interface, dados) ou uma área
         scripts\\correr_testes.bat            nível 3: todos, antes de cada commit
         scripts\\correr_testes.bat falhados   só os que falharam da última vez
         .venv\\Scripts\\python scripts\\testes\\test_articlab.py   o mesmo, sem o .bat
"""
# ruff: noqa: E402
from __future__ import annotations

import ast
import base64
import contextlib
import copy
import csv
import gzip
import inspect
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import zlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")  # medidas da janela iguais às do programa

import anthropic
import httpx
import httpx2
import pytest
from PySide6.QtCore import QPoint, QStandardPaths, Qt
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QInputDialog,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QToolButton, QWidget)
from openpyxl import load_workbook

import app.dados.catalogo_db as catalogo_mod
import app.infra.ficheiros as ficheiros_mod
import app.llm.openai_compat as oc
import app.servicos.pesquisa as pesquisa_mod
import app.sync.catalogo as atualizacao_mod
from app.dados.catalogo_db import Catalogo, EXISTE, INEXISTENTE
from app.dados.copias import Copias, em_bom_estado
from app.dados.projeto_db import PASTA_DADOS, ProjectDB, ProjectStore
from app.dominio import portas
from app.dominio.caracteristicas import caracteristicas, comparar, CONFERE, nome_da_medida, NAO_CONFERE, pedido_inicial, POR_CONFIRMAR
from app.dominio.fichas import _linhas, aplicar_ficha, confirmar_na_ficha
from app.dominio.confirmacao import comparar_preco, confirmar_descricao, confirmar_marca, confirmar_preco
from app.dominio.dominios_web import domain_allowed, normalize_domain, url_allowed
from app.dominio.medidas import pontuar, simplify_query, tokens
from app.dominio.modelos import (A_CONFIRMAR, EntradaCatalogo, FALTA_CONFIRMAR, Ficha, IGUAL, MOTOR_DE_BUSCA, MRO,
                                 MUITO_PARECIDO, NAO_ENCONTRADO, NAO_SERVE, OPCAO, SEM_MRO, seccao_da_linha, Site, today)
from app.dominio.niveis import NIVEIS
from app.dominio.portas import Image, LLMError, LLMResult, MetricaPesquisa, MotorLLM
from app.dominio.regras import candidate, code_in_text, decidir, EXTRACTION_SCHEMA, postprocess, rank_candidates
from app.dominio.texto import codigos_em, norm_ref, relevance
from app.extracao.html import find_search_link, item_matches, Page, parse_html
from app.extracao.pdf import paginas_pdf, texto_pdf
from app.extracao.referencias import _last_brand, extract_without_engine, ref_from_datasheet
from app.fontes.base import Fonte
from app.fontes.leitor import clean_query, WebSearcher
from app.fontes.kaiserkraft import Kaiserkraft
from app.fontes.navegador import Google
from app.fontes.registo import fonte_para, Leitor, MODULOS
from app.fontes.sonepar import Sonepar
from app.fontes.unis import Unis
from app.infra import cache_fichas, config, logs, segredos
from app.infra.config import ClaudeConfig, Config, OpenAIConfig, SyncConfig
from app.infra.http import BlockedURL, PROGRAMA
from app.infra.robots import Robots
from app.llm import prompts
from app.llm.base import parse_json_text
from app.llm.claude import ClaudeProvider, strict_schema
from app.llm.motor import Engine, make_provider
from app.llm.openai_compat import OpenAICompatProvider
from app.servicos.exportacao import export
from app.servicos.orcamento import parse_line, parse_text, read_file
from app.servicos.pedidos import build_drafts, items_without_price
from app.servicos.pesquisa import ItemResult, Searcher
from app.servicos.projetos import nome_de_pasta, Projetos
from app.servicos.validacao import MOTIVOS, OUTRO_MOTIVO, can_reject, can_validate, reject, validate
from app.sync.lan import receber_de_novo, sign, SyncService, verify
from app.ui.familias import (AUTOMACAO, compor, compor_livre, ELETRICO, familia, FAMILIAS, familias_dos_tipos, MARCA,
                             MEDIDAS, PNEUMATICO, REQUISITOS, total)
from app.ui.instancia import InstanciaUnica
from app.ui.main_window import MainWindow
from app.ui.conversa import Guiao, NAO_SEI, OUTRO, PainelConversa, Pergunta, Resumo
from app.dominio.questionario import AEspera, GuiaoMotor, ler_questionario, pesquisa_unica, Questionario
from app.servicos.questionario import perguntar
from app.ui.project_view import ABAS, ProjectView
from app.ui.results_table import C_DESCRICAO, C_LINKS, C_REFERENCIA, C_RESULTADO, CHAVES as COLUNAS_TABELA, COLS, ResultsTable, SO_REJEITAR
from app.ui.settings_dialog import SettingsDialog
from main import definicoes, ligacoes, nova_janela, pasta_dos_projetos
import app.servicos.pesquisa_web as pesquisa_web
from app.dominio.descoberta_web import (ARTIGO, BOTAO, CATEGORIA, CHAMAR, contador_texto, DESLIGADA, em_ingles,
                                        linha_comparada, lingua_do_link, mensagem_a_confirmar, NAO, ordenar_links,
                                        passos_da_exa, PESQUISAR_NA_MESMA, PROCURAR_TAMBEM, quando_chamar,
                                        referencia_na_pagina, referencia_no_endereco, SERIE, SERIE_ESCOLHA,
                                        serie_no_nome)
from app.dominio.essenciais import o_que_falta
from app.dominio.modelos import LinkWeb
from app.dominio.regras import codigo_trocado, not_found
from app.dominio.tipos import mesmo_material, tipo_do_pedido, tipo_do_produto
from app.dominio.questionario import ja_no_pedido
from app.dominio.portas import MotorSobrecarregado
from app.servicos.pausa_motor import AVISO as AVISO_PAUSA, PAUSA, PausaDoMotor
from app.dominio.texto import codigo_modelo, codigo_no_pedido
from app.fontes.exa import Exa
from app.fontes.fabricantes import marca_do_site, tipo_de_pagina
from app.infra import uso_exa, uso_motores
from app.infra.uso_exa import UsoExa
from app.infra.uso_motores import UsoMotores
from app.infra.perguntas_guardadas import GuardaPerguntas
from app.ui.processo import ProcessoDialog
from app.dominio import parametros
from app.infra import regras as regras_mod

# as regras de pesquisa verdadeiras (regras.toml), sem gravar a cópia boa na pasta do programa
REGRAS = regras_mod.interpretar(regras_mod.REGRAS_PATH.read_text(encoding="utf-8"))
parametros.definir(REGRAS)


def valores(monkeypatch, **mudar) -> None:
    """Muda valores do regras.toml só neste teste (ex: valores(monkeypatch, exa_tempo_s=1.5))."""
    atual = parametros.atual()
    monkeypatch.setattr(parametros, "_atual", replace(atual, valores=replace(atual.valores, **mudar)))


# ====================================================================================================================
# CONFTEST
# Preparação comum
# ====================================================================================================================
ALLOWED = ["fornecedor1.pt", "fabricante2.com"]


@pytest.fixture(autouse=True)
def config_verdadeira_intocada(tmp_path, monkeypatch):
    """Nenhum teste grava no config.json do programa (ex: ao mudar de nível na janela), nem lê ou grava as chaves, as
    fichas técnicas, as pesquisas na Web guardadas ou o uso dos motores."""
    monkeypatch.setattr(segredos, "DATA_DIR", tmp_path / "chaves")
    monkeypatch.setattr(cache_fichas, "PASTA", tmp_path / "fichas")
    monkeypatch.setattr(uso_exa, "PASTA", tmp_path / "exa")  # as pesquisas na Web guardadas e o contador do mês
    monkeypatch.setattr(uso_motores, "PASTA", tmp_path / "motores")  # pedidos e tokens dos motores (página Uso)
    monkeypatch.delenv("EXA_API_KEY", raising=False)  # os testes nunca chamam a Exa: sem chave, nem sairia daqui
    gravar = Config.save
    monkeypatch.setattr(Config, "save", lambda self, path=tmp_path / "config.json": gravar(self, path))
    PAUSA.retomar()  # a pausa do motor (sobrecarregado) é de todo o programa: nenhum teste a herda de outro


@pytest.fixture
def store(tmp_path):
    s = ProjectStore(tmp_path / "projetos")
    yield s
    s.close_all()


@pytest.fixture
def project(store):
    return store.create("Obra Teste")


# ====================================================================================================================
# FAKES
# Sites e motores falsos para testes sem rede.
# ====================================================================================================================
MENU = "".join(f'<li><a href="/produtos/w0{i}/0{j}">Categoria {i}.{j} cabos e tubos</a></li>'
               for i in range(1, 9) for j in range(1, 9))
BANNERS = """<div class="banners">
<div class="bn"><a href="/campanha-luz"><img src="/b1.jpg" alt="promo"></a><p>Descubra a nova série de aparelhagem</p></div>
<div class="bn"><a href="/buchas-rapidas"><img src="/b2.jpg" alt="promo"></a><p>Descubra a nova geração de buchas</p></div>
</div>"""


def listing(items: list[tuple[str, str]], query: str = "tubo") -> str:
    lis = "".join(f'<li class="col"><div class="item"><a href="{u}"><img src="/i.jpg" alt=""></a>'
                  f'<div class="content"><img alt="Festo" src="/logo.jpg"><a href="{u}"><h2>{t}</h2></a>'
                  f'<div class="ref">Código loja: <span>{abs(hash(u)) % 100000}</span></div></div></div></li>'
                  for u, t in items)
    return (f"<html><body><header><ul class='menu'>{MENU}</ul></header><nav><a href='/carrinho'>Carrinho</a></nav>"
            f"<main><h1>Pesquisa por '{query}'</h1>{BANNERS}<ul class='row productsList'>{lis}</ul>"
            f"<a href='https://evil.com/p/tubo'>Tubo noutro site</a><a href='/contacto'>Contacto</a></main></body></html>")


SEARCH_HTML = listing([("/p/tubo-pneumatico-pu-12mm-azul", "Tubo pneumático PU 12 mm azul"),
                       ("/p/tubo-pneumatico-pu-8mm", "Tubo pneumático PU 8 mm")])
EMPTY_HTML = ("<html><body><header><ul class='menu'>" + MENU + "</ul></header><main><h1>Pesquisa por 'XYZ-999'</h1>"
              + BANNERS + "<p>Não foram encontrados resultados.</p></main></body></html>")

PRODUCT_HTML = """<html><head><title>Tubo PU 12 mm - Fornecedor1</title>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"Tubo pneumático PU 12x8 azul",
"sku":"F1-778","mpn":"PUN-12X2-BL","brand":{"@type":"Brand","name":"Festo"},
"offers":{"@type":"Offer","price":"3.20","priceCurrency":"EUR"}}</script></head>
<body><main><h1>Tubo pneumático PU 12x8 azul</h1><p>Ref. fabricante PUN-12X2-BL. Preço 3,20 € s/IVA por metro.</p>
<a href="/docs/pun.pdf">Ficha técnica</a></main></body></html>"""


def fake_site_transport(log: list | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if log is not None:
            log.append(url)
        host = request.url.host
        path = request.url.path
        if host not in ("www.fornecedor1.pt", "fornecedor1.pt"):
            return httpx.Response(500, text="não devia ter sido chamado")
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /privado\n")
        if path == "/pesquisa":
            q = request.url.params.get("q", "")
            html = EMPTY_HTML if "999" in q or "inexistente" in q else SEARCH_HTML
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if path == "/p/tubo-pneumatico-pu-12mm-azul":
            return httpx.Response(200, text=PRODUCT_HTML, headers={"content-type": "text/html"})
        if path == "/p/tubo-pneumatico-pu-8mm":
            return httpx.Response(200, text="<html><main>Tubo 8mm ref PUN-8X1,25</main></html>",
                                  headers={"content-type": "text/html"})
        if path == "/redir":
            return httpx.Response(302, headers={"location": "https://evil.com/x"})
        return httpx.Response(404, text="nada")
    return httpx.MockTransport(handler)


def make_cfg() -> Config:
    cfg = Config()
    cfg.sites = [Site("fornecedor1.pt", "https://www.fornecedor1.pt/pesquisa?q={q}")]
    cfg.web.paginas_por_site = 2
    return cfg


PERGUNTAS_DO_MOTOR = {  # o que um motor responde a "cilindro Festo": o material, o que já se sabe e o que falta
    "material": "cilindro pneumático",
    "sabido": [{"nome": "Marca", "prefixo": "", "valor": "Festo"}],
    "perguntas": [
        {"nome": "Diâmetro", "pergunta": "Que diâmetro?", "prefixo": "diâmetro",
         "opcoes": ["25 mm", "32 mm", "40 mm", "Não sei"], "varias": False},
        {"nome": "Curso", "pergunta": "Que curso?", "prefixo": "curso", "opcoes": ["50 mm", "100 mm", "200 mm"]},
        {"nome": "Marca", "pergunta": "Que marca?", "opcoes": ["Festo", "SMC"]},  # já se sabe: sai
    ]}


class FakeProvider(MotorLLM):
    """Devolve respostas pré-definidas conforme o tipo de pedido."""

    def __init__(self, motor="claude", nome="Falso", extraction=None, fail=False, vision=True, cost=0.01):
        self.motor, self.nome, self.modelo = motor, nome, f"{motor}-teste"
        self.extraction = extraction
        self.fail = fail
        self.vision = vision
        self._cost = cost
        self.calls: list[str] = []

    def supports_vision(self):
        return self.vision

    def configured(self):
        return True

    def complete_json(self, system, user, schema, image=None, max_tokens=8000, simples=False):
        if self.fail:
            raise LLMError(f"{self.nome}: falha simulada")
        props = schema.get("properties", {})
        if "consultas" in props:
            self.calls.append("consultas")
            data = {"consultas": ["tubo pneumatico 12mm", "tubo PU 1/2"]}
        elif "perguntas" in props:
            self.calls.append("perguntas")
            data = PERGUNTAS_DO_MOTOR
        elif "descricao_pesquisa" in props:
            self.calls.append("foto")
            data = {"tipo": "tubo pneumático", "marca": "Festo", "codigos": ["PUN-12X2-BL"],
                    "caracteristicas": "12 mm", "descricao_pesquisa": "tubo pneumático Festo 12 mm"}
        else:
            self.calls.append("extracao")
            data = self.extraction if self.extraction is not None else {"resultados": [
                {"referencia": "PUN-12X2-BL", "marca": "Festo", "descricao": "Tubo PU 12x8 azul",
                 "preco": "3,20 €/m s/IVA", "datasheet": "https://www.fornecedor1.pt/docs/pun.pdf",
                 "fonte": 2, "confianca": "exato", "duvida": None}], "resumo": "ok"}
        return LLMResult(data=json.loads(json.dumps(data)), motor=self.motor, modelo=self.modelo,
                         tempo_s=0.5, tokens_in=100, tokens_out=50, custo_usd=self._cost)


# ====================================================================================================================
# FASE1_PESQUISA
# Fase 1: chat + pesquisa nos allowed_domains + output, com os dois motores e seleção do padrão.
# ====================================================================================================================
# ------------------------------------------------------------------ configuração / domínios
def test_fase1_pesquisa__config_roundtrip(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"sites": ["https://WWW.A.pt/", {"domain": "b.com", "search_url": "https://b.com/s?q={q}"}],
                             "motor_padrao": "openai", "openai": {"base_url": "http://x:11434/v1", "modelo": "m"}}),
                 encoding="utf-8")
    cfg = Config.load(p)
    assert cfg.allowed_domains == ["a.pt", "b.com"]
    assert cfg.motor_padrao == "openai" and cfg.openai.modelo == "m"
    cfg.save(p)
    assert Config.load(p).sites[1].search_url == "https://b.com/s?q={q}"


def test_fase1_pesquisa__real_config_file_loads():
    cfg = Config.load()
    assert cfg.motor_padrao in ("claude", "openai") and cfg.allowed_domains


def test_fase1_pesquisa__domains():
    assert normalize_domain("https://www.Fornecedor1.pt/loja") == "fornecedor1.pt"
    assert domain_allowed("loja.fornecedor1.pt", ALLOWED)
    assert not domain_allowed("fornecedor1.pt.evil.com", ALLOWED)
    assert not domain_allowed("xfornecedor1.pt", ALLOWED)
    assert not url_allowed("file:///c:/x", ALLOWED)


def test_fase1_pesquisa__a_ficha_tecnica_pede_se_para_qualquer_material(store, project):
    """O prompt limitava-a a componentes eletrónicos; o motor recebe os PDFs da página com o nome de cada um."""
    (linha,) = [x for x in prompts.system().splitlines() if x.startswith("- Datasheet")]
    assert "qualquer material" in linha and "eletrónic" not in linha
    pedidos = []

    class Motor(FakeProvider):
        def complete_json(self, system, user, *a, **k):
            pedidos.append((system, user))
            return super().complete_json(system, user, *a, **k)
    _searcher(store, project).search_item(Engine(Motor()), "tubo pneumático 12 mm")
    system, user = pedidos[-1]
    assert linha in system and "PDFs: Ficha técnica: https://www.fornecedor1.pt/docs/pun.pdf" in user


def test_fase1_pesquisa__prompts_are_files():
    assert "NUNCA inventes" in prompts.system()
    assert "tubo X" in prompts.render("consultas", pedido="tubo X")
    assert "[1] a" in prompts.render("extracao", pedido="p", quantidade=1, data="d", fontes="[1] a")


# ------------------------------------------------------------------ web (pesquisa feita pela app)
def test_fase1_pesquisa__parse_product_page():
    page = parse_html("https://www.fornecedor1.pt/p/x", PRODUCT_HTML, ALLOWED)
    assert page.produto["mpn"] == "PUN-12X2-BL" and page.produto["marca"] == "Festo"
    assert page.produto["preco"] == "3.20"
    assert page.pdfs == ["https://www.fornecedor1.pt/docs/pun.pdf"]
    assert "PUN-12X2-BL" in page.as_source()


def test_fase1_pesquisa__detects_result_list_not_menu_or_banners():
    page = parse_html("https://www.fornecedor1.pt/pesquisa?q=tubo", SEARCH_HTML, ALLOWED, query="tubo pneumatico 12mm")
    urls = [i["url"] for i in page.items]
    assert urls == ["https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul",
                    "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-8mm"]
    assert page.items[0]["texto"].startswith("Festo")  # marca vinda do alt do logótipo
    assert page.item_sig is None  # só 2 itens: usa, mas ainda não aprende a estrutura


def test_fase1_pesquisa__learns_structure_and_finds_single_result():
    many = listing([(f"/p/disj-{i}", f"Disjuntor 1P {i}A curva C") for i in (6, 10, 16, 20)], "disjuntor")
    p1 = parse_html("https://www.fornecedor1.pt/pesquisa?q=disjuntor", many, ALLOWED, query="disjuntor")
    assert len(p1.items) == 4 and p1.item_sig
    one = listing([("/p/disj-16", "Disjuntor 1P 16A curva C")], "5SY4116-7")
    p2 = parse_html("https://www.fornecedor1.pt/pesquisa?q=x", one, ALLOWED, known_sig=p1.item_sig, query="disjuntor 16A")
    assert [i["url"] for i in p2.items] == ["https://www.fornecedor1.pt/p/disj-16"]


def test_fase1_pesquisa__no_results_page_has_no_items_and_no_echo():
    page = parse_html("https://www.fornecedor1.pt/pesquisa?q=XYZ-999", EMPTY_HTML, ALLOWED, query="XYZ-999")
    assert page.items == []
    page.is_search, page.query = True, "XYZ-999"
    src = page.as_source()
    assert "XYZ-999" not in src.split("\n", 1)[1].replace(page.url, "")  # o eco da pesquisa não confirma o código


def test_fase1_pesquisa__code_matching_rules():
    t = "Siemens 5SY4206-7 DISJ Ref. fabricante 5SY42067; tubo PUN 12X2-BL PUN-8X1,25"
    assert code_in_text(norm_ref("5SY4206-7"), t) and code_in_text(norm_ref("PUN-8X1,25"), t)
    assert not code_in_text(norm_ref("5SY4206"), t)    # código cortado não conta
    assert not code_in_text(norm_ref("12X2"), t)
    assert item_matches("Siemens 5SY4116-8 DISJ 10KA", "5SY4116-7")
    assert not item_matches("Descubra a nova série de aparelhagem", "A9F74116")
    assert relevance("Siemens 5SY4116-7 DISJ 10KA 1P 16A", "disjuntor 16A", "5SY4116-7") > \
        relevance("Siemens 5SY4116-8 DISJ 10KA 1POL D16", "disjuntor 16A", "5SY4116-7")


def test_fase1_pesquisa__find_search_link_from_example():
    html = '<a href="https://loja.x.pt/pesquisa/?q=nexans&utm_source=banner">Nexans</a>'
    assert find_search_link("https://loja.x.pt/", html, ["loja.x.pt"]) == "https://loja.x.pt/pesquisa/?q={q}"


def test_fase1_pesquisa__web_blocks_foreign_domains_and_redirects():
    log = []
    web = WebSearcher(make_cfg(), transport=fake_site_transport(log))
    with pytest.raises(BlockedURL):
        web.get("https://evil.com/x")
    with pytest.raises(BlockedURL):
        web.get("https://www.fornecedor1.pt/redir")  # redireciona para evil.com
    with pytest.raises(BlockedURL):
        web.get("https://www.fornecedor1.pt/privado/x")  # robots.txt
    assert not any("evil.com" in u for u in log)


def test_fase1_pesquisa__web_search_collects_pages():
    web = WebSearcher(make_cfg(), transport=fake_site_transport())
    pages = web.search(["tubo pneumatico 12mm"])
    urls = [p.url for p in pages]
    assert urls[0].startswith("https://www.fornecedor1.pt/pesquisa")
    assert "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul" in urls


# ------------------------------------------------------------------ pipeline completo com motor falso
def _searcher(store, project, progress=None):
    cfg = make_cfg()
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()), progress=progress)


def test_fase1_pesquisa__full_search_output_order_and_fields(store, project):
    msgs = []
    s = _searcher(store, project, msgs.append)
    prov = FakeProvider()
    res = s.search_item(Engine(prov), "tubo pneumático 1/2 polegada", 10)
    assert prov.calls == ["consultas", "extracao"]
    r = res.resultados[0]
    assert r["referencia"] == "PUN-12X2-BL" and r["marca"] == "Festo"
    assert r["fornecedor"] == "fornecedor1.pt"
    assert r["link"] == "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul"
    assert r["datasheet"] == "https://www.fornecedor1.pt/docs/pun.pdf"
    # a página não diz 1/2": Falta confirmar (regras 4.2, 4.10)
    assert r["preco"] and r["data"] and r["confianca"] == FALTA_CONFIRMAR and r["verificado"]
    assert "Falta confirmar: 1/2\"" in r["duvida"]
    assert r["quantidade"] == 10 and r["motor"] == "claude"
    assert res.custo_usd == 0.02 and res.tempo_llm_s == 1.0
    assert any(m.startswith("A pesquisar em ") for m in msgs)


def test_fase1_pesquisa__invented_code_is_dropped(store, project):
    """Regra: nunca inventar códigos. Um código que não está escrito em nenhuma fonte não é mostrado."""
    s = _searcher(store, project)
    prov = FakeProvider(extraction={"resultados": [
        {"referencia": "XYZ-999", "fonte": 2, "confianca": "exato", "datasheet": "https://evil.com/a.pdf"},
        {"referencia": "PUN-12X2", "fonte": 2, "confianca": "alternativa"}]})  # código cortado: também não
    r = s.search_item(Engine(prov), "tubo 12").resultados
    assert len(r) == 1 and r[0]["referencia"] == NAO_ENCONTRADO
    assert "Nenhum código confirmado" in r[0]["duvida"]


def test_fase1_pesquisa__code_found_in_other_source_gets_that_link(store, project):
    s = _searcher(store, project)
    prov = FakeProvider(extraction={"resultados": [{"referencia": "PUN-8X1,25", "fonte": 2, "confianca": "alternativa"}]})
    r = s.search_item(Engine(prov), "tubo 8").resultados[0]
    assert r["referencia"] == "PUN-8X1,25" and r["link"].endswith("/p/tubo-pneumatico-pu-8mm")


def test_fase1_pesquisa__not_found_message(store, project):
    s = _searcher(store, project)
    prov = FakeProvider(extraction={"resultados": [
        {"referencia": "não encontrado", "fonte": 0, "confianca": "não encontrado",
         "duvida": "Não encontro tubo de 1/2 pol. Alternativa: tubo 12 mm."}]})
    r = s.search_item(Engine(prov), "tubo 1/2").resultados
    assert len(r) == 1 and r[0]["referencia"] == NAO_ENCONTRADO and "1/2 pol" in r[0]["duvida"]


def test_fase1_pesquisa__postprocess_alternatives_limit_and_rejected():
    sources = [{"tipo": "web", "url": "https://fornecedor1.pt/a", "fornecedor": "fornecedor1.pt",
                "texto": " ".join(f"R{i}" for i in range(9)), "pdfs": []}]
    raw = [{"referencia": "R0", "fonte": 1, "confianca": "exato"}] + \
          [{"referencia": f"R{i}", "fonte": 1, "confianca": "alternativa"} for i in range(1, 9)]
    out = postprocess(raw, pedido="p", quantidade=None, sources=sources, allowed=ALLOWED,
                      rejected={"R0"}, max_alt=3)
    # R0 rejeitada; sem limite de alternativas: a tabela mostra `por_grupo` por grupo e "mais N" (regra 5.6)
    assert [r["referencia"] for r in out] == [f"R{i}" for i in range(1, 9)]
    assert [bool(r.get("mais")) for r in out] == [False] * 5 + [True] * 3


def test_fase1_pesquisa__engine_fallback_with_warning():
    a = FakeProvider("claude", "Claude", fail=True)
    b = FakeProvider("openai", "OpenRouter")
    eng = Engine(a, b, fallback=True)
    r = eng.complete_json("s", "u", {"properties": {"consultas": {}}})
    assert r.motor == "openai" and "Claude falhou" in r.aviso
    with pytest.raises(LLMError):
        Engine(a, b, fallback=False).complete_json("s", "u", {"properties": {"consultas": {}}})


def test_fase1_pesquisa__no_web_results_no_llm_extraction(store, project):
    cfg = make_cfg()
    cfg.sites[0].search_url = "https://www.fornecedor1.pt/nada?q={q}"
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    prov = FakeProvider()
    r = s.search_item(Engine(prov), "coisa inexistente")
    assert r.resultados[0]["referencia"] == NAO_ENCONTRADO and "extracao" not in prov.calls


# ------------------------------------------------------------------ motores reais (HTTP simulado)
def test_fase1_pesquisa__openai_compat_provider_request_and_parse():
    seen = {}

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        seen["body"], seen["auth"], seen["url"] = body, req.headers.get("authorization"), str(req.url)
        if body.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": "json_schema não suportado"})
        return httpx.Response(200, json={"model": "m1", "choices": [{"message": {
            "content": '```json\n{"consultas": ["a"]}\n```'}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    cfg = OpenAIConfig(base_url="https://openrouter.ai/api/v1", modelo="m1", preco_input_mtok=1, preco_output_mtok=2)
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(handler))
    r = p.complete_json("sys", "user", {"type": "object"})
    assert r.data == {"consultas": ["a"]} and r.tokens_in == 10
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"]["response_format"] == {"type": "json_object"}  # recuou de json_schema
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}
    assert r.custo_usd == pytest.approx(10 / 1e6 + 10 / 1e6)


def test_fase1_pesquisa__openai_compat_errors():
    p = OpenAICompatProvider(OpenAIConfig(), "k", transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(LLMError, match="chave"):
        p.complete_json("s", "u", {})
    p = OpenAICompatProvider(OpenAIConfig(visao=False, modelo_visao=""), "k")
    from app.dominio.portas import Image
    with pytest.raises(LLMError, match="imagens"):
        p.complete_json("s", "u", {}, image=Image(b"x"))


def test_fase1_pesquisa__claude_provider_request_shape():
    seen = {}

    def handler(req: httpx2.Request):
        seen["body"] = json.loads(req.content)
        seen["beta"] = req.headers.get("anthropic-beta")
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": '{"consultas": ["tubo 12 mm"]}'}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 100}})

    client = anthropic.Anthropic(api_key="k", http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    p = ClaudeProvider(ClaudeConfig(), "k", client=client)
    from app.dominio.portas import Image
    r = p.complete_json("sys", "user", {"type": "object", "properties": {"consultas": {"type": "array"}}},
                        image=Image(b"\x89PNG", "image/png"))
    b = seen["body"]
    assert b["model"] == "claude-opus-5-5" and b["system"] == "sys"
    assert b["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert b["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in seen["beta"]
    assert b["messages"][0]["content"][0]["type"] == "image"
    assert r.data == {"consultas": ["tubo 12 mm"]}
    assert r.custo_usd == pytest.approx(1000 / 1e6 * 4 + 100 / 1e6 * 20)


def test_fase1_pesquisa__claude_without_key_not_configured():
    p = make_provider(Config(), "claude", api_key="")
    assert not p.configured()


def test_fase1_pesquisa__strict_schema_valid():
    s = strict_schema(EXTRACTION_SCHEMA)
    item = s["properties"]["resultados"]["items"]
    assert item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])


def test_fase1_pesquisa__parse_json_text():
    assert parse_json_text('x ```json\n{"a": 1}\n``` y') == {"a": 1}
    with pytest.raises(LLMError):
        parse_json_text("sem json")


# ====================================================================================================================
# FASE2_COMPARACAO
# Fase 2: modo comparação.
# ====================================================================================================================
def test_fase2_comparacao__compare_both_engines_side_by_side(store, project):
    log = []
    cfg = make_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport(log)))
    a = FakeProvider("claude", "Claude", cost=0.03)
    b = FakeProvider("openai", "OpenRouter", cost=0.001, extraction={"resultados": [
        {"referencia": "PUN-8X1,25", "fonte": 3, "confianca": "alternativa", "duvida": "Só encontro 8 mm"}]})
    # o fallback é ignorado em comparação: cada motor corre sozinho
    res = s.compare_item([Engine(a, b, True), Engine(b, a, True)], "tubo pneumático 12 mm", 5)
    assert [r.motor for r in res] == ["claude", "openai"]
    assert res[0].resultados[0]["referencia"] == "PUN-12X2-BL"
    assert res[1].resultados[0]["referencia"] == "PUN-8X1,25"
    assert res[0].custo_usd == 0.06 and res[1].custo_usd == 0.002
    assert res[0].tempo_llm_s == 1.0
    # páginas web descarregadas uma só vez (cache partilhada) -> comparação justa
    product = [u for u in log if u.endswith("/p/tubo-pneumatico-pu-12mm-azul")]
    assert len(product) == 1

    comps = store.db(project.id).comparisons()
    assert len(comps) == 2 and comps[0]["grupo"] == comps[1]["grupo"]
    assert all(r["comparacao_id"] for r in res[0].resultados)


def test_fase2_comparacao__validations_measure_accuracy(store, project):
    cfg = make_cfg()
    db = store.db(project.id)
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    a = FakeProvider("claude", "Claude")
    b = FakeProvider("openai", "OpenRouter", extraction={"resultados": [
        {"referencia": "PUN-8X1,25", "fonte": 3, "confianca": "alternativa"}]})
    ra, rb = s.compare_item([Engine(a), Engine(b)], "tubo 12 mm")
    validate(db, ra.resultados[0])
    reject(db, rb.resultados[0])
    stats = {x["motor"]: x for x in db.engine_stats()}
    assert stats["claude"]["validados_comp"] == 1 and stats["claude"]["taxa_acerto"] == 1.0
    assert stats["openai"]["rejeitados_comp"] == 1 and stats["openai"]["taxa_acerto"] == 0.0
    assert stats["claude"]["comparacoes"] == 1 and stats["claude"]["custo_total_usd"] > 0


def test_fase2_comparacao__compare_records_engine_error(store, project):
    cfg = make_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    ok, bad = FakeProvider("claude", "Claude"), FakeProvider("openai", "OpenRouter", fail=True)
    ra, rb = s.compare_item([Engine(ok), Engine(bad)], "tubo 12 mm")
    assert ra.encontrado and not rb.encontrado and rb.erro
    stats = {x["motor"]: x for x in store.db(project.id).engine_stats()}
    assert stats["openai"]["erros"] == 1


# ====================================================================================================================
# FASE3_VALIDACAO_BD
# Fase 3: validação + base de dados + exportação.
# ====================================================================================================================
REF = {"pedido": "tubo pneumático 12 mm", "quantidade": 10, "referencia": "PUN-12X2-BL", "marca": "Festo",
       "fornecedor": "fornecedor1.pt", "descricao": "Tubo PU 12x8 azul", "preco": None, "data": None,
       "datasheet": None, "link": "https://www.fornecedor1.pt/p/1", "confianca": "exato", "motor": "claude"}


def test_fase3_validacao_bd__only_marked_saved_and_tables_exist(store, project):
    db = store.db(project.id)
    tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"projetos", "referencias", "rejeitadas", "pedidos", "comparacoes"} <= tables
    assert db.references() == []
    validate(db, REF)
    refs = db.references()
    assert len(refs) == 1 and refs[0]["referencia"] == "PUN-12X2-BL" and refs[0]["validado"] == 1
    assert refs[0]["pedido_original"] == "tubo pneumático 12 mm" and refs[0]["data"]
    validate(db, dict(REF, preco="3,20 €"))  # mesma ref + fornecedor -> atualiza, não duplica
    assert len(db.references()) == 1 and db.references()[0]["preco"] == "3,20 €"
    with pytest.raises(ValueError):
        validate(db, dict(REF, referencia=NAO_ENCONTRADO))


def test_fase3_validacao_bd__rejected_not_suggested_again(store, project):
    cfg = make_cfg()
    db = store.db(project.id)
    reject(db, REF)
    assert "PUN12X2BL" in db.rejected_set()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    res = s.search_item(Engine(FakeProvider()), "tubo 12 mm")
    assert all(r["referencia"] != "PUN-12X2-BL" for r in res.resultados)
    validate(db, REF)  # validar depois anula a rejeição
    assert "PUN12X2BL" not in db.rejected_set()


@pytest.fixture
def rejeitada_noutro(store):
    """Rejeita a REF no projeto "Obra Norte"."""
    outro = store.create("Obra Norte")
    reject(store.db(outro.id), REF)
    return outro


DUAS_REFERENCIAS = {"resultados": [{"referencia": "PUN-12X2-BL", "fonte": 2, "confianca": "exato", "duvida": "Ver cor."},
                                   {"referencia": "PUN-8X1,25", "fonte": 3, "confianca": "alternativa"}]}


def test_fase3_validacao_bd__rejeitada_noutro_projeto_vai_para_o_fim_com_nota(store, project, rejeitada_noutro):
    r = _searcher(store, project).search_item(Engine(FakeProvider(extraction=DUAS_REFERENCIAS)), "tubo 12 mm").resultados
    assert [x["referencia"] for x in r] == ["PUN-8X1,25", "PUN-12X2-BL"]
    assert r[1]["duvida"] == "Rejeitada no projeto Obra Norte. Ver cor." and r[1]["confianca"] == IGUAL
    assert r[1]["rejeitada_noutro"]  # no fim, com o resultado que tem (regra 10.2)
    assert "Rejeitada" not in (r[0]["duvida"] or "")
    # no projeto onde foi rejeitada continua a não aparecer
    r = _searcher(store, rejeitada_noutro).search_item(Engine(FakeProvider(extraction=DUAS_REFERENCIAS)), "tubo 12 mm")
    assert [x["referencia"] for x in r.resultados] == ["PUN-8X1,25"]


def test_fase3_validacao_bd__rejeitada_noutro_projeto_se_for_a_unica_aparece(store, project, rejeitada_noutro):
    reject(store.db(store.create("Obra Sul").id), REF)
    (r,) = _searcher(store, project).search_item(Engine(FakeProvider()), "tubo 12 mm").resultados
    assert r["referencia"] == "PUN-12X2-BL" and r["confianca"] == IGUAL  # tudo confere (regras 4.4, 4.12)
    assert r["duvida"] == "Rejeitada nos projetos Obra Norte, Obra Sul."


def test_fase3_validacao_bd__rejeitada_noutro_projeto_tambem_sem_motor_e_da_base_local(store, project, rejeitada_noutro):
    r = _searcher(store, project).search_without_engine("tubo pneumático 12 mm").resultados
    assert "Rejeitada no projeto Obra Norte." in next(x for x in r if x["referencia"] == "PUN-12X2-BL")["duvida"]
    validate(store.db(store.create("Obra Sul").id), dict(REF, link=None))  # guardada num terceiro projeto
    (r,) = _searcher(store, project).search_without_engine("tubo pneumatico PU 12mm Festo").resultados
    assert r["origem"] == "local" and r["duvida"].startswith("Rejeitada no projeto Obra Norte. Da base local")


def test_fase3_validacao_bd__rejeitada_noutro_projeto_mas_pedida_pelo_codigo(store, project, rejeitada_noutro):
    r = _searcher(store, project).search_item(Engine(FakeProvider(extraction=DUAS_REFERENCIAS)), "Festo PUN-12X2-BL").resultados
    assert r[0]["referencia"] == "PUN-12X2-BL" and r[0]["confianca"] == IGUAL and "Rejeitada" in r[0]["duvida"]


def test_fase3_validacao_bd__rejeitada_noutro_projeto_mas_validada_neste(store, project, rejeitada_noutro):
    validate(store.db(project.id), dict(REF, link=None))
    r = _searcher(store, project).search_item(Engine(FakeProvider(extraction=DUAS_REFERENCIAS)), "tubo 12 mm", force_web=True)
    assert r.resultados[0]["referencia"] == "PUN-12X2-BL" and "Rejeitada" not in (r.resultados[0]["duvida"] or "")
    # anular a rejeição no outro projeto tira a nota
    validate(store.db(rejeitada_noutro.id), REF)
    assert store.rejected_elsewhere(project.id) == {}


def test_fase3_validacao_bd__local_db_first_without_ai(store, project):
    cfg = make_cfg()
    db = store.db(project.id)
    validate(db, dict(REF, link="https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul"))
    prov = FakeProvider()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    res = s.search_item(Engine(prov), "tubo pneumatico PU 12mm Festo")
    assert prov.calls == []  # resolvido com a base local, sem IA; a página só se lê para confirmar
    assert res.resultados[0]["origem"] == "local" and res.resultados[0]["referencia"] == "PUN-12X2-BL"


def test_fase3_validacao_bd__local_search_fts_and_similarity(store, project):
    db = store.db(project.id)
    validate(db, REF)
    validate(db, dict(REF, referencia="5SL6116-7", marca="Siemens", descricao="Disjuntor 1P 16A curva C 6kA",
                      pedido="disjuntor 16A"))
    assert db.search_local("disjuntor 16 A")[0]["referencia"] == "5SL6116-7"     # texto
    assert db.search_local("disjunctor 16a siemens")[0]["referencia"] == "5SL6116-7"  # erro ortográfico
    assert db.search_local("pun12x2bl")[0]["score"] == 1.0                      # código sem separadores
    assert db.search_local("tubo pneumático")[0]["referencia"] == "PUN-12X2-BL"
    assert db.search_local("") == []
    # pesquisa em todos os projetos
    other = store.create("Outra obra")
    assert store.search_all("disjuntor siemens")[0]["projeto"] in ("Obra Teste", "Outra obra")
    assert other.id


def test_fase3_validacao_bd__delete_and_edit_reference(store, project):
    db = store.db(project.id)
    rid = validate(db, REF)
    db.update_reference(rid, quantidade=25, descricao="Tubo azul")
    assert db.references()[0]["quantidade"] == 25
    db.delete_reference(rid)
    assert db.references() == [] and db.search_local("tubo azul") == []


@pytest.mark.parametrize("ext", [".csv", ".xlsx", ".pdf"])
def test_fase3_validacao_bd__export(tmp_path, ext):
    rows = [REF, dict(REF, referencia="não encontrado", marca=None, link=None, quantidade=None)]
    path = tmp_path / f"out{ext}"
    export(rows, path, "Obra Teste")
    assert path.exists() and path.stat().st_size > 100
    if ext == ".csv":
        with open(path, encoding="utf-8-sig") as f:
            data = list(csv.reader(f, delimiter=";"))
        assert data[0][:3] == ["Referência", "Marca", "Fornecedor"] and data[1][0] == "PUN-12X2-BL"
    if ext == ".xlsx":
        ws = load_workbook(path).active
        assert ws["A2"].value == "PUN-12X2-BL" and ws["H2"].hyperlink is not None
    if ext == ".pdf":
        assert path.read_bytes().startswith(b"%PDF")


# ====================================================================================================================
# FASE4_ORCAMENTO_EMAILS
# Fase 4: orçamento.txt + rascunhos de email.
# ====================================================================================================================
def test_fase4_orcamento_emails__parse_lines():
    cases = {
        "tubo pneumático 1/2 polegada": ("tubo pneumático 1/2 polegada", None),
        "10 x tubo pneumático 12 mm": ("tubo pneumático 12 mm", 10),
        "10x disjuntor 16A curva C": ("disjuntor 16A curva C", 10),
        "disjuntor 16A curva C ; 4": ("disjuntor 16A curva C", 4),
        "disjuntor 16A curva C - 4 un": ("disjuntor 16A curva C", 4),
        "caixa de derivação\t12": ("caixa de derivação", 12),
        "5 un contactor 9A 230V": ("contactor 9A 230V", 5),
        "cabo H07V-U 1,5mm2 - 2,5 rolos": ("cabo H07V-U 1,5mm2", 2.5),
        "fita isoladora qtd: 3": ("fita isoladora", 3),
        "- bucha 8mm": ("bucha 8mm", None),
        "contactor 230V": ("contactor 230V", None),   # 230V não é quantidade
        "disjuntor 16A": ("disjuntor 16A", None),
    }
    for line, (desc, qty) in cases.items():
        r = parse_line(line)
        assert (r["descricao"], r["quantidade"]) == (desc, qty), line
    assert parse_line("# comentário") is None and parse_line("   ") is None


def test_fase4_orcamento_emails__read_file_encodings(tmp_path):
    p = tmp_path / "orçamento.txt"
    p.write_bytes("tubo pneumático 12 mm ; 10\n\n# nota\ndisjuntor 16A\n".encode("cp1252"))
    assert read_file(p) == [{"descricao": "tubo pneumático 12 mm", "quantidade": 10},
                            {"descricao": "disjuntor 16A", "quantidade": None}]


def test_fase4_orcamento_emails__whole_list_processed(store, project):
    cfg = make_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    itens = parse_text("10 x tubo pneumático 12 mm\n4 x tubo 8mm\nabraçadeira 20mm")
    seen = []
    res = s.search_items(Engine(FakeProvider()), itens, on_item=seen.append)
    assert len(res) == 3 and len(seen) == 3
    assert res[0].resultados[0]["quantidade"] == 10 and res[1].pedido == "tubo 8mm"


def test_fase4_orcamento_emails__email_drafts_only_validated_without_price(store, project):
    db = store.db(project.id)
    base = {"marca": "Festo", "descricao": "Tubo PU", "confianca": "exato", "pedido": "x"}
    validate(db, dict(base, referencia="A-1", fornecedor="fornecedor1.pt", quantidade=10, preco=None))
    validate(db, dict(base, referencia="A-2", fornecedor="fornecedor1.pt", quantidade=None, preco=""))
    validate(db, dict(base, referencia="B-1", fornecedor="fabricante2.com", quantidade=2, preco=None))
    validate(db, dict(base, referencia="C-1", fornecedor="fornecedor1.pt", quantidade=1, preco="5 €"))
    groups = items_without_price(db.references())
    assert set(groups) == {"fornecedor1.pt", "fabricante2.com"}
    assert {r["referencia"] for r in groups["fornecedor1.pt"]} == {"A-1", "A-2"}
    drafts = build_drafts(db.references(), "Obra Teste")
    t = drafts["fornecedor1.pt"]
    assert "A-1" in t and "Festo" in t and "Tubo PU" in t and "10" in t and "(a indicar)" in t
    assert "C-1" not in t and "Obra Teste" in t
    db.save_request("fornecedor1.pt", t)
    assert db.requests()[0]["estado"] == "rascunho"


# ====================================================================================================================
# FASE5_FOTOS
# Fase 5: fotos (último recurso).
# ====================================================================================================================
def _s(store, project):
    cfg = make_cfg()
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))


def test_fase5_fotos__photo_description_goes_back_to_normal_search(store, project):
    prov = FakeProvider()
    desc, res = _s(store, project).search_photo(Engine(prov), Image(b"img", "image/jpeg"), "tubo da obra")
    assert desc["marca"] == "Festo" and desc["codigos"] == ["PUN-12X2-BL"]
    assert prov.calls == ["foto", "consultas", "extracao"]
    assert "PUN-12X2-BL" in res.pedido and res.resultados[0]["referencia"] == "PUN-12X2-BL"


def test_fase5_fotos__photo_disabled_without_vision(store, project):
    eng = Engine(FakeProvider(vision=False))
    assert not eng.supports_vision()
    with pytest.raises(LLMError, match="não suporta imagens"):
        _s(store, project).describe_photo(eng, Image(b"x"))


def test_fase5_fotos__photo_uses_other_engine_if_fallback_has_vision(store, project):
    a = FakeProvider("openai", "OpenRouter", vision=False)
    b = FakeProvider("claude", "Claude", vision=True)
    eng = Engine(a, b, fallback=True)
    assert eng.supports_vision()
    desc, _ = _s(store, project).describe_photo(eng, Image(b"x"))
    assert b.calls == ["foto"] and desc["tipo"] == "tubo pneumático"


# ====================================================================================================================
# FASE6_SYNC
# Fase 6: sincronização P2P (dois e três "PCs" na mesma máquina, sem mDNS).
# ====================================================================================================================
REF_SYNC = {"pedido": "p", "referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt",
       "descricao": "Tubo", "confianca": "exato"}


@pytest.fixture
def nodes(tmp_path):
    made = []

    def make(name, token="segredo"):
        store = ProjectStore(tmp_path / name / "projetos")
        svc = SyncService(store, SyncConfig(enabled=True, port=0, token=token, interval_s=3600),
                          state_path=tmp_path / name / "estado.json", use_mdns=False)
        svc.start()
        made.append(svc)
        return svc
    yield make
    for s in made:
        s.stop()
        s.store.close_all()


def test_fase6_sync__hmac():
    ts = str(time.time())
    assert verify("t", ts, "/a", sign("t", ts, "/a"))
    assert not verify("t", ts, "/a", sign("outro", ts, "/a"))
    assert not verify("t", str(time.time() - 3600), "/a", sign("t", str(time.time() - 3600), "/a"))


def test_fase6_sync__two_peers_sync_both_ways(nodes):
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra Partilhada")
    validate(a.store.db(p.id), REF_SYNC)
    assert b.pull_from("127.0.0.1", a.port) >= 2
    assert b.store.exists(p.id)
    assert b.store.db(p.id).references()[0]["referencia"] == "PUN-12X2-BL"
    # índice local (FTS/embeddings) reconstruído no par
    assert b.store.db(p.id).search_local("tubo festo")[0]["referencia"] == "PUN-12X2-BL"
    # alteração em B volta para A
    reject(b.store.db(p.id), dict(REF_SYNC, referencia="XYZ-1"))
    assert a.pull_from("127.0.0.1", b.port) >= 1
    assert "XYZ1" in a.store.db(p.id).rejected_set()
    # nada de novo -> 0 (idempotente, cursor guardado)
    assert a.pull_from("127.0.0.1", b.port) == 0


def test_fase6_sync__last_writer_wins_and_delete(nodes):
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra")
    rid = validate(a.store.db(p.id), REF_SYNC)
    b.pull_from("127.0.0.1", a.port)
    time.sleep(0.01)
    b.store.db(p.id).update_reference(rid, preco="9 €")
    time.sleep(0.01)
    a.store.db(p.id).update_reference(rid, preco="7 €")   # mais recente ganha
    a.pull_from("127.0.0.1", b.port)
    b.pull_from("127.0.0.1", a.port)
    assert a.store.db(p.id).references()[0]["preco"] == "7 €" == b.store.db(p.id).references()[0]["preco"]
    a.store.db(p.id).delete_reference(rid)
    b.pull_from("127.0.0.1", a.port)
    assert b.store.db(p.id).references() == []


def test_fase6_sync__relay_through_third_peer(nodes):
    """A -> B -> C: alterações retransmitidas não se perdem (cursor por changed_at local)."""
    a, b, c = nodes("A"), nodes("B"), nodes("C")
    p = a.store.create("Obra")
    c.pull_from("127.0.0.1", b.port)  # C já sincronizou com B (vazio) -> cursor avança
    time.sleep(0.01)
    validate(a.store.db(p.id), REF_SYNC)  # alteração antiga de A...
    time.sleep(1.2)
    b.pull_from("127.0.0.1", a.port)  # ...só chega a B mais tarde
    c.pull_from("127.0.0.1", b.port)
    assert c.store.exists(p.id) and c.store.db(p.id).references()[0]["referencia"] == "PUN-12X2-BL"


def test_fase6_sync__wrong_token_refused(nodes):
    a = nodes("A")
    b = nodes("B", token="outro")
    a.store.create("Obra")
    with pytest.raises(httpx.HTTPStatusError):
        b.pull_from("127.0.0.1", a.port)


def test_fase6_sync__no_token_no_sync(tmp_path):
    svc = SyncService(ProjectStore(tmp_path / "p"), SyncConfig(token=""), state_path=tmp_path / "s.json",
                      use_mdns=False)
    with pytest.raises(ValueError):
        svc.start()


def ao_mesmo_tempo(*operacoes, vezes=40) -> list[Exception]:
    """Corre cada operação(i) na sua thread, todas ao mesmo tempo. Devolve os erros."""
    erros, partida = [], threading.Barrier(len(operacoes))

    def correr(op):
        partida.wait(10)
        for i in range(vezes):
            try:
                op(i)
            except Exception as e:  # noqa: BLE001
                erros.append(e)

    ts = [threading.Thread(target=correr, args=(op,)) for op in operacoes]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert not any(t.is_alive() for t in ts)
    return erros


def test_fase6_sync__janela_pesquisa_e_rede_local_ao_mesmo_tempo(store, project):
    """Antes davam erros do SQLite, referências repetidas e mensagens perdidas."""
    db, outra = store.db(project.id), store.db(store.create("Outro PC").id)
    for i in range(20):
        outra.save_reference({"referencia": f"P-{i}", "fornecedor": "z"})
    recebidas = outra.changes_since(0)["referencias"]
    erros = ao_mesmo_tempo(
        *[lambda i: db.save_reference({"referencia": f"A-{i}", "fornecedor": "f"})] * 2,
        *[lambda i: db.reject({"referencia": f"R-{i}"})] * 2,
        lambda i: db.add_chat("utilizador", str(i)), lambda i: store.search_all("A-1"),
        lambda i: db.merge_rows("referencias", recebidas), lambda i: db.changes_since(0))
    assert erros == []
    refs = [r["referencia"] for r in db.references()]
    assert len(refs) == len(set(refs)) == 60 and len(db.rejected()) == 40
    assert [m["texto"] for m in db.chat_history()] == [str(i) for i in range(40)]


def test_fase6_sync__abrir_a_mesma_base_ao_mesmo_tempo_da_uma_so_ligacao(tmp_path, project, store):
    store.close_all()
    dbs = []
    assert ao_mesmo_tempo(*[lambda i: dbs.append(store.db(project.id))] * 8, vezes=1) == []
    assert len(set(map(id, dbs))) == 1


@pytest.mark.parametrize("classe", [ProjectDB, ProjectStore])
def test_fase6_sync__todas_as_operacoes_esperam_pela_sua_vez(classe):
    metodos = [n for n, f in vars(classe).items() if inspect.isfunction(f) and not n.startswith("__")]
    assert len(metodos) > 5 and [n for n in metodos if not hasattr(vars(classe)[n], "__wrapped__")] == []


@pytest.fixture
def apagado_em_b(nodes):
    """Projeto de A, já recebido em B e lá apagado: devolve (A, B, projeto)."""
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra Partilhada")
    validate(a.store.db(p.id), REF_SYNC)
    b.pull_from("127.0.0.1", a.port)
    Projetos(b.store).apagar(p.id)
    return a, b, p


def test_fase6_sync__projeto_apagado_nao_volta(apagado_em_b):
    a, b, p = apagado_em_b
    assert b.pull_from("127.0.0.1", a.port) == 0 and b.store.list() == []
    validate(a.store.db(p.id), dict(REF_SYNC, referencia="NOVA-1"))  # nem com alterações novas no outro PC
    assert b.pull_from("127.0.0.1", a.port) == 0 and b.store.list() == []
    assert not (b.store.base / p.id).exists()
    assert ProjectStore(b.store.base).deleted(p.id)  # e continua assim depois de reabrir o programa
    outro = a.store.create("Obra Nova")  # os outros projetos continuam a chegar
    b.pull_from("127.0.0.1", a.port)
    assert [x.id for x in b.store.list()] == [outro.id]


def test_fase6_sync__apagar_num_pc_nao_apaga_nos_outros(apagado_em_b):
    a, b, p = apagado_em_b
    a.pull_from("127.0.0.1", b.port)
    assert len(a.store.db(p.id).references()) == 1 and [x.nome for x in a.store.list()] == ["Obra Partilhada"]


def test_fase6_sync__projeto_que_se_quer_de_volta_chega_completo(apagado_em_b):
    a, b, p = apagado_em_b
    (b.store.base / "apagados.json").unlink()
    b.pull_from("127.0.0.1", a.port)
    assert [x.nome for x in b.store.list()] == ["Obra Partilhada"]
    assert [r["referencia"] for r in b.store.db(p.id).references()] == ["PUN-12X2-BL"]


@pytest.mark.parametrize("quando", ["antes de abrir", "a meio de gravar"])
def test_fase6_sync__apagado_enquanto_estava_a_ser_recebido(nodes, monkeypatch, quando):
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra")
    b.pull_from("127.0.0.1", a.port)
    receber = b.store.receive

    def apagar_entretanto(pid):
        if quando == "antes de abrir":
            b.store.delete(pid)
            return receber(pid)
        db = receber(pid)
        b.store.delete(pid)
        return db
    monkeypatch.setattr(b.store, "receive", apagar_entretanto)
    b.peers = {a.node_id: ("127.0.0.1", a.port)}
    b.sync_now()  # não rebenta: a sincronização continua viva
    assert b.store.list() == [] and not (b.store.base / p.id).exists()


def test_fase6_sync__pesquisa_a_meio_nao_ressuscita_o_projeto_apagado(store, project):
    store.delete(project.id)
    with pytest.raises(LookupError):
        store.db(project.id)
    assert store.list() == [] and not (store.base / project.id).exists()


@pytest.mark.parametrize("conteudo", ["", "{partido", "[]"])
def test_fase6_sync__lista_de_apagados_estragada_nao_impede_nada(store, project, conteudo):
    (store.base / "apagados.json").write_text(conteudo, encoding="utf-8")
    assert not store.deleted(project.id) and len(store.list()) == 1
    store.delete(project.id)
    assert store.deleted(project.id) and store.list() == []


TOKEN = "palavra-passe-da-obra"


@pytest.fixture
def cfg_com_token(tmp_path, monkeypatch):
    """config.json de uma versão antiga, com o token em claro: devolve (ficheiro, definições lidas)."""
    f = tmp_path / "config.json"
    f.write_text(json.dumps({"sync": {"enabled": True, "port": 47801, "token": TOKEN}}), encoding="utf-8")
    return f, Config.load(f)


def test_fase6_sync__token_em_claro_passa_para_o_ficheiro_encriptado(cfg_com_token):
    f, cfg = cfg_com_token
    segredos.abrir_token(cfg)
    assert cfg.sync.token == TOKEN and TOKEN not in f.read_text(encoding="utf-8")
    cifrado = segredos.key_path("partilha").read_bytes()
    assert TOKEN.encode() not in cifrado and TOKEN.encode() not in base64.b64decode(cifrado)
    outra_vez = Config.load(f)  # arranque seguinte
    assert outra_vez.sync.token == "" and (outra_vez.sync.enabled, outra_vez.sync.port) == (True, 47801)
    segredos.abrir_token(outra_vez)
    assert outra_vez.sync.token == TOKEN


def test_fase6_sync__sem_conseguir_encriptar_o_token_nao_se_perde(cfg_com_token, monkeypatch):
    def falha(*a):
        raise OSError("DPAPI falhou")
    monkeypatch.setattr(segredos, "_encrypt", falha)
    f, cfg = cfg_com_token
    segredos.abrir_token(cfg)
    assert cfg.sync.token == TOKEN and Config.load(f).sync.token == TOKEN


def test_fase6_sync__token_nunca_vai_para_o_config_nem_para_o_texto_das_definicoes(tmp_path):
    cfg = Config(sync=SyncConfig(enabled=True, token=TOKEN))
    cfg.save(tmp_path / "c.json")
    assert TOKEN not in (tmp_path / "c.json").read_text(encoding="utf-8") and TOKEN not in repr(cfg)
    assert cfg.sync.token == TOKEN  # continua a servir enquanto o programa está aberto


def test_fase6_sync__guardar_nas_definicoes_encripta_muda_e_apaga_o_token():
    s = definicoes(Config())
    for token in (TOKEN, "outra-palavra"):
        novo = copy.deepcopy(s.cfg)
        novo.sync.token = token
        s.guardar(novo)
        assert segredos.load_api_key("partilha") == token
    s.mudar_nivel("low")  # guardar outra coisa não mexe no token
    assert segredos.load_api_key("partilha") == "outra-palavra"
    novo = copy.deepcopy(s.cfg)
    novo.sync.token = ""
    s.guardar(novo)
    assert not segredos.key_path("partilha").exists()


def test_fase6_sync__campo_do_token_tapado_ate_se_pedir(qapp):
    d = SettingsDialog(definicoes(Config(sync=SyncConfig(token=TOKEN))))
    assert d.s_token.echoMode() == QLineEdit.Password and d.s_token.text() == TOKEN
    (mostrar,) = [c for c in d.findChildren(QCheckBox) if c.text() == "Mostrar"]
    mostrar.click()
    assert d.s_token.echoMode() == QLineEdit.Normal
    mostrar.click()
    assert d.s_token.echoMode() == QLineEdit.Password
    d._collect()
    assert d.cfg.sync.token == TOKEN
    d.deleteLater()


# ====================================================================================================================
# CATALOGO_FONTES
# Módulos de fontes (um por site) e índice local do catálogo, com uma Sonepar simulada (sem internet).
# ====================================================================================================================
S = "https://loja.sonepar.pt"
PRODUTOS = {
    "/produtos/w02/01/01/disjuntor-16-a-curva-c-6-ka-1p_103522": ("ABB - Disjuntor 16 A, curva C, 6 kA, 1p",
                                                                  "2CDS211001R0164", "103522"),
    "/produtos/w02/01/01/disjuntor-16-a-curva-d-6-ka-1p_103999": ("ABB - Disjuntor 16 A, curva D, 6 kA, 1p",
                                                                  "2CDS211001R0161", "103999"),
    "/produtos/w02/01/01/disjuntor-25-a-curva-c-6-ka-1p_103530": ("ABB - Disjuntor 25 A, curva C, 6 kA, 1p",
                                                                  "2CDS211001R0254", "103530"),
    "/produtos/w03/02/01/tomada-schuko-branca_804280": ("Efapel - 37131 CBR TOMADA SCHUKO BRANCA", "37131CBR", "804280"),
}
# produto cuja página não mostra a referência, mas a ficha técnica (PDF) sim
SEM_REF = "/produtos/w01/01/01/3rt2936-4ea2-contactor_248623"
# listagem da categoria w02/01/01 (bloco JSON como na loja): o disjuntor de 25 A já não existe
LISTAGEM = {"w02/01/01": [
    {"reference": "103522", "externalReference": "2CDS211001R0164", "brandName": "ABB",
     "name": "Disjuntor 16 A, curva C, 6 kA, 1p", "subFamilyName": "Disjuntores Modulares",
     "url": S + "/produtos/w02/01/01/disjuntor-16-a-curva-c-6-ka-1p_103522"},
    {"reference": "103999", "externalReference": "2CDS211001R0161", "brandName": "ABB",
     "name": "Disjuntor 16 A, curva D, 6 kA, 1p", "subFamilyName": "Disjuntores Modulares",
     "url": S + "/produtos/w02/01/01/disjuntor-16-a-curva-d-6-ka-1p_103999"},
    {"reference": "103600", "externalReference": "MOBIWAYXV3G2,5PT250M", "brandName": "Nexans",
     "name": "ROLO 250M XV 3G2,5 PT CPR MOBIWAY", "subFamilyName": "Disjuntores Modulares",
     "url": S + "/produtos/w02/01/01/rolo-250m-xv-3g2-5_103600"},
]}


def pdf_com(operadores: bytes) -> bytes:
    corpo = zlib.compress(operadores)
    return (b"%PDF-1.4\n1 0 obj\n<< /Length " + str(len(corpo)).encode() + b" /Filter /FlateDecode >>\nstream\n" + corpo
            + b"\nendstream\nendobj\n%%EOF")


def sonepar_transport(log=None):
    def handler(req: httpx.Request):
        path = req.url.path
        if log is not None:
            log.append(path)
        if path == "/robots.txt":
            return httpx.Response(404)
        if path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=(
                "<html><body><a href='/produtos/w02/01/01'>Disjuntores Modulares</a>"
                "<a href='/produtos/w03/02/01'>Aparelhagem Saliente</a></body></html>"))
        if path == "/sitemap.xml":
            return httpx.Response(200, headers={"content-type": "text/xml"},
                                  text=f"<sitemapindex><sitemap><loc>{S}//sitemap1.xml</loc></sitemap></sitemapindex>")
        if path == "//sitemap1.xml":
            locs = "".join(f"<url><loc>{S}{p}</loc></url>" for p in PRODUTOS)
            return httpx.Response(200, headers={"content-type": "text/xml"},
                                  text=f"<urlset><url><loc>{S}/</loc></url>{locs}</urlset>")
        if path.startswith("/productimages/") and path.endswith(".pdf"):
            return httpx.Response(200, headers={"content-type": "application/pdf"},
                                  content=pdf_com(b"BT /F1 9 Tf (3RT29364EA2) Tj [(P\\341gina) -250 (1/2)] TJ ET"))
        if path == SEM_REF:
            return httpx.Response(200, headers={"content-type": "text/html"}, text=(
                "<html><head><title>3RT2936-4EA2 CONTACTOR | Sonepar Portugal</title></head><body><main>"
                "<h1>3RT2936-4EA2 CONTACTOR</h1><p>Siemens - Contactor auxiliar Ref. Sonepar 248623</p>"
                "<div>Ficha técnica do produto</div><a href='/productimages/MD22_248623.pdf'></a></main></body></html>"))
        cat = path.removeprefix("/produtos/").split("/pagina/")[0]
        if cat in LISTAGEM:
            dados = json.dumps(LISTAGEM[cat])
            return httpx.Response(200, headers={"content-type": "text/html"}, text=(
                f"<html><body><script id=\"v-products\" type=\"application/json\">{dados}</script></body></html>"))
        if path in PRODUTOS:
            nome, ref, cod = PRODUTOS[path]
            titulo = nome.split(" - ", 1)[1]
            return httpx.Response(200, headers={"content-type": "text/html"}, text=(
                f"<html><head><title>{titulo} | Sonepar Portugal</title></head><body><main><h1>{titulo}</h1>"
                f"<p>{nome} Ref. fabricante {ref} Ref. Sonepar {cod} GTIN 4016779631181</p>"
                f"<div>Ficha técnica do produto</div><a href='/productimages/MD22_{cod}.pdf'></a></main></body></html>"))
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def sonepar_cfg() -> Config:
    cfg = Config()
    cfg.sites = [Site("loja.sonepar.pt", S + "/pesquisa/?q={q}")]
    cfg.web.paginas_por_site = 3
    return cfg


# ---------------------------------------------------------------- módulos de fontes
def test_catalogo_fontes__registry_picks_site_module_or_generic():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    assert isinstance(fonte_para(Site("loja.sonepar.pt"), web), Sonepar) and "loja.sonepar.pt" in MODULOS
    outro = fonte_para(Site("outra-loja.pt"), web)
    assert type(outro) is Fonte and not outro.tem_catalogo


def test_catalogo_fontes__sonepar_catalog_from_sitemap_with_category_names():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    entradas = list(Sonepar(sonepar_cfg().sites[0], web).catalogo())
    assert len(entradas) == 4  # a página inicial do mapa não é produto
    e = next(x for x in entradas if x.codigo_loja == "103522")
    assert e.nome == "disjuntor 16 a curva c 6 ka 1p" and e.categoria == "Disjuntores Modulares"


def test_catalogo_fontes__sonepar_product_reads_manufacturer_ref_brand_and_shop_code():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    p = Sonepar(sonepar_cfg().sites[0], web).ler_produto(S + "/produtos/w03/02/01/tomada-schuko-branca_804280")
    assert p.referencia == "37131CBR" and p.marca == "Efapel" and p.codigo_loja == "804280"
    assert p.datasheet.endswith("MD22_804280.pdf")


# ---------------------------------------------------------------- robots.txt
@pytest.mark.parametrize("regras, url, permitido", [
    ("Disallow: /*searchTerm=", "/web/c/?searchTerm=disjuntor", False),  # o leitor do Python ignorava os "*"
    ("Disallow: /*searchTerm=", "/web/c/?x=1", True),
    ("Disallow: /cart$", "/cart", False), ("Disallow: /cart$", "/cartoes", True),
    ("Disallow: /search", "/search?text=x", False), ("Disallow: /search", "/a/search", True),
    ("Disallow: /*.pdf$", "/fichas/a.pdf", False), ("Disallow: /*.pdf$", "/fichas/a.pdf?v=2", True),
    ("Disallow: /a\nAllow: /a/b", "/a/b/c", True), ("Allow: /a\nDisallow: /a/b", "/a/b/c", False),  # a mais comprida
    ("Allow: /a\nDisallow: /a", "/a", True),  # empate: permite
    ("Disallow:", "/x", True), ("Disallow: /", "/x", False), ("Disallow: /   # tudo", "/x", False),
    ("Disallow: /preços", "/pre%C3%A7os/1", False), ("Disallow: /a.b", "/axb", True),
])
def test_catalogo_fontes__robots_rules_follow_the_standard(regras, url, permitido):
    assert Robots("User-agent: *\n" + regras).permite(PROGRAMA, "https://x.pt" + url) is permitido


def test_catalogo_fontes__robots_groups_by_program_name():
    r = Robots("\ufeffUser-Agent: outro\nUser-agent: pesquisareferencias/2\nDisallow: /so-nos\n\n"
               "User-agent: *\nDisallow: /\n\nSitemap: https://x.pt/s.xml")
    assert r.permite(PROGRAMA, "https://x.pt/livre") and not r.permite(PROGRAMA, "https://x.pt/so-nos/1")
    assert not r.permite("mais-um", "https://x.pt/livre") and not r.permite("outro", "https://x.pt/so-nos")
    assert Robots("").permite(PROGRAMA, "https://x.pt/") and Robots("<html>erro</html>").permite(PROGRAMA, "https://x.pt/a")


def test_catalogo_fontes__robots_redirect_is_followed_only_inside_allowed_sites():
    def ler(destino):
        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(301, headers={"location": destino})
            return httpx.Response(200, text="User-agent: *\nDisallow: /privado")
        return WebSearcher(make_cfg(), transport=httpx.MockTransport(handler))._robots_ok("https://fornecedor1.pt/privado/1")
    assert ler("https://www.fornecedor1.pt/regras.txt") is False
    assert ler("https://outro-site.pt/regras.txt") is True  # não se sai dos sites permitidos: conta como não existir


# ---------------------------------------------------------------- kaiserkraft: só catálogo, sem pesquisa no site
KK = "https://www.kaiserkraft.pt"
KK_CARRO = KK + "/carros/carros-de-plataforma/carro-de-plataforma-km731/cxlxa-1000-x-600-x-1000-mm/p/M4955233/"
KK_QUADRO = KK + "/whiteboard-silva-movel-smit-visual/b/S33581539/"


def kk_transport(log):
    paginas = {KK_CARRO: ("Carro de plataforma KM731 – Kongamek: CxLxA 1000 x 600 x 1000 mm", "527024 49", "1.295,-"),
               KK_QUADRO: ("Estante em aço", "159638 49", "99,50")}

    def handler(req: httpx.Request):
        url = str(req.url)
        log.append(url)
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /search\nDisallow: /*?text=")
        if req.url.path == "/sitemap.xml":
            return httpx.Response(200, text=f"<loc>{KK}/sitemaps/CATEGORY-pt.xml</loc><loc>{KK}/sitemaps/PRODUCT-pt-0.xml</loc>")
        if "PRODUCT" in url:
            return httpx.Response(200, text="".join(f"<url><loc><![CDATA[{u}]]></loc></url>"
                                                    for u in (KK_CARRO, KK_CARRO, KK_QUADRO, KK + "/ajuda/w/x/")))
        if url in paginas:
            titulo, artigo, preco = paginas[url]
            return httpx.Response(200, headers={"content-type": "text/html"}, text=(
                f"<html><head><title>{titulo} | kaiserkraft</title></head><body><main><h1>{titulo}</h1>"
                f"<p>Nº: {artigo}</p><p>Envio gratuito a partir de 150 € (s/IVA)</p>"
                f"<p>{preco} € Preço / unid. (Preço s/IVA)</p></main></body></html>"))
        return httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.fixture
def kk(monkeypatch, tmp_path):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    cfg, log = Config(sites=[Site("kaiserkraft.pt")]), []
    return cfg, log, Leitor(cfg, transport=kk_transport(log))


def test_catalogo_fontes__kaiserkraft_catalog_and_product(kk):
    cfg, log, web = kk
    f = fonte_para(cfg.sites[0], web)
    assert isinstance(f, Kaiserkraft)
    assert [(e.codigo_loja, e.nome, e.categoria) for e in f.catalogo()] == [
        ("M4955233", "carro de plataforma km731 cxlxa 1000 x 600 x 1000 mm", "carros carros de plataforma"),
        ("S33581539", "whiteboard silva movel smit visual", "")]  # sem repetidos nem páginas que não são produtos
    p = f.ler_produto(KK_CARRO)
    assert (p.referencia, p.marca, p.preco) == ("527024 49", "Kongamek", "1.295,00 € s/IVA")
    assert confirmar_preco(p.preco, p.texto) == (p.preco, True)
    q = f.ler_produto(KK_QUADRO)
    assert (q.referencia, q.marca, q.preco) == ("159638 49", None, "99,50 € s/IVA")  # sem marca no título: não se inventa
    assert f.ler_produto(KK_CARRO).texto.count("Número de artigo para encomenda") == 1


@pytest.mark.parametrize("com_motor", [False, True])
def test_catalogo_fontes__kaiserkraft_never_uses_the_forbidden_search(kk, store, project, com_motor):
    cfg, log, web = kk
    s = Searcher(cfg, store, project.id, ligacoes(), web=web)
    motor = Engine(FakeProvider(extraction={"resultados": [{"referencia": "527024 49", "fonte": 1, "marca": "Kongamek",
                                                            "confianca": "exato"}]}))

    def procurar(q):
        return s.search_item(motor, q) if com_motor else s.search_without_engine(q)
    r = procurar("carro de plataforma 1000 x 600")
    assert r.resultados[0]["referencia"] == "527024 49" and r.avisos == []
    r = procurar("831803")  # um código: o catálogo não o conhece, e diz-se porquê
    assert not r.encontrado and any("não por código" in a for a in r.avisos)
    n = len(log)
    r = procurar("disjuntor 1P 16A curva C plataforma")  # vagamente parecido: nem abre as páginas
    assert not r.encontrado and len(log) == n
    assert not [u for u in log if "search" in u or "text=" in u or "pesquisa" in u]


def test_catalogo_fontes__site_test_uses_the_module_when_search_is_forbidden(kk):
    cfg, log, web = kk
    assert web.test_site(cfg.sites[0]).startswith("OK: lê o catálogo público")
    assert "respondem HTTP 404" in Leitor(cfg, transport=httpx.MockTransport(lambda r: httpx.Response(
        200 if "PRODUCT" in str(r.url) or r.url.path == "/sitemap.xml" else 404,
        text=f"<loc>{KK}/sitemaps/PRODUCT-0.xml</loc><loc>{KK_CARRO}</loc>"))).test_site(cfg.sites[0])


# ---------------------------------------------------------------- UNIS: catálogo só de códigos, peças recondicionadas
UNIS = "https://www.unisgroup.com/pt-pt"
UNIS_PLC, UNIS_NOVO, UNIS_SO_REP = (f"{UNIS}/produtos/{c}" for c in ("6es7138-4ca00-0aa0", "bus3-15-30-31-010", "xvb-l0m4"))


def unis_transport(log):
    usado = "Recondicionados Produto reutilizável, porque foi limpo e testado. Por exemplo, podem faltar manuais. "
    novo = "Novo Produto novo na caixa com selo original de fábrica. "
    paginas = {UNIS_PLC: ("6ES7138-4CA00-0AA0", "Siemens", usado + "Preço 12,00 € sem IVA"),
               UNIS_NOVO: ("BUS3-15/30-31-010", "Diversen", novo + "Preço 1 402,00 € sem IVA"),
               UNIS_SO_REP: ("XVB L0M4", "Schneider", "")}

    def handler(req: httpx.Request):
        url = str(req.url)
        log.append(url)
        if url.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /*?search=*")
        if url == UNIS + "/sitemap.xml":
            return httpx.Response(200, text=f"<loc>{UNIS}/sitemap/a-1.xml.gz</loc>")
        if url.endswith(".xml.gz"):
            locs = "".join(f"<url><loc>{u}</loc></url>" for u in (UNIS + "/sobre", UNIS_PLC, UNIS_NOVO, UNIS_SO_REP))
            return httpx.Response(200, content=gzip.compress(locs.encode()),
                                  headers={"content-type": "application/octet-stream"})
        if url not in paginas:
            return httpx.Response(404)
        ref, marca, venda = paginas[url]
        dados = {"@type": "Product", "name": ref, "mpn": ref + "-repair", "brand": {"name": marca},
                 "category": "Home > Produtos > PLC", "offers": [{"price": 999, "priceCurrency": "EUR"}]}
        return httpx.Response(200, headers={"content-type": "text/html"}, text=(
            f"<html><head><title>{ref}</title><script type='application/ld+json'>{json.dumps(dados)}</script></head><body>"
            f"<main><h1>{ref}</h1><p>{marca} Ignorar galeria de imagens {venda} O seu produto tem anomalias? Reparação "
            f"Iremos proceder à reparação. Preço 135,00 € sem IVA Novo Produtos novos em caixa. {usado}Informações de produto "
            f'"{ref}" Altura: 119 mm Marca: {marca.upper()} Fechar menu 0 de 0 avaliações</p></main></body></html>'))
    return httpx.MockTransport(handler)


@pytest.fixture
def unis(monkeypatch, tmp_path):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    cfg, log = Config(sites=[Site("unisgroup.com")]), []
    return cfg, log, Leitor(cfg, transport=unis_transport(log))


def test_catalogo_fontes__unis_product_state_and_sale_price(unis):
    cfg, log, web = unis
    f = fonte_para(cfg.sites[0], web)
    assert isinstance(f, Unis) and [e.url for e in f.catalogo()] == [UNIS_PLC, UNIS_NOVO, UNIS_SO_REP]
    p = f.ler_produto(UNIS_PLC)
    assert (p.referencia, p.marca, p.preco, p.estado) == ("6ES7138-4CA00-0AA0", "Siemens", "12,00 € s/IVA", "recondicionado")
    assert p.nome == "PLC 6ES7138-4CA00-0AA0" and "119 mm" in p.texto
    assert confirmar_preco("12,00 € s/IVA", p.texto)[1] and not confirmar_preco("135,00 €", p.texto)[1]  # o da reparação
    n = f.ler_produto(UNIS_NOVO)
    assert (n.referencia, n.marca, n.preco, n.estado) == ("BUS3-15/30-31-010", None, "1.402,00 € s/IVA", "")
    assert confirmar_preco(n.preco, n.texto) == (n.preco, True) and "DIVERSEN" not in n.texto
    r = f.ler_produto(UNIS_SO_REP)
    assert r.preco is None and "só reparação" in r.estado
    assert f.ler_produto(UNIS_PLC).texto == p.texto  # ler outra vez não estraga
    assert web.test_site(cfg.sites[0]).startswith("OK: lê o catálogo público")


def test_catalogo_fontes__unis_unknown_layout_is_never_shown_as_new():
    p = Page(url=UNIS_PLC, domain="unisgroup.com", texto="ABC-123 Preço 5 €", produto={"nome": "ABC-123", "preco": 9})
    p = Unis(Site("unisgroup.com"), None).afinar(p)
    assert p.estado and "preco" not in p.produto


@pytest.mark.parametrize("com_motor", [False, True])
@pytest.mark.parametrize("pedido", ["6ES7138-4CA00-0AA0", "6es71384ca000aa0", "módulo de potência siemens 6ES7138-4CA00-0AA0 para ET200S"])
def test_catalogo_fontes__unis_finds_codes_and_flags_refurbished(unis, store, project, com_motor, pedido):
    cfg, log, web = unis
    s = Searcher(cfg, store, project.id, ligacoes(), web=web)
    motor = Engine(FakeProvider(extraction={"resultados": [{"referencia": "6ES7138-4CA00-0AA0", "fonte": 1, "marca": "Siemens",
                                                            "preco": "12,00 € s/IVA", "confianca": "exato"}]}))
    res = s.search_item(motor, pedido) if com_motor else s.search_without_engine(pedido)
    r = res.resultados[0]
    assert (r["referencia"], r["confianca"], r["preco"]) == ("6ES7138-4CA00-0AA0", FALTA_CONFIRMAR, "12,00 € s/IVA")
    assert "(recondicionado)" in r["descricao"] and "recondicionado" in r["duvida"]  # mesmo que o motor não o diga
    assert not [u for u in log if "search" in u or "?" in u]


def test_catalogo_fontes__unis_says_it_only_knows_codes(unis, store, project):
    cfg, log, web = unis
    s = Searcher(cfg, store, project.id, ligacoes(), web=web)
    r = s.search_without_engine("disjuntor 1P 16A curva C")
    assert not r.encontrado and any("não por palavras" in a for a in r.avisos)
    r = s.search_without_engine("6ES7999-9XX99-9XX9")
    assert not r.encontrado and r.avisos == []  # procurou-se; não existe


def test_regras__new_part_wins_over_the_refurbished_one():
    usada = candidate("X", None, "ABC-123", None, "usados.pt", "ABC-123", "https://usados.pt/1", score=2.0, estado="recondicionado")
    nova = candidate("X", None, "ABC123", None, "novos.pt", "ABC-123", "https://novos.pt/1", score=1.5)
    r = rank_candidates([usada, nova], "ABC-123")  # pedido pelo código: as duas são esta referência
    assert len(r) == 1 and r[0]["fornecedor"] == "novos.pt" and "recondicionado" not in r[0]["duvida"]
    assert r[0]["confianca"] == IGUAL and not [k for k in r[0] if k.startswith("_")]


def test_texto__codes_inside_a_request():
    c = codigos_em("autómato siemens 6ES7138-4CA00-0AA0, novo")
    assert "6ES7138-4CA00-0AA0" in c and not [x for x in codigos_em("cabo 3G2,5 preto") if x == "cabo"]
    assert "XVB L0M4" in codigos_em("sinalizador XVB L0M4") and "16A" not in codigos_em("disjuntor 16A 10000")


# ---------------------------------------------------------------- índice local
def test_catalogo_fontes__tokens_keep_measures_curves_and_codes():
    assert tokens("Disjuntor 1P 16 A curva C") == ["disjuntor", "1p", "16a", "curvac"]
    assert tokens("contactor 9A 24 VDC") == ["contactor", "9a", "24v", "dc"]
    assert "h07vk" in tokens("cabo H07V-K") and "h07vk" in tokens("cabo h07v k fv 25")  # K (flexível) conta
    assert tokens("cabo XV 3G2,5 0,6/1kV") == ["cabo", "xv", "3g25", "061kv"]
    assert "3g25" in tokens("cabo-xv-3g25-cr-061kv-bobina-cpr")  # endereço da loja: sem vírgula


def test_catalogo_fontes__decimal_measures_match_addresses_without_comma():
    pedido = tokens("fio H07V-K 2,5mm2 azul")
    endereco = pontuar(pedido, set(tokens("cabo h07v k fv 25 azul bobina cpr")))  # sem vírgula: 2,5 ou 25?
    assert 0.75 <= endereco < 1.0
    assert pontuar(pedido, set(tokens("Fio H07V-K FV 2,5 Azul CPR")), so_endereco=False) == 1.0
    assert pontuar(pedido, set(tokens("Fio H07V-U V 2,5 Azul")), so_endereco=False) < 1.0  # rígido não é flexível


def test_catalogo_fontes__full_names_tell_2_5_from_25():
    p25, p2 = tokens("cabo H07V-K 25mm2"), tokens("cabo H07V-K 2,5mm2")
    n25, n2 = set(tokens("Cabo H07V-K FV 25 Azul")), set(tokens("Fio H07V-K FV 2,5 Azul"))
    assert pontuar(p25, n25, so_endereco=False) == 1.0 and pontuar(p25, n2, so_endereco=False) < 0.75
    assert pontuar(p2, n2, so_endereco=False) == 1.0 and pontuar(p2, n25, so_endereco=False) < 0.75


def test_catalogo_fontes__scoring_penalizes_different_measure_and_curve():
    pedido = tokens("disjuntor 1P 16A curva C")
    certo = pontuar(pedido, set(tokens("disjuntor 16 a curva c 6 ka 1p")))
    outra_corrente = pontuar(pedido, set(tokens("disjuntor 25 a curva c 6 ka 1p")))
    outra_curva = pontuar(pedido, set(tokens("disjuntor 16 a curva d 6 ka 1p")))
    assert certo == 1.0 and outra_corrente < certo and outra_curva < certo
    assert pontuar(tokens("disjuntor"), set(tokens("disj 10ka 1p 16a"))) == 1.0  # abreviatura da loja


def test_catalogo_fontes__catalog_build_search_and_keeps_old_index_if_new_is_empty(tmp_path):
    cat = Catalogo("loja.teste", tmp_path)
    assert cat.precisa_atualizar()
    n = cat.substituir([EntradaCatalogo(S + p, p.rsplit("/", 1)[1].rsplit("_", 1)[0].replace("-", " "), c)
                        for p, (_, _, c) in PRODUTOS.items()])
    assert n == 4 and not cat.precisa_atualizar()
    top = cat.pesquisar("disjuntor de 16 amperes curva C")
    assert top[0]["codigo_loja"] == "103522"
    with pytest.raises(RuntimeError):
        cat.substituir([])
    assert cat.total() == 4
    cat.close()


def test_catalogo_fontes__sonepar_reads_category_listing_with_manufacturer_ref():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    son = Sonepar(sonepar_cfg().sites[0], web)
    assert son.categoria_de(S + "/produtos/w02/01/01/x_1") == "w02/01/01"
    entradas, tem_mais = son.listar_categoria("w02/01/01", 1)
    assert not tem_mais and len(entradas) == 3
    e = entradas[2]
    assert e.referencia == "MOBIWAYXV3G2,5PT250M" and e.marca == "Nexans" and e.codigo_loja == "103600"
    with pytest.raises(RuntimeError):  # sem o bloco de dados não se tira conclusão nenhuma
        son.listar_categoria("w09/09/09", 1)


def _indice_do_mapa(tmp_path) -> Catalogo:
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo(S + p, p.rsplit("/", 1)[1].rsplit("_", 1)[0].replace("-", " "), c,
                                    cat=p.split("/")[2] + "/" + p.split("/")[3] + "/" + p.split("/")[4])
                    for p, (_, _, c) in PRODUTOS.items()])
    return cat



def test_catalogo_fontes__marca_com_palavra_comum_nao_se_reconhece_por_ela(tmp_path, monkeypatch):
    """ "LED" está no nome de muitos produtos de outras marcas: não é a marca Led Group, e os projetores LED de outras
    marcas não descem por isso (regra 2.7)."""
    valores(monkeypatch, marca_palavra_comum=3)
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo(f"{S}p/{i}", nome, str(i), "Iluminação", marca) for i, (nome, marca) in enumerate((
        ("Projetor LED 30W 6000K IP65", "Opple"),
        ("Holofote LED 50W 4000K", "Philips"),
        ("Sinalizador LED verde 230V AC", "Hager"),
        ("Fita LED 5 m 24V", "Ledvance"),
        ("Painel 60x60 40W", "Led Group"),
        ("Contactor 9A 230V AC", "Schneider Electric"),
        ("Botão Grupo Fusion", "Fusion"),
    ))])
    assert cat.marcas_em("projetor led 30W 6000K 230V AC") == []
    assert cat.marcas_em("contactor 9A schneider") == ["schneider"]
    assert cat.marcas_em("botão fusion") == ["fusion"]                    # só nos produtos da marca: é a marca
    assert cat.pesquisar("projetor led 30W 6000K", 1)[0]["marca"] == "Opple"
    valores(monkeypatch, marca_palavra_comum=20)
    cat2 = Catalogo("loja.teste2", tmp_path)
    cat2.substituir([EntradaCatalogo(f"{S}q/1", "Painel 60x60 40W", "1", "", "Led Group"),
                     EntradaCatalogo(f"{S}q/2", "Projetor LED 30W", "2", "", "Opple")])
    assert cat2.marcas_em("painel led") == ["led"]                       # poucos produtos: ainda é a marca

def test_catalogo_fontes__listing_completes_index_and_marks_missing_products(tmp_path):
    cat = _indice_do_mapa(tmp_path)
    entradas = [EntradaCatalogo(d["url"], d["name"], d["reference"], d["subFamilyName"], d["brandName"],
                                d["externalReference"], "w02/01/01", EXISTE) for d in LISTAGEM["w02/01/01"]]
    assert cat.proxima_pagina("w02/01/01") == 1
    cat.guardar_listagem("w02/01/01", 1, entradas[:2], tem_mais=True)
    assert cat.proxima_pagina("w02/01/01") == 2
    cat.guardar_listagem("w02/01/01", 2, entradas[2:], tem_mais=False)
    assert cat.proxima_pagina("w02/01/01") is None  # lida toda há pouco tempo
    estados = {r[0]: r[1] for r in cat.conn.execute("SELECT codigo_loja, estado FROM produtos")}
    assert estados["103530"] == INEXISTENTE and estados["103522"] == EXISTE and estados["103600"] == EXISTE
    assert estados["804280"] == 0  # outra categoria: não se mexe
    assert not any(h["codigo_loja"] == "103530" for h in cat.pesquisar("disjuntor 25A curva C"))
    top = cat.pesquisar("cabo XV 3G2,5")[0]  # o nome completo da listagem já conta
    assert top["codigo_loja"] == "103600" and top["referencia"] == "MOBIWAYXV3G2,5PT250M"
    assert cat.por_referencia("2cds211001r0164")[0]["codigo_loja"] == "103522"
    # refazer a lista completa mantém o que as listagens mostraram
    cat.substituir([EntradaCatalogo(S + p, "x", c) for p, (_, _, c) in PRODUTOS.items()])
    r = cat.conn.execute("SELECT nome, referencia, estado FROM produtos WHERE codigo_loja='103522'").fetchone()
    assert tuple(r) == ("Disjuntor 16 A, curva C, 6 kA, 1p", "2CDS211001R0164", EXISTE)
    assert cat.total() == 5  # o produto só visto na listagem também fica
    cat.close()


def test_catalogo_fontes__empty_listing_never_marks_whole_category_missing(tmp_path):
    cat = _indice_do_mapa(tmp_path)
    cat.guardar_listagem("w02/01/01", 1, [], tem_mais=False)
    assert not cat.conn.execute("SELECT COUNT(*) FROM produtos WHERE estado=?", (INEXISTENTE,)).fetchone()[0]
    cat.close()


def test_catalogo_fontes__old_index_is_migrated_and_rebuilt(tmp_path):
    con = sqlite3.connect(tmp_path / "loja.teste.db")
    con.executescript("CREATE TABLE produtos(url TEXT PRIMARY KEY, nome TEXT, codigo_loja TEXT, categoria TEXT, "
                      "marca TEXT, termos TEXT); CREATE TABLE meta(chave TEXT PRIMARY KEY, valor TEXT);"
                      "INSERT INTO produtos VALUES('u','n','1','','','n'); INSERT INTO meta VALUES('atualizado','9e99');")
    con.close()
    cat = Catalogo("loja.teste", tmp_path)
    assert cat.precisa_atualizar()  # colunas novas: o índice é refeito na próxima pesquisa
    cat.close()


# ---------------------------------------------------------------- ficha técnica (PDF)
def test_catalogo_fontes__pdf_text_and_ref_only_when_unambiguous():
    texto = texto_pdf(pdf_com(b"BT (Part number: 5SY4116-7) Tj (Lote 20240117) Tj ET"))
    assert "5SY4116-7" in texto
    assert ref_from_datasheet(texto, "Disjuntor", "https://x/p_1") == "5SY4116-7"  # com rótulo
    cab = texto_pdf(pdf_com(b"BT (3RT29364EA2) Tj (P\\341gina 1/2) Tj (ABC12345X) Tj ET"))
    url = S + SEM_REF
    assert ref_from_datasheet(cab, "3RT2936-4EA2 CONTACTOR", url) == "3RT29364EA2"  # igual ao nome/endereço
    assert ref_from_datasheet(cab, "Contactor", "https://x/contactor_1") is None  # nada confirma: não inventa
    assert texto_pdf(b"isto nao e um pdf") == ""


def test_catalogo_fontes__product_without_ref_on_page_uses_datasheet():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    p = Sonepar(sonepar_cfg().sites[0], web).ler_produto(S + SEM_REF)
    assert p.referencia == "3RT29364EA2" and p.ref_da_ficha


def test_catalogo_fontes__missing_product_page_is_flagged():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    p = Sonepar(sonepar_cfg().sites[0], web).ler_produto(S + "/produtos/w02/01/01/ja-nao-existe_1")
    assert p is not None and p.inexistente and not p.referencia


# ---------------------------------------------------------------- pesquisa sem chave com catálogo
def test_catalogo_fontes__search_without_engine_uses_site_catalog(store, project, tmp_path, monkeypatch):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    log = []
    cfg = sonepar_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=sonepar_transport(log)))
    r = s.search_without_engine("disjuntor de um polo de 16 amperes curva C", 4)
    top = r.resultados[0]
    assert top["referencia"] == "2CDS211001R0164" and top["marca"] == "ABB" and top["confianca"] == IGUAL
    assert top["pedido"] == "disjuntor de um polo de 16 amperes curva C" and top["quantidade"] == 4
    assert "catálogo" in top["duvida"]
    assert not any("/pesquisa/" in p for p in log)  # nem precisou da pesquisa (fraca) da loja
    n = len(log)
    s.search_without_engine("tomada schuko branca")
    assert not any("sitemap" in p for p in log[n:])  # o catálogo já estava feito: não volta a descarregar
    def leu_listagem():
        return any(p.startswith("/produtos/w02/01/01") and "_" not in p for p in log)
    assert not leu_listagem()  # não faz esperar pela resposta: fica para depois
    s.completar_catalogo(threading.Event())
    assert leu_listagem()
    r = s.search_without_engine("disjuntor 25A curva C")  # o de 25 A já não está na listagem
    assert all(x.get("referencia") != "2CDS211001R0254" for x in r.resultados)
    r = s.search_without_engine("2CDS211001R0164")  # código: o índice conhece a referência
    assert r.resultados[0]["referencia"] == "2CDS211001R0164" and r.resultados[0]["confianca"] == IGUAL
    s.web.close()


def test_catalogo_fontes__full_listing_name_replaces_ambiguous_address_name(tmp_path):
    cat = Catalogo("loja.teste", tmp_path)
    url = S + "/produtos/w02/01/01/smissline-disjuntor-16-a-curva-c_9"  # o endereço perdeu a vírgula de "1,6 A"
    cat.substituir([EntradaCatalogo(url, "smissline disjuntor 16 a curva c", "9", cat="w02/01/01")])
    assert cat.pesquisar("disjuntor 16A curva C")[0]["score"] == 1.0
    cat.guardar_listagem("w02/01/01", 1, [EntradaCatalogo(url, "SmissLine - Disjuntor, 1,6 A, curva C", "9",
                                                          referencia="2CCS571001R0974")], tem_mais=False)
    assert not any(h["score"] == 1.0 for h in cat.pesquisar("disjuntor 16A curva C"))
    cat.close()

# ---------------------------------------------------------------- ordem do catálogo: o que se pede, marcas, medidas
def test_catalogo_fontes__o_que_se_pede_vale_mais_do_que_a_tensao(tmp_path):
    """Uma fonte Siemens sem a tensão no nome ganha a um telerruptor de 230 V: o que se pede vale o dobro."""
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "telerruptor eletromecanico 1 na 32 a 230 v ca", "1"),
                    EntradaCatalogo("https://x/b_2", "6EP1333-3BA10 FONTE ALIM", "2", "Fontes de Alimentação",
                                    marca="Siemens")])
    assert cat.pesquisar("fonte alimentação 230V AC Siemens")[0]["codigo_loja"] == "2"
    cat.close()


def test_catalogo_fontes__marca_aprendida_depois_conta(tmp_path):
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "contactor relay 24 v dc 3 no 1 nc", "1"),
                    EntradaCatalogo("https://x/b_2", "3rt2016 1bb41 contactor 24dc", "2")])
    cat.aprender_marca("https://x/b_2", "Siemens")  # lida na página do produto, depois de o índice estar feito
    top = cat.pesquisar("contactor 9A 24V DC Siemens")
    assert top[0]["codigo_loja"] == "2" and top[0]["score"] > top[1]["score"]
    cat.close()


def test_catalogo_fontes__intervalos_e_medidas_axb(tmp_path):
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "rele termico 4 a tamanho 1", "1"),
                    EntradaCatalogo("https://x/b_2", "RTX 40 RELE TERMICO 2.5-4.0A", "2"),
                    EntradaCatalogo("https://x/c_3", "quadro de encastrar ip40 1x12", "3"),
                    EntradaCatalogo("https://x/d_4", "quadro de encastrar ip40 1x8", "4")])
    assert tokens("2.5-4.0A") == tokens("2,5-4A")
    assert cat.pesquisar("relé térmico 2,5-4A")[0]["codigo_loja"] == "2"
    assert cat.pesquisar("quadro encastrar 12 módulos")[0]["codigo_loja"] == "3"  # 1 fila de 12
    cat.close()


@pytest.mark.parametrize("pedido, nome, acessorio", [
    ("disjuntor 16A", "Kaedra - Suporte para quadro - 12 módulos", True),
    ("quadro 12 módulos", "Mureva - Espelho frontal - 12 módulos", True),
    ("fim de curso com roldana", "ZCKE656 CAB PUL ROLDANA 40º", True),
    ("fim de curso com roldana", "zcky14 palanca roldana bola", True),
    ("relé interface 24V DC Finder", "MÓDULO LED+DIODO+A16-24VDC 9901902490", True),
    ("fim de curso com roldana", "XCKJ10511 FIM DE CURSO ROLDANA", False),
    ("cabo RV-K 3G2,5", "CAB RVK 3G2,5", False),  # "cab" de cabo, e pediu-se um cabo
    ("quadro 12 módulos", "Quadro de encastrar 12 módulos", False)])
def test_caracteristicas__acessorios_mesmo_depois_do_nome_da_gama(pedido, nome, acessorio):
    assert any("acessório" in d for d in comparar(pedido, nome).diferentes) == acessorio


# ---------------------------------------------------------------- índice em dia, em segundo plano
class _FonteListagens:
    """Fonte falsa com duas categorias de duas páginas cada."""
    dominio, tem_catalogo, tem_listagens, tem_pesquisa = "loja.teste", True, True, False

    def __init__(self):
        self.pedidos: list[tuple[str, int]] = []
        self.ver = threading.Event()  # ligado a cada página lida

    def listar_categoria(self, cat: str, pagina: int):
        self.pedidos.append((cat, pagina))
        self.ver.set()
        return [EntradaCatalogo(f"https://x/{cat}_{pagina}", f"produto {cat} {pagina}", f"{cat}{pagina}",
                                referencia=f"REF-{cat}{pagina}", cat=cat, estado=EXISTE)], pagina < 2


def _indice_de_duas_categorias(tmp_path) -> Catalogo:
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo(f"https://x/{c}_{p}", f"produto {c} {p}", f"{c}{p}", cat=c)
                    for c in ("a", "b") for p in (1, 2)])
    return cat


def test_catalogo_fontes__varrimento_le_todas_as_categorias_e_espera_pelas_pesquisas(tmp_path, monkeypatch):
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    monkeypatch.setattr(atualizacao_mod, "PAUSA_FUNDO_S", 0.0)
    cat, fonte = _indice_de_duas_categorias(tmp_path), _FonteListagens()
    assert cat.categorias_por_ler() == ["a", "b"]
    at = atualizacao_mod.AtualizadorCatalogos(lambda d: cat)
    parar = threading.Event()
    with at.em_pesquisa():  # uma pesquisa a decorrer: o varrimento não pede nada à loja
        t = threading.Thread(target=at.manter_em_dia, args=(lambda: [fonte], parar), daemon=True)
        t.start()
        assert not fonte.ver.wait(0.5)
    fim = time.monotonic() + 10
    while len(fonte.pedidos) < 4 and time.monotonic() < fim:
        time.sleep(0.02)
    parar.set()
    t.join(5)
    assert fonte.pedidos == [("a", 1), ("a", 2), ("b", 1), ("b", 2)] and not t.is_alive()
    e = cat.estado()
    assert (e["categorias_lidas"], e["categorias"], e["com_referencia"]) == (2, 2, 4)
    assert cat.categorias_por_ler() == []
    cat.close()


def test_catalogo_fontes__a_pesquisa_nao_espera_por_um_indice_de_uns_dias(tmp_path, monkeypatch):
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    cat = _indice_de_duas_categorias(tmp_path)
    refeito = []
    fonte = SimpleNamespace(dominio="loja.teste", tem_catalogo=True, tem_pesquisa=False,
                            catalogo=lambda progress=None: refeito.append(1) or
                            [EntradaCatalogo("https://x/a_1", "produto a 1", "a1", cat="a")])
    at = atualizacao_mod.AtualizadorCatalogos(lambda d: cat)
    for dias, espera in ((10, False), (40, True)):
        with cat.conn:
            cat.conn.execute("INSERT OR REPLACE INTO meta VALUES('atualizado', ?)", (str(time.time() - dias * 86400),))
        refeito.clear()
        assert at.abrir(fonte, lambda m: None, []) is cat and bool(refeito) == espera
    cat.close()


# ====================================================================================================================
# ARQUITETURA
# A pasta do programa e as camadas (ver dominio/portas.py).
# ====================================================================================================================
def test_arquitetura__leitor_motor_e_ligacoes_cumprem_as_portas():
    lig = ligacoes()
    leitor = lig.novo_leitor(config.Config())
    motor = Engine(ClaudeProvider(config.ClaudeConfig(), None))
    for porta, objeto in ((portas.LeitorWeb, leitor), (portas.Motor, motor), (portas.Definicoes, config.Config()),
                           (portas.Catalogos, lig.catalogos)):
        membros = {n for n in vars(porta) if not n.startswith("_")} | set(porta.__annotations__)
        assert not [n for n in membros if not hasattr(objeto, n)]
    assert isinstance(lig.fonte_para(config.Site("loja.sonepar.pt"), leitor), MODULOS["loja.sonepar.pt"])
    leitor.close()


def test_arquitetura__dados_encontrados_a_partir_do_modulo_de_configuracao():
    """Se o módulo mudar de pasta e a raiz ficar errada, a app abre sem projetos, chaves nem definições."""
    assert config.ROOT == RAIZ
    assert config.DATA_DIR == RAIZ / "data"
    assert config.PROJECTS_DIR == RAIZ / "data" / "projetos"
    assert config.CONFIG_PATH == RAIZ / "config.json"
    assert (config.PROMPTS_DIR / "sistema.txt").is_file()


@pytest.mark.parametrize("onde", ["app/config.py", "app/infra/config.py", "app/a/b/c/config.py"])
def test_arquitetura__raiz_nao_depende_da_profundidade(tmp_path, onde):
    (tmp_path / "main.py").touch()
    f = tmp_path / onde
    f.parent.mkdir(parents=True)
    f.touch()
    assert config.raiz(f) == tmp_path.resolve()


def test_arquitetura__raiz_desconhecida_da_erro_em_vez_de_usar_outra_pasta(tmp_path):
    with pytest.raises(RuntimeError):
        config.raiz(tmp_path / "app" / "config.py")


@pytest.mark.parametrize("porta, classe", [
    (portas.Catalogo, Catalogo), (portas.RepositorioProjeto, ProjectDB), (portas.Repositorio, ProjectStore),
    (portas.Fonte, Fonte), (portas.Prompts, prompts), (portas.MotorLLM, ClaudeProvider),
    (portas.PesquisaNoNavegador, Google), (portas.PerguntasGuardadas, GuardaPerguntas),
    *((portas.Fonte, c) for c in MODULOS.values())])
def test_arquitetura__implementacoes_cumprem_as_portas(porta, classe):
    membros = {n for n in vars(porta) if not n.startswith("_")} | set(porta.__annotations__)
    assert membros and not [n for n in membros if not hasattr(classe, n)]


# ====================================================================================================================
# AVISOS_MOTOR
# Mensagens claras quando falta a chave, quando a loja não tem o produto, e pesquisa sem motor.
# ====================================================================================================================
# ---------------------------------------------------------------- motores sem chave
def test_avisos_motor__hosted_openai_compat_without_key_is_not_configured():
    p = OpenAICompatProvider(OpenAIConfig(), None)  # OpenRouter por omissão
    assert not p.configured() and p.falta() == "falta a chave da API"
    for url in ("https://api.groq.com/openai/v1", "https://api.together.xyz/v1"):
        assert not OpenAICompatProvider(OpenAIConfig(base_url=url), "").configured()
    assert OpenAICompatProvider(OpenAIConfig(), "sk-or-x").configured()


def test_avisos_motor__remote_ollama_without_key_is_configured():
    p = OpenAICompatProvider(OpenAIConfig(nome="Ollama remoto", base_url="http://192.168.1.50:11434/v1",
                                          modelo="qwen2.5:14b"), None)
    assert p.configured() and p.falta() is None
    assert OpenAICompatProvider(OpenAIConfig(base_url=""), "k").falta() == "falta o endpoint"


def test_avisos_motor__openai_compat_401_and_402_messages():
    cfg = OpenAIConfig(nome="Ollama remoto", base_url="http://10.0.0.5:11434/v1", modelo="m")
    sem = OpenAICompatProvider(cfg, None, transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(LLMError, match="falta a chave"):
        sem.complete_json("s", "u", {})
    com = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    with pytest.raises(LLMError, match="inválida"):
        com.complete_json("s", "u", {})
    pobre = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(402)))
    with pytest.raises(LLMError, match="créditos"):
        pobre.complete_json("s", "u", {})


def test_avisos_motor__engine_says_what_is_missing_when_no_engine_has_a_key():
    eng = Engine(ClaudeProvider(ClaudeConfig(), None), OpenAICompatProvider(OpenAIConfig(), None), fallback=True)
    with pytest.raises(LLMError) as e:
        eng.complete_json("s", "u", {"type": "object"})
    assert "Claude: falta a chave da API" in str(e.value)
    assert "inválida" not in str(e.value)


def test_avisos_motor__claude_without_credits_message():
    def handler(req):
        return httpx2.Response(400, json={"type": "error", "error": {
            "type": "invalid_request_error",
            "message": "Your credit balance is too low to access the Anthropic API."}})

    client = anthropic.Anthropic(api_key="k", max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    with pytest.raises(LLMError, match="créditos"):
        ClaudeProvider(ClaudeConfig(), "k", client=client).complete_json("s", "u", {"type": "object"})


# ---------------------------------------------------------------- lojas sem o produto
def test_avisos_motor__shop_without_products_gives_a_clear_warning():
    w = WebSearcher(make_cfg(), transport=fake_site_transport())
    pages = w.search(["XYZ-999"], pedido="XYZ-999")
    assert pages == []
    assert w.avisos == ["fornecedor1.pt: a loja não encontrou produtos para 'XYZ-999'."]


def test_avisos_motor__no_results_page_does_not_pick_loose_links():
    w = WebSearcher(make_cfg(), transport=fake_site_transport())
    page, items = w.search_site(make_cfg().sites[0], "inexistente")
    assert page is not None and page.sem_resultados and items == []


def test_avisos_motor__test_site_reports_empty_search():
    cfg = make_cfg()
    msg = WebSearcher(cfg, transport=fake_site_transport()).test_site(cfg.sites[0], "XYZ-999")
    assert msg.startswith("Atenção:") and "não há resultados" in msg


def test_avisos_motor__quotes_are_removed_from_the_shop_query():
    log = []
    w = WebSearcher(make_cfg(), transport=fake_site_transport(log))
    w.search(['tubo "12 mm"'], pedido="tubo 12 mm")
    pesquisas = [u for u in log if "/pesquisa" in u]
    assert pesquisas and all("%22" not in u for u in pesquisas)
    assert clean_query('tubo 1/2"') == "tubo 1/2" and clean_query('"') == '"'


# ---------------------------------------------------------------- sem motor: base local + sites
def _searcher_avisos(store, project, log=None):
    return Searcher(make_cfg(), store, project.id, ligacoes(), web=WebSearcher(make_cfg(), transport=fake_site_transport(log)))


def test_avisos_motor__without_engine_local_db_first(store, project):
    log = []
    s = _searcher_avisos(store, project, log)
    s.db.save_reference({"referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt",
                         "descricao": "Tubo pneumático PU 12 mm azul", "validado": 1})
    r = s.search_without_engine("tubo pneumático PU 12 mm azul", 5)
    assert r.encontrado and r.resultados[0]["origem"] == "local" and r.motor is None
    assert log == []  # nem foi à web
    s.web.close()


def test_avisos_motor__without_engine_reads_reference_from_shop_pages(store, project):
    s = _searcher_avisos(store, project)
    r = s.search_without_engine("tubo pneumático 12 mm", 10)
    top = r.resultados[0]
    assert top["referencia"] == "PUN-12X2-BL" and top["marca"] == "Festo"   # schema.org mpn + brand
    assert top["link"].endswith("/p/tubo-pneumatico-pu-12mm-azul") and top["datasheet"].endswith("pun.pdf")
    assert top["quantidade"] == 10 and top["confianca"] in (IGUAL, MUITO_PARECIDO)
    assert "Confirme no link" in top["duvida"]
    # a página do tubo de 8 mm diz só "ref PUN-8X1,25", sem rótulo de fabricante: não é aproveitada
    assert all(x["referencia"] != "PUN-8X1,25" for x in r.resultados)
    s.web.close()


def test_avisos_motor__without_engine_not_found(store, project):
    s = _searcher_avisos(store, project)
    r = s.search_without_engine("XYZ-999")
    assert not r.encontrado and r.resultados[0]["referencia"] == NAO_ENCONTRADO
    assert any("não encontrou produtos" in a for a in r.avisos)
    s.web.close()


def test_avisos_motor__manufacturer_ref_never_uses_shop_codes():
    from app.extracao.referencias import manufacturer_ref
    from app.extracao.html import Page
    p = Page("https://loja.sonepar.pt/produtos/x", "loja.sonepar.pt",
             titulo="Disjuntor 40 A, curva C | Sonepar Portugal | ABB - Disjuntor 40 A",
             texto="Ref. fabricante 2CDS212001R0404 Ref. Sonepar 100061 GTIN 4016779631181")
    assert manufacturer_ref(p) == "2CDS212001R0404"
    p.texto = "Ref. Sonepar 100061 Código loja 55 GTIN 4016779631181"
    assert manufacturer_ref(p) is None


def test_avisos_motor__simplify_query_spoken_to_shop_terms():
    from app.dominio.medidas import simplify_query
    assert simplify_query("disjuntor de um polo de 16 amperes curva C") == "disjuntor 1P 16A curva C"
    assert simplify_query("diferencial bipolar 40 amperes 30 miliamperes") == "diferencial 2P 40A 30mA"
    assert simplify_query("preciso de uma válvula de 1/2 polegada") == 'válvula 1/2"'
    assert simplify_query("5SY4116-7") == "5SY4116-7"  # códigos ficam iguais


def test_avisos_motor__one_word_request_is_never_probable(store, project):
    s = _searcher_avisos(store, project)
    r = s.search_without_engine("tubo")
    # nunca Igual: o pedido não diz nada que se compare; fica Falta confirmar
    assert r.resultados and all(x["confianca"] != IGUAL for x in r.resultados)
    assert r.resultados[0]["confianca"] == A_CONFIRMAR and "não diz características" in r.resultados[0]["porque"]
    s.web.close()


# ---------------------------------------------------------------- Google Gemini (endpoint compatível com OpenAI)
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/"


def test_avisos_motor__gemini_needs_key_and_wrong_key_message():
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="gemini-3.8-flash")
    assert OpenAICompatProvider(cfg, None).falta() == "falta a chave da API"
    erro = httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid.",
                                               "details": [{"reason": "API_KEY_INVALID"}]}})
    p = OpenAICompatProvider(cfg, "AIza-errada", transport=httpx.MockTransport(lambda r: erro))
    with pytest.raises(LLMError, match="chave da API inválida"):
        p.complete_json("s", "u", {})
    limite = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    with pytest.raises(LLMError, match="espere um minuto"):
        limite.complete_json("s", "u", {})


def test_avisos_motor__overloaded_service_retries_then_clear_message(monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "_CHEIO", {})
    corpo = '[{"error": {"code": 503, "message": "This model is currently experiencing high demand.", ' \
            '"status": "UNAVAILABLE"}}]'
    pedidos = []

    def sempre_503(r):
        pedidos.append(r)
        return httpx.Response(503, text=corpo)
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="gemini-3.8-flash")
    with pytest.raises(LLMError, match="sobrecarregado.*A chave está certa.*Modelo de reserva") as e:
        OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(sempre_503)).complete_json("s", "u", {})
    assert len(pedidos) == 2 and "{" not in str(e.value)  # dois 503 seguidos: desiste; sem texto técnico
    assert isinstance(e.value, MotorSobrecarregado)

    respostas = [httpx.Response(503, text=corpo),
                 httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})]
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: respostas.pop(0)))
    assert p.complete_json("s", "u", {}).data == {"ok": True}  # à 2.ª tentativa passou


def test_avisos_motor__other_errors_show_only_the_message():
    cfg = OpenAIConfig(nome="X", base_url="http://10.0.0.5:11434/v1", modelo="m")
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(
        lambda r: httpx.Response(404, json={"error": {"message": "model not found"}})))
    with pytest.raises(LLMError, match=r"^X: erro 404: model not found$"):
        p.complete_json("s", "u", {})


def test_avisos_motor__reserve_model_used_when_main_is_overloaded(monkeypatch):
    import json as _json

    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "_CHEIO", {})
    modelos = []

    def servidor(r):
        m = _json.loads(r.content)["model"]
        modelos.append(m)
        if m == "gemini-3.8-flash":
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return httpx.Response(200, json={"model": m, "choices": [{"message": {"content": '{"ok": true}'}}]})
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="gemini-3.8-flash",
                       modelo_reserva="gemini-3.5-flash-lite")
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(servidor))
    r = p.complete_json("s", "u", {})
    assert r.data == {"ok": True} and r.modelo == "gemini-3.5-flash-lite"
    assert modelos == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]  # com reserva, um 503 passa logo para ela
    modelos.clear()
    p.complete_json("s", "u", {})  # logo a seguir: o principal esteve cheio, vai direto à reserva
    assert modelos == ["gemini-3.5-flash-lite"]


def test_avisos_motor__both_models_overloaded_message(monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))
    monkeypatch.setattr(oc, "_CHEIO", {})
    cfg = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="a", modelo_reserva="b")
    p = OpenAICompatProvider(cfg, "k", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(LLMError, match="os modelos a e b estão sobrecarregados"):
        p.complete_json("s", "u", {})


@pytest.fixture
def servidor_lento():
    """Servidor local verdadeiro (o tempo limite só conta com uma ligação a sério): cada modelo demora o que
    estiver em demora e responde com o estado que estiver em estado. pedidos: os modelos pedidos, por ordem."""
    import json as _json
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Servidor(ThreadingHTTPServer):
        daemon_threads = True
        block_on_close = False  # os pedidos abandonados não atrasam o fim do teste
        demora: dict = {}
        estado: dict = {}

    class Pedido(BaseHTTPRequestHandler):
        def do_POST(self):
            m = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
            self.server.pedidos.append(m)
            time.sleep(self.server.demora.get(m, 0))
            corpo = _json.dumps({"model": m, "choices": [{"message": {"content": '{"ok": true}'}}]}).encode()
            try:
                self.send_response(self.server.estado.get(m, 200))
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
            except OSError:
                pass  # o programa já desistiu deste pedido

        def log_message(self, *a):
            pass

    srv = Servidor(("127.0.0.1", 0), Pedido)
    srv.pedidos = []
    srv.url = f"http://127.0.0.1:{srv.server_port}/v1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_avisos_motor__reserve_model_used_when_main_is_slow(monkeypatch, servidor_lento):
    import app.llm.openai_compat as oc
    assert oc.LIMITE_COM_RESERVA_S == 30.0  # pedido do utilizador
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 0.5)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora = {"lento": 5}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="lento", modelo_reserva="rapido")
    r = OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})
    assert r.data == {"ok": True} and r.modelo == "rapido"
    assert 0.5 <= r.tempo_s < 2.5  # o tempo mostrado inclui a espera pelo principal
    r = OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})  # o 2.º pedido da mesma pesquisa não volta a esperar
    assert r.modelo == "rapido" and r.tempo_s < 0.5
    assert servidor_lento.pedidos == ["lento", "rapido", "rapido"]


def test_avisos_motor__time_limit_covers_the_retries(monkeypatch, servidor_lento):
    """Erro de sobrecarga e nova tentativa contam para o mesmo limite, em vez de o recomeçarem."""
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 1.0)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora, servidor_lento.estado = {"cheio": 0.7}, {"cheio": 503}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="cheio", modelo_reserva="rapido")
    r = OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})
    assert r.modelo == "rapido" and servidor_lento.pedidos == ["cheio", "rapido"]
    assert r.tempo_s < 2


def test_avisos_motor__without_reserve_a_slow_model_is_waited_for(monkeypatch, servidor_lento):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 0.2)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora = {"lento": 0.8}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="lento")
    assert OpenAICompatProvider(cfg, "k").complete_json("s", "u", {}).modelo == "lento"
    # a própria reserva também não tem este limite: já não há outra a seguir
    servidor_lento.demora = {"lento": 5, "reserva": 0.8}
    cfg.modelo_reserva = "reserva"
    assert OpenAICompatProvider(cfg, "k").complete_json("s", "u", {}).modelo == "reserva"


# ====================================================================================================================
# CONFIRMACAO
# Preço, marca e descrição do motor só ficam se a página os mostrar.
# ====================================================================================================================
# ---------------------------------------------------------------------- preço
@pytest.mark.parametrize("preco, pagina", [
    ("3,20 €/m s/IVA", "Preço 3,20 € s/IVA por metro"),
    ("3,20 €", 'Dados de produto: {"preco": "3.20", "moeda": "EUR"}'),
    ("3.20 EUR", "agora 3,20€ o metro"),
    ("3,2 €", "3,20 €"),
    ("€ 3,20", "PVP € 3,20"),
    ("1.234,50 €", "1 234,50 €"), ("1234,50 €", "1.234,50 €"), ("1,234.50 EUR", "1234,50 €"),
    ("123,45 €", "Disjuntor 16 123,45 €"),   # o 16 é do nome
    ("3,20 €", "3 ,20 €"),                    # a loja parte o preço em pedaços
    ("3,20", "Preço: 3,20"),
    ("45,00 €/100 m", "45,00 € / 100 m"),
])
def test_confirmacao__preco_confirmado(preco, pagina):
    assert confirmar_preco(preco, pagina) == (preco, True)


@pytest.mark.parametrize("preco, pagina", [
    ("3,20 €", "Preço sob consulta"),
    ("3,20 €", "Preço 3,25 €"),
    ("16 €", "Disjuntor 16 A 4,10 €"),       # o número existe, mas não é um preço
    ("16 €", "Preço 4,10 € 16 A curva C"),
    ("32,00 €", "3,20 €"), ("1234,50 €", "234,50 €"),
    ("3,20 € (antes 5,00 €)", "3,20 €"),
])
def test_confirmacao__preco_que_a_pagina_nao_mostra(preco, pagina):
    assert confirmar_preco(preco, pagina) == (None, False)


@pytest.mark.parametrize("preco, pagina", [
    ("3,20 € c/IVA", "3,20 € s/IVA"), ("3,20 € s/IVA", "3,20 €"), ("3,20 €/m", "3,20 € cada rolo"),
    ("3,20 €/m", "3,20 € / 100 m")])
def test_confirmacao__unidade_ou_iva_errados_fica_so_o_valor(preco, pagina):
    assert confirmar_preco(preco, pagina) == ("3,20 €", False)


@pytest.mark.parametrize("preco", [None, "", "sob consulta", "n/d"])
def test_confirmacao__sem_preco_nao_e_um_erro(preco):
    assert confirmar_preco(preco, "3,20 €") == (None, True)


# ---------------------------------------------------------------------- marca e descrição
@pytest.mark.parametrize("marca, pagina, ok", [
    ("Festo", "Tubo FESTO PUN", True), ("Weidmüller", "weidmuller", True), ("Pepperl+Fuchs", "Pepperl + Fuchs", True),
    ("Schneider Electric", "Schneider Acti9", True), ("Efapel", "URL: https://www.efapel.pt/p/1", True),
    ("Siemens", "ABB - Disjuntor", False), ("ABB", "Cabbage", False), ("Top Cable", "top de vendas", False),
    ("", "ABB", False)])
def test_confirmacao__marca(marca, pagina, ok):
    assert confirmar_marca(marca, pagina) == ok


@pytest.mark.parametrize("descricao, pagina, ok", [
    ("Disjuntor 1P 16A curva C 6kA", "Disjuntor 16 A, curva C, 6 kA, 1p", True),
    ("Disjuntor 1P 16A curva C", "5SY4116-7 DISJ 10KA 1POL C16", True),
    ("Disjuntor modular unipolar 16 A", "DISJ 1P 16A", True),
    ("Cabo H07V-K 2,5 mm2 azul", "H07V-K 2,5 AZ", True),
    ("Tubo PU 12x8 azul", "Tubo pneumático PU 12x8 azul", True),
    ("Tubo em poliuretano", "Tubo PU", True),
    ("Disjuntor 5SY4116-7 de 16A", "DISJ 16A", True),           # a própria referência não conta
    ("Disjuntor 1P 25A curva C", "Disjuntor 16 A, curva C, 1p", False),
    ("Disjuntor 1P 16A curva C", "Disjuntor 16 A, curva D, 1p", False),
    ("Disjuntor 16A 10kA", "Disjuntor 16 A, 6 kA, 10 mm", False),
    ("Diferencial 30mA tipo A", "Diferencial 30 mA tipo AC", False)])
def test_confirmacao__descricao(descricao, pagina, ok):
    assert confirmar_descricao(descricao, pagina, "5SY4116-7") == ok


@pytest.mark.parametrize("nome, certa, errada", [
    ("TUBO VD 20 MM - PRETO", "Tubo VD 20mm preto", "Tubo VD 25mm"),
    ("Contactor 3P +1 NA 9A 24 VDC", "Contactor 9A 24Vdc 6kA", "Contactor 9A 230Vac"),
    ("Fio H07V-K FV 2,5 Azul", "Cabo H07V-K 2,5mm2", "Cabo H05V-K 2,5mm2"),
    ("Disjuntor 16 A, curva C, 1p", "Disjuntor 1P 16A curva C 6kA", "Disjuntor 1P 16A curva D")])
def test_confirmacao__o_nome_do_produto_vale_mais_do_que_a_ficha(nome, certa, errada):
    ficha = nome + " Especificações: 25 mm 230 V AC 6 kA D B H05V-K 2,5 63 A"
    assert confirmar_descricao(certa, ficha, nome=nome)
    assert confirmar_descricao(errada, ficha) and not confirmar_descricao(errada, ficha, nome=nome)


# ---------------------------------------------------------------------- no resultado
PAGINA = {"tipo": "web", "url": "https://a.pt/p/1", "fornecedor": "a.pt", "pdfs": [], "lista": False,
          "nome": "Disjuntor 16 A curva D", "texto": "URL: https://a.pt/p/1\nABB Disjuntor 16 A curva D ABC-123 4,10 €"}
LISTA = {"tipo": "web", "url": "https://a.pt/pesquisa?q=siemens", "fornecedor": "a.pt", "pdfs": [], "lista": True,
         "texto": "URL: https://a.pt/pesquisa?q=siemens\nFornecedor: a.pt\n- Hager Disjuntor 10 A XYZ-1 2,50 € | https://a.pt/p/9\n"
                  "- Siemens Disjuntor 16 A QWE-77 9,90 € | https://a.pt/p/2"}


def resultado(sources, **campos):
    raw = {"fonte": 1, "confianca": "exato", **campos}
    return postprocess([raw], pedido="p", quantidade=None, sources=sources, allowed=["a.pt"], rejected=set())[0]


def test_confirmacao__o_que_a_pagina_mostra_fica_igual():
    r = resultado([PAGINA], referencia="ABC-123", marca="ABB", descricao="Disjuntor 16A curva D", preco="4,10 €")
    assert (r["marca"], r["descricao"], r["preco"], r["data"], r["duvida"]) == (
        "ABB", "Disjuntor 16A curva D", "4,10 €", today(), None)


def test_confirmacao__o_que_nao_mostra_sai_e_avisa():
    r = resultado([PAGINA], referencia="ABC-123", marca="Siemens", descricao="Disjuntor 16A curva C", preco="5,00 €",
                  duvida="Ver calibre.")
    # o código está lá: o resultado fica; o pedido "p" não diz nada que se compare: Falta confirmar (regras 4.2, 4.7)
    assert r["referencia"] == "ABC-123" and r["confianca"] == FALTA_CONFIRMAR
    assert (r["marca"], r["preco"], r["data"]) == (None, None, None)
    assert r["descricao"] == "Disjuntor 16 A curva D"  # o nome que a loja lhe dá
    assert r["duvida"] == "Não confirmado na página, por isso retirado: marca, preço. Ver calibre."


def test_confirmacao__numa_lista_so_conta_a_linha_do_produto():
    r = resultado([LISTA], referencia="XYZ-1", marca="Siemens", descricao="Disjuntor 16A", preco="9,90 €")
    assert r["marca"] is None and r["preco"] is None
    assert r["descricao"] == "Hager Disjuntor 10 A XYZ-1"
    r = resultado([LISTA], referencia="QWE-77", marca="Siemens", descricao="Disjuntor 16A", preco="9,90 €")
    assert (r["marca"], r["preco"], r["duvida"]) == ("Siemens", "9,90 €", "A página do produto não foi lida: confirme no link.")


def test_confirmacao__a_marca_pode_estar_so_na_lista():
    pagina = dict(PAGINA, url="https://a.pt/p/2", texto="DISJ 16A QWE-77")
    assert resultado([pagina, LISTA], referencia="QWE-77", marca="Siemens")["marca"] == "Siemens"
    outra_loja = dict(LISTA, fornecedor="b.pt")
    assert resultado([pagina, outra_loja], referencia="QWE-77", marca="Siemens", preco="9,90 €")["preco"] is None


def test_confirmacao__da_base_local_vale_o_que_esta_guardado():
    """O preço guardado aparece com a data em que se guardou, mesmo que o motor o repita."""
    ref = {"referencia": "ABC-123", "marca": "ABB", "descricao": "Disjuntor", "preco": "4,10 €", "data": "2025-01-02"}
    local = {"tipo": "local", "url": None, "fornecedor": "a.pt", "texto": "ABC-123 ABB Disjuntor 4,10 €", "pdfs": [], "ref": ref}
    r = resultado([local], referencia="ABC-123", marca="Siemens", preco="4,10 €")
    assert (r["marca"], r["preco"], r["data"]) == ("ABB", "4,10 €", "2025-01-02")
    local["ref"] = dict(ref, preco=None)
    assert resultado([local], referencia="ABC-123", preco="4,10 €")["preco"] is None


def test_confirmacao__numa_pesquisa_completa(store, project):
    cfg = make_cfg()

    def pesquisar(**campos):
        base = {"referencia": "PUN-12X2-BL", "fonte": 2, "confianca": "exato"}
        s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
        return s.search_item(Engine(FakeProvider(extraction={"resultados": [{**base, **campos}]})), "tubo 12 mm").resultados[0]
    certo = pesquisar(marca="Festo", descricao="Tubo PU 12x8 azul", preco="3,20 €/m s/IVA")
    assert (certo["marca"], certo["descricao"], certo["preco"], certo["duvida"]) == (
        "Festo", "Tubo PU 12x8 azul", "3,20 €/m s/IVA", None)
    errado = pesquisar(marca="SMC", descricao="Tubo PU 10x6,5", preco="2,90 €")
    assert (errado["marca"], errado["descricao"], errado["preco"]) == (None, "Tubo PU 12 mm - Fornecedor1", None)


# ====================================================================================================================
# DEPENDENCIAS
# Regras de dependência entre as camadas de app/, lidas dos imports com ast (incluindo os que estão dentro de
# funções).
# ====================================================================================================================
# camada -> o que pode importar, além dela própria
PERMITIDO = {
    "dominio": set(),
    "servicos": {"dominio"},
    "extracao": {"dominio"},
    "infra": {"dominio"},
    "dados": {"dominio", "infra"},
    "llm": {"dominio", "infra"},
    "sync": {"dominio", "infra"},
    "fontes": {"dominio", "infra", "extracao"},
    "ui": {"dominio", "servicos"},
}

# bibliotecas de acesso ao exterior, proibidas no domínio
EXTERIOR = {"anthropic", "bs4", "ctypes", "httpx", "PySide6", "shutil", "socket", "sqlite3", "subprocess", "urllib.request"}


def modulos_importados(codigo: str, pacote: str) -> set[str]:
    """Nomes completos do que o código importa. pacote: onde está o ficheiro, ex: "app.ui"."""
    out = set()
    for n in ast.walk(ast.parse(codigo)):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                partes = pacote.split(".")
                base = ".".join(partes[:len(partes) - n.level + 1] + ([n.module] if n.module else []))
            # "from app import ui" e "from ..servicos import pedidos": o nome importado pode ser um módulo
            out |= {f"{base}.{a.name}" for a in n.names}
    return out


def camadas(codigo: str, camada: str) -> set[str]:
    """Outras camadas de app/ que o código importa."""
    partes = [m.split(".") for m in modulos_importados(codigo, f"app.{camada}")]
    return {p[1] for p in partes if p[0] == "app" and len(p) > 1} - {camada}


def ficheiros() -> list[Path]:
    return sorted((RAIZ / "app").glob("**/*.py"))


def camada_de(f: Path) -> str:
    return f.relative_to(RAIZ / "app").parts[0]


def test_dependencias__todos_os_modulos_estao_numa_camada():
    soltos = [f.name for f in ficheiros() if f.parent == RAIZ / "app" and f.name != "__init__.py"]
    assert soltos == []
    assert {camada_de(f) for f in ficheiros() if f.parent != RAIZ / "app"} == set(PERMITIDO)


def test_dependencias__as_camadas_so_importam_o_que_podem():
    violacoes = set()
    for f in ficheiros():
        if f.parent == RAIZ / "app":
            continue
        c = camada_de(f)
        nome = f.relative_to(RAIZ / "app").as_posix()
        violacoes |= {(nome, x) for x in camadas(f.read_text(encoding="utf-8"), c) - PERMITIDO[c]}
    assert violacoes == set(), "imports proibidos (ficheiro, camada importada)"


def test_dependencias__o_dominio_nao_acede_ao_exterior():
    for f in (RAIZ / "app" / "dominio").glob("*.py"):
        codigo = f.read_text(encoding="utf-8")
        mods = modulos_importados(codigo, "app.dominio")
        assert not [m for m in mods if any(m == x or m.startswith(x + ".") for x in EXTERIOR)], f.name
        chamadas = {n.func.id for n in ast.walk(ast.parse(codigo)) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name)}
        assert "open" not in chamadas, f.name


def test_dependencias__cada_area_num_so_grupo():
    """scripts\\correr_testes.bat corre grupos de áreas (regras, pesquisa, interface, dados): cada área de testes está
    num só grupo e nenhuma fica de fora (uma área nova tem de entrar num grupo)."""
    bat = (RAIZ / "scripts" / "correr_testes.bat").read_text(encoding="utf-8")
    grupos = {g.lower(): areas.split() for g, areas in re.findall(r'set "G_(\w+)=([^"]*)"', bat)}
    assert set(grupos) == {"regras", "pesquisa", "interface", "dados"}
    todas = [a for areas in grupos.values() for a in areas]
    assert len(todas) == len(set(todas)), "uma área em dois grupos"
    no_ficheiro = set(re.findall(r"^def test_(\w+?)__", Path(__file__).read_text(encoding="utf-8"), re.M))
    assert no_ficheiro == set(todas), (no_ficheiro - set(todas), set(todas) - no_ficheiro)


def test_dependencias__tres_niveis_de_bateria():
    """Nível 1 (rapida) só com áreas que existem, sem janelas; nível 2 (cada grupo) com 400 testes no máximo;
    nível 3 (tudo). "falhados" corre só o que falhou, com a memória do pytest fora da pasta do projeto."""
    bat = (RAIZ / "scripts" / "correr_testes.bat").read_text(encoding="utf-8")
    grupos = {g.lower(): areas.split() for g, areas in re.findall(r'set "G_(\w+)=([^"]*)"', bat)}
    rapida = re.search(r'set "N_RAPIDA=([^"]*)"', bat).group(1).split()
    todas = {a for areas in grupos.values() for a in areas}
    assert rapida and set(rapida) <= todas, set(rapida) - todas
    assert not {"ui", "janela", "tabela", "instancia_unica", "historico"} & set(rapida)  # as janelas não são rápidas
    nomes = re.findall(r"^def test_(\w+?)__", Path(__file__).read_text(encoding="utf-8"), re.M)
    por_area = {a: nomes.count(a) for a in set(nomes)}
    for g, areas in grupos.items():
        assert sum(por_area.get(a, 0) for a in areas) <= 400, f"o grupo {g} passou os 400 testes: dividi-lo"
    assert sum(por_area.get(a, 0) for a in rapida) <= 200, "a bateria rápida deixou de ser rápida"
    assert '"falhados"' in bat and "--lf" in bat and '"rapida"' in bat
    ini = (RAIZ / "pytest.ini").read_text(encoding="utf-8")
    assert "no:cacheprovider" not in ini and "cache_dir = $LOCALAPPDATA" in ini


def test_dependencias__falhados_junta_se_a_grupos(tmp_path):
    """O que aconteceu: "falhados pesquisa" não correu nada (o --lf e o grupo juntos só davam os falhados que eram do
    grupo). Com grupos ou áreas, os nomes dos que falharam juntam-se ao -k; sozinho, fica o --lf."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ultimos_falhados", Path(__file__).parent / "ultimos_falhados.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cache = tmp_path / "v" / "cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text(json.dumps({
        "scripts/testes/test_articlab.py::test_regras_ficheiro__tabela_do_regras_md_em_dia": True,
        "scripts/testes/test_articlab.py::test_exa__opcao_de_outro_material_nao_aparece[x-y]": True,
        "scripts/testes/test_articlab.py::test_exa__opcao_de_outro_material_nao_aparece[z]": True}), encoding="utf-8")
    assert mod.ultimos_falhados(tmp_path) == ["test_regras_ficheiro__tabela_do_regras_md_em_dia",
                                              "test_exa__opcao_de_outro_material_nao_aparece"]
    assert mod.ultimos_falhados(tmp_path / "nada") == []
    bat = (RAIZ / "scripts" / "correr_testes.bat").read_text(encoding="utf-8")
    assert "ultimos_falhados.py" in bat and "--lf" in bat


def test_dependencias__so_a_interface_usa_o_qt():
    for f in ficheiros():
        mods = modulos_importados(f.read_text(encoding="utf-8"), "app." + camada_de(f))
        assert camada_de(f) == "ui" or not [m for m in mods if m.startswith("PySide6")], f.name


def test_dependencias__o_que_e_de_um_site_fica_em_fontes():
    """Nenhum endereço ou nome da loja no código das outras camadas (comentários e docstrings podem dar exemplos)."""
    for f in ficheiros():
        if camada_de(f) == "fontes":
            continue
        arvore = ast.parse(f.read_text(encoding="utf-8"))
        docs = {id(n.value) for n in ast.walk(arvore) if isinstance(n, ast.Expr)}
        textos = [n.value for n in ast.walk(arvore)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
        nomes = [n.id for n in ast.walk(arvore) if isinstance(n, ast.Name)]
        assert not [t for t in textos + nomes if "sonepar" in t.lower()], f.name


@pytest.mark.parametrize("codigo, esperado", [
    ("from ..dados.projeto_db import ProjectStore", {"dados"}),
    ("from .. import dados", {"dados"}),
    ("import app.llm.motor as m", {"llm"}),
    ("from app.infra import config", {"infra"}),
    ("def f():\n    from ..sync.lan import SyncService", {"sync"}),
    ("from .theme import icon\nimport json\nfrom ..ui import worker", set()),
])
def test_dependencias__a_verificacao_apanha_todas_as_formas_de_importar(codigo, esperado):
    assert camadas(codigo, "ui") == esperado


# ====================================================================================================================
# FICHAS
# Confirmar na ficha técnica (PDF) as medidas por confirmar. Excertos de texto de fichas reais (Siemens 3RT2023-1AB00 e
# 5SY6516-6, Hager CDC140F, MM506N e TGA200, Schneider A9L08600), sem rede.
# ====================================================================================================================
FICHA_3RT = [  # Siemens 3RT2023-1AB00 (contactor), as linhas que contam de cada página
    "Página 1/10 21/01/2025 Reservado o direito a alterações © Copyright Siemens\n"
    "Ficha técnica 3RT2023-1AB00\n"
    "contator de potência, CA-3e/CA-3, 9 A, 4 kW / 400 V, de 3 polos, CA 24 V, 50 Hz, \n"
    "contatos auxiliares: 1 NA + 1 NF, conexão parafusada, tamanho da estrutura: S0",
    "tensão de serviço\n"
    "● em AC-3 valor nominal máximo 690 V\n"
    "● com CA-3e valor nominal máximo 690 V\n"
    "● em AC-3\n"
    "— em 690 V valor nominal 9 A",
    "potência operacional\n"
    "● em AC-3\n"
    "— com 500 V valor nominal 4 kW\n"
    "— em 690 V valor nominal 7,5 kW",
    "Circuito de corrente de comando/ ativação\n"
    "tipo de tensão da tensão de alimentação de comando CA\n"
    "tensão de alimentação de comando em CA\n"
    "● em 50 Hz valor nominal 24 V\n"
    "número de NA para contatos auxiliares comutável sem atraso 1\n"
    "tensão de serviço dos contatos auxiliares\n"
    "● em AC valor nominal 230 V\n"
    "corrente de serviço em DC-12\n"
    "● em 24 V valor nominal 10 A",
]
LINHA_24V = "tensão de alimentação de comando em CA ● em 50 Hz valor nominal 24 V"

FICHA_MM506N = ["Ficha técnica\nMM506N\n"
                "Intensidade nominal 1,6 A\n"
                "Poder de corte de serviço conforme EC 947.2 50Hz 100 %\n"
                "Pdc limite em c.a. 690V ( EN 60947-2) 150 kA\n"
                "Pdc limite em c.a. 230V ( EN 60947-2) 150 kA\n"
                "Pdc último em c.a. 240V (NF EN 60947-2) 150 kA\n"
                "Pdc limite em c.a. 400V ( EN 60947-2) 150 kA\n"
                "Pdc último em c.a. 415V (NF EN 60947-2) 100 kA\n"
                "0,55 kW"]

FICHA_5SY = ["© Copyright Siemens\nFicha técnica 5SY6516-6\n"
             "disjuntor da linha 230V 6kA, 1+N polos B, 16A, P=70mm\n"
             "capacidade de interrupção corrente\n"
             "● em CC de acordo com IEC 60947-2 valor nominal 15 kA\n"
             "● de acordo com EN 60898 valor nominal 6 kA\n"
             "● de acordo com IEC 60947-2 valor nominal 15 kA"]

FICHA_CDC140F = ["Ficha técnica do produto \nCDC140F\nhager.com/pt\nCDC140F\n"
                 "Int. dif. 1P+N 40A 30mA AC c/bornes des.\n"
                 "Corrente elétrica\n"
                 "Corrente nominal 40 A\n"
                 "Corrente de funcionamento residual nominal ldn 30 mA\n"
                 "Capacidade de rutura e de abertura Idm 1,50 kA\n"
                 "Corrente nominal de curto-circuito condicional Inc de acordo com a EN61008-1 6 kA\n"
                 "Corrente nominal a -25 °C 40 A"]

FICHA_A9L = ["Características\nA9L08600\n"
             "[Ue] tensão estipulada de funcionamento nominal 230/400 V CA +/- 10 %) a 50/60 Hz\n"
             "[In] nominal discharge current Modo comum 2,5 kA L/PE)\n"
             "Modo comum 2,5 kA N/PE)\n"
             "[Imax] maximum discharge current Modo comum 8 kA L/PE\n"
             "Modo comum 8 kA N/PE\n"
             "Tipo de dispositivo do seccionador Disjuntor associado iC60L 10 A C - Icu 25 kA\n"
             "Disjuntor associado iC60N 10 A C - Icu 10 kA\n"
             "[Isccr] short-circuit current rating 50 kA"]

FICHA_TGA200 = ["Ficha técnica\nTGA200\n"
                "Características técnicas sujeitas a modificação sem aviso prévio\n"
                "Fonte alimentação 24V DC 1A\n"
                "Voltagem\n"
                "Tensão de saída 24 V DC\n"
                "Tensão de saída 24 V\n"
                "Tensão contínua de saída filtrada 24V +/- 5%\n"
                "Corrente eléctrica\n"
                "Corrente de saída 1 A\n"
                "Corrente de saída de alimentação 1 A"]

CONTACTOR = "3RT2023-1AB00 CONTACTOR 9A 4KW"


def _achado(nf, medida: str):
    """O achado da medida com este nome (seja qual for a forma como o pedido se mostra)."""
    achados = [a for (nome, _), a in nf.achados.items() if nome == medida]
    assert len(achados) <= 1
    return achados[0] if achados else None


def _pdf(paginas: list[str]) -> bytes:
    """Um PDF a sério (reportlab) com uma linha de texto em cada página; uma página "" fica sem texto (como uma imagem)."""
    import io

    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for texto in paginas:
        for i, linha in enumerate(texto.splitlines()):
            c.drawString(72, 750 - 14 * i, linha)
        c.showPage()
    c.save()
    return buf.getvalue()


def test_fichas__contactor_24v_vem_da_linha_da_tensao_de_comando():
    nf = confirmar_na_ficha("contactor 9A 4kW 24V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    assert nf.aviso == ""
    a = nf.achados[("tensão", "24 V")]
    assert a.estado == CONFERE
    assert "tensão de comando" in a.encontrado and "pág. 4" in a.encontrado and LINHA_24V in a.encontrado


def test_fichas__contactor_nunca_confirma_a_tensao_na_linha_de_servico_nem_nos_auxiliares():
    # a ficha tem 230 V nos contactos auxiliares e 690 V na tensão de serviço (AC-3): nenhuma serve; só a de comando
    nf = confirmar_na_ficha("contactor 9A 4kW 230V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    a = nf.achados[("tensão", "230 V")]
    assert a.estado == POR_CONFIRMAR
    assert a.indica == "24 V AC, tensão de comando"
    assert "690" not in a.encontrado and "230" not in a.indica
    # sem a página da bobina, nada se confirma (nem com as linhas de serviço e dos auxiliares)
    sem_comando = confirmar_na_ficha("contactor 9A 4kW 690V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT[:3])
    assert ("tensão", "690 V") not in sem_comando.achados


def test_fichas__contactor_compara_ac_dc_quando_o_pedido_o_diz():
    dc = confirmar_na_ficha("contactor 9A 4kW 24V DC", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    assert dc.achados[("tensão", "24 V")].estado == POR_CONFIRMAR
    assert "24 V AC" in dc.achados[("tensão", "24 V")].indica
    assert dc.achados[(nome_da_medida("corrente"), "DC")].estado == POR_CONFIRMAR
    ac = confirmar_na_ficha("contactor 9A 4kW 24V AC", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    assert ac.achados[("tensão", "24 V")].estado == CONFERE
    assert ac.achados[(nome_da_medida("corrente"), "AC")].estado == CONFERE


def test_fichas__so_aceita_a_ficha_com_a_referencia_exata_escrita():
    nf = confirmar_na_ficha("fonte 24V 1A", "Fonte alimentação", "TGA201", FICHA_TGA200)
    assert nf.achados == {}
    assert "não tem escrita a referência TGA201" in nf.aviso
    sem_ref = confirmar_na_ficha("fonte 24V 1A", "Fonte alimentação", None, FICHA_TGA200)
    assert sem_ref.achados == {} and "não se usou" in sem_ref.aviso


def test_fichas__ficha_de_varios_modelos_nao_se_usa():
    tabela = ["Ficha técnica\nDisjuntores motor\nReferência MM506N MM507N MM508N\n"
              "Intensidade nominal 1,6 A 2,5 A 4 A\nPdc último em c.a. 415V (NF EN 60947-2) 100 kA"]
    nf = confirmar_na_ficha("disjuntor motor 1,6A 100kA 415V", "Disjuntor motor 1-1,6A", "MM506N", tabela)
    assert nf.achados == {}
    assert "vários modelos" in nf.aviso and "MM507N" in nf.aviso


def test_fichas__ficha_so_imagem_nao_se_le():
    nf = confirmar_na_ficha("fonte 24V 1A", "Fonte alimentação", "TGA200", ["", "  \n "])
    assert nf.achados == {} and nf.aviso.startswith("A ficha técnica é só imagem")


def test_fichas__fonte_confirma_tensao_e_corrente_com_rotulo():
    nf = confirmar_na_ficha("fonte 24V 1A", "Fonte alimentação", "TGA200", FICHA_TGA200)
    assert nf.achados[("tensão", "24 V")].estado == CONFERE
    assert "Tensão de saída 24 V" in nf.achados[("tensão", "24 V")].encontrado
    assert _achado(nf, "corrente").estado == CONFERE


def test_fichas__valor_sem_rotulo_nunca_confirma():
    # "disjuntor da linha 230V 6kA, ... 16A": vários valores e nenhum rótulo
    assert _linhas(["disjuntor da linha 230V 6kA, 1+N polos B, 16A, P=70mm"], False) == []
    nf = confirmar_na_ficha("disjuntor 16A", "5SY6516-6 DISJ 1P+N B 16A", "5SY6516-6", FICHA_5SY)
    assert _achado(nf, "corrente") is None


def test_fichas__rotulo_noutro_ponto_da_linha_so_com_um_rotulo_e_um_valor():
    inc = _linhas(["Corrente nominal de curto-circuito condicional Inc de acordo com a EN61008-1 6 kA"], False)
    assert [(ln.chave, ln.valor) for ln in inc] == [("Inc", (6.0, 6.0))]
    pdc = _linhas(["Pdc último em c.a. 415V (NF EN 60947-2) 100 kA"], False)
    assert [(ln.chave, ln.valor, ln.tensao, ln.corrente) for ln in pdc] == [("kA", (100.0, 100.0), (415.0, 415.0), "AC")]
    # dois rótulos (Ui e Ue) para um valor: não se sabe de qual é
    assert _linhas(["Tensão nominal de isolamento Ui / tensão de serviço Ue 690 V"], False) == []
    # dois valores da mesma grandeza (10 A e 25 kA) na linha: o Icu não se aceita
    assert _linhas(["Tipo de dispositivo do seccionador Disjuntor associado iC60L 10 A C - Icu 25 kA"], True) == []
    # contactos auxiliares: nenhuma medida se confirma nessas linhas
    assert _linhas(["capacidade de carga dos contatos auxiliares\n● em 24 V valor nominal 10 A"], False) == []


def test_fichas__linhas_siemens_herdam_o_rotulo_da_linha_de_cima():
    linhas = _linhas(FICHA_3RT, False)
    comando = [ln for ln in linhas if ln.chave == "Vcomando"]
    assert [(ln.pagina, ln.valor, ln.corrente, ln.excerto) for ln in comando] == [(4, (24.0, 24.0), "AC", LINHA_24V)]


def test_fichas__poder_de_corte_mostra_a_tensao_e_com_varios_valores_fica_por_confirmar():
    sem_tensao = confirmar_na_ficha("disjuntor motor 1,6A 100kA", "Disjuntor motor 1-1,6A", "MM506N", FICHA_MM506N)
    a = sem_tensao.achados[("poder de corte", "100 kA")]
    assert a.estado == POR_CONFIRMAR
    assert "100 kA a 415 V" in a.indica and "150 kA a 400 V" in a.indica
    com_tensao = confirmar_na_ficha("disjuntor motor 1,6A 100kA 415V", "Disjuntor motor 1-1,6A", "MM506N", FICHA_MM506N)
    b = com_tensao.achados[("poder de corte", "100 kA")]
    assert b.estado == CONFERE and b.encontrado.startswith("100 kA a 415 V")
    # Siemens: 15 kA (IEC 60947-2) e 6 kA (EN 60898), sem tensão no pedido: por confirmar, mesmo havendo 6 kA
    siemens = confirmar_na_ficha("disjuntor 16A 6kA", "5SY6516-6 DISJ 1P+N B 16A", "5SY6516-6", FICHA_5SY)
    c = siemens.achados[("poder de corte", "6 kA")]
    assert c.estado == POR_CONFIRMAR and "15 kA" in c.indica and "6 kA" in c.indica


def test_fichas__inc_confirma_o_kA_de_um_diferencial_e_mostra_inc():
    nf = confirmar_na_ficha("diferencial 40A 30mA 6kA", "Interruptor diferencial 1P+N 40A 30mA AC com bornes desalinhados",
                            "CDC140F", FICHA_CDC140F)
    pdc = nf.achados[("poder de corte", "6 kA")]
    assert pdc.estado == CONFERE and "(Inc)" in pdc.encontrado
    assert nf.achados[("sensibilidade", "30 mA")].estado == CONFERE
    assert _achado(nf, "corrente").estado == CONFERE
    # o Idm (capacidade de rutura e de abertura) nunca é o poder de corte
    assert "1,5" not in pdc.encontrado


def test_fichas__inc_nao_e_poder_de_corte_fora_de_um_diferencial():
    nf = confirmar_na_ficha("disjuntor 40A 6kA", "Disjuntor 1P+N 40A", "CDC140F", FICHA_CDC140F)
    assert ("poder de corte", "6 kA") not in nf.achados


def test_fichas__descarregador_so_com_o_mesmo_rotulo():
    nf = confirmar_na_ficha("descarregador Imax 8kA", "Descarregador de sobretensões iPRD8 - 3P + N", "A9L08600", FICHA_A9L)
    a = _achado(nf, nome_da_medida("Imax"))
    assert a.estado == CONFERE and "maximum discharge current" in a.encontrado
    assert all("Icu" not in x.encontrado for x in nf.achados.values())


def _linha_contactor(tensao: str, confianca: str = A_CONFIRMAR) -> dict:
    return {"referencia": "3RT2023-1AB00", "descricao": "Contactor 3RT2023-1AB00 9A 4kW", "confianca": confianca,
            "medidas": [["corrente", "9 A", "9 A", CONFERE], ["tensão", tensao, "", POR_CONFIRMAR],
                        ["potência", "4 kW", "4 kW", CONFERE]],
            "duvida": f"Por confirmar: {tensao}. Confirme no link se é o material pedido.",
            "porque": f"A confirmar: nenhuma medida contradiz o pedido, mas falta confirmar {tensao}."}


def test_fichas__aplicar_passa_a_confirmar_a_provavel_quando_tudo_confere():
    r = _linha_contactor("24 V")
    aplicar_ficha(r, confirmar_na_ficha("contactor 9A 4kW 24V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT))
    assert r["confianca"] == IGUAL  # Falta confirmar passa a Igual (regra 3.23)
    assert r["medidas"][1][3] == CONFERE and LINHA_24V in r["medidas"][1][2]
    assert "Por confirmar" not in r["duvida"] and "Confirme no link" in r["duvida"]
    assert "ficha técnica" in r["porque"]


def test_fichas__a_ficha_so_confirma_outro_valor_fica_por_confirmar_e_nunca_provavel():
    nf = confirmar_na_ficha("contactor 9A 4kW 230V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    for antes in (FALTA_CONFIRMAR, IGUAL):  # nunca Igual com outro valor na ficha (regra 3.23)
        r = _linha_contactor("230 V", antes)
        aplicar_ficha(r, nf)
        assert r["confianca"] == A_CONFIRMAR
        assert r["medidas"][1][3] == POR_CONFIRMAR  # nunca "Não confere" por causa da ficha
        assert r["medidas"][1][2].startswith("a ficha indica 24 V AC, tensão de comando")
        assert r["duvida"].startswith("Atenção: tensão 230 V, a ficha técnica indica 24 V AC, tensão de comando.")
        assert "outro valor" in r["porque"]


def test_fichas__aplicar_nao_promove_alternativas_nem_com_nao_confere():
    nf = confirmar_na_ficha("contactor 9A 4kW 24V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    alt = _linha_contactor("24 V", MUITO_PARECIDO)
    aplicar_ficha(alt, nf)
    assert alt["confianca"] == MUITO_PARECIDO
    outra = _linha_contactor("24 V")
    outra["medidas"][2] = ["potência", "4 kW", "5,5 kW", NAO_CONFERE]
    aplicar_ficha(outra, nf)
    assert outra["confianca"] == A_CONFIRMAR


def test_fichas__aviso_da_ficha_fica_na_duvida_e_a_linha_por_confirmar():
    tabela = ["Ficha técnica\nReferência MM506N MM507N MM508N\nIntensidade nominal 1,6 A 2,5 A 4 A"]
    nf = confirmar_na_ficha("disjuntor motor 1,6A", "Disjuntor motor", "MM506N", tabela)
    r = {"confianca": A_CONFIRMAR, "medidas": [["corrente", "1,6 A", "", POR_CONFIRMAR]],
         "duvida": "Por confirmar: 1,6 A.", "porque": "A confirmar: falta confirmar 1,6 A."}
    aplicar_ficha(r, nf)
    assert r["confianca"] == A_CONFIRMAR and r["medidas"][0][3] == POR_CONFIRMAR
    assert "Falta confirmar: 1,6 A." in r["duvida"] and "vários modelos" in r["duvida"]  # regra 4.10


def test_fichas__pdf_lido_so_com_pypdf_ate_12_paginas():
    dados = _pdf(["Ficha tecnica TGA200", "Tensao de saida 24 V"])
    paginas = paginas_pdf(dados)
    assert len(paginas) == 2 and "TGA200" in paginas[0] and "24 V" in paginas[1]
    assert len(paginas_pdf(_pdf([f"Pagina {i}" for i in range(15)]))) == 12
    assert paginas_pdf(b"<html>nada</html>") is None
    assert paginas_pdf(b"%PDF-1.4\nisto nao e um PDF") is None


def test_fichas__pdf_sem_texto_da_aviso_de_imagem():
    paginas = paginas_pdf(_pdf(["", ""]))
    assert paginas is not None and not "".join(paginas).strip()
    assert confirmar_na_ficha("fonte 24V", "Fonte", "TGA200", paginas).aviso.startswith("A ficha técnica é só imagem")


def test_fichas__cache_guarda_as_paginas_por_endereco(tmp_path, monkeypatch):
    url = "https://www.fornecedor1.pt/fichas/tga200.pdf"
    assert cache_fichas.ler_ficha(url, tmp_path) is None
    cache_fichas.guardar_ficha(url, ["pág. 1", "pág. 2"], tmp_path)
    assert cache_fichas.ler_ficha(url, tmp_path) == ["pág. 1", "pág. 2"]
    assert cache_fichas.ler_ficha(url + "?v=2", tmp_path) is None
    valores(monkeypatch, ficha_dias=-1)  # antiga: volta a ler-se
    assert cache_fichas.ler_ficha(url, tmp_path) is None


def test_fichas__as_fichas_dos_testes_nao_vao_para_a_cache_verdadeira():
    assert cache_fichas.PASTA != cache_fichas.DATA_DIR / "fichas"


def _transporte_fichas(log: list) -> httpx.MockTransport:
    pdf = _pdf(["Ficha tecnica TGA200", "Tensao de saida 24 V"])

    def handler(request: httpx.Request) -> httpx.Response:
        log.append(str(request.url))
        if request.url.host not in ("www.fornecedor1.pt", "fornecedor1.pt"):
            return httpx.Response(500, text="não devia ter sido chamado")
        caminho = request.url.path
        if caminho == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /privado\n")
        if caminho in ("/fichas/tga200.pdf", "/privado/tga200.pdf"):
            return httpx.Response(200, content=pdf, headers={"content-type": "application/pdf"})
        if caminho == "/fichas/pagina.pdf":
            return httpx.Response(200, text="<html>afinal é uma página</html>", headers={"content-type": "text/html"})
        return httpx.Response(404, text="nada")
    return httpx.MockTransport(handler)


def test_fichas__fonte_le_a_ficha_com_o_leitor_de_sempre_e_guarda_a():
    log: list[str] = []
    fonte = Fonte(make_cfg().sites[0], WebSearcher(make_cfg(), transport=_transporte_fichas(log)))
    url = "https://www.fornecedor1.pt/fichas/tga200.pdf"
    ficha = fonte.ler_ficha(url)
    assert ficha.erro == "" and len(ficha.paginas) == 2 and "TGA200" in ficha.paginas[0]
    assert fonte.ler_ficha(url).paginas == ficha.paginas
    assert log.count(url) == 1  # a segunda vez veio da cache
    assert fonte.ler_ficha("https://www.fornecedor1.pt/fichas/falta.pdf").erro == "HTTP 404"
    assert fonte.ler_ficha("https://www.fornecedor1.pt/fichas/pagina.pdf").erro == "não é um PDF que se consiga ler"
    assert fonte.ler_ficha("https://www.fornecedor1.pt/privado/tga200.pdf").erro  # robots.txt
    assert fonte.ler_ficha("https://evil.com/tga200.pdf").erro
    assert not any("evil.com" in u or "/privado/" in u for u in log)


def test_fichas__pesquisa_confirma_na_ficha_e_uma_que_falha_nao_estraga_as_outras(store, project, monkeypatch):
    lidas: list[str] = []

    def ler(self, url):
        lidas.append(url)
        if "rebenta" in url:
            raise RuntimeError("sem rede")
        if "falta" in url:
            return Ficha(url, erro="HTTP 404")
        return Ficha(url, FICHA_3RT)
    monkeypatch.setattr(Fonte, "ler_ficha", ler)
    s = _searcher(store, project)
    linhas = [_linha_contactor("24 V") for _ in range(5)]
    for r, nome in zip(linhas, ("boa", "rebenta", "falta")):
        r["datasheet"] = f"https://www.fornecedor1.pt/fichas/{nome}.pdf"
    linhas[3]["datasheet"] = "https://evil.com/ficha.pdf"
    linhas[4]["datasheet"], linhas[4]["opcao"] = "https://www.fornecedor1.pt/fichas/opcao.pdf", True
    res = ItemResult("contactor 9A 4kW 24V", 1, resultados=linhas)
    s._confirmar_nas_fichas(res)
    assert linhas[0]["confianca"] == IGUAL and linhas[0]["medidas"][1][3] == CONFERE
    for r in linhas[1:4]:  # as que falharam ficam como estavam
        assert r["confianca"] == A_CONFIRMAR and r["medidas"][1][3] == POR_CONFIRMAR
    assert not any("opcao" in u or "evil.com" in u for u in lidas)
    notas = res.processo["fichas"]
    assert len(notas) == 4
    assert "ficha técnica lida (4 pág.). 1 medida(s) confirmada(s), 0 com outro valor na ficha." in notas[0]
    assert "não lida" in notas[1] and "(HTTP 404)" in notas[2] and "fora dos sites permitidos" in notas[3]


def _linha_mm506n(*medidas: list) -> dict:
    """Uma linha do MM506N pedido pelo código, com as medidas por confirmar, como sai da pesquisa (Falta confirmar,
    regra 4.2)."""
    falta = ", ".join(m[1] for m in medidas)
    return {"referencia": "MM506N", "descricao": "Disjuntor motor 1-1,6A 2,5M", "confianca": FALTA_CONFIRMAR,
            "este": True, "medidas": [list(m) for m in medidas] + [["marca", "Hager", "Hager", CONFERE]],
            "duvida": f"Falta confirmar: {falta}. Confirme no link se é o material pedido.",
            "porque": f"Falta confirmar: {falta} (não está no nome nem na página)."}


def test_fichas__varios_valores_com_o_pedido_entre_eles_pede_a_tensao_sem_atencao():
    nf = confirmar_na_ficha("disjuntor motor Hager MM506N 100kA", "Disjuntor motor 1-1,6A 2,5M", "MM506N", FICHA_MM506N)
    a = nf.achados[("poder de corte", "100 kA")]
    assert a.varios and a.estado == POR_CONFIRMAR
    assert a.encontrado.startswith("a ficha tem vários valores conforme a tensão: ") and "100 kA a 415 V" in a.encontrado
    r = _linha_mm506n(["poder de corte", "100 kA", "", POR_CONFIRMAR])
    aplicar_ficha(r, nf)
    assert "Atenção" not in r["duvida"]
    assert ("Poder de corte 100 kA: a ficha técnica tem vários valores conforme a tensão (150 kA a 690 V; " in r["duvida"]
            and "100 kA a 415 V); indique a tensão." in r["duvida"])
    assert r["confianca"] == FALTA_CONFIRMAR and r["medidas"][0][3] == POR_CONFIRMAR


def test_fichas__outro_valor_a_tensao_pedida_continua_com_atencao():
    nf = confirmar_na_ficha("disjuntor motor Hager MM506N 150kA 415V", "Disjuntor motor 1-1,6A 2,5M", "MM506N",
                            FICHA_MM506N)
    a = nf.achados[("poder de corte", "150 kA")]
    assert not a.varios and a.indica == "100 kA a 415 V"
    r = _linha_mm506n(["poder de corte", "150 kA", "", POR_CONFIRMAR], ["tensão", "415 V", "", POR_CONFIRMAR])
    aplicar_ficha(r, nf)
    assert r["duvida"].startswith("Atenção: poder de corte 150 kA, a ficha técnica indica 100 kA a 415 V.")


def test_fichas__motivo_do_exato_fica_so_com_o_que_falta():
    nf = confirmar_na_ficha("disjuntor motor Hager MM506N 100kA 415V", "Disjuntor motor 1-1,6A 2,5M", "MM506N",
                            FICHA_MM506N)
    r = _linha_mm506n(["poder de corte", "100 kA", "", POR_CONFIRMAR], ["tensão", "415 V", "", POR_CONFIRMAR])
    aplicar_ficha(r, nf)
    assert r["medidas"][0][3] == CONFERE and r["confianca"] == FALTA_CONFIRMAR
    assert r["porque"].startswith("Falta confirmar: 415 V (")  # só o que falta (regra 3.23)
    tudo = _linha_mm506n(["poder de corte", "100 kA", "", POR_CONFIRMAR])
    aplicar_ficha(tudo, nf)
    assert tudo["confianca"] == IGUAL and tudo["porque"].startswith("Igual:")


# ====================================================================================================================
# FONTES_PODE_SERVIR
# Numa fonte, a corrente e a potência são mínimas até `fonte_max_vezes` vezes a pedida: a mais confere e mostra o valor
# e o pedido ("120 W, pediu 60 W"); abaixo, ou acima do máximo, não confere. Nos outros materiais são fixas.
# ====================================================================================================================
@pytest.mark.parametrize("pedido, produto, estado, acima", [
    ("fonte 24V 500mA", "Fonte de alimentação 24V 1A", CONFERE, "1000 mA (escrito 1 A), pediu 500 mA"),
    ("fonte 24V 60W", "Fonte de alimentação 24V 120W", CONFERE, "120 W, pediu 60 W"),
    ("fonte 24V 500mA", "Fonte de alimentação 24V 2,5A", NAO_CONFERE, None),  # mais do que 2 vezes
    ("fonte 24V 500mA", "Fonte de alimentação 24V 0,3A", NAO_CONFERE, None),  # menos corrente
    ("disjuntor 16A", "Disjuntor 1P+N 25A curva C", NAO_CONFERE, None),         # só nas fontes
    ("diferencial 40A 30mA", "Interruptor diferencial 63A 30mA", NAO_CONFERE, None),
    ("fusível 10A", "Fusível cilíndrico 10x38 16A gG", NAO_CONFERE, None),
    ("relé térmico 4A", "Relé térmico 6A", NAO_CONFERE, None),
])
def test_fontes_pode_servir__so_nas_fontes_com_a_tensao_certa_e_mais_corrente(pedido, produto, estado, acima):
    """A corrente e a potência de uma fonte são mínimas, de 1 a `fonte_max_vezes` vezes a pedida (regras 3.2, 4.10)."""
    c = comparar(pedido, produto)
    assert [m[3] for m in c.medidas if m[0] in ("corrente", "potência")] == [estado]
    assert c.acima == ((acima,) if acima else ())


def test_fontes_pode_servir__o_exato_antes_do_superior():
    """O valor exato antes do superior; a de menos corrente não serve e fica excluída (regras 4.1, 5.3)."""
    pedido = "fonte 24V 500mA"
    out = rank_candidates([
        candidate(pedido, 1, "BAIXA-03", None, "f", "Fonte de alimentação 24V 0,3A", "https://www.fornecedor1.pt/p/a", score=0.9),
        candidate(pedido, 1, "ALTA-1", None, "f", "Fonte de alimentação 24V 1A", "https://www.fornecedor1.pt/p/b", score=0.8),
        candidate(pedido, 1, "EXATA-05", None, "f", "Fonte de alimentação 24V 0,5A", "https://www.fornecedor1.pt/p/c", score=0.4),
    ], pedido)
    assert [(r["referencia"], r["confianca"]) for r in out] == [("EXATA-05", IGUAL), ("ALTA-1", IGUAL),
                                                                ("BAIXA-03", NAO_SERVE)]
    assert "1000 mA (escrito 1 A), pediu 500 mA." in out[1]["duvida"] and out[2]["excluido"]


# ====================================================================================================================
# PAGINAS
# Na página da loja, as medidas só se confirmam no que é do próprio produto (nome, descrição, características): nunca
# nos produtos relacionados, acessórios, sugestões e menus. Num contactor, a tensão só na linha de comando (bobina).
# Excertos do HTML real da página do 3RT2023-1AB00 na Sonepar.
# ====================================================================================================================
def _sonepar_3rt(comando: str = "<li>Tensão de controle: CA 24 V</li>") -> str:
    """A página do 3RT2023-1AB00 na loja.sonepar.pt, com as zonas que contam e as que não contam."""
    return f"""<html><head><title>Siemens - 3RT2023-1AB00 CONTACTOR 9A 4KW | Sonepar Portugal</title></head><body>
<div id="sonepar" class="main">
<div class="drawerRoot products"><div class="drawer left"><div class="navigationDrawer"><div class="optionsBox">
<div class="options sub"><div>Produtos industriais Controlo &amp; Proteção Motores Contatores &amp; Reles Proteção
Fontes de alimentação 24V DC</div></div></div></div></div></div>
<div class="drawerRoot shoppingCart"><div class="drawer cart"><div class="navigationDrawer">
<div class="optionsBox emptyCart"><h3>Carrinho de compras</h3><ul><li>O seu carrinho encontra-se vazio</li></ul></div>
</div></div></div>
<div class="drawerRoot detail" v-if="product.ui.specs"><div class="drawer medium right"><div class="navigationDrawer">
<div class="optionsBox"><div class="options info"><h3>Especificações técnicas</h3><ul>
<li class="d-flex"><div class="tit">Corrente nominal de operação Ie em AC-3, 400 V</div><div>9</div></li>
<li class="d-flex"><div class="tit">Potência de operação nominal em AC-3, 400 V</div><div>4</div></li>
<li class="d-flex"><div class="tit">Tensão de alimentação de corrente nominal de 50 Hz AC</div><div>24</div></li>
<li class="d-flex"><div class="tit">Tensão de operação de 50 Hz CA</div><div>690</div></li>
<li class="d-flex"><div class="tit">Tipo de tensão para atuação</div><div>AC</div></li>
</ul></div></div></div></div></div>
<div class="drawerRoot detail" v-if="product.ui.description"><div class="drawer medium right"><div class="navigationDrawer">
<div class="optionsBox"><div class="options info"><h3>Descrição</h3><ul><li class="text">
<h3>Contator de potência SIRIUS 3RT2</h3><p>Contator de potência para ligar motores com alta fiabilidade e desempenho.</p>
<h4>Detalhes técnicos:</h4><ul><li>Modelo: CA-3e/CA-3</li><li>Corrente: 9 A</li><li>Potência: 4 kW / 400 V</li>
<li>Número de polos: 3</li>{comando}<li>Frequência: 50 Hz</li><li>Contatos auxiliares: 1 NA + 1 NF</li></ul>
</li></ul></div></div></div></div></div>
<div class="container marginTop">
<div class="row breadcrums"><div class="col-auto">Produtos industriais</div><div class="col-auto">Siemens - 3RT2023-1AB00 CONTACTOR 9A 4KW</div></div>
<div class="row"><div class="col-md-8"><div class="row marginBottom56">
<div class="productHeader marginBottom20"><h1>Siemens - 3RT2023-1AB00 CONTACTOR 9A 4KW</h1>
<div class="chips"><div>Ref. fabricante 3RT20231AB00</div><div>Ref. Sonepar 204064</div><div>GTIN 4011209831247</div></div></div>
<div class="col-md-5"><div class="productInfo"><h2>Especificações essenciais</h2><ul class="ul">
<li>Corrente nominal de operação Ie em AC-3, 400 V: 9</li><li>Potência de operação nominal em AC-3, 400 V: 4</li>
<li class="view-more d-none">Tensão de alimentação de corrente nominal de 50 Hz AC: 24</li>
<li class="view-more d-none">Tipo de tensão para atuação: AC</li></ul></div></div></div>
<div class="accessoriesBuy marginBottom56"><div class="accessoriesHeader"><h2>Complete a sua compra</h2>
<p>1 acessório compatível com este produto</p></div><ul class="accessoriesRows"><li class="accessoryRow">
<div class="content"><strong>Siemens</strong> 3RT2916-1CD00 SUPRESSOR VARIST 24V DC</div></li></ul></div>
</div></div>
<div class="row alsoNeeded marginBottom56"><h5>Produtos que também podem responder às suas necessidades</h5>
<ul class="slickProducts productsList">
<li><div class="item"><div class="content"><a href="https://loja.sonepar.pt/produtos/w01/01/01/5sm26220-bl-dif-2p-40a-300ma_001520"><h2><strong>Siemens</strong>5SM26220 BL DIF 2P 40A 300MA</h2></a></div>
<div class="chips"><div>Ref. fabricante 5SM26220</div><div>Ref. Sonepar 001520</div></div></div></li>
<li><div class="item"><div class="content"><a href="https://loja.sonepar.pt/produtos/w01/01/01/3rt20161bb42-cont4kw3p1nf24vdc_100079"><h2><strong>Siemens</strong>3RT20161BB42 CONT4KW3P1NF24VDC</h2></a></div>
<div class="chips"><div>Ref. fabricante 3RT20161BB42</div><div>Ref. Sonepar 100079</div></div></div></li>
<li><div class="item"><div class="content"><a href="https://loja.sonepar.pt/produtos/w01/01/01/3rt2016-1bb41-contactor-24dc_113914"><h2><strong>Siemens</strong>3RT2016-1BB41 CONTACTOR 24DC</h2></a></div>
<div class="chips"><div>Ref. fabricante 3RT20161BB41</div><div>Ref. Sonepar 113914</div></div></div></li>
</ul></div></div></div>
<footer class="container-fluid"><p>© Sonepar Portugal 2026</p></footer></body></html>"""


URL_3RT = "https://loja.sonepar.pt/produtos/w01/01/01/3rt2023-1ab00-contactor-9a-4kw_204064"


def _pagina_3rt(comando: str = "<li>Tensão de controle: CA 24 V</li>") -> Page:
    return parse_html(URL_3RT, _sonepar_3rt(comando), ["loja.sonepar.pt"])


def _medida(r: dict, nome: str) -> list:
    return next(m for m in r["medidas"] if m[0] == nome)


def test_paginas__texto_do_produto_sem_relacionados_acessorios_nem_menus():
    p = _pagina_3rt()
    produto = p.texto_produto.splitlines()
    assert "Siemens - 3RT2023-1AB00 CONTACTOR 9A 4KW" in produto
    assert "Tensão de controle: CA 24 V" in produto
    assert "Tensão de alimentação de corrente nominal de 50 Hz AC 24" in produto  # tabela: rótulo e valor na mesma linha
    for de_fora in ("3RT20161BB42", "CONT4KW3P1NF24VDC", "CONTACTOR 24DC", "5SM26220", "SUPRESSOR", "Complete a sua compra",
                    "Carrinho", "Fontes de alimentação", "Produtos que também", "Sonepar Portugal 2026"):
        assert de_fora not in p.texto_produto
    # o texto da página continua todo (para ler a referência e o código da loja)
    assert "CONT4KW3P1NF24VDC" in p.texto and "Ref. fabricante 3RT20231AB00" in p.texto


def test_paginas__medida_so_no_nome_de_outro_produto_fica_por_confirmar():
    # sem a linha da tensão de comando, a página só diz "24 V DC" no nome do 3RT20161BB42 e do 3RT2016-1BB41
    p = _pagina_3rt(comando="")
    assert "24DC" in p.texto and "24DC" not in p.texto_produto and "24VDC" not in p.texto_produto
    r = next(x for x in extract_without_engine([p], "contactor 9A 4kW 24V DC") if x["referencia"] == "3RT2023-1AB00")
    assert _medida(r, "tensão")[3] == POR_CONFIRMAR
    # o DC dos outros produtos não conta; a zona deste diz "Tipo de tensão para atuação AC" e nunca DC: não confere
    # (desde que a zona do produto também contradiz, ver test_referencia_certa__pagina_do_produto_tambem_contradiz)
    assert _medida(r, "AC/DC")[2:] == ["AC (na página)", NAO_CONFERE]
    assert r["confianca"] != IGUAL


def test_paginas__relacionados_de_outra_loja_tambem_nao_contam():
    html = ("<html><body><main><div class='product-info'><h1>Fonte de alimentação 24V DC ref FA-24</h1>"
            "<table><tr><td>Tensão de saída</td><td>24 V</td></tr></table></div>"
            "<section class='related-products'><h2>Também lhe pode interessar</h2>"
            "<div class='card'>Fonte de alimentação 24V 5A ref FA-245</div></section></main></body></html>")
    p = parse_html("https://www.fornecedor1.pt/p/fa-24", html, ALLOWED)
    assert "5A" not in p.texto_produto and "Tensão de saída 24 V" in p.texto_produto
    c = comparar("fonte 24V 5A", "Fonte de alimentação 24V DC ref FA-24", p.texto_produto)
    assert [m[3] for m in c.medidas if m[0] == "corrente"] == [POR_CONFIRMAR]
    assert [m[3] for m in c.medidas if m[0] == "tensão"] == [CONFERE]


def test_paginas__sem_zonas_do_produto_a_pagina_nao_confirma_medidas():
    p = parse_html("https://www.fornecedor1.pt/p/x", "<html><body><main><p>Fonte 24V 5A FA-245</p></main></body></html>", ALLOWED)
    assert p.texto_produto is None and "5A" in p.texto
    r = rank_candidates([candidate("fonte 24V 5A", 1, "FA-245", None, "f", "Fonte de alimentação", p.url, score=0.9,
                                   texto=p.texto_produto or "")], "fonte 24V 5A")[0]
    assert {m[0]: m[3] for m in r["medidas"]} == {"corrente": POR_CONFIRMAR, "tensão": POR_CONFIRMAR}


PAGINA_3RT = "\n".join([  # o texto do produto, como sai da página real
    "Siemens - 3RT2023-1AB00 CONTACTOR 9A 4KW",
    "Corrente nominal de operação Ie em AC-3, 400 V 9",
    "Potência: 4 kW / 400 V",
    "Tensão de controle: CA 24 V",
    "Tensão de serviço dos contatos auxiliares 230 V",
    "Tipo de tensão para atuação: AC",
])


@pytest.mark.parametrize("pedido, tensao, ac_dc", [
    ("contactor 9A 4kW 24V", CONFERE, None),
    ("contactor 9A 4kW 400V", POR_CONFIRMAR, None),          # 400 V é o da potência
    ("contactor 9A 4kW 230V", POR_CONFIRMAR, None),          # 230 V é o dos contactos auxiliares
    ("contactor 9A 4kW 24V AC", CONFERE, CONFERE),
    ("contactor 9A 4kW 24V DC", POR_CONFIRMAR, POR_CONFIRMAR),  # a bobina é AC
])
def test_paginas__contactor_tensao_so_na_linha_de_comando(pedido, tensao, ac_dc):
    c = comparar(pedido, CONTACTOR, PAGINA_3RT)
    estados = {m[0]: m[3] for m in c.medidas}
    assert estados["tensão"] == tensao
    assert estados.get("AC/DC") == ac_dc
    assert NAO_CONFERE not in estados.values()  # a página nunca contradiz


def test_paginas__bobina_ac_ou_dc_sem_o_pedido_dizer_so_avisa():
    c = comparar("contactor 9A 4kW 24V", CONTACTOR, PAGINA_3RT)
    assert c.nota == "Bobina 24 V AC; o pedido não indica AC ou DC"
    d = decidir(None, False, False, 0, False, c, "")
    assert d["confianca"] == IGUAL and "Bobina 24 V AC; o pedido não indica AC ou DC." in d["duvida"]
    assert comparar("contactor 9A 24V", "Contactor 3P +1 NA 9A 24 VDC").nota == "Bobina 24 V DC; o pedido não indica AC ou DC"
    assert comparar("contactor 9A 4kW 24V AC", CONTACTOR, PAGINA_3RT).nota == ""   # o pedido já diz
    assert comparar("disjuntor motor 1,6A 24V", "Disjuntor motor 1-1,6A", PAGINA_3RT).nota == ""  # não tem bobina
    assert comparar("fonte 24V", "Fonte de alimentação 24V DC").nota == ""


def test_paginas__na_pagina_real_a_bobina_confirma_e_avisa():
    p = _pagina_3rt()
    r = next(x for x in extract_without_engine([p], "contactor 9A 4kW 24V") if x["referencia"] == "3RT2023-1AB00")
    encontrado, estado = _medida(r, "tensão")[2:]  # com a linha da página de onde veio (a da bobina)
    assert estado == CONFERE and encontrado.startswith("24 V (na página: «") and "controle" in encontrado
    assert "Bobina 24 V AC; o pedido não indica AC ou DC." in r["duvida"]


def test_fichas__tensao_de_controle_e_a_tensao_de_comando():
    linhas = _linhas(["tensão de controle\n● em 50 Hz valor nominal 24 V CA"], False)
    assert [(ln.chave, ln.valor, ln.corrente) for ln in linhas] == [("Vcomando", (24.0, 24.0), "AC")]


def test_fichas__bobina_ac_sem_o_pedido_dizer_vai_para_a_duvida_uma_vez():
    nf = confirmar_na_ficha("contactor 9A 4kW 24V", CONTACTOR, "3RT2023-1AB00", FICHA_3RT)
    assert nf.nota == "Bobina 24 V AC; o pedido não indica AC ou DC"
    assert confirmar_na_ficha("contactor 9A 4kW 24V AC", CONTACTOR, "3RT2023-1AB00", FICHA_3RT).nota == ""
    r = _linha_contactor("24 V")
    aplicar_ficha(r, nf)
    assert r["confianca"] == IGUAL and r["duvida"].count("Bobina 24 V AC") == 1
    ja_dito = _linha_contactor("24 V")
    ja_dito["duvida"] += " Bobina 24 V AC; o pedido não indica AC ou DC."
    aplicar_ficha(ja_dito, nf)
    assert ja_dito["duvida"].count("Bobina 24 V AC") == 1


# ====================================================================================================================
# INSTANCIA_UNICA
# Uma só janela do programa: abrir outra vez mostra a que já está aberta (Qt offscreen, pastas temporárias).
# ====================================================================================================================
@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def abrir(qapp, tmp_path):
    """Fábrica de arranques do programa nesta pasta."""
    criadas = []

    def criar(pasta=tmp_path):
        criadas.append(InstanciaUnica(pasta))
        return criadas[-1]

    yield criar
    for i in criadas:
        i.libertar()


@pytest.fixture
def janela(qapp, store):
    w = nova_janela(Config(), store)
    w.abrir()
    yield w
    w.close()
    w.deleteLater()
    QApplication.processEvents()


def segundo_clique(pasta, durante=lambda s: None) -> bool:
    """Outro arranque ao mesmo tempo, noutro processo (como no atalho), com a janela aberta a trabalhar.
    durante(segundos) corre desde que o outro processo tenta abrir. Devolve o que o arrancar() deu: a espera
    dele (60 s) é maior do que o limite deste teste, por isso nunca abre só por ter desistido de esperar."""
    codigo = ("import sys; from pathlib import Path; from PySide6.QtCore import QCoreApplication; "
              "a = QCoreApplication([]); from app.ui.instancia import InstanciaUnica; "
              "i = InstanciaUnica(Path(sys.argv[1])); print('pronto', flush=True); "
              "r = i.arrancar(60); i.libertar(); sys.exit(10 if r else 20)")
    p = subprocess.Popen([sys.executable, "-c", codigo, str(pasta)], cwd=RAIZ, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "pronto"
    inicio = time.monotonic()
    while p.poll() is None and time.monotonic() - inicio < 20:
        durante(time.monotonic() - inicio)
        QApplication.processEvents()
        time.sleep(0.005)
    if p.poll() is None:
        p.kill()
    p.stdout.close()
    assert p.wait() in (10, 20), f"o segundo arranque falhou ou ficou à espera (código {p.returncode})"
    return p.returncode == 10


def test_instancia_unica__segundo_clique_mostra_a_janela_minimizada(abrir, janela, tmp_path):
    primeira = abrir()
    assert primeira.arrancar()
    primeira.atender(janela.trazer_para_a_frente)
    janela.showMinimized()
    QApplication.processEvents()
    assert janela.isMinimized()
    assert segundo_clique(tmp_path) is False  # não abre outra
    assert not janela.isMinimized() and janela.isMaximized()  # volta como estava
    assert segundo_clique(tmp_path) is False  # e continua a responder


def test_instancia_unica__ecra_inteiro_mantem_se(janela):
    janela.alternar_ecra_inteiro()
    assert janela.trazer_para_a_frente()
    assert janela.isFullScreen()


def test_instancia_unica__com_as_definicoes_abertas_ativa_as_definicoes(janela):
    d = SettingsDialog(janela.definicoes, janela)
    d.setModal(True)
    d.show()
    QApplication.processEvents()
    assert janela.trazer_para_a_frente()
    QApplication.processEvents()
    assert QApplication.activeWindow() is d
    d.close()


def test_instancia_unica__com_uma_caixa_do_windows_aberta_ativa_a_janela(janela):
    """Escolher ficheiros abre uma caixa do Windows; a do Qt existe mas é invisível: ativá-la levava o teclado
    para uma janela que não se vê."""
    class Caixa(QDialog):
        ativada = False

        def activateWindow(self):
            self.ativada = True

    d = Caixa(janela)
    d.setAttribute(Qt.WA_DontShowOnScreen)  # é assim que o Qt a marca
    d.setModal(True)
    d.show()
    QApplication.processEvents()
    assert QApplication.activeModalWidget() is d
    assert janela.trazer_para_a_frente()
    assert not d.ativada
    d.close()


def test_instancia_unica__clique_enquanto_ainda_esta_a_abrir_espera_pela_janela(abrir, janela, tmp_path):
    primeira = abrir()
    assert primeira.arrancar()
    atendeu = []

    def pronta(segundos):
        if segundos > 1.5 and not atendeu:
            atendeu.append(segundos)
            primeira.atender(janela.trazer_para_a_frente)

    assert segundo_clique(tmp_path, pronta) is False
    assert atendeu


def test_instancia_unica__clique_com_a_janela_ocupada_espera_que_acabe(abrir, janela, tmp_path):
    """A janela pode ficar uns segundos sem responder: o clique espera e não abre outra."""
    primeira = abrir()
    assert primeira.arrancar()
    primeira.atender(janela.trazer_para_a_frente)
    ocupada = iter([3.0])
    assert segundo_clique(tmp_path, lambda seg: time.sleep(next(ocupada, 0))) is False


def test_instancia_unica__clique_enquanto_esta_a_fechar_abre_uma_janela_nova(abrir, janela, tmp_path):
    primeira = abrir()
    assert primeira.arrancar()
    primeira.atender(janela.trazer_para_a_frente)
    janela.close()
    assert janela.trazer_para_a_frente() is False  # a janela fechada não volta a aparecer
    assert segundo_clique(tmp_path, lambda seg: primeira.libertar() if seg > 0.5 else None) is True
    assert not janela.isVisible()


@pytest.mark.parametrize("com_janela", [True, False])
def test_instancia_unica__programa_preso_nao_impede_de_abrir(abrir, com_janela):
    """Preso a arrancar ou com a janela bloqueada: ao fim da espera, o clique no atalho abre outra."""
    primeira = abrir()
    assert primeira.arrancar()
    if com_janela:
        primeira.atender(lambda: True)  # sem processar eventos, nunca responde
    inicio = time.monotonic()
    assert abrir().arrancar(espera_s=0.6) is True
    assert 0.6 <= time.monotonic() - inicio < 5


@pytest.mark.parametrize("com_janela", [True, False])
def test_instancia_unica__fechar_a_forca_abre_logo_outra(abrir, tmp_path, com_janela):
    """O processo acabou sem largar o cadeado (falha, ou janela bloqueada fechada pelo Windows) com um clique já à
    espera: esse clique abre a janela nova assim que o outro acaba, sem esperar pelo limite."""
    codigo = ("import os, sys, time; from pathlib import Path; from PySide6.QtCore import QCoreApplication; "
              "a = QCoreApplication([]); from app.ui.instancia import InstanciaUnica; "
              "i = InstanciaUnica(Path(sys.argv[1])); assert i.arrancar(); "
              "sys.argv[2] == 'True' and i.atender(lambda: True); print('pronto', flush=True); "
              "time.sleep(1.5); os._exit(7)")  # bloqueado: nunca processa eventos
    p = subprocess.Popen([sys.executable, "-c", codigo, str(tmp_path), str(com_janela)], cwd=RAIZ,
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "pronto"
    inicio = time.monotonic()
    assert abrir().arrancar(espera_s=30) is True
    assert 1 < time.monotonic() - inicio < 10
    p.stdout.close()
    assert p.wait(10) == 7


def test_instancia_unica__pastas_diferentes_sao_programas_diferentes(abrir, tmp_path):
    assert abrir(tmp_path / "a").arrancar() and abrir(tmp_path / "b").arrancar()


def test_instancia_unica__main_verifica_antes_de_carregar_a_interface():
    """A interface demora segundos a carregar: é nesse tempo que se volta a clicar no atalho."""
    txt = (RAIZ / "main.py").read_text(encoding="utf-8")
    assert txt.index("instancia.arrancar()") < txt.index("import MainWindow")
    assert txt.index("w.abrir()") < txt.index("instancia.atender(w.trazer_para_a_frente)") < txt.index("app.exec()")


# ====================================================================================================================
# JANELA
# Janela principal: abre maximizada, F11 (ecrã inteiro), menus no topo à esquerda e nada esmagado em ecrãs de portátil
# (Qt offscreen).
# ====================================================================================================================
# altura útil de uma janela maximizada: portátil 1366x768 e 1920x1080 a 125% (sem barra de tarefas nem título)
PORTATIL_768 = (1366, 689)
PORTATIL_1080_150 = (1278, 661)  # 1920x1080 a 150%: o ecrã do utilizador, o mais apertado
PORTATIL_1080_125 = (1536, 785)
ECRA_1080 = (1920, 1009)


def processar(n: int = 40) -> None:
    for _ in range(n):
        QApplication.processEvents()


@pytest.fixture
def janela_medida(qapp, store):
    """Fábrica: janela com um projeto aberto, já mostrada com o tamanho pedido (como uma janela maximizada,
    que não pode crescer para lá do ecrã)."""
    abertas = []

    def criar(tamanho=None, com_projeto=True):
        w = nova_janela(Config(), store)
        if com_projeto:
            p = store.create(f"Obra {len(abertas) + 1}")
            w.reload_projects(p.id)
        if tamanho:
            w.setFixedSize(*tamanho)
            w.show()
            processar()
        abertas.append(w)
        return w

    yield criar
    for w in abertas:
        w.close()
        w.deleteLater()
    processar(5)


def acao(w: MainWindow, menu: str, texto: str):
    m = next(m for m in w.menus if m.title().replace("&", "") == menu)
    return next(a for a in m.actions() if a.text() == texto)


def esmagados(raiz: QWidget) -> list[str]:
    """Botões, caixas e campos visíveis com menos altura do que o mínimo que precisam para se lerem."""
    maus = []
    for c in raiz.findChildren(QWidget):
        if not isinstance(c, (QAbstractButton, QLineEdit, QComboBox)) or not c.isVisible():
            continue
        if isinstance(c, QToolButton) and isinstance(c.parent(), QLineEdit):
            continue  # a lupa dentro da caixa de texto é pequena de propósito
        if c.height() < c.minimumSizeHint().height():
            maus.append(f"{type(c).__name__} {getattr(c, 'text', lambda: '')()!r}: {c.height()} px")
    return maus


# ---------------------------------------------------------------- arranque e ecrã inteiro
def test_janela__atalho_do_ambiente_de_trabalho_abre_maximizada(janela_medida):
    assert "w.abrir()" in (RAIZ / "main.py").read_text(encoding="utf-8")  # o main.py usa o arranque maximizado
    w = janela_medida()
    w.abrir()
    processar()
    assert w.isMaximized()


def test_janela__f11_alterna_ecra_inteiro_e_volta_a_maximizada(janela_medida):
    w = janela_medida()
    w.abrir()
    processar()
    assert w.a_ecra.shortcut().toString() == "F11"
    w.a_ecra.trigger()
    processar()
    assert w.isFullScreen() and w.a_ecra.isChecked()
    assert "F11" in w.statusBar().currentMessage()  # diz como sair
    w.a_ecra.trigger()
    processar()
    assert not w.isFullScreen() and w.isMaximized() and not w.a_ecra.isChecked()


def test_janela__em_janela_cabe_num_portatil_de_768(janela_medida):
    """A altura mínima da janela tem de caber no ecrã: antes passava dos 1000 px e, maximizada, o Qt esmagava
    as linhas do painel guiado."""
    w = janela_medida()
    ate_ao_material(w.vista().conversa, "Automação", "Sensor indutivo")  # o material com mais opções
    processar()
    minimo = w.minimumSizeHint()
    assert minimo.height() <= PORTATIL_1080_150[1]
    assert minimo.width() <= PORTATIL_1080_150[0]  # antes o lado direito (Foto, Exportar) ficava fora do ecrã
    v = w.vista()  # ao comparar: duas tabelas lado a lado, com títulos compridos
    v.t_cmp.show()
    for t in (v.t_main, v.t_cmp):
        t.header.setText("Google Gemini (gratuito)  ·  123.4 s  ·  0.0000 USD, com mais texto do que cabe")
        t.add_results([{"referencia": "R1", "confianca": "exato", "pedido": "disjuntor"}])
        t.b_filtros.setChecked(True)
    processar()
    assert w.minimumSizeHint().width() <= PORTATIL_1080_150[0]


# ---------------------------------------------------------------- menus
def test_janela__menus_no_topo_a_esquerda_como_no_vscode(janela_medida):
    w = janela_medida(PORTATIL_1080_125)
    assert [m.title().replace("&", "") for m in w.menus] == ["Ficheiro", "Pesquisa", "Resultados", "Ver",
                                                             "Definições", "Ajuda"]
    barra = w.barra_menus.mapTo(w, QPoint(0, 0))
    motor = w.engine_box.mapTo(w, QPoint(0, 0))
    assert barra.y() < 40 and barra.x() < 250  # em cima, à esquerda (logo a seguir ao logótipo)
    assert barra.x() + w.barra_menus.width() < motor.x()  # o motor fica à direita, na mesma linha
    for m in w.menus:  # Alt+letra abre cada menu
        assert "&" in m.title()


def test_janela__textos_dos_menus_seguem_as_regras(janela_medida):
    w = janela_medida()
    textos = [m.title() for m in w.menus]
    for m in w.menus + [w.menu_motor]:
        textos += [a.text() for a in m.actions()] + [a.statusTip() for a in m.actions()]
    for t in textos:
        assert "—" not in t and not re.search(r"\b(IA|Agente)\b", t), t
        assert not any(0x2600 <= ord(c) <= 0x27BF or ord(c) >= 0x1F000 for c in t), t  # sem emojis


def test_janela__definicoes_no_menu_abrem_a_pagina_certa(janela_medida, monkeypatch):
    w = janela_medida()
    abertas = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: abertas.append(self.tabs.currentIndex()) or 0)
    motores = acao(w, "Definições", "Motores…")
    assert motores.shortcut().toString() == "Ctrl+,"  # como no VS Code
    motores.trigger()
    acao(w, "Definições", "Sites permitidos…").trigger()
    acao(w, "Definições", "Rede local…").trigger()
    acao(w, "Definições", "Uso…").trigger()
    assert abertas == [0, 1, 2, 3]


def test_janela__exa_ligada_fica_verde_como_o_pronto(janela_niveis, tmp_path):
    """Ligada, a Web (Exa) fica com o verde da etiqueta "Pronto" do motor (fundo e ícone); desligada, sem verde."""
    from app.ui import theme
    w = janela_niveis
    w.b_exa.setStyleSheet(theme.stylesheet(tmp_path))  # nos testes, o tema não está aplicado à aplicação

    def fundo() -> str:
        img = w.b_exa.grab().toImage()
        return img.pixelColor(4, img.height() // 2).name()

    assert not w.b_exa.isChecked() and fundo() != theme.OK_FUNDO
    assert w.b_exa.icon().cacheKey() == theme.icon("network", theme.MUTED).cacheKey()
    w.b_exa.click()
    assert w.b_exa.isChecked() and fundo() == theme.OK_FUNDO
    assert w.b_exa.icon().cacheKey() == theme.icon("network", theme.OK).cacheKey()
    assert f"#PillOk {{ background: {theme.OK_FUNDO}; border: 1px solid {theme.OK_BORDA}" in theme.stylesheet(tmp_path)
    w.b_exa.click()
    assert not w.b_exa.isChecked() and fundo() != theme.OK_FUNDO


def test_janela__enviar_so_com_a_lupa(janela_medida):
    """Menos palavras: o botão de enviar é só a lupa (o nome fica na dica e para os leitores de ecrã), com a altura da
    caixa de texto ao lado."""
    v = janela_medida().vista()
    b = v.btn_send
    assert b.text() == "" and not b.icon().isNull() and b.toolTip() == "Enviar (Enter)" and b.accessibleName() == "Enviar"
    assert b.height() >= v.input.height() and b.width() < 60


def test_janela__caixa_de_texto_sem_sugestao(janela_medida):
    """A caixa de texto fica vazia, sem exemplo. Só uma pergunta que pede texto ("Outro") lá põe a sua dica, que sai
    quando a pergunta acaba."""
    v = janela_medida().vista()
    assert v.input.placeholderText() == ""
    v.conversa.chips[OUTRO].click()
    assert v.input.placeholderText() != ""  # a pergunta pede texto: diz o quê
    v.conversa.recomecar()
    assert v.input.placeholderText() == ""


def test_janela__motor_a_usar_no_menu(janela_medida):
    w = janela_medida()
    w._atualizar_menus()
    assert [a.text() for a in w.menu_motor.actions()] == [w.engine_name(m) for m in ("claude", "openai")]
    w.a_motores["openai"].trigger()
    assert w.engine_box.currentData() == "openai"
    w._atualizar_menus()
    assert w.a_motores["openai"].isChecked() and not w.a_motores["claude"].isChecked()


def test_janela__menus_atuam_no_projeto_aberto(janela_medida):
    w = janela_medida()
    v = w.vista()
    ate_ao_material(v.conversa, "Elétrico", "Disjuntor")
    assert not v.conversa.guiao.no_inicio()
    w.a_recomecar.trigger()  # Ctrl+G: volta à primeira pergunta
    assert v.conversa.guiao.no_inicio() and "Elétrico" in v.conversa.chips
    acao(w, "Ver", "Base de dados").trigger()  # Ctrl+2
    assert v.tabs.currentIndex() == 1
    acao(w, "Pesquisa", "Nova pesquisa").trigger()  # Ctrl+F: volta à caixa de pesquisa
    assert v.tabs.currentIndex() == 0
    w.a_comparar.trigger()
    assert v.chk_compare.isChecked()
    w.a_painel.trigger()  # Ctrl+B: esconde e mostra a barra da pesquisa
    assert v.painel.isHidden() and not w.a_painel.isChecked()
    acao(w, "Pesquisa", "Nova pesquisa").trigger()  # Ctrl+F com a barra escondida: ela volta
    assert not v.painel.isHidden() and w.a_painel.isChecked()


def test_janela__sem_projeto_as_acoes_do_projeto_ficam_inativas(janela_medida):
    w = janela_medida(com_projeto=False)
    w._atualizar_menus()
    assert w.vista() is None and w.stack.currentWidget() is w.empty
    assert not acao(w, "Ficheiro", "Exportar resultados…").isEnabled()
    assert acao(w, "Ficheiro", "Novo projeto…").isEnabled() and acao(w, "Ficheiro", "Abrir projeto…").isEnabled()
    acao(w, "Ficheiro", "Exportar resultados…").trigger()  # desativada: não faz nada nem rebenta
    textos = [b.text().strip() for b in w.empty.findChildren(QPushButton)]
    assert textos == ["Novo projeto", "Abrir projeto"]  # o ecrã vazio diz como começar


def test_janela__ajuda_lista_os_atalhos(janela_medida):
    t = janela_medida().texto_atalhos()
    for k in ("F11", "Ctrl+,", "Ctrl+G", "Ctrl+N", "Ctrl+B", "Enter"):
        assert k in t, k
    assert "Ecrã inteiro" in t and "—" not in t


# ---------------------------------------------------------------- nada esmagado com a janela maximizada
def ate_ao_material(c: PainelConversa, tipo: str, material: str) -> None:
    c.chips[tipo].click()
    c.chips[material].click()


@pytest.mark.parametrize("tamanho", [PORTATIL_1080_150, PORTATIL_768, PORTATIL_1080_125, ECRA_1080])
def test_janela__conversa_nunca_fica_esmagada(janela_medida, tamanho):
    w = janela_medida(tamanho)
    c = w.vista().conversa
    for tipo, fam in (("Automação", "Sensor indutivo"), ("Elétrico", "Disjuntor"), ("Pneumático", "Tubo pneumático")):
        ate_ao_material(c, tipo, fam)
        processar()
        assert esmagados(w) == [], (fam, esmagados(w))
        # a pergunta à espera fica à vista, em baixo (a conversa desliza até ela)
        topo = c.ativo.mapTo(c.area.viewport(), QPoint(0, 0)).y()
        assert 0 <= topo and topo + c.ativo.height() <= c.area.viewport().height() + 1, fam
        c.recomecar()


def test_janela__portatil_mostra_a_primeira_pergunta_inteira(janela_medida):
    c = janela_medida(PORTATIL_1080_150).vista().conversa
    assert c.area.verticalScrollBar().maximum() == 0
    assert all(b.isVisible() for b in c.chips.values())


def test_janela__descricao_aproveita_a_largura_livre(janela_medida):
    larguras = []
    for tamanho in (PORTATIL_1080_150, ECRA_1080):
        w = janela_medida(tamanho)
        t = w.vista().t_main
        t.add_results([{"referencia": "R1", "confianca": "exato", "pedido": "disjuntor"}])
        processar()
        larguras.append(t.table.columnWidth(C_DESCRICAO))
        if tamanho == PORTATIL_1080_150:  # menos colunas: no portátil, com a pesquisa à vista, cabem sem deslizar
            assert t.table.horizontalHeader().length() <= t.table.viewport().width()
        w.a_painel.trigger()  # sem a barra da pesquisa, os resultados ficam com a largura dela
        processar()
        larguras.append(t.table.columnWidth(C_DESCRICAO))
        w.a_painel.trigger()
    assert 180 <= larguras[0] and larguras[1] > larguras[0] + 250 and larguras[2] > 600 and larguras[3] > larguras[2] + 250


def test_janela__pesquisa_a_esquerda_e_resultados_com_a_altura_toda(janela_medida, monkeypatch):
    w = janela_medida(PORTATIL_1080_150)
    v = w.vista()
    assert not hasattr(w, "plist")  # a lista de projetos saiu: no lugar dela está a pesquisa
    assert v.input.mapTo(w, QPoint(0, 0)).x() < 40 and v.painel.width() <= 360
    assert v.t_main.mapTo(w, QPoint(0, 0)).x() > v.painel.width() and v.tabs.tabText(0) == "Resultados"
    monkeypatch.setattr(v, "_run", lambda *a, **k: None)  # só a disposição interessa aqui
    ate_ao_material(v.conversa, "Elétrico", "Disjuntor")
    v.tabs.setCurrentIndex(ABAS.index("Base de dados"))
    processar()
    v.search([{"descricao": "disjuntor 16A", "quantidade": None}])
    v.t_main.add_results([{"referencia": f"R{i}", "confianca": "exato", "pedido": "disjuntor"} for i in range(3)])
    processar()
    assert v.tabs.currentIndex() == 0  # pesquisou noutro separador: os resultados vêm para a frente
    assert v.t_main.table.viewport().height() >= 10 * 36  # dez linhas à vista num portátil
    assert v.conversa.guiao.fam.nome == "Disjuntor"  # a conversa continua onde estava
    assert esmagados(w) == []
    v.conversa.recomecar()  # recomeçar volta à primeira pergunta
    assert "Automação" in v.conversa.chips


def test_janela__projeto_aberto_no_botao_e_no_titulo(janela_medida):
    w = janela_medida(PORTATIL_1080_150)
    nome = w.vista().project.nome
    assert w.b_projeto.text() == nome and w.windowTitle() == f"{nome} · ArticLab"
    menu = w.barra_menus.mapTo(w, QPoint(0, 0)).x() + w.barra_menus.width()
    assert 0 <= w.b_projeto.mapTo(w, QPoint(0, 0)).x() - menu < 30  # logo a seguir aos menus
    w._preencher_projetos(w.menu_projeto, acoes=True)
    textos = [a.text() for a in w.menu_projeto.actions() if not a.isSeparator()]
    assert textos == [nome, "Novo projeto…", "Abrir projeto…", "Abrir a pasta do projeto"]
    assert w.menu_projeto.actions()[0].isChecked()


def explorador(monkeypatch, escolha: dict, abertas: list) -> None:
    """O explorador de ficheiros devolve escolha["pasta"] e anota onde abriu."""
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda pai, titulo, inicio: abertas.append(Path(inicio)) or str(escolha["pasta"]))


def test_janela__novo_projeto_abre_o_explorador_na_pasta_dos_projetos(janela_medida, store, tmp_path, monkeypatch):
    w = janela_medida(com_projeto=False)
    raiz = tmp_path / "Projetos"
    (raiz / "Obra Norte").mkdir(parents=True)
    escolha, abertas = {"pasta": raiz / "Obra Norte"}, []
    explorador(monkeypatch, escolha, abertas)
    acao(w, "Ficheiro", "Novo projeto…").trigger()  # escolhe a pasta de uma obra que já tem
    p = w.vista().project
    assert (p.nome, p.pasta) == ("Obra Norte", raiz / "Obra Norte") and w.windowTitle() == "Obra Norte · ArticLab"
    assert (raiz / "Obra Norte" / PASTA_DADOS / "projeto.db").exists()
    # da próxima vez abre na pasta dos projetos; escolher a própria pasta pede o nome e cria lá a pasta do projeto
    escolha["pasta"] = raiz
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Obra Sul: fase 2", True))
    acao(w, "Ficheiro", "Novo projeto…").trigger()
    p = w.vista().project
    assert abertas[1] == raiz and (p.nome, p.pasta) == ("Obra Sul: fase 2", raiz / "Obra Sul fase 2")
    escolha["pasta"] = raiz / "Obra Norte"  # a pasta já tem um projeto: abre-o, não cria outro
    acao(w, "Ficheiro", "Novo projeto…").trigger()
    assert w.vista().project.nome == "Obra Norte" and len(store.list()) == 2
    escolha["pasta"] = ""  # cancelou: nada muda
    acao(w, "Ficheiro", "Novo projeto…").trigger()
    assert w.vista().project.nome == "Obra Norte" and len(store.list()) == 2


def test_janela__projetos_ficam_em_documentos_articlab_projetos(janela_medida, store, tmp_path, monkeypatch):
    docs = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))
    assert pasta_dos_projetos() == docs / "ArticLab" / "Projetos"  # a do programa verdadeiro (main.py)
    w = janela_medida(com_projeto=False)
    projetos = tmp_path / "Documentos" / "ArticLab" / "Projetos"
    store.pasta_projetos = projetos  # como o main.py faz, mas numa pasta de teste
    escolha, abertas = {"pasta": projetos}, []
    explorador(monkeypatch, escolha, abertas)
    nomes = iter(["Obra Norte", "Obra Sul"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (next(nomes), True))
    acao(w, "Ficheiro", "Novo projeto…").trigger()  # abre na pasta dos projetos (criada) e escolhe-a: pede o nome
    p = w.vista().project
    assert abertas == [projetos] and (p.nome, p.pasta) == ("Obra Norte", projetos / "Obra Norte")
    perguntas = []
    monkeypatch.setattr(QMessageBox, "question", lambda pai, titulo, texto: perguntas.append(texto) or QMessageBox.Yes)
    escolha["pasta"] = projetos.parent  # Abrir projeto na pasta do programa, acima da dos projetos: não é a de um
    acao(w, "Ficheiro", "Abrir projeto…").trigger()
    p = w.vista().project
    assert "não a pasta de um projeto" in perguntas[0] and (p.nome, p.pasta) == ("Obra Sul", projetos.parent / "Obra Sul")
    assert not (projetos / PASTA_DADOS).exists() and not (projetos.parent / PASTA_DADOS).exists()
    escolha["pasta"] = ""  # cancela: só interessa onde o explorador abre
    acao(w, "Ficheiro", "Novo projeto…").trigger()
    assert abertas == [projetos] * 3  # um projeto fora dela não muda a pasta dos projetos


def test_janela__abrir_projeto_e_mudar_pelo_menu(janela_medida, tmp_path, monkeypatch):
    w = janela_medida()  # "Obra 1"
    pasta = tmp_path / "Obra Antiga"
    pasta.mkdir()
    explorador(monkeypatch, {"pasta": pasta}, [])
    perguntas = []
    monkeypatch.setattr(QMessageBox, "question", lambda pai, titulo, texto: perguntas.append(texto) or QMessageBox.No)
    acao(w, "Ficheiro", "Abrir projeto…").trigger()
    assert "ainda não tem um projeto" in perguntas[0] and w.vista().project.nome == "Obra 1"  # não criou nada
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    acao(w, "Ficheiro", "Abrir projeto…").trigger()
    assert (w.vista().project.nome, w.vista().project.pasta) == ("Obra Antiga", pasta)
    w._preencher_projetos(w.menu_projetos)
    assert [a.text() for a in w.menu_projetos.actions()] == ["Obra 1", "Obra Antiga"]  # por ordem alfabética
    w.menu_projetos.actions()[0].trigger()
    assert w.vista().project.nome == "Obra 1"


def test_janela__projeto_antigo_passa_para_uma_pasta(janela_medida, tmp_path, monkeypatch):
    w = janela_medida()  # "Obra 1", na pasta do programa
    v = w.vista()
    v.db.save_reference({"referencia": "R-1", "descricao": "tubo", "fornecedor": "a.pt"})
    pasta = tmp_path / "Obras" / "Obra 1"
    pasta.mkdir(parents=True)
    explorador(monkeypatch, {"pasta": pasta}, [])
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    acao(w, "Ficheiro", "Abrir a pasta do projeto").trigger()  # ainda não tem pasta: oferece escolher uma
    p = w.vista().project
    assert p.pasta == pasta and p.nome == "Obra 1" and (pasta / PASTA_DADOS / "projeto.db").exists()
    assert [r["referencia"] for r in w.vista().db.references()] == ["R-1"]


def test_janela__mudar_de_projeto_a_meio_de_uma_pesquisa_nao_se_pode(janela_medida):
    w = janela_medida()
    w.vista().busy(True)
    w._atualizar_menus()
    assert not w.b_projeto.isEnabled() and not acao(w, "Ficheiro", "Novo projeto…").isEnabled()
    assert not acao(w, "Ficheiro", "Apagar projeto…").isEnabled()
    w.vista().busy(False)
    w._atualizar_menus()
    assert w.b_projeto.isEnabled() and acao(w, "Ficheiro", "Apagar projeto…").isEnabled()


# ====================================================================================================================
# LOCAL_CONFIRMADO
# As referências guardadas só se sugerem depois de confirmadas na página da loja.
# ====================================================================================================================
BOA = "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul"  # PUN-12X2-BL, 3.20 EUR
MORTA = "https://www.fornecedor1.pt/p/acabou"
PEDIDO = "tubo pneumático PU 12 mm azul"


def guardar(store, project, **campos):
    store.db(project.id).save_reference({
        "referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt", "descricao": PEDIDO,
        "link": BOA, "preco": "3,20 €", "data": "2025-01-02", **campos})


def pesquisador_local(store, project, transport=None, log=None):
    cfg = make_cfg()
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=transport or fake_site_transport(log)))


@pytest.fixture(params=["com motor", "sem motor"])
def pesquisar(request):
    """Os dois modos respondem da mesma maneira. Devolve (resultado, pedidos feitos ao motor)."""
    def fazer(s):
        motor = FakeProvider()
        r = s.search_item(Engine(motor), PEDIDO, 5) if request.param == "com motor" else s.search_without_engine(PEDIDO, 5)
        return r, motor.calls
    return fazer


def test_local_confirmado__confirmada_com_o_mesmo_preco(store, project, pesquisar):
    guardar(store, project)
    log = []
    r, calls = pesquisar(pesquisador_local(store, project, log=log))
    top = r.resultados[0]
    assert (top["origem"], top["preco"], top["data"], top["quantidade"]) == ("local", "3,20 €", today(), 5)
    assert "Confirmada na loja." in top["duvida"] and not r.avisos and calls == [] and r.motor is None
    assert [u for u in log if "robots" not in u] == [BOA]  # só a página dela


def test_local_confirmado__o_preco_mudou(store, project, pesquisar):
    guardar(store, project, preco="2,90 €")
    r, _ = pesquisar(pesquisador_local(store, project))
    top = r.resultados[0]
    assert (top["preco"], top["data"]) == ("3.20 EUR", today())
    assert "estava guardado 2,90 € (2025-01-02)" in top["duvida"]
    assert r.avisos == ["PUN-12X2-BL: o preço mudou de 2,90 € (2025-01-02) para 3.20 EUR."]
    (g,) = store.db(project.id).references()
    assert (g["preco"], g["data"]) == ("2,90 €", "2025-01-02")  # a base só muda quando se grava


def test_local_confirmado__ja_nao_existe_procura_se_outra_vez(store, project, pesquisar):
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    r, _ = pesquisar(pesquisador_local(store, project))
    assert "VELHA-1: a página guardada já não existe em fornecedor1.pt." in r.avisos
    assert r.resultados[0]["referencia"] == "PUN-12X2-BL" and r.resultados[0]["origem"] == "web"
    assert "VELHA-1" not in [x["referencia"] for x in r.resultados]
    assert len(store.db(project.id).references()) == 1  # não se apaga nada


def test_local_confirmado__so_uma_das_guardadas_acabou(store, project, pesquisar):
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    guardar(store, project, descricao=PEDIDO + " rolo")
    r, calls = pesquisar(pesquisador_local(store, project))
    assert [x["referencia"] for x in r.resultados] == ["PUN-12X2-BL"]
    assert r.resultados[0]["confianca"] == IGUAL and calls == [] and len(r.avisos) == 1  # regra 6.2


def test_local_confirmado__o_motor_nao_recebe_as_que_acabaram(store, project):
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    pedidos = []

    class Motor(FakeProvider):
        def complete_json(self, system, user, *a, **k):
            pedidos.append(user)
            return super().complete_json(system, user, *a, **k)
    pesquisador_local(store, project).search_item(Engine(Motor()), PEDIDO)
    assert pedidos and "VELHA-1" not in "".join(pedidos)


@pytest.mark.parametrize("campos, nota", [
    ({"link": None}, "Sem página da loja para confirmar."),
    ({"link": "https://outra.pt/p/1"}, "Não foi possível confirmar na loja."),
    ({"link": "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-8mm"}, "já não mostra esta referência")])
def test_local_confirmado__sem_confirmacao_fica_como_estava_guardada(store, project, pesquisar, campos, nota):
    guardar(store, project, **campos)
    r, calls = pesquisar(pesquisador_local(store, project))
    top = r.resultados[0]
    assert nota in top["duvida"] and (top["preco"], top["data"]) == ("3,20 €", "2025-01-02") and calls == []


def test_local_confirmado__sem_rede_responde_na_mesma(store, project, pesquisar):
    def sem_rede(req):
        raise httpx.ConnectError("sem rede")
    guardar(store, project)
    r, _ = pesquisar(pesquisador_local(store, project, httpx.MockTransport(sem_rede)))
    assert r.encontrado and "Não foi possível confirmar" in r.resultados[0]["duvida"]


def test_local_confirmado__loja_lenta_nao_prende_a_resposta(store, project, pesquisar, monkeypatch):
    valores(monkeypatch, base_espera_s=0.2)
    solta = threading.Event()

    def lento(req):
        solta.wait(5)
        return httpx.Response(404)
    guardar(store, project)
    t0 = time.perf_counter()
    r, _ = pesquisar(pesquisador_local(store, project, httpx.MockTransport(lento)))
    assert time.perf_counter() - t0 < 2 and "Não foi possível confirmar" in r.resultados[0]["duvida"]
    solta.set()


def test_local_confirmado__as_que_o_motor_escolhe_tambem_se_confirmam(store, project):
    """Com "procurar nos sites", o motor recebe as guardadas como fonte e pode devolvê-las."""
    guardar(store, project, preco="2,90 €")
    motor = FakeProvider(extraction={"resultados": [{"referencia": "PUN-12X2-BL", "fonte": 1, "confianca": "exato"}]})
    top = pesquisador_local(store, project).search_item(Engine(motor), PEDIDO, force_web=True).resultados[0]
    assert top["origem"] == "local" and top["preco"] == "3.20 EUR" and "estava guardado 2,90 €" in top["duvida"]
    assert "nota" not in top
    store.db(project.id).delete_reference(store.db(project.id).references()[0]["id"])
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    motor.extraction = {"resultados": [{"referencia": "VELHA-1", "fonte": 1, "confianca": "exato"}]}
    r = pesquisador_local(store, project).search_item(Engine(motor), PEDIDO, force_web=True)
    assert r.resultados[0]["referencia"] == NAO_ENCONTRADO and "já não existe" in r.resultados[0]["duvida"]


@pytest.mark.parametrize("guardado, da_loja, texto, estado", [
    ("3,20 €", "3.20 EUR", "", "igual"), ("3,20 €/m s/IVA", "3.20", "", "igual"),
    ("10,00 € s/IVA", "12.30 EUR", "10,00 € s/IVA 12,30 € c/IVA", "igual"),  # a loja mostra os dois
    ("10,00 €", "12.30 EUR", "12,30 €", "mudou"),
    ("5,00 €", "4.00 EUR", "antes 5,00 € agora 4,00 €", "mudou"),            # o antigo ainda lá está riscado
    ("5,00 €", None, "PVP 5,00 €", "igual"), ("5,00 €", None, "inicie sessão", "sem preço"),
    (None, "4.00 EUR", "", "novo"), (None, None, "", "sem preço"), ("sob consulta", "4.00 EUR", "", "novo")])
def test_local_confirmado__comparar_preco(guardado, da_loja, texto, estado):
    assert comparar_preco(guardado, da_loja, texto) == estado


# ====================================================================================================================
# LOGS
# Registo de erros e métricas: em pastas temporárias, sem rede nem créditos.
# ====================================================================================================================
CHAVES = ["sk-ant-api03-AbCdEf123456_xyz-789", "sk-or-v1-0123456789abcdef0123", "AIzaSyA1234567890abcdefghijklmnopqrstuv",
          "AQ.Ab8RN6exemplo1234567", "gsk_AbCdEf1234567890", "Zx9Kq2Lm8Rt4Vb6Nc1Pw3Ys5Hd7Gf0Ja2"]


@pytest.fixture
def registo(tmp_path):
    """Função que lê o que está no ficheiro (registo.handler: quem escreve nele)."""
    raiz, art = logging.getLogger(), logging.getLogger("articlab")
    niveis = raiz.level, art.level
    h = logs.configurar(tmp_path / "logs")

    def ler() -> str:
        return (tmp_path / "logs" / "articlab.log").read_text(encoding="utf-8")
    ler.handler = h
    yield ler
    raiz.removeHandler(h)
    h.close()
    raiz.setLevel(niveis[0])
    art.setLevel(niveis[1])


def linhas(texto: str, tipo: str) -> list[dict]:
    """Os campos de cada linha "pesquisa ..." ou "motor ..."."""
    return [{k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|\S+)', l)}
            for l in texto.splitlines() if re.match(rf"\S+ \S+ \w+ {tipo} id=", l)]


def pesquisador_logs(store, project, nivel="medium"):
    cfg = replace(make_cfg(), nivel=nivel)
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))


# ---------------------------------------------------------------------- ficheiro
def test_logs__o_ficheiro_e_criado_e_roda(tmp_path, registo):
    h = registo.handler
    assert (h.maxBytes, h.backupCount) == (5 * 1024 * 1024, 4)  # 5 ficheiros com o atual
    h.maxBytes = 300
    for i in range(60):
        logs.log.info("linha %d", i)
    nomes = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert nomes == ["articlab.log"] + [f"articlab.log.{i}" for i in range(1, 5)]
    assert "linha 59" in registo()


def test_logs__ficheiro_preso_por_outro_programa_nao_perde_linhas(tmp_path, registo, monkeypatch):
    def preso(*a):
        raise PermissionError("em uso")
    monkeypatch.setattr(logs.os, "replace", preso)
    registo.handler.maxBytes = 100
    for i in range(10):
        logs.log.info("linha %d", i)
    assert registo().count("linha") == 10
    assert [p.name for p in (tmp_path / "logs").iterdir()] == ["articlab.log"]


def test_logs__sem_poder_escrever_o_programa_segue(tmp_path, registo, monkeypatch):
    (tmp_path / "ocupado").write_text("sou um ficheiro")
    assert logs.configurar(tmp_path / "ocupado") is None
    h = registo.handler

    def disco_cheio(*a):
        raise OSError("disco cheio")
    monkeypatch.setattr(h, "format", disco_cheio)
    logs.log.error("perde-se, mas não rebenta")


def test_logs__das_bibliotecas_so_passam_avisos(registo):
    logging.getLogger("httpx").info("HTTP Request: GET https://loja.pt/?q=tubo")
    logging.getLogger("httpx").warning("aviso")
    assert "loja.pt" not in registo() and "aviso" in registo()


# ---------------------------------------------------------------------- chaves
@pytest.mark.parametrize("chave", CHAVES)
def test_logs__chaves_mascaradas_em_todo_o_lado(registo, chave):
    logs.log.info("texto %s", chave)
    try:
        raise ValueError(f"falhou com {chave}")
    except ValueError:
        logs.log.error("erro", exc_info=True)
    # cortado a 80 caracteres a meio da chave: não pode sobrar o início
    logs.RegistoMetricas().pesquisa(MetricaPesquisa("i", "low", "x" * 60 + " " + chave))
    t = registo()
    assert chave not in t and chave[:12] not in t and t.count(logs.OCULTO) >= 3


@pytest.mark.parametrize("texto", ["Authorization: Bearer segredo123", "{'x-api-key': 'segredo123'}", "X-Sync-Sig=segredo123",
                                   "https://a.pt/?key=segredo123&q=1", 'token = "segredo123"', "bearer segredo123"])
def test_logs__campos_de_autorizacao_mascarados(texto):
    assert "segredo123" not in logs.mascarar(texto)


def test_logs__a_mascara_nao_estraga_materiais_nem_referencias():
    for t in ("disjuntor 1P 16A curva C 5SY4116-7", "H07V-K 3G2,5 mm2", "gemini-3.5-flash-lite", "PUN-12X2-BL",
              "motor id=3f9a1b2c modelo=claude-opus-5-5 tin=5120 tout=310"):
        assert logs.mascarar(t) == t


# ---------------------------------------------------------------------- exceções
@pytest.fixture
def ganchos(monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    monkeypatch.setattr(threading, "excepthook", lambda a: None)
    logs.apanhar_excecoes()


def test_logs__excecao_nao_tratada_registada(registo, ganchos):
    try:
        raise RuntimeError("rebentou " + "y" * 500)
    except RuntimeError:
        sys.excepthook(*sys.exc_info())
    t = registo()
    assert "CRITICAL exceção não tratada" in t and "RuntimeError: rebentou" in t and "test_articlab.py" in t
    assert "y" * 200 not in t  # mensagem cortada


def test_logs__excecao_numa_thread_registada(registo, ganchos):
    def mau():
        raise KeyError("na thread")
    t = threading.Thread(target=mau, name="leitura")
    t.start()
    t.join()
    assert "na thread leitura" in registo() and "KeyError" in registo()


def test_logs__excecoes_do_qt_registadas(tmp_path):
    """Numa QThread, num clique e no Worker. Em subprocesso: o Qt usa o excepthook verdadeiro."""
    codigo = """
import sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QThread, QTimer
from app.infra import logs
from app.ui.worker import Worker
logs.configurar(Path(sys.argv[1])); logs.apanhar_excecoes()
app = QCoreApplication([])
class T(QThread):
    def run(self): raise RuntimeError("numa QThread")
def clique(): raise RuntimeError("num clique")
def tarefa(w): raise RuntimeError("no Worker")
t, w = T(), Worker(tarefa)
QTimer.singleShot(0, clique); t.start(); w.start()
QTimer.singleShot(500, app.quit); app.exec(); t.wait(); w.wait()
"""
    r = subprocess.run([sys.executable, "-B", "-c", codigo, str(tmp_path)], cwd=RAIZ, capture_output=True, text=True,
                       timeout=60, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    t = (tmp_path / "articlab.log").read_text(encoding="utf-8")
    for onde in ("numa QThread", "num clique", "no Worker"):
        assert f"RuntimeError: {onde}" in t, r.stderr


def test_logs__mensagens_dos_motores_nao_se_registam(registo):
    mensagem = " ".join(["texto do pedido", "repetido"])  # montada: o rasto mostra as linhas do código
    try:
        try:
            raise ValueError("causa")
        except ValueError as e:
            raise LLMError(mensagem) from e
    except LLMError:
        logs.log.error("falhou", exc_info=True)
    assert mensagem not in registo() and "LLMError" in registo() and "ValueError: causa" in registo()


# ---------------------------------------------------------------------- linha resumo
def test_logs__resumo_da_pesquisa(registo, store, project):
    r = pesquisador_logs(store, project).search_item(Engine(FakeProvider(cost=0.01)), "tubo pneumático\n1/2 " + "z" * 100)
    (l,) = linhas(registo(), "pesquisa")
    assert list(l) == ["id", "nivel", "material", "total", "motor", "web", "modelo", "fallback", "falhou", "tin", "tout",
                       "custo", "fontes", "resultado"]
    assert re.fullmatch(r"[0-9a-f]{8}", l["id"]) and l["nivel"] == "medium"
    assert l["material"].startswith("tubo pneumático 1/2 zz") and len(l["material"]) == 80
    assert (l["tin"], l["tout"], l["custo"]) == ("200", "100", "0.020000")  # 2 pedidos ao motor
    assert l["modelo"] == r.modelo and l["fallback"] == "não" and int(l["fontes"]) > 0
    assert l["resultado"] == r.resultados[0]["confianca"].split()[0]
    total, motor, web = (float(l[k][:-1]) for k in ("total", "motor", "web"))
    assert abs(total - motor - web) <= 0.02
    assert "3,20" not in registo() and "Tubo PU" not in registo()  # nem respostas nem páginas


def test_logs__resumo_com_o_outro_motor_e_com_falha(registo, store, project):
    s = pesquisador_logs(store, project, "low")
    s.search_item(Engine(FakeProvider(fail=True), FakeProvider("openai", "B"), fallback=True), "tubo 12 mm")
    s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm")
    s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm", recuperar=False)
    a, b, c = linhas(registo(), "pesquisa")
    assert a["fallback"] == "sim" and a["falhou"] == "não" and a["resultado"] != "erro"
    assert b["falhou"] == "sim" and b["resultado"] != "erro" and b["tin"] == "-"  # lido das páginas, sem motor
    assert c["falhou"] == "sim" and c["resultado"] == "erro"
    assert len({a["id"], b["id"], c["id"]}) == 3


def test_logs__resumo_sem_motor_da_base_local_e_de_uma_excecao(registo, store, project, monkeypatch):
    s = pesquisador_logs(store, project)
    s.search_without_engine("tubo pneumático 12 mm")
    store.db(project.id).save_reference({"referencia": "ABC-123", "descricao": "tubo azul"})
    s.search_item(Engine(FakeProvider()), "ABC-123")
    monkeypatch.setattr(s, "local_candidates", lambda p: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        s.search_without_engine("tubo")
    sem, local, erro = linhas(registo(), "pesquisa")
    assert sem["modelo"] == "-" and sem["motor"] == "0.00s"
    assert local["modelo"] == "-" and local["resultado"] == IGUAL and local["fontes"] == "1"
    assert erro["resultado"] == "erro"


# ---------------------------------------------------------------------- pedidos aos motores
def compat(responder, **cfg):
    return OpenAICompatProvider(OpenAIConfig(nome="X", base_url="https://x.pt/v1", modelo="principal", **cfg), "segredo-1",
                                transport=httpx.MockTransport(responder), metricas=logs.RegistoMetricas())


def test_logs__uma_linha_por_tentativa_com_o_id_da_pesquisa(registo, monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "_CHEIO", {})

    def responder(req):
        if b"principal" in req.content:
            return httpx.Response(503, text="corpo do erro")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": "resposta secreta"}'}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    with logs.RegistoMetricas().em_pesquisa() as pid:
        compat(responder, modelo_reserva="reserva").complete_json("s", "pedido secreto", {})
    ls = linhas(registo(), "motor")
    assert [(l["modelo"], l["erro"], l["http"], l["tin"], l["tout"]) for l in ls] == [
        ("principal", "Sobrecarga", "503", "-", "-"), ("reserva", "-", "200", "7", "3")]
    assert {l["id"] for l in ls} == {pid}
    for x in ("secret", "corpo do erro", "segredo-1"):
        assert x not in registo()


def test_logs__falta_de_ligacao_e_resposta_ilegivel(registo):
    def sem_rede(req):
        raise httpx.ConnectError("sem rede")
    with pytest.raises(LLMError):
        compat(sem_rede).complete_json("s", "u", {})
    with pytest.raises(LLMError):
        compat(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "conversa"}}]})).complete_json(
            "s", "u", {})
    a, b = linhas(registo(), "motor")
    assert (a["erro"], a["http"]) == ("ConnectError", "-") and b["http"] == "200"
    assert "não traz o JSON pedido" in registo() and "conversa" not in registo()


def claude(criar):
    api = SimpleNamespace(messages=SimpleNamespace(create=criar))
    return ClaudeProvider(ClaudeConfig(modelo="claude-x"), None, client=api, metricas=logs.RegistoMetricas())


def test_logs__pedidos_ao_claude(registo):
    import anthropic

    def resposta(texto, paragem="end_turn"):
        return SimpleNamespace(stop_reason=paragem, model="claude-x", content=[SimpleNamespace(type="text", text=texto)],
                               usage=SimpleNamespace(input_tokens=11, output_tokens=4))

    def limite(**k):
        raise anthropic.RateLimitError("detalhe", body=None, response=httpx.Response(
            429, request=httpx.Request("POST", "https://x.pt")))
    claude(lambda **k: resposta('{"ok": 1}')).complete_json("s", "u", {})
    for criar in (limite, lambda **k: resposta("", "refusal"), lambda **k: resposta("conversa")):
        with pytest.raises(LLMError):
            claude(criar).complete_json("s", "u", {})
    assert [(l["erro"], l["http"], l["tin"]) for l in linhas(registo(), "motor")] == [
        ("-", "200", "11"), ("RateLimitError", "429", "-"), ("refusal", "200", "11"), ("RespostaIlegivel", "200", "11")]


def test_logs__sem_chave_nao_conta_como_pedido(registo):
    with pytest.raises(LLMError):
        ClaudeProvider(ClaudeConfig(), None, metricas=logs.RegistoMetricas()).complete_json("s", "u", {})
    assert linhas(registo(), "motor") == []


def test_logs__main_configura_o_registo_antes_da_janela_e_so_na_primeira():
    txt = (RAIZ / "main.py").read_text(encoding="utf-8")
    assert txt.index("instancia.arrancar()") < txt.index("logs.configurar(") < txt.index("from app.ui import theme")
    assert "logs.apanhar_excecoes()" in txt


# ====================================================================================================================
# MOTOR_FALHA
# O motor falha a meio da pesquisa: os resultados leem-se das páginas, sem ele.
# ====================================================================================================================
class FalhaAAnalisar(FakeProvider):
    """Propõe os termos, mas falha na análise (ex: acabou a quota entre os dois pedidos)."""

    def complete_json(self, system, user, schema, *a, **k):
        if "resultados" in schema["properties"]:
            raise LLMError("Falso: limite de pedidos atingido.")
        return super().complete_json(system, user, schema, *a, **k)


def pesquisador_falha(store, project, nivel="medium", log=None):
    cfg = replace(make_cfg(), nivel=nivel)
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport(log)))


@pytest.mark.parametrize("nivel", ["low", "medium", "high"])
@pytest.mark.parametrize("motor", [FakeProvider(fail=True), FalhaAAnalisar()])
def test_motor_falha__da_o_que_as_paginas_mostram(store, project, nivel, motor):
    log = []
    r = pesquisador_falha(store, project, nivel, log).search_item(Engine(motor), "tubo pneumático 12 mm", 3)
    top = r.resultados[0]
    assert (top["referencia"], top["marca"], top["quantidade"]) == ("PUN-12X2-BL", "Festo", 3)
    assert top["pedido"] == "tubo pneumático 12 mm" and top["link"] and not top["este"]
    assert top["motor"] is None and r.motor is None and r.erro is None
    assert [a for a in r.avisos if a.startswith("O motor falhou: Falso:") and "sem motor" in a and ".." not in a]
    assert len(log) == len(set(log))  # nenhuma página pedida duas vezes
    assert "PUN-12X2-BL" in ProjectView._summary(None, r)


def test_motor_falha__igual_ao_modo_sem_motor(store, project):
    a = pesquisador_falha(store, project).search_item(Engine(FakeProvider(fail=True)), "tubo pneumático 12 mm")
    b = pesquisador_falha(store, project).search_without_engine("tubo pneumático 12 mm")
    assert a.resultados == b.resultados


def test_motor_falha__o_custo_do_que_o_motor_chegou_a_fazer_conta(store, project):
    assert pesquisador_falha(store, project).search_item(Engine(FalhaAAnalisar(cost=0.02)), "tubo 12 mm").custo_usd == 0.02


def test_motor_falha__se_nada_se_encontra_mostra_o_erro_do_motor(store, project):
    s = pesquisador_falha(store, project)
    for x in s.search_without_engine("tubo 12 mm").resultados:  # há páginas, mas nenhuma referência que sirva
        store.db(project.id).reject(x)
    r = s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm")
    assert r.resultados[0]["referencia"] == NAO_ENCONTRADO and "Erro do motor" in r.resultados[0]["duvida"]
    assert r.erro and not [a for a in r.avisos if a.startswith("O motor falhou")]


def test_motor_falha__se_a_leitura_tambem_rebentar_mostra_o_erro_do_motor(store, project, monkeypatch):
    s = pesquisador_falha(store, project)
    monkeypatch.setattr(s, "_sem_motor", lambda *a, **k: 1 / 0)
    r = s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm")
    assert "falha simulada" in r.erro and not r.encontrado


def test_motor_falha__rejeitadas_nao_voltam(store, project):
    store.db(project.id).reject({"referencia": "PUN-12X2-BL"})
    r = pesquisador_falha(store, project).search_item(Engine(FakeProvider(fail=True)), "tubo pneumático 12 mm")
    assert "PUN-12X2-BL" not in [x["referencia"] for x in r.resultados]


def test_motor_falha__sem_os_termos_do_motor_usa_as_palavras_das_lojas(store, project):
    r = pesquisador_falha(store, project).search_item(Engine(FakeProvider(fail=True)), "tubo de 12 milímetros")
    assert r.consultas == ["tubo de 12 milímetros", "tubo 12mm"]


def test_motor_falha__na_comparacao_a_falha_conta_como_erro(store, project):
    a, b = pesquisador_falha(store, project).compare_item(
        [Engine(FakeProvider("claude")), Engine(FakeProvider("openai", fail=True))], "tubo pneumático 12 mm")
    assert a.encontrado and b.erro and not b.encontrado and b.motor == "openai"


@pytest.mark.parametrize("nivel, agora, depois", [("high", 1, 0), ("medium", 0, 1)])
def test_motor_falha__o_catalogo_so_se_completa_uma_vez(store, project, tmp_path, monkeypatch, nivel, agora, depois):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    cfg = replace(sonepar_cfg(), nivel=nivel)
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=sonepar_transport()))
    vezes, original = [], s.lig.catalogos.completar_agora
    monkeypatch.setattr(s.lig.catalogos, "completar_agora", lambda *a: (vezes.append(1), original(*a))[1])
    r = s.search_item(Engine(FakeProvider(fail=True)), "disjuntor 16A curva C")
    assert r.encontrado and r.motor is None
    assert (len(vezes), len(s._por_completar)) == (agora, depois)


# ====================================================================================================================
# NIVEIS
# Níveis de pesquisa LOW, MEDIUM e HIGH: o que mudam no motor, na pesquisa e na janela (sem rede, Qt offscreen).
# ====================================================================================================================
DIARIO = {"error": {"code": 429, "message": "You exceeded your current quota. * Quota exceeded for metric: "
                                            "generate_content_free_tier_requests, limit: 20, model: principal, "
                                            "description: Generate content requests per day limit exceeded."}}


# ---------------------------------------------------------------- configuração
def test_niveis__nivel_guardado_na_configuracao(tmp_path):
    f = tmp_path / "c.json"
    assert Config.load(f).nivel == "medium"
    cfg = Config(nivel="high")
    cfg.save(f)
    assert Config.load(f).nivel == "high"
    f.write_text(json.dumps({"nivel": "turbo", "claude": {"effort": "low"}}), encoding="utf-8")
    assert Config.load(f).nivel == "medium"  # valor desconhecido; e o "effort" das versões antigas não estorva


# ---------------------------------------------------------------- motores
@pytest.fixture
def gemini(monkeypatch):
    """Cria o motor de um nível com um serviço simulado: responde(modelo) devolve o estado ou a resposta. O 2.º valor
    é a lista dos pedidos recebidos."""
    monkeypatch.setattr(oc, "_CHEIO", {})
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0))

    def criar(nivel, responde=lambda m: 200, url=GEMINI, reserva="rapido"):
        pedidos = []

        def servidor(r):
            b = json.loads(r.content)
            pedidos.append(b)
            x = responde(b["model"])
            if isinstance(x, httpx.Response):
                return x
            return httpx.Response(x, json={"model": b["model"], "choices": [{"message": {"content": '{"ok": true}'}}]})
        cfg = Config(nivel=nivel, openai=OpenAIConfig("Google Gemini", url, "principal", visao=True,
                                                      modelo_reserva=reserva))
        p = make_provider(cfg, "openai", api_key="k")
        p._transport = httpx.MockTransport(servidor)
        return p, pedidos
    return criar


def resumo(pedidos):
    return [(b["model"], b.get("reasoning_effort")) for b in pedidos]


@pytest.mark.parametrize("nivel, analise", [("low", ("rapido", "low")), ("medium", ("principal", "medium")),
                                            ("high", ("principal", "high"))])
def test_niveis__modelo_e_raciocinio_de_cada_nivel(gemini, nivel, analise):
    p, pedidos = gemini(nivel)
    p.complete_json("s", "u", {}, simples=True)   # termos de pesquisa: sempre o modelo rápido
    p.complete_json("s", "u", {})                 # análise dos resultados
    assert resumo(pedidos) == [("rapido", "low"), analise]
    assert pedidos[1]["max_tokens"] == (16000 if nivel == "high" else 8000)  # o raciocínio também conta


def test_niveis__fotos_vao_ao_modelo_principal_em_todos_os_niveis(gemini):
    for nivel in NIVEIS:
        p, pedidos = gemini(nivel)
        p.complete_json("s", "u", {}, image=Image(b"x"))
        assert pedidos[0]["model"] == "principal"


def test_niveis__reserva_trabalha_sempre_com_o_raciocinio_minimo(gemini):
    p, pedidos = gemini("high", lambda m: 503 if m == "principal" else 200)
    assert p.complete_json("s", "u", {}).modelo == "rapido"
    assert resumo(pedidos) == [("principal", "high"), ("rapido", "low")]


def test_niveis__modelo_rapido_cheio_passa_para_o_principal(gemini):
    p, pedidos = gemini("low", lambda m: 503 if m == "rapido" else 200)
    assert p.complete_json("s", "u", {}).modelo == "principal"
    assert resumo(pedidos)[-1] == ("principal", "low")


def test_niveis__sem_reserva_usa_o_principal_em_todos_os_niveis(gemini):
    for nivel, n in NIVEIS.items():
        p, pedidos = gemini(nivel, reserva="")
        p.complete_json("s", "u", {}, simples=True)
        p.complete_json("s", "u", {})
        assert resumo(pedidos) == [("principal", "low"), ("principal", n.esforco)]


def test_niveis__raciocinio_so_se_pede_ao_gemini_e_so_se_o_modelo_aceitar(gemini):
    p, pedidos = gemini("high", url="https://api.groq.com/openai/v1")
    p.complete_json("s", "u", {})
    assert "reasoning_effort" not in pedidos[0]
    # modelo do Gemini sem níveis de raciocínio: repete igual, só sem o pedir (mantém o json_schema)
    respostas = [httpx.Response(400, json={"error": {"message": "reasoning_effort is not supported by this model"}}), 200]
    p, pedidos = gemini("high", lambda m: respostas.pop(0))
    assert p.complete_json("s", "u", {}).modelo == "principal"
    assert resumo(pedidos) == [("principal", "high"), ("principal", None)]
    assert pedidos[0]["response_format"] == pedidos[1]["response_format"]


def test_niveis__limite_diario_do_principal_passa_para_a_reserva(gemini, monkeypatch):
    """O plano gratuito do Gemini dá 20 pedidos por dia ao modelo principal; a reserva tem um limite à parte."""
    p, pedidos = gemini("medium", lambda m: httpx.Response(429, json=DIARIO) if m == "principal" else 200)
    assert p.complete_json("s", "u", {}).modelo == "rapido"
    agora = time.monotonic()
    monkeypatch.setattr(oc.time, "monotonic", lambda: agora + 30 * 60)  # meia hora depois ainda nem tenta o principal
    pedidos.clear()
    p.complete_json("s", "u", {})
    assert resumo(pedidos) == [("rapido", "low")]


def test_niveis__mensagens_de_limite_sem_alternativa(gemini):
    p, _ = gemini("medium", lambda m: httpx.Response(429, json=DIARIO), reserva="")
    with pytest.raises(LLMError, match="gastou os pedidos de hoje do modelo principal.*amanhã"):
        p.complete_json("s", "u", {})
    p, _ = gemini("medium", lambda m: httpx.Response(429), reserva="")
    with pytest.raises(LLMError, match="espere um minuto"):
        p.complete_json("s", "u", {})


def test_niveis__high_espera_mais_do_que_medium_pelo_mesmo_modelo(gemini):
    def lento(m):
        if m == "principal":
            raise httpx.ReadTimeout("sem resposta")
        return 200
    p, pedidos = gemini("medium", lento)
    assert p.limite_s == 30 and p.complete_json("s", "u", {}).modelo == "rapido"
    pedidos.clear()
    p.complete_json("s", "u", {})
    assert resumo(pedidos) == [("rapido", "low")]  # já se sabe que demora mais de 30 s
    p, pedidos = gemini("high")
    assert p.limite_s == 45 and p.complete_json("s", "u", {}).modelo == "principal"  # mas pode responder em 45 s


def test_niveis__nivel_escolhe_o_esforco_do_claude():
    vistos = []

    def servidor(req):
        b = json.loads(req.content)
        vistos.append((b["output_config"]["effort"], b["max_tokens"]))
        return httpx2.Response(200, json={
            "id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "stop_reason": "end_turn",
            "content": [{"type": "text", "text": '{"ok": true}'}], "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}})
    client = anthropic.Anthropic(api_key="k", http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(servidor)))
    for nivel, n in NIVEIS.items():
        assert make_provider(Config(nivel=nivel), "claude", api_key="k").esforco == n.esforco == nivel
        p = ClaudeProvider(ClaudeConfig(), "k", client=client, esforco=n.esforco)
        p.complete_json("s", "u", {"type": "object"}, simples=True)
        p.complete_json("s", "u", {"type": "object"})
    assert vistos == [("low", 8000), ("low", 8000), ("low", 8000), ("medium", 8000), ("low", 8000), ("high", 16000)]


# ---------------------------------------------------------------- pesquisa
def pesquisador_niveis(store, project, nivel, log=None, progress=None):
    cfg = make_cfg()
    cfg.nivel = nivel
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport(log)), progress=progress)


def test_niveis__low_faz_um_so_pedido_ao_motor(store, project):
    prov = FakeProvider()
    r = pesquisador_niveis(store, project, "low").search_item(Engine(prov), "tubo de 12 milímetros")
    assert prov.calls == ["extracao"]
    assert r.consultas == ["tubo de 12 milímetros", "tubo 12mm"]  # as palavras do pedido, como as lojas escrevem
    for nivel in ("medium", "high"):
        prov = FakeProvider()
        r = pesquisador_niveis(store, project, nivel).search_item(Engine(prov), "tubo 12 mm")
        assert prov.calls == ["consultas", "extracao"] and "tubo PU 1/2" in r.consultas


def test_niveis__high_le_o_dobro_das_paginas(store, project, monkeypatch):
    pedidas = []
    original = WebSearcher.search
    monkeypatch.setattr(WebSearcher, "search", lambda self, *a, paginas=None, **k: (
        pedidas.append(paginas), original(self, *a, paginas=paginas, **k))[1])
    for nivel in NIVEIS:
        pesquisador_niveis(store, project, nivel).search_item(Engine(FakeProvider()), "tubo 12 mm")
    # web.paginas_por_site = 2 nestes testes. O LOW pesquisa duas vezes: a primeira para os resultados sem motor, que
    # aparecem logo; a segunda, para o motor, já vem das páginas guardadas em memória
    assert pedidas == [2, 2, 2, 4]


def test_niveis__site_e_motor_trabalham_ao_mesmo_tempo(store, project):
    """Enquanto o motor prepara os termos, o pedido já está a ser pesquisado no site, e só uma vez."""
    log, visto = [], threading.Event()

    class Motor(FakeProvider):
        def complete_json(self, system, user, schema, *a, **k):
            if "consultas" in schema["properties"]:
                fim = time.monotonic() + 5
                while not any("/pesquisa" in u for u in log) and time.monotonic() < fim:
                    time.sleep(0.005)
                if any("/pesquisa" in u for u in log):
                    visto.set()
            return super().complete_json(system, user, schema, *a, **k)
    r = pesquisador_niveis(store, project, "medium", log).search_item(Engine(Motor()), "tubo 12 mm")
    assert visto.is_set() and r.encontrado
    assert len(log) == len(set(log))  # nenhuma página pedida duas vezes


def test_niveis__paginas_lidas_tres_de_cada_vez_e_pela_ordem(monkeypatch):
    juntas = threading.Barrier(3, timeout=5)

    def ler(self, url, *a, **k):
        juntas.wait()  # só passa quando houver 3 a ser lidas ao mesmo tempo
        return Page(url, "a.pt")
    monkeypatch.setattr(WebSearcher, "fetch_page", ler)
    w = WebSearcher(make_cfg(), transport=fake_site_transport())
    urls = [f"https://a.pt/{i}" for i in range(6)]
    assert [p.url for p in w.ler_paginas(urls)] == urls


@pytest.fixture
def sonepar(store, project, tmp_path, monkeypatch):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    log = []

    def criar(nivel):
        cfg = sonepar_cfg()
        cfg.nivel = nivel
        return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=sonepar_transport(log)))
    return criar, lambda: any(p.startswith("/produtos/w02/01/01") and "_" not in p for p in log)


def test_niveis__catalogo_completa_se_depois_de_responder_exceto_em_high(sonepar):
    criar, leu_listagem = sonepar
    nada = Engine(FakeProvider(extraction={"resultados": []}))
    s = criar("medium")
    s.search_item(nada, "disjuntor 16A curva C")
    assert not leu_listagem()
    parar = threading.Event()
    parar.set()
    s.completar_catalogo(parar)  # começou outra pesquisa: não lê nada
    assert not leu_listagem()
    s.completar_catalogo(threading.Event())
    assert leu_listagem()


def test_niveis__high_completa_o_catalogo_antes_de_responder(sonepar):
    criar, leu_listagem = sonepar
    criar("high").search_item(Engine(FakeProvider(extraction={"resultados": []})), "disjuntor 16A curva C")
    assert leu_listagem()


# ---------------------------------------------------------------- todas as opções
def test_opcoes__catalogo_da_todos_os_produtos_que_correspondem(tmp_path):
    from app.dados.catalogo_db import Catalogo
    from app.dominio.modelos import EntradaCatalogo
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([
        EntradaCatalogo("https://x/3", "Bucin para cabo M20", "3", marca="Hager", referencia="BUC20", estado=1),
        EntradaCatalogo("https://x/1", "Cabo H07V-K 1x2,5 Azul", "1", marca="Nexans", referencia="H07VK25AZ", estado=1),
        EntradaCatalogo("https://x/2", "Cabo H05VV-F 3G1,5 Preto", "2", marca="Top Cable", referencia="H05VVF3G15",
                        estado=1),
        EntradaCatalogo("https://x/4", "cabo h07v k 1x4 preto", "4"),  # só do mapa do site: referência por saber
        EntradaCatalogo("https://x/5", "Disjuntor 16 A curva C 1p", "5", marca="ABB", referencia="D16", estado=1)])
    ops, n = cat.opcoes("cabo")
    codigos = [o["codigo_loja"] for o in ops]
    assert n == len(ops) and set(codigos) <= {"1", "2", "3", "4"} and {"1", "2", "4"} <= set(codigos)
    assert set(codigos[:2]) == {"1", "2"}  # primeiro os que dizem ser cabo, já com a referência da loja
    assert "3" not in codigos[:3]  # um bucin "para cabo" não passa à frente dos cabos
    assert [o["codigo_loja"] for o in cat.opcoes("cabo 3G1,5")[0]] == ["2"]  # nada de outra secção ou sem ela
    assert "1" in [o["codigo_loja"] for o in cat.opcoes("fio")[0]]  # fio também é cabo
    assert cat.opcoes("16A") == ([], 0) and cat.opcoes("Hager") == ([], 0)  # não dizem o que é
    ops, n = cat.opcoes("cabo", limite=1)
    assert len(ops) == 1 and n >= 3  # quantas há ao todo, mesmo mostrando menos
    cat.close()


def _hager_na_listagem(s, amperes):
    fonte = s.lig.fonte_para(s.cfg.sites[0], s.web)
    cat = s.lig.catalogos.abrir(fonte, lambda m: None, [])
    cat.guardar_listagem("w02/01/02", 1, [EntradaCatalogo(
        f"{S}/produtos/w02/01/02/disjuntor-{a}-a_{900 + a}", f"Disjuntor {a} A, curva C, 1p", str(900 + a), marca="Hager",
        referencia=f"MCN1{a:02d}", cat="w02/01/02") for a in amperes], False)
    return cat


def test_opcoes__pedido_largo_mostra_todas_as_opcoes_dos_sites(sonepar, monkeypatch):
    criar, _ = sonepar
    s = criar("low")
    amperes = (2, 3, 6, 10, 13, 20, 32, 40, 50, 63)
    for a in amperes:  # as páginas dos produtos existem na loja
        monkeypatch.setitem(PRODUTOS, f"/produtos/w02/01/02/disjuntor-{a}-a_{900 + a}",
                            (f"Hager - Disjuntor {a} A, curva C, 1p", f"MCN1{a:02d}", str(900 + a)))
    _hager_na_listagem(s, amperes)
    res = s.search_without_engine("disjuntor")
    opcoes = [r for r in res.resultados if r.get("opcao")]  # Falta confirmar, não comparadas (regras 4.5, 4.12)
    assert all(r["confianca"] == FALTA_CONFIRMAR for r in opcoes)
    assert not res.resultados[0].get("opcao") and len(opcoes) >= 5 and res.n_opcoes >= len(opcoes)
    assert res.resultados[0]["referencia"].startswith("MCN1") and res.resultados[0]["preco"] is None
    lidos = [r for r in res.resultados if not r.get("opcao")]
    assert all(res.resultados.index(opcoes[0]) > res.resultados.index(r) for r in lidos)  # os lidos vêm primeiro (5.3)
    assert res.n_opcoes == len(opcoes) and not any("mostram-se" in a for a in res.avisos)  # mostram-se todas
    refs = [r["referencia"] for r in res.resultados if r["referencia"]]
    assert len(refs) == len(set(refs))  # nenhuma repetida
    assert all(r["fornecedor"] == "loja.sonepar.pt" and r["link"] for r in opcoes)
    por_ler = [r for r in opcoes if not r["referencia"]]  # os ABB que só o mapa do site conhece: lê-se a pedido
    assert por_ler and all("clique duas vezes" in r["duvida"] and not can_validate(r) for r in por_ler)
    assert len(res.resultados) >= len(amperes)  # nenhum disjuntor ficou de fora
    codigo = s.search_without_engine("2CDS211001R0164")  # com código, a resposta é essa: sem opções
    assert not any(r.get("opcao") for r in codigo.resultados)


def test_opcoes__referencia_que_falta_le_se_na_pagina(sonepar):
    criar, _ = sonepar
    s = criar("low")
    cat = _hager_na_listagem(s, (6,))
    boa = {"referencia": "", "link": S + "/produtos/w02/01/01/disjuntor-25-a-curva-c-6-ka-1p_103530",
           "descricao": "disjuntor 25 a curva c", "confianca": "opção"}
    morta = {"referencia": "", "link": S + "/produtos/w02/01/02/disjuntor-6-a_906", "descricao": "x", "confianca": "opção"}
    assert not can_validate(boa)  # sem referência não se guarda nem se rejeita
    assert s.ler_opcoes([boa, morta]) == [boa, morta]
    assert boa["referencia"] == "2CDS211001R0254" and boa["marca"] == "ABB" and can_validate(boa)
    assert "já não existe" in morta["duvida"] and not morta["referencia"]
    assert "MCN106" not in [o["referencia"] for o in cat.opcoes("disjuntor")[0]]  # saiu do catálogo


def test_opcoes__tabela_mostra_opcoes_e_le_as_referencias(qapp):
    t = ResultsTable("Resultados")
    lidas = []
    t.on_ler = lidas.extend
    r = {"pedido": "cabo", "quantidade": None, "referencia": "", "marca": None, "fornecedor": "loja.sonepar.pt",
         "descricao": "cabo h07v k 1x4 preto", "link": "https://loja.sonepar.pt/p/1", "confianca": "opção"}
    t.add_results([r])
    col = [k for _, k in COLS].index("referencia")
    assert t.table.item(0, col).text() == "n/d" and t.table.item(0, 0).toolTip() == SO_REJEITAR  # só para Rejeitar
    t._open_cell(0, col)  # duas vezes na linha: lê a referência na loja
    assert lidas == [r]
    r["referencia"] = "H07VK4PT"
    t.atualizar([r])
    assert t.table.item(0, col).text() == "H07VK4PT" and t.table.item(0, 0).flags() & Qt.ItemIsUserCheckable
    t.f_conf.setCurrentText(FALTA_CONFIRMAR)  # "opção" é hoje Falta confirmar (regra 4.12)
    assert t.f_conf.currentText() == FALTA_CONFIRMAR and t.visible_rows() == [r]
    t.deleteLater()


# ---------------------------------------------------------------- janela
@pytest.fixture
def janela_niveis(store, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(MainWindow, "current_engine", lambda self: Engine(FakeProvider("openai", "Gemini")))
    monkeypatch.setattr(ProjectView, "_shared_web", lambda self: WebSearcher(self.cfg, transport=fake_site_transport()))
    monkeypatch.setattr(ProjectView, "_motor_das_perguntas", lambda self: None)  # o que se escreve vai aos sites
    w = nova_janela(make_cfg(), store)
    a, b = store.create("Obra A"), store.create("Obra B")
    w.reload_projects(a.id)
    w.reload_projects(b.id)
    yield w
    w.close()
    w.deleteLater()
    QApplication.processEvents()


def test_opcoes__resumo_conta_as_opcoes(janela_niveis):
    v = janela_niveis.vista()
    res = ItemResult(pedido="cabo", quantidade=None, n_opcoes=812, resultados=[
        {"referencia": "R1", "marca": "Nexans", "confianca": IGUAL, "duvida": None},
        {"referencia": "R2", "marca": None, "confianca": FALTA_CONFIRMAR, "opcao": True, "duvida": None},
        {"referencia": "R3", "marca": None, "confianca": MUITO_PARECIDO, "duvida": None}])
    texto = v._summary(res)
    assert "Muito parecidos: R3" in texto and "R2" not in texto and "Mais 812 opções" in texto
    res.resultados = res.resultados[1:2]
    assert v._summary(res) == "cabo: 812 opções nos sites. Escolha na tabela (Filtrar ajuda a encontrar)."

def marcado(v) -> list[str]:
    return [n for n, b in v.nivel.botoes.items() if b.isChecked()]


def test_niveis__botao_muda_o_nivel_em_todo_o_programa(janela_niveis, tmp_path):
    vistas = list(janela_niveis.views.values())
    assert len(vistas) == 2 and [marcado(v) for v in vistas] == [["medium"], ["medium"]]
    vistas[0].nivel.botoes["low"].click()
    assert janela_niveis.cfg.nivel == "low" and [marcado(v) for v in vistas] == [["low"], ["low"]]
    assert json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))["nivel"] == "low"  # fica guardado
    assert janela_niveis.statusBar().currentMessage().startswith("LOW: a mais rápida")  # diz o que muda
    janela_niveis.a_niveis["high"].trigger()  # também pelo menu Pesquisa > Nível de pesquisa
    assert janela_niveis.cfg.nivel == "high" and [marcado(v) for v in vistas] == [["high"], ["high"]]
    assert janela_niveis.a_niveis["high"].isChecked() and not janela_niveis.a_niveis["low"].isChecked()


def test_niveis__nivel_nao_muda_a_meio_de_uma_pesquisa(janela_niveis):
    v = janela_niveis.vista()
    v.busy(True)
    assert not v.nivel.isEnabled() and not any(a.isEnabled() for a in janela_niveis.a_niveis.values())
    v.busy(False)
    assert v.nivel.isEnabled() and all(a.isEnabled() for a in janela_niveis.a_niveis.values())


def test_niveis__resultados_mostram_nivel_tempo_e_modelo(janela_niveis, monkeypatch):
    completou = threading.Event()
    monkeypatch.setattr(Searcher, "completar_catalogo", lambda self, parar: completou.set())
    v = janela_niveis.vista()
    v.nivel.botoes["low"].click()
    v.input.setText("tubo 12 mm")
    v.send()
    fim = time.monotonic() + 15
    while v.worker.isRunning() and time.monotonic() < fim:
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()
    assert re.fullmatch(r"Resultados  ·  LOW  ·  \d+\.\d s", v.t_main.header.text())
    assert "Modelo: openai-teste" in v.t_main.header.toolTip()
    assert completou.wait(5)  # com os resultados à vista, completa o catálogo em segundo plano
    v._run(lambda wk: None, lambda r: None)
    assert v._parar_catalogo is not None
    while v.worker.isRunning():
        QApplication.processEvents()


def test_niveis__textos_dos_niveis_seguem_as_regras():
    for n in NIVEIS.values():
        for t in (n.nome, n.resumo, n.descricao):
            assert "—" not in t and not re.search(r"\b(IA|Agente)\b", t), t


# ====================================================================================================================
# PESQUISA_GUIADA
# Pesquisa guiada: tipos, materiais, medidas/requisitos/marca em caixas de seleção.
# ====================================================================================================================
# ---------------------------------------------------------------- dados
def test_pesquisa_guiada__every_material_has_type_sections_and_unique_options():
    assert {f.tipo for f in FAMILIAS} == {ELETRICO, AUTOMACAO, PNEUMATICO}
    for f in FAMILIAS:
        assert f.grupos and all(g.secao in (MEDIDAS, REQUISITOS, MARCA) and g.opcoes for g in f.grupos)
        assert len({g.nome for g in f.grupos}) == len(f.grupos)
        for g in f.grupos:
            assert len(set(g.opcoes)) == len(g.opcoes)
            assert not any("—" in o for o in g.opcoes)  # estilo dos textos


def test_pesquisa_guiada__compose_one_search_per_combination_in_shop_order():
    d = familia("Disjuntor")
    esc = {"Polos": ["1P"], "Corrente": ["16A", "20A"], "Curva": ["curva C"], "Marca": ["ABB"]}
    assert compor(d, esc) == ["disjuntor 1P 16A curva C ABB", "disjuntor 1P 20A curva C ABB"]
    assert compor(d, {}, "Hager") == ["disjuntor Hager"]
    assert total(d, esc) == 2
    assert compor_livre("tomada schuko", ["Efapel", "Legrand"]) == ["tomada schuko Efapel", "tomada schuko Legrand"]
    assert compor_livre("", ["Efapel"]) == []
    assert [f.nome for f in familias_dos_tipos([PNEUMATICO])][:2] == ["Tubo pneumático", "Racor pneumático"]


def test_pesquisa_guiada__composed_text_is_understood_by_the_index():
    q = compor(familia("Diferencial"), {"Polos": ["2P"], "Corrente": ["40A"], "Sensibilidade": ["30mA"],
                                        "Tipo": ["tipo A"]})[0]
    assert simplify_query(q) == q  # nada se perde na simplificação ("tipo A" incluído)
    certo = set(tokens("Interruptor diferencial 2p, tipo A, 40 A 30 mA"))
    errado = set(tokens("Interruptor diferencial 2p, tipo AC, 40 A 30 mA"))
    assert pontuar(tokens(q), certo, False) == 1.0 > pontuar(tokens(q), errado, False)


# ---------------------------------------------------------------- conversa
def responder(g: Guiao, *valores: str, outro: str = "") -> Pergunta | Resumo:
    g.responder(list(valores), outro)
    return g.atual()


def test_conversa__um_passo_de_cada_vez_ate_ao_resumo():
    g = Guiao()
    p = g.atual()
    assert p.chave == "tipo" and p.opcoes == ["Automação", "Elétrico", "Mecânico", "Pneumático"]
    assert p.nao_sei and p.outro and g.no_inicio()
    p = responder(g, "Elétrico")
    assert p.chave == "familia" and p.opcoes == ["Contactor", "Diferencial", "Disjuntor", "Fio / cabo", "Interruptor",
                                                 "Tomada"]
    p = responder(g, "Disjuntor")
    vistas = []
    while isinstance(p, Pergunta) and p.chave != "quantidade":
        vistas.append(p.chave)
        p = responder(g, *{"Polos": ["1P"], "Corrente": ["16A", "20A"], "Curva": ["curva C"]}.get(p.chave, []))
    assert vistas == ["Polos", "Corrente", "Curva", "Poder de corte", "Marca"]  # a marca no fim
    r = responder(g, outro="10 un")
    assert isinstance(r, Resumo) and r.quantidade == 10
    assert r.pesquisas == ["disjuntor 1P 16A curva C", "disjuntor 1P 20A curva C"]  # como as lojas escrevem
    assert r.itens()[0] == {"descricao": "disjuntor 1P 16A curva C", "quantidade": 10}


def test_conversa__nao_sei_e_outro():
    g = Guiao()
    p = responder(g)  # não sei o tipo: os materiais de todos os tipos
    assert p.chave == "familia" and {"Disjuntor", "Relé", "Cilindro pneumático"} <= set(p.opcoes)
    p = responder(g)  # não sei o material: pergunta o que é
    assert p.chave == "descricao" and p.aberta and not p.nao_sei
    p = responder(g)  # sem resposta pergunta outra vez
    assert p.chave == "descricao"
    p = responder(g, outro="mola de gás 200N")
    assert p.chave == "marca"
    responder(g, "Festo")
    r = responder(g)  # quantidade: não sei
    assert r.pesquisas == ["mola de gás 200N Festo"] and r.quantidade is None
    g = Guiao()
    p = responder(g, outro="ventilador de armário")  # "Outro" no tipo: é já o que se procura
    assert p.chave == "marca"
    p = responder(Guiao(), "Mecânico")  # ainda sem materiais fixos: pergunta o que é
    assert p.chave == "descricao"
    g = Guiao()
    responder(g, "Elétrico")
    p = responder(g, "Disjuntor")
    assert p.chave == "Polos"
    responder(g, outro="3P+N")  # "Outro" numa característica: entra o texto escrito
    assert g.escolhas["Polos"] == ["3P+N"]


def test_conversa__voltar_e_demasiadas_pesquisas():
    g = Guiao()
    assert not g.pode_voltar()
    responder(g, "Elétrico")
    responder(g, "Disjuntor")
    responder(g, "1P", "2P")
    g.voltar()
    assert g.atual().chave == "Polos" and "Polos" not in g.escolhas
    responder(g, "1P", "2P")
    p = responder(g, "6A", "10A", "16A", "20A", "25A", "32A", "40A")
    while isinstance(p, Pergunta):
        p = responder(g)
    assert len(p.pesquisas) == 14 > parametros.v().pesquisas_max and p.demais
    g.voltar()
    assert g.atual().chave == "quantidade"


def test_conversa__vazia_fica_so_a_pergunta_ao_centro(qapp):
    """Sem conversa, só a 1.ª pergunta: um título ao centro, sem a caixa à volta (parecia um campo para escrever), com as
    opções centradas, e sem saudação nem o exemplo repetido (o exemplo está na caixa de texto). À 1.ª resposta passa a
    mensagem normal, e as mensagens descem como num chat."""
    c = PainelConversa()
    pergunta = c.destaque.rotulo
    assert [x.text() for x in c.findChildren(QLabel)] == ["Que tipo de material procura?"]
    assert pergunta.alignment() & Qt.AlignHCenter and "border" not in pergunta.styleSheet()
    assert all(x.layout().centrado for x in c.ativo.findChildren(QWidget, "Opcoes"))
    assert c.coluna.stretch(c.coluna.count() - 1) == 1  # um espaço em baixo igual ao de cima: ao centro
    c.chips["Pneumático"].click()
    assert c.destaque is None and c.coluna.stretch(c.coluna.count() - 1) == 0
    assert not pergunta.alignment() & Qt.AlignHCenter and "border" in pergunta.styleSheet()
    assert not any(x.layout().centrado for x in c.ativo.findChildren(QWidget, "Opcoes"))
    assert c.bolhas()[:2] == ["Que tipo de material procura?", "Pneumático"]


def test_conversa__opcoes_centradas_ficam_ao_meio_de_cada_linha(qapp):
    from PySide6.QtCore import QRect
    from app.ui.conversa import Fluxo
    w = QWidget()
    f = Fluxo(w, 10, 6)
    botoes = []
    for _ in range(3):
        b = QPushButton()
        b.setFixedSize(100, 30)
        f.addWidget(b)
        botoes.append(b)
    f.centrado = True
    f.setGeometry(QRect(0, 0, 250, 100))  # cabem 2 por linha (100 + 10 + 100)
    assert [(b.x(), b.y()) for b in botoes] == [(20, 0), (130, 0), (75, 36)]
    f.centrado = False
    f.setGeometry(QRect(0, 0, 250, 100))
    assert [(b.x(), b.y()) for b in botoes] == [(0, 0), (110, 0), (0, 36)]
    assert f.heightForWidth(250) == 66 and f.heightForWidth(400) == 30


def test_conversa__painel_responde_com_cliques_e_texto(qapp):
    c = PainelConversa()
    dicas, enviados = [], []
    c.pede_texto.connect(dicas.append)
    c.pesquisar.connect(enviados.append)
    assert c.bolhas() == ["Que tipo de material procura?"] and set(c.chips) >= {NAO_SEI, OUTRO}
    c.chips["Pneumático"].click()
    c.chips["Cilindro pneumático"].click()
    c.chips["duplo efeito"].click()
    c.b_continuar.click()
    c.chips[OUTRO].click()  # "Outro": a caixa de texto diz o que escrever
    assert c.espera_texto and dicas[-1] == "Escreva diâmetro"
    c.escrever("32mm")
    assert not c.espera_texto and dicas[-1] == ""
    while "Festo" not in c.chips:
        c.chips[NAO_SEI].click()
    c.chips["Festo"].click()
    c.b_continuar.click()
    c.chips["10"].click()
    assert c.bolhas()[-1] == "Vou pesquisar:\ncilindro duplo efeito 32mm Festo\nQuantidade: 10"
    assert c.bolhas()[:3] == ["Que tipo de material procura?", "Pneumático", "Qual destes?"]
    c.b_pesquisar.click()
    assert enviados == [[{"descricao": "cilindro duplo efeito 32mm Festo", "quantidade": 10.0}]]
    assert c.guiao.no_inicio() and c.bolhas()[-1] == "Que tipo de material procura?"  # pronta para o seguinte
    c.nota("Encontrado: DSNU-32-100.")  # as mensagens do programa entram antes da pergunta à espera
    assert c.bolhas()[-2:] == ["Encontrado: DSNU-32-100.", "Que tipo de material procura?"]
    c.deleteLater()


def test_questionario__le_e_limpa_a_resposta_do_motor():
    q = ler_questionario({"material": "  cilindro   pneumático ", "sabido": [{"nome": "Marca", "valor": "Festo"}],
                          "perguntas": [
                              {"nome": "Diâmetro", "pergunta": "Que diâmetro — em mm?", "prefixo": "diâmetro",
                               "opcoes": ["32 mm", "32 MM", "", "Não sei", "Outro", "Qualquer"] + [f"{i} mm" for i in
                                                                                                 range(40, 200, 10)]},
                              {"nome": "Quantidade", "pergunta": "Quantas?", "opcoes": ["1", "2"]},  # é do programa
                              {"nome": "Marca", "pergunta": "Marca?", "opcoes": ["SMC"]},  # já se sabe
                              {"nome": "Vazia", "pergunta": "Nada?", "opcoes": []},
                              "isto não é uma pergunta"]})
    assert q.material == "cilindro pneumático" and q.sabido == [("Marca", "", "Festo")]
    (p,) = q.perguntas
    assert p.texto == "Que diâmetro - em mm?" and p.prefixo == "diâmetro" and p.nao_sei and p.outro
    assert p.opcoes[0] == "32 mm" and len(p.opcoes) == 12 and "Não sei" not in p.opcoes
    with pytest.raises(ValueError):
        ler_questionario({"material": "", "perguntas": []})
    with pytest.raises(ValueError):
        ler_questionario(["não é um objeto"])


def test_questionario__pesquisa_unica_junta_as_diferencas_com_or():
    assert pesquisa_unica(["disjuntor 1P 16A curva C", "disjuntor 1P 20A curva C"]) == "disjuntor 1P curva C (16A OR 20A)"
    assert pesquisa_unica(["cilindro diâmetro 32 mm Festo", "cilindro diâmetro 32 mm SMC"]) == \
        "cilindro diâmetro 32 mm (Festo OR SMC)"
    # diferenças de mais de uma palavra ficam entre aspas; repetidas contam uma vez
    assert pesquisa_unica(["relé 24V Finder", "relé 24V Phoenix Contact", "relé 24V  Finder"]) == \
        'relé 24V (Finder OR "Phoenix Contact")'
    # uma pesquisa sem nada a mais (ex: sem marca): qualquer uma serve, as diferenças saem
    assert pesquisa_unica(["tomada schuko", "tomada schuko Legrand"]) == "tomada schuko"
    assert pesquisa_unica(["  tubo   pneumático 8 mm "]) == "tubo pneumático 8 mm"
    assert pesquisa_unica([]) == pesquisa_unica(["", "  "]) == ""


def test_questionario__do_tipo_ao_resumo_com_o_nome_de_cada_medida():
    g = GuiaoMotor()
    assert g.no_inicio() and g.atual().chave == "tipo"
    g.responder(["Pneumático"])
    espera = g.atual()
    assert isinstance(espera, AEspera) and espera.contexto["tipo"] == "Pneumático" and espera.contexto["ronda"] == 1
    g.receber(ler_questionario(PERGUNTAS_DO_MOTOR))
    # o motor deu a marca como sabida, mas só se escolheu o tipo: pergunta-se, no fim, com o valor dele (regra 9.9)
    assert [p.chave for p in g.perguntas] == ["Diâmetro", "Curso", "Marca"]
    assert g.perguntas[-1].texto == "Marca: Festo? O pedido não o diz." and g.perguntas[-1].opcoes == ["Festo"]
    g.responder(["32 mm", "40 mm"])
    g.responder([])  # curso: não sei
    g.responder(["Festo"])
    g.responder([], "3")
    r = g.atual()
    assert r.pesquisas == ["cilindro pneumático diâmetro 32 mm Festo", "cilindro pneumático diâmetro 40 mm Festo"]
    assert r.quantidade == 3
    assert caracteristicas(r.pesquisas[0]) == {"diâmetro": {(32.0, 32.0)}}  # a verificação sabe o que é o 32
    g.voltar()
    assert g.atual().chave == "quantidade"


def test_questionario__nao_sei_decisivo_pede_outra_ronda_no_maximo_duas():
    decisiva = {"material": "", "perguntas": [{"nome": "Material", "pergunta": "Qual destes?", "decisiva": True,
                                                "opcoes": ["cilindro", "válvula"]}]}
    g = GuiaoMotor("peça para abrir uma porta")
    assert isinstance(g.atual(), AEspera)  # com texto, o motor pergunta logo
    g.receber(ler_questionario(decisiva))
    g.responder([])  # não sei: o motor tenta de outra maneira
    espera = g.atual()
    assert isinstance(espera, AEspera) and espera.contexto["ronda"] == 2
    assert espera.contexto["respostas"] == [{"pergunta": "Qual destes?", "resposta": "Não sei"}]
    g.receber(ler_questionario({"material": "mola de gás", "perguntas": [
        {"nome": "Força", "pergunta": "Que força?", "decisiva": True, "opcoes": ["100N", "200N"]}]}))
    g.responder([])
    assert g.rondas == parametros.v().rondas_max and g.atual().chave == "quantidade"  # não pede uma terceira
    g.responder([])
    assert g.atual().pesquisas == ["mola de gás"]



def test_questionario__sim_e_com_x_e_nao_nao_entra():
    """Sim a uma característica é "com X"; Não não entra na pesquisa; os dois dão uma pesquisa com e outra sem
    (regra 9.6)."""
    from app.dominio.questionario import compor as compor_q
    assert compor_q("projetor led", [("", ["30W"]), ("Tripé", ["Não"])]) == ["projetor led 30W"]
    assert compor_q("projetor led", [("", ["30W"]), ("Tripé", ["Sim"])]) == ["projetor led 30W com tripé"]
    assert compor_q("projetor led", [("Tripé", ["Sim", "Não"])]) == ["projetor led com tripé", "projetor led"]
    assert compor_q("projetor led", [("", ["30W"])], [("tripé", ["nao"])]) == ["projetor led 30W"]
    assert compor_q("disjuntor", [("curva", ["C"])]) == ["disjuntor curva C"]  # outras respostas ficam como estão
    # no guião, sem prefixo, vale o nome da pergunta
    g = GuiaoMotor()
    g.responder(["Elétrico"])
    g.receber(ler_questionario({"material": "projetor led", "perguntas": [
        {"nome": "Tripé", "pergunta": "Precisa de tripé?", "opcoes": ["Sim", "Não"]}]}))
    g.responder(["Não"])
    g.responder([], "1")
    assert g.atual().pesquisas == ["projetor led"]
    g.voltar()
    g.voltar()
    g.responder(["Sim"])
    g.responder([], "1")
    assert g.atual().pesquisas == ["projetor led com tripé"]

def test_questionario__o_servico_pede_ao_motor_e_falha_com_llmerror():
    prov = FakeProvider()
    q = perguntar(Engine(prov), prompts, GuiaoMotor("cilindro").contexto())
    assert prov.calls == ["perguntas"] and q.material == "cilindro pneumático"
    with pytest.raises(LLMError):
        perguntar(Engine(FakeProvider(fail=True)), prompts, {})

    class SemPerguntas(FakeProvider):
        def complete_json(self, *a, **kw):
            return LLMResult(data={"material": "", "perguntas": []}, motor="claude", modelo="x", tempo_s=0.1)
    with pytest.raises(LLMError):  # uma resposta que não serve também conta como falha
        perguntar(Engine(SemPerguntas()), prompts, {})


def test_conversa__com_motor_pergunta_e_se_falhar_segue_com_as_fixas(qapp):
    pedidos = []

    def motor(contexto):
        pedidos.append(contexto)
        return ler_questionario(PERGUNTAS_DO_MOTOR)
    c = PainelConversa(motor=lambda: motor)
    c.chips["Pneumático"].click()
    esperar_o_motor(c)
    assert pedidos[0]["tipo"] == "Pneumático" and c.bolhas()[-1] == "Que diâmetro?"

    def avariado(contexto):
        raise LLMError("Gemini: quota esgotada")
    c = PainelConversa(motor=lambda: avariado)
    c.chips["Elétrico"].click()
    esperar_o_motor(c)
    assert any("Não consegui preparar as perguntas (Gemini: quota esgotada)" in b for b in c.bolhas())
    assert c.bolhas()[-1] == "Qual destes?" and "Disjuntor" in c.chips  # as fixas, já com o tipo escolhido
    c = PainelConversa(motor=lambda: None)  # sem motor pronto: as fixas desde o início
    assert isinstance(c.guiao, Guiao)


def test_conversa__motor_demorado_segue_com_as_fixas_e_ignora_a_resposta_tardia(qapp, monkeypatch):
    import app.ui.conversa as conversa
    monkeypatch.setattr(conversa, "PRAZO_MOTOR_S", 0.05)
    solta = threading.Event()

    def lento(contexto):  # ex: Gemini sobrecarregado
        solta.wait(5)
        return ler_questionario(PERGUNTAS_DO_MOTOR)
    c = PainelConversa(motor=lambda: lento)
    c.chips["Pneumático"].click()
    esperar_o_motor(c)
    assert any("o motor está a demorar mais de" in b for b in c.bolhas())
    assert c.bolhas()[-1] == "Qual destes?" and "Cilindro pneumático" in c.chips  # as fixas, com o tipo escolhido
    antes = c.bolhas()
    solta.set()
    time.sleep(0.05)
    processar(20)
    assert c.bolhas() == antes  # a resposta que chega tarde não baralha a conversa


def test_conversa__clicar_numa_resposta_volta_a_essa_pergunta(qapp):
    from PySide6.QtTest import QTest
    c = PainelConversa()
    c.show()
    c.chips["Elétrico"].click()
    c.chips["Disjuntor"].click()
    c.chips["1P"].click()
    c.b_continuar.click()
    assert c.guiao.atual().chave == "Corrente"
    eletrico, disjuntor, polos = c._respostas
    assert eletrico.text() == "Elétrico" and eletrico.ativa and "mudar" in eletrico.toolTip()
    QTest.mouseClick(eletrico, Qt.LeftButton)  # enganou-se no tipo: volta à primeira pergunta
    assert c.guiao.atual().chave == "tipo" and c.bolhas()[-1] == "Que tipo de material procura?"
    assert not any(r.ativa for r in (eletrico, disjuntor, polos))  # as respostas seguintes já não contam
    c.chips["Pneumático"].click()
    assert "Cilindro pneumático" in c.chips and c.guiao.escolhas == {}
    QTest.mouseClick(disjuntor, Qt.LeftButton)  # uma resposta que já não conta não faz nada
    assert "Cilindro pneumático" in c.chips
    c.deleteLater()


def test_conversa__tudo_por_ordem_alfabetica():
    g = Guiao()
    responder(g, "Automação")
    assert g.atual().opcoes == ["Botão / sinalizador", "Fonte de alimentação", "Relé", "Sensor indutivo"]
    responder(g, "Relé")
    while g.atual().chave != "Marca":
        responder(g)
    assert g.atual().opcoes == ["Finder", "Omron", "Phoenix Contact", "Schneider", "Weidmüller"]
    g = Guiao()
    responder(g, "Elétrico")
    responder(g, "Disjuntor")
    responder(g)
    assert g.atual().opcoes[:3] == ["6A", "10A", "16A"]  # medidas da menor para a maior


def test_pesquisa_guiada__every_brand_in_the_panel_is_recognized_by_the_index():
    from app.dominio.medidas import chave_marca, MARCAS_COMUNS
    from app.ui.familias import MARCAS_POR_TIPO
    marcas = {m for f in FAMILIAS for g in f.grupos if g.secao == MARCA for m in g.opcoes}
    marcas |= {m for v in MARCAS_POR_TIPO.values() for m in v}
    assert {m for m in marcas if chave_marca(m) not in MARCAS_COMUNS} == set()


def test_pesquisa_guiada__named_brand_pushes_other_brands_down(tmp_path):
    from app.dados.catalogo_db import Catalogo
    from app.dominio.modelos import EntradaCatalogo
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "contactor 3P 9A 24VDC", "1", marca="Hager"),
                    EntradaCatalogo("https://x/b_2", "contactor TeSys D 3P 9A 24VDC", "2", marca="Schneider Electric")])
    top = cat.pesquisar("contactor 9A 24V DC Schneider")
    assert top[0]["codigo_loja"] == "2" and top[1]["score"] < top[0]["score"] / 2
    assert cat.pesquisar("contactor 9A 24V DC")[0]["score"] == 1.0  # sem marca pedida, nada muda
    cat.close()


def test_pesquisa_guiada__unknown_brand_is_neutral_not_punished(tmp_path):
    from app.dados.catalogo_db import Catalogo
    from app.dominio.modelos import EntradaCatalogo
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "zq116 disj 6ka 1p 16a curva c", "1"),      # marca por saber
                    EntradaCatalogo("https://x/b_2", "Disjuntor 16 A, curva C, 1p", "2", marca="ABB"),
                    EntradaCatalogo("https://x/c_3", "mcn116 disj 6ka 1p 16a curva c", "3")])    # Hager, pelo código
    top = cat.pesquisar("disjuntor 1P 16A curva C Hager")
    assert top[0]["codigo_loja"] == "3" and top[0]["score"] == 1.0
    assert top[1]["codigo_loja"] == "1" and 0.8 < top[1]["score"] < 1.0  # pode ser Hager: fica à frente do ABB
    cat.close()


def test_pesquisa_guiada__portuguese_vcc_vca_are_dc_ac():
    assert pontuar(tokens("contactor 9A 24V DC"), set(tokens("contactor tesys 9a 24vcc"))) == 1.0
    assert pontuar(tokens("bobina 230V AC"), set(tokens("bobina 230Vca"))) == 1.0


# ====================================================================================================================
# ROBUSTEZ
# Eficiência e robustez: repetição em falhas de rede, memória de páginas, isolamento de erros.
# ====================================================================================================================
def _flaky(falhas: int, erro=httpx.ConnectError):
    estado = {"n": 0}
    base = fake_site_transport()

    def handler(req):
        if req.url.path == "/pesquisa" and estado["n"] < falhas:
            estado["n"] += 1
            if erro == 502:
                return httpx.Response(502)
            raise erro("rede em baixo", request=req)
        return base.handle_request(req)
    return httpx.MockTransport(handler), estado


def test_robustez__retries_transient_network_errors():
    for erro in (httpx.ConnectError, httpx.ReadTimeout, 502):
        transport, estado = _flaky(2, erro)
        w = WebSearcher(make_cfg(), transport=transport)
        page, items = w.search_site(make_cfg().sites[0], "tubo")
        assert page is not None and items and estado["n"] == 2  # duas falhas, à terceira funciona


def test_robustez__network_failure_is_not_cached():
    transport, estado = _flaky(99)
    w = WebSearcher(make_cfg(), transport=transport)
    page, _ = w.search_site(make_cfg().sites[0], "tubo")
    assert page is None
    estado["n"] = 99 * 2  # a rede voltou
    page, items = w.search_site(make_cfg().sites[0], "tubo")
    assert page is not None and items  # tentou outra vez em vez de usar a falha guardada


def test_robustez__pages_are_reused_between_searches():
    log = []
    w = WebSearcher(make_cfg(), transport=fake_site_transport(log))
    w.search(["tubo pneumático 12 mm"], pedido="tubo pneumático 12 mm")
    n = len(log)
    w.search(["tubo pneumático 12 mm"], pedido="tubo pneumático 12 mm")
    assert n > 0 and len(log) == n  # a segunda pesquisa não fez pedidos novos


def test_robustez__one_broken_site_does_not_break_the_others():
    cfg = make_cfg()
    from app.dominio.modelos import Site
    cfg.sites.append(Site("fabricante2.com", "https://fabricante2.com/s?q={q}"))
    w = WebSearcher(cfg, transport=fake_site_transport())
    pages = w.search(["tubo pneumático 12 mm"], pedido="tubo pneumático 12 mm")
    assert any(p.domain == "fornecedor1.pt" for p in pages)
    assert any(a.startswith("fabricante2.com:") for a in w.avisos)


def test_robustez__brand_without_menu_categories_and_store_code_is_exact():
    assert _last_brand("Reles Protecção Siemens") == "Siemens"
    assert _last_brand("Quadros Schneider Electric") == "Schneider Electric"
    p = Page("https://loja.sonepar.pt/produtos/x_248623", "loja.sonepar.pt",
             titulo="3RT2936-4EA2 CONTACTOR | Sonepar Portugal",
             texto="Reles Protecção Siemens - 3RT2936-4EA2 CONTACTOR Ref. fabricante 3RT29364EA2 Ref. Sonepar 248623")
    r = extract_without_engine([p], "248623")[0]
    assert r["referencia"] == "3RT2936-4EA2" and r["marca"] == "Siemens" and r["confianca"] == IGUAL


# ====================================================================================================================
# COPIAS
# Ficheiros estragados (definições e bases dos projetos) não impedem o programa de abrir; cópias de segurança.
# ====================================================================================================================
def test_copias__gravacao_interrompida_deixa_a_versao_anterior(tmp_path, monkeypatch):
    f = tmp_path / "config.json"
    ficheiros_mod.gravar(f, "versão 1")

    def falha(*a):
        raise OSError("disco cheio")
    monkeypatch.setattr(ficheiros_mod.os, "replace", falha)
    with pytest.raises(OSError):
        ficheiros_mod.gravar(f, "versão 2")
    assert f.read_text(encoding="utf-8") == "versão 1" and [x.name for x in tmp_path.iterdir()] == ["config.json"]


def test_copias__espera_pelo_antivirus_que_tem_o_ficheiro_aberto(tmp_path, monkeypatch):
    trocar, ocupado = os.replace, [PermissionError(), PermissionError()]

    def as_vezes(a, b):
        if ocupado:
            raise ocupado.pop()
        trocar(a, b)
    monkeypatch.setattr(ficheiros_mod.os, "replace", as_vezes)
    ficheiros_mod.gravar(tmp_path / "x", "novo")
    ler, preso = Path.read_text, [PermissionError(), PermissionError()]

    def as_vezes_le(self, *a, **k):
        if preso:
            raise preso.pop()
        return ler(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", as_vezes_le)
    assert ficheiros_mod.ler(tmp_path / "x") == "novo" and not preso and not ocupado


@pytest.fixture
def definicoes_no_disco(tmp_path):
    """Definições guardadas, e já abertas uma vez com sucesso: devolve (config.json, pasta data)."""
    f, data = tmp_path / "config.json", tmp_path / "data"
    Config(sites=[Site("a.pt"), Site("b.pt")], nivel="high").save(f)
    assert config.abrir(f, data)[1] is None
    return f, data


ESTRAGADOS = [b"", b'{"sites": [{"domain": "a.p', b"[]", b'{"sync": 3}', b'{"max_alternativas": null}', b"\xff\xfe\x00\x00",
              b"<<<<<<< HEAD\n{}\n=======\n{}\n"]


@pytest.mark.parametrize("conteudo", ESTRAGADOS)
def test_copias__config_estragado_repoe_as_ultimas_definicoes_boas(definicoes_no_disco, conteudo):
    f, data = definicoes_no_disco
    f.write_bytes(conteudo)
    cfg, aviso = config.abrir(f, data)
    assert [s.domain for s in cfg.sites] == ["a.pt", "b.pt"] and cfg.nivel == "high"
    assert "última vez" in aviso and (data / "config.estragado.json").read_bytes() == conteudo
    cfg, aviso = config.abrir(f, data)  # ficou arranjado: no arranque seguinte já não há aviso
    assert len(cfg.sites) == 2 and aviso is None


@pytest.mark.parametrize("copia", [None, b"{partida"])
def test_copias__config_estragado_sem_copia_abre_na_mesma(tmp_path, copia):
    f = tmp_path / "config.json"
    f.write_bytes(b'{"sites": [')
    if copia:
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "config.anterior.json").write_bytes(copia)
    cfg, aviso = config.abrir(f, tmp_path / "data")
    assert cfg.sites == [] and "não há cópia" in aviso
    assert f.read_bytes() == b'{"sites": ['  # pode-se ainda arranjar à mão


def test_copias__config_que_nao_se_consegue_ler_fica_como_esta(definicoes_no_disco, monkeypatch):
    f, data = definicoes_no_disco
    antes, ler = f.read_bytes(), Config.load

    def ocupado(caminho):
        if caminho == f:
            raise PermissionError("em uso")
        return ler(caminho)
    monkeypatch.setattr(Config, "load", staticmethod(ocupado))
    cfg, aviso = config.abrir(f, data)
    assert len(cfg.sites) == 2 and aviso
    assert f.read_bytes() == antes and not (data / "config.estragado.json").exists()


def test_copias__config_gravado_com_bom_abre(definicoes_no_disco):
    f, data = definicoes_no_disco
    f.write_bytes(b"\xef\xbb\xbf" + f.read_bytes())
    cfg, aviso = config.abrir(f, data)
    assert len(cfg.sites) == 2 and aviso is None


def test_copias__a_copia_das_definicoes_nao_leva_o_token(tmp_path):
    f = tmp_path / "config.json"
    f.write_text(json.dumps({"sync": {"enabled": True, "token": TOKEN}}), encoding="utf-8")
    config.abrir(f, tmp_path / "data")
    copia = (tmp_path / "data" / "config.anterior.json").read_text(encoding="utf-8")
    assert TOKEN not in copia and json.loads(copia)["sync"]["enabled"] is True


# ---------------------------------------------------------------------- projetos
def _zeros_no_meio(b: bytes) -> bytes:
    return b[:4096] + b"\x00" * 4096 * 6 + b[4096 * 7:]


DANOS = {"não é uma base": lambda b: b"lixo" * 5000, "cortada a meio": lambda b: b[:len(b) // 2],
         "cortada a zero": lambda b: b"", "zeros no meio": _zeros_no_meio}


def estragar(store, pid, dano) -> Path:
    """Estraga a base como numa falha de luz, com o programa fechado."""
    store.close_all()
    f = store.base / pid / "projeto.db"
    f.write_bytes(DANOS[dano](f.read_bytes()))
    return f


def gravar_ref(store, pid, *refs):
    for r in refs:
        store.db(pid).save_reference({"referencia": r, "descricao": "tubo azul", "fornecedor": "a.pt"})


def refs_de(store, pid) -> set[str]:
    return {r["referencia"] for r in store.db(pid).references()}


@pytest.fixture
def dois(store):
    """Projetos Boa e Má, cada um com uma referência e uma rejeitada, e já com cópia."""
    boa, ma = store.create("Boa"), store.create("Má")
    for p, n in ((boa, "B"), (ma, "M")):
        gravar_ref(store, p.id, f"{n}-1")
        store.db(p.id).reject({"referencia": f"{n}-MAU"})
    store.copiar()
    return boa, ma


@pytest.mark.parametrize("dano", ["não é uma base", "cortada a meio"])
def test_copias__um_projeto_estragado_nao_esconde_os_outros(store, dois, dano):
    boa, ma = dois
    estragar(store, ma.id, dano)
    assert [p.nome for p in store.list()] == ["Boa"]
    assert [r["referencia"] for r in store.search_all("tubo azul")] == ["B-1"]
    assert store.rejected_elsewhere("00000000") == {"BMAU": ["Boa"]}


@pytest.mark.parametrize("dano", DANOS)
def test_copias__projeto_estragado_e_reposto_ao_abrir(store, dois, dano):
    boa, ma = dois
    f = estragar(store, ma.id, dano)
    estragado = f.read_bytes()
    avisos, repostos = store.verificar()
    assert repostos == [ma.id] and len(avisos) == 1 and "Má" in avisos[0] and today() in avisos[0]
    assert [p.nome for p in store.list()] == ["Boa", "Má"]
    assert refs_de(store, ma.id) == {"M-1"} and store.db(ma.id).rejected_set() == {"MMAU"}
    if estragado:  # não se deita nada fora
        assert f.with_name("projeto.estragada.db").read_bytes() == estragado
    gravar_ref(store, ma.id, "M-2")  # e pode-se continuar a trabalhar
    assert refs_de(store, ma.id) == {"M-1", "M-2"}
    assert store.verificar() == ([], [])


def test_copias__projeto_estragado_sem_copia(store, project):
    outro = store.create("Outro")
    f = estragar(store, project.id, "não é uma base")
    antes = f.read_bytes()
    avisos, repostos = store.verificar()
    assert repostos == [] and len(avisos) == 1 and "não há cópia" in avisos[0] and str(f.parent) in avisos[0]
    assert f.read_bytes() == antes and [p.id for p in store.list()] == [outro.id]


def test_copias__usa_a_copia_mais_recente_que_esteja_boa(store, dois):
    ma = dois[1]
    (recente,) = store.copias.lista(ma.id)
    shutil.copy(recente, recente.with_name("2020-01-01.db"))
    recente.write_bytes(b"lixo" * 5000)
    estragar(store, ma.id, "não é uma base")
    avisos, repostos = store.verificar()
    assert repostos == [ma.id] and "2020-01-01" in avisos[0] and refs_de(store, ma.id) == {"M-1"}


def test_copias__restos_da_base_estragada_nao_estragam_a_reposta(store, dois):
    ma = dois[1]
    f = estragar(store, ma.id, "não é uma base")
    Path(f"{f}-journal").write_bytes(b"resto" * 500)
    store.verificar()
    assert not Path(f"{f}-journal").exists() and refs_de(store, ma.id) == {"M-1"} and em_bom_estado(f)


def test_copias__projeto_ocupado_por_outro_programa_nao_se_troca(store, dois, monkeypatch):
    boa, ma = dois
    intact = ProjectDB.intact

    def ocupado(self):
        if ma.id in str(self.path):
            raise sqlite3.OperationalError("database is locked")
        return intact(self)
    monkeypatch.setattr(ProjectDB, "intact", ocupado)
    gravar_ref(store, ma.id, "M-2")  # ainda não está na cópia: trocar perdia-a
    avisos, repostos = store.verificar()
    assert repostos == [] and "outro programa" in avisos[0]
    assert refs_de(store, ma.id) == {"M-1", "M-2"}


def test_copias__projeto_ainda_a_chegar_de_outro_pc_nao_da_aviso(store):
    store.receive("0123456789abcdef")  # base criada, mas ainda sem o nome do projeto
    assert store.verificar() == ([], [])
    store.copiar()
    assert store.copias.lista("0123456789abcdef") == []


@pytest.fixture
def dia(monkeypatch):
    """Muda o dia de hoje das cópias: dia("2026-01-02")."""
    return lambda d: monkeypatch.setattr("app.dados.copias.today", lambda: d)


def test_copias__uma_por_dia_so_quando_muda_e_ficam_as_ultimas_sete(store, project, dia):
    def dias():
        return [f.stem for f in store.copias.lista(project.id)]
    for n in range(1, 10):
        dia(f"2026-01-{n:02}")
        gravar_ref(store, project.id, f"R-{n}")
        store.copiar()
    assert dias() == [f"2026-01-{n:02}" for n in range(9, 2, -1)]
    dia("2026-01-10")
    store.copiar()  # não mudou nada: as sete que há não se gastam com versões iguais
    assert dias()[0] == "2026-01-09"
    gravar_ref(store, project.id, "R-10")
    store.copiar()
    gravar_ref(store, project.id, "R-11")
    store.copiar()  # mais tarde, no mesmo dia: atualiza a de hoje e não toca nas outras
    assert dias() == [f"2026-01-{n:02}" for n in range(10, 3, -1)]

    def na_copia(d) -> int:
        with contextlib.closing(sqlite3.connect(store.copias.pasta / project.id / f"{d}.db")) as c:
            return c.execute("SELECT COUNT(*) FROM referencias").fetchone()[0]
    assert (na_copia("2026-01-10"), na_copia("2026-01-09")) == (11, 9)


def test_copias__uma_copia_que_falha_nao_tira_o_lugar_as_boas(store, project, dia, monkeypatch):
    dia("2026-01-01")
    store.copiar()
    (boa,) = store.copias.lista(project.id)
    gravar_ref(store, project.id, "R-1")
    for falha in (lambda self, f: Path(f).write_bytes(b"lixo" * 5000), lambda self, f: (_ for _ in ()).throw(OSError("disco cheio"))):
        monkeypatch.setattr(ProjectDB, "copy_to", falha)
        dia("2026-01-02")
        store.copiar()  # não rebenta
        assert store.copias.lista(project.id) == [boa] and em_bom_estado(boa)
        assert [f.name for f in boa.parent.iterdir()] == [boa.name]


def test_copias__copiar_enquanto_se_grava(store, project):
    erros = ao_mesmo_tempo(lambda i: gravar_ref(store, project.id, f"A-{i}"), lambda i: store.copiar(),
                           lambda i: store.db(project.id).add_chat("utilizador", str(i)), vezes=15)
    assert erros == []
    store.copiar()
    (copia,) = store.copias.lista(project.id)
    with contextlib.closing(sqlite3.connect(copia)) as c:
        assert c.execute("SELECT COUNT(*) FROM referencias").fetchone()[0] == 15


def test_copias__apagar_um_projeto_deixa_uma_copia_durante_trinta_dias(store, dois):
    boa, ma = dois
    gravar_ref(store, ma.id, "M-2")
    store.delete(ma.id)
    (copia,) = store.copias.lista(ma.id)
    with contextlib.closing(sqlite3.connect(copia)) as c:
        assert {r[0] for r in c.execute("SELECT referencia FROM referencias")} == {"M-1", "M-2"}  # até ao último momento
    store.copiar()
    assert store.copias.lista(ma.id)
    apagados = store.base / "apagados.json"
    for atras, fica in ((29, True), (32, False)):
        d = time.strftime("%Y-%m-%d", time.localtime(time.time() - atras * 86400))
        apagados.write_text(json.dumps({ma.id: d}), encoding="utf-8")
        store.copiar()
        assert bool(store.copias.lista(ma.id)) == fica
    assert store.copias.lista(boa.id)  # as dos projetos que existem nunca saem assim


def test_copias__projeto_apagado_e_reposto_a_mao_fica_com_as_copias(store, dois):
    """Como o README manda: pôr a cópia no lugar da base. Mesmo que a linha em apagados.json lá fique."""
    ma = dois[1]
    store.delete(ma.id)
    store.close_all()
    (store.base / ma.id).mkdir()
    shutil.copy(store.copias.lista(ma.id)[0], store.base / ma.id / "projeto.db")
    (store.base / "apagados.json").write_text(json.dumps({ma.id: "2020-01-01"}), encoding="utf-8")
    assert store.verificar() == ([], [])
    store.copiar()
    assert [p.nome for p in store.list()] == ["Boa", "Má"] and refs_de(store, ma.id) == {"M-1"}
    assert store.copias.lista(ma.id)


@pytest.mark.parametrize("apagados", [{}, {"x": None}, {"x": "ontem"}, {"x": 5}])
def test_copias__lista_de_apagados_estranha_nao_tira_copias(tmp_path, apagados):
    (tmp_path / "x").mkdir()
    Copias(tmp_path).limpar_apagados(apagados)
    assert (tmp_path / "x").exists()


def test_copias__projeto_reposto_recebe_o_que_falta_dos_outros_pcs(nodes):
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra")
    b.pull_from("127.0.0.1", a.port)
    b.store.copiar()
    gravar_ref(a.store, p.id, "DEPOIS-DA-COPIA")
    b.pull_from("127.0.0.1", a.port)
    assert refs_de(b.store, p.id) == {"DEPOIS-DA-COPIA"}
    estragar(b.store, p.id, "não é uma base")
    _, repostos = b.store.verificar()
    assert repostos == [p.id] and refs_de(b.store, p.id) == set()
    receber_de_novo(repostos, b.state.path)
    b2 = SyncService(b.store, b.cfg, state_path=b.state.path, use_mdns=False)  # arranque seguinte da partilha
    assert b2.node_id == b.node_id
    b2.pull_from("127.0.0.1", a.port)
    assert refs_de(b.store, p.id) == {"DEPOIS-DA-COPIA"}


def test_copias__sem_partilha_nao_se_cria_o_estado_dela(tmp_path):
    receber_de_novo(["0123456789abcdef"], tmp_path / "estado.json")
    assert not (tmp_path / "estado.json").exists()


def test_copias__um_projeto_estragado_nao_para_a_rede_local(nodes):
    a, b = nodes("A"), nodes("B")
    projetos = [a.store.create(f"Obra {i}") for i in range(3)]
    b.pull_from("127.0.0.1", a.port)
    for p in projetos:
        gravar_ref(a.store, p.id, "NOVA-1")
    estragar(b.store, projetos[1].id, "não é uma base")
    b.pull_from("127.0.0.1", a.port)
    assert [refs_de(b.store, projetos[i].id) for i in (0, 2)] == [{"NOVA-1"}] * 2


# ====================================================================================================================
# SERVICOS
# Serviços de projetos e de definições: sem janela, com pastas temporárias e peças simuladas.
# ====================================================================================================================
class Motor:
    def __init__(self, motor, pronto):
        self.motor, self.nome, self.pronto = motor, motor, pronto

    def configured(self):
        return self.pronto

    def falta(self):
        return None if self.pronto else "falta a chave da API"


def com_motores(cfg, **prontos):
    s = definicoes(cfg)
    s.lig = replace(s.lig, novo_motor=lambda c, m: Motor(m, prontos[m]))
    return s


def test_servicos__projetos_criar_mudar_o_nome_e_apagar(tmp_path):
    ps = Projetos(ProjectStore(tmp_path))
    p = ps.criar("Obra A")
    ps.mudar_nome(p.id, "Obra B")
    assert [x.nome for x in ps.lista()] == ["Obra B"] and ps.obter(p.id).nome == "Obra B"
    ps.dados(p.id).add_chat("utilizador", "olá")
    assert ps.dados(p.id).chat_history()[0]["texto"] == "olá"
    ps.apagar(p.id)
    assert ps.lista() == [] and not (tmp_path / p.id).exists()
    ps.fechar()


# ---------------------------------------------------------------- cada projeto na sua pasta
@pytest.fixture
def pastas(tmp_path):
    """(repositório, pasta dos projetos do utilizador)."""
    s = ProjectStore(tmp_path / "data" / "projetos")
    raiz = tmp_path / "Projetos"
    raiz.mkdir()
    yield s, raiz
    s.close_all()


def test_servicos__projeto_fica_na_pasta_escolhida(pastas):
    s, raiz = pastas
    (raiz / "Obra 1").mkdir()
    (raiz / "Obra 1" / "planta.pdf").write_text("do utilizador")
    p = s.create("Obra 1", pasta=raiz / "Obra 1")
    assert p.pasta == raiz / "Obra 1" and (raiz / "Obra 1" / PASTA_DADOS / "projeto.db").exists()
    assert s.pasta_dos_projetos() == raiz  # a escolha de pasta abre aqui da próxima vez
    s.lembrar_aberto(p.id)
    s.close_all()
    outra = ProjectStore(s.base)  # o programa voltou a abrir: lembra-se de tudo
    assert [(x.nome, x.pasta) for x in outra.list()] == [("Obra 1", raiz / "Obra 1")]
    assert outra.ultimo_aberto() == p.id and outra.pasta_dos_projetos() == raiz
    with pytest.raises(FileExistsError):
        outra.create("Outra", pasta=raiz / "Obra 1")  # uma pasta, um projeto
    outra.close_all()


def test_servicos__pasta_dos_projetos_criada_nos_documentos(tmp_path):
    projetos = tmp_path / "Documentos" / "ArticLab" / "Projetos"
    s = ProjectStore(tmp_path / "data" / "projetos", pasta_projetos=projetos)
    assert s.pasta_dos_projetos() == projetos and projetos.is_dir()  # criada da primeira vez
    obra = tmp_path / "Clientes" / "Obra 1"
    s.create("Obra 1", pasta=obra)
    assert s.pasta_dos_projetos() == projetos  # um projeto noutro sítio não a muda
    s.close_all()
    (tmp_path / "bloqueada").write_text("um ficheiro com o nome da pasta")
    outra = ProjectStore(s.base, pasta_projetos=tmp_path / "bloqueada" / "Projetos")
    assert outra.pasta_dos_projetos() == tmp_path / "Clientes"  # sem a poder criar: a do último projeto
    outra.close_all()


def test_servicos__pastas_dos_projetos_nao_ficam_presas(pastas):
    """O Windows não deixa mudar o nome a uma pasta com um ficheiro aberto: só o projeto em uso fica aberto."""
    s, raiz = pastas
    a = s.create("Obra A", pasta=raiz / "Obra A")
    b = s.create("Obra B", pasta=raiz / "Obra B")
    gravar_ref(s, b.id, "B-1")
    s.soltar(b.id)
    assert [x.nome for x in s.list()] == ["Obra A", "Obra B"]
    assert [r["referencia"] for r in s.search_all("tubo azul")] == ["B-1"] and s.rejected_elsewhere(a.id) == {}
    s.copiar()
    os.rename(raiz / "Obra B", raiz / "Obra B (2026)")  # muda o nome no explorador, com o programa aberto
    assert [x.nome for x in s.list()] == ["Obra A"]
    volta = s.abrir_pasta(raiz / "Obra B (2026)")  # abre-o no sítio novo: é o mesmo projeto
    assert volta.id == b.id and refs_de(s, b.id) == {"B-1"} and [x.nome for x in s.list()] == ["Obra A", "Obra B"]


def test_servicos__abrir_a_pasta_de_um_projeto(pastas):
    s, raiz = pastas
    p = s.create("Obra 1", pasta=raiz / "Obra 1")
    gravar_ref(s, p.id, "R-1")
    assert s.abrir_pasta(raiz / "Obra 1").id == p.id
    assert s.abrir_pasta(raiz / "Obra 1" / PASTA_DADOS).id == p.id  # escolheu a subpasta: também serve
    (raiz / "Vazia").mkdir()
    assert s.abrir_pasta(raiz / "Vazia") is None
    s.soltar(p.id)
    shutil.copytree(raiz / "Obra 1", raiz / "Obra 1 - cópia")  # cópia da pasta no explorador
    copia = s.abrir_pasta(raiz / "Obra 1 - cópia")
    assert copia.id != p.id and copia.nome == "Obra 1 - cópia"  # projeto à parte, com o nome da pasta
    assert refs_de(s, copia.id) == {"R-1"} and len(s.list()) == 2
    (raiz / "Estragada" / PASTA_DADOS).mkdir(parents=True)
    (raiz / "Estragada" / PASTA_DADOS / "projeto.db").write_bytes(b"lixo" * 100)
    with pytest.raises(ValueError, match="estragada"):
        s.abrir_pasta(raiz / "Estragada")


def test_servicos__apagar_so_tira_a_base_de_dados_da_pasta(pastas):
    s, raiz = pastas
    p = s.create("Obra 1", pasta=raiz / "Obra 1")
    (raiz / "Obra 1" / "orcamento.xlsx").write_text("do utilizador")
    gravar_ref(s, p.id, "R-1")
    s.delete(p.id)
    assert sorted(os.listdir(raiz / "Obra 1")) == ["orcamento.xlsx"] and s.list() == []
    assert s.copias.lista(p.id)  # fica a cópia de segurança
    assert s.abrir_pasta(raiz / "Obra 1") is None
    assert s.create("Obra 1", pasta=raiz / "Obra 1").id != p.id  # e pode ter um projeto novo


def test_servicos__projeto_antigo_muda_para_uma_pasta(pastas):
    s, raiz = pastas
    antigo = s.create("Antigo")  # da pasta do programa, de antes de cada projeto ter a sua pasta
    gravar_ref(s, antigo.id, "A-1")
    assert antigo.pasta is None
    s.soltar(antigo.id)
    novo = s.mover(antigo.id, raiz / "Antigo")
    assert novo.id == antigo.id and novo.pasta == raiz / "Antigo" and refs_de(s, antigo.id) == {"A-1"}
    assert not (s.base / antigo.id).exists() and [x.pasta for x in s.list()] == [raiz / "Antigo"]
    s.soltar(antigo.id)
    s.mover(antigo.id, raiz / "Outra")  # e de uma pasta para outra
    assert not (raiz / "Antigo" / PASTA_DADOS).exists() and refs_de(s, antigo.id) == {"A-1"}
    with pytest.raises(FileExistsError):
        s.mover(antigo.id, raiz / "Outra")


def test_servicos__pasta_de_rede_desligada_nao_atrasa_as_pesquisas(pastas, monkeypatch):
    s, raiz = pastas
    p = s.create("Obra 1", pasta=raiz / "Obra 1")
    s.soltar(p.id)
    shutil.rmtree(raiz / "Obra 1")  # como um disco de rede desligado
    procuras = []
    existe = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self: procuras.append(self) or existe(self))
    for _ in range(3):
        assert s.list() == [] and s.search_all("tubo") == []
    assert sum(1 for x in procuras if PASTA_DADOS in str(x)) == 1  # só se procurou uma vez
    assert s.receive(p.id) is None  # e a rede local não a recria noutro sítio


def test_servicos__nome_de_pasta_valido_no_windows():
    assert nome_de_pasta('Obra: "Fábrica" 1/2?') == "Obra Fábrica 1 2"
    assert nome_de_pasta("  Obra 3. ") == "Obra 3" and nome_de_pasta("CON") == "CON_" and nome_de_pasta("??") == "Projeto"


@pytest.mark.parametrize("claude, openai, fallback, ha_motor", [
    (True, False, False, True), (False, True, True, True), (False, True, False, False), (False, False, True, False)])
def test_servicos__motor_a_usar(claude, openai, fallback, ha_motor):
    m = com_motores(Config(fallback=fallback), claude=claude, openai=openai).motor_a_usar("claude")
    assert (m is not None) == ha_motor
    if m:
        assert m.motor == "claude" and m.fallback == fallback


def test_servicos__motores_prontos_e_em_falta():
    s = com_motores(Config(), claude=False, openai=True)
    assert [m.motor for m in s.motores_prontos()] == ["openai"]
    assert s.motores_em_falta() == "Claude: falta a chave da API"


def test_servicos__testar_um_site_usa_so_esse_site_e_fecha_o_leitor():
    visto = []

    class Leitor:
        def __init__(self, cfg):
            visto.append([x.domain for x in cfg.sites])

        def test_site(self, site):
            raise OSError("sem rede")

        def close(self):
            visto.append("fechado")

    cfg = Config(sites=[Site("a.pt"), Site("b.pt")])
    s = definicoes(cfg)
    s.lig = replace(s.lig, novo_leitor=Leitor)
    with pytest.raises(OSError):
        s.teste_site(cfg, cfg.sites[1])()
    assert visto == [["b.pt"], "fechado"] and len(cfg.sites) == 2


def test_servicos__iniciar_partilha():
    chamadas = []

    class Partilha:
        def __init__(self, repositorio, cfg, on_event):
            chamadas.append((repositorio, cfg.token))

        def start(self):
            chamadas.append("start")

    cfg = Config()
    s = definicoes(cfg)
    assert not s.partilha_ligada()
    cfg.sync.enabled = True
    assert not s.partilha_ligada()  # sem token não arranca
    cfg.sync.token = "teste"
    assert s.partilha_ligada()
    s.lig = replace(s.lig, nova_partilha=Partilha)
    s.iniciar_partilha("repositório", print)
    assert chamadas == [("repositório", "teste"), "start"]


def test_servicos__a_rede_local_so_se_carrega_quando_e_precisa():
    codigo = ("import sys; from main import definicoes; from app.infra.config import Config; definicoes(Config()); "
              "print('app.sync.lan' in sys.modules, 'anthropic' in sys.modules)")
    r = subprocess.run([sys.executable, "-B", "-c", codigo], cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.stdout.split() == ["False", "False"], r.stderr


# ====================================================================================================================
# TESTE_LIGACAO
# Definições: "Testar ligação" e "Testar site" não prendem a janela; e o arranque não carrega o SDK do Claude (Qt
# offscreen).
# ====================================================================================================================
class MotorLento:
    """Só responde quando o teste mandar."""
    nome = "Google Gemini"

    def __init__(self, resposta):
        self.resposta, self.responder, self.acabou = resposta, threading.Event(), threading.Event()

    def complete_json(self, *a, **k):
        self.responder.wait(10)
        self.acabou.set()
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


def ate(condicao, limite_s=5.0) -> bool:
    fim = time.monotonic() + limite_s
    while not condicao() and time.monotonic() < fim:
        QApplication.processEvents()
        time.sleep(0.01)
    return condicao()


@pytest.fixture
def testar(qapp, monkeypatch):
    """Abre as Definições e carrega em "Testar ligação" do Gemini: devolve (definições, botão, motor, mensagens)."""
    abertos = []

    def carregar(resposta=LLMResult({"ok": True}, "openai", "gemini-3.8-flash", 63.7)):
        motor, mensagens = MotorLento(resposta), []
        for tipo in ("information", "warning"):
            monkeypatch.setattr(QMessageBox, tipo, lambda pai, titulo, texto, t=tipo: mensagens.append((t, texto)))
        serv = definicoes(Config())
        serv.lig = replace(serv.lig, novo_motor=lambda cfg, m: motor)
        d = SettingsDialog(serv)
        d.show()
        botao = [b for b in d.findChildren(QPushButton) if b.text() == "Testar ligação"][1]
        inicio = time.monotonic()
        botao.click()
        assert time.monotonic() - inicio < 1  # não ficou à espera da resposta
        abertos.append((d, motor))
        return d, botao, motor, mensagens

    yield carregar
    for d, motor in abertos:
        motor.responder.set()
        d.close()
        d.deleteLater()
    QApplication.processEvents()


def test_teste_ligacao__a_janela_continua_viva_enquanto_o_servico_nao_responde(testar):
    d, botao, motor, mensagens = testar()
    assert not botao.isEnabled()
    assert ate(lambda: botao.text() == "A testar… 1 s")  # os segundos avançam: a janela está a processar eventos
    d.o_model.setText("outro-modelo")  # e pode-se continuar a editar
    assert not mensagens
    motor.responder.set()
    assert ate(lambda: mensagens)
    assert mensagens == [("information", "Google Gemini respondeu em 63.7 s (gemini-3.8-flash).")]
    assert botao.isEnabled() and botao.text() == "Testar ligação"


@pytest.mark.parametrize("erro, texto", [
    (LLMError("Google Gemini: chave da API inválida ou revogada."),
     "Falhou: Google Gemini: chave da API inválida ou revogada."),
    (RuntimeError("inesperado"), "Falhou: RuntimeError: inesperado"),
])
def test_teste_ligacao__falha_mostra_o_erro_e_liberta_o_botao(testar, erro, texto):
    _, botao, motor, mensagens = testar(erro)
    motor.responder.set()
    assert ate(lambda: mensagens)
    assert mensagens == [("warning", texto)]
    assert botao.isEnabled() and botao.text() == "Testar ligação"


def test_teste_ligacao__fechar_as_definicoes_abandona_o_teste(testar):
    d, _, motor, mensagens = testar()
    d.reject()
    motor.responder.set()
    assert motor.acabou.wait(5)
    assert not ate(lambda: mensagens, 0.6)  # nenhuma mensagem aparece depois de fechar


# ---------------------------------------------------------------- testar site
class SiteLento:
    """Faz de WebSearcher: só responde quando o teste mandar."""
    def __init__(self, resposta):
        self.resposta, self.responder, self.fechado = resposta, threading.Event(), threading.Event()

    def test_site(self, site):
        self.responder.wait(10)
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return f"{self.resposta} {site.domain}"

    def close(self):
        self.fechado.set()


@pytest.fixture
def sites(qapp):
    """Abre as Definições com dois sites, o 2.º escolhido, e carrega em "Testar site selecionado"."""
    abertos = []

    def carregar(web):
        serv = definicoes(Config(sites=[Site("a.pt"), *make_cfg().sites]))
        serv.lig = replace(serv.lig, novo_leitor=web if callable(web) else lambda cfg: web)
        d = SettingsDialog(serv, aba=1)
        d.show()
        d.sites.setCurrentCell(1, 0)
        botao = next(b for b in d.findChildren(QPushButton) if b.text() == "Testar site selecionado")
        inicio = time.monotonic()
        botao.click()
        assert time.monotonic() - inicio < 1  # não ficou à espera do site
        abertos.append((d, web))
        return d, botao

    yield carregar
    for d, web in abertos:
        if isinstance(web, SiteLento):
            web.responder.set()
        d.close()
        d.deleteLater()
    QApplication.processEvents()


def estados(d) -> dict:
    return {d.sites.item(i, 0).text(): d.sites.item(i, 2).text() for i in range(d.sites.rowCount())}


def test_teste_ligacao__site_lento_nao_prende_a_janela(sites):
    web = SiteLento("OK:")
    d, botao = sites(web)
    assert not botao.isEnabled()
    assert ate(lambda: botao.text() == "A testar… 1 s")
    assert estados(d) == {"a.pt": "", "fornecedor1.pt": "A testar…"}  # vê-se qual está a ser testado
    web.responder.set()
    assert ate(botao.isEnabled)
    assert botao.text() == "Testar site selecionado"
    assert estados(d) == {"a.pt": "", "fornecedor1.pt": "OK: fornecedor1.pt"}
    assert web.fechado.is_set()


def test_teste_ligacao__site_com_a_pesquisa_verdadeira(sites):
    """O WebSearcher verdadeiro (com um site simulado) também funciona fora da janela."""
    d, botao = sites(lambda cfg: WebSearcher(cfg, transport=fake_site_transport()))
    assert ate(botao.isEnabled)
    # a loja simulada só tem tubos, e o teste pergunta por "disjuntor"
    assert estados(d)["fornecedor1.pt"].startswith("Atenção: a pesquisa responde mas sem produtos para 'disjuntor'")


def test_teste_ligacao__lista_alterada_durante_o_teste_do_site(sites):
    web = SiteLento("OK:")
    d, botao = sites(web)
    d.sites.removeRow(0)  # o site em teste passou a ser a 1.ª linha
    d._add_site("novo.pt", "")
    web.responder.set()
    assert ate(botao.isEnabled)
    assert estados(d) == {"fornecedor1.pt": "OK: fornecedor1.pt", "novo.pt": ""}


def test_teste_ligacao__site_removido_durante_o_teste(sites):
    web = SiteLento("OK:")
    d, botao = sites(web)
    d.sites.removeRow(1)
    web.responder.set()
    assert ate(botao.isEnabled)
    assert estados(d) == {"a.pt": ""}


def test_teste_ligacao__erro_inesperado_no_site_aparece_no_estado(sites):
    web = SiteLento(RuntimeError("inesperado"))
    d, botao = sites(web)
    web.responder.set()
    assert ate(botao.isEnabled)
    assert estados(d)["fornecedor1.pt"] == "Falhou: RuntimeError: inesperado"
    assert web.fechado.is_set()


# ---------------------------------------------------------------- arranque e motor Claude
def test_teste_ligacao__arranque_nao_carrega_o_sdk_do_claude():
    """Era quase todo o tempo de arranque, mesmo com outro motor escolhido. Sem chave, também não é preciso."""
    codigo = ("import sys; import app.ui.main_window; from app.infra.config import Config; "
              "from app.llm.motor import make_provider; make_provider(Config(), 'claude', api_key='k'); sys.exit('anthropic' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, timeout=60).returncode == 0


def test_teste_ligacao__claude_sem_chave_continua_a_explicar_o_que_falta():
    with pytest.raises(LLMError, match="falta a chave"):
        ClaudeProvider(ClaudeConfig(), None).complete_json("s", "u", {})


# ====================================================================================================================
# UI
# Teste da interface (Qt offscreen) com motores e sites simulados.
# ====================================================================================================================
def wait(view, timeout=15):
    end = time.time() + timeout
    while view.worker and view.worker.isRunning() and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.02)
    for _ in range(20):
        QApplication.processEvents()


@pytest.fixture
def win(qapp, store, monkeypatch):
    cfg = make_cfg()
    claude, other = FakeProvider("claude", "Claude"), FakeProvider("openai", "OpenRouter", vision=False, extraction={
        "resultados": [{"referencia": "não encontrado", "fonte": 0, "confianca": "não encontrado",
                        "duvida": "Não encontro."}]})
    monkeypatch.setattr(MainWindow, "current_engine",
                        lambda self: Engine(claude if self.engine_box.currentData() == "claude" else other))
    monkeypatch.setattr(MainWindow, "all_engines", lambda self: [Engine(claude), Engine(other)])
    monkeypatch.setattr(ProjectView, "_searcher", lambda self, wk: Searcher(
        self.cfg, self.store, self.project.id, ligacoes(), web=WebSearcher(self.cfg, transport=fake_site_transport()),
        progress=wk.progress.emit))
    # o que se escreve vai direito aos sites (as perguntas do motor têm testes próprios, que as ligam)
    monkeypatch.setattr(ProjectView, "_motor_das_perguntas", lambda self: None)
    w = nova_janela(cfg, store)
    p = store.create("Obra UI")
    w.reload_projects(p.id)
    yield w
    w.close()


def test_ui__full_flow(win, store, tmp_path):
    v = win.vista()
    assert win.engine_box.count() == 2  # seletor de motor visível com os dois motores
    assert not v.btn_photo.isEnabled()  # foto só depois de uma pesquisa falhar

    v.input.setText("10 x tubo pneumático 12 mm")
    v.send()
    wait(v)
    assert v.t_main.rows and v.t_main.rows[0]["referencia"] == "PUN-12X2-BL"
    assert v.t_main.rows[0]["quantidade"] == 10
    assert "PUN-12X2-BL" in v.chat.toPlainText()
    assert "PUN-12X2-BL" in v.mensagem.text()  # a resposta também aparece por cima dos resultados

    # validação individual: marcar a checkbox e gravar
    assert not v.b_val.isEnabled()
    v.t_main.table.item(0, 0).setCheckState(Qt.Checked)
    assert v.b_val.isEnabled() and v.b_val.text().strip() == "Guardar marcadas (1)"
    v.validate_checked()
    assert not v.b_val.isEnabled()
    assert v.db.references()[0]["referencia"] == "PUN-12X2-BL"
    assert v.t_main.rows[0]["_estado"] == "validado"

    # filtros
    v.t_main.b_filtros.click()
    v.t_main.f_text.setText("inexistente")
    assert v.t_main.visible_rows() == []
    v.t_main.b_filtros.click()  # esconder os filtros volta a mostrar tudo
    assert v.t_main.visible_rows() == v.t_main.rows

    # rascunhos: item validado sem preço? (tem preço) -> nenhum rascunho
    v.db.update_reference(v.db.references()[0]["id"], preco=None)
    v.generate_drafts()
    assert v.req_list.count() == 1 and "PUN-12X2-BL" in v.req_text.toPlainText()

    # modo comparação: duas tabelas lado a lado
    v.chk_compare.setChecked(True)
    assert v.btn_opcoes.text().strip() == "Opções (1)"  # vê-se que há uma opção ligada
    v.input.setText("tubo 8 mm")
    v.send()
    wait(v)
    assert not v.t_cmp.isHidden() and v.t_cmp.rows
    assert "OpenRouter" in v.t_cmp.header.text() or "openai" in v.t_cmp.header.text().lower() or "USD" in v.t_cmp.header.text()
    v._refresh_comp()
    assert v.comp_table.rowCount() == 2 and v.stats_table.rowCount() == 2

    # exportação
    from app.servicos.exportacao import export
    out = tmp_path / "r.xlsx"
    export(v.t_main.visible_rows(), out)
    assert out.exists()


def test_ui__message_shows_last_search_warning_first_and_links_to_history(win):
    v = win.vista()
    v.say("antiga")
    v.say("pedido novo", "user")
    v.say("a loja <não> respondeu", "aviso")
    v.say("x" * 400)
    t = v.mensagem.text()
    assert "antiga" not in t and "Aviso" in t and "&lt;não&gt;" in t and "x" * 400 not in t and "histórico" in t
    v.mensagem.linkActivated.emit("historico")
    assert v.tabs.tabText(v.tabs.currentIndex()) == "Histórico" and "x" * 400 in v.chat.toPlainText()


def test_ui__photo_button_only_after_failure_and_with_vision(win):
    v = win.vista()
    win.engine_box.setCurrentIndex(1)  # motor sem visão, que não encontra nada
    v.input.setText("peça rara xyz")
    v.send()
    wait(v)
    assert v.last_failed is not None
    assert not v.btn_photo.isEnabled() and "não suporta imagens" in v.btn_photo.toolTip()
    win.engine_box.setCurrentIndex(0)  # Claude (com visão)
    assert v.btn_photo.isEnabled()


def test_ui__qt_texts_in_european_portuguese(qapp):
    from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

    from app.ui.theme import _PtPt
    base = QTranslator()
    assert base.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.TranslationsPath))
    tr = _PtPt(base)
    qapp.installTranslator(tr)
    try:
        assert QCoreApplication.translate("QLineEdit", "Delete") == "Eliminar"   # pt_BR diria "Excluir"
        assert QCoreApplication.translate("QPlatformTheme", "Save") == "Guardar"  # pt_BR diria "Salvar"
        assert QCoreApplication.translate("QPlatformTheme", "&Yes") == "&Sim"
        # sem tradução: tem de ficar o texto original, nunca vazio
        assert QCoreApplication.translate("Qualquer", "Texto sem tradução") == "Texto sem tradução"
    finally:
        qapp.removeTranslator(tr)


def test_ui__search_without_engine_uses_local_db_and_sites(win, monkeypatch):
    v = win.vista()
    monkeypatch.setattr(MainWindow, "current_engine", lambda self: None)
    monkeypatch.setattr(MainWindow, "missing_engines", lambda self: "Claude: falta a chave da API")
    v.db.save_reference({"referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt",
                         "descricao": "Tubo pneumático PU 12 mm azul", "validado": 1})
    v.input.setText("tubo pneumático PU 12 mm azul")
    v.send()
    wait(v)
    txt = v.chat.toPlainText()
    assert "Nenhum motor pronto (Claude: falta a chave da API)" in txt and "confirme" in txt
    assert v.t_main.rows[-1]["referencia"] == "PUN-12X2-BL"  # a base local funciona sem chaves
    v.input.setText("XYZ-999 inexistente")
    v.send()
    wait(v)
    assert v.t_main.rows[-1]["referencia"] == "não encontrado"
    assert not v.btn_photo.isEnabled() and "motor com chave" in v.btn_photo.toolTip()


def test_ui__gemini_preset_fills_free_model(qapp):
    from app.infra.config import Config
    from app.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(definicoes(Config()))
    d.o_preset.setCurrentText("Google Gemini (gratuito)")
    assert d.o_url.text().startswith("https://generativelanguage.googleapis.com/")
    assert d.o_model.text() == "gemini-3.8-flash" and d.o_vision.isChecked()
    assert d.o_reserva.text() == "gemini-3.5-flash-lite"
    assert d.o_pin.value() == 0 and d.o_pout.value() == 0
    assert "aistudio.google.com/apikey" in d.o_dica.text() and not d.o_dica.isHidden()
    d.o_preset.setCurrentText("Groq")  # as outras predefinições não mexem no modelo
    assert d.o_model.text() == "gemini-3.8-flash" and d.o_dica.isHidden()
    d.deleteLater()


def test_ui__settings_pages_scroll_and_fit_screen(qapp):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QScrollArea, QTabWidget
    from app.infra.config import Config
    from app.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(definicoes(Config()))
    tabs = d.findChild(QTabWidget)
    assert all(isinstance(tabs.widget(i), QScrollArea) for i in range(tabs.count()))
    assert d.height() <= QGuiApplication.primaryScreen().availableGeometry().height()
    d.deleteLater()


def test_ui__conversa_envia_as_pesquisas(win, monkeypatch):
    v = win.vista()
    enviados = []
    monkeypatch.setattr(v, "search", lambda itens: enviados.append(itens))
    c = v.conversa
    monkeypatch.setattr(c, "motor", None)  # sem motor: as perguntas fixas
    c.recomecar()
    ate_ao_material(c, "Elétrico", "Disjuntor")
    c.chips[OUTRO].click()  # "Outro" nos polos: a caixa de texto responde
    v.input.setText("1P+N")
    v.send()
    assert c.guiao.escolhas["Polos"] == ["1P+N"] and not enviados
    c.chips["16A"].click()
    c.chips["20A"].click()
    c.b_continuar.click()
    while "10" not in c.chips:
        c.chips[NAO_SEI].click()
    c.chips["10"].click()
    c.b_pesquisar.click()
    assert enviados == [[{"descricao": "disjuntor 1P+N 16A", "quantidade": 10.0},
                         {"descricao": "disjuntor 1P+N 20A", "quantidade": 10.0}]]
    ate_ao_material(c, "Elétrico", "Tomada")
    v.input.setText("tomada schuko")  # escrever sem pergunta à espera de texto: pesquisa logo, e recomeça
    v.send()
    assert enviados[-1] == [{"descricao": "tomada schuko", "quantidade": None}]
    assert c.guiao.no_inicio() and "tomada schuko" in c.bolhas()


def esperar_o_motor(c: PainelConversa) -> None:
    for _ in range(500):
        if not c.a_pensar():
            break
        QApplication.processEvents()
        time.sleep(0.005)
    processar(10)


def test_ui__ver_no_google_abre_a_pesquisa_normal_no_navegador(win, monkeypatch):
    abertos = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: abertos.append(bytes(url.toEncoded()).decode()) or True)
    v = win.vista()
    c = v.conversa
    monkeypatch.setattr(c, "motor", None)  # sem motor: as perguntas fixas
    c.recomecar()
    ate_ao_material(c, "Elétrico", "Disjuntor")
    c.chips[OUTRO].click()
    v.input.setText("1P+N")
    v.send()
    c.chips["16A"].click()
    c.chips["20A"].click()
    c.b_continuar.click()
    while "10" not in c.chips:
        c.chips[NAO_SEI].click()
    c.chips["10"].click()
    assert c.b_na_web is not None and c.b_na_web.text() == "Ver no Google" and not abertos
    c.b_na_web.click()
    assert len(abertos) == 1 and abertos[0].startswith("https://www.google.pt/search?")
    q = parse_qs(urlparse(abertos[0]).query)
    assert q["q"] == ["disjuntor 1P+N (16A OR 20A)"] and q["gl"] == ["pt"] and q["hl"] == ["pt-PT"]
    assert any(t.startswith("Abri no navegador a pesquisa no Google: disjuntor 1P+N (16A OR 20A)") for t in c.bolhas())
    # o resumo continua à espera: pode pesquisar nos sites a seguir
    assert c.b_pesquisar is not None and c.b_pesquisar.isVisibleTo(c)
    # sem navegador ligado, o resumo não tem o botão
    sem = PainelConversa()
    sem.chips["Elétrico"].click()
    sem.chips["Tomada"].click()
    while sem.b_pesquisar is None:
        sem.chips[NAO_SEI].click()
    assert sem.b_na_web is None
    sem.deleteLater()


def test_ui__texto_escrito_comeca_as_perguntas_do_motor(win, monkeypatch):
    v = win.vista()
    enviados = []
    monkeypatch.setattr(v, "search", lambda itens: enviados.append(itens))
    c = v.conversa
    c.motor = lambda: (lambda contexto: perguntar(win.current_engine(), prompts, contexto))  # como na aplicação
    v.input.setText("10 x cilindro Festo")
    v.send()
    assert not enviados and c.a_pensar() and c.bolhas()[-1] == "A preparar as perguntas…"
    esperar_o_motor(c)
    assert c.bolhas()[-2:] == ["10 x cilindro Festo", "Que diâmetro?"]
    assert "A preparar as perguntas…" not in c.bolhas()  # sai quando as perguntas chegam
    c.chips["32 mm"].click()
    c.chips["100 mm"].click()  # a marca já se sabia e a quantidade veio escrita: vai para o resumo
    # o diâmetro e o curso vieram das respostas: ficam depois do separador (o pedido inicial obriga, elas afinam)
    assert c.bolhas()[-1] == "Vou pesquisar:\ncilindro pneumático Festo · diâmetro 32 mm curso 100 mm\nQuantidade: 10"
    c.b_pesquisar.click()
    assert enviados == [[{"descricao": "cilindro pneumático Festo · diâmetro 32 mm curso 100 mm", "quantidade": 10.0}]]
    v.input.setText("5SY4116-7")  # um código não precisa de perguntas: pesquisa logo
    v.send()
    assert enviados[-1] == [{"descricao": "5SY4116-7", "quantidade": None}]

# ====================================================================================================================
# EXA
# Fase 3 (C1): pesquisa aberta na Web com a Exa, só nos sites de fabricantes da lista. A Exa e os sites são falsos:
# os testes nunca chamam a Exa.
# ====================================================================================================================
CHAVE_EXA = "exa_chave-de-teste_0123456789"
SITES_EXA = ["festo.com", "smc.eu", "fabricante3.com"]
ENCHER = ("<p>" + "Informação técnica do fabricante, condições de utilização, pressão de funcionamento e "
          "temperatura ambiente indicadas no catálogo. " * 4 + "</p>")


def pagina_fabricante(titulo: str, corpo: str, jsonld: str = "") -> str:
    ld = f'<script type="application/ld+json">{jsonld}</script>' if jsonld else ""
    return f"<html><head><title>{titulo}</title>{ld}</head><body><main>{corpo}{ENCHER}</main></body></html>"


FESTO_QSL = pagina_fabricante(
    "Racor rápido em L QSL-10H | Festo PT",
    "<h1>Racor rápido em L QSL-10H</h1><p>Número de peça 153059. Racor rápido em cotovelo para tubo com diâmetro "
    "exterior 10 mm, rosca G1/4.</p><a href='https://www.festo.com/media/qsl_dados.pdf'>Ficha técnica</a>",
    # o JSON-LD dos fabricantes fala às vezes de outro produto (um acessório): nunca se usa
    '{"@context":"https://schema.org","@type":"Product","name":"Guide pin LCP45-0004 P758 RR-LT","mpn":"LCP45-0004"}')
FESTO_DSBC = pagina_fabricante(
    "Comprar Cilindro padronizado DSBC online | Festo PT",
    "<h1>Cilindro padronizado DSBC</h1><p>Perfil padrão com duas ranhuras de sensor. Diâmetros de 32 a 125 mm. "
    "Exemplo de configuração: DSBC-32-100-PPVA-N3.</p>")
FONTE_F3 = pagina_fabricante(
    "Fonte de alimentação FA-2405 | Fabricante3",
    "<h1>Fonte de alimentação FA-2405</h1><p>Referência FA-2405. Entrada 230 V AC, saída 24 V DC, 5 A.</p>")
FANTASMA = pagina_fabricante("Sensor indutivo XYZ-12345 | Fabricante3",  # o código do título não está no texto
                             "<h1>Sensores indutivos</h1><p>Gama de sensores indutivos M12 e M18.</p>")
FESTO_MODELO = pagina_fabricante(  # num endereço de artigo, um modelo com o curso por preencher
    "Cilindro padronizado DSBC-32- -PPVA-N3 | Festo PT",
    "<h1>Cilindro padronizado DSBC-32- -PPVA-N3</h1><p>Número de peça 1463254. Escolha o curso.</p>")
FESTO_MN1H = pagina_fabricante(
    "Air solenoid valve MN1H-2-3/8-MS | Festo USA",
    "<h1>Air solenoid valve MN1H-2-3/8-MS</h1><p>Part number 161727. Solenoid valve 3/8, 230 V AC.</p>")
# o título diz o material do pedido ("racor cotovelo 10mm"): uma "Válvula" seria outro material e não apareceria (7.6)
SO_JS = "<html><head><title>Racor em L | SMC</title></head><body><div id='app'></div></body></html>"
FESTO_NIPLE = pagina_fabricante(  # o casquilho duplo 3/4 da Festo, com o nome em inglês na página portuguesa
    "Double nipple E-3/4-3/4-MS | Festo PT",
    "<h1>Double nipple E-3/4-3/4-MS</h1><p>Número de peça 15629. Niple duplo com rosca G3/4 nos dois lados, em "
    "latão.</p>")


def _variante(artigo: str, codigo: str) -> str:
    """Um link de variante como na página real da série MN1H da Festo (o código num span, o número de peça a seguir)."""
    return (f'<a href="/pt/pt/a/{artigo}" aria-label="Detalhes do artigo {codigo}"><span class="triad-title">Válvula '
            f'solenoide</span> <span class="triad-order-code" title="{codigo}">{codigo}</span> '
            f'<span class="triad-part-number">{artigo}</span></a>')


SERIE_MN1H = pagina_fabricante(
    "Comprar Válvula solenoide, métrica MN1H online | Festo PT",
    "<h1>Válvula solenoide, métrica MN1H</h1><p>Válvulas de 2/2 vias servopilotadas.</p>"
    + _variante("161725", "MN1H-2-1/4-MS") + _variante("161727", "MN1H-2-3/8-MS")
    + _variante("161734", "MN1H-2-1 1/2-MS") + '<a href="/pt/pt/a/1">Configurar MN1H-2- -MS</a>')
ARTIGO_MN1H_38 = pagina_fabricante(
    "Válvula solenoide MN1H-2-3/8-MS | Festo PT",
    "<h1>Válvula solenoide MN1H-2-3/8-MS</h1><p>Número de peça 161727. Válvula de 2/2 vias, conexão pneumática "
    "G3/8, corpo em latão.</p>")
SERIE_MN2H = pagina_fabricante(
    "Comprar Válvula solenoide, métrica MN2H online | Festo PT",
    "<h1>Válvula solenoide, métrica MN2H</h1>" + _variante("900002", "MN2H-2-3/8-MS"))
ARTIGO_MN2H_NPT = pagina_fabricante(
    "Válvula solenoide MN2H-2-3/8-MS | Festo PT",
    "<h1>Válvula solenoide MN2H-2-3/8-MS</h1><p>Número de peça 900002. Válvula de 2/2 vias, conexão 3/8 NPT, "
    "corpo em latão.</p>")
URL_MN1H = "https://www.festo.com/pt/pt/p/valvula-solenoide-metrica-id_MS_MN1H"
URL_MN2H = "https://www.festo.com/pt/pt/p/valvula-solenoide-metrica-id_MS_MN2H"


def fake_fabricantes(log: list | None = None, atraso: float = 0.0) -> httpx.MockTransport:
    """Sites de fabricantes falsos. log: endereços pedidos (o robots.txt não conta)."""
    paginas = {
        "/pt/pt/a/153059": FESTO_QSL, "/es/es/a/153059": FESTO_QSL,
        "/pt/pt/p/cilindro-padronizado-id_DSBC": FESTO_DSBC,
        "/pt/pt/a/1463254": FESTO_MODELO, "/us/en/a/161727": FESTO_MN1H, "/pt/pt/a/15629": FESTO_NIPLE,
        "/pt-pt/produtos/valvula-js": SO_JS,
        "/produto/fa-2405": FONTE_F3, "/produto/fantasma": FANTASMA,
        "/pt/pt/p/valvula-solenoide-metrica-id_MS_MN1H": SERIE_MN1H, "/pt/pt/a/161727": ARTIGO_MN1H_38,
        "/pt/pt/p/valvula-solenoide-metrica-id_MS_MN2H": SERIE_MN2H, "/pt/pt/a/900002": ARTIGO_MN2H_NPT,
        **{f"/produto/p{i}": pagina_fabricante(f"Produto {i} | Fabricante3", "<h1>Produto</h1>") for i in range(1, 9)},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url, host, path = str(request.url), request.url.host, request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /privado\n")
        if log is not None:
            log.append(url)
        if host == "ftp.festo.com":
            raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")
        if path.endswith(".pdf"):
            return httpx.Response(500, text="o PDF não se descarrega na pesquisa")
        if path == "/pt/pt/a/999999":
            return httpx.Response(403, text="recusado")
        if atraso:
            time.sleep(atraso)
        if path in paginas:
            return httpx.Response(200, text=paginas[path], headers={"content-type": "text/html"})
        return httpx.Response(404, text="nada")
    return httpx.MockTransport(handler)


def fake_exa(respostas, pedidos: list | None = None, atraso: float = 0.0) -> httpx.MockTransport:
    """A Exa falsa. respostas: uma lista por pesquisa (a 1.ª, a 2.ª...) de endereços, um código HTTP, ou uma exceção.
    pedidos: recebe (corpo, cabeçalhos) de cada pesquisa."""
    fila = list(respostas)

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.exa.ai/search"
        if pedidos is not None:
            pedidos.append((json.loads(request.content), dict(request.headers)))
        if atraso:
            time.sleep(atraso)
        r = fila.pop(0) if fila else []
        if isinstance(r, Exception):
            raise r
        if isinstance(r, int):
            return httpx.Response(r, json={"error": "simulado"})
        return httpx.Response(200, json={"results": [{"url": u, "title": f"Página {i}"} for i, u in enumerate(r)]})
    return httpx.MockTransport(handler)


@pytest.fixture
def chave_exa(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", CHAVE_EXA)


class Relogio:
    def __init__(self, t: float = 1_800_000_000.0):  # 15/01/2027
        self.t = t

    def __call__(self) -> float:
        return self.t


def com_exa(store, project, respostas=(), pedidos=None, log=None, ativo=True, uso=None, atraso_exa=0.0,
            atraso_paginas=0.0, limite=1000, tmp=None):
    """Um Searcher com a pesquisa na Web ligada, a Exa falsa e os fabricantes falsos."""
    cfg = make_cfg()
    cfg.exa.ativo, cfg.exa.sites, cfg.exa.limite_mensal = ativo, list(SITES_EXA), limite
    sites = fake_fabricantes(log, atraso_paginas)
    lig = replace(ligacoes(), descoberta=Exa(fake_exa(respostas, pedidos, atraso_exa)),
                  uso_descoberta=uso or UsoExa(tmp), novo_leitor=lambda c: WebSearcher(c, transport=sites))
    return Searcher(cfg, store, project.id, lig, web=WebSearcher(cfg, transport=fake_site_transport()))


def sem_resposta(pedido: str) -> ItemResult:
    """O que as lojas deram: nada."""
    return ItemResult(pedido=pedido, quantidade=None, resultados=[not_found(pedido, None, "Sem resultados.")])


def linha(pedido: str, confianca: str, ref: str = "PUN-12X2-BL") -> dict:
    return {**not_found(pedido), "referencia": ref, "confianca": confianca, "origem": "web"}


FESTO_PT = "https://www.festo.com/pt/pt/a/153059"
FESTO_ES = "https://www.festo.com/es/es/a/153059"
DSBC = "https://www.festo.com/pt/pt/p/cilindro-padronizado-id_DSBC"


# ------------------------------------------------------------------ desligada, configuração e quando se chama
def test_exa__configuracao_desligada_por_omissao(tmp_path):
    c = Config()
    assert (c.exa.ativo, c.exa.sites, c.exa.limite_mensal) == (
        False, ["festo.com", "smc.eu", "siemens.com", "telemecaniquesensors.com"], 1000)
    real = Config.load()
    assert real.exa.ativo is False and real.exa.limite_mensal == 1000
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"exa": {"ativo": True, "sites": ["https://www.Festo.com/pt", "festo.com", "smc.eu"],
                                     "limite_mensal": "500"}}), encoding="utf-8")
    c = Config.load(p)
    assert (c.exa.ativo, c.exa.sites, c.exa.limite_mensal) == (True, ["festo.com", "smc.eu"], 500)
    c.save(p)
    assert Config.load(p).exa == c.exa and CHAVE_EXA not in p.read_text(encoding="utf-8")
    p.write_text(json.dumps({"exa": {"ativo": "sim", "limite_mensal": "muitas"}}), encoding="utf-8")
    c = Config.load(p)  # só true liga; um limite que não é um número fica o de omissão
    assert c.exa.ativo is False and c.exa.limite_mensal == 1000 and len(c.exa.sites) == 4


def test_exa__desligada_nao_chama_nem_mostra_botao(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos, ativo=False)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert pedidos == [] and res.web == {} and "exa" not in res.processo
    r = s.procurar_na_web("racor cotovelo 10mm")
    assert pedidos == [] and r.avisos == [DESLIGADA] and r.resultados == []


@pytest.mark.parametrize("niveis, esperado", [
    ([NAO_ENCONTRADO], CHAMAR), (["alternativa", OPCAO], CHAMAR), ([A_CONFIRMAR, "alternativa"], BOTAO),
    (["provável", A_CONFIRMAR], NAO), (["exato"], NAO), ([MUITO_PARECIDO, NAO_SERVE], CHAMAR), ([IGUAL], NAO)])
def test_exa__quando_se_chama(niveis, esperado):
    """Pára no primeiro Igual; as opções (não comparadas) não contam (regras 6.1, 4.12)."""
    assert quando_chamar([{**linha("x", n), "opcao": n == OPCAO} for n in niveis]) == esperado


@pytest.mark.parametrize("nivel, botao", [("exato", None), ("provável", None), (A_CONFIRMAR, PROCURAR_TAMBEM)])
def test_exa__com_resposta_das_lojas_nao_se_gasta_nenhuma(store, project, chave_exa, nivel, botao):
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    res = ItemResult("racor cotovelo 10mm", None, resultados=[linha("racor cotovelo 10mm", nivel)])
    s._na_web(res)
    assert pedidos == [] and res.web.get("botao") == botao and len(res.resultados) == 1
    if botao:  # "Procurar em MRO": só com o clique, e conta para o limite
        assert res.web["mensagem"] == mensagem_a_confirmar() and "gasta até 3 pesquisas" in res.web["mensagem"]
        r = s.procurar_na_web(res.pedido, None, {norm_ref("PUN-12X2-BL")})
        assert len(pedidos) == 1 and r.resultados[0]["referencia"] == "QSL-10H"
        assert r.web["contador"] == "Exa: 1 de 1000 este mês, neste computador."


def test_exa__sem_sites_na_lista_nao_chama(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    s.cfg.exa.sites = []
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert pedidos == [] and any("não há sites na lista" in a for a in res.avisos)


# ------------------------------------------------------------------ pedido vago
def test_exa__pedido_vago_diz_o_que_falta_e_nao_gasta(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    res = sem_resposta("racor 12mm")
    s._na_web(res)
    assert pedidos == [] and res.resultados[0]["confianca"] == NAO_ENCONTRADO
    assert res.web == {"botao": PESQUISAR_NA_MESMA, "mensagem": "Pesquisa na Web não feita: falta indicar a forma (reto, "
                       "cotovelo, T). Convém indicar a rosca (ex.: G1/4). Não se gastou nenhuma pesquisa."}
    r = s.procurar_na_web("racor 12mm")  # "Procurar em MRO"
    assert len(pedidos) == 1 and r.resultados


@pytest.mark.parametrize("pedido, falta", [
    ("racor 12mm", "a forma"), ("racor cotovelo", "a medida do tubo"), ("racor cotovelo 10mm", None),
    ("racor reto G1/4", None),
    ("fonte de alimentação 230V", "a tensão de saída"), ("fonte 24V DC", "a corrente ou a potência"),
    ("fonte 24V 5A", None), ("fonte 24 V DC 120 W", None),
    ("eletroválvula 5/2", "a tensão da bobina"), ("eletroválvula 24V DC", "a rosca (ex.: G1/4) ou as vias"),
    ("eletroválvula 24V DC G1/4", None), ("electroválvula 230V 5/2", None),
    ("tubo pneumático", "o diâmetro exterior"), ("tubo PU 8mm", None),
    ("sensor M12 PNP", "o tipo"), ("sensor indutivo", None),
    ("cilindro pneumático", "o diâmetro"), ("cilindro 32x100", None), ("cilindro diâmetro 32 curso 100", None),
    ("interruptor inversor", "aparelhagem de parede"), ("interruptor inversor de escada", None),
    ("comutador inversor rede gerador 40A", None),
    ("disjuntor 16A", None),  # material sem mínimos: nunca bloqueia
])
def test_exa__minimos_de_cada_material(pedido, falta):
    f = o_que_falta(pedido)
    faltas = " ".join(f.falta) if f else ""
    assert (falta in faltas) if falta else faltas == ""


@pytest.mark.parametrize("pedido", ["racor QSL-10H", "racor QS", "cilindro DSBC", "fonte 6EP1336-3BA10"])
def test_exa__codigo_ou_serie_nunca_bloqueia(pedido):
    assert o_que_falta(pedido) is None


# ------------------------------------------------------------------ o que vai para a Exa
def test_exa__para_a_exa_vai_so_o_material(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    s._na_web(sem_resposta("racor cotovelo 10mm"))
    corpo, cabecalhos = pedidos[0]
    assert corpo == {"query": "racor cotovelo 10mm", "includeDomains": SITES_EXA, "numResults": 10, "userLocation": "PT"}
    assert cabecalhos["x-api-key"] == CHAVE_EXA
    assert project.nome not in json.dumps(corpo, ensure_ascii=False)


def test_exa__a_chave_nunca_aparece(store, project, chave_exa, caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    s = com_exa(store, project, [401, [FESTO_PT]], tmp=tmp_path / "exa")
    feitas = []
    for pedido in ("racor cotovelo 10mm", "racor cotovelo 12mm"):
        res = sem_resposta(pedido)
        s._na_web(res)
        feitas.append([res.avisos, res.processo, res.resultados, res.web])
    tudo = caplog.text + json.dumps(feitas, ensure_ascii=False, default=str)
    tudo += "".join(f.read_text(encoding="utf-8") for f in (tmp_path / "exa").glob("*"))
    assert "a chave foi recusada (HTTP 401)" in tudo and CHAVE_EXA not in tudo


# ------------------------------------------------------------------ páginas de fabricantes
def test_exa__a_referencia_esta_escrita_na_pagina_e_diz_de_onde_veio(store, project, chave_exa):
    log, pedidos = [], []
    s = com_exa(store, project, [[FESTO_ES, FESTO_PT, "https://www.festo.com/media/catalogo.pdf"]], pedidos, log)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    [r] = res.resultados  # o "não encontrado" das lojas deixou de o ser
    assert (r["referencia"], r["marca"], r["fornecedor"], r["origem"], r["link"]) == (
        "QSL-10H", "Festo", "Exa · festo.com", "exa", FESTO_PT)
    assert r["confianca"] == IGUAL and "encontrada pela Exa" in r["duvida"]
    assert r["datasheet"] == "https://www.festo.com/media/qsl_dados.pdf"
    assert "LCP45" not in json.dumps(res.resultados)  # o JSON-LD de outro produto não conta
    # a página em português primeiro; deu Igual, por isso não se abriu mais nenhuma (a espanhola é a mesma)
    assert log == [FESTO_PT] and len(pedidos) == 1
    assert any("Parou aqui" in x for x in res.processo["exa"])


@pytest.mark.parametrize("nome, texto, url, ref", [
    ("Racor rápido em L QSL-10H", "QSL-10H para tubo 10 mm", "", "QSL-10H"),
    ("Racor rápido QS-12", "Racor QS-12, peça 153035", "", "QS-12"),
    ("Cilindro normalizado ISO 15552", "Cilindro ISO 15552 com amortecimento", "", None),
    ("Sensor indutivo XYZ-12345", "Gama de sensores indutivos", "", None),  # o código do nome não está no texto
    ("", "SITOP 6EP1336-3BA10 fonte 24 V",
     "https://mall.industry.siemens.com/goos/mmpdata.ashx?MLFB1=6EP1336-3BA10&lang=pt", "6EP1336-3BA10"),
    ("Capacitive sensor", "XT218A1PCM12 capacitive",
     "https://telemecaniquesensors.com/global/en/product/reference/XT218A1PCM12", "XT218A1PCM12"),
    ("Racor", "sem código nenhum", "https://www.festo.com/pt/pt/a/153059", None),
])
def test_exa__referencia_so_se_estiver_escrita_na_pagina(nome, texto, url, ref):
    assert (referencia_na_pagina(nome, texto) or (referencia_no_endereco(url, texto) if url else None)) == ref


@pytest.mark.parametrize("url, tipo, marca", [
    ("https://www.festo.com/pt/pt/a/153059", ARTIGO, "Festo"),
    ("https://www.festo.com/pt/pt/p/cilindro-padronizado-id_DSBC", SERIE, "Festo"),
    ("https://www.festo.com/pt/pt/c/produtos/tubos-id_pim314", CATEGORIA, "Festo"),
    ("https://www.smc.eu/es-es/productos/codo-articulado-l%7E30173%7Ecfg", SERIE, "SMC"),
    ("https://www.smc.eu/es-es/productos/racores%7E21033%7Enav", CATEGORIA, "SMC"),
    ("https://telemecaniquesensors.com/global/en/product/reference/XT218A1PCM12", ARTIGO, "Telemecanique Sensors"),
    ("https://media.festo.com/media/2923_documentation.pdf", "", "Festo"),
    ("https://outro.com/p/x-id_y", "", None),
])
def test_exa__tipo_de_pagina_pelo_endereco(url, tipo, marca):
    assert (tipo_de_pagina(url), marca_do_site(url)) == (tipo, marca)


@pytest.mark.parametrize("nome, marca, serie", [
    ("Cilindro padronizado DSBC", "Festo", "DSBC"), ("On/off valve MS4-EE", "Festo", "MS4-EE"),
    ("Codo articulado - L", "SMC", None), ("Cilindro ISO DSBG", "Festo", "DSBG"), ("Racor FESTO", "Festo", None)])
def test_exa__nome_da_serie(nome, marca, serie):
    assert serie_no_nome(nome, marca) == serie


def test_exa__pagina_de_serie_e_opcao_sem_referencia(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[DSBC], [FESTO_PT]], pedidos)
    res = sem_resposta("cilindro diâmetro 32 curso 100")
    s._na_web(res)
    [r] = res.resultados
    assert (r["confianca"], r["referencia"], r["duvida"], r["descricao"]) == (
        FALTA_CONFIRMAR, "", SERIE_ESCOLHA, "Cilindro padronizado DSBC") and r["opcao"]  # regra 4.5
    assert not can_validate(r) and "DSBC-32-100-PPVA-N3" not in json.dumps(res.resultados)  # nunca se monta o código
    assert len(pedidos) == 2 and res.n_opcoes == 1  # a série não é uma linha comparada: pesquisa-se em inglês (7.10)


@pytest.mark.parametrize("url, motivo", [
    ("https://www.smc.eu/pt-pt/produtos/valvula-js", "o site só mostra o conteúdo com JavaScript"),
    ("https://www.smc.eu/privado/valvula", "robots.txt"),
    ("https://www.festo.com/pt/pt/a/999999", "HTTP 403"),
    ("https://ftp.festo.com/public/qsl.html", "certificado de segurança"),
])
def test_exa__pagina_que_nao_se_le_fica_so_com_o_link(store, project, chave_exa, url, motivo):
    log = []
    s = com_exa(store, project, [[url], []], log=log)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    [r] = res.resultados
    assert (r["confianca"], r["referencia"], r["link"], r["origem"]) == (FALTA_CONFIRMAR, "", url, "exa") and r["opcao"]
    assert not can_validate(r)
    assert motivo in r["duvida"] and any(motivo in a and "só com o link" in a for a in res.avisos)
    assert "/privado/" not in " ".join(log)  # o robots.txt não deixa: nem se pede


def test_exa__pdf_nao_aparece_nem_se_descarrega(store, project, chave_exa):
    """Um PDF (catálogo, folheto, ficha técnica) não é a página de um produto: não aparece na tabela, não se pede e não
    gasta uma das exa_paginas; fica no Porquê? (regras 7.6, 7.2). Antes aparecia só com o link."""
    from app.dominio.descoberta_web import DOCUMENTO_PDF
    log = []
    pdf = "https://www.festo.com/media/catalogo.pdf"
    paginas = [f"https://fabricante3.com/produto/p{i}" for i in range(1, 7)]
    s = com_exa(store, project, [[pdf, *paginas], []], log=log)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert pdf not in log and pdf not in [r["link"] for r in res.resultados]
    assert log == paginas[:5] and len(res.resultados) == 5  # as 5 páginas abertas são todas de produtos
    assert any(x.startswith(pdf) and DOCUMENTO_PDF in x for x in res.processo["exa"])


def test_exa__codigo_no_titulo_que_nao_esta_no_texto_nao_conta(store, project, chave_exa):
    s = com_exa(store, project, [["https://fabricante3.com/produto/fantasma"], []])
    res = sem_resposta("sensor indutivo M12")
    s._na_web(res)
    [r] = res.resultados
    assert (r["confianca"], r["referencia"]) == (FALTA_CONFIRMAR, "") and "não mostra uma referência" in r["duvida"]


def test_exa__no_maximo_5_paginas_por_pesquisa(store, project, chave_exa):
    """No máximo exa_paginas (5) páginas abertas por pesquisa (regra 7.2)."""
    log = []
    s = com_exa(store, project, [[f"https://fabricante3.com/produto/p{i}" for i in range(1, 8)], []], log=log)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert log == [f"https://fabricante3.com/produto/p{i}" for i in range(1, 6)] and len(res.resultados) == 5


def test_exa__referencias_ja_nas_lojas_ou_rejeitadas_nao_se_repetem(store, project, chave_exa):
    s = com_exa(store, project, [[FESTO_PT], []])
    res = ItemResult("racor cotovelo 10mm", None, resultados=[linha("racor cotovelo 10mm", "alternativa", "QSL-10H")])
    s._na_web(res)
    assert [r["origem"] for r in res.resultados if r["referencia"] == "QSL-10H"] == ["web"]
    assert any("já está nos resultados" in x for x in res.processo["exa"])
    store.db(project.id).reject({**linha("racor cotovelo 10mm", "provável", "QSL-10H"), "fornecedor": "Exa · festo.com"})
    res = sem_resposta("racor cotovelo 10mm")
    com_exa(store, project, [[FESTO_PT], []])._na_web(res)
    assert "QSL-10H" not in [r["referencia"] for r in res.resultados]


def test_exa__pagina_sem_referencia_rejeita_se_pelo_link(store, project, chave_exa):
    """Uma opção sem código (página que não se leu) também se rejeita: fica marcada pelo link e não volta."""
    url = "https://www.festo.com/pt/pt/a/999999"
    res = sem_resposta("racor cotovelo 10mm")
    com_exa(store, project, [[url], []])._na_web(res)
    [r] = res.resultados
    assert not can_validate(r) and can_reject(r)
    reject(store.db(project.id), r)
    res = sem_resposta("racor cotovelo 10mm")
    com_exa(store, project, [[url], []])._na_web(res)
    assert url not in [x.get("link") for x in res.resultados]
    assert any("rejeitada neste projeto" in x for x in res.processo["exa"])


def test_exa__ficha_tecnica_do_fabricante_confirma_medidas(store, project, chave_exa):
    ficha = "https://www.festo.com/media/qsl_dados.pdf"
    cache_fichas.guardar_ficha(ficha, ["QSL-10H Racor. Pressão de funcionamento 10 bar. Tubo 10 mm."])
    s = com_exa(store, project, [[FESTO_PT]])
    res = sem_resposta("racor cotovelo 10mm 10 bar")  # a página não diz a pressão; a ficha diz
    s._na_web(res)
    r = res.resultados[0]
    assert r["referencia"] == "QSL-10H" and r["confianca"] == IGUAL
    # pela medida, não pela posição: depois dela vem a linha da forma ("cotovelo", que a página diz "em L")
    pressao = next(m for m in r["medidas"] if m[0] == "pressão")
    assert pressao[1] == "10 bar" and pressao[3] == CONFERE
    assert "ficha técnica" in pressao[2] and "QSL-10H: ficha técnica lida" in res.processo["fichas"][0]


def test_exa__nada_entra_nas_validadas_sem_guardar(store, project, chave_exa):
    s = com_exa(store, project, [[FESTO_PT]])
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    db = store.db(project.id)
    assert db.references() == []
    validate(db, res.resultados[0])
    assert [r["referencia"] for r in db.references()] == ["QSL-10H"]


# ------------------------------------------------------------------ línguas
def test_exa__em_ingles_so_se_o_portugues_nao_der_nada(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[], [FESTO_PT]], pedidos)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert [p[0]["query"] for p in pedidos] == ["racor cotovelo 10mm", "fitting elbow 10mm"]
    assert res.resultados[0]["referencia"] == "QSL-10H"


def test_exa__no_maximo_3_pesquisas_por_pedido(store, project, chave_exa):
    """No máximo exa_pesquisas (3) por pedido, contando a em inglês: os fabricantes em português e em inglês e, por fim,
    as lojas (regra 7.2)."""
    pedidos = []
    s = com_exa(store, project, [[], [], [], [FESTO_PT]], pedidos)
    s.cfg.exa.sites = [*SITES_EXA, "pt.rs-online.com"]
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert [p[0]["query"] for p in pedidos] == ["racor cotovelo 10mm", "fitting elbow 10mm", "racor cotovelo 10mm"]
    assert pedidos[-1][0]["includeDomains"] == ["pt.rs-online.com"]
    assert res.resultados[0]["confianca"] == NAO_ENCONTRADO
    assert "Exa: não encontrou nos sites da lista páginas que sirvam para este pedido." in res.avisos


def test_exa__ordem_site_da_marca_fabricantes_e_lojas(store, project, chave_exa, monkeypatch):
    """A ordem das pesquisas na Exa: a) a marca que o pedido diz, só no site dela (a ligação está no regras.toml); b) os
    outros fabricantes; c) por fim, as lojas. Sem marca com site na lista (Telemecanique num contactor é Schneider
    Electric, 3.22), começa nos fabricantes. A em inglês só ocupa uma pesquisa que sobre, antes das lojas. As lojas da
    lista (pt.rs-online.com) estão no regras.toml; os outros sites são de fabricantes (regras 7.1, 7.2)."""
    sites = [*SITES_EXA, "pt.rs-online.com"]
    assert [(p.passo, p.lingua, p.sites) for p in passos_da_exa("racor Festo 8mm", sites, "fitting festo 8mm")] == [
        ("a", "português", ("festo.com",)), ("b", "português", ("smc.eu", "fabricante3.com")),
        ("c", "português", ("pt.rs-online.com",))]  # as 3 já se gastam: o inglês não tira o lugar à loja
    assert [(p.passo, p.lingua, p.texto) for p in passos_da_exa("racor cotovelo 10mm", sites, "fitting elbow 10mm")] == [
        ("b", "português", "racor cotovelo 10mm"), ("b", "inglês", "fitting elbow 10mm"),
        ("c", "português", "racor cotovelo 10mm")]
    assert [p.passo for p in passos_da_exa("racor Festo 8mm", ["festo.com", "pt.rs-online.com"], "fitting festo 8mm")] \
        == ["a", "a", "c"]  # sem outros fabricantes, o inglês fica no site da marca
    tele = ["telemecaniquesensors.com", "smc.eu"]
    assert [p.sites for p in passos_da_exa("sensor indutivo Telemecanique M12", tele)] == [
        ("telemecaniquesensors.com",), ("smc.eu",)]
    assert [p.sites for p in passos_da_exa("contactor Telemecanique 9A", tele)] == [tuple(tele)]
    # a ligação entre a marca e o site vem do regras.toml
    with monkeypatch.context() as m:
        m.setattr(parametros, "_atual", replace(parametros.atual(), exa_marcas={"festo": "smc.eu"}))
        assert passos_da_exa("racor Festo 8mm", sites)[0].sites == ("smc.eu",)
    texto = (RAIZ / "regras.toml").read_text(encoding="utf-8")
    with pytest.raises(regras_mod.RegrasInvalidas, match="exa.marcas"):
        regras_mod.interpretar(texto.replace('festo = "festo.com"', "festo = 3"))
    # na pesquisa: cada uma só nos sites do seu passo (um link de outro site não se abre), e no máximo 3
    pedidos, log = [], []
    s = com_exa(store, project, [[DSBC], [FESTO_PT], [], [FESTO_PT]], pedidos, log)
    s.cfg.exa.sites = sites
    res = sem_resposta("cilindro pneumático Festo, diâmetro 32, curso 100")
    s._na_web(res)
    assert [p[0]["includeDomains"] for p in pedidos] == [["festo.com"], ["smc.eu", "fabricante3.com"],
                                                         ["pt.rs-online.com"]]
    assert DSBC in log and FESTO_PT not in log
    assert any(x.startswith("Pesquisa c) nas lojas, em português") for x in res.processo["exa"])


def test_exa__so_poupa_a_seguinte_uma_linha_comparada(store, project, chave_exa, tmp_path):
    """Uma pesquisa só poupa a seguinte se deu uma linha comparada: Igual, Muito parecido ou Falta confirmar com o
    código. Uma série, um PDF, uma página ou uma variante que não se leu e um código só no título não contam, nem um
    Não serve (regra 7.10)."""
    base = {"referencia": "MN1H-2-3/8-MS", "confianca": FALTA_CONFIRMAR}
    assert linha_comparada(base) and linha_comparada({**base, "confianca": IGUAL})
    assert linha_comparada({**base, "confianca": MUITO_PARECIDO})
    assert not linha_comparada({**base, "referencia": ""})  # série, PDF, página que não se leu: só o link
    assert not linha_comparada({**base, "opcao": True})  # variante não lida, código no título: não se comparou
    assert not linha_comparada({**base, "confianca": NAO_SERVE, "excluido": True})
    # Falta confirmar com o código (outro código que o pedido): não se faz a seguinte
    pedidos = []
    s = com_exa(store, project, [["https://www.festo.com/us/en/a/161727"], [FESTO_PT]], pedidos)
    res = sem_resposta("Festo MNH1H-2-3/8-MS")
    s._na_web(res)
    assert len(pedidos) == 1 and res.resultados[0]["confianca"] == FALTA_CONFIRMAR
    assert any("não feita, porque a anterior já deu uma linha comparada (MN1H-2-3/8-MS, Falta confirmar)" in x
               for x in res.processo["exa"])
    # uma série sem variantes, e uma variante que deu Não serve (a página do artigo diz 3/8 NPT): faz-se a seguinte
    for respostas, pedido, feitas in (([[DSBC], []], "cilindro diâmetro 32 curso 100", 2),
                                      ([[URL_MN2H]], "eletroválvula Festo 2/2 vias G3/8 latão", 3)):
        pedidos = []
        res = com_exa(store, project, respostas, pedidos, tmp=tmp_path / str(feitas)).procurar_na_web(pedido)
        assert len(pedidos) == feitas, pedido
        assert any(x.startswith("A pesquisa anterior não deu nenhuma linha comparada") for x in res.processo["exa"])
    # um código só no título de uma página que não se leu (HTTP 403) também não conta
    s = com_exa_titulos(store, project, [("https://www.festo.com/pt/pt/a/999999", "QSL-10H - Racor rápido em L | Festo PT")],
                        tmp=tmp_path / "titulo")
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert res.resultados[0]["referencia"] == "QSL-10H" and s.lig.uso_descoberta.usadas() == 2


@pytest.mark.parametrize("url, lingua", [
    ("https://www.festo.com/pt/pt/a/153059", "pt"), ("https://www.festo.com/us/en/a/529537", "en"),
    ("https://www.festo.com/ar/es/a/190658", "es"), ("https://www.smc.eu/pt-pt/produtos/x~1~cfg", "pt"),
    ("https://telemecaniquesensors.com/global/en/product/reference/XT218A1PCM12", "en"),
    ("https://mall.industry.siemens.com/goos/mmpdata.ashx?MLFB1=6EP1336-3BA10&lang=pt", "pt"),
    ("https://ftp.festo.com/public/DSBG_EN.PDF", "en"), ("https://media.festo.com/media/2923_documentation.pdf", ""),
])
def test_exa__lingua_da_pagina_pelo_endereco(url, lingua):
    assert lingua_do_link(url) == lingua


def test_exa__portugues_e_ingles_primeiro_e_o_mesmo_artigo_uma_vez():
    links = [LinkWeb(u) for u in ("https://www.festo.com/ar/es/a/1", "https://media.festo.com/x.pdf",
                                  "https://www.festo.com/us/en/a/2", "https://www.festo.com/pt/pt/a/2",
                                  "https://www.festo.com/pt/pt/a/1")]
    assert [x.url for x in ordenar_links(links)] == [
        "https://www.festo.com/pt/pt/a/2", "https://www.festo.com/pt/pt/a/1", "https://media.festo.com/x.pdf"]


@pytest.mark.parametrize("pedido, ingles", [
    ("cilindro pneumático Festo, diâmetro 32, curso 100", "pneumatic cylinder festo, diameter 32, stroke 100"),
    ("racor cotovelo 10mm", "fitting elbow 10mm"),
    ("fonte de alimentação 24V DC 5A", "power supply 24v dc 5a"),
    ("racor reto 8mm com 5 A", "fitting straight 8mm with 5 a"),  # o "a" fica: pode ser ampere
    ("QSL-10H", None),  # nada a traduzir: não se gasta outra pesquisa
])
def test_exa__pedido_em_ingles(pedido, ingles):
    assert em_ingles(pedido) == ingles


# ------------------------------------------------------------------ guardadas 7 dias e limite do mês
def test_exa__pesquisa_igual_nao_se_paga_durante_7_dias(store, project, chave_exa, tmp_path):
    relogio = Relogio()
    uso = UsoExa(tmp_path / "exa", relogio)
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT], [FESTO_PT]], pedidos, uso=uso)
    for dias in (0, 6):
        relogio.t += dias * 86400
        res = sem_resposta("racor cotovelo 10mm")
        s._na_web(res)
        assert res.resultados[0]["referencia"] == "QSL-10H"
    assert len(pedidos) == 1 and uso.usadas() == 1
    assert any("não se pagou outra vez" in x for x in res.processo["exa"])
    relogio.t += 2 * 86400  # 8 dias depois da primeira
    s._na_web(sem_resposta("racor cotovelo 10mm"))
    assert len(pedidos) == 2 and uso.usadas() == 2


def test_exa__limite_do_mes_neste_computador(store, project, chave_exa, tmp_path):
    relogio = Relogio()
    uso = UsoExa(tmp_path / "exa", relogio)
    (tmp_path / "exa").mkdir()
    (tmp_path / "exa" / "uso.json").write_text("estragado", encoding="utf-8")
    assert uso.usadas() == 0  # um ficheiro estragado não impede a pesquisa
    uso.contar()
    uso.contar()
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos, uso=uso, limite=2)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert pedidos == [] and res.resultados[0]["confianca"] == NAO_ENCONTRADO
    assert "Exa: chegou ao limite do mês (2 de 2, neste computador). A pesquisa continuou sem a Exa." in res.avisos
    assert res.web["contador"] == contador_texto(2, 2) == "Exa: 2 de 2 este mês, neste computador."
    relogio.t += 31 * 86400  # no mês seguinte conta-se de novo
    assert uso.usadas() == 0
    s._na_web(sem_resposta("racor cotovelo 10mm"))
    assert len(pedidos) == 1 and uso.usadas() == 1


# ------------------------------------------------------------------ falhas
@pytest.mark.parametrize("resposta, motivo, contou", [
    (401, "a chave foi recusada (HTTP 401)", False),
    (402, "sem créditos (HTTP 402)", False),
    (httpx.ConnectError("sem rede"), "sem ligação", False),
    (httpx.ReadTimeout("lenta"), "não respondeu em 8 s", True),  # chegou à Exa: pode ter sido cobrada
])
def test_exa__falhas_avisam_e_a_pesquisa_continua(store, project, chave_exa, resposta, motivo, contou):
    pedidos = []
    s = com_exa(store, project, [resposta, [FESTO_PT]], pedidos)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert len(pedidos) == 1  # a segunda falhava da mesma forma
    assert res.resultados[0]["confianca"] == NAO_ENCONTRADO  # fica o que as lojas deram
    assert [a for a in res.avisos if a.startswith("Exa: ") and motivo in a and "continuou sem a Exa" in a]
    assert s.lig.uso_descoberta.usadas() == (1 if contou else 0)


def test_exa__sem_chave_nao_chama(store, project):
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    res = sem_resposta("racor cotovelo 10mm")
    s._na_web(res)
    assert pedidos == [] and "Exa: falta a chave (variável EXA_API_KEY). A pesquisa continuou sem a Exa." in res.avisos


def test_exa__mais_de_8_s_nao_se_espera(store, project, chave_exa, monkeypatch):
    valores(monkeypatch, exa_espera_s=0.2)
    s = com_exa(store, project, [[FESTO_PT]], atraso_exa=1.5)
    res = sem_resposta("racor cotovelo 10mm")
    t0 = time.perf_counter()
    s._na_web(res)
    assert time.perf_counter() - t0 < 1.2
    assert any("não respondeu em 0.2 s" in a for a in res.avisos) and res.resultados[0]["confianca"] == NAO_ENCONTRADO


def test_exa__no_maximo_20_s_por_pedido(store, project, chave_exa, monkeypatch):
    valores(monkeypatch, exa_tempo_s=1.5)
    log = []
    s = com_exa(store, project, [[f"https://fabricante3.com/produto/p{i}" for i in range(1, 5)]], log=log,
                atraso_paginas=0.6)
    res = sem_resposta("racor cotovelo 10mm")
    t0 = time.perf_counter()
    s._na_web(res)
    assert time.perf_counter() - t0 < 3 and len(log) < 4
    assert any("passaram 1.5 s" in a for a in res.avisos)


# ------------------------------------------------------------------ interface
def test_exa__tabela_linhas_da_web(qapp):
    t = ResultsTable()
    da_web = {**linha("racor cotovelo 10mm", OPCAO, ""), "origem": "exa", "link": DSBC, "duvida": SERIE_ESCOLHA}
    da_loja = {**linha("racor cotovelo 10mm", OPCAO, ""), "origem": "catalogo", "link": "https://www.fornecedor1.pt/p/x"}
    t.add_results([da_web, da_loja])
    assert t._por_ler(t.rows) == [da_loja]  # numa página de fabricante não se "lê a referência na loja"
    assert t.table.item(0, C_REFERENCIA).toolTip() == SERIE_ESCOLHA
    assert t.table.item(0, 0).toolTip() == SO_REJEITAR  # sem referência não se guarda: a caixa só serve para Rejeitar
    t.remover([da_web])
    assert t.rows == [da_loja] and t.table.rowCount() == 1


def test_exa__botoes_na_janela(win, store, chave_exa, tmp_path, monkeypatch):
    v = win.vista()
    v.cfg.exa.ativo, v.cfg.exa.sites = True, list(SITES_EXA)
    pedidos = []
    sites = fake_fabricantes()

    def searcher(self, wk):
        lig = replace(ligacoes(), descoberta=Exa(fake_exa([[FESTO_PT]], pedidos)), uso_descoberta=UsoExa(tmp_path / "exa"),
                      novo_leitor=lambda c: WebSearcher(c, transport=sites))
        return Searcher(self.cfg, self.store, self.project.id, lig, web=WebSearcher(self.cfg, transport=fake_site_transport()),
                        progress=wk.progress.emit)
    monkeypatch.setattr(ProjectView, "_searcher", searcher)
    for pedido in ("racor 12mm", "racor 14mm"):
        res = sem_resposta(pedido)
        res.web = {"botao": PESQUISAR_NA_MESMA, "mensagem": f"{pedido}: falta indicar a forma."}
        v._show_item([res])
    assert not v.barra_web.isHidden() and v.b_web.text().strip() == "Procurar em MRO (2)" and v.b_sem_mro.isHidden()
    assert "2 materiais" in v.texto_web.text() and "até 6 pesquisas" in v.texto_web.text()
    v.clear_results()
    assert v.barra_web.isHidden()

    res = sem_resposta("racor 12mm")
    res.web = {"botao": PESQUISAR_NA_MESMA, "mensagem": "racor 12mm: falta indicar a forma."}
    v._show_item([res])
    assert v.texto_web.text() == "racor 12mm: falta indicar a forma." and v.b_web.text().strip() == PESQUISAR_NA_MESMA
    assert pedidos == [] and "racor 12mm: falta indicar a forma." in v.chat.toPlainText()
    v.b_web.click()
    wait(v)
    assert len(pedidos) == 1 and v.barra_web.isHidden()
    refs = [(r["referencia"], r["fornecedor"]) for r in v.t_main.rows if r["pedido"] == "racor 12mm"]
    assert refs == [("QSL-10H", "Exa · festo.com")]  # o "não encontrado" saiu
    assert "Exa: 1 de 1000 este mês, neste computador." in v.chat.toPlainText()
    assert store.db(v.project.id).references() == []  # só com "Guardar marcadas"
    d = ProcessoDialog(v.t_main.rows[0], v.t_main.rows[0]["processo"], v)
    assert any("Pesquisa na Web (Exa):" in lb.text() for lb in d.findChildren(QLabel))



# ====================================================================================================================
# CODIGOS
# Um modelo de código com campos vazios nunca é uma referência; um código diferente do pedido (mesmo numa letra) é no
# máximo "alternativa", com os dois códigos na dúvida, e pede confirmação ao guardar. Em todas as fontes.
# ====================================================================================================================
@pytest.mark.parametrize("ref, modelo", [
    ("DSBC-32- -PPVA-N3", True), ("DSBC-32-...-PPVA-N3", True), ("DSBC-32-xx-PPVA", True), ("DSBC-□-PPVA", True),
    ("DSBC-32-", True), ("DSBC-32-100-PPVA-N3", False), ("PUN-12X2-BL", False), ("5SY4116-7", False),
    ("XVB L0M4", False), ("6ES7 138-4CA00-0AA0", False), ("MN1H-2-3/8-MS", False), ("40.52.9.024.0000", False)])
def test_codigos__modelo_com_campos_vazios(ref, modelo):
    assert codigo_modelo(ref) is modelo


@pytest.mark.parametrize("pedido, ref, trocado", [
    ("Festo MNH1H-2-3/8-MS", "MN1H-2-3/8-MS", True),     # uma letra a mais no pedido
    ("Festo MN1H-2-3/8-MS", "mn1h 2 3/8 ms", False),      # só espaços, hífenes e maiúsculas
    ("disjuntor 5SY4116", "5SY4116-7", False),            # completa o código pedido (ver as variantes)
    ("tubo pneumático 12 mm", "PUN-12X2-BL", False),      # o pedido não traz código
])
def test_codigos__codigo_diferente_do_pedido(pedido, ref, trocado):
    assert codigo_trocado(codigo_no_pedido(pedido), ref) is trocado


def test_codigos__sem_motor_codigo_diferente_e_alternativa_com_os_dois_codigos():
    pedido = "Festo MNH1H-2-3/8-MS"
    [r] = rank_candidates([candidate(pedido, None, "MN1H-2-3/8-MS", "Festo", "fornecedor1.pt",
                                     "Electroválvula Festo MN1H-2-3/8-MS 3/8", "https://www.fornecedor1.pt/p/mn1h",
                                     score=0.9)], pedido)
    assert r["confianca"] == FALTA_CONFIRMAR  # outro código: no máximo Falta confirmar (regra 4.5)
    assert r["duvida"].startswith("Pediu MNH1H-2-3/8-MS, encontrei MN1H-2-3/8-MS; confirme o código.")
    [r] = rank_candidates([candidate(pedido, None, "MNH1H 2-3/8 MS", "Festo", "fornecedor1.pt", "Electroválvula Festo",
                                     "https://www.fornecedor1.pt/p/mnh1h", score=0.9)], pedido)
    assert r["confianca"] == IGUAL  # o mesmo código, escrito com espaços


def test_codigos__com_motor_codigo_diferente_e_alternativa():
    pedido = "Festo MNH1H-2-3/8-MS"
    fontes = [{"tipo": "web", "url": "https://www.fornecedor1.pt/p/mn1h", "fornecedor": "fornecedor1.pt",
               "texto": "Electroválvula Festo MN1H-2-3/8-MS, rosca 3/8", "pdfs": [], "ref": None, "lista": False,
               "nome": "Electroválvula Festo MN1H-2-3/8-MS"}]
    [r] = postprocess([{"referencia": "MN1H-2-3/8-MS", "fonte": 1, "confianca": "provável"}], pedido=pedido,
                      quantidade=None, sources=fontes, allowed=ALLOWED, rejected=set())
    assert r["confianca"] == FALTA_CONFIRMAR and "Pediu MNH1H-2-3/8-MS, encontrei MN1H-2-3/8-MS" in r["duvida"]


def test_codigos__base_local_codigo_diferente_e_alternativa(store, project):
    s = _searcher(store, project)
    guardada = {"id": "1", "referencia": "MN1H-2-3/8-MS", "marca": "Festo", "fornecedor": "fornecedor1.pt",
                "descricao": "Electroválvula Festo MN1H-2-3/8-MS", "preco": None, "data": None, "datasheet": None,
                "link": None, "projeto": "Obra Teste", "score": 0.95, "pedido_original": "electroválvula MN1H"}
    [r] = s._local_results("Festo MNH1H-2-3/8-MS", None, [guardada])
    assert r["confianca"] == FALTA_CONFIRMAR and "Pediu MNH1H-2-3/8-MS, encontrei MN1H-2-3/8-MS" in r["duvida"]


def test_codigos__modelo_nunca_e_referencia_nas_lojas_nem_no_motor():
    pedido = "cilindro pneumático Festo diâmetro 32 curso 100"
    cands = [candidate(pedido, None, ref, "Festo", "fornecedor1.pt", f"Cilindro {ref}", f"https://www.fornecedor1.pt/{i}",
                       score=0.9) for i, ref in enumerate(("DSBC-32- -PPVA-N3", "DSBC-32-100-PPVA-N3"))]
    assert [r["referencia"] for r in rank_candidates(cands, pedido)] == ["DSBC-32-100-PPVA-N3"]
    fontes = [{"tipo": "web", "url": "https://www.fornecedor1.pt/p/dsbc", "fornecedor": "fornecedor1.pt",
               "texto": "Cilindro DSBC-32- -PPVA-N3", "pdfs": [], "ref": None, "lista": False, "nome": "Cilindro"}]
    [r] = postprocess([{"referencia": "DSBC-32- -PPVA-N3", "fonte": 1, "confianca": "provável"}], pedido=pedido,
                      quantidade=None, sources=fontes, allowed=ALLOWED, rejected=set())
    assert r["referencia"] == NAO_ENCONTRADO
    # há lojas que vendem códigos com "XX" (ex: os da Eurotherm): pedido esse código, é esse
    [r] = rank_candidates([candidate("2404-P4-VH-XX-ENG", None, "2404-P4-VH-XX-ENG", None, "unisgroup.com",
                                     "Controlador 2404-P4-VH-XX-ENG", "https://www.unisgroup.com/x", score=1)],
                          "2404-P4-VH-XX-ENG")
    assert r["confianca"] == IGUAL


def test_codigos__exa_modelo_no_nome_e_pagina_da_serie(store, project, chave_exa):
    pedidos = []
    s = com_exa(store, project, [["https://www.festo.com/pt/pt/a/1463254"], [FESTO_PT]], pedidos)
    res = sem_resposta("cilindro pneumático Festo, diâmetro 32, curso 100")
    s._na_web(res)
    [r] = res.resultados
    assert (r["confianca"], r["referencia"], r["duvida"]) == (FALTA_CONFIRMAR, "", SERIE_ESCOLHA)
    assert "(DSBC)" in r["porque"] and "1463254" not in r["referencia"]
    # a série não é uma linha comparada (7.10): a) festo.com, b) os outros fabricantes, em português e em inglês (7.2)
    assert [p[0]["includeDomains"] for p in pedidos] == [["festo.com"], ["smc.eu", "fabricante3.com"],
                                                         ["smc.eu", "fabricante3.com"]]


def test_codigos__exa_codigo_diferente_do_pedido_e_alternativa(store, project, chave_exa):
    s = com_exa(store, project, [["https://www.festo.com/us/en/a/161727"]])
    res = sem_resposta("Festo MNH1H-2-3/8-MS")
    s._na_web(res)
    r = res.resultados[0]
    assert (r["referencia"], r["confianca"]) == ("MN1H-2-3/8-MS", FALTA_CONFIRMAR)
    assert r["duvida"].startswith("Pediu MNH1H-2-3/8-MS, encontrei MN1H-2-3/8-MS; confirme o código.")


@pytest.mark.parametrize("resposta, guardadas", [(QMessageBox.No, ["PUN-12X2-AZ", "PUN-12X2-BL"]),
                                                 (QMessageBox.Yes, ["MN1H-2-3/8-MS", "PUN-12X2-AZ", "PUN-12X2-BL"])])
def test_codigos__guardar_codigo_diferente_pede_confirmacao(win, store, monkeypatch, resposta, guardadas):
    v = win.vista()
    perguntas = []
    monkeypatch.setattr(QMessageBox, "question", lambda pai, titulo, texto: perguntas.append(texto) or resposta)
    trocada = {**linha("Festo MNH1H-2-3/8-MS", "alternativa", "MN1H-2-3/8-MS"), "descricao": "Air solenoid valve"}
    normal = {**linha("tubo pneumático 12 mm", "provável"), "descricao": "Tubo PU 12x8"}
    exata = {**linha("F1-778", "exato", "PUN-12X2-AZ"), "descricao": "Tubo PU 12x8"}  # código da loja: o mesmo produto
    v.t_main.add_results([trocada, normal, exata])
    v._validate(v.t_main, [trocada, normal, exata])
    assert len(perguntas) == 1 and "Pediu MNH1H-2-3/8-MS, vai guardar MN1H-2-3/8-MS" in perguntas[0]
    assert "F1-778" not in perguntas[0] and "tubo" not in perguntas[0]
    assert sorted(r["referencia"] for r in store.db(v.project.id).references()) == guardadas



# ====================================================================================================================
# TIPOS
# Sem motor, uma alternativa tem de ser do mesmo tipo de material que o pedido (com sinónimos). Partilhar a palavra
# não chega ("cilindro de fechadura" não serve para "cilindro pneumático"), e um número igual ("100") nunca chega.
# Se não sobrar nenhuma: "não encontrado", e segue para a pesquisa na Web, se estiver ligada.
# ====================================================================================================================
CILINDRO = "cilindro pneumático Festo, diâmetro 32, curso 100"


@pytest.mark.parametrize("pedido, tipo", [
    (CILINDRO, "cilindro pneumático"),
    ("cilindro Festo 32x100", "cilindro pneumático"),
    ("atuador linear pneumático 25 mm", "cilindro pneumático"),          # sinónimo
    ("cilindro de fechadura 30x30", "cilindro de fechadura"),
    ("cilindro de alumínio para transformador", None),                    # nem pneumático nem fechadura
    ("electroválvula 5/2 G1/4 24V DC", "eletroválvula"),
    ("válvula solenóide 24V", "eletroválvula"),
    ("racor cotovelo 10mm", "racor"),
    ("tubo pneumático PU 12 mm", "tubo pneumático"),
    ("disjuntor 1P 16A curva C", "disjuntor"),
    ("tomada schuko branca", None),                                       # não está na tabela: regra das palavras
])
def test_tipos__o_tipo_do_pedido(pedido, tipo):
    t = tipo_do_pedido(pedido)
    assert (t.nome if t else None) == tipo


@pytest.mark.parametrize("nome, marca, pagina, serve", [
    ("Tampa TCPERC 100 GS", "Basor", "", False),                          # o que apareceu: só o "100" era igual
    ("637960 CANTO DERIV.T C.C.PVC ALT 100", "Legrand", "", False),
    ("Cilindro de fechadura 30x30 latão", None, "", False),               # a mesma palavra, outro material
    ("Cilindro de alumínio para transformador 100", None, "", False),
    ("Cilindro de fechadura", None, "Cilindro pneumático de reserva", False),  # o nome diz que é outra coisa
    ("Cilindro DSBC-32-100-PPVA-N3", "Festo", "", True),                  # a marca é de pneumática
    ("Cilindro normalizado ISO 15552 32x100", None, "", True),
    ("Atuador linear pneumático 32x100", None, "", True),                 # sinónimo
    ("Cilindro 32x100", None, "Cilindro de duplo efeito para ar comprimido.", True),  # a página diz o que é
    ("Cilindro 32x100", None, "", False),                                 # nada diz que é pneumático
])
def test_tipos__alternativa_tem_de_ser_do_mesmo_tipo(nome, marca, pagina, serve):
    assert mesmo_material(CILINDRO, nome, pagina, marca) is serve


@pytest.mark.parametrize("pedido, nome, serve", [
    ("electroválvula 5/2 G1/4 24V DC", "Válvula solenoide 5/2 G1/4", True),  # sinónimos do mesmo tipo
    ("disjuntor 1P 16A curva C", "Siemens 5SY4116-7 DISJ 10KA 1POL C16", True),  # abreviatura da loja
    ("disjuntor 1P 16A curva C", "Tomada schuko 16A", False),
    ("tampa de caixa 100", "Canto derivação PVC 100", False),            # só o número é igual: nunca chega
    ("tampa de caixa 100", "Tampa cega 100x100", True),
    ("tomada schuko branca", "Canto branco 100", False),                  # a cor também não chega
    ("tomadas schuko", "Tomada schuko 16A", True),                        # plural
    ("100", "Canto derivação PVC 100", True),                             # um pedido só com números não se filtra
])
def test_tipos__sinonimos_contam_e_um_numero_nunca_chega(pedido, nome, serve):
    assert mesmo_material(pedido, nome) is serve


def test_tipos__sem_motor_tira_os_de_outro_material():
    cands = [candidate(CILINDRO, None, ref, marca, "loja.sonepar.pt", nome, f"https://loja.sonepar.pt/p/{ref}", score=s)
             for ref, marca, nome, s in (("201430", "Basor", "Tampa TCPERC 100 GS", 0.6),
                                         ("637960", "Legrand", "637960 CANTO DERIV.T C.C.PVC ALT 100", 0.6),
                                         ("DSBC-32-100-PPVA-N3", "Festo", "Cilindro DSBC-32-100-PPVA-N3", 0.5))]
    fora = []
    out = rank_candidates(cands, CILINDRO, fora=fora)
    assert [r["referencia"] for r in out] == ["DSBC-32-100-PPVA-N3"] and sorted(fora) == ["201430", "637960"]
    # o código pedido (e o que o completa) aparece sempre: o código já diz o que é
    [r] = rank_candidates([candidate("cilindro 1463254", None, "1463254", None, "f", "Tampa 1463254", "https://x/p",
                                     score=2.0, e_este=True)], "cilindro 1463254")
    assert r["referencia"] == "1463254"



PROJETOR = "projetor led 30W 6000K 230V AC"


@pytest.mark.parametrize("nome, pagina, serve", [
    ("Relé universal encaixável - Harmony RUM - 3 C/O - 230 V AC - 10 A - com LED", "", False),  # o caso real
    ("Sinalizador LED verde 230V AC", "", False),
    ("Lâmpada LED multifixação 230 V CA 10 W", "", False),
    ("Projetor de vídeo LED 3000 lm", "", False),                           # outro projetor
    ("Suporte para projetor", "", False),                                   # destino, não o que é
    ("6035e l510s whi proj 150w br", "", True),                             # abreviatura da loja
    ("SPECTRA 6027E SFLOOD 500W PR", "", True),
    ("Holofote LED 30W IP65", "", True),                                    # sinónimo
    ("BVP167 LED36/830 30W", "Projetor LED para exterior, 30 W.", True),    # a página diz o que é
])
def test_tipos__projetor_e_um_tipo_e_led_nao_diz_o_material(nome, pagina, serve):
    """Os projetores são um tipo; "LED", "sim" e "não" não chegam para ser o mesmo material (regra 3.18)."""
    assert tipo_do_pedido("projetor led 30W 6000K · 230V AC Tripé Não").nome == "projetor"
    assert mesmo_material(PROJETOR, nome, pagina) is serve


def test_tipos__led_sim_e_nao_nao_sao_palavras_do_material():
    """Sem tipo conhecido, uma palavra partilhada como "LED" ou "não" não faz o mesmo material (regra 3.18)."""
    assert not mesmo_material("fita led 5m", "Relé com LED 230V")
    assert mesmo_material("fita led 5m", "Fita LED 5 m 24V")
    assert not mesmo_material("tomada não", "Botão não iluminado")

def _so_tampas(s, monkeypatch):
    cands = [candidate(CILINDRO, None, ref, "Basor", "loja.sonepar.pt", f"Tampa TCPERC 100 {x}",
                       f"https://loja.sonepar.pt/p/{ref}", score=0.6) for ref, x in (("201430", "GS"), ("201437", "GQ"))]
    monkeypatch.setattr(s, "_procurar_sem_motor", lambda *a, **k: ([dict(c) for c in cands], 2))


def test_tipos__nenhum_do_tipo_da_nao_encontrado(store, project, monkeypatch):
    s = com_exa(store, project, ativo=False)
    _so_tampas(s, monkeypatch)
    res = s.search_without_engine(CILINDRO)
    [r] = res.resultados
    assert r["referencia"] == NAO_ENCONTRADO
    assert r["duvida"] == "Os produtos encontrados não são do material pedido (cilindro pneumático)."
    assert res.processo["sem_motor"] == ["Tirados por não serem um cilindro pneumático: 201430, 201437."]


def test_tipos__nenhum_do_tipo_segue_para_a_web(store, project, monkeypatch, chave_exa):
    pedidos = []
    s = com_exa(store, project, [[DSBC]], pedidos)
    _so_tampas(s, monkeypatch)
    res = s.search_without_engine(CILINDRO)
    assert len(pedidos) == 3  # a série não é uma linha comparada: seguem-se os outros fabricantes (regras 7.2, 7.10)
    [r] = [x for x in res.resultados if x.get("origem") == "exa"]
    assert (r["confianca"], r["referencia"], r["descricao"]) == (FALTA_CONFIRMAR, "", "Cilindro padronizado DSBC")
    assert not any(x["referencia"] in ("201430", "201437") for x in res.resultados)


@pytest.mark.parametrize("nome, pagina, e_fonte", [
    ("6EP1961-2BA21 SITOP PSE200U", "PSE200U\nMódulo de Seletividade de 4 Canais para fonte de alimentação.", False),
    ("Accessory for power supply", "", False),
    ("Kit de montagem compatível com fontes de alimentação", "", False),
    ("6EP1333-1LB00 SITOP", "SITOP PSU100L 24V / 5A\nFonte de alimentação estabilizada.", True),
    ("Fonte de alimentação para calha DIN 24V", "", True)])
def test_tipos__para_um_tipo_nao_e_desse_tipo(nome, pagina, e_fonte):
    """Um tipo nomeado como destino ("para fonte de alimentação", "for power supply", "compatível com") diz para que é o
    produto, não o que é: no nome e na descrição da página."""
    assert mesmo_material(FONTE_PSU, nome, pagina, "Siemens") is e_fonte


def test_tipos__para_um_tipo_no_nome_do_produto():
    """No nome também: "Suporte para sensor M12" não é um sensor; "Sensor magnético para cilindro" é um sensor (e não um
    cilindro)."""
    assert tipo_do_produto("Suporte para sensor M12") is None
    assert tipo_do_produto("Kit de fixação para cilindros DSBC") is None
    assert tipo_do_produto("Sensor magnético para cilindro").nome == "sensor magnético"
    assert not mesmo_material("cilindro pneumático 32x100", "Sensor magnético para cilindro SMEO")


def test_tipos__motor_falhou_e_a_web_continua(store, project, chave_exa):
    """Se uma fonte falhar, a pesquisa continua com as outras: o motor ter falhado não impede a pesquisa na Web."""
    pedidos = []
    s = com_exa(store, project, [[DSBC]], pedidos)
    res = sem_resposta("cilindro diâmetro 32 curso 100")
    res.erro = "Google Gemini: sem ligação ao endpoint (ReadTimeout)."
    s._na_web(res)
    assert len(pedidos) == 2 and res.resultados[0]["confianca"] == FALTA_CONFIRMAR  # a série não poupa a seguinte (7.10)
    assert res.erro is None and res.motor is None
    assert [a for a in res.avisos if a.startswith("O motor falhou: Google Gemini: sem ligação ao endpoint "
                                                  "(ReadTimeout). Os resultados")]


# ------------------------------------------------------------------ variantes: no máximo "a confirmar"
def test_codigos__variante_fica_no_maximo_a_confirmar():
    pedido = "disjuntor 5SY4116"

    def cand(ref):
        return candidate(pedido, None, ref, "Siemens", "fornecedor1.pt", f"Disjuntor Siemens {ref} 1P C16",
                         f"https://www.fornecedor1.pt/p/{ref}", score=1.0)
    [r] = rank_candidates([cand("5SY4116-7")], pedido)
    assert r["confianca"] == A_CONFIRMAR
    assert r["duvida"].startswith("Pediu 5SY4116, encontrei 5SY4116-7; confirme o sufixo.")
    assert "sufixo tem de ser confirmado" in r["porque"]
    r = rank_candidates([cand("5SY4116-7"), cand("5SY4116-8")], pedido)[0]
    assert r["confianca"] == FALTA_CONFIRMAR and "Há mais do que um código que começa assim." in r["duvida"]
    fontes = [{"tipo": "web", "url": "https://www.fornecedor1.pt/p/5sy", "fornecedor": "fornecedor1.pt",
               "texto": "Disjuntor Siemens 5SY4116-7 1P C16", "pdfs": [], "ref": None, "lista": False,
               "nome": "Disjuntor Siemens 5SY4116-7 1P C16"}]
    [r] = postprocess([{"referencia": "5SY4116-7", "fonte": 1, "confianca": "provável"}], pedido=pedido,
                      quantidade=None, sources=fontes, allowed=ALLOWED, rejected=set())
    assert r["confianca"] == A_CONFIRMAR and "Pediu 5SY4116, encontrei 5SY4116-7; confirme o sufixo." in r["duvida"]


# ------------------------------------------------------------------ perguntas: o que o pedido já diz não se pergunta
@pytest.mark.parametrize("pergunta, texto, valor", [
    (Pergunta("Marca", "Que marca?", ["Festo", "SMC"]), CILINDRO, "Festo"),
    (Pergunta("Marca", "Que marca?", ["SMC", "Parker"]), CILINDRO, "Festo"),          # marca fora das opções
    (Pergunta("Diâmetro", "Que diâmetro?", ["25 mm", "32 mm"], prefixo="diâmetro"), CILINDRO, "32"),
    (Pergunta("Curso", "Que curso?", ["50 mm", "200 mm"], prefixo="curso"), CILINDRO, "100"),
    (Pergunta("Curso", "Que curso?", ["50 mm"], prefixo="curso"), "cilindro curso de 80 mm", "80 mm"),
    (Pergunta("Efeito", "Simples ou duplo?", ["simples efeito", "duplo efeito"]), "cilindro duplo efeito", "duplo efeito"),
    (Pergunta("Diâmetro", "Que diâmetro?", ["32 mm"], prefixo="diâmetro"), "cilindro curso 32 mm", None),  # é o curso
    (Pergunta("Norma", "Que norma?", ["ISO 15552", "ISO 6432"]), CILINDRO, None),
    (Pergunta("Marca", "Que marca?", ["Festo", "SMC"]), "cilindro 32x100", None),
])
def test_questionario__o_que_o_pedido_ja_diz(pergunta, texto, valor):
    assert ja_no_pedido(pergunta, texto) == valor


def test_questionario__o_motor_pergunta_o_que_o_pedido_diz_e_nao_se_pergunta():
    g = GuiaoMotor(CILINDRO)
    g.receber(ler_questionario({"material": "cilindro pneumático", "sabido": [], "perguntas": [
        {"nome": "Marca", "pergunta": "Que marca?", "opcoes": ["Festo", "SMC"]},
        {"nome": "Diâmetro", "pergunta": "Que diâmetro?", "prefixo": "diâmetro", "opcoes": ["25 mm", "32 mm"]},
        {"nome": "Curso", "pergunta": "Que curso?", "prefixo": "curso", "opcoes": ["50 mm", "200 mm"]},
        {"nome": "Norma", "pergunta": "Que norma?", "opcoes": ["ISO 15552", "ISO 6432"]}]}))
    assert [p.chave for p in g.perguntas] == ["Norma"]
    g.responder(["ISO 15552"])
    g.responder([], "1")
    # a norma veio de uma resposta: fica depois do separador (só afina; o pedido inicial é que obriga)
    assert g.atual().pesquisas == ["cilindro pneumático Festo diâmetro 32 curso 100 · ISO 15552"]
    # o material do motor já com a marca: não se repete
    g = GuiaoMotor("cilindro Festo")
    g.receber(ler_questionario({"material": "cilindro pneumático Festo", "sabido": [{"nome": "Marca", "valor": "Festo"}],
                                "perguntas": [{"nome": "Marca", "pergunta": "Que marca?", "opcoes": ["Festo", "SMC"]}]}))
    g.responder([], "1")
    assert g.atual().pesquisas == ["cilindro pneumático Festo"]


def test_conversa__fixas_nao_perguntam_a_marca_que_o_pedido_diz():
    """O que aconteceu: o motor não respondeu, seguiram as fixas, perguntaram a marca e o "Festo" entrou duas vezes."""
    g = Guiao()
    assert responder(g, outro=CILINDRO).chave == "quantidade"
    assert responder(g, "1").pesquisas == [CILINDRO]
    g = Guiao()
    assert responder(g, outro="cilindro pneumático diâmetro 32").chave == "marca"  # sem marca: pergunta-se


def test_conversa__motor_falhou_e_as_fixas_nao_perguntam_a_marca(qapp):
    def avariado(contexto):
        raise LLMError("Google Gemini: sem ligação ao endpoint (ReadTimeout).")
    c = PainelConversa(motor=lambda: avariado)
    c.perguntar_sobre(CILINDRO)
    esperar_o_motor(c)
    assert c.bolhas()[-1] == "Quantas unidades?"
    c.deleteLater()


# ====================================================================================================================
# MOTOR_PAUSA
# Motor sobrecarregado: no máximo 45 s por modelo e 60 s por pedido; dois 503 seguidos e desiste; depois, 5 minutos
# sem o tentar (pesquisas e perguntas), com o aviso e o botão "Tentar agora". As perguntas esperam no máximo 10 s.
# ====================================================================================================================
def test_motor_pausa__limites_pedidos():
    import app.servicos.pausa_motor as pm
    import app.ui.conversa as conversa
    x = parametros.v()
    assert (x.motor_modelo_s, x.motor_total_s, x.motor_503_seguidos) == (45, 60, 2)
    assert x.motor_pausa_minutos * 60 == 300 and conversa.PRAZO_MOTOR_S == 10
    pausa = pm.PausaDoMotor(relogio=lambda: 0.0)
    pausa.pausar()  # sem segundos: os do regras.toml
    assert pausa._ate == 300
    assert max(n.limite_s for n in NIVEIS.values()) <= 45
    assert AVISO_PAUSA == "Motor sobrecarregado; resultados sem motor."  # sem "IA" nos textos visíveis


def test_motor_pausa__dois_503_seguidos_desiste_em_todos_os_modelos(monkeypatch):
    import json as _json
    monkeypatch.setattr(oc, "ESPERAS_S", (0.0, 0.0, 0.0))
    monkeypatch.setattr(oc, "_CHEIO", {})
    modelos = []

    def servidor(respostas):
        def h(r):
            modelos.append(_json.loads(r.content)["model"])
            x = respostas.pop(0)
            return httpx.Response(x, json={"model": modelos[-1], "choices": [{"message": {"content": '{"ok": 1}'}}]})
        return httpx.MockTransport(h)
    sem_reserva = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="a")
    with pytest.raises(MotorSobrecarregado):
        OpenAICompatProvider(sem_reserva, "k", transport=servidor([503, 503, 200, 200])).complete_json("s", "u", {})
    assert modelos == ["a", "a"]  # não chega à 3.ª tentativa
    oc._CHEIO.clear()
    modelos.clear()
    com_reserva = OpenAIConfig(nome="Google Gemini", base_url=GEMINI, modelo="a", modelo_reserva="b")
    with pytest.raises(MotorSobrecarregado, match="os modelos a e b estão sobrecarregados"):
        OpenAICompatProvider(com_reserva, "k", transport=servidor([503, 503, 200])).complete_json("s", "u", {})
    assert modelos == ["a", "b"]  # um 503 em cada: dois seguidos
    # um 503 entre respostas boas não conta como seguido
    oc._CHEIO.clear()
    modelos.clear()
    p = OpenAICompatProvider(sem_reserva, "k", transport=servidor([503, 200, 503, 200]))
    assert p.complete_json("s", "u", {}).data == {"ok": 1} and p.complete_json("s", "u", {}).data == {"ok": 1}
    assert modelos == ["a", "a", "a", "a"]


def test_motor_pausa__um_modelo_lento_espera_no_maximo_o_limite(monkeypatch, servidor_lento):
    valores(monkeypatch, motor_modelo_s=0.4)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora = {"lento": 5}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="lento")
    t0 = time.monotonic()
    with pytest.raises(MotorSobrecarregado, match="não respondeu a tempo"):
        OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})
    assert time.monotonic() - t0 < 2  # antes esperava 180 s pelo último modelo


def test_motor_pausa__o_pedido_inteiro_espera_no_maximo_o_total(monkeypatch, servidor_lento):
    monkeypatch.setattr(oc, "LIMITE_COM_RESERVA_S", 0.4)
    valores(monkeypatch, motor_modelo_s=5.0)
    # 1,6 s no total: o primeiro modelo gasta 0,4 s mais a ligação nova (cerca de 0,35 s), e a reserva só se tenta se
    # sobrar pelo menos 0,5 s
    valores(monkeypatch, motor_total_s=1.6)
    monkeypatch.setattr(oc, "_CHEIO", {})
    servidor_lento.demora = {"lento": 5, "reserva": 5}
    cfg = OpenAIConfig(nome="X", base_url=servidor_lento.url, modelo="lento", modelo_reserva="reserva")
    t0 = time.monotonic()
    with pytest.raises(MotorSobrecarregado, match="os modelos lento e reserva não responderam a tempo"):
        OpenAICompatProvider(cfg, "k").complete_json("s", "u", {})
    assert time.monotonic() - t0 < 2.9 and servidor_lento.pedidos == ["lento", "reserva"]


def test_motor_pausa__claude_sobrecarregado_desiste():
    def handler(req):
        return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})
    client = anthropic.Anthropic(api_key="k", max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(handler)))
    with pytest.raises(MotorSobrecarregado, match="sobrecarregado"):
        ClaudeProvider(ClaudeConfig(), "k", client=client).complete_json("s", "u", {"type": "object"})


def test_motor_pausa__a_pausa_dura_5_minutos_ou_ate_tentar_agora():
    agora = [1000.0]
    p = PausaDoMotor(lambda: agora[0])
    assert not p.ativa()
    p.pausar()
    agora[0] += 299
    assert p.ativa() and 0 < p.restante_s() <= 1
    agora[0] += 2
    assert not p.ativa()
    p.pausar()
    p.retomar()
    assert not p.ativa()


class MotorCheio(FakeProvider):
    """Um motor que desiste por sobrecarga (dois 503 seguidos) em todos os pedidos."""

    def complete_json(self, system, user, schema, image=None, max_tokens=8000, simples=False):
        self.calls.append("cheio")
        raise MotorSobrecarregado("Google Gemini: o modelo x está sobrecarregado neste momento (erro 503).")


def test_motor_pausa__pesquisa_continua_sem_motor_e_os_seguintes_nao_esperam(store, project):
    s = _searcher(store, project)
    cheio = MotorCheio()
    r = s.search_item(Engine(cheio), "tubo pneumático 12 mm")
    assert r.encontrado and r.motor is None and r.erro is None and r.motor_pausado
    assert r.resultados[0]["referencia"] == "PUN-12X2-BL"  # lido das páginas, sem motor
    assert r.avisos[0].startswith(AVISO_PAUSA) and "Tentar agora" in r.avisos[0]
    assert not [a for a in r.avisos if a.startswith("O motor falhou")]  # um só aviso, claro
    assert PAUSA.ativa() and cheio.calls == ["cheio"]  # desistiu logo: não voltou a tentar na análise
    r = s.search_item(Engine(cheio), "tubo pneumático 12 mm")  # o pedido seguinte nem tenta
    assert cheio.calls == ["cheio"] and r.motor_pausado and r.avisos[0].startswith(AVISO_PAUSA)
    assert r.resultados[0]["referencia"] == "PUN-12X2-BL"
    PAUSA.retomar()  # "Tentar agora"
    bom = FakeProvider()
    r = s.search_item(Engine(bom), "tubo pneumático 12 mm")
    assert bom.calls and not r.motor_pausado and r.motor == "claude"


def test_motor_pausa__outras_falhas_do_motor_nao_pausam(store, project):
    s = _searcher(store, project)
    s.search_item(Engine(FakeProvider(fail=True)), "tubo pneumático 12 mm")
    assert not PAUSA.ativa()
    s.compare_item([Engine(MotorCheio()), Engine(FakeProvider("openai", "B"))], "tubo pneumático 12 mm")
    assert not PAUSA.ativa()  # na comparação de motores compara-se o que cada um faz: não se pausa


def test_motor_pausa__janela_mostra_o_aviso_e_tentar_agora(janela_niveis):
    v = janela_niveis.vista()
    PAUSA.pausar()
    res = ItemResult(pedido="tubo", quantidade=None, motor_pausado=True, avisos=[AVISO_PAUSA],
                     resultados=[not_found("tubo")])
    v._show_item([res])
    assert not v.barra_motor.isHidden() and v.texto_motor.text() == AVISO_PAUSA
    assert v.b_tentar.text().strip() == "Tentar agora"
    v.b_tentar.click()
    assert not PAUSA.ativa() and v.barra_motor.isHidden()


def test_motor_pausa__perguntas_nao_esperam_pelo_motor_em_pausa(qapp):
    pedidos = []

    def motor(contexto):
        pedidos.append(contexto)
        return ler_questionario(PERGUNTAS_DO_MOTOR)
    PAUSA.pausar()
    c = PainelConversa(motor=lambda: motor)
    c.chips["Pneumático"].click()
    esperar_o_motor(c)
    assert pedidos == [] and c.bolhas()[-1] == "Qual destes?"  # as fixas, logo
    assert any("sobrecarregado" in b for b in c.bolhas())
    c.deleteLater()


def test_motor_pausa__perguntas_com_o_motor_sobrecarregado_pausam(qapp):
    def cheio(contexto):
        raise MotorSobrecarregado("Google Gemini: o modelo x está sobrecarregado")
    c = PainelConversa(motor=lambda: cheio)
    c.chips["Pneumático"].click()
    esperar_o_motor(c)
    assert PAUSA.ativa() and c.bolhas()[-1] == "Qual destes?"
    c.deleteLater()


# ------------------------------------------------------------------ opções do catálogo: o tipo de material
class CatalogoFalso:
    def __init__(self, hits):
        self.hits = hits

    def opcoes(self, pedido, limite):
        return [dict(h) for h in self.hits], len(self.hits)


def _opcao_do_catalogo(ref, nome, score, marca=None):
    return {"url": f"https://www.fornecedor1.pt/p/{ref}", "nome": nome, "marca": marca, "referencia": ref,
            "score": score}


OPCOES_CILINDRO = [
    _opcao_do_catalogo("DSBC-1", "Cilindro normalizado DSBC 32x100", 0.9, "Festo"),
    _opcao_do_catalogo("F-1", "Cilindro de fechadura 30 mm", 0.85),        # outro tipo
    _opcao_do_catalogo("T-1", "Tampa TCPERC 100", 0.8, "Basor"),           # não diz o tipo
    _opcao_do_catalogo("C-1", "Contactor 9A 4kW", 0.7, "Siemens"),         # outro tipo
    _opcao_do_catalogo("A-1", "Cilindro de alumínio para transformador", 0.6),  # o nome diz que é outra coisa
    _opcao_do_catalogo("D-2", "Atuador linear pneumático 32x100", 0.5),    # sinónimo: do tipo
]


def _com_catalogo(store, project, monkeypatch, hits):
    """Um Searcher com um só site, cujo catálogo guardado dá estes produtos como opções."""
    cfg = make_cfg()
    cfg.sites = cfg.sites[:1]
    lig = replace(ligacoes(), catalogos=SimpleNamespace(abrir=lambda fonte, progress, avisos: CatalogoFalso(hits)),
                  fonte_para=lambda site, web: SimpleNamespace(catalogo_de_codigos=False, semelhanca_minima=0.0,
                                                               dominio=site.domain))
    return Searcher(cfg, store, project.id, lig, web=WebSearcher(cfg, transport=fake_site_transport()))


def test_opcoes__outro_tipo_escondido_e_sem_tipo_no_fim(store, project, monkeypatch):
    s = _com_catalogo(store, project, monkeypatch, OPCOES_CILINDRO)
    alternativa = {**not_found(CILINDRO), "referencia": "X-9", "confianca": "alternativa", "descricao": "Cilindro X"}
    res = ItemResult(pedido=CILINDRO, quantidade=None, resultados=[alternativa])
    s._juntar_opcoes(res)
    # por grupos: Falta confirmar (as opções; a sem tipo no fim do grupo) e depois Muito parecido (regras 5.2, 5.4)
    assert [r["referencia"] for r in res.resultados] == ["DSBC-1", "D-2", "T-1", "X-9"]
    assert "O nome não diz se é um cilindro pneumático" in res.resultados[2]["porque"]
    assert sorted(r["referencia"] for r in res.escondidas) == ["A-1", "C-1", "F-1"]
    assert all(r["confianca"] == FALTA_CONFIRMAR and "Escondida" in r["porque"] for r in res.escondidas)
    assert res.n_opcoes == 3  # as escondidas não contam
    assert res.processo["opcoes_escondidas"][0].startswith("3 opções de outro tipo escondidas")


def test_opcoes__so_de_outro_tipo_fica_tudo_escondido(store, project, monkeypatch):
    s = _com_catalogo(store, project, monkeypatch, OPCOES_CILINDRO[1:2])
    res = ItemResult(pedido=CILINDRO, quantidade=None, resultados=[not_found(CILINDRO)])
    s._juntar_opcoes(res)
    assert res.resultados[0]["referencia"] == NAO_ENCONTRADO and [r["referencia"] for r in res.escondidas] == ["F-1"]


def test_opcoes__pedido_sem_tipo_conhecido_mostra_todas(store, project, monkeypatch):
    s = _com_catalogo(store, project, monkeypatch, OPCOES_CILINDRO)
    res = ItemResult(pedido="material de obra 100", quantidade=None, resultados=[not_found("material de obra 100")])
    s._juntar_opcoes(res)
    assert len(res.resultados) == len(OPCOES_CILINDRO) and res.escondidas == []


def test_opcoes__janela_mostra_quantas_escondidas_e_mostra_a_pedido(janela_niveis):
    v = janela_niveis.vista()
    escondida = {**not_found(CILINDRO), "referencia": "F-1", "confianca": OPCAO, "descricao": "Cilindro de fechadura",
                 "link": "https://www.fornecedor1.pt/p/F-1"}
    res = ItemResult(pedido=CILINDRO, quantidade=None, resultados=[not_found(CILINDRO)], escondidas=[escondida])
    v._show_item([res])
    assert not v.barra_escondidas.isHidden() and v.texto_escondidas.text() == "1 opção de outro tipo escondida."
    assert "F-1" not in [r.get("referencia") for r in v.t_main.rows]
    v.b_escondidas.click()
    assert "F-1" in [r.get("referencia") for r in v.t_main.rows] and v.barra_escondidas.isHidden()


def test_exa__botao_web_liga_e_desliga_na_aplicacao_e_guarda(janela_niveis, tmp_path):
    """O botão "Web (Exa)" na barra de cima (e o menu Pesquisa) muda "exa": {"ativo": ...} sem abrir o config.json."""
    w = janela_niveis
    assert not w.cfg.exa.ativo and not w.b_exa.isChecked() and not w.a_exa.isChecked()
    w.b_exa.click()
    assert w.cfg.exa.ativo and w.b_exa.isChecked() and w.a_exa.isChecked()
    assert Config.load(tmp_path / "config.json").exa.ativo is True
    assert "ligada" in w.statusBar().currentMessage()
    w.a_exa.trigger()  # pelo menu Pesquisa
    assert not w.cfg.exa.ativo and not w.b_exa.isChecked() and not w.a_exa.isChecked()
    assert Config.load(tmp_path / "config.json").exa.ativo is False

# ====================================================================================================================
# REFERENCIA_CERTA
# Achar a referência certa só pela descrição, sem código: regras gerais (nunca um produto). Um teste por regra, com os
# dois casos reais: o sensor indutivo Telemecanique (XS612B1PAL2) e a fonte Siemens da gama PSU100S (6EP1333-2BA20).
# ====================================================================================================================
SENSOR_TM = ("sensor indutivo Telemecanique cilíndrico M12, deteção 4 mm, PNP, NO, 3 fios, 12-48 V DC, cabo 2 m, "
             "corpo em latão niquelado")
FONTE_PSU = ("fonte de alimentação Siemens monofásica, entrada 120/230 V AC, saída 24 V DC 5 A, gama SITOP PSU100S")
XS612 = ("XS612B1PAL2 - Inductive sensor, XS6, cylindrical M12, nickel plated brass, Sn 4 mm, PNP, cable 2 m, L54 mm, "
         "12...48 VDC")
XS112 = "XS112B3PAL2 - Inductive sensor, XS1, M12, brass, Sn 4 mm, PNP, NO, cable 2 m, L37 mm, 12...24 VDC, flush, 3 wires"


def _cand_tm(ref: str, nome: str, score: float, pedido: str = SENSOR_TM, texto: str = "") -> dict:
    return candidate(pedido, None, ref, "Telemecanique", "Exa · telemecaniquesensors.com", nome,
                     f"https://telemecaniquesensors.com/global/en/product/reference/{ref}", score=score, texto=texto)


def test_referencia_certa__le_so_a_zona_do_produto_e_mostra_a_linha(store, project, chave_exa, tmp_path):
    """Regra 1: só a zona do próprio produto (nunca os relacionados, nem uma página que compara vários) e a linha de
    onde veio cada valor."""
    from app.dominio.descoberta_web import varios_produtos_no_endereco, zona_do_produto
    comparacao = ("https://mall.industry.siemens.com/goos/catalog/Pages/mmpdata.ashx?MLFB1=6EP1336-1LB00"
                  "&MLFB2=6EP1333-2BA20&lang=en")
    assert varios_produtos_no_endereco(comparacao)  # foi daqui que veio a fonte de 20 A
    assert not varios_produtos_no_endereco("https://mall.industry.siemens.com/goos/mmpdata.ashx?MLFB1=6EP1336-3BA10")
    pagina = "\n".join(["6EP1333-2BA20", "SITOP PSU100S 24 V/5 A Stabilized power supply", "Input 120/230 V AC",
                        "Rated output current 5 A", "Related products", "6EP1336-1LB00 SITOP PSU100S 24 V/20 A",
                        "Output current 20 A"])
    zona = zona_do_produto(pagina, "6EP1333-2BA20")
    assert "20 A" not in zona and "Rated output current 5 A" in zona
    c = comparar(FONTE_PSU, "6EP1333-2BA20", zona, "Siemens")
    linhas = {m[0]: m[2] for m in c.medidas}
    # a primeira linha da zona do produto que diz 5 A (o nome); a dos 20 A ficou de fora, com os relacionados
    assert linhas["corrente"] == "5 A (na página: «SITOP PSU100S 24 V/5 A Stabilized power supply»)"
    assert not c.diferentes
    # na Web: a página de comparação nem se abre; fica só o link, sem referência
    log = []
    s = com_exa_titulos(store, project, [("https://fabricante3.com/produto/fa-2405?mlfb1=FA-2405&mlfb2=FA-2420", "")],
                        log=log, tmp=tmp_path)
    res = sem_resposta("fonte de alimentação 24V 5A")
    s._na_web(res)
    [r] = res.resultados
    assert (r["confianca"], r["referencia"]) == (FALTA_CONFIRMAR, "") and "vários produtos" in r["duvida"] and log == []


def test_referencia_certa__nivel_pelas_caracteristicas_nunca_pela_semelhanca():
    """Tudo confere, Igual; algo por confirmar, Falta confirmar; algo que não confere, Não serve com o motivo. A
    semelhança das palavras (aqui baixa: 0,30) não decide o resultado (regras 4.1, 4.2, 4.4, 4.7)."""
    completo = XS612 + ", NO, 3 wires"
    [r] = rank_candidates([_cand_tm("XS612B1PAL2", completo, 0.30)], SENSOR_TM)
    assert r["confianca"] == IGUAL and "todas as características pedidas conferem" in r["porque"]
    [r] = rank_candidates([_cand_tm("XS612B1PAL2", XS612, 0.30)], SENSOR_TM)  # o título não diz NO nem 3 fios
    assert r["confianca"] == A_CONFIRMAR and "NO" in r["porque"] and "3 fios" in r["porque"]
    [r] = rank_candidates([_cand_tm("XS612B1PAL2", XS612, 0.30, texto="Output 1 NO\nWiring 3-wire")], SENSOR_TM)
    assert r["confianca"] == IGUAL  # a página do produto confirma o que o título não diz
    [r] = rank_candidates([_cand_tm("XS112B3PAL2", XS112, 0.95)], SENSOR_TM)
    assert r["confianca"] == NAO_SERVE and "12-24 V em vez de 12-48 V" in r["porque"]


def test_referencia_certa__menos_caracteristicas_diferentes_primeiro():
    """Primeiro o valor exato, depois o superior; o que não confere fica excluído. A semelhança só desempata (regras
    3.2, 4.1, 5.3)."""
    def c(ref, nome, score):
        return candidate(FONTE_PSU, None, ref, "Siemens", "f", nome, f"https://x/{ref}", score=score)
    out = rank_candidates([
        c("6EP1333-2BL20", "Fonte de alimentação SITOP PSU100L 12 V DC/2 A monofásica 120/230 V AC", 0.99),
        c("6EP1334-2BA20", "Fonte de alimentação SITOP PSU100S 24 V DC/10 A monofásica 120/230 V AC", 0.60),
        c("6EP1333-2BA20", "Fonte de alimentação SITOP PSU100S 24 V DC/5 A monofásica 120/230 V AC", 0.20)], FONTE_PSU)
    assert [(r["referencia"], r["confianca"]) for r in out] == [
        ("6EP1333-2BA20", IGUAL), ("6EP1334-2BA20", IGUAL), ("6EP1333-2BL20", NAO_SERVE)]
    assert "10 A, pediu 5 A." in out[1]["duvida"] and "Muda: gama PSU100L em vez de PSU100S." in out[2]["duvida"]


def test_referencia_certa__subtipos_sao_tipos_diferentes():
    """Regra 4: indutivo, capacitivo, ultrassónico, fotoelétrico e magnético são tipos diferentes, também com as
    abreviaturas das lojas ("DET ULT", "SEN CAP"). Outro subtipo não aparece; um sensor que não diz o subtipo, sim."""
    assert tipo_do_pedido(SENSOR_TM).nome == "sensor indutivo"
    assert tipo_do_pedido("sensor magnético para cilindro").nome == "sensor magnético"  # o que se nomeia primeiro
    for nome, serve in (("DET ULT M18 PNP NA", False), ("SEN CAP M18 PNP", False), ("Sensor fotoelétrico difuso", False),
                        ("Detetor de proximidade capacitivo M30", False), (XS612, True),
                        ("SENSOR INDUTIVO M12 PNP", True), ("Sensor M12 PNP 4 mm", True)):
        assert mesmo_material(SENSOR_TM, nome) is serve, nome
    fora = []
    out = rank_candidates([_cand_tm("XS612B1PAL2", XS612, 0.5), _cand_tm("XX518A3PAM12", "DET ULT M18 PNP NA", 0.99)],
                          SENSOR_TM, fora=fora)
    assert [r["referencia"] for r in out] == ["XS612B1PAL2"] and fora == ["XX518A3PAM12"]


def test_referencia_certa__saida_contacto_fios_corrente_e_cabo_em_portugues_e_ingles():
    """Regra 5: PNP/NPN, NO/NC, número de fios, AC/DC e comprimento do cabo comparam-se, em português e em inglês."""
    c = comparar(SENSOR_TM, "Inductive sensor M12, Sn 4 mm, NPN, NC, 2-wire, 12...48 VAC, cable 5 m", "", "Telemecanique")
    assert set(c.diferentes) == {"NPN em vez de PNP", "NC em vez de NO", "2 fios em vez de 3 fios", "AC em vez de DC"}
    assert "comprimento do cabo 5 m, pediu comprimento do cabo 2 m" in c.acima  # mínima (regra 3.2)
    for nome in ("SENSOR INDUTIVO M12 4MM PNP NA 3 FIOS 12-48VCC CABO 2M",  # como as lojas escrevem
                 "Inductive sensor M12, Sn 4 mm, PNP, normally open, 3 wires, 12-48 V direct current, cable length 2 m"):
        c = comparar(SENSOR_TM, nome, "", "Telemecanique")
        # o corpo (cilíndrico, latão niquelado) estes nomes não dizem: fica por confirmar (ver palavras_por_reconhecer)
        assert not c.diferentes and c.em_falta == ("cilíndrico", "latão", "niquelado"), (nome, c.diferentes, c.em_falta)
    assert comparar("fonte monofásica 24V 5A", "Power supply three-phase 24 V DC 5 A").diferentes == (
        "trifásico em vez de monofásico",)
    assert "contacto" not in caracteristicas("CAIXA NO TETO 100X100")  # "NO" só conta onde há saídas ou contactos


def test_referencia_certa__uma_gama_nao_e_uma_referencia():
    """Regra 6: uma gama ("PSU100S", "S7-1200") não é uma referência: compara-se como gama (PSU100L não é PSU100S)."""
    from app.dominio.texto import codigo_no_pedido, gamas_no_pedido
    assert codigo_no_pedido(FONTE_PSU) is None and gamas_no_pedido(FONTE_PSU) == ["PSU100S"]
    assert codigo_no_pedido("autómato SIMATIC S7-1200") is None and gamas_no_pedido("autómato série S7-1200") == ["S7-1200"]
    assert codigo_no_pedido("contactor Siemens 3RT2016-1BB41") == "3RT2016-1BB41"  # um código continua a ser código
    assert codigo_no_pedido("SITOP PSU100S 24 V/5 A 6EP1333-2BA20") == "6EP1333-2BA20"
    nome = "Fonte de alimentação SITOP {} 24 V DC/5 A monofásica 120/230 V AC"
    [r] = rank_candidates([candidate(FONTE_PSU, None, "6EP1333-2BA20", "Siemens", "f", nome.format("PSU100S"),
                                     "https://x/a", score=0.4)], FONTE_PSU)
    assert r["confianca"] == IGUAL and "Pediu PSU100S" not in (r["duvida"] or "")
    assert ["gama", "PSU100S", "PSU100S", CONFERE] in r["medidas"]
    c = comparar(FONTE_PSU, nome.format("PSU100L"), "", "Siemens")
    assert not c.diferentes and c.muda == ("gama PSU100L em vez de PSU100S",)  # flexível na mesma marca (2.3)


def exa_com_titulos(links: list[tuple[str, str]]) -> httpx.MockTransport:
    """A Exa falsa, com os títulos das páginas: [(endereço, título)] na primeira pesquisa, nada na segunda."""
    fila = [links, []]

    def handler(request: httpx.Request) -> httpx.Response:
        r = fila.pop(0) if fila else []
        return httpx.Response(200, json={"results": [{"url": u, "title": t} for u, t in r]})
    return httpx.MockTransport(handler)


def com_exa_titulos(store, project, links: list[tuple[str, str]], log=None, tmp=None):
    """Como com_exa, com os títulos que a Exa dá a cada página."""
    cfg = make_cfg()
    cfg.exa.ativo, cfg.exa.sites = True, list(SITES_EXA)
    sites = fake_fabricantes(log)
    lig = replace(ligacoes(), descoberta=Exa(exa_com_titulos(links)), uso_descoberta=UsoExa(tmp),
                  novo_leitor=lambda c: WebSearcher(c, transport=sites))
    return Searcher(cfg, store, project.id, lig, web=WebSearcher(cfg, transport=fake_site_transport()))


def test_referencia_certa__codigo_no_titulo_de_pagina_que_nao_se_le(win, store, chave_exa, monkeypatch, tmp_path):
    """Regra 7: uma página que não se lê, com um código no título, mostra o código com "Código no título; página não
    verificada". Fica "Falta confirmar", acima dos "Muito parecido", e só se guarda com confirmação (regras 5.2, 4.12).
    O robots.txt e o HTTP 403 nunca se contornam."""
    log = []
    v = win.vista()
    s = com_exa_titulos(store, v.project, [
        ("https://www.festo.com/pt/pt/a/999999", "QSL-10H - Racor rápido em L | Festo PT"),  # HTTP 403
        ("https://www.smc.eu/privado/valvula", "KQ2L10-02AS | SMC")], log=log, tmp=tmp_path)  # robots.txt
    pedido = "racor cotovelo 10mm"
    diferente = {**linha(pedido, "alternativa", "QSL-8H"), "medidas": [["medida", "10 mm", "8 mm", NAO_CONFERE]]}
    res = ItemResult(pedido, None, resultados=[diferente])
    s._na_web(res)
    refs = [(r["referencia"], r["confianca"]) for r in res.resultados]
    assert refs == [("QSL-10H", FALTA_CONFIRMAR), ("KQ2L10-02AS", FALTA_CONFIRMAR), ("QSL-8H", MUITO_PARECIDO)]
    r = res.resultados[0]
    assert r["verificado"] is False and r["duvida"].startswith("Código no título; página não verificada")
    assert "/privado/" not in " ".join(log)  # o robots.txt não deixa: nem se pede
    perguntas = []
    for resposta, guardadas in ((QMessageBox.No, []), (QMessageBox.Yes, ["QSL-10H"])):
        monkeypatch.setattr(QMessageBox, "question", lambda pai, titulo, texto, x=resposta: perguntas.append(texto) or x)
        linha_web = dict(r)
        v.t_main.add_results([linha_web])
        v._validate(v.t_main, [linha_web])
        assert [x["referencia"] for x in store.db(v.project.id).references()] == guardadas
    assert "QSL-10H" in perguntas[0] and "não foram verificados" in perguntas[0]


def test_referencia_certa__uma_lista_de_marcas_com_pequenos_erros():
    """Regra 8: uma só lista de marcas para ler o pedido e para perguntar, com tolerância a pequenos erros."""
    from app.dominio.caracteristicas import entender, marcas_em
    from app.dominio.medidas import MARCAS_POR_AREA
    from app.ui.familias import MARCAS_POR_TIPO
    assert MARCAS_POR_TIPO[AUTOMACAO] is MARCAS_POR_AREA["automação"] and MARCAS_POR_TIPO[ELETRICO] is MARCAS_POR_AREA["elétrico"]
    assert entender(SENSOR_TM)["marcas"] == ["Telemecanique"]  # já não se pergunta a marca nem se junta ao pedido
    for texto, marca in (("sensor Telemecanqiue M12", "telemecanique"), ("Pepperl+Fuchs NBB4", "pepperl"),
                         ("sensor Balluff", "balluff"), ("ifm IG5953", "ifm"), ("borne Wago", "wago"),
                         ("disjuntor Eaton", "eaton"), ("armário Rittal", "rittal"), ("cabo Murrelektronik", "murrelektronik"),
                         ("fonte Shneider", "schneider"), ("sensor Siemmens", "siemens")):
        assert marcas_em(texto) == [marca], texto
    assert marcas_em("festa de fim de ano") == [] and marcas_em("proteção para finger") == []  # palavras, não marcas


class _MotorLento(FakeProvider):
    def complete_json(self, *a, **k):
        time.sleep(1.0)
        return super().complete_json(*a, **k)


def test_referencia_certa__low_mostra_ja_sem_motor_e_o_motor_tem_15_s(store, project):
    """Regra 9: no LOW, os resultados sem motor mostram-se logo; o motor tem 15 s no total e, se responder, a resposta
    dele substitui-os. Aqui o limite é de 0,3 s, para o teste não esperar."""
    assert NIVEIS["low"].motor_total_s == 15 and NIVEIS["medium"].motor_total_s is None
    vistos = []
    s = pesquisador_niveis(store, project, "low")
    s.parcial, s.nivel = vistos.append, replace(s.nivel, motor_total=0.3)
    r = s.search_item(Engine(_MotorLento()), "tubo pneumático 12 mm")
    assert [x.resultados[0]["referencia"] for x in vistos] == ["PUN-12X2-BL"] and vistos[0].motor is None
    assert r.motor is None and r.erro is None and r.resultados[0]["referencia"] == "PUN-12X2-BL"
    assert any("não respondeu em 0.3 s (nível LOW)" in a for a in r.avisos)
    vistos.clear()
    s = pesquisador_niveis(store, project, "low")
    s.parcial = vistos.append
    r = s.search_item(Engine(FakeProvider()), "tubo pneumático 12 mm")  # respondeu a tempo: a resposta é a dele
    assert len(vistos) == 1 and r.motor == "claude" and not any("não respondeu" in a for a in r.avisos)


def test_referencia_certa__exa_desligada_sem_resultado_bom_avisa(store, project, chave_exa):
    """Regra 10: com a Exa desligada e sem resultado exato nem provável, avisa e diz onde está o botão Web (Exa)."""
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos, ativo=False)
    res = ItemResult("racor cotovelo 10mm", None, resultados=[linha("racor cotovelo 10mm", A_CONFIRMAR, "QSL-10H")])
    s._na_web(res)
    assert pedidos == [] and "Web (Exa)" in res.exa_desligada and "barra de cima" in res.exa_desligada
    bom = ItemResult("racor cotovelo 10mm", None, resultados=[linha("racor cotovelo 10mm", "provável", "QSL-10H")])
    s._na_web(bom)
    assert bom.exa_desligada == "" and bom.avisos == []
    assert "botão Web (Exa)" in DESLIGADA


FONTES_24V_5A = [("FA-1", "Fonte de alimentação 24 V DC 5 A 120 W calha DIN", "Mean Well"),
                 ("FA-2", "Fonte de alimentação 24 V DC 5 A 120 W calha DIN", "Phoenix Contact"),
                 ("FA-3", "Fonte de alimentação 24 V DC 5 A 120 W calha DIN", "Siemens")]


def test_referencia_certa__varios_que_servem_ficam_iguais_com_o_que_os_distingue():
    """Vários produtos servem e o pedido não tem código: ficam todos Igual, com quantos são e o que os distingue
    (regra 4.4); o de corrente superior também serve, mas vem depois dos exatos (3.2, 5.3). Sem motor
    (rank_candidates) e com motor (postprocess)."""
    pedido = "fonte 24V 5A"

    def cand(i, ref, nome, marca):  # rank_candidates tira os campos internos a cada candidato: um novo de cada vez
        return candidate(pedido, None, ref, marca, "f", nome, f"https://x/{ref}", score=0.9 - i / 10)
    cands = [candidate(pedido, None, ref, marca, "f", nome, f"https://x/{ref}", score=0.9 - i / 10)
             for i, (ref, nome, marca) in enumerate(FONTES_24V_5A)]
    cands.append(candidate(pedido, None, "FA-10", "Siemens", "f", "Fonte de alimentação 24 V DC 10 A 240 W", "https://x/b",
                           score=0.95))
    out = rank_candidates(cands, pedido)
    assert [(r["referencia"], r["confianca"]) for r in out[:3]] == [(x[0], IGUAL) for x in FONTES_24V_5A]
    assert out[3]["referencia"] == "FA-10" and out[3]["confianca"] == IGUAL and "10 A, pediu 5 A" in out[3]["duvida"]
    for r in out:
        assert r["duvida"].startswith("4 produtos servem; indique mais características (distinguem-se por: marca")
        assert "todas as características pedidas conferem" in r["porque"]
    # um só que confere: Igual, sem texto de empate
    [r] = rank_candidates([cand(0, *FONTES_24V_5A[0])], pedido)
    assert r["confianca"] == IGUAL and "servem" not in r["duvida"]
    fontes = [{"tipo": "web", "url": f"https://www.fornecedor1.pt/p/{ref}", "fornecedor": "fornecedor1.pt",
               "texto": f"{nome} {marca} {ref}", "pdfs": [], "ref": None, "lista": False, "nome": f"{nome} {ref}"}
              for ref, nome, marca in FONTES_24V_5A[:2]]
    out = postprocess([{"referencia": "FA-1", "fonte": 1, "confianca": "provável", "marca": "Mean Well"},
                       {"referencia": "FA-2", "fonte": 2, "confianca": "provável", "marca": "Phoenix Contact"}],
                      pedido=pedido, quantidade=None, sources=fontes, allowed=ALLOWED, rejected=set())
    assert [r["confianca"] for r in out] == [IGUAL, IGUAL]
    assert all(r["duvida"].startswith("2 produtos servem; indique mais características") for r in out)


def test_referencia_certa__palavra_do_pedido_que_nenhuma_regra_le_nunca_se_ignora():
    """Regra 12: uma palavra do pedido que nenhuma regra lê ("latão") é uma característica: confere se o produto a diz,
    também em inglês ("brass"); senão fica por confirmar e aparece na dúvida."""
    pedido = "eletroválvula Festo 2/2 vias G3/8 latão"
    c = comparar(pedido, "Electroválvula MN1H-2-3/8-MS 2/2 G3/8 brass", "", "Festo")
    assert ("característica", "latão", "latão", CONFERE) in c.medidas and "latão" not in c.em_falta
    # sem o "-MS" no código: com ele, o código Festo já diz latão (regra 3.25)
    c = comparar(pedido, "Electroválvula MN1H-2-3/8 2/2 G3/8", "", "Festo")
    assert ("característica", "latão", "", POR_CONFIRMAR) in c.medidas and "latão" in c.em_falta
    assert not [m for m in c.medidas if m[0] == "característica" and m[1] in ("vias", "Festo", "eletroválvula")]
    [r] = rank_candidates([candidate(pedido, None, "MN1H-2-3/8-MS", "Festo", "f", "Electroválvula MN1H 2/2 G3/8",
                                     "https://x/mn1h", score=0.9)], pedido)
    assert r["confianca"] == A_CONFIRMAR and "latão" in f"{r['porque']} {r['duvida']}"


@pytest.mark.parametrize("pedido, produto, confere", [
    ("racor cotovelo 10mm", "Racor rápido em L QSL-10H", True), ("racor joelho 8 mm", "Elbow fitting 8 mm", True),
    ("racor reto 6 mm", "Straight push-in fitting 6 mm", True), ("racor cotovelo 10mm", "Racor reto 10 mm", False),
    ("racor reto 6 mm", "Racor em T 6 mm", False)])
def test_referencia_certa__formas_do_racor_por_sinonimos(pedido, produto, confere):
    """Regra 14: a forma do racor pode estar escrita de outra maneira: cotovelo é joelho, "em L" e "elbow"; reto é
    direito e "straight". E "caracteristicas" nunca mostra as palavras por ler (são só para a comparação)."""
    forma = pedido.split()[1]
    c = comparar(pedido, produto)
    linha_forma = next(m for m in c.medidas if m[0] == "característica" and m[1] == forma)
    assert (linha_forma[3] == CONFERE) is confere, c.medidas
    assert "_resto" not in caracteristicas(pedido)


def test_referencia_certa__gama_diferente_na_pagina_do_produto():
    """Regra 15: o nome não diz a gama ("6EP1333-1LB00 SITOP"), mas a página do próprio produto diz outra da mesma
    família ("SITOP PSU100L 24V / 5A"): é diferente. Se a página disser também a pedida, confere."""
    nome = "6EP1333-1LB00 SITOP"
    pagina = "Descrição\nSITOP PSU100L 24V / 5A\nFonte de alimentação estabilizada\nEntrada: 120/230V AC"
    c = comparar(FONTE_PSU, nome, pagina, "Siemens")
    assert "gama PSU100L (na página) em vez de PSU100S" in c.muda and not c.diferentes  # flexível (regras 2.3, 3.2)
    assert ("gama", "PSU100S", "PSU100L (na página)", MUDA) in c.medidas
    c = comparar(FONTE_PSU, nome, pagina + "\nSubstitui a SITOP PSU100S", "Siemens")
    assert not [d for d in c.diferentes if d.startswith("gama")]
    c = comparar(FONTE_PSU, nome, "Fonte de alimentação estabilizada 24V / 5A", "Siemens")
    assert "gama PSU100S" in c.em_falta and not [d for d in c.diferentes if d.startswith("gama")]


MODULAR = ("SITOP Modular 24V / 20A Trifásica\nFonte de alimentação estabilizada com entrada trifásica de 400-500V AC "
           "e saída de 24V DC / 20A.\nEntrada: trifásica 400-500V AC\nSaída: 24V DC / 20A")  # a página da Sonepar


def test_referencia_certa__pagina_do_produto_tambem_contradiz():
    """Regra 16: o nome não diz a medida e a zona do próprio produto diz outra ("Trifásica", "24V DC / 20A"): é
    diferente, "(na página)". Só quando o valor pedido não está na página de nenhuma maneira (nem sem unidade, como nas
    tabelas "Valor nominal corrente de saída 1 5"), e só na zona do produto: a ficha e o pedido guardado não
    contradizem."""
    nome = "6EP1436-3BA00 SITOP MODULAR"
    c = comparar(FONTE_PSU, nome, MODULAR, "Siemens", pagina_do_produto=True)
    assert {"trifásico (na página) em vez de monofásico", "20 A (na página) em vez de 5 A"} <= set(c.diferentes)
    assert ("corrente", "5 A", "20 A (na página)", NAO_CONFERE) in c.medidas
    c = comparar(FONTE_PSU, nome, MODULAR, "Siemens")  # outro texto (ficha, pedido guardado): só confirma
    assert c.diferentes == () and "5 A" in c.em_falta
    tabela = "Valor nominal corrente de saída 1 5\nCorrente de entrada 1,2 A\nTensão de saída 24 V"
    assert comparar("fonte 24V 5A", "6EP1333-1LB00 SITOP", tabela, "Siemens", pagina_do_produto=True).diferentes == ()
    # sem motor (rank_candidates) e com motor (postprocess, com a zona do produto em "medidas")
    [r] = rank_candidates([candidate(FONTE_PSU, None, "6EP1436-3BA00", "Siemens", "f", nome, "https://x/m", score=0.9,
                                     texto=MODULAR)], FONTE_PSU)
    assert r["confianca"] == NAO_SERVE and r["excluido"] and "20 A (na página) em vez de 5 A" in r["porque"]
    fonte = {"tipo": "web", "url": "https://www.fornecedor1.pt/p/6ep1436", "fornecedor": "fornecedor1.pt",
             "texto": f"{nome} 6EP1436-3BA00\n{MODULAR}", "pdfs": [], "ref": None, "lista": False, "nome": nome}
    for extra, conf in (({"medidas": MODULAR}, NAO_SERVE), ({}, FALTA_CONFIRMAR)):
        [r] = postprocess([{"referencia": "6EP1436-3BA00", "fonte": 1, "confianca": "provável"}], pedido=FONTE_PSU,
                          quantidade=None, sources=[{**fonte, **extra}], allowed=ALLOWED, rejected=set())
        assert r["confianca"] == conf, (extra, r["porque"])


@pytest.mark.parametrize("pedido, contam", [
    ("preciso de um disjuntor 16A urgente para o quadro", []),
    ("disjuntor 16A para o quadro elétrico da obra, latão", ["latão"]),   # o destino não; o latão sim
    ("queria 2 contactores 9A com urgência por favor", []),
    ("disjuntor 16A, entregar amanhã, orçamento para cliente", []),
    ("sensor indutivo M12 para a máquina de embalar, blindado", ["blindado"]),
    ("racor para tubo 8 mm", ["tubo"])])                                  # "para" sem artigo: diz como é o racor
def test_referencia_certa__palavras_sem_valor_tecnico_nao_contam(pedido, contam):
    """Regra 17: as palavras do pedido em si ("preciso", "urgente", "orçamento", "cliente") e o destino ("para o
    quadro", "para a máquina de embalar") não são características. As técnicas desconhecidas continuam por confirmar."""
    c = comparar(pedido, "Produto X")
    assert [m[1] for m in c.medidas if m[0] in ("característica", "compatível com")] == contam  # regra 2.5
    assert all(m[3] == POR_CONFIRMAR for m in c.medidas if m[0] in ("característica", "compatível com"))
    assert sugestoes(pedido) == []  # "quadro" já não pergunta "Queria dizer quatro?"


@pytest.mark.parametrize("texto, rosca", [
    ("racor G3/8", "G3/8"), ("racor 1/4 BSP", "G1/4"), ("racor BSPP 1/2", "G1/2"),          # G: paralela
    ("racor R1/4", "R1/4"), ("racor Rc 1/2", "R1/2"), ("racor 1/4 BSPT", "R1/4"),           # R: cónica
    ("racor 3/8 NPT", "3/8 NPT"), ("racor NPT 1/4", "1/4 NPT"), ('racor 1/8" NPTF', "1/8 NPT"),  # NPT: americana
    ("racor M12", "M12"), ("rosca 3/8", '3/8"')])
def test_referencia_certa__familias_de_rosca(texto, rosca):
    """Regra 18: a rosca lê-se com a família: G (G, BSP, BSPP), R (R, Rc, Rp, BSPT), NPT (NPT, NPTF) e métrica."""
    assert caracteristicas(texto)["rosca"] == {rosca}


def test_referencia_certa__mesmo_diametro_noutra_familia_e_outra_rosca():
    """Regra 18: G3/8 e 3/8 NPT (ou R3/8) são roscas diferentes, no nome e na página do produto. "rosca 3/8" sem
    família continua a aceitar G."""
    pedido = "eletroválvula Festo 2/2 vias G3/8 latão"
    for nome, pagina, encontrado in (("Válvula 3/8 NPT", "", "3/8 NPT"), ("Válvula R3/8", "", "R3/8"),
                                     ("Válvula MN1H-2-3/8-MS", "Conexão pneumática 1: 3/8 NPT", "3/8 NPT (na página)")):
        c = comparar(pedido, nome, pagina, "Festo", pagina_do_produto=True)
        assert ("rosca", "G3/8", encontrado, NAO_CONFERE) in c.medidas, nome
    assert ("rosca", "G3/8", "G3/8", CONFERE) in comparar(pedido, "Válvula G3/8", "", "Festo").medidas
    assert comparar("racor rosca 3/8", "Racor G3/8").diferentes == ()
    assert comparar("racor rosca 3/8", "Racor 3/8 NPT").diferentes != ()


@pytest.mark.parametrize("pedido, versoes_pedidas", [
    ("caixa para raspberry pi 5", {"pi": {5}}), ("cabo cat 6 utp", {"cat": {6}}), ("capa iPhone 15", {"iphone": {15}}),
    ("cilindro 32x100", {}), ("disjuntor 16A 2 polos", {}), ("sensor M12 PNP", {}), ("caixa ip 65", {}),
    ("tubo de 8 mm", {}), ("contactor 9A 24V DC", {})])
def test_referencia_certa__versao_e_um_nome_com_numero_sem_unidade(pedido, versoes_pedidas):
    """Regra 19: uma palavra seguida de um número pequeno sem unidade é uma versão ("pi 5"); com unidade, medida ou
    "x" não é."""
    from app.dominio.caracteristicas import versoes
    assert versoes(pedido) == versoes_pedidas


def test_referencia_certa__outra_versao_e_outro_modelo():
    """Regra 19: o mesmo nome com outro número é outro modelo, também colado ("RPI4", "Pi3A+"): diferente. Um produto
    que diz também a versão pedida ("Pi 4 e Pi 5") serve."""
    from app.dominio.caracteristicas import outra_versao
    pedido = "caixa para raspberry pi 5 Plástico ABS Com dissipadores"
    assert outra_versao(pedido, "RPI4 Case Red/White | Caja") == "Pi 4 em vez de Pi 5"
    assert outra_versao(pedido, "Pi3A+ Case | Caja oficial") == "Pi 3 em vez de Pi 5"
    for nome in ("Pi 5 Case (B/G)", "ZP-0095 | Caja para Raspberry Pi 5", "Caixa compatível Pi 4 e Pi 5",
                 "K-0532 | Caja con ventilador"):
        assert outra_versao(pedido, nome) is None, nome
    c = comparar(pedido, "RPI4 Case Red/White")
    assert "Pi 4 em vez de Pi 5" in c.diferentes and ("versão", "Pi 5", "Pi 4", NAO_CONFERE) in c.medidas


def test_referencia_certa__outra_versao_pelo_titulo_nao_aparece_na_web(store, project, chave_exa, tmp_path):
    """Regra 19: uma página que não se lê (como as da RS, HTTP 403), cujo título já diz outra versão, nem como opção
    aparece; fica no Porquê? e num aviso."""
    s = com_exa_titulos(store, project, [("https://fabricante3.com/produto/rpi4", "RPI4 Case Red/White | Caja"),
                                         ("https://fabricante3.com/produto/zp0095", "ZP-0095 | Caja para Raspberry Pi 5")],
                        tmp=tmp_path)
    res = sem_resposta("caixa para raspberry pi 5")
    s._na_web(res)
    links = [r["link"] for r in res.resultados]
    assert "https://fabricante3.com/produto/zp0095" in links and "https://fabricante3.com/produto/rpi4" not in links
    assert any("outro modelo pelo título (Pi 4 em vez de Pi 5)" in x for x in res.processo["exa"])
    assert any("1 página(s) de outro modelo" in a for a in res.avisos)


def test_referencia_certa__erros_so_nas_marcas_com_6_letras_ou_mais():
    """Regra 13: nas marcas curtas um erro de uma letra dá outra palavra: só se aceitam erros a partir de 6 letras."""
    from app.dominio.caracteristicas import marcas_em
    assert marcas_em("racor Fetso 8 mm") == [] and marcas_em("sensor Omrom") == []
    assert marcas_em("fonte Shneider") == ["schneider"] and marcas_em("sensor Siemmens") == ["siemens"]
    assert marcas_em("racor Festo 8 mm") == ["festo"]


# ------------------------------------------------------------------ séries: as variantes que a página lista
def test_exa__serie_lista_so_as_variantes_escritas_na_pagina():
    """As variantes de uma página de série: só os códigos escritos nos links (também "MN1H-2-1 1/2-MS"), nunca um
    modelo com campos por preencher nem um código montado."""
    from app.dominio.descoberta_web import variantes_da_serie
    p = parse_html(URL_MN1H, SERIE_MN1H, ["festo.com"])
    assert variantes_da_serie(p.links, "MN1H") == [
        ("MN1H-2-1/4-MS", "https://www.festo.com/pt/pt/a/161725"), ("MN1H-2-3/8-MS", "https://www.festo.com/pt/pt/a/161727"),
        ("MN1H-2-1 1/2-MS", "https://www.festo.com/pt/pt/a/161734")]
    assert variantes_da_serie(p.links, "") == []


def test_exa__serie_pistas_so_escolhem_o_que_abrir():
    """O que do pedido se reconhece no código ("3/8", "MS" para latão) escolhe as variantes a abrir, até 2. Mais do que
    2 empatadas, nenhuma; nenhuma pista no código, nenhuma."""
    from app.dominio.descoberta_web import escolher_variantes, pistas_do_pedido
    v = [("MN1H-2-1/4-MS", "a"), ("MN1H-2-3/8-MS", "b"), ("MN1H-2-1 1/2-MS", "c")]
    assert pistas_do_pedido("eletroválvula Festo 2/2 vias G3/8 latão") == {"3/8", "G38", "MS"}
    assert pistas_do_pedido("cilindro pneumático 32x100") == {"32", "100"}
    assert escolher_variantes(v, "eletroválvula Festo 2/2 vias G3/8 latão")[:2] == ([("MN1H-2-3/8-MS", "b")], [])
    assert escolher_variantes(v, "eletroválvula Festo 3/8 NPT")[0] == [("MN1H-2-3/8-MS", "b")]  # escolhe; não confirma
    assert escolher_variantes(v, "eletroválvula Festo 2/2 latão")[:2] == ([], v)  # 3 empatadas
    assert escolher_variantes(v, "eletroválvula Festo 24 V")[:2] == ([], [])


def test_exa__serie_rosca_escrita_no_codigo():
    """"G38" num código é G3/8 e "N38" é 3/8 NPT, e o mesmo para 1/8, 1/4, 1/2 e 3/4. Só escolhe que variantes abrir, e
    nunca uma de outra família: um pedido de G (ou "rosca 3/8", que aceita G) nunca abre NPT, nem 3/8 NPT abre G. Quem
    confirma é a página do artigo (regras 7.5, 3.17)."""
    from app.dominio.descoberta_web import escolher_variantes, pistas_do_pedido
    assert pistas_do_pedido("eletroválvula 1/4 NPT") == {"1/4", "N14"}
    assert pistas_do_pedido("eletroválvula rosca 1/2") == {"1/2", "G12"}
    assert pistas_do_pedido("eletroválvula 3/4 BSP") == {"3/4", "G34"}
    assert pistas_do_pedido("válvula R1/8") == {"1/8"}  # R (cónica): nem G nem NPT
    g38, n38, g14 = (("VZWM-L-M22C-G38-150-1P4-6", "g38"), ("VZWM-L-M22C-N38-150-1P4-6", "n38"),
                     ("VZWM-L-M22C-G14-150-1P4-6", "g14"))
    assert escolher_variantes([g38, n38, g14], "eletroválvula 2/2 vias G3/8 24 V")[:2] == ([g38], [])
    assert escolher_variantes([g38, n38, g14], "eletroválvula 2/2 vias rosca 3/8")[:2] == ([g38], [])
    assert escolher_variantes([g38, n38, g14], "eletroválvula 2/2 vias 3/8 NPT")[:2] == ([n38], [])
    # a de outra família nunca se escolhe, mesmo que tenha outras pistas, e nem fica empatada
    n38_ms = ("VZWM-L-M22C-N38-MS", "n38_ms")
    assert escolher_variantes([n38_ms, g14], "eletroválvula G3/8 latão")[:2] == ([], [])
    assert escolher_variantes([n38_ms, ("MN1H-2-3/8-MS", "ms")], "eletroválvula G3/8 latão")[:2] == (
        [("MN1H-2-3/8-MS", "ms")], [])
    assert escolher_variantes([g38], "eletroválvula 3/8 NPT")[:2] == ([], [])


def test_exa__serie_abre_a_variante_e_confirma_na_pagina_do_artigo(store, project, chave_exa, tmp_path):
    """Procurar em MRO: a página da série lista as variantes; abre-se só a do código com "3/8" e "MS", e é a página
    do artigo que confirma (Igual, regra 4.4). Não se pede nenhuma pesquisa a mais à Exa."""
    log, pedidos = [], []
    s = com_exa(store, project, [[URL_MN1H]], pedidos, log=log, tmp=tmp_path)
    res = s.procurar_na_web("eletroválvula Festo 2/2 vias G3/8 latão")
    r = next(x for x in res.resultados if x["referencia"] == "MN1H-2-3/8-MS")
    assert r["confianca"] == IGUAL and r["link"] == "https://www.festo.com/pt/pt/a/161727"
    assert [u for u in log if "/a/" in u] == ["https://www.festo.com/pt/pt/a/161727"]  # só essa
    assert len(pedidos) == 1
    assert any("escolhida pelo código (3/8, MS)" in x for x in res.processo["exa"])


def test_exa__serie_rosca_npt_na_pagina_do_artigo_nao_confere(store, project, chave_exa, tmp_path):
    """O "3/8" do código escolheu a variante, mas a página do artigo diz 3/8 NPT: não é G3/8, não serve (regras 3.2,
    4.1)."""
    s = com_exa(store, project, [[URL_MN2H]], tmp=tmp_path)
    res = s.procurar_na_web("eletroválvula Festo 2/2 vias G3/8 latão")
    r = next(x for x in res.resultados if x["referencia"] == "MN2H-2-3/8-MS")
    assert r["confianca"] == NAO_SERVE and r["excluido"] and "3/8 NPT" in r["porque"]
    assert [m[3] for m in r["medidas"] if m[0] == "rosca"] == [NAO_CONFERE]


def test_exa__serie_empatadas_ou_artigo_nao_lido_ficam_opcao_com_o_codigo(store, project, chave_exa, tmp_path):
    """Empatadas demais: nenhum artigo se abre, cada uma fica opção (Falta confirmar) com o código da página da série,
    não verificada. Um artigo que não se lê (aqui, 404) também (regras 4.2, 4.12)."""
    log = []
    s = com_exa(store, project, [[URL_MN1H]], log=log, tmp=tmp_path)
    res = s.procurar_na_web("eletroválvula Festo 2/2 latão")
    assert not [u for u in log if "/a/" in u]
    opcoes = {r["referencia"]: r for r in res.resultados if r["referencia"].startswith("MN1H-")}
    assert set(opcoes) == {"MN1H-2-1/4-MS", "MN1H-2-3/8-MS", "MN1H-2-1 1/2-MS"}
    assert all(r["confianca"] == FALTA_CONFIRMAR and r["opcao"] and r["verificado"] is False
               and r["duvida"].startswith("Variante da série")
               for r in opcoes.values())
    s = com_exa(store, project, [[URL_MN1H]], tmp=tmp_path / "b")
    res = s.procurar_na_web("eletroválvula Festo 2/2 G1/4 latão")  # o artigo 161725 não existe no site falso
    r = next(x for x in res.resultados if x["referencia"] == "MN1H-2-1/4-MS")
    assert r["confianca"] == FALTA_CONFIRMAR and r["opcao"] and r["verificado"] is False and "não foi lida" in r["porque"]


# ====================================================================================================================
# AVALIACAO
# A avaliação da pesquisa: casos em avaliacao/avaliacao.csv, contas (certa em 1.º, top 5, não encontrou, errado com
# confiança), causas dos erros, reservados só em percentagem, comparação com a anterior, respostas gravadas e o menu
# "Juntar à avaliação". Sem rede.
# ====================================================================================================================
from app.servicos import avaliacao as av


def _r(ref: str, conf: str = "alternativa", link: str = "", descricao: str = "") -> dict:
    return {"referencia": ref, "confianca": conf, "link": link or f"https://x/{ref}", "descricao": descricao}


def test_avaliacao__ler_e_juntar_casos(tmp_path):
    """Os casos: várias referências certas separadas por ";", "nenhuma" e reservados. Juntar um pedido que já lá está
    acrescenta a referência; a mesma referência não se repete."""
    f = tmp_path / "avaliacao.csv"
    assert av.juntar_caso("fonte 24V 5A", "FA-1", f).startswith("Juntado à avaliação")
    assert av.juntar_caso("Fonte  24V 5A", "FA-2", f).startswith("Mais uma referência certa")
    assert av.juntar_caso("fonte 24V 5A", "fa 2", f).startswith("Já está")
    f.write_text(f.read_text(encoding="utf-8") + 'racor para mangueira de jardim,nenhuma,,sim\n', encoding="utf-8")
    casos = av.ler_casos(f)
    assert [(c.pedido, c.certas, c.reservado) for c in casos] == [
        ("fonte 24V 5A", ["FA-1", "FA-2"], False), ("racor para mangueira de jardim", [], True)]
    assert f.read_text(encoding="utf-8").splitlines()[0] == "pedido,referencia_certa,notas,reservado,erradas"
    # o ficheiro do repositório tem os três casos iniciais
    refs = {c.certas[0] for c in av.ler_casos()}
    assert {"XS612B1PAL2", "6EP1333-2BA20", "MN1H-2-3/8-MS"} <= refs


def test_avaliacao__contas_e_igual_errado():
    """Certa em 1.º, nas 5 primeiras, não encontrou; "Igual errado" é uma 1.ª linha Igual que não é a certa (os
    nomes antigos "provável" e "exato" são Igual). Com "nenhuma", qualquer Igual é erro (regra 10.4)."""
    casos = [av.Caso("a", ["A-1"]), av.Caso("b", ["B-1"]), av.Caso("c", ["C-1"]), av.Caso("d", ["D-1"]),
             av.Caso("e", [])]
    tabela = {"a": [_r("A-1", "provável"), _r("X")],
              "b": [_r("X", "a confirmar"), _r("Y"), _r("B-1")],
              "c": [_r("Z", "a confirmar")],
              "d": [_r("W", "provável"), _r("D-1")],
              "e": [_r("Q", "exato")]}
    rel = av.avaliar(casos, tabela.__getitem__)
    c = rel.contas()
    assert (c["casos"], c["primeiro"], c["top5"], c["nao_encontrou"], c["igual_errado"]) == (5, 1, 3, 1, 2)
    assert [a.certo for a in rel.casos] == [True, False, False, False, False]
    assert av.avaliar_caso(av.Caso("e", []), [_r("Q", "a confirmar")]).certo  # "nenhuma" sem Igual: certo
    falhou = av.avaliar([av.Caso("f", ["F-1"])], lambda p: 1 / 0)  # um caso que falha não para os outros
    assert falhou.casos[0].causa == av.NAO_ENCONTROU


def test_avaliacao__erros_por_causa():
    """Não encontrou, ordem, nível (errado com confiança, ou a certa em 1.º só como alternativa) e leitura da página
    (a página do produto certo está lá, mas leu-se outra referência)."""
    caso = av.Caso("p", ["6EP1333-2BA20"])
    for linhas, causa in (([_r("6EP1334-2BA20", "a confirmar")], av.NAO_ENCONTROU),
                          ([_r("X", "a confirmar"), _r("6EP1333-2BA20", "alternativa")], av.ORDEM),
                          ([_r("X", "provável"), _r("6EP1333-2BA20", "alternativa")], av.NIVEL),
                          ([_r("6EP1333-2BA20", "alternativa")], av.NIVEL),
                          ([_r("", "opção", link="https://mall.siemens.com/p/6EP1333-2BA20")], av.LEITURA),
                          ([_r("6EP1333 2BA20", "a confirmar")], None)):
        assert av.avaliar_caso(caso, linhas).causa == causa, linhas


def test_avaliacao__certa_verificada_ou_pagina_nao_verificada():
    """A certa em 1.º separa-se em "certa e verificada" e "encontrada, página não verificada" (código só no título de
    uma página que não se leu: fica opção, e não é erro de nível). Verificada mas só como opção, é erro de nível."""
    nao_lida = {**_r("6EP1333-2BA20", "opção"), "verificado": False}
    casos = [av.Caso("a", ["A-1"]), av.Caso("b", ["6EP1333-2BA20"]), av.Caso("c", ["C-1"])]
    tabela = {"a": [_r("A-1", "provável")], "b": [nao_lida, _r("X")], "c": [{**_r("C-1", FALTA_CONFIRMAR), "opcao": True}]}
    rel = av.avaliar(casos, tabela.__getitem__)
    c = rel.contas()
    assert (c["primeiro"], c["primeiro_verificada"], c["primeiro_nao_verificada"]) == (3, 2, 1)
    assert [(a.causa, a.verificada) for a in rel.casos] == [(None, True), (None, False), (av.NIVEL, True)]
    t = av.texto(rel)
    assert "certa e verificada: 2" in t and "encontrada, página não verificada: 1" in t
    # verificar a página depois é uma melhoria
    antes = rel.estado()
    depois = av.avaliar(casos, {**tabela, "b": [_r("6EP1333-2BA20", "provável")]}.__getitem__).estado()
    assert av.comparar(depois, antes)["melhorou"] == ["b"]


def test_avaliacao__reservados_so_em_percentagem_e_comparacao_com_a_anterior(tmp_path):
    """Os reservados contam à parte e só em percentagem (nunca o pedido). A avaliação anterior fica guardada e diz-se o
    que melhorou e o que piorou."""
    casos = [av.Caso("pedido visivel", ["A-1"]), av.Caso("pedido secreto", ["S-1"], reservado=True)]
    antes = av.avaliar(casos, lambda p: [_r("X", "a confirmar"), _r("A-1")] if p == "pedido visivel" else [_r("S-1")])
    ultima = tmp_path / "ultima.json"
    av.guardar_estado(antes.estado(), ultima)
    depois = av.avaliar(casos, lambda p: [_r("A-1", "provável")] if p == "pedido visivel" else [_r("Z")])
    mudou = av.comparar(depois.estado(), av.ler_estado(ultima))
    assert mudou == {"melhorou": ["pedido visivel"], "piorou": ["pedido secreto"]}
    t = av.texto(depois, av.ler_estado(ultima))
    assert "pedido secreto" not in t and "Reservados: 1 casos; certa em 1.º 0%" in t
    assert "Melhorou desde a última avaliação: 1\n  pedido visivel" in t and "Piorou desde a última avaliação: 1 (1 reservados)" in t
    assert av.ler_estado(tmp_path / "nao_existe.json") is None and "Igual à última" not in av.texto(depois)


def test_avaliacao__respostas_gravadas_so_vao_a_rede_com_atualizar(tmp_path):
    """Sem atualizar, só a cache: o que lá não está falha como "sem ligação" e nunca vai à rede. Com atualizar, grava,
    menos 401, 402, 429 e 5xx. A chave (cabeçalho) não entra na cache."""
    from app.infra.gravacao_http import SemCache, TransporteGravado
    pedidos = []

    def rede(request):
        pedidos.append(str(request.url))
        n = 429 if "limite" in str(request.url) else 200
        return httpx.Response(n, json={"ok": request.url.path, "corpo": request.content.decode()})
    gravar = TransporteGravado(tmp_path, atualizar=True, rede=httpx.MockTransport(rede))
    with httpx.Client(transport=gravar) as c:
        assert c.post("https://api.exa.ai/search", json={"q": "a"}, headers={"x-api-key": "SEGREDO"}).status_code == 200
        assert c.get("https://site.pt/limite").status_code == 429
    assert len(pedidos) == 2 and len(list(tmp_path.glob("*.json"))) == 1
    assert "SEGREDO" not in next(tmp_path.glob("*.json")).read_text(encoding="utf-8")
    ler = TransporteGravado(tmp_path, rede=httpx.MockTransport(rede))
    with httpx.Client(transport=ler) as c:
        r = c.post("https://api.exa.ai/search", json={"q": "a"})
        assert r.json()["ok"] == "/search" and '"a"' in r.json()["corpo"]
        with pytest.raises(httpx.ConnectError):  # outro corpo: outro pedido, que não está gravado
            c.post("https://api.exa.ai/search", json={"q": "b"})
        with pytest.raises(SemCache):
            c.get("https://site.pt/limite")
    assert len(pedidos) == 2 and (ler.da_cache, ler.da_rede) == (1, 0)


def test_avaliacao__atualizar_so_vai_a_rede_pelo_que_falta(tmp_path):
    """Com --atualizar, o que já está gravado lê-se da gravação (não gasta créditos) e só o que falta vai à rede (os
    casos novos). Com --refazer, volta tudo à rede, e o que vem fica gravado."""
    from app.infra.gravacao_http import TransporteGravado
    pedidos = []

    def rede(request):
        pedidos.append(request.url.path)
        return httpx.Response(200, json={"n": len(pedidos)})

    def transporte(**kw):
        return TransporteGravado(tmp_path, rede=httpx.MockTransport(rede), **kw)
    with httpx.Client(transport=transporte(atualizar=True)) as c:
        assert c.get("https://site.pt/a").json() == {"n": 1}
    t = transporte(atualizar=True)
    with httpx.Client(transport=t) as c:
        assert c.get("https://site.pt/a").json() == {"n": 1}  # gravado: não volta à rede
        assert c.get("https://site.pt/b").json() == {"n": 2}  # caso novo: vai
    assert pedidos == ["/a", "/b"] and (t.da_cache, t.da_rede) == (1, 1)
    t = transporte(refazer=True)
    with httpx.Client(transport=t) as c:
        assert c.get("https://site.pt/a").json() == {"n": 3}
    assert pedidos == ["/a", "/b", "/a"] and (t.da_cache, t.da_rede) == (0, 1)
    with httpx.Client(transport=transporte()) as c:
        assert c.get("https://site.pt/a").json() == {"n": 3}  # o que se refez ficou gravado


def test_avaliacao__script_junta_o_que_o_botao_da_web_daria():
    """scripts/avaliar.py: sem motor e sem a base local (force_web); se ficou o botão da pesquisa na Web, o que ele dá
    vem por baixo, como na tabela."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("avaliar", RAIZ / "scripts" / "avaliar.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    chamadas = []

    class Falso:
        def search_without_engine(self, pedido, force_web=False):
            chamadas.append(("lojas", force_web))
            return ItemResult(pedido, None, resultados=[_r("A-1", "a confirmar")], web={"botao": PROCURAR_TAMBEM})

        def procurar_na_web(self, pedido, ja=None):
            chamadas.append(("web", ja))
            return ItemResult(pedido, None, resultados=[_r("B-2", "provável")])
    assert [r["referencia"] for r in mod.linhas_do_pedido(Falso(), "p")] == ["A-1", "B-2"]
    assert chamadas == [("lojas", True), ("web", {"A1"})]


def test_avaliacao__modos_so_lojas_so_exa_e_as_duas():
    """scripts/avaliar.py --modo: "lojas" fica com o que as lojas dão (sem o botão da Web), "exa" só com a pesquisa na
    Web, "ambas" como na app."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("avaliar", RAIZ / "scripts" / "avaliar.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    chamadas = []

    class Falso:
        def search_without_engine(self, pedido, force_web=False):
            chamadas.append("lojas")
            return ItemResult(pedido, None, resultados=[_r("A-1", "a confirmar")], web={"botao": PROCURAR_TAMBEM})

        def procurar_na_web(self, pedido, ja=None):
            chamadas.append("web")
            return ItemResult(pedido, None, resultados=[_r("B-2", "provável")])
    refs = {m: [r["referencia"] for r in mod.linhas_do_pedido(Falso(), "p", m)] for m in av.MODOS}
    assert refs == {"lojas": ["A-1"], "exa": ["B-2"], "ambas": ["A-1", "B-2"]}
    assert chamadas == ["lojas", "web", "lojas", "web"]


def test_avaliacao__tabela_dos_modos_com_o_que_cada_um_gastou(tmp_path):
    """As respostas contam-se por site (gravadas e da rede); a tabela tem uma linha por modo, com os acertos e as
    pesquisas da Exa (as da rede gastam créditos) e os pedidos aos sites."""
    from app.infra.gravacao_http import TransporteGravado
    t = TransporteGravado(tmp_path, atualizar=True, rede=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    with httpx.Client(transport=t) as c:
        c.post("https://api.exa.ai/search", json={"q": "a"})
        c.get("https://www.festo.com/pt/pt/a/1")
        c.get("https://loja.sonepar.pt/p/2")
    g = av.Gasto.de(t.por_host, t.por_host_rede)
    assert (g.exa, g.exa_rede, g.sites) == (1, 1, 2)
    caso = av.Caso("caixa pi 5", ["PI5"])
    certo = av.Relatorio([av.avaliar_caso(caso, [{"referencia": "PI5", "confianca": "provável"}])])
    falhou = av.Relatorio([av.avaliar_caso(caso, [])])
    linhas = av.tabela_modos({"lojas": (falhou, av.Gasto(sites=7)), "exa": (certo, g)}).splitlines()
    assert linhas[0].split()[:3] == ["Modo", "Certa", "1.º"] and len(linhas) == 3
    assert linhas[1].split() == ["lojas", "0/1", "0", "0", "1", "0", "0", "0", "0", "7"]
    assert linhas[2].split() == ["exa", "1/1", "1", "1", "0", "0", "0", "0", "1", "(1", "da", "rede)", "2"]
    assert "Igual errado  Certa excluída" in linhas[0]


def test_avaliacao__menu_da_tabela_juntar_depois_de_guardar(win, tmp_path):
    """No menu da tabela, "Juntar à avaliação" vem logo depois de "Guardar esta referência" e junta o pedido e a
    referência ao ficheiro dos casos. Uma linha "não encontrado" não se junta."""
    from PySide6.QtWidgets import QMenu
    v = win.vista()
    v.casos_avaliacao = tmp_path / "avaliacao.csv"
    r = linha("tubo pneumático 12 mm", "provável")
    v.t_main.add_results([r])
    m = QMenu()
    v.t_main._preencher_menu(m, r)
    textos = [a.text() for a in m.actions()]
    assert textos[:3] == ["Guardar esta referência", "Juntar à avaliação", "Rejeitar (não voltar a sugerir)"]
    m.actions()[1].trigger()
    assert [(c.pedido, c.certas) for c in av.ler_casos(v.casos_avaliacao)] == [("tubo pneumático 12 mm", ["PUN-12X2-BL"])]
    assert v.status.text().startswith("Juntado à avaliação")
    m2 = QMenu()
    v.t_main._preencher_menu(m2, not_found("tubo pneumático 12 mm"))
    assert "Juntar à avaliação" not in [a.text() for a in m2.actions()]


def test_avaliacao__linha_sem_referencia_guarda_se_escrevendo_o_codigo(win, tmp_path):
    """Página que não deu o código (ex.: RS com 403): "Guardar, escrevendo a referência..." põe na linha o código que o
    utilizador viu, guarda-a e deixa juntá-la à avaliação. O programa nunca o inventa: sem texto, não guarda."""
    from PySide6.QtWidgets import QMenu
    v = win.vista()
    v.casos_avaliacao = tmp_path / "avaliacao.csv"
    r = {**not_found("caixa para raspberry pi 5"), "referencia": "", "confianca": OPCAO, "origem": "exa",
         "link": "https://pt.rs-online.com/web/p/caixas/2192560"}
    v.t_main.add_results([r])
    m = QMenu()
    v.t_main._preencher_menu(m, r)
    textos = [a.text() for a in m.actions()]
    assert "Guardar esta referência" not in textos and "Rejeitar (não voltar a sugerir)" in textos
    v.t_main.pedir_referencia = lambda _r: "   "
    next(a for a in m.actions() if a.text().startswith("Guardar, escrevendo")).trigger()
    assert r["referencia"] == "" and not r["_estado"]
    v.t_main.pedir_referencia = lambda _r: "Pi 5 Case (B/G)"
    next(a for a in m.actions() if a.text().startswith("Guardar, escrevendo")).trigger()
    assert (r["referencia"], r["_estado"], r["escrita_a_mao"]) == ("Pi 5 Case (B/G)", "validado", True)
    assert "Pi 5 Case (B/G)" in [x["referencia"] for x in v.db.references()]
    m2 = QMenu()
    v.t_main._preencher_menu(m2, r)
    next(a for a in m2.actions() if a.text() == "Juntar à avaliação").trigger()
    assert [c.certas for c in av.ler_casos(v.casos_avaliacao)] == [["Pi 5 Case (B/G)"]]


def test_questionario__respostas_vao_depois_do_pedido_inicial():
    """O que a pessoa escreveu é o pedido inicial; as respostas às perguntas vão depois do separador (só afinam). Sem
    pedido escrito (começou pelas perguntas), as respostas são o pedido."""
    g = GuiaoMotor("caixa para raspberry pi 5")
    g.receber(ler_questionario({"material": "caixa para raspberry pi 5", "perguntas": [
        {"nome": "Material", "pergunta": "De que material?", "opcoes": ["Plástico ABS", "Alumínio"]}]}))
    g.responder(["Plástico ABS"])
    g.responder([], "1")
    [p] = g.atual().pesquisas
    assert p == "caixa para raspberry pi 5 · Plástico ABS" and pedido_inicial(p) == "caixa para raspberry pi 5"
    assert pedido_inicial("disjuntor 1P 16A") == "disjuntor 1P 16A"
    assert "·" not in simplify_query(p)  # as lojas não recebem o separador


def test_referencia_certa__respostas_contam_como_o_resto_do_pedido():
    """Falta uma palavra do pedido inicial a um produto e uma das respostas a outro: as duas faltas contam igual
    (regra 2.14), ficam ambas Falta confirmar e a semelhança desempata.
    (Com "raspberry", um aparelho da lista, a CX-1 nem aparecia: regra 2.15.)"""
    pedido = "caixa ventilada · dissipadores"
    def cands():  # rank_candidates tira os campos internos: novos de cada vez
        return [candidate(pedido, None, "CX-1", None, "f", "Caixa com dissipadores", "https://x/1", score=0.95),
                candidate(pedido, None, "CX-2", None, "f", "Caixa ventilada preta", "https://x/2", score=0.6)]
    out = rank_candidates(cands(), pedido)
    assert [(r["referencia"], r["confianca"]) for r in out] == [("CX-1", FALTA_CONFIRMAR), ("CX-2", FALTA_CONFIRMAR)]
    assert comparar(pedido, "Caixa com dissipadores").em_falta == ("ventilada",)
    assert comparar(pedido, "Caixa ventilada preta").em_falta == ("dissipadores",)


def test_avaliacao__rejeitada_com_motivo_entra_como_errada(win, tmp_path):
    """"Rejeitar" tem os motivos. Com motivo, fica na base de dados e, se o pedido já está na avaliação (o pedido
    inicial, sem as respostas), entra no caso como errada; sem código, pelo link. "Outro motivo..." pede o texto e,
    cancelado, não rejeita. Um pedido que não está na avaliação não vai para o ficheiro."""
    from PySide6.QtWidgets import QMenu
    v = win.vista()
    v.casos_avaliacao = tmp_path / "avaliacao.csv"
    av.juntar_caso("caixa para raspberry pi 5", "Pi 5 Case (B/G)", v.casos_avaliacao)

    def rejeitar(r, motivo):
        m = QMenu()
        v.t_main._preencher_menu(m, r)
        sub = next(a for a in m.actions() if a.text() == "Rejeitar (não voltar a sugerir)").menu()
        assert [a.text() for a in sub.actions()] == [*MOTIVOS, OUTRO_MOTIVO, "Sem motivo"]
        next(a for a in sub.actions() if a.text() == motivo).trigger()
    pedido = "caixa para raspberry pi 5 · Plástico ABS"
    pi4 = linha(pedido, "alternativa", "RPI4 Case Red/White")
    sem_cod = {**not_found(pedido), "referencia": "", "confianca": OPCAO, "origem": "exa",
               "link": "https://pt.rs-online.com/web/p/caixas/1"}
    outro = linha("tubo pneumático 12 mm", "provável")
    v.t_main.add_results([pi4, sem_cod, outro])
    rejeitar(pi4, "Outro modelo ou versão")
    assert "Juntada à avaliação como errada" in v.status.text()
    v.t_main.pedir_motivo = lambda _r: ""
    rejeitar(sem_cod, OUTRO_MOTIVO)
    assert not sem_cod["_estado"]  # cancelou
    v.t_main.pedir_motivo = lambda _r: "não é caixa"
    rejeitar(sem_cod, OUTRO_MOTIVO)
    rejeitar(outro, "Outra medida")
    [caso] = av.ler_casos(v.casos_avaliacao)
    assert caso.erradas == {"RPI4 Case Red/White": "Outro modelo ou versão",
                            "https://pt.rs-online.com/web/p/caixas/1": "não é caixa"}
    motivos = {x["referencia"]: x["motivo"] for x in v.db.rejected()}
    assert motivos["RPI4 Case Red/White"] == "Outro modelo ou versão" and motivos["PUN-12X2-BL"] == "Outra medida"


def test_avaliacao__juntar_traz_as_rejeitadas_com_motivo_de_antes(win, tmp_path):
    """Rejeitar antes de "Juntar à avaliação" também conta: ao juntar, as rejeitadas com motivo do mesmo pedido inicial
    entram como erradas. Sem motivo, ou de outro pedido, não entram."""
    from PySide6.QtWidgets import QMenu
    v = win.vista()
    v.casos_avaliacao = tmp_path / "avaliacao.csv"

    def clicar(r, texto, motivo=None):
        m = QMenu()
        v.t_main._preencher_menu(m, r)
        a = next(a for a in m.actions() if a.text() == texto)
        if motivo:
            a = next(b for b in a.menu().actions() if b.text() == motivo)
        a.trigger()
    pedido = "suporte para calha DIN · Plástico"
    errada, sem_motivo, certa = (linha(pedido, "alternativa", ref) for ref in ("SUP-1", "SUP-3", "SUP-2"))
    outro = linha("tubo pneumático 12 mm", "provável")
    v.t_main.add_results([errada, sem_motivo, certa, outro])
    clicar(errada, "Rejeitar (não voltar a sugerir)", "Outro material")
    clicar(sem_motivo, "Rejeitar (não voltar a sugerir)", "Sem motivo")
    clicar(outro, "Rejeitar (não voltar a sugerir)", "Outra medida")
    assert not v.casos_avaliacao.exists()  # o pedido ainda não estava na avaliação
    clicar(certa, "Juntar à avaliação")
    [caso] = av.ler_casos(v.casos_avaliacao)
    assert (caso.pedido, caso.certas, caso.erradas) == ("suporte para calha DIN", ["SUP-2"], {"SUP-1": "Outro material"})
    assert "1 rejeitada(s) com motivo deste pedido entraram como erradas." in v.status.text()


def test_avaliacao__rejeitada_a_frente_da_certa():
    """As erradas de um caso: conta-se quando uma aparece à frente da certa (ou nas 5 primeiras, sem a certa); a
    comparação com a avaliação anterior dá-o como pior. A certa nunca entra como errada."""
    caso = av.Caso("caixa pi 5", ["PI5-CASE"], erradas={"RPI4-CASE": "outro modelo", "https://x/sem": "não é caixa"})
    def r(ref, link=""):
        return {"referencia": ref, "link": link or f"https://x/{ref}", "confianca": "opção"}
    assert av.avaliar_caso(caso, [r("PI5-CASE"), r("RPI4-CASE")]).errada_a_frente is False
    assert av.avaliar_caso(caso, [r("RPI4-CASE"), r("PI5-CASE")]).errada_a_frente is True
    assert av.avaliar_caso(caso, [r("", "https://x/sem"), r("OUTRA")]).errada_a_frente is True  # sem a certa, pelo link
    bom = av.Relatorio([av.avaliar_caso(caso, [r("PI5-CASE"), r("RPI4-CASE")])])
    mau = av.Relatorio([av.avaliar_caso(caso, [r("RPI4-CASE"), r("PI5-CASE")])])
    assert av.comparar(mau.estado(), bom.estado())["piorou"] == ["caixa pi 5"]
    assert "rejeitada à frente da certa: 1" in av.texto(mau) and mau.contas()["errada_a_frente"] == 1


def test_avaliacao__erradas_no_ficheiro(tmp_path):
    f = tmp_path / "avaliacao.csv"
    assert av.juntar_errada("caixa pi 5", "RPI4-CASE", "outro modelo", f) is None  # o pedido não está na avaliação
    av.juntar_caso("caixa pi 5", "PI5-CASE", f)
    assert av.juntar_errada("caixa pi 5", "pi5 case", "x", f).startswith("Não se juntou como errada")
    assert av.juntar_errada("Caixa  pi 5", "RPI4-CASE", "outro; modelo | velho", f).startswith("Juntada")
    [c] = av.ler_casos(f)
    assert c.certas == ["PI5-CASE"] and c.erradas == {"RPI4-CASE": "outro, modelo / velho"}


def test_fase3_validacao_bd__rejeitadas_de_versao_anterior_ganham_motivo(tmp_path):
    """Uma base de dados de uma versão sem o motivo das rejeitadas abre e passa a guardá-lo."""
    import sqlite3
    f = tmp_path / "antiga.db"
    con = sqlite3.connect(f)
    con.execute("CREATE TABLE rejeitadas (id TEXT PRIMARY KEY, referencia TEXT NOT NULL, marca TEXT, fornecedor TEXT, "
                "pedido_original TEXT, motor TEXT, data TEXT, ativa INTEGER NOT NULL DEFAULT 1, "
                "updated_at REAL NOT NULL, changed_at REAL NOT NULL DEFAULT 0)")
    con.commit()
    con.close()
    db = ProjectDB(f)
    db.reject({"referencia": "RPI4-CASE", "pedido": "caixa pi 5", "motivo": "outro modelo"})
    assert [(x["referencia"], x["motivo"]) for x in db.rejected()] == [("RPI4-CASE", "outro modelo")]
    db.close()


# ====================================================================================================================
# ESCRITA
# Como as pessoas escrevem: números por extenso ("dezasseis amperes" é 16 A) e palavras que parecem mal escritas
# ("Fetso"): o programa pergunta o que são, com o que conhece de parecido, antes de pesquisar.
# ====================================================================================================================
from app.dominio.caracteristicas import corrigir, sugestoes
from app.dominio.questionario import Corrigido, ESTA_CERTO, GuiaoCorrecao


@pytest.mark.parametrize("falado, lojas", [
    ("disjuntor dezasseis amperes", "disjuntor 16A"), ("disjuntor de um polo de dezasseis amperes", "disjuntor 1P 16A"),
    ("fonte vinte e quatro volts cinco amperes", "fonte 24V 5A"), ("fonte de mil e duzentos watts", "fonte 1200W"),
    ("cilindro de cento e vinte milímetros", "cilindro 120mm"), ("um disjuntor de três polos", "disjuntor 3P"),
    ("tubo de catorze milímetros", "tubo 14mm"), ("cabo dois e meio milímetros quadrados", "cabo 2,5mm2")])
def test_escrita__numeros_por_extenso_antes_de_uma_unidade(falado, lojas):
    """Os números por extenso leem-se todos (não só alguns), com "e" e "meio", quando vêm antes de uma unidade."""
    assert simplify_query(falado) == lojas


def test_escrita__numero_por_extenso_nao_fica_por_confirmar():
    """ "dezasseis amperes" é 16 A: compara-se como corrente e "dezasseis" não fica por confirmar nem se pergunta."""
    assert caracteristicas("disjuntor dezasseis amperes") == caracteristicas("disjuntor 16A")
    c = comparar("disjuntor dezasseis amperes", "Disjuntor 1P 16A curva C")
    assert c.em_falta == () and ("corrente", "16 A", "16 A", CONFERE) in c.medidas
    assert sugestoes("disjuntor dezasseis amperes") == []


def test_escrita__milimetros_quadrados_sao_seccao():
    """ "milímetros quadrados" é mm2 (secção do cabo), não mm."""
    assert simplify_query("cabo de seis milímetros quadrados") == "cabo 6mm2"
    assert simplify_query("cabo 1,5 mm2") == "cabo 1,5mm2" and simplify_query("tubo 8 milímetros") == "tubo 8mm"


@pytest.mark.parametrize("pedido, esperado", [
    ("racor Fetso cotovelo 8 mm", [("Fetso", ["Festo"])]),            # marca curta: pergunta em vez de corrigir
    ("contactor Omrom 9A", [("Omrom", ["Omron"])]),
    ("sensor indutvo M12 PNP", [("indutvo", ["indutivo"])]),           # o subtipo
    ("cilndro pneumático 32x100", [("cilndro", ["cilindro"])]),        # o nome do material
    ("eletrovalvla Festo 5/2 G1/4", [("eletrovalvla", ["eletroválvula"])]),  # uma grafia só
    ("disjuntor dezasseis amperes", []), (SENSOR_TM, []), (FONTE_PSU, []), ("racor cotovelo 10mm", []),
    ("eletroválvula Festo 2/2 vias G3/8 latão", []), ("material de obra 100", [])])
def test_escrita__palavra_parecida_com_uma_conhecida(pedido, esperado):
    """Uma palavra que nenhuma regra lê e que está a um pequeno erro de uma conhecida (marcas, tipos, glossário,
    números): o que pode ser. Os pedidos bem escritos não dão nada."""
    assert sugestoes(pedido) == esperado


def test_escrita__no_maximo_duas_e_na_duvida_sem_conversa():
    """No máximo duas perguntas por pedido. Sem conversa (várias linhas), a sugestão vai para o que falta confirmar."""
    assert len(sugestoes("cilndro Fetso indutvo capacitvo Omrom")) == 2
    assert comparar("racor Fetso 8 mm", "Racor Festo QS-8").em_falta == ("Fetso (será Festo?)",)
    assert corrigir("racor Fetso 8 mm Fetso2", {"Fetso": "Festo"}) == "racor Festo 8 mm Fetso2"  # a palavra inteira


def test_escrita__guiao_pergunta_e_corrige():
    """Uma pergunta por palavra: a sugestão, "está certo" ou Outro (escrever). Voltar muda a resposta."""
    g = GuiaoCorrecao("racor Fetso cotovelo 8 mm", 2, [("Fetso", ["Festo"])])
    p = g.atual()
    assert p.texto == 'Não reconheço "Fetso". Queria dizer Festo?' and p.opcoes == ["Festo", ESTA_CERTO.format("Fetso")]
    assert not p.nao_sei and p.outro
    g.responder(["Festo"])
    assert g.atual() == Corrigido("racor Festo cotovelo 8 mm", 2, False)
    g.voltar()
    g.responder([ESTA_CERTO.format("Fetso")])
    assert g.atual().texto == "racor Fetso cotovelo 8 mm"
    g.voltar()
    g.responder([], "Festo AG")
    assert g.atual().texto == "racor Festo AG cotovelo 8 mm"


def test_escrita__conversa_pergunta_antes_de_pesquisar(qapp):
    """Na conversa: a pergunta com as opções; escolhida a palavra, pesquisa o pedido corrigido (sem motor) ou segue
    para as perguntas do motor com ele."""
    c = PainelConversa()
    enviados = []
    c.pesquisar.connect(enviados.append)
    c.corrigir_antes("racor Fetso cotovelo 8 mm", 2, "2 x racor Fetso cotovelo 8 mm", [("Fetso", ["Festo"])])
    assert c.bolhas()[-1] == 'Não reconheço "Fetso". Queria dizer Festo?' and "Festo" in c.chips
    c.chips["Festo"].click()
    assert enviados == [[{"descricao": "racor Festo cotovelo 8 mm", "quantidade": 2}]]
    assert c.guiao.no_inicio()  # a conversa volta ao início, pronta para outra
    pedidos = []
    c = PainelConversa(motor=lambda: lambda contexto: pedidos.append(contexto) or Questionario("racor", [], []))
    c.corrigir_antes("racor Fetso cotovelo 8 mm", None, "", [("Fetso", ["Festo"])])
    c.chips["Festo"].click()
    assert isinstance(c.guiao, GuiaoMotor) and c.guiao.texto == "racor Festo cotovelo 8 mm"
    c.deleteLater()


def test_escrita__janela_pergunta_so_quando_ha_sugestoes(win, monkeypatch):
    """Ao escrever um pedido com uma palavra que parece mal escrita, a janela pergunta antes de pesquisar; um pedido
    com código ou bem escrito segue como antes."""
    v = win.vista()
    perguntas, pesquisas = [], []
    monkeypatch.setattr(v.conversa, "corrigir_antes", lambda *a: perguntas.append(a))
    monkeypatch.setattr(v, "search", lambda itens: pesquisas.append(itens))
    monkeypatch.setattr(v.conversa, "com_motor", lambda: False)
    v.input.setText("racor Fetso cotovelo 8 mm")
    v.send()
    assert perguntas == [("racor Fetso cotovelo 8 mm", None, "racor Fetso cotovelo 8 mm", [("Fetso", ["Festo"])])]
    assert pesquisas == []
    v.input.setText("tubo pneumático 12 mm")
    v.send()
    assert len(perguntas) == 1 and len(pesquisas) == 1


# ====================================================================================================================
# REGRAS_FICHEIRO
# Os números e as listas das regras de pesquisa estão só no regras.toml; o REGRAS.md usa os nomes e acaba com a tabela
# dos valores atuais, gerada pelo scripts\regras.py. Sem ficheiro, vale a última cópia boa; sem ela, não se pesquisa.
# ====================================================================================================================
def _script_regras():
    import importlib.util
    spec = importlib.util.spec_from_file_location("script_regras", RAIZ / "scripts" / "regras.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_regras_ficheiro__tabela_do_regras_md_em_dia():
    """A tabela do fim do REGRAS.md é a que o scripts\regras.py gera do regras.toml (corra-o depois de mudar um
    valor)."""
    s = _script_regras()
    md = (RAIZ / "REGRAS.md").read_text(encoding="utf-8")
    assert s.documento_em_dia(md, (RAIZ / "regras.toml").read_text(encoding="utf-8"),
                              (RAIZ / "config.json").read_text(encoding="utf-8")) == md


def test_regras_ficheiro__cada_nome_do_regras_md_esta_no_ficheiro():
    """O REGRAS.md não tem números: cada nome que usa está no regras.toml (o limite mensal da Exa, no config.json), e
    cada valor do ficheiro é usado numa regra."""
    md = (RAIZ / "REGRAS.md").read_text(encoding="utf-8").split("## Valores atuais")[0]
    nomes = set(re.findall(r"`([a-z][a-z0-9_]*)`", md)) - {"regras", "config"}
    assert nomes == set(parametros.NOMES_DOS_VALORES) | {"exa_limite_mensal"}


def test_regras_ficheiro__sem_ficheiro_vale_a_copia_boa_e_avisa(tmp_path):
    texto = (RAIZ / "regras.toml").read_text(encoding="utf-8")
    ficheiro, copia = tmp_path / "regras.toml", tmp_path / "data" / "regras_ok.toml"
    ficheiro.write_text(texto, encoding="utf-8")
    try:
        regras, aviso = regras_mod.carregar(ficheiro, copia)
        assert aviso is None and copia.read_text(encoding="utf-8") == texto  # a cópia boa grava-se
        ficheiro.write_text(re.sub(r"exa_pesquisas = \d+", "exa_pesquisas = dois", texto), encoding="utf-8")
        regras, aviso = regras_mod.carregar(ficheiro, copia)
        assert regras.valores.exa_pesquisas == REGRAS.valores.exa_pesquisas and "última versão boa" in aviso
        ficheiro.unlink()
        regras, aviso = regras_mod.carregar(ficheiro, copia)
        assert "não existe" in aviso
        copia.unlink()
        with pytest.raises(regras_mod.RegrasInvalidas, match="não há uma cópia boa"):
            regras_mod.carregar(ficheiro, copia)
    finally:
        parametros.definir(REGRAS)


def test_regras_ficheiro__valor_em_falta_ou_a_mais_e_erro():
    texto = (RAIZ / "regras.toml").read_text(encoding="utf-8")
    with pytest.raises(regras_mod.RegrasInvalidas, match="faltam valores: por_grupo"):
        regras_mod.interpretar(re.sub(r"(?m)^por_grupo = .*$", "", texto))
    with pytest.raises(regras_mod.RegrasInvalidas, match="desconhecidos: por_grupos"):
        regras_mod.interpretar(texto.replace("por_grupo = 5", "por_grupo = 5\npor_grupos = 5"))
    with pytest.raises(regras_mod.RegrasInvalidas, match="mais do que um tipo"):
        regras_mod.interpretar(texto.replace('flexivel = ["cor da luz"', 'flexivel = ["corrente", "cor da luz"'))


def test_regras_ficheiro__sem_regras_nao_se_pesquisa(monkeypatch):
    """Não há valores de origem no código: sem o regras.toml carregado, o domínio falha com a explicação."""
    monkeypatch.setattr(parametros, "_atual", None)
    with pytest.raises(RuntimeError, match="regras.toml"):
        parametros.v()


def test_regras_ficheiro__tipo_de_cada_caracteristica_e_excecoes_por_material():
    """Uma tabela geral e exceções por tipo de material: na iluminação a potência é flexível, nos cabos a cor é fixa, nas
    fontes a corrente e a potência são mínimas (regras 3.2, 3.3)."""
    r = parametros.atual()
    assert r.tipo("potência", "disjuntor 16A") == "fixa" and r.tipo("cor", "caixa estanque") == "flexível"
    assert r.tipo("potência", "projetor LED 30W") == "flexível" and r.limite("potência", "projetor") == 10
    assert r.tipo("cor", "cabo H07V-K 2,5 azul") == "fixa" and r.tipo("corrente", "fonte 24V 5A") == "mínima"
    assert r.tipo("poder de corte") == "mínima" and r.limite("cor da luz") == 500
    assert r.tipo("uma coisa que não está na tabela") == "fixa"


def test_regras_ficheiro__regras_sem_teste_pelo_numero_citado():
    s = _script_regras()
    md = "## 3. X\n\n3.1 Uma.\n\n3.2 Outra.\n\n4.1 Mais uma.\n"
    assert s.sem_teste(md, '"""Confere (regra 3.1)."""\n"""(regras 3.2 e 4.1)"""') == []
    assert s.sem_teste(md, '"""(regra 3.1)"""') == ["3.2", "4.1"]


# ====================================================================================================================
# LEITURAS
# As leituras e os estados de cada característica da versão 3 do REGRAS.md: fixa, mínima e flexível, intervalos, só o
# máximo, modelos e opções, dimensões, marcas, "para", "sem X" e o estado do produto.
# ====================================================================================================================
from app.dominio.caracteristicas import _ler, estado_lido, MUDA


def _estados(pedido: str, produto: str, **kw) -> dict[str, str]:
    return {m[0]: m[3] for m in comparar(pedido, produto, **kw).medidas}


@pytest.mark.parametrize("texto, tipo, valor", [
    ("Termóstato -20 a +70 °C", "°C", (-20.0, 70.0)), ("temperatura máx. 80 ºC", "°C", (float("-inf"), 80.0)),
    ("Projetor 6000K", "K", (6000.0, 6000.0)), ("tripé de 1,5m de altura", "altura", (1500.0, 1500.0)),
    ("tripé regulável de 0,9 a 1,6 m", "altura", (900.0, 1600.0)), ("tripé até 165 cm", "altura", (float("-inf"), 1650.0)),
    ("alcance até 2 m", "alcance", (float("-inf"), 2000.0)), ("Disjuntor curva C 6-63 A", "A", (6.0, 63.0)),
])
def test_leituras__temperatura_cor_da_luz_altura_e_maximos(texto, tipo, valor):
    """O que só diz o máximo lê-se como (sem mínimo, máximo); "-20 a +70 °C" é um intervalo e não "20 A" (regras 3.10,
    3.12)."""
    c = _ler(texto)
    assert valor in c[tipo] and not (tipo == "°C" and c.get("A"))


def test_leituras__minima_superior_confere_e_mostra_o_pedido():
    """Uma mínima confere se for igual ou superior, e mostra "10 kA, pediu 6 kA" (regras 3.2, 4.10)."""
    c = comparar("Disjuntor 16A 6kA", "Disjuntor 16A 10kA curva C")
    assert c.cumpre is True and not c.diferentes and c.acima == ("10 kA, pediu 6 kA",)
    assert comparar("Caixa IP65", "Caixa estanque IP66").acima == ("IP66, pediu IP65",)


def test_leituras__fontes_corrente_minima_ate_ao_maximo_de_vezes():
    """Numa fonte, a corrente e a potência são mínimas até `fonte_max_vezes` vezes a pedida (regra 3.2)."""
    assert comparar("Fonte 24V 5A", "Fonte de alimentação 24V 10A").acima == ("10 A, pediu 5 A",)
    assert comparar("Fonte 24V 5A", "Fonte de alimentação 24V 20A").diferentes == ("20 A em vez de 5 A",)
    assert comparar("Fonte 24V 120W", "Fonte 24V 100W").diferentes  # abaixo não serve
    assert comparar("Disjuntor 16A", "Disjuntor 20A").diferentes  # fora das fontes a corrente é fixa


def test_leituras__flexivel_muda_dentro_do_limite():
    """Uma flexível muda dentro do limite e não confere fora dele; sem limite, qualquer diferença só muda. Na iluminação
    a potência é flexível; nos cabos a cor é fixa (regras 3.1, 3.2)."""
    assert comparar("Projetor 30W 6000K", "Projetor LED 30W 6500K").muda == ("6500 K em vez de 6000 K",)
    assert comparar("Projetor 30W 6000K", "Projetor LED 30W 4000K").diferentes
    assert comparar("Projetor 30W", "Projetor LED 32W").muda and comparar("Projetor 30W", "Projetor LED 50W").diferentes
    assert comparar("Botoneira azul", "Botoneira preta").muda == ("cor preto em vez de cor azul",)
    assert comparar("Cabo azul 1,5mm2", "Cabo preto 1,5mm2").diferentes


def test_leituras__a_zona_do_produto_chega():
    """Um valor na tabela do produto conta, mesmo que o nome não diga essa característica (regra 3.6)."""
    c = comparar("Fonte 24V", "Fonte de alimentação", "Tensão de saída 12 V", pagina_do_produto=True)
    assert c.diferentes == ("12 V (na página) em vez de 24 V",)


def test_leituras__nome_e_pagina_contraditorios_ficam_por_confirmar():
    """O nome diz 24 V e a tabela do produto diz 12 V: por confirmar, com aviso (regra 3.7)."""
    c = comparar("Fonte 24V", "Fonte de alimentação 24V", "Tensão de saída 12 V", pagina_do_produto=True)
    assert not c.diferentes and c.em_falta and c.avisos == ("Atenção: o nome diz 24 V, a página diz 12 V",)


def test_leituras__medida_sem_rotulo_nunca_exclui():
    """Uma medida em mm sem dizer o que mede que não bate fica por confirmar (regra 3.8)."""
    c = comparar("Tubo 8 mm", "Tubo poliuretano 6 mm")
    assert not c.diferentes and _estados("Tubo 8 mm", "Tubo poliuretano 6 mm")["medida"] == POR_CONFIRMAR


def test_leituras__dimensao_a_mais():
    """Uma dimensão a mais confere e mostra-se; maior ou igual a uma das pedidas, fica por confirmar (regra 3.9)."""
    assert comparar("Caixa 100x100", "Caixa estanque 100x100x50").acima == ("100x100x50, pediu 100x100",)
    assert _estados("Caixa 100x100", "Caixa estanque 100x100x150")["dimensões"] == POR_CONFIRMAR
    assert _estados("Caixa 100x100", "Caixa estanque 100x100x100")["dimensões"] == POR_CONFIRMAR
    assert comparar("Caixa 100x150", "Caixa estanque 100x100x50").diferentes


def test_leituras__medida_regulavel_e_so_o_maximo():
    """Regulável: confere dentro. Só com o máximo: por confirmar se couber; fora, muda no limite da flexível, senão não
    confere (regra 3.10)."""
    pedido = "Projetor 30W 6000K tripé 1,5m"
    assert _estados(pedido, "Projetor 30W 6000K tripé regulável de 0,9 a 1,6 m")["altura"] == CONFERE
    assert _estados(pedido, "Projetor 30W 6000K tripé até 165 cm")["altura"] == POR_CONFIRMAR
    assert _estados(pedido, "Projetor 30W 6000K tripé até 1,4 m")["altura"] == MUDA
    assert _estados(pedido, "Projetor 30W 6000K tripé até 103 cm")["altura"] == NAO_CONFERE


def test_leituras__intervalos_so_cobrem_na_tensao_regulacao_e_funcionamento():
    """Uma tensão de alimentação, uma gama de regulação e uma temperatura de funcionamento cobrem o pedido. Num
    disjuntor, "C 6-63 A" é uma série de modelos. Um pedido de regulação "2,5-4 A" precisa dessa gama; um valor único
    confere dentro dela. Os outros intervalos ficam por confirmar (regra 3.11)."""
    assert _estados("Relé 24 V", "Relé de interface 10-30 V")["tensão"] == CONFERE
    assert _estados("Termóstato 70 °C", "Termóstato -20 a +80 °C")["temperatura"] == CONFERE
    assert _estados("Disjuntor C 16A", "Disjuntor curva C 6-63 A")["corrente"] == POR_CONFIRMAR
    assert _estados("Disjuntor C 80A", "Disjuntor curva C 6-63 A")["corrente"] == NAO_CONFERE
    assert _estados("Relé térmico 2,5-4 A", "Relé térmico LRD 2,5-4 A")["corrente"] == CONFERE
    assert _estados("Relé térmico 2,5-4 A", "Relé térmico LRD 1,6-2,5 A")["corrente"] == NAO_CONFERE
    assert _estados("Relé térmico 3 A", "Relé térmico LRD 2,5-4 A")["corrente"] == CONFERE
    assert _estados("Motor 1 kW", "Motor 0,5-2 kW")["potência"] == POR_CONFIRMAR


def test_leituras__valor_maximo_suportado():
    """"Máx." é mínima na pressão e na temperatura; noutra característica, "até X" é o máximo de uma regulável sem
    mínimo (regra 3.12)."""
    assert _estados("Pressostato 10 bar", "Pressostato pressão máx. 16 bar")["pressão"] == CONFERE
    assert _estados("Pressostato 20 bar", "Pressostato pressão máx. 16 bar")["pressão"] == NAO_CONFERE
    assert _estados("Sensor alcance 1 m", "Sensor fotoelétrico alcance até 2 m")["alcance"] == POR_CONFIRMAR
    assert _estados("Sensor alcance 3 m", "Sensor fotoelétrico alcance até 2 m")["alcance"] == NAO_CONFERE


def test_leituras__opcoes_e_modelos():
    """"/" só diz opções na tensão, AC/DC, PNP/NPN, NO/NC e frequência; noutras, por confirmar. Modelos diferentes:
    por confirmar com "escolha o modelo", e não confere se o pedido não estiver entre eles (regra 3.13)."""
    assert _estados("Bobina 230 V", "Bobina 24/230 V")["tensão"] == CONFERE
    c = comparar("Relé 16 A", "Relé 16/20 A")
    assert not c.diferentes and "não se sabe se são opções" in c.em_falta[0]
    c = comparar("Bobina 230 V", "Bobina disponível em 24 V ou 230 V")
    assert not c.diferentes and "escolha o modelo" in c.em_falta[0]
    assert comparar("Bobina 110 V", "Bobina disponível em 24 V ou 230 V").diferentes


def test_leituras__sem_x_nao_confere():
    """"Com tripé" e o produto diz "sem tripé" ou "tripé vendido à parte": não confere (regra 3.14)."""
    assert comparar("Projetor com tripé", "Projetor LED sem tripé").diferentes == ("sem tripé",)
    assert comparar("Projetor com tripé", "Projetor LED, tripé vendido à parte").diferentes == ("sem tripé",)
    assert not comparar("Projetor com tripé", "Projetor LED com tripé").diferentes


def test_leituras__nomes_antigos_de_marcas():
    """Merlin Gerin é hoje Schneider Electric: confere, com o aviso (regra 3.20)."""
    c = comparar("Disjuntor Merlin Gerin 16A", "Disjuntor 16A", marca="Schneider Electric")
    assert not c.em_falta and not c.diferentes and c.avisos == ("Merlin Gerin é hoje Schneider Electric",)
    assert comparar("Interruptor Bticino", "Interruptor", marca="Legrand").diferentes  # 3.21


def test_leituras__telemecanique_no_comando_e_nos_sensores():
    """Num contactor, Telemecanique é Schneider Electric; num sensor, fica por confirmar, nunca Não serve (regra
    3.22)."""
    c = comparar("Contactor Telemecanique 9A", "Contactor 9A", marca="Schneider Electric")
    assert not c.diferentes and not c.em_falta and c.avisos
    c = comparar("Sensor indutivo Telemecanique", "Sensor indutivo", marca="Schneider Electric")
    assert not c.diferentes and c.em_falta and _estados("Sensor indutivo Schneider", "Sensor indutivo",
                                                         marca="Telemecanique")["marca"] == POR_CONFIRMAR


def test_leituras__para_um_lugar_nao_conta_para_um_produto_e_compativel_com():
    """"Para uso exterior" não conta; "para Raspberry Pi 5" é "compatível com"; fora da lista e sem tipo, marca nem
    modelo, não conta (regra 2.5)."""
    assert not comparar("Cabo para uso exterior 3G2,5", "Cabo H07RN-F 3G2,5").em_falta
    assert _estados("Caixa para Raspberry Pi 5", "Caixa preta").get("compatível com") == POR_CONFIRMAR
    assert not comparar("Luva para soldar", "Luva de proteção").em_falta


def test_leituras__gama_flexivel_so_na_mesma_marca():
    """Outra gama da mesma família muda se for da marca da gama pedida, não confere se for de outra, e fica por
    confirmar sem se saber a marca da gama (regras 2.3, 3.2)."""
    pedido, produto = "Fonte 24V 5A gama SITOP PSU100S", "SITOP PSU100L 24V 5A"
    assert comparar(pedido, produto, marca="Siemens", marca_da_gama="Siemens").muda == ("gama PSU100L em vez de PSU100S",)
    assert comparar(pedido, produto, marca="Mean Well", marca_da_gama="Siemens").diferentes
    assert _estados(pedido, produto, marca="Siemens")["gama"] == POR_CONFIRMAR


@pytest.mark.parametrize("nome, zona, pedido, estado", [
    ("Variador usado", "", "", "usado"), ("Variador", "Estado: Usado", "", "usado"),
    ("Variador", "Pode ser usado em máquinas", "", None), ("Tomada", "socket outlet 16 A", "", None),
    ("Disjuntor", "Produto recondicionado pelo fabricante", "", "recondicionado"),
    ("Disjuntor", "Outlet de fim de série", "", None), ("Disjuntor recondicionado", "", "disjuntor recondicionado", None),
])
def test_leituras__estado_do_produto(nome, zona, pedido, estado):
    """Usado e outlet só no nome ou num campo de estado; recondicionado em toda a zona do produto; "pode ser usado em"
    e "socket outlet" não contam; o pedido que diz o estado aceita-o (regra 4.11)."""
    assert estado_lido(nome, zona, pedido) == estado


# ====================================================================================================================
# resultado: Igual, Falta confirmar, Muito parecido, Não serve; a ordem e o que se mostra (REGRAS.md, secções 4, 5, 11)
# ====================================================================================================================
from app.dominio.regras import chave_ordem, estado_do_produto, ordenar
from app.dominio.modelos import nivel

PROJETOR = "Projetor 30W, 6000K, tripé de 1,5m de altura"


def _resultado(pedido: str, produto: str, codigo: str | None = None, ref: str | None = None, **kw) -> dict:
    """comparar + decidir, como a pesquisa faz a cada linha."""
    c = comparar(pedido, produto, **{k: v for k, v in kw.items() if k in ("marca", "marca_da_gama")})
    return decidir(codigo, bool(codigo) and codigo == ref, False, 0, bool(codigo), c, ref=ref, texto=produto,
                   **{k: v for k, v in kw.items() if k in ("estado", "pagina_lida")})


@pytest.mark.parametrize("pedido, produto, kw, resultado, texto", [
    (PROJETOR, "Projetor LED 30W 6500K com tripé regulável de 0,9 a 1,6 m", {}, MUITO_PARECIDO,
     "Muda: 6500 K em vez de 6000 K."),
    (PROJETOR, "Projetor LED 30W 6000K com tripé até 165 cm", {}, FALTA_CONFIRMAR, "confirme se chega ao pedido"),
    (PROJETOR, "Projetor LED 30W 6000K com tripé até 103 cm", {}, NAO_SERVE, "altura até 1030 mm em vez de altura 1,5 m"),
    ("Fonte 24V 5A", "Fonte de alimentação 24V DC 10A", {}, IGUAL, "10 A, pediu 5 A."),
    ("Fonte 24V 5A", "Fonte de alimentação 24V DC 20A", {}, NAO_SERVE, "20 A em vez de 5 A"),
    ("Fonte 24V 5A gama PSU100S", "Fonte de alimentação SITOP PSU100L 24V DC 5A",
     {"marca": "Siemens", "marca_da_gama": "Siemens"}, MUITO_PARECIDO, "Muda: gama PSU100L em vez de PSU100S."),
    ("Sensor indutivo PNP NO", "Sensor indutivo M12 PNP NC", {}, NAO_SERVE, "NC em vez de NO"),
    ("Disjuntor 16A 6kA", "Disjuntor 1P 16A 10kA curva C", {}, IGUAL, "10 kA, pediu 6 kA."),
    ("Disjuntor 16A 6kA", "Disjuntor 1P 25A 6kA curva C", {}, NAO_SERVE, "25 A em vez de 16 A"),
    ("Eletroválvula G3/8", "Eletroválvula 2/2 vias 3/8 NPT", {}, NAO_SERVE, "3/8 NPT em vez de G3/8"),
    ("Casquilho duplo 3/4", "Double nipple E-3/4-3/4-MS", {}, IGUAL, ""),
    ("Casquilho duplo 3/4", "Double check valve 3/4", {}, FALTA_CONFIRMAR, "Falta confirmar: se é casquilho."),
])
def test_resultado__exemplos_obrigatorios(pedido, produto, kw, resultado, texto):
    """Os exemplos da secção 11 do REGRAS.md (regras 4.1 a 4.4, 4.10, 3.2, 3.10, 3.18)."""
    d = _resultado(pedido, produto, **kw)
    assert d["confianca"] == resultado and texto in (d["duvida"] or ""), d  # um Igual sem nada a dizer não tem dúvida


def test_resultado__codigo_diferente_numa_letra_fica_falta_confirmar():
    """MNH1H-2-3/8-MS pedido, MN1H-2-3/8-MS encontrado: no máximo Falta confirmar, com os dois códigos (regra 4.5;
    exemplo obrigatório da secção 11)."""
    produto = "Electroválvula MN1H-2-3/8-MS 2/2 G3/8"
    d = _resultado("MNH1H-2-3/8-MS", produto, "MNH1H-2-3/8-MS", "MN1H-2-3/8-MS")
    assert d["confianca"] == FALTA_CONFIRMAR and "Pediu MNH1H-2-3/8-MS, encontrei MN1H-2-3/8-MS" in d["duvida"]


def test_resultado__a_gama_so_muda_na_mesma_marca():
    """Outra gama da mesma família: Muito parecido se a marca da gama pedida é a do produto; Não serve se é outra; sem
    se saber a marca da gama, Falta confirmar (regras 2.3, 3.2)."""
    pedido, produto = "Fonte 24V 5A gama PSU100S", "Fonte de alimentação SITOP PSU100L 24V DC 5A"
    assert _resultado(pedido, produto, marca="Siemens", marca_da_gama="Mean Well")["confianca"] == NAO_SERVE
    d = _resultado(pedido, produto, marca="Siemens")
    assert d["confianca"] == FALTA_CONFIRMAR and "confirme a marca" in d["duvida"]


def test_resultado__o_codigo_pedido_nunca_se_exclui():
    """O código pedido com uma característica que não confere fica Falta confirmar, com aviso; nunca Não serve
    (regra 4.6)."""
    produto = "iC60N disjuntor 1P 16A curva C A9F74116"
    d = _resultado("disjuntor A9F74116 25A", produto, "A9F74116", "A9F74116")
    assert d["confianca"] == FALTA_CONFIRMAR and d["alerta"].startswith("Atenção:") and "16 A em vez de 25 A" in d["alerta"]
    [r] = ordenar([{"referencia": "A9F74116", "confianca": d["confianca"], "este": True}])
    assert not r.get("excluido")


def test_resultado__mudam_demais_nao_serve():
    """Mais de `flexiveis_max` características que mudam: Não serve (regras 4.1, 4.3)."""
    from app.dominio.caracteristicas import Comparacao
    muda = ("a em vez de b", "c em vez de d", "e em vez de f")
    for n, esperado in ((2, MUITO_PARECIDO), (3, NAO_SERVE)):
        c = Comparacao(medidas=(("x", "b", "a", MUDA),), muda=muda[:n])
        assert decidir(None, False, False, 0, False, c)["confianca"] == esperado


@pytest.mark.parametrize("kw, resultado, texto", [
    ({"estado": "recondicionado"}, NAO_SERVE, "o produto é recondicionado"),
    ({"estado": "novo ou recondicionado, confirme na página"}, FALTA_CONFIRMAR, "o estado do produto"),
    ({"pagina_lida": False}, FALTA_CONFIRMAR, "a página do produto não foi lida"),
    ({}, IGUAL, "todas as características pedidas conferem"),
])
def test_resultado__estado_e_pagina_nao_lida(kw, resultado, texto):
    """Recondicionado: Não serve; um estado que não se sabe ou a página que não se leu: Falta confirmar (regras 4.1,
    4.2, 4.11)."""
    d = _resultado("Fonte 24V 5A", "Fonte de alimentação 24V DC 5A", **kw)
    assert d["confianca"] == resultado and texto in d["motivo"], d


def test_resultado__estado_do_produto_pelo_nome_ou_pela_loja():
    """O estado lê-se no nome e na zona do produto, ou no que a loja diz; o pedido que o pede não exclui (regra 4.11)."""
    assert estado_do_produto("", "Fonte 24V 5A (recondicionado)", "", "fonte 24V 5A") == "recondicionado"
    assert estado_do_produto("", "Fonte 24V 5A (recondicionado)", "", "fonte 24V 5A recondicionada") == ""
    assert estado_do_produto("", "Fonte 24V 5A", "Pode ser usado em quadros", "fonte 24V 5A") == ""


def _l(ref: str, conf: str, medidas=(), **extra) -> dict:
    return {"referencia": ref, "confianca": conf, "medidas": [list(m) for m in medidas], **extra}


def test_resultado__ordem_por_grupos_e_dentro_do_grupo():
    """Primeiro o código pedido; depois Igual, Falta confirmar, Muito parecido; em cada grupo menos por confirmar, o
    exato antes do superior, o fornecedor habitual; no fim do grupo os esgotados e as linhas sem código. Os Não serve
    ficam no fim, excluídos (regras 5.1 a 5.4, 4.1)."""
    exato = ("corrente", "5 A", "5 A", CONFERE)
    linhas = [
        _l("N-1", NAO_SERVE, [("corrente", "5 A", "20 A", NAO_CONFERE)]),
        _l("M-1", MUITO_PARECIDO, [("cor da luz", "6000 K", "6500 K", MUDA)]),
        _l("F-2", FALTA_CONFIRMAR, [("corrente", "5 A", "", POR_CONFIRMAR), ("tensão", "24 V", "", POR_CONFIRMAR)]),
        _l("", FALTA_CONFIRMAR),
        _l("F-1", FALTA_CONFIRMAR, [("corrente", "5 A", "", POR_CONFIRMAR)]),
        _l("I-3", IGUAL, [exato], esgotado=True),
        _l("I-1", IGUAL, [("corrente", "5 A", "10 A, pediu 5 A", CONFERE)]),
        _l("I-2", IGUAL, [exato], fornecedor="outra.pt"),
        _l("I-S", IGUAL, [exato], fornecedor="loja.sonepar.pt"),
        _l("E-1", FALTA_CONFIRMAR, este=True),
    ]
    out = ordenar(linhas)
    assert [r["referencia"] for r in out] == ["E-1", "I-S", "I-2", "I-1", "I-3", "F-1", "F-2", "", "M-1", "N-1"]
    assert [r["referencia"] for r in out if r.get("excluido")] == ["N-1"]


def test_resultado__mais_n_por_grupo():
    """No máximo `por_grupo` linhas por grupo à vista; as outras ficam em "mais N". O código pedido não conta
    (regra 5.6)."""
    out = ordenar([_l("E", IGUAL, este=True)] + [_l(f"I-{i}", IGUAL) for i in range(7)] + [_l("F", FALTA_CONFIRMAR)])
    assert [r["referencia"] for r in out if r.get("mais")] == ["I-5", "I-6"]
    assert not out[0].get("mais") and not out[-1].get("mais")


def test_resultado__nomes_antigos():
    """exato e provável são Igual; a confirmar e opção, Falta confirmar; alternativa, Muito parecido (regra 4.12).
    ordenar passa as linhas guardadas com os nomes antigos para os novos."""
    assert [nivel(x) for x in ("exato", "provável", "a confirmar", "opção", "alternativa", NAO_SERVE)] == [
        IGUAL, IGUAL, FALTA_CONFIRMAR, FALTA_CONFIRMAR, MUITO_PARECIDO, NAO_SERVE]
    assert [r["confianca"] for r in ordenar([_l("A", "alternativa"), _l("B", "provável")])] == [IGUAL, MUITO_PARECIDO]


def test_resultado__varios_iguais_continuam_iguais():
    """Vários Igual sem código pedido: todos continuam Igual, com quantos são e o que os distingue (regra 4.4)."""
    pedido = "fonte 24V 5A"
    out = rank_candidates([candidate(pedido, None, ref, marca, "f", nome, f"https://x/{ref}", score=0.9 - i / 10)
                           for i, (ref, nome, marca) in enumerate(FONTES_24V_5A)], pedido)
    assert {r["confianca"] for r in out} == {IGUAL} and all("3 produtos servem" in r["duvida"] for r in out)


def test_resultado__a_pesquisa_na_web_para_no_primeiro_igual():
    """Um Igual: não se chama a Exa; só Falta confirmar: fica o botão; Muito parecido ou nada: chama (regra 6.1)."""
    assert quando_chamar([_l("A", IGUAL), _l("B", MUITO_PARECIDO)]) == NAO
    assert quando_chamar([_l("A", FALTA_CONFIRMAR)]) == BOTAO
    assert quando_chamar([_l("A", MUITO_PARECIDO), _l("B", FALTA_CONFIRMAR, opcao=True)]) == CHAMAR


def test_resultado__a_semelhanca_so_desempata():
    """A semelhança das palavras não muda o grupo: um Falta confirmar muito parecido no nome fica depois de um Igual
    pouco parecido (regras 4.7, 5.3)."""
    out = ordenar([_l("PARECIDO", FALTA_CONFIRMAR, score=0.99), _l("IGUAL", IGUAL, score=0.1)])
    assert [r["referencia"] for r in out] == ["IGUAL", "PARECIDO"]
    assert chave_ordem(_l("X", IGUAL, score=0.1)) == chave_ordem(_l("Y", IGUAL, score=0.99))


def test_avaliacao__igual_errado():
    """Igual errado: a 1.ª linha é Igual e não é a certa, ou uma linha Igual é uma das erradas do pedido. Um Não serve
    à frente não conta para a posição (regra 10.4)."""
    caso = av.Caso("p", ["A-1"])
    a = av.avaliar_caso(caso, [_r("X", IGUAL), _r("A-1", IGUAL)])
    assert (a.igual_errado, a.causa, a.posicao) == (True, av.NIVEL, 2)
    a = av.avaliar_caso(av.Caso("p", ["A-1"], erradas={"Y": "outra tensão"}), [_r("A-1", FALTA_CONFIRMAR), _r("Y", IGUAL)])
    assert (a.igual_errado, a.causa, a.posicao) == (True, av.NIVEL, 1)
    a = av.avaliar_caso(caso, [{**_r("X", NAO_SERVE), "excluido": True}, _r("A-1", IGUAL)])
    assert (a.igual_errado, a.causa, a.posicao) == (False, None, 1)


def test_avaliacao__certa_excluida():
    """Certa excluída: a certa só está entre os Não serve. Conta à parte e o texto diz que tem de ser 0 (regra 10.4)."""
    rel = av.Relatorio([av.avaliar_caso(av.Caso("p", ["A-1"]),
                                        [_r("X", FALTA_CONFIRMAR), {**_r("A-1", NAO_SERVE), "excluido": True}])])
    [a] = rel.casos
    assert (a.certa_excluida, a.causa, a.posicao) == (True, av.EXCLUIDA, None)
    assert rel.contas()["certa_excluida"] == 1 and "Certa excluída: 1  (tem de ser 0)" in av.texto(rel)


def test_leituras__numeros_dentro_de_um_codigo_nao_sao_medidas():
    """Os números dentro de um código nunca confirmam nem contradizem uma medida, no pedido e no produto; as designações
    de roscas e cabos, reconhecidas pelo formato, leem-se, também dentro de um código (regra 3.24)."""
    psu = "SITOP PSU100S 24 V/5 A 6EP1333-2BA20"
    assert _estados("6EP1333-2BA20 fonte 24V 20A", psu)["corrente"] == NAO_CONFERE  # o "20" de 2BA20 não confirma
    assert "número sem unidade" not in _estados("fonte 24V 5A", psu)
    assert comparar("Festo MNH1H-2-3/8-MS", "Electroválvula Festo").em_falta == ()  # nem 3/8" nem "número 2"
    c = comparar("Festo MNH1H-2-3/8-MS", "Electroválvula Festo")
    assert decidir("MNH1H-2-3/8-MS", True, False, 0, True, c, ref="MNH1H 2-3/8 MS")["confianca"] == IGUAL
    assert {k for k in _ler("Festo PUN-12X2-BL") if not k.startswith("_")} == set()
    assert _ler("racor QS-G1/4-8")["rosca"] == {"G1/4"} and _ler("sensor M12 PNP")["rosca"] == {"M12"}
    assert _ler("cabo H07V-K 3G2,5")["condutores"] == {"3G2,5"} and _ler("cabo XV-3G2,5-100")["condutores"] == {"3G2,5"}
    assert _ler("disjuntor 5SY4116-7 1P C16")["A"] == {(16.0, 16.0)}
    # um código tem um pedaço com letras e algarismos juntos, ou 6 algarismos: "DC/10", "2-wire" e "QS-8" não são
    assert _ler("fonte 24 V DC/10 A")["A"] == {(10.0, 10.0)} and _ler("sensor NPN, 2-wire")["fios"] == {"2"}


def test_avaliacao__sem_resposta_gravada_nao_e_erro(tmp_path):
    """Um pedido sem resposta gravada aparece como "sem resposta gravada; corra --atualizar": não conta como "não
    encontrou" nem como "piorou" (regra 10.5). O transporte gravado conta esses pedidos."""
    from app.infra.gravacao_http import SemCache, TransporteGravado
    t = TransporteGravado(tmp_path)
    with httpx.Client(transport=t) as cl, pytest.raises(SemCache):
        cl.get("https://site.pt/nao-gravado")
    assert t.sem_resposta == 1

    def pesquisar(p):
        if p == "sem":
            t.sem_resposta += 1  # como a pesquisa, que apanha o erro e devolve nada
            return []
        return [_r("A-1", IGUAL)]
    rel = av.avaliar([av.Caso("com", ["A-1"]), av.Caso("sem", ["B-1"])], pesquisar, sem_resposta=lambda: t.sem_resposta)
    assert [a.causa for a in rel.casos] == [None, av.SEM_RESPOSTA]
    c = rel.contas()
    assert (c["nao_encontrou"], c["sem_resposta"], c["causas"]) == (0, 1, {})
    antes = {"com": {"posicao": 1, "causa": None}, "sem": {"posicao": 1, "causa": None}}
    assert av.comparar(rel.estado(), antes) == {"melhorou": [], "piorou": []}
    texto = av.texto(rel, antes)
    assert "[sem resposta gravada; corra --atualizar] sem" in texto and "não encontrou: 0" in texto

# ====================================================================================================================
# USO
# A página Uso das Definições: pedidos e tokens dos motores e pesquisas na Exa, contados por dia neste computador, para
# haver uma referência (pastas temporárias, sem rede).
# ====================================================================================================================
from datetime import date, datetime, timezone

from app.dominio.portas import MetricaPedido
from app.servicos.uso import estado_do_motor, hora_da_california, intervalo, proxima_reposicao, resumir
from app.ui.settings_dialog import PAGINAS


def _dia_de(relogio) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(relogio()))


def test_uso__motores_contam_pedidos_e_tokens_por_dia_e_modelo(tmp_path):
    relogio = Relogio()
    u = UsoMotores(tmp_path / "motores", relogio)
    u.pedido("gemini-3.8-flash", 1000, 200, False)
    u.pedido("gemini-3.8-flash", None, None, True)  # falhou: conta para o limite do serviço, sem tokens
    u.pedido("gemini-3.5-flash-lite", 300, 50, False)
    u.pesquisa()
    hoje = _dia_de(relogio)
    assert u.dias() == {hoje: {"pesquisas": 1, "modelos": {
        "gemini-3.8-flash": {"pedidos": 2, "falhados": 1, "entrada": 1000, "saida": 200},
        "gemini-3.5-flash-lite": {"pedidos": 1, "falhados": 0, "entrada": 300, "saida": 50}}}}
    relogio.t += 86400
    u.pedido("gemini-3.8-flash", 10, 5, False)
    assert u.dias()[_dia_de(relogio)] == {"modelos": {"gemini-3.8-flash": {"pedidos": 1, "falhados": 0, "entrada": 10,
                                                                            "saida": 5}}}
    assert UsoMotores(tmp_path / "motores", relogio).dias() == u.dias()  # fica no disco


def test_uso__ficam_so_os_ultimos_dias(tmp_path, monkeypatch):
    monkeypatch.setattr(uso_motores, "DIAS_GUARDADOS", 2)
    monkeypatch.setattr(uso_exa, "DIAS_GUARDADOS", 2)
    relogio = Relogio()
    u, exa, dias = UsoMotores(tmp_path / "motores", relogio), UsoExa(tmp_path / "exa", relogio), []
    for _ in range(3):
        u.pesquisa()
        exa.contar()
        dias.append(_dia_de(relogio))
        relogio.t += 86400
    assert sorted(u.dias()) == sorted(exa.dias()) == dias[1:]
    assert exa.usadas() == 3  # o contador do mês (o do limite) não perde nada


def test_uso__ficheiro_estragado_ou_sem_disco_nao_impede_nada(tmp_path, monkeypatch):
    (tmp_path / "motores").mkdir()
    (tmp_path / "motores" / "uso.json").write_text('{"2026-12-17": 3, "lixo": {}}', encoding="utf-8")
    u = UsoMotores(tmp_path / "motores")
    assert u.dias() == {}
    u.pedido("m", 1, 2, False)
    assert [d["modelos"]["m"]["pedidos"] for d in u.dias().values()] == [1]
    (tmp_path / "motores" / "uso.json").write_text("estragado", encoding="utf-8")
    assert u.dias() == {}

    def sem_disco(*_a):
        raise OSError("disco cheio")
    monkeypatch.setattr(uso_motores, "gravar", sem_disco)
    u.pedido("m", 1, 2, False)  # a pesquisa continua: só não fica contado
    u.pesquisa()


def test_uso__a_exa_conta_tambem_por_dia(tmp_path):
    relogio = Relogio()
    uso = UsoExa(tmp_path / "exa", relogio)
    uso.contar()
    relogio.t += 86400
    uso.contar()
    uso.contar()
    assert uso.usadas() == 3 and sorted(uso.dias().values()) == [1, 2]
    assert UsoExa(tmp_path / "vazia", relogio).dias() == {}


def test_uso__o_registo_das_metricas_conta_cada_tentativa_e_cada_pesquisa(tmp_path, monkeypatch):
    import app.llm.openai_compat as oc
    monkeypatch.setattr(oc, "_CHEIO", {})
    u = UsoMotores(tmp_path / "motores")

    def responder(req):
        if b"principal" in req.content:
            return httpx.Response(503, text="sobrecarregado")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    p = OpenAICompatProvider(OpenAIConfig(nome="X", base_url="https://x.pt/v1", modelo="principal",
                                          modelo_reserva="reserva"), "chave",
                             transport=httpx.MockTransport(responder), metricas=logs.RegistoMetricas(u))
    p.complete_json("s", "u", {})
    logs.RegistoMetricas(u).pesquisa(MetricaPesquisa("i", "low", "disjuntor"))
    (dia,) = u.dias().values()
    assert dia["pesquisas"] == 1
    assert dia["modelos"]["principal"] == {"pedidos": 1, "falhados": 1, "entrada": 0, "saida": 0}
    assert dia["modelos"]["reserva"] == {"pedidos": 1, "falhados": 0, "entrada": 7, "saida": 3}
    logs.RegistoMetricas().pedido_motor(MetricaPedido("outro", 0.1, 5, 5))  # sem contador: só o registo
    assert [sorted(d["modelos"]) for d in u.dias().values()] == [["principal", "reserva"]]


def test_uso__a_app_conta_e_os_testes_nao_contam_no_verdadeiro():
    assert uso_motores.PASTA != uso_motores.DATA_DIR / "motores"
    assert isinstance(ligacoes().metricas.uso, UsoMotores)  # as pesquisas
    s = definicoes(Config())
    assert isinstance(s.lig.uso_motores, UsoMotores) and isinstance(s.lig.uso_descoberta, UsoExa)
    for motor in ("claude", "openai"):  # cada pedido a um motor, também nas perguntas e no teste de ligação
        assert isinstance(s.motor(motor).metricas.uso, UsoMotores)


def test_uso__resumo_por_periodo():
    hoje = date(2026, 12, 17)
    motores = {
        "2026-12-17": {"pesquisas": 2, "modelos": {
            "gemini-a": {"pedidos": 3, "falhados": 1, "entrada": 1000, "saida": 100},
            "gemini-b": {"pedidos": 1, "falhados": 0, "entrada": 200, "saida": 20}}},
        "2026-12-11": {"pesquisas": 1, "modelos": {"gemini-a": {"pedidos": 2, "entrada": 500, "saida": 50}}},
        "2026-12-10": {"pesquisas": 1, "modelos": {"gemini-a": {"pedidos": 1, "entrada": 100, "saida": 10}}},
        "2026-11-30": {"pesquisas": 4, "modelos": {"claude-x": {"pedidos": 4, "entrada": 4000, "saida": 400}}},
        "estragado": {"pesquisas": 9}, "2026-12-01": "x",
    }
    exa = {"2026-12-17": 2, "2026-12-01": 1, "2026-11-02": 5, "lixo": 7}
    r = resumir(motores, exa, hoje, exa_mes=7, exa_limite=1000)
    t = r.periodos["Hoje"]
    assert (t.pedidos, t.falhados, t.entrada, t.saida, t.pesquisas, t.exa) == (4, 1, 1200, 120, 2, 2)
    assert t.tokens == 1320 and t.por_pesquisa(t.tokens) == 660 and t.por_pesquisa(t.exa) == 1
    t = r.periodos["Últimos 7 dias"]  # de 11 a 17: o dia 10 fica de fora
    assert (t.pedidos, t.entrada, t.pesquisas, t.exa) == (6, 1700, 3, 2)
    t = r.periodos["Este mês"]
    assert (t.pedidos, t.entrada, t.pesquisas, t.exa) == (7, 1800, 4, 3)
    t = r.periodos["Mês passado"]
    assert (t.pedidos, t.entrada, t.saida, t.pesquisas, t.exa) == (4, 4000, 400, 4, 5)
    assert list(r.periodos) == ["Hoje", "Últimos 7 dias", "Este mês", "Mês passado"]
    # por modelo, só os usados este mês, o mais usado primeiro
    assert [(u.modelo, u.hoje.pedidos, u.mes.pedidos, u.mes.tokens) for u in r.modelos] == [
        ("gemini-a", 3, 6, 1760), ("gemini-b", 1, 1, 220)]
    assert (r.exa_mes, r.exa_limite, r.desde) == (7, 1000, date(2026, 11, 2))
    vazio = resumir({}, {}, hoje)
    assert vazio.desde is None and vazio.modelos == [] and vazio.periodos["Hoje"].por_pesquisa(0) is None
    assert intervalo("Mês passado", date(2027, 1, 5)) == (date(2026, 12, 1), date(2026, 12, 31))


def test_uso__pagina_nas_definicoes_mostra_motores_e_exa(qapp):
    def linha(t, i=0):
        return [t.item(i, j).text() for j in range(t.columnCount())]

    d = SettingsDialog(definicoes(Config()), aba=PAGINAS.index("Uso"))
    assert d.tabs.tabText(d.tabs.currentIndex()) == "Uso"
    assert d.uso_desde.text().startswith("Ainda não há nada contado")
    assert linha(d.uso_motores) == ["Hoje", "0", "0", "0", "0", "0", "-"]
    assert d.uso_modelos.item(0, 0).text() == "Ainda sem pedidos aos motores este mês."
    UsoMotores().pedido("gemini-3.8-flash", 12000, 345, False)  # o contador da app (numa pasta temporária)
    UsoMotores().pedido("gemini-3.8-flash", None, None, True)
    UsoMotores().pesquisa()
    UsoExa().contar()
    d.tabs.setCurrentIndex(0)
    d.tabs.setCurrentIndex(PAGINAS.index("Uso"))  # ao voltar à página, os números são os de agora
    assert d.uso_desde.text().startswith(f"Contado neste computador desde {date.today():%d/%m/%Y}.")
    assert linha(d.uso_motores) == ["Hoje", "2", "1", "12 000", "345", "1", "12 345"]
    assert [linha(d.uso_motores, i)[0] for i in range(4)] == ["Hoje", "Últimos 7 dias", "Este mês", "Mês passado"]
    assert linha(d.uso_modelos) == ["gemini-3.8-flash", "2", "12 345", "2", "12 345"]
    assert d.uso_exa_limite.text() == "Exa: 1 de 1000 este mês, neste computador."
    assert (d.uso_exa_barra.value(), d.uso_exa_barra.maximum()) == (1, 1000)
    assert linha(d.uso_exa) == ["Hoje", "1", "1,0"]
    d.deleteLater()



def test_uso__limite_por_dia_nas_definicoes_e_no_config(qapp, tmp_path):
    d = SettingsDialog(definicoes(Config()))
    assert (d.o_limite.value(), d.o_limite_reserva.value()) == (0, 0) and d.o_limite.specialValueText() == "não indicado"
    d.o_preset.setCurrentText("Google Gemini (gratuito)")  # o plano gratuito: 20 por dia ao principal
    assert (d.o_limite.value(), d.o_limite_reserva.value()) == (20, 0)
    d.o_limite_reserva.setValue(1000)
    d._collect()
    assert (d.cfg.openai.limite_dia, d.cfg.openai.limite_dia_reserva) == (20, 1000)
    d.cfg.save(tmp_path / "c.json")
    c = Config.load(tmp_path / "c.json")
    assert (c.openai.limite_dia, c.openai.limite_dia_reserva) == (20, 1000)
    (tmp_path / "c.json").write_text('{"openai": {"limite_dia": "muitos", "limite_dia_reserva": -5}}', encoding="utf-8")
    c = Config.load(tmp_path / "c.json")  # escrito à mão e estragado: não indicado
    assert (c.openai.limite_dia, c.openai.limite_dia_reserva) == (0, 0)
    d.deleteLater()


def test_uso__limites_por_dia_no_resumo():
    hoje = date(2026, 12, 17)
    motores = {"2026-12-17": {"modelos": {"gemini-a": {"pedidos": 5}}},
               "2026-12-16": {"modelos": {"gemini-b": {"pedidos": 9}}}}
    r = resumir(motores, {}, hoje, limites=[("G, modelo principal", "gemini-a", 20), ("G, modelo de reserva", "gemini-b", 50),
                                            ("sem limite", "gemini-c", 0), ("sem modelo", "", 10)])
    assert [(x.rotulo, x.modelo, x.usados, x.limite) for x in r.limites] == [
        ("G, modelo principal", "gemini-a", 5, 20), ("G, modelo de reserva", "gemini-b", 0, 50)]  # os de ontem não contam
    assert not r.limites[0].perto and not r.limites[0].atingido
    r = resumir(motores, {}, hoje, limites=[("G", "gemini-a", 6)])
    assert r.limites[0].perto and not r.limites[0].atingido  # 5 de 6: mais de 80%
    r = resumir(motores, {}, hoje, limites=[("G", "gemini-a", 5)])
    assert r.limites[0].atingido


def test_uso__pagina_mostra_os_pedidos_de_hoje_contra_o_limite(qapp):
    from app.ui.theme import DANGER, WARN
    cfg = Config(openai=OpenAIConfig(nome="Google Gemini", modelo="gemini-3.8-flash",
                                     modelo_reserva="gemini-3.5-flash-lite", limite_dia=20))
    for _ in range(16):
        UsoMotores().pedido("gemini-3.8-flash", 100, 10, False)
    d = SettingsDialog(definicoes(cfg), aba=PAGINAS.index("Uso"))
    (texto, barra), (texto_reserva, barra_reserva) = d.uso_limites
    assert re.fullmatch(r"Google Gemini, modelo principal \(gemini-3\.8-flash\): 16 de 20 pedidos hoje\. Faltam 4; "
                        r"repõe às \d\d:\d\d\.", texto.text())
    assert (barra.value(), barra.maximum()) == (16, 20) and WARN in texto.styleSheet()  # perto do limite
    assert texto_reserva.isHidden() and barra_reserva.isHidden()  # reserva sem limite indicado
    d.o_limite_reserva.setValue(1000)  # ainda por guardar: a página Uso já o usa
    for _ in range(4):
        UsoMotores().pedido("gemini-3.8-flash", None, None, True)  # recusados por limite: também contam
    d.tabs.setCurrentIndex(0)
    d.tabs.setCurrentIndex(PAGINAS.index("Uso"))
    assert re.search(r": 20 de 20 pedidos hoje\. Chegou ao limite; repõe às \d\d:\d\d\.$", texto.text())
    assert DANGER in texto.styleSheet() and barra.value() == 20
    assert not texto_reserva.isHidden() and texto_reserva.text() == (
        "Google Gemini, modelo de reserva (gemini-3.5-flash-lite): 0 de 1 000 pedidos hoje. Faltam 1 000; "
        f"repõe às {texto.text()[-6:-1]}.")
    d.deleteLater()


def test_uso__o_dia_do_limite_e_o_da_california():
    """O Gemini repõe o limite por dia à meia-noite da Califórnia (-8 h; -7 h com a hora de verão de lá): em Lisboa,
    às 8:00. Os pedidos de hoje contam-se nesse dia, e não no de cá."""
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
    assert hora_da_california(utc(2026, 12, 17, 7, 59)) == datetime(2026, 12, 16, 23, 59)
    assert hora_da_california(utc(2026, 7, 1, 7, 0)) == datetime(2026, 7, 1, 0, 0)  # hora de verão
    assert hora_da_california(utc(2026, 3, 8, 10, 0)).hour == 3 and hora_da_california(utc(2026, 3, 8, 9, 59)).hour == 1
    assert hora_da_california(utc(2026, 11, 1, 8, 59)).hour == 1 and hora_da_california(utc(2026, 11, 1, 9, 0)).hour == 1
    assert proxima_reposicao(utc(2026, 12, 17, 15, 0)) == utc(2026, 12, 18, 8, 0)
    assert proxima_reposicao(utc(2026, 12, 17, 7, 0)) == utc(2026, 12, 17, 8, 0)
    horas = {"2026-12-17T07Z": {"g": {"pedidos": 5}},   # 23h de 16/12 na Califórnia: o dia anterior
             "2026-12-17T09Z": {"g": {"pedidos": 3}}, "2026-12-17T20Z": {"g": {"pedidos": 2}}}
    r = resumir({"2026-12-17": {"modelos": {"g": {"pedidos": 10}}}}, {}, date(2026, 12, 17), limites=[("G", "g", 20)],
                horas=horas, agora=utc(2026, 12, 17, 21, 0), local=lambda d: d)
    assert (r.limites[0].usados, r.limites[0].faltam) == (5, 15) and r.repoe == utc(2026, 12, 18, 8, 0)


def test_uso__conta_as_sobrecargas_por_hora(tmp_path):
    """Cada pedido fica também na hora (UTC) em que se fez, com as sobrecargas (503, tempo esgotado); o limite da conta
    (429) não é sobrecarga."""
    relogio = Relogio()
    u = UsoMotores(tmp_path / "motores", relogio)
    registo = logs.RegistoMetricas(u)
    registo.pedido_motor(MetricaPedido("g", 1.0, erro="Sobrecarga", http=503))
    registo.pedido_motor(MetricaPedido("g", 1.0, erro="APITimeoutError"))
    registo.pedido_motor(MetricaPedido("g", 1.0, erro="Limite", http=429))
    registo.pedido_motor(MetricaPedido("g", 1.0, 10, 5))
    hora = time.strftime("%Y-%m-%dT%HZ", time.gmtime(relogio.t))
    assert u.horas() == {hora: {"g": {"pedidos": 4, "sobrecarga": 2}}}
    assert list(u.dias()) == [_dia_de(relogio)] and u.dias()[_dia_de(relogio)]["modelos"]["g"]["pedidos"] == 4


def test_uso__melhores_horas_do_motor(qapp):
    """Por faixas de 4 horas (as deste computador), nos últimos 30 dias: os pedidos e a parte com sobrecarga. A melhor
    faixa só se diz com pedidos que cheguem."""
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
    horas = {"2026-12-16T09Z": {"g": {"pedidos": 10, "sobrecarga": 1}},
             "2026-12-16T17Z": {"g": {"pedidos": 10, "sobrecarga": 6}},
             "2026-12-16T01Z": {"g": {"pedidos": 2, "sobrecarga": 0}},     # poucos: não conta para a melhor
             "2026-10-01T09Z": {"g": {"pedidos": 50, "sobrecarga": 50}}}   # há mais de 30 dias: fora
    r = resumir({}, {}, date(2026, 12, 17), horas=horas, agora=utc(2026, 12, 17, 12, 0), local=lambda d: d)
    assert [(f.de, f.pedidos, f.sobrecarga) for f in r.faixas] == [(0, 2, 0), (4, 0, 0), (8, 10, 1), (12, 0, 0),
                                                                    (16, 10, 6), (20, 0, 0)]
    assert r.faixas[0].parte is None and r.melhor_faixa().de == 8
    assert resumir({}, {}, date(2026, 12, 17), horas={}).melhor_faixa() is None
    d = SettingsDialog(definicoes(Config()), aba=PAGINAS.index("Uso"))
    assert d.uso_melhor.text().startswith("Ainda há poucos pedidos") and d.uso_faixas.rowCount() == 6
    for _ in range(5):
        UsoMotores().pedido("g", 1, 1, True, sobrecarga=True)
    d.tabs.setCurrentIndex(0)
    d.tabs.setCurrentIndex(PAGINAS.index("Uso"))
    assert d.uso_melhor.text().startswith("Menos sobrecargas entre as ") and "(100% dos pedidos)" in d.uso_melhor.text()
    d.deleteLater()


def test_uso__estado_do_motor_na_barra_de_cima():
    """Pronto, Sobrecarregado (em pausa, ou metade dos pedidos da última hora sem resposta) ou Limite do dia; com o
    limite indicado, quantos pedidos faltam."""
    utc = lambda *a: datetime(*a, tzinfo=timezone.utc)
    agora = utc(2026, 12, 17, 12, 30)

    def resumo(pedidos, sobrecarga, limite=20):
        horas = {"2026-12-17T12Z": {"g": {"pedidos": pedidos, "sobrecarga": sobrecarga}},
                 "2026-12-17T09Z": {"g": {"pedidos": 5, "sobrecarga": 5}}}  # há mais de uma hora: não é "agora"
        return resumir({}, {}, date(2026, 12, 17), limites=[("G", "g", limite)], horas=horas, agora=agora,
                       local=lambda d: d)
    e = estado_do_motor(resumo(3, 1), "g", pausado=False)
    assert (e.texto, e.aviso, e.contagem) == ("Pronto", False, "Faltam 12 de 20") and "Repõe às 08:00." in e.dica
    assert estado_do_motor(resumo(3, 1), "g", pausado=True).texto == "Sobrecarregado"
    e = estado_do_motor(resumo(4, 2), "g", pausado=False)
    assert (e.texto, e.aviso) == ("Sobrecarregado", True) and "2 de 4 pedidos" in e.dica
    assert estado_do_motor(resumo(1, 1), "g", pausado=False).texto == "Pronto"  # um pedido só não diz nada
    e = estado_do_motor(resumo(3, 0, limite=8), "g", pausado=False)
    assert (e.texto, e.contagem) == ("Limite do dia", "Faltam 0 de 8")
    assert estado_do_motor(resumo(3, 0), "outro", pausado=False).contagem == ""  # sem limite indicado


def test_janela__barra_de_cima_mostra_o_motor_e_a_exa(janela_medida, monkeypatch):
    """Ao lado do motor: o estado e quantos pedidos faltam hoje. Por baixo do botão da Exa: a parte do limite do mês
    já gasta, em percentagem."""
    from types import SimpleNamespace
    w = janela_medida(PORTATIL_1080_150)
    monkeypatch.setattr(w.definicoes, "motor", lambda m: SimpleNamespace(
        configured=lambda: True, modelo="gemini-x", supports_vision=lambda: False))
    w.cfg.openai.modelo, w.cfg.openai.limite_dia, w.cfg.exa.limite_mensal = "gemini-x", 20, 10
    for _ in range(5):
        UsoMotores().pedido("gemini-x", 10, 5, False)
    for _ in range(3):
        UsoExa().contar()
    w.atualizar_uso()
    processar()
    assert w.engine_status.text() == "Pronto" and w.uso_motor.text() == "Faltam 15 de 20" and w.uso_motor.isVisible()
    assert w.barra_exa.value() == 30 and w.barra_exa.text() == "30%" and "3 de 10" in w.barra_exa.toolTip()
    assert w.b_exa.text().strip() == "Web (Exa)  3/10"  # o número por extenso: o da barra, a 6 pt, não se lia
    b, barra = w.b_exa.mapTo(w, QPoint(0, 0)), w.barra_exa.mapTo(w, QPoint(0, 0))
    assert barra.y() > b.y() + w.b_exa.height() - 2 and abs(barra.x() - b.x()) < 4  # logo por baixo do botão
    PAUSA.pausar(60)
    w.atualizar_uso()
    assert w.engine_status.text() == "Sobrecarregado" and w.engine_status.objectName() == "PillWarn"
    PAUSA.retomar()


# ====================================================================================================================
# TABELA
# Os resultados: as caixas escolhem as linhas (Guardar e Rejeitar), o resultado é uma etiqueta de cor, os links são
# ícones e só se mostram as colunas que ajudam (as outras no menu Colunas).
# ====================================================================================================================
def test_tabela__caixas_servem_para_guardar_e_rejeitar(win, tmp_path):
    """Uma só maneira de escolher linhas: as caixas. Guardar conta só as que têm referência; Rejeitar conta todas e
    grava o motivo escolhido no botão. "Outro motivo..." cancelado não rejeita."""
    v = win.vista()
    v.casos_avaliacao = tmp_path / "avaliacao.csv"
    com = linha("tubo pneumático 12 mm", "provável")
    sem = {**not_found("tubo pneumático 12 mm"), "referencia": "", "confianca": OPCAO, "origem": "exa",
           "link": "https://www.fabricante.pt/p/1"}
    v.t_main.add_results([com, sem])
    assert v.t_main.table.selectionMode() == QAbstractItemView.SingleSelection
    for i in (0, 1):
        v.t_main.table.item(i, 0).setCheckState(Qt.Checked)
    assert v.b_val.text().strip() == "Guardar marcadas (1)" and v.b_rej.text().strip() == "Rejeitar marcadas (2)"
    assert [a.text() for a in v.menu_rejeitar.actions()] == [*MOTIVOS, OUTRO_MOTIVO, "Sem motivo"]
    v.t_main.pedir_motivo = lambda _r: ""
    v.reject_checked(OUTRO_MOTIVO)
    assert not com["_estado"] and not sem["_estado"]
    next(a for a in v.menu_rejeitar.actions() if a.text() == "Outra medida").trigger()
    assert (com["_estado"], sem["_estado"]) == ("rejeitado", "rejeitado")
    assert {x["motivo"] for x in v.db.rejected()} == {"Outra medida"}
    assert v.status.text().startswith("2 referência(s) rejeitada(s).") and not v.b_rej.isEnabled()
    rejeitar = next(m for m in win.menus if m.title() == "&Resultados").actions()[1]
    assert rejeitar.text() == "Rejeitar marcadas" and rejeitar.menu() is not None


def test_tabela__so_as_colunas_que_ajudam(qapp):
    """Por omissão: Resultado, Referência, Descrição, Marca, Preço, Fornecedor e Links. Material pedido só numa lista,
    Qtd. só com quantidades, Motor ao comparar, Dúvida a pedido; o menu Colunas manda mais do que a regra."""
    t = ResultsTable()
    visiveis = lambda: [k for k in COLUNAS_TABELA[1:] if t.coluna_visivel(k)]
    t.add_results([{**linha("disjuntor 16A", IGUAL), "preco": "12,50 €", "data": "2026-12-17"}])
    assert visiveis() == ["confianca", "referencia", "descricao", "marca", "preco", "fornecedor", "link"]
    assert t.table.item(0, COLUNAS_TABELA.index("preco")).text() == "12,50 €"  # a data fica na dica
    assert "2026-12-17" in t.table.item(0, COLUNAS_TABELA.index("preco")).toolTip()
    t.add_results([{**linha("cabo 3G1.5", IGUAL, "C-1"), "quantidade": 10}])
    assert visiveis()[:3] == ["pedido", "quantidade", "confianca"]
    t.mostrar_motor(True)
    assert t.coluna_visivel("motor")
    t.a_colunas["duvida"].setChecked(True)
    t.a_colunas["pedido"].setChecked(False)
    t.clear()
    t.add_results([linha("a", IGUAL), linha("b", IGUAL, "X")])  # a escolha à mão fica
    assert t.coluna_visivel("duvida") and not t.coluna_visivel("pedido")
    t.deleteLater()


def test_tabela__resultado_e_etiqueta_de_cor(qapp):
    """O resultado é uma etiqueta (fundo e texto na cor dele); a dica junta o porquê e a dúvida."""
    from app.ui import theme
    t = ResultsTable()
    t.resize(1000, 300)
    t.add_results([{**linha("disjuntor 16A", IGUAL), "porque": "Tudo confere.", "duvida": "Ver a curva."}])
    t.show()
    processar()
    it = t.table.item(0, C_RESULTADO)
    assert it.text() == IGUAL and it.toolTip() == "Tudo confere.\nDúvida: Ver a curva."
    img = t.table.viewport().grab(t.table.visualItemRect(it)).toImage()
    alvo = QColor(theme.OK)
    perto = [(x, y) for x in range(img.width()) for y in range(img.height())
             if max(abs(img.pixelColor(x, y).red() - alvo.red()), abs(img.pixelColor(x, y).green() - alvo.green()),
                    abs(img.pixelColor(x, y).blue() - alvo.blue())) < 40]
    assert len(perto) > 10
    t.close()
    t.deleteLater()


def test_tabela__links_abrem_com_um_clique(qapp):
    """Página e datasheet são dois ícones; um clique abre (dois cliques seguidos não abrem duas vezes)."""
    from PySide6.QtTest import QTest
    t = ResultsTable()
    t.resize(1000, 300)
    abertos = []
    t.abrir = abertos.append
    t.add_results([{**linha("disjuntor 16A", IGUAL), "link": "https://loja.pt/p", "datasheet": "https://loja.pt/d.pdf"}])
    t.show()
    processar()
    caixa = t.table.visualRect(t.table.model().index(0, C_LINKS))
    (pag, _), (ficha, _) = t._links.alvos(caixa, t.rows[0])
    QTest.mouseClick(t.table.viewport(), Qt.LeftButton, Qt.NoModifier, ficha.center())
    for _ in range(2):  # dois cliques seguidos (um duplo clique): abre uma vez
        QTest.mouseClick(t.table.viewport(), Qt.LeftButton, Qt.NoModifier, pag.center())
    processar()
    assert abertos.count("https://loja.pt/d.pdf") == 1 and abertos.count("https://loja.pt/p") == 1
    assert "Datasheet: https://loja.pt/d.pdf" in t.table.item(0, C_LINKS).toolTip()
    t.close()
    t.deleteLater()

# ====================================================================================================================
# Perguntas guardadas (9.7), "compatível com" numa página lida (2.5) e as lojas na Exa (7.1)
# ====================================================================================================================
def test_questionario__chave_do_pedido_sem_ligacao_ordem_nem_acentos():
    """Pedido igual: as mesmas palavras, sem contar maiúsculas, acentos, pontuação, a ordem nem as palavras de ligação
    (regra 9.7)."""
    from app.dominio.questionario import chave_do_pedido
    assert chave_do_pedido("Caixa para Raspberry Pi 5") == chave_do_pedido("caixa raspberry pi 5") \
        == chave_do_pedido("raspberry pi 5, caixa") == "5 caixa pi raspberry"
    assert chave_do_pedido("Eletroválvula 2/2 G3/8 latão") == chave_do_pedido("eletrovalvula latao 2/2 g3/8")
    assert chave_do_pedido("cabo 2,5 mm2") == chave_do_pedido("cabo 2.5 mm2")
    assert chave_do_pedido("caixa para raspberry pi 4") != chave_do_pedido("caixa para raspberry pi 5")
    assert chave_do_pedido("para de com") == chave_do_pedido("") == ""


def test_questionario__perguntas_do_motor_guardadas_e_lidas_com_o_dia(tmp_path):
    """A 1.ª ronda de um pedido escrito fica guardada e volta com o dia em que o motor a fez; a 2.ª ronda (depende das
    respostas) e um pedido sem texto não se guardam; a nova resposta substitui a guardada; um ficheiro estragado não
    impede nada (regra 9.7)."""
    from app.servicos.questionario import guardadas_para
    g = GuardaPerguntas(tmp_path, relogio=lambda: time.mktime((2026, 12, 17, 9, 37, 0, 0, 0, -1)))
    contexto = GuiaoMotor("Caixa para Raspberry Pi 5").contexto()
    q = perguntar(Engine(FakeProvider()), prompts, contexto, g)
    q2, dia = guardadas_para(g, GuiaoMotor("caixa raspberry pi 5").contexto())
    assert dia == "17/12/2026" and q2.material == q.material and q2.sabido == q.sabido
    assert [(p.chave, p.texto, p.opcoes, p.prefixo) for p in q2.perguntas] == \
        [(p.chave, p.texto, p.opcoes, p.prefixo) for p in q.perguntas]
    assert guardadas_para(g, GuiaoMotor("caixa para raspberry pi 4").contexto()) is None
    assert guardadas_para(None, contexto) is None
    perguntar(Engine(FakeProvider()), prompts, {**GuiaoMotor("fonte 24V").contexto(), "ronda": 2}, g)
    perguntar(Engine(FakeProvider()), prompts, GuiaoMotor("").contexto(), g)
    assert set(json.loads((tmp_path / "guardadas.json").read_text(encoding="utf-8"))) == {"5 caixa pi raspberry"}
    assert guardadas_para(g, {**contexto, "ronda": 2}) is None
    (tmp_path / "guardadas.json").write_text("{estragado", encoding="utf-8")
    assert guardadas_para(g, contexto) is None
    perguntar(Engine(FakeProvider()), prompts, contexto, g)
    assert guardadas_para(g, contexto) is not None


def test_conversa__motor_falhou_usa_as_perguntas_guardadas_deste_pedido(qapp):
    """O que aconteceu: com o motor sobrecarregado, "caixa para raspberry pi 5" só teve "Marca?" e a quantidade, e de
    manhã o motor já tinha feito as perguntas a esse pedido. Agora usam-se essas, com o dia; sem guardadas para o
    pedido, seguem as habituais (regra 9.7)."""
    def avariado(contexto):
        raise LLMError("Google Gemini: o serviço está sobrecarregado (erro 503)")
    pedidos = []

    def guardadas(contexto):
        pedidos.append(contexto["pedido"])
        return (ler_questionario(PERGUNTAS_DO_MOTOR), "17/12/2026") if "raspberry" in contexto["pedido"] else None
    c = PainelConversa(motor=lambda: avariado, guardadas=guardadas)
    c.perguntar_sobre("caixa para raspberry pi 5")
    esperar_o_motor(c)
    assert any("Uso as que o motor fez para este pedido a 17/12/2026" in b for b in c.bolhas())
    assert c.bolhas()[-1] == "Que diâmetro?" and pedidos == ["caixa para raspberry pi 5"]
    c.deleteLater()
    c = PainelConversa(motor=lambda: avariado, guardadas=guardadas)
    c.perguntar_sobre(CILINDRO)
    esperar_o_motor(c)
    assert any("Sigo com as perguntas habituais" in b for b in c.bolhas()) and c.bolhas()[-1] == "Quantas unidades?"
    c.deleteLater()


def test_referencia_certa__pagina_lida_que_nao_diz_para_que_produto_nao_serve():
    """O que aconteceu: "caixa para raspberry pi 5" sem motor deu uma caixa Legrand Mosaic e uma caixa de gavetas em
    Falta confirmar, e por isso a Exa não correu sozinha. Lida a zona do produto, sem nenhuma palavra do produto que vem
    depois de "para", é outro produto (Não serve); só com o nome, fica por confirmar (regra 2.5)."""
    pedido = "caixa para raspberry pi 5"
    mosaic = "080274 MOSAIC CX.SALIENTE 2 X 4/5 MOD"
    c = comparar(pedido, mosaic, "Caixa de superfície Mosaic 2x4/5 módulos, Legrand.", pagina_do_produto=True)
    assert "não é para raspberry" in c.diferentes
    c = comparar(pedido, mosaic, "", pagina_do_produto=True)
    assert not c.diferentes and "raspberry" in c.em_falta
    c = comparar(pedido, "Caixa ABS preta com ventoinha", "Compatível com a placa Raspberry Pi 5; acesso aos GPIO.",
                 pagina_do_produto=True)  # o nome não diz, a página diz: confere
    assert not c.diferentes and not c.em_falta
    linhas = [candidate(pedido, 1, ref, "X", "loja1.pt", nome, f"https://loja1.pt/{ref}", score=0.6, texto=texto)
              for ref, nome, texto in (("080274", mosaic, "Caixa de superfície Mosaic 2x4/5 módulos, Legrand."),
                                       ("53869549", "Caixa de gavetas helit 212 x 262 x 330 mm",
                                        "Caixa de gavetas em plástico, 5 gavetas."))]
    fora = []
    rs = rank_candidates(linhas, pedido, fora=fora)
    assert rs == [] and fora == ["080274", "53869549"]  # nem chegam à tabela (2.15)
    assert quando_chamar(rs) == CHAMAR  # nada que sirva: a Exa corre sozinha (6.1)
    # com as respostas às perguntas depois de " · " (2.14): "Plástico Preto" não é o produto do "para". O que aconteceu:
    # a "caixa ... plástico" da Telemecanique ficou Falta confirmar com código e travou a pesquisa nas lojas (7.10)
    afinado = "caixa para Raspberry Pi 5 · Plástico Preto"
    c = comparar(afinado, "XXZBOX01 - Caixa de configuração ultrassônica XX",
                 "Caixa em plástico laranja, verde. Interface para sensores XX.", pagina_do_produto=True)
    assert "não é para Raspberry" in c.diferentes
    c = comparar(afinado, "Pi 5 Case (B/G) | Caja para Raspberry Pi 5",
                 "Caixa oficial para Raspberry Pi 5, plástico, preto e cinzento.", pagina_do_produto=True)
    assert not c.diferentes


def test_exa__lojas_dos_fornecedores_pesquisam_se_juntas_no_fim():
    """As lojas online dos fornecedores estão no regras.toml como lojas da Exa e pesquisam-se todas numa só pesquisa,
    depois dos fabricantes (regras 7.1, 7.2)."""
    lojas = ["pt.rs-online.com", "manutan.pt", "kaiserkraft.pt", "vwr.com", "avantorsciences.com", "unisgroup.com",
             "loja.sonepar.pt", "es.rs-online.com"]
    assert list(parametros.atual().exa_lojas) == lojas
    passos = passos_da_exa("disjuntor 16A", ["festo.com", *lojas])
    assert [(p.passo, p.sites) for p in passos] == [("b", ("festo.com",)), ("c", tuple(lojas))]


def test_referencia_certa__o_produto_do_para_e_o_mais_forte():
    """Num "X para Y", Y vem à frente no texto pesquisado e, nos catálogos, só se abrem os produtos com Y no nome; um
    "para" seguido de um lugar não muda nada (regra 2.15)."""
    from app.dominio.caracteristicas import forte_primeiro, produto_do_para, tem_o_produto_do_para
    assert produto_do_para("caixa para Raspberry Pi 5 · Plástico Preto") == "Raspberry Pi 5"
    assert forte_primeiro("caixa para Raspberry Pi 5 · Plástico Preto") == "Raspberry Pi 5 caixa · Plástico Preto"
    assert forte_primeiro("bobina para MN1H") == "MN1H bobina"
    assert forte_primeiro("caixa para o quadro elétrico") == "caixa para o quadro elétrico"
    assert forte_primeiro("disjuntor 16A") == "disjuntor 16A"
    assert forte_primeiro("sensor magnético para cilindro") == "sensor magnético para cilindro"
    assert forte_primeiro("racor para tubo 8 mm") == "racor para tubo 8 mm"  # uma medida não é um modelo
    pedido = "caixa para raspberry pi 5"
    assert tem_o_produto_do_para(pedido, "Pi 5 Case | Caja para Raspberry Pi 5")
    assert not tem_o_produto_do_para(pedido, "gallery Caixa ap. superf. 2x8M, preto")
    assert tem_o_produto_do_para("disjuntor 16A", "qualquer nome")
    # sem "para": um nome desconhecido seguido de uma versão (2.8). O que aconteceu: "Caixa Raspberry Pi5" deu quatro
    # caixas Bticino Sfera em Falta confirmar
    pedido = "Caixa Raspberry Pi5"
    assert produto_do_para(pedido) == "Raspberry Pi5" and forte_primeiro(pedido) == "Raspberry Pi5 Caixa"
    assert forte_primeiro("caixa raspberry pi 5 preta") == "raspberry pi 5 caixa preta"
    assert produto_do_para("cabo cat 6") == "" and produto_do_para("disjuntor 16A curva C") == ""
    assert produto_do_para("cilindro pneumático Festo diâmetro 32 curso 100") == ""  # "Festo" no meio: não é um modelo
    assert not tem_o_produto_do_para(pedido, "350662 SFERA CX.SALIENTE 6MD BRANCO")
    assert tem_o_produto_do_para(pedido, "Pi 5 Case (B/G) | Caja para Raspberry Pi 5")
    c = comparar(pedido, "350662 SFERA CX.SALIENTE 6MD BRANCO", "Caixa saliente Sfera 6 módulos, branco. Bticino.",
                 pagina_do_produto=True)
    assert "não é para Raspberry" in c.diferentes  # (regra 2.5)
    assert not comparar(pedido, "Pi 5 Case (B/G)", "Caixa oficial para Raspberry Pi 5, preto e cinzento.",
                        pagina_do_produto=True).diferentes


def test_referencia_certa__o_motor_recebe_a_regra_do_modelo():
    """Os textos enviados ao motor dizem que o modelo do pedido ("Caixa Raspberry Pi5") é obrigatório: nas perguntas
    não se pergunta, os termos começam por ele e um produto que não o diz não se devolve (regra 2.15)."""
    campos = dict(pedido="Caixa Raspberry Pi5", tipo="Não sei", material="", ja_sabido="nada", respostas="nenhuma",
                  ronda=1, quantidade=1, data="2026-12-18", fontes="")
    assert '"Compatível com"' in prompts.render("questionario", **campos)
    assert "TODOS os termos começam por ele" in prompts.render("consultas", **campos)
    assert "nem como alternativa" in prompts.render("extracao", **campos)
    assert "a fonte tem de o dizer" in prompts.system()


def test_referencia_certa__com_o_modelo_so_aparece_o_modelo_e_o_tipo():
    """O que aconteceu: "Caixa Raspberry Pi5" deu caixas Sfera, a placa "Raspberry Pi 5 16GB", um artigo da Siemens e
    só uma caixa certa. Com um produto forte, o resultado tem de dizer o produto e o tipo, também noutra língua; vale
    para as linhas que não se leram (regra 2.15)."""
    from app.dominio.caracteristicas import forte_primeiro, serve_para_o_modelo
    pedido = "Caixa Raspberry Pi5"
    assert serve_para_o_modelo(pedido, "Pi 5 Case (B/G) | Caja para Raspberry Pi Pi Case Raspberry Pi de ABS")
    assert serve_para_o_modelo(pedido, "Caixa oficial Raspberry Pi 5 vermelha")
    for errado in ("350662 SFERA CX.SALIENTE 6MD BRANCO", "Raspberry Pi 5 16GB | RS",
                   "Connecting a Raspberry Pi to Insights Hub", "Electrical Engineering and Electronics"):
        assert not serve_para_o_modelo(pedido, errado), errado
    assert serve_para_o_modelo("disjuntor 16A", "qualquer coisa")  # sem produto forte, não muda nada
    assert serve_para_o_modelo("bobina para MN1H", "Coil MN1H 24V DC")
    # um aparelho da lista do regras.toml, sem "para" nem versão. O que aconteceu: "fonte alimentação Raspberry pi" deu
    # fontes Siemens, Finder e Hager em Falta confirmar
    assert "raspberry pi" in parametros.atual().aparelhos
    fonte = "fonte alimentação Raspberry pi"
    assert forte_primeiro(fonte) == "Raspberry pi fonte alimentação"
    assert serve_para_o_modelo(fonte, "Raspberry Pi 27W USB-C Power Supply")
    assert serve_para_o_modelo(fonte, "Fonte de alimentação oficial Raspberry Pi 5,1V 3A")
    for errado in ("6EP13363BA00 FONTE ALIMENTACAO", "Fonte de alimentação 24V DC - 2,5A", "Raspberry Pi 5 16GB"):
        assert not serve_para_o_modelo(fonte, errado), errado
    linhas = [candidate(pedido, 1, "350662", "Bticino", "loja1.pt", "350662 SFERA CX.SALIENTE 6MD BRANCO",
                        "https://loja1.pt/1", score=0.5, lida=False),
              candidate(pedido, 1, "SC1159", "Raspberry Pi", "loja1.pt", "Caixa oficial Raspberry Pi 5 preta",
                        "https://loja1.pt/2", score=0.5, texto="Caixa para Raspberry Pi 5.")]
    fora = []
    assert [r["referencia"] for r in rank_candidates(linhas, pedido, fora=fora)] == ["SC1159"] and fora == ["350662"]


@pytest.mark.parametrize("pedido, certo, errado", [
    ("bateria para portátil Dell Latitude 5420", "Dell Latitude 5420 battery 63Wh", "Dell Latitude 7490 battery"),
    ("capa para iPhone 15", "Funda iPhone 15 silicone", "Funda Samsung"),
    ("suporte para sensor Sick WL12", "Mounting bracket WL12 Sick", "Sensor Sick WL12"),
    ("cabo para Siemens S7-1200", "Programming cable S7-1200", "Cabo Siemens S7-300"),
    ("bobina para contactor LC1D09", "Bobina LX1D6 para LC1D09", "Bobina LC1F"),
    ("filtro para compressor Atlas Copco GA11", "Air filter Atlas Copco GA11", "Filtro Atlas Copco GA30"),
    ("tinteiro para Epson 603", "Epson 603 ink", "HP 305 ink"),
    ("placa Raspberry Pi 5 8GB", "Raspberry Pi 5 8GB", "Arduino Uno")])
def test_referencia_certa__pedidos_de_areas_diferentes(pedido, certo, errado):
    """A regra é geral: o código do modelo tem de estar no produto, e um tipo sem tradução conhecida ("tinteiro",
    "placa") não esconde o certo (regra 2.15)."""
    from app.dominio.caracteristicas import serve_para_o_modelo
    assert serve_para_o_modelo(pedido, certo) and not serve_para_o_modelo(pedido, errado)


@pytest.mark.parametrize("pedido", ["parafuso M8x40 inox A2", "carregador Makita DC18RC", "racor para tubo 8 mm",
                                    "cabo para motor 2200W Siemens", "sensor magnético para cilindro"])
def test_referencia_certa__sem_produto_do_para_o_pedido_fica_igual(pedido):
    """"parafuso" não é "para fuso", "DC18RC" não se corta em "DC18" e uma potência não é um modelo (regra 2.15)."""
    from app.dominio.caracteristicas import forte_primeiro
    assert forte_primeiro(pedido) == pedido


def test_exa__palavra_que_nenhuma_regra_conhece_nao_trava_a_exa():
    """Uma bateria de chumbo para "bateria Makita": falta "Makita", que nenhuma regra conhece. Não trava a Exa (regras
    6.1, 7.10). Se só falta uma medida, continua a ficar o botão."""
    pedido = "bateria Makita 18V 5Ah"
    c = comparar(pedido, "Bateria chumbo 18V 5Ah", "Bateria 18V", pagina_do_produto=True)
    base = {"referencia": "B-1", "confianca": FALTA_CONFIRMAR}
    falta = {**base, "medidas": [list(m) for m in c.medidas]}
    assert quando_chamar([falta]) == CHAMAR and not linha_comparada(falta)
    so_medida = {**base, "medidas": [["tensão", "18 V", "", POR_CONFIRMAR]]}
    assert quando_chamar([so_medida]) == BOTAO and linha_comparada(so_medida)


def test_exa__aparelho_vai_logo_as_lojas_e_estas_alternam():
    """Um aparelho da lista salta os fabricantes; as páginas das lojas abrem-se à vez (regra 7.2)."""
    sites = ["festo.com", "es.rs-online.com", "manutan.pt"]
    assert [(p.passo, p.sites) for p in passos_da_exa("Raspberry pi fonte alimentação", sites)] == [
        ("c", tuple(sites[1:]))]
    assert [p.passo for p in passos_da_exa("disjuntor 16A", sites)] == ["b", "c"]
    assert [p.passo for p in passos_da_exa("Raspberry pi caixa", ["festo.com"])] == ["b"]  # sem lojas na lista
    mistura = [LinkWeb(f"https://{h}/p/{i}", "Fonte Raspberry Pi") for h, n in (("manutan.pt", 4), ("es.rs-online.com", 1))
               for i in range(n)]
    assert [x.url.split("/")[2] for x in ordenar_links(mistura, "fonte Raspberry pi")][:3] == [
        "manutan.pt", "es.rs-online.com", "manutan.pt"]


@pytest.mark.parametrize("titulos_rs, extra", [
    (["SC0748 | Fuente de alimentación para Raspberry Pi"], False),  # serve pelo título: não se gasta outra
    ([], True), (["Fuente de alimentación para Raspberry Pi"], True),  # nada, ou só um link sem código
    (["SC1148 | Caja para Raspberry Pi"], True)])
def test_exa__lojas_extra_so_se_as_obrigatorias_nao_dao_nada(store, project, chave_exa, tmp_path, titulos_rs, extra):
    """A lista obrigatória primeiro; as lojas extra (mauser.pt) só se ela não deu nada que sirva (regras 7.1, 7.2). As
    linhas alternam entre os sites (regra 5.7)."""
    pedidos = []

    def responder(request):
        loja = json.loads(request.content)["includeDomains"]
        pedidos.append(loja)
        titulos = ["SC1152 - Fonte de alimentação para Raspberry Pi"] if loja == ["mauser.pt"] else titulos_rs
        return httpx.Response(200, json={"results": [{"url": f"https://{loja[0]}/p/{i}", "title": x}
                                                     for i, x in enumerate(titulos)]})

    s = com_exa(store, project, tmp=tmp_path)
    s.lig = replace(s.lig, descoberta=Exa(httpx.MockTransport(responder)))
    s.cfg.exa.sites, s.cfg.exa.extras = ["es.rs-online.com"], ["mauser.pt"]
    res = s.procurar_na_web("fonte alimentação Raspberry pi")
    assert pedidos == [["es.rs-online.com"]] + [["mauser.pt"]] * extra
    assert ("SC1152" in [r["referencia"] for r in res.resultados]) is extra


def test_exa__lojas_extra_sao_uma_pesquisa_a_mais_e_uma_medida_errada_nao_as_poupa():
    """Com as 3 pesquisas gastas, as lojas extra são a 4.ª; um título com outra medida, ou sem o tipo, não serve
    (regra 7.2). As linhas da Web alternam entre os sites (regra 5.7)."""
    from app.dominio.descoberta_web import algo_serve, alternar_sites
    passos = passos_da_exa("racor Festo 8mm", ["festo.com", "smc.eu", "manutan.pt"], "fitting festo 8mm", ["mauser.pt"])
    assert [(p.passo, p.sites[-1]) for p in passos] == [
        ("a", "festo.com"), ("b", "smc.eu"), ("c", "manutan.pt"), ("d", "mauser.pt")]
    for nome, serve in (("Disjuntor 16A", True), ("Disjuntor 32A", False), ("Contactor 16A", False)):
        assert bool(algo_serve([{"referencia": "X-12345", "descricao": nome}], "disjuntor 16A")) is serve, nome
    linhas = [{"fornecedor": x} for x in ("a", "a", "a", "b")]
    assert [r["fornecedor"] for r in alternar_sites(linhas)] == ["a", "b", "a", "a"]


def test_exa__fase_sem_mro_com_o_botao(store, project, chave_exa, tmp_path):
    """A fase 1 (MRO) chegou sem dar Igual: fica o botão "Procurar sem MRO", que faz só a fase 2, e o resumo diz a fase
    (regra 6.8)."""
    from app.dominio.descoberta_web import PROCURAR_NOS_EXTRA
    pedidos = []

    def responder(request):
        loja = json.loads(request.content)["includeDomains"]
        pedidos.append(loja)
        ref = "SC1152" if loja == ["mauser.pt"] else "SC0748"
        return httpx.Response(200, json={"results": [{"url": f"https://{loja[0]}/p/1",
                                                      "title": f"{ref} | Fonte para Raspberry Pi"}]})

    s = com_exa(store, project, tmp=tmp_path)
    s.lig = replace(s.lig, descoberta=Exa(httpx.MockTransport(responder)))
    s.cfg.exa.sites, s.cfg.exa.extras = ["es.rs-online.com"], ["mauser.pt"]
    pedido = "fonte alimentação Raspberry pi"
    res = s.procurar_na_web(pedido)
    assert pedidos == [["es.rs-online.com"]] and res.web["fase"] == 1
    assert res.web["botao"] == PROCURAR_NOS_EXTRA and "mauser.pt" in res.web["mensagem"] and res.web["so_fase"] == 2
    assert "Fase 1 de 3: MRO" in ProjectView._summary(None, res)
    res = s.procurar_na_web(pedido, None, {"SC0748"}, res.web["so_fase"])
    assert pedidos[1:] == [["mauser.pt"]] and [r["referencia"] for r in res.resultados] == ["SC1152"]
    assert res.web["fase"] == 2 and "botao" not in res.web
    assert "Fase 2 de 3: sem MRO." in res.processo["exa"]
    s.cfg.exa.extras = []  # sem sites extra, não há botão
    assert "botao" not in s.procurar_na_web(pedido).web


def test_tabela__uma_seccao_por_fase(qapp):
    """Cada linha fica na secção da fase que a encontrou, e a linha i da tabela continua a ser rows[i]; os títulos não
    se escolhem (regra 6.8)."""
    t = ResultsTable(fases=True)

    def linha_de(ref, seccao):
        return {**linha("fonte", FALTA_CONFIRMAR, ref), "seccao": seccao}

    def a_vista():
        v = t.table.verticalHeader()
        ordem = [v.logicalIndex(k) for k in range(t.table.rowCount())]
        return [t.rows[i]["referencia"] if i < len(t.rows) else t.table.item(i, 0).text().split("  ")[-1] for i in ordem]
    t.add_results([linha_de("M-1", SEM_MRO), linha_de("R-1", MRO)])
    t.add_results([linha_de("S-1", MOTOR_DE_BUSCA), linha_de("R-2", MRO)])
    titulos = ["MRO", "Sem MRO", "Motor de busca"]  # a_vista() fica só com o nome, sem o "Fase N  ·  "
    assert a_vista() == [titulos[0], "R-1", "R-2", titulos[1], "M-1", titulos[2], "S-1"]
    t.table.item(1, 0).setCheckState(Qt.Checked)
    t.table.selectRow(1)
    assert [r["referencia"] for r in t.checked()] == ["R-1"] == [r["referencia"] for r in t.selected()]
    t._open_cell(len(t.rows), 1)  # duplo clique num título: nada
    t.remover([t.rows[0]])
    assert a_vista() == [titulos[0], "R-1", "R-2", titulos[1], titulos[2], "S-1"]
    t.clear()
    assert t.table.rowCount() == 0


def test_tabela__fase_sem_resultados_fica_vazia(qapp):
    """Um só material sem resultados: as secções ficam vazias, sem a linha "não encontrado", e o "Porquê?" continua a
    funcionar. Numa lista de materiais a linha fica, para se saber qual faltou (regra 6.8)."""
    t = ResultsTable(fases=True)
    t.add_results([not_found("fonte", 1, "nada")])
    assert t.visible_rows() == [] and t.sem_linhas() is t.rows[0] and t.table.rowCount() == 4
    t.add_results([linha("tubo", FALTA_CONFIRMAR)])
    assert len(t.visible_rows()) == 2 and t.sem_linhas() is None


def test_resultado__mais_n_conta_por_fase():
    """As 5 linhas à vista contam-se em cada fase: uma fase cheia não esconde a seguinte (regras 5.6, 6.8)."""
    linhas = [{**linha("x", FALTA_CONFIRMAR, f"R-{f}{i}"), "seccao": s} for f, s in ((1, MRO), (2, SEM_MRO))
              for i in range(6)]
    assert [r["referencia"] for r in ordenar(linhas) if r.get("mais")] == ["R-15", "R-25"]


def test_exa__o_modelo_a_que_se_destina_nao_e_vago():
    """"Fonte para Raspberry Pi 5" já diz a tensão: não se pede. Só com a marca, ou sem nada, pede-se (regra 2.12)."""
    for pedido in ("fonte de alimentação Raspberry Pi 5 · Original 5 A Preto", "fonte para Siemens S7-1200",
                   "sensor para Arduino"):
        assert o_que_falta(pedido) is None, pedido
    for pedido in ("fonte de alimentação", "fonte para Siemens", "racor para tubo 8 mm", "cilindro diâmetro 32"):
        assert o_que_falta(pedido).falta, pedido


def test_exa__botoes_de_avancar_fase_na_janela(win, store, chave_exa, tmp_path, monkeypatch):
    """Um pedido à espera tem os dois botões, "Procurar em MRO" e "Procurar sem MRO"; cada um faz só a sua fase, e o
    que já se fez não se volta a propor (regra 6.8)."""
    v = win.vista()
    v.cfg.exa.ativo, v.cfg.exa.sites, v.cfg.exa.extras = True, ["es.rs-online.com"], ["mauser.pt"]
    pedidos = []

    def responder(request):
        loja = json.loads(request.content)["includeDomains"]
        pedidos.append(loja)
        ref = "SC1152" if loja == ["mauser.pt"] else "SC0748"
        return httpx.Response(200, json={"results": [{"url": f"https://{loja[0]}/p/1",
                                                      "title": f"{ref} | Fonte para Raspberry Pi"}]})

    monkeypatch.setattr(ProjectView, "_searcher", lambda self, wk: Searcher(
        self.cfg, self.store, self.project.id,
        replace(ligacoes(), descoberta=Exa(httpx.MockTransport(responder)), uso_descoberta=UsoExa(tmp_path / "exa"),
                novo_leitor=lambda c: WebSearcher(c, transport=fake_fabricantes())),
        web=WebSearcher(self.cfg, transport=fake_site_transport()), progress=wk.progress.emit))

    def a_espera(pedido):
        pedidos.clear()
        v.clear_results()
        res = sem_resposta(pedido)
        res.web = {"botao": PESQUISAR_NA_MESMA, "mensagem": "falta"}
        v._show_item([res])

    def botoes():
        return [b.text().strip() for b in (v.b_web, v.b_sem_mro) if not b.isHidden()] if not v.barra_web.isHidden() else []

    a_espera("fonte Raspberry pi")
    assert botoes() == ["Procurar em MRO", "Procurar sem MRO"]
    v.b_web.click()
    wait(v)
    assert pedidos == [["es.rs-online.com"]] and botoes() == ["Procurar sem MRO"]
    v.b_sem_mro.click()
    wait(v)
    assert pedidos[1:] == [["mauser.pt"]] and botoes() == []
    assert sorted((r["seccao"], r["referencia"]) for r in v.t_main.rows) == [(MRO, "SC0748"), (SEM_MRO, "SC1152")]
    a_espera("fonte alimentação Raspberry pi")  # saltar logo para a fase 2 (sem MRO): a 1 continua disponível
    v.b_sem_mro.click()
    wait(v)
    assert pedidos == [["mauser.pt"]] and botoes() == ["Procurar em MRO"]
    v.b_web.click()
    wait(v)
    assert pedidos[1:] == [["es.rs-online.com"]] and botoes() == []


def test_exa__config_com_os_sites_extra(tmp_path):
    """Os sites extra guardam-se no config.json; numa versão antiga, a mauser.pt passa de "sites" para lá (regra 7.1)."""
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"exa": {"sites": ["festo.com", "mauser.pt"]}}), encoding="utf-8")
    c = Config.load(f)
    assert (c.exa.sites, c.exa.extras) == (["festo.com"], ["mauser.pt"])
    c.exa.extras = ["www.loja.pt"]
    c.save(f)
    assert Config.load(f).exa.extras == ["loja.pt"] and Config().exa.extras == []


def test_janela__sites_extra_nas_definicoes(qapp, monkeypatch):
    """Os sites extra juntam-se e tiram-se um a um nas Definições (regra 7.1): limpam-se, não se repetem, um predefinido
    não entra, e um texto que não é um domínio não se guarda."""
    avisos = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: avisos.append(a[-1]))
    cfg = make_cfg()
    cfg.exa.sites, cfg.exa.extras = ["festo.com"], ["mauser.pt"]
    d = SettingsDialog(definicoes(cfg), aba=1)
    assert [d.extras.item(i, 0).text() for i in range(d.extras.rowCount())] == ["mauser.pt"]
    for x in ("https://www.loja.pt/pesquisa", "loja.pt", "festo.com", ""):
        d._add_extra(x)
    d._collect()
    assert d.cfg.exa.extras == ["mauser.pt", "loja.pt"] and cfg.exa.extras == ["mauser.pt"]  # só muda ao guardar
    d._add_extra("mauser")
    d._accept()
    assert len(avisos) == 1 and "mauser" in avisos[0] and d.result() == 0
    d.deleteLater()


def test_exa__um_titulo_sem_a_versao_pedida_nao_poupa_as_lojas_extra(store, project, chave_exa, tmp_path):
    """Para "Raspberry Pi 5", uma fonte que só diz "Raspberry Pi" não resolve: pesquisa-se também nas lojas extra (regra
    7.2), e as que dizem "Pi 5" ficam primeiro (regra 5.7)."""
    from app.dominio.caracteristicas import diz_a_versao
    assert diz_a_versao("caixa Raspberry Pi 5", "RPI5 Case") and not diz_a_versao("caixa Raspberry Pi 5", "Pi 4 Case")
    assert diz_a_versao("disjuntor 16A", "Disjuntor")

    def responder(request):
        loja = json.loads(request.content)["includeDomains"][0]
        titulo = "SC1408 - Fonte para Raspberry Pi 5" if loja == "mauser.pt" else "SC0748 | Fuente para Raspberry Pi"
        return httpx.Response(200, json={"results": [{"url": f"https://{loja}/p/1", "title": titulo}]})

    s = com_exa(store, project, tmp=tmp_path)
    s.lig = replace(s.lig, descoberta=Exa(httpx.MockTransport(responder)))
    s.cfg.exa.sites, s.cfg.exa.extras = ["es.rs-online.com"], ["mauser.pt"]
    res = s.procurar_na_web("fonte de alimentação para Raspberry Pi 5")
    assert [r["referencia"] for r in res.resultados] == ["SC1408", "SC0748"]


def test_exa__lojas_do_regras_toml_juntam_se_a_lista_de_sites():
    """As lojas obrigatórias e entram sempre, mesmo que faltem no config.json, e só uma vez (regra 7.1)."""
    cfg, regras = Config(), parametros.atual()
    cfg.exa.sites, cfg.exa.extras = ["festo.com", regras.exa_lojas[0]], ["mauser.pt", regras.exa_lojas[1]]
    for _ in range(2):
        regras_mod.juntar_lojas(cfg, regras)
    assert cfg.exa.sites == ["festo.com", *regras.exa_lojas] and cfg.exa.extras == ["mauser.pt"]


def test_exa__links_que_servem_abrem_se_primeiro(store, project, chave_exa, tmp_path):
    """O link certo em último lugar não se perde: os de título certo abrem-se primeiro, e os de outra versão nem se abrem
    nem gastam uma das exa_paginas (regras 7.2, 7.7)."""
    base = "https://fabricante3.com/produto/"
    links = [(f"{base}a{i}", "Raspberry Pi 5 16GB") for i in range(5)] + [
        (f"{base}v4", "Caixa Raspberry Pi 4"), (f"{base}certa", "Caixa Raspberry Pi 5")]
    assert ordenar_links([LinkWeb(*x) for x in links], "caixa para raspberry pi 5")[0].url == f"{base}certa"
    assert ordenar_links([LinkWeb(*x) for x in links], "racor 8 mm")[0].url == f"{base}a0"  # sem produto forte, igual
    log = []
    s = com_exa_titulos(store, project, links, log=log, tmp=tmp_path)
    res = sem_resposta("caixa para raspberry pi 5")
    s._na_web(res)
    assert f"{base}certa" in [r["link"] for r in res.resultados] and f"{base}v4" not in log


@pytest.mark.parametrize("titulo", ["Fuentes de Alimentación para Raspberry Pi", "Pi 5 PSU EU | Raspberry Pi",
                                    "Adaptador ac/dc Raspberry Pi 15 W", "Raspberry Pi Power Supplies"])
def test_referencia_certa__tipo_no_plural_e_com_outro_nome(titulo):
    """O tipo de material também no plural e com outro nome, noutras línguas (regra 2.15)."""
    from app.dominio.caracteristicas import serve_para_o_modelo
    assert serve_para_o_modelo("fonte alimentação Raspberry pi", titulo)
    assert not serve_para_o_modelo("caixa Raspberry pi", titulo)


def test_exa__medida_com_seta_nao_e_um_codigo():
    """"230VAC->5.1VDC" é a entrada e a saída de uma fonte, não uma referência (regra 7.6)."""
    from app.dominio.descoberta_web import codigo_no_titulo
    assert codigo_no_titulo("Raspberry Pi - Fonte de alimentação USB-C (230VAC->5.1VDC) 3.0A 15.3W") is None
    assert codigo_no_titulo("FJOS2003012 | Okdo Fuente de alimentación") == "FJOS2003012"


def test_exa__fonte_alimentacao_em_ingles_sem_o_de():
    """"fonte alimentação" e "fonte", sem "de", também se traduzem inteiras (regra 7.2)."""
    assert em_ingles("fonte alimentação 24V") == "power supply 24v" == em_ingles("fonte 24V")


# ====================================================================================================================
# Páginas da Web sem referência ou que não se leram: o código da loja e as características (1.7, 5.7, 7.2, 7.3, 7.6)
# ====================================================================================================================
PEDIDO_PROJETOR = "projetor LED 30W · 6000K IP65 com tripé"
BLOFER = ("led projector tripod 30W LED Tripod Projector - 3600 LUMENS 42.34 Tax included 3600 Lumens. 6000K white light. "
          "Water and dust resistance level: IP65 grade. Includes an extendable tripod with rubber feet. Height: 165cm "
          "Product Details Reference ELETR0384 Comments (0) No customer reviews for the moment.")


@pytest.mark.parametrize("texto, url, codigo", [
    (BLOFER, "https://loja.pt/3375-tripod-projector.html", "ELETR0384"),
    ("Referência AB54168 Quantidade. Minos Referência: AB54168 225,00", "https://loja.pt/minos-ab54168", "AB54168"),
    ("Ref. AB11111 e relacionados Ref. AB22222", "https://loja.pt/minos-ab22222", "AB22222"),  # o do endereço
    ("Ref. AB11111 e relacionados Ref. AB22222", "https://loja.pt/lista", None),  # não se sabe qual é
    ("Selecione a referência para ver a documentação", "https://loja.pt/x", None),
    ("Referência do fabricante: XS112B3PAL2", "https://loja.pt/x", None)])  # esse não é da loja
def test_exa__codigo_da_loja_com_rotulo(texto, url, codigo):
    """O código com um rótulo que não diz de quem é fica como código da loja (regras 1.7, 7.3)."""
    from app.dominio.descoberta_web import codigo_da_loja
    assert codigo_da_loja(texto, url) == codigo


def test_exa__referencia_com_o_rotulo_do_fabricante():
    """"MPN" ou "Ref. fabricante" no texto é a referência, só se a página tiver uma (regra 7.3)."""
    from app.extracao.referencias import ref_com_rotulo
    assert ref_com_rotulo("Sensor M12. Ref. fabricante: XS112B3PAL2 em stock") == "XS112B3PAL2"
    assert ref_com_rotulo("MPN: XS112B3PAL2 ... MPN: XS612B1PBM12") is None
    assert ref_com_rotulo(BLOFER) is None  # é da loja


def test_exa__caracteristicas_de_uma_pagina_sem_referencia():
    """Confirma-se pelo título e, no que ele não diz, pelo texto à volta do código da loja; o texto nunca exclui
    (regra 7.6)."""
    from app.dominio.descoberta_web import medidas_por_confirmar, perto_do_codigo, resumo_das_medidas
    m, contra = medidas_por_confirmar(PEDIDO_PROJETOR, "cheap led projector tripod", perto_do_codigo(BLOFER, "ELETR0384"))
    assert not contra and {x[3] for x in m} == {CONFERE} and "30 W" in resumo_das_medidas(m)
    m, contra = medidas_por_confirmar("projetor LED 30W IP65", "Projetor LED 30 W", "Índice de proteção IP44")
    assert not contra and [x[3] for x in m if x[0] == "proteção"] == [POR_CONFIRMAR]
    assert medidas_por_confirmar("projetor LED 30W", "Projetor LED 100 W")[1]
    assert resumo_das_medidas(medidas_por_confirmar("projetor LED 30W", "Deixe ser LED")[0]) == ""


def test_exa__linhas_por_ler_mostram_as_caracteristicas(store, project, chave_exa, tmp_path):
    """O que aconteceu: as linhas "n/d" não diziam nada do pedido, e páginas de outro material ficavam à frente. Agora a
    dúvida diz o que confere, e não aparecem nem o título com outra medida nem o de outro material: ficam no Porquê?
    (regras 4.1, 5.7, 7.6)."""
    base = "https://www.smc.eu/privado/"  # o robots.txt não deixa ler
    s = com_exa_titulos(store, project, [
        (f"{base}a", "Iluminação industrial e comandos"), (f"{base}b", "Projector LED 100 W IP65"),
        (f"{base}c", "Projector LED 30 W 6000K IP65 preto")], tmp=tmp_path)
    res = s.procurar_na_web(PEDIDO_PROJETOR)
    assert [r["link"] for r in res.resultados] == [f"{base}c"]
    certo = res.resultados[0]["duvida"]
    assert "Confere: " in certo and "30 W" in certo and "Por confirmar: tripé." in certo
    assert any("não serve pelo título" in x for x in res.processo["exa"])
    assert any(x.startswith(f"{base}a") and "é outro material" in x for x in res.processo["exa"])


def test_exa__lojas_alternam_antes_da_lingua():
    """Cinco páginas em português de uma loja não deixam outra loja de fora; um título com outra medida abre-se no fim
    (regra 7.2)."""
    links = [LinkWeb(f"https://www.manutan.pt/pt/map/p{i}", "Projetor LED") for i in range(5)] + [
        LinkWeb("https://pt.rs-online.com/web/p/1", "Foco 100 W"), LinkWeb("https://pt.rs-online.com/web/p/2", "Foco 30 W")]
    ordem = [x.url.rsplit("/", 1)[-1] for x in ordenar_links(links, "projetor LED 30W")]
    assert ordem[:2] == ["p0", "2"] and ordem[-1] == "1"


def test_exa__projetor_noutras_linguas():
    """"Projector", "Foco" e "Floodlight" são um projetor (regras 2.15, 7.2)."""
    from app.dominio.caracteristicas import tem_o_tipo
    for nome in ("Projector LED 30W", "Projetores LED", "Foco LED 30 W", "LED Floodlight slim"):
        assert tem_o_tipo("projetor LED 30W", nome), nome
    assert not tem_o_tipo("projetor LED 30W", "Electric Actuators")
    assert em_ingles("projetor LED com tripé") == "floodlight led with tripod"


def test_tabela__codigo_da_loja_nao_passa_por_referencia(qapp):
    """Sem referência, mostra-se "Loja: ..." e a linha continua sem referência para guardar (regra 1.7)."""
    t = ResultsTable()
    r = {**not_found("projetor"), "referencia": "", "confianca": FALTA_CONFIRMAR, "origem": "exa", "codigo_loja": "AB54168"}
    t.add_results([r])
    assert t.table.item(0, C_REFERENCIA).text() == "Loja: AB54168" and not can_validate(r)


# ------------------------------------------------------------------ 6.8: fases MRO, sem MRO e, por fim, o motor de busca
def _motor_de_busca_contado(s, monkeypatch, cands=()):
    """O motor de busca (fase 3) a fingir: conta as vezes que se faz e dá estes candidatos."""
    feitas = []

    def procurar(*a, **k):
        feitas.append(a[0])
        return [dict(c) for c in cands], len(cands)
    monkeypatch.setattr(s, "_procurar_sem_motor", procurar)
    return feitas


def test_fases__um_igual_da_exa_nao_vai_ao_motor_de_busca(store, project, chave_exa, monkeypatch):
    """A Exa nos sites MRO é a fase 1; com um Igual, o motor de busca (fase 3) não se faz e o Porquê? diz isso
    (regras 6.1, 6.8)."""
    msgs, pedidos = [], []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    s.progress = msgs.append
    feitas = _motor_de_busca_contado(s, monkeypatch)
    res = s.search_without_engine("racor cotovelo 10mm")
    assert feitas == [] and len(pedidos) == 1
    assert [(r["referencia"], r["confianca"], seccao_da_linha(r)) for r in res.resultados] == [("QSL-10H", IGUAL, MRO)]
    assert "Fase 3 de 3: motor de busca: não feita, porque a Exa já deu um Igual." in res.processo["exa"]
    assert any(m.startswith("Fase 1 de 3: MRO") for m in msgs) and not any(m.startswith("Fase 3") for m in msgs)
    assert all("a Exa já deu um Igual" in x[0] for x in res.processo["sites"].values())
    assert "Fase 1 de 3: MRO" in ProjectView._summary(None, res)


def test_fases__sem_igual_da_exa_o_motor_de_busca_e_a_ultima(store, project, chave_exa, monkeypatch):
    """Sem um Igual da Exa, o motor de busca faz-se depois dela, e as linhas dele ficam na secção da fase 3; um "não
    encontrado" do motor de busca sai, porque a Exa deu alguma coisa (regras 6.1, 6.8)."""
    msgs, pedidos = [], []
    s = com_exa(store, project, [[DSBC]], pedidos)
    s.progress = msgs.append
    feitas = _motor_de_busca_contado(s, monkeypatch)
    res = s.search_without_engine(CILINDRO)
    assert len(pedidos) == 3 and len(feitas) == 1
    fases = [m.split(":")[0] for m in msgs if m.startswith("Fase ")]
    assert fases[0] == "Fase 1 de 3" and fases[-1] == "Fase 3 de 3"
    assert not any(r["referencia"] == NAO_ENCONTRADO for r in res.resultados)  # o "não encontrado" da fase 3 saiu
    assert [seccao_da_linha(r) for r in res.resultados if r.get("origem") == "exa"] == [MRO]
    assert res.web["fase"] == 3 and "Fase 3 de 3: motor de busca" in ProjectView._summary(None, res)


def test_fases__pedido_vago_faz_o_motor_de_busca_e_fica_o_botao_mro(store, project, chave_exa, monkeypatch):
    """Num pedido vago, a fase 1 não se faz sozinha: faz-se a 3 e fica o botão "Procurar em MRO" (regras 2.12, 6.8)."""
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos)
    feitas = _motor_de_busca_contado(s, monkeypatch)
    res = s.search_without_engine("racor 12mm")
    assert pedidos == [] and feitas == ["racor 12mm"]
    assert res.web["botao"] == PESQUISAR_NA_MESMA == "Procurar em MRO" and "falta indicar a forma" in res.web["mensagem"]
    assert [seccao_da_linha(r) for r in res.resultados] == [MOTOR_DE_BUSCA]


def test_fases__exa_desligada_so_ha_o_motor_de_busca(store, project, chave_exa, monkeypatch):
    """Sem a Exa só há a fase 3, e sem um Igual diz-se onde se liga a Exa (regras 6.8, 10)."""
    pedidos = []
    s = com_exa(store, project, [[FESTO_PT]], pedidos, ativo=False)
    feitas = _motor_de_busca_contado(s, monkeypatch)
    res = s.search_without_engine("racor cotovelo 10mm")
    assert pedidos == [] and len(feitas) == 1 and "Web (Exa)" in res.exa_desligada
    assert [seccao_da_linha(r) for r in res.resultados] == [MOTOR_DE_BUSCA]


def test_fases__a_mesma_referencia_fica_na_primeira_fase_que_a_deu(store, project):
    """A mesma referência (ou o mesmo link) fica uma vez, na fase da Exa, salvo se o motor de busca a dá Igual
    (regra 6.8)."""
    s = com_exa(store, project, ativo=False)
    exa = ItemResult("fonte", None, resultados=[
        {**linha("fonte", FALTA_CONFIRMAR, "SC0748"), "origem": "exa", "seccao": MRO, "link": "https://a.pt/1"},
        {**linha("fonte", FALTA_CONFIRMAR, "SC1152"), "origem": "exa", "seccao": SEM_MRO, "link": "https://b.pt/2"},
        {**linha("fonte", FALTA_CONFIRMAR, ""), "origem": "exa", "seccao": MRO, "link": "https://c.pt/3", "opcao": True}],
        web={"contador": "Exa: 2 de 1000 este mês, neste computador.", "fase": 2}, avisos=["aviso da Exa"])
    motor = ItemResult("fonte", None, resultados=[
        {**linha("fonte", FALTA_CONFIRMAR, "SC0748"), "seccao": MOTOR_DE_BUSCA},
        {**linha("fonte", IGUAL, "SC1152"), "seccao": MOTOR_DE_BUSCA},
        {**linha("fonte", FALTA_CONFIRMAR, "X-1"), "seccao": MOTOR_DE_BUSCA, "link": "https://c.pt/3"},
        {**linha("fonte", FALTA_CONFIRMAR, "Y-1"), "seccao": MOTOR_DE_BUSCA}])
    s._juntar_fases(motor, exa)
    assert sorted((r["referencia"], r["seccao"]) for r in motor.resultados) == [
        ("", MRO), ("SC0748", MRO), ("SC1152", MOTOR_DE_BUSCA), ("Y-1", MOTOR_DE_BUSCA)]
    assert motor.n_opcoes == 1 and motor.avisos == ["aviso da Exa"] and motor.web["fase"] == 3


@pytest.mark.parametrize("linha_guardada, seccao", [
    ({"origem": "web", "fase": 1}, MOTOR_DE_BUSCA), ({"origem": "exa", "fase": 2}, MRO),
    ({"origem": "exa", "fase": 3}, SEM_MRO), ({"origem": "exa"}, MRO), ({"origem": "local"}, MOTOR_DE_BUSCA),
    ({"origem": "exa", "fase": 3, "seccao": MRO}, MRO)])
def test_fases__linhas_guardadas_com_a_ordem_antiga(linha_guardada, seccao):
    """As linhas guardadas antes da ordem nova ("fase" 1 era o motor de busca, 3 os sites extra) ficam na secção
    certa (regra 6.8)."""
    assert seccao_da_linha(linha_guardada) == seccao


def test_fases__nomes_das_fases_e_dos_botoes():
    """As fases 1 e 2 só diferem nos sites: MRO e sem MRO; o motor de busca é a 3 (regra 6.8)."""
    from app.dominio.descoberta_web import custo_da_web, nome_da_fase, PROCURAR_NOS_EXTRA
    assert [nome_da_fase(n) for n in (1, 2, 3)] == ["Fase 1 de 3: MRO", "Fase 2 de 3: sem MRO",
                                                    "Fase 3 de 3: motor de busca"]
    assert (PESQUISAR_NA_MESMA, PROCURAR_NOS_EXTRA) == ("Procurar em MRO", "Procurar sem MRO")
    assert (custo_da_web(1), custo_da_web(2)) == (3, 1)
    passos = passos_da_exa("racor Festo 8mm", ["festo.com", "manutan.pt"], None, ["mauser.pt"])
    assert [(p.passo, p.fase) for p in passos] == [("a", 1), ("c", 1), ("d", 2)]


# ---------------------------------------------------------------- qualificar o pedido (9.8 a 9.11, 3.4, 3.14)
def test_questionario__nada_do_que_se_escreveu_se_perde():
    """O que aconteceu: em "projetor LED 30W 6000K IP65 com tripé" o motor escreveu o material sem o IP65 e sem o
    tripé, e a pesquisa perdia-os. Se o texto do motor perde alguma coisa que as regras leem no pedido escrito,
    pesquisa-se o pedido escrito, com as respostas depois de " · "; se tem tudo, fica o do motor (regra 9.8)."""
    g = GuiaoMotor("projetor LED 30W 6000K IP65 com tripé")
    g.receber(ler_questionario({"material": "projetor LED 30W 6000K", "perguntas": [
        {"nome": "Altura", "pergunta": "Que altura?", "prefixo": "altura", "opcoes": ["1,5 m", "1,8 m"]}]}))
    g.responder(["1,8 m"])
    g.responder([], "1")
    assert g.atual().pesquisas == ["projetor LED 30W 6000K IP65 com tripé · altura 1,8 m"]
    g = GuiaoMotor("cil festo 32x100")  # o do motor diz o mesmo, com o nome de cada medida: fica o do motor
    g.receber(ler_questionario({"material": "cilindro pneumático Festo diâmetro 32 curso 100", "perguntas": []}))
    g.responder([], "1")
    assert g.atual().pesquisas == ["cilindro pneumático Festo diâmetro 32 curso 100"]


def test_questionario__so_entra_o_que_a_pessoa_disse():
    """O material e o que o motor dá como já sabido só entram se a pessoa os disse. O que deduziu pergunta-se, com esse
    valor como opção (antes das perguntas dele, a marca no fim); o que o pedido contraria não entra (regra 9.9)."""
    from app.dominio.questionario import dito_no_pedido, muda_o_pedido, pergunta_de_confirmar
    g = GuiaoMotor("fonte para Raspberry Pi 5")
    g.receber(ler_questionario({"material": "fonte de alimentação USB-C 27W", "sabido": [
        {"nome": "Compatível com", "prefixo": "para", "valor": "Raspberry Pi 5"},
        {"nome": "Tensão", "valor": "5,1 V"}, {"nome": "Potência", "valor": "27 W"}],
        "perguntas": [{"nome": "Cor", "pergunta": "Que cor?", "opcoes": ["Branco", "Preto"]}]}))
    assert g.material == "fonte para Raspberry Pi 5"  # o do motor juntava 27 W: fica o pedido
    assert [(p.chave, p.texto, p.opcoes) for p in g.perguntas] == [
        ("Tensão", "Tensão: 5,1 V? O pedido não o diz.", ["5,1 V"]),
        ("Potência", "Potência: 27 W? O pedido não o diz.", ["27 W"]),
        ("Cor", "Que cor?", ["Branco", "Preto"])]
    g.responder(["5,1 V"])
    g.responder([])  # a potência: não sei, não entra
    g.responder(["Branco"])
    g.responder([], "1")
    assert g.atual().pesquisas == ["fonte para Raspberry Pi 5 · 5,1 V Branco"]
    # a marca deduzida pergunta-se depois das perguntas do motor
    g = GuiaoMotor("cilindro 32x100")
    g.receber(ler_questionario({"material": "cilindro pneumático", "sabido": [
        {"nome": "Marca", "valor": "Festo"}, {"nome": "Norma", "valor": "ISO 15552"}],
        "perguntas": [{"nome": "Amortecimento", "pergunta": "Que amortecimento?", "opcoes": ["PPV", "PPS"]}]}))
    assert [p.chave for p in g.perguntas] == ["Norma", "Amortecimento", "Marca"]
    assert g.material == "cilindro pneumático"  # "pneumático" é do nome do tipo: não conta
    # o que o pedido contraria não entra nem se pergunta: pesquisa-se o que se escreveu
    g = GuiaoMotor("cilindro SMC diâmetro 32")
    g.receber(ler_questionario({"material": "cilindro pneumático", "sabido": [
        {"nome": "Marca", "valor": "Festo"}, {"nome": "Diâmetro", "prefixo": "diâmetro", "valor": "40 mm"}],
        "perguntas": [{"nome": "Curso", "pergunta": "Que curso?", "prefixo": "curso", "opcoes": ["50 mm", "100 mm"]}]}))
    assert g.sabido == [] and [p.chave for p in g.perguntas] == ["Curso"]
    g.responder(["100 mm"])
    g.responder([], "1")
    assert g.atual().pesquisas == ["cilindro SMC diâmetro 32 · curso 100 mm"]
    # o material do motor: só sem medidas, marcas ou subtipos a mais, do mesmo tipo e sem perder um "sem"
    assert not muda_o_pedido("cilindro pneumático", "cilindro")
    assert muda_o_pedido("cilindro pneumático de duplo efeito", "cilindro")
    assert muda_o_pedido("cilindro pneumático Festo", "cilindro")
    assert muda_o_pedido("projetor LED 50W 4000K", "projetor LED 30W 6000K")
    assert muda_o_pedido("cilindro pneumático", "caixa para raspberry pi 5")
    assert muda_o_pedido("projetor LED com tripé", "projetor sem tripé")
    g = GuiaoMotor("projetor LED 30W 6000K IP65")
    g.receber(ler_questionario({"material": "projetor LED 50W 4000K", "perguntas": [
        {"nome": "Tripé", "pergunta": "Com tripé?", "opcoes": ["Sim", "Não"]}]}))
    g.responder(["Sim"])
    g.responder([], "1")
    assert g.atual().pesquisas == ["projetor LED 30W 6000K IP65 · com tripé"]
    # dito: escrito ou lido pelas regras; None: diz outra coisa
    assert dito_no_pedido("diâmetro", "32 mm", "cil festo 32x100") is True
    assert dito_no_pedido("tensão", "5,1 V", "fonte para Raspberry Pi 5") is False
    assert dito_no_pedido("", "Festo", "cilindro SMC") is None
    assert pergunta_de_confirmar("Tensão", "", "24V DC", "fonte 24V").texto == "Tensão: 24V DC? O pedido não diz DC."
    assert ler_questionario({"material": "x", "sabido": [{"nome": "Marca", "valor": "Não sei"}]}).sabido == []
    campos = dict(pedido="fonte para Raspberry Pi 5", tipo="Não sei", material="", ja_sabido="nada",
                  respostas="nenhuma", ronda=1)
    assert "o que deduzes" in prompts.render("questionario", **campos)  # o motor também o recebe


def test_questionario__ficha_do_que_se_vai_comparar():
    """Antes de pesquisar, o que se vai comparar e como: o tipo, o código e as características em grupos, com os
    limites do regras.toml; sem nada que se compare além da marca, o aviso (regra 9.10)."""
    from app.dominio.questionario import Resumo, SO_A_MARCA, SO_O_TIPO

    def n(x):
        return f"{x:g}".replace(".", ",")
    v = parametros.v()
    assert Resumo(["projetor LED 30W 6000K IP65 com tripé"], 1).ficha() == (
        "Vai comparar:\nTipo de material: projetor.\nTem de ser igual: tripé.\nIgual ou superior: IP65.\n"
        f"Pode diferir: 6000 K (± {n(v.cor_da_luz_k)} K), 30 W (± {n(v.potencia_iluminacao_pct)} %).")
    assert Resumo(["fonte 24V 5A"], 1).ficha() == (
        "Vai comparar:\nTipo de material: fonte de alimentação.\nTem de ser igual: 24 V.\n"
        f"Igual ou superior: 5 A (até {n(v.fonte_max_vezes)} vezes).")
    assert Resumo(["disjuntor 1P 16A curva C Hager", "disjuntor 1P 20A curva C Hager"], 1).ficha() == (
        "Vai comparar:\nTipo de material: disjuntor.\nTem de ser igual: 16 A ou 20 A, 1P, curva C, Hager.")
    assert Resumo(["DSNU-32-100-PPV-A"], 1).ficha() == (
        "Vai comparar:\nCódigo: DSNU-32-100-PPV-A.\nNúmeros sem unidade (só o mesmo número): 32, 100.")
    assert Resumo(["tomada schuko", "tomada schuko Legrand"], 1).ficha() == (
        f"Vai comparar:\nTem de ser igual: Legrand (só nalgumas pesquisas).\n{SO_A_MARCA}")
    assert Resumo(["disjuntor"], 1).ficha() == f"Vai comparar:\nTipo de material: disjuntor.\n{SO_O_TIPO}"
    assert Resumo([], 1).ficha() == ""


def test_questionario__numero_escrito_leva_a_unidade_das_opcoes():
    """Um número escrito em "Outro" leva a unidade das opções, se todas as que têm número tiverem a mesma; senão fica
    como se escreveu (regra 9.11)."""
    from app.dominio.questionario import com_a_unidade
    assert com_a_unidade("24", ["12V DC", "24V DC"]) == "24V DC"
    assert com_a_unidade("40", ["25 mm", "32 mm"]) == "40 mm"
    assert com_a_unidade("2,5", ["1,5 mm2", "4 mm2"]) == "2,5 mm2"
    assert com_a_unidade("4", ["1P", "2P", "3P"]) == "4P"
    assert com_a_unidade("5", ["5,1 V"]) == "5 V"  # a pergunta de confirmar (9.9) tem uma só opção
    for texto, opcoes in [("1/2", ["1/8", "1/4"]), ("4", ["3G1,5", "3G2,5"]), ("10", ["16A", "20 mm"]),
                          ("6", ["2 polos", "4 polos"]), ("20", ["Festo", "SMC"]), ("24 V", ["12V DC"])]:
        assert com_a_unidade(texto, opcoes) == texto
    g = GuiaoMotor("fonte de alimentação")
    g.receber(ler_questionario({"material": "fonte de alimentação", "perguntas": [
        {"nome": "Tensão", "pergunta": "Que tensão?", "opcoes": ["12V DC", "24V DC"]}]}))
    g.responder([], "48")
    g.responder([], "1")
    assert g.atual().pesquisas == ["fonte de alimentação · 48V DC"]
    g = Guiao()  # nas perguntas fixas também
    for valores, outro in [(["Elétrico"], ""), (["Disjuntor"], ""), (["1P"], ""), ([], "80")]:
        g.responder(valores, outro)
    assert g.escolhas == {"Polos": ["1P"], "Corrente": ["80A"]}


def test_conversa__resumo_mostra_o_que_se_vai_comparar(qapp):
    """Por baixo do que vai pesquisar, na mesma mensagem, o que se vai comparar (regra 9.10)."""
    c = PainelConversa()
    c.chips["Elétrico"].click()
    c.chips["Disjuntor"].click()
    for escolha in ("1P", "16A", "curva C"):
        c.chips[escolha].click()
        c.b_continuar.click()
    while "10" not in c.chips:
        c.chips[NAO_SEI].click()
    c.chips["10"].click()
    assert c.bolhas()[-1] == "Vou pesquisar:\ndisjuntor 1P 16A curva C\nQuantidade: 10"
    assert c.ficha is not None and c.ficha.texto == ("Vai comparar:\nTipo de material: disjuntor.\n"
                                                     "Tem de ser igual: 16 A, 1P, curva C.")
    c.recomecar()
    assert c.ficha is None
    c.deleteLater()


def test_caracteristicas__palavra_no_meio_do_tipo_tambem_se_compara():
    """O que aconteceu: em "fonte para Raspberry Pi 5 · 5,1 V" o "para Raspberry" deixou de se comparar: o padrão do
    tipo ("fonte ... 5,1 V") apanhava tudo o que estava no meio. Do tipo só são as palavras do nome dele (regra 3.4)."""
    def lidas(pedido):
        return [(m[0], m[1]) for m in comparar(pedido, "").medidas]
    assert ("característica", "latão") in lidas("válvula latão 5/2")
    assert ("característica", "industrial") in lidas("fonte industrial 24V")
    c = comparar("fonte para Raspberry Pi 5 · 5,1 V", "Fonte de alimentação 5,1 V 3 A USB-C")
    assert ("compatível com", "Raspberry", "", POR_CONFIRMAR) in c.medidas
    assert lidas("tubo pneumático PU 12 mm") == [("medida", "12 mm")]  # "pneumático" é do nome do tipo


def test_caracteristicas__sem_x_no_pedido_e_ao_contrario():
    """O que aconteceu: "projetor sem tripé" dava Não confere a um projetor "sem tripé" e Confere a um "com tripé".
    "Sem X" no pedido confere com "sem X" ou "X vendido à parte" e não confere com "com X"; se a página não fala de X,
    ou só diz "compatível com X", fica por confirmar (regra 3.14)."""
    pedido = "projetor sem tripé 30W"
    c = comparar(pedido, "Projetor LED 30W sem tripé")
    assert not c.diferentes and ("característica", "sem tripé", "sem tripé", CONFERE) in c.medidas
    assert not comparar(pedido, "Projetor LED 30W, tripé vendido à parte").diferentes
    assert comparar(pedido, "Projetor LED 30W com tripé").diferentes == ("com tripé",)
    for produto in ("Projetor LED 30W", "Projetor LED 30W compatível com tripé"):
        c = comparar(pedido, produto)
        assert not c.diferentes and "sem tripé" in c.em_falta
    assert comparar("projetor com tripé", "Projetor LED sem tripé").diferentes == ("sem tripé",)  # "com X": como antes


# ---------------------------------------------------------------- outro material, noutra língua, e os catálogos (3.18, 7.6)
CASQUILHO = "casquilho duplo 3/4"


def test_caracteristicas__tipo_que_a_tabela_nao_conhece_noutra_lingua():
    """O que aconteceu: para "casquilho duplo 3/4" o "Double nipple E-3/4-3/4-MS" da Festo não aparecia, porque não
    partilhava com o pedido nenhuma palavra em português. Agora conta a palavra traduzida ("duplo" e "double") e o tipo
    como se escreve noutras línguas ("niple", "nipple"); o que partilha uma palavra mas não diz o tipo fica com "O que
    é: casquilho" por confirmar, no máximo Falta confirmar (regra 3.18)."""
    from app.dominio.questionario import muda_o_pedido
    for produto in ("Double nipple E-3/4-3/4-MS", "Niple duplo 3/4 latão", "Bushing 3/4 double"):
        c = comparar(CASQUILHO, produto)
        assert mesmo_material(CASQUILHO, produto) and not c.diferentes, produto
        assert "o que é" not in [m[0] for m in c.medidas], produto
    c = comparar(CASQUILHO, "Double check valve 3/4")
    assert mesmo_material(CASQUILHO, "Double check valve 3/4")  # partilha "duplo": aparece, mas não como Igual
    assert ("o que é", "casquilho", "", POR_CONFIRMAR) in c.medidas and c.em_falta == ("se é casquilho",)
    assert not mesmo_material(CASQUILHO, "Suporte de parede")  # nenhuma palavra do material, nem traduzida
    # com um código no pedido, o código diz o que é
    assert not [m for m in comparar("casquilho QSL-10H", "Racor rápido QSL-10H").medidas if m[0] == "o que é"]
    # o questionário não conta esta linha: o material que o motor deduziu continua a não mudar o pedido (9.9)
    assert not muda_o_pedido("mola de gás", "peça para abrir uma porta")


@pytest.mark.parametrize("pedido, titulos, site, serie, motivo", [
    # não aparecem: o título diz outro material (mesmo numa série de um fabricante)
    (CASQUILHO, ["Buy Double Knuckle Joint - Y online | SMC Portugal", "Double Knuckle Joint - Y"], "smc.eu", True,
     "(«Double Knuckle Joint - Y») não diz «casquilho»: é outro material"),
    (CASQUILHO, ["Caçonetes - Manutan.pt", "Caçonetes"], "manutan.pt", False, "é outro material"),
    (CASQUILHO, ["001973 SUP DUP BORNES QD PLEXO 3/4F | Sonepar Portugal"], "loja.sonepar.pt", False,
     "é outro material"),
    ("racor cotovelo 10mm", ["Página 0", "Válvula"], "smc.eu", False, "não diz que é um racor: é outro material"),
    # não aparecem: um tipo que a tabela não conhece, com outras palavras e nada do que o pedido pede
    (CASQUILHO, ["CASQUILHO E14 P/ABAJUR 463TRP | Sonepar Portugal"], "loja.sonepar.pt", False,
     "não confirma nada do que o pedido diz (3/4\", duplo)"),
    (CASQUILHO, ["Caixa de casquilhos atravessantes, 14 unidades médias - Manutan.pt"], "manutan.pt", False,
     "não confirma nada do que o pedido diz"),
    ("válvula de esfera 1/2 latão", ["Válvula de retenção"], "manutan.pt", False, "não confirma nada"),
    # aparecem: o mesmo material (também noutra língua), um título que não diz nada (um código, a marca, "Produto 1"),
    # a série de um fabricante, só o tipo, um tipo da tabela (tem as regras dele) e um pedido só com medidas
    (CASQUILHO, ["Casquilho duplo latão 3/4 - Manutan.pt"], "manutan.pt", False, None),
    (CASQUILHO, ["Compre Niple duplo E, ESK online | Festo BR", "Niple duplo E, ESK"], "festo.com", True, None),
    (CASQUILHO, ["Casquilhos - Manutan.pt"], "manutan.pt", False, None),
    ("racor cotovelo 10mm", ["Página 0", "Produto 1"], "fabricante3.com", False, None),
    ("racor cotovelo 10mm", ["KQ2L10-02AS | SMC"], "smc.eu", False, None),
    ("racor cotovelo 10mm", ["Racor QSL-10H | Festo"], "festo.com", False, None),
    ("racor cotovelo 10mm", ["Racores instantâneos"], "smc.eu", False, None),
    ("cilindro pneumático 32x100", ["Cilindro ISO 15552"], "manutan.pt", False, None),
    ("fonte 24V 5A", ["Fontes de alimentação | Manutan"], "manutan.pt", False, None),
    ("fonte 24V 5A", ["Mean Well LRS-120-24 | RS"], "pt.rs-online.com", False, None),
    ("fonte alimentação Raspberry pi", ["SC0748 | Fuente de alimentación para Raspberry Pi"], "es.rs-online.com",
     False, None),
    ("parafuso M8x30", ["Parafusos de cabeça sextavada"], "manutan.pt", False, None),
])
def test_exa__opcao_de_outro_material_nao_aparece(pedido, titulos, site, serie, motivo):
    """Uma página que não se comparou (não se leu, sem referência, série, categoria) não aparece se o título diz outro
    material, ou, num tipo que a tabela não conhece, o tipo com outras palavras e nada do que o pedido pede; o motivo
    fica no Porquê?. Só se esconde com prova: o que não se sabe fica (regra 7.6)."""
    from app.dominio.descoberta_web import medidas_por_confirmar, opcao_que_nao_se_mostra
    medidas = medidas_por_confirmar(pedido, " ".join(titulos))[0]
    marca = {"smc.eu": "SMC", "festo.com": "Festo"}.get(site)
    achado = opcao_que_nao_se_mostra(pedido, titulos, medidas, site, marca, serie)
    assert (achado is None) if motivo is None else (motivo in (achado or "")), achado


def test_exa__opcao_num_pedido_com_codigo_aparece_sempre():
    """Num pedido com código, o código decide: uma opção não se esconde pelo título (regra 7.6)."""
    from app.dominio.descoberta_web import medidas_por_confirmar, opcao_que_nao_se_mostra
    medidas = medidas_por_confirmar("racor QSL-10H", "Válvula")[0]
    assert opcao_que_nao_se_mostra("racor QSL-10H", ["Válvula"], medidas, "smc.eu", "SMC") is None


def test_exa__sem_o_vocabulario_o_que_confirma_tudo_fica(monkeypatch):
    """Sem a app saber como se escreve "casquilho" noutras línguas, um título que confirma tudo o que o pedido pede
    ("Double nipple E-3/4-3/4-MS": duplo e 3/4) fica; o que só partilha uma palavra ("Double Knuckle Joint") e o que
    diz outro tipo da tabela ("Eletroválvula 1/4" para "racor 1/4") não (regra 7.6)."""
    from app.dominio import caracteristicas as cr, tradutor
    from app.dominio.descoberta_web import medidas_por_confirmar, opcao_que_nao_se_mostra
    monkeypatch.delitem(tradutor.TIPO_NOUTRAS_LINGUAS, "casquilho")  # a tabela está agora no tradutor

    def motivo(pedido, titulo):
        return opcao_que_nao_se_mostra(pedido, [titulo], medidas_por_confirmar(pedido, titulo)[0]) or ""
    assert not cr.tem_o_tipo(CASQUILHO, "Double nipple E-3/4-3/4-MS", certeza=True)
    assert motivo(CASQUILHO, "Double nipple E-3/4-3/4-MS") == ""
    assert "é outro material" in motivo(CASQUILHO, "Double Knuckle Joint")
    assert "é outro material" in motivo("racor 1/4", "Eletroválvula 1/4")


@pytest.mark.parametrize("pedido, produto, palavra", [
    ("eletroválvula 2/2 G3/8 latão", "Electroválvula 2/2 G3/8 cuerpo de latón", "latão"),
    (CASQUILHO, "Casquillo doble 3/4 latón", "duplo"),
    ("racor cotovelo 10mm", "Racor codo 10 mm", "cotovelo"),
    ("cabo flexível 3x1.5", "Cable flexible 3x1,5 mm2", "flexível"),
    ("caixa estanque IP65", "Caja estanca IP65", "estanque"),
    ("parafuso inox M8", "Tornillo acero inoxidable M8", "inox"),
    ("racor redução 8-6", "Racor de reducción 8-6", "redução"),
])
def test_tradutor__palavras_do_pedido_em_espanhol(pedido, produto, palavra):
    """As lojas de Espanha (es.rs-online.com, es.rubix.com) escrevem em espanhol: latón, doble, codo, estanca,
    inoxidable confirmam latão, duplo, cotovelo, estanque, inox, como em inglês (regra 3.19)."""
    [m] = [m for m in comparar(pedido, produto, "", None).medidas if m[1] == palavra]
    assert m[3] == CONFERE


def test_tradutor__tipo_noutras_linguas():
    """O tipo do material noutras línguas, num só sítio: "Tornillo hexagonal" e "Hex bolt" dizem parafuso, "Caja" diz
    caixa; um tipo de que a app não sabe a tradução continua por confirmar, sem esconder nada (regras 3.18, 3.19)."""
    from app.dominio.caracteristicas import tem_o_tipo
    from app.dominio.tradutor import tipo_noutras_linguas
    assert tem_o_tipo("parafuso inox M8", "Tornillo hexagonal M8", certeza=True)
    assert tem_o_tipo("parafuso inox M8", "Hex bolt M8", certeza=True)
    assert not tem_o_tipo("parafuso inox M8", "Tuerca M8", certeza=True)
    assert tem_o_tipo("caixa estanque IP65", "Caja estanca", certeza=True)
    assert tem_o_tipo("rolamento 6204", "Rodamiento rígido de bolas 6204", certeza=True)
    assert "fuente" in tipo_noutras_linguas("fonte") and "laton" not in tipo_noutras_linguas("fonte")
    assert tipo_noutras_linguas("tinteiro") == () and tem_o_tipo("tinteiro preto", "Cartucho negro")


def test_tradutor__cabo_em_ingles_e_espanhol_le_os_condutores():
    """O que faltava: "Cable flexible 3x1,5 mm2" não lia os condutores (só "cabo" dizia que era um cabo); "cable" é
    a palavra inglesa e espanhola (regra 3.19)."""
    for produto in ("Cable flexible 3x1,5 mm2", "Cabo flexível 3x1,5 mm2", "Cable H07RN-F 3G1,5"):
        [m] = [m for m in comparar("cabo flexível 3x1.5", produto, "", None).medidas if m[0] == "condutores"]
        assert m[3] == CONFERE, produto


def test_tradutor__pedido_em_ingles_so_do_portugues():
    """O pedido é em português: a pesquisa em inglês (regra 7.2) usa o glossário do tradutor, só do português; o que
    não está no glossário fica ("niquelado"), e os tipos novos, que só servem para ler as páginas, não mudam a
    pesquisa ("mola de gás" não vira "spring gas") (regra 3.19)."""
    from app.dominio.tradutor import em_ingles as traduz
    assert traduz("eletroválvula 2/2 G3/8 latão") == "solenoid valve 2/2 g3/8 brass"
    assert traduz("casquilho niquelado") is None and traduz("mola de gás") == "mola gas"
    assert em_ingles is traduz  # o da descoberta_web é o do tradutor


@pytest.mark.parametrize("pedido, produto, estado", [
    ("projetor LED 50W com tripé", "Foco LED 50W con trípode", CONFERE),
    ("projetor LED 50W com tripé", "Foco LED 50W sin trípode", NAO_CONFERE),
    ("projetor LED 50W com tripé", "Foco LED 50W, trípode se vende por separado", NAO_CONFERE),
    ("projetor LED 50W com tripé", "Foco LED 50W, trípode no incluido", NAO_CONFERE),
    ("projetor LED 50W sem tripé", "Foco LED 50W sin trípode", CONFERE),
    ("projetor LED 50W sem tripé", "Foco LED 50W con el trípode", NAO_CONFERE),
    ("projetor LED 50W sem tripé", "Foco LED 50W compatible con trípode", POR_CONFIRMAR),
])
def test_tradutor__pagina_em_espanhol_diz_se_traz_a_peca(pedido, produto, estado):
    """Numa página em espanhol, "con", "sin", "se vende por separado" e "no incluido" dizem se o projetor traz o
    tripé, como "com", "sem" e "vendido à parte"; num pedido "sem tripé", "compatible con" não diz que o traz
    (regras 3.14, 3.19)."""
    [m] = [m for m in comparar(pedido, produto, "", None).medidas if m[1].endswith("tripé")]
    assert m[3] == estado


def test_tradutor__estado_do_produto_em_espanhol():
    """O estado numa página em espanhol: "segunda mano" e "Condición: usado" são usado; "puede ser usado en" não diz o
    estado (regras 4.11, 3.19)."""
    from app.dominio.caracteristicas import estado_lido
    assert estado_lido("Fuente 24V segunda mano", "", "fonte 24V") == "usado"
    assert estado_lido("Fuente 24V", "Condición: usado", "fonte 24V") == "usado"
    assert estado_lido("Fuente 24V", "Puede ser usado en armarios", "fonte 24V") is None


@pytest.mark.parametrize("texto, em_portugues", [
    ("Caja estanca IP65 200x150", "caixa estanque IP65 200x150"),
    ("Tornillos hexagonales acero inoxidable M8", "parafuso hexagonales inox M8"),
    ("Power supply 24 V DC 5 A, single phase", "fonte de alimentacao 24 V DC 5 A, monofasico"),
    ("Brass push-in fitting, male thread G1/4", "latao racor rapido, rosca macho G1/4"),
    ("Foco LED 50W, trípode se vende por separado", "Foco LED 50W, tripe vendido a parte"),
    ("Accessory for power supply", "Accessory para fonte de alimentacao"),
    ("Red LED 5 mm", "vermelho LED 5 mm"),
    ("Cable de red Cat6 2 m", "cabo de red Cat6 2 m"),  # espanhol: rede, não vermelho
    ("Socket head cap screw M6", "Socket head cap parafuso M6"),  # "socket" tem dois sentidos
    ("Raspberry Pi 5 Case, black", "Raspberry Pi 5 Case, preto"),  # "case" é caixa ou capa
    ("Top Cable Toxfree 3x1,5", None),  # uma marca não se traduz
    ("Electroválvula Festo MN1H-2-3/8-MS", None),  # o código não muda
])
def test_tradutor__produto_lido_em_portugues(texto, em_portugues):
    """O produto em inglês ou em espanhol lê-se também em português: o original fica e a linha traduzida vem a seguir.
    Só o que tem um sentido: códigos, medidas, marcas e palavras com dois sentidos ficam como estão (regra 3.19)."""
    from app.dominio.tradutor import em_portugues as traduz
    assert traduz(texto) == (texto if em_portugues is None else f"{texto}\n{em_portugues}")


@pytest.mark.parametrize("texto", [
    "Fonte de alimentação SITOP PSU100S 24 V DC/5 A monofásica 120/230 V AC", "Casquilho duplo 3/4 latão niquelado",
    "Simples ou duplo?", "Uma mínima confere se for igual ou superior", "Projetor LED com tripé, foco regulável",
    "Cinta de amarração", "Quadros Schneider Electric",
])
def test_tradutor__texto_portugues_fica_igual(texto):
    """Um texto em português não ganha nada: "simples" não é o plural de "simple", "se for" não é "for", e "foco",
    "cinta" e as marcas ficam (regra 3.19)."""
    from app.dominio.tradutor import em_portugues as traduz
    assert traduz(texto) == texto


@pytest.mark.parametrize("pedido, produto, pagina, esperado", [
    ("fonte de alimentação 24V 5A monofásica", "Power supply 24 V DC 5 A, single phase", "",
     [("monofásico", CONFERE), ("5 A", CONFERE), ("24 V", CONFERE)]),
    ("fonte de alimentação 24V 5A monofásica", "Power supply 24 V DC 5 A, three phase", "",
     [("monofásico", NAO_CONFERE), ("5 A", CONFERE), ("24 V", CONFERE)]),
    ("caixa Raspberry Pi 5 preta", "Caja para Raspberry Pi 5 roja", "",
     [("cor preto", MUDA), ("5", CONFERE), ("Raspberry", CONFERE)]),
    ("caixa Raspberry Pi 5 preta", "Raspberry Pi 5 Case, black", "",
     [("cor preto", CONFERE), ("5", CONFERE), ("Raspberry", CONFERE)]),
    ("cilindro pneumático duplo efeito 32x100", "Cilindro neumático doble efecto 32x100", "",
     [("diâmetro 32 mm", CONFERE), ("curso 100 mm", CONFERE), ("pneumático", CONFERE), ("duplo", CONFERE),
      ("efeito", CONFERE)]),
])
def test_tradutor__comparacao_com_o_produto_em_portugues(pedido, produto, pagina, esperado):
    """As regras, escritas para o português, aplicam-se ao produto em inglês ou espanhol: monofásico ("single phase"),
    a cor ("red", "roja", "black"), duplo efeito ("doble efecto") (regra 3.19)."""
    assert [(m[1], m[3]) for m in comparar(pedido, produto, pagina, None).medidas] == esperado


def test_tradutor__o_que_se_mostra_da_pagina_e_o_original():
    """A página lê-se em português, mas o que se mostra é o que lá está escrito: "na página: «Output current 5 A»", não
    a tradução (regra 3.19)."""
    [m] = [m for m in comparar("fonte 24V 5A", "Fonte 24 V", "Output current 5 A", None).medidas if m[1] == "5 A"]
    assert (m[2], m[3]) == ("5 A (na página: «Output current 5 A»)", CONFERE)


def test_tradutor__racor_acodado_da_rs_aparece():
    """O que aconteceu: para "racor de cotovelo NPT 1/8 8 mm Macho", o "0109 08 11 | Acoplamiento de compresión ...
    Acodado Roscado Macho NPT 1/8 in Tubo ... 8 mm" da RS ficou escondido como outro material: "acoplamiento de
    compresión" é um racor e "acodado" é cotovelo. A Rubix é uma loja (regras 3.18, 3.19, 7.2)."""
    from app.dominio.descoberta_web import medidas_por_confirmar, opcao_que_nao_se_mostra
    pedido = "racor de cotovelo · NPT 1/8 8 mm Macho"
    titulo = ("0109 08 11 | Acoplamiento de compresión de latón Parker, Acodado Roscado Macho NPT 1/8 in Tubo Hembra "
              "Métrica 8 mm | RS")
    medidas = medidas_por_confirmar(pedido, titulo)[0]
    assert all(m[3] == CONFERE for m in medidas) and len(medidas) == 4
    assert opcao_que_nao_se_mostra(pedido, [titulo], medidas, "pt.rs-online.com", "Parker") is None
    assert "es.rubix.com" in parametros.atual().exa_lojas


def test_tradutor__vocabulario_so_no_tradutor():
    """O vocabulário está num só sítio: cada palavra espanhola tem a inglesa (sem ela, um tipo deixava de ficar por
    confirmar), e as tabelas antigas já não estão na comparação nem na pesquisa na Web (regra 3.19)."""
    from app.dominio import caracteristicas as cr, descoberta_web as dw, tradutor as tr
    sem_ingles = [pt for pt in tr.EM_ESPANHOL if not (tr.GLOSSARIO.get(pt) or tr.SO_NA_COMPARACAO.get(pt))]
    assert not sem_ingles, sem_ingles
    for nome in ("_TIPO_NOUTRAS_LINGUAS", "_EM_INGLES", "_SINONIMOS", "_COTOVELO"):
        assert not hasattr(cr, nome), nome
    assert not hasattr(dw, "_PALAVRAS") and not hasattr(dw, "_FRASES")
    assert tr.traducoes("latao") == ("brass", "laton") and tr.traducoes("de") == ()
    assert tr.sinonimo_no_texto("cotovelo", "Racor en L 10 mm") is False  # "en L" não é "em L"
    assert tr.sinonimo_no_texto("cotovelo", "Racor em L 10 mm") and tr.sinonimo_no_texto("cotovelo", "Codo 10 mm")


@pytest.mark.parametrize("pedido, nome, pagina, aparece", [
    # o tipo, com outras palavras, e nada do que o pedido pede, nem na página: não aparece
    (CASQUILHO, "CASQUILHO E14 P/ABAJUR", "Casquilho E14 para abajur, em plástico branco, 250V 2A.", False),
    ("caixa estanque IP65 200x150", "Caixa de ferramentas metálica", "Caixa de ferramentas em aço, 5 gavetas.", False),
    ("cabo flexível 3x1.5", "Cabo de rede Cat6", "Cabo de rede UTP Cat6, 2 m.", False),
    # ficam: confirma alguma coisa, só diz o tipo, um tipo da tabela, um pedido com código
    (CASQUILHO, "Casquilho duplo 3/4 latão", "Casquilho duplo em latão 3/4.", True),
    (CASQUILHO, "Casquilhos", "Casquilho.", True),
    ("caixa Raspberry Pi 5 preta", "Caixa para Raspberry Pi 5", "Caixa oficial preta para Raspberry Pi 5.", True),
    ("caixa estanque IP65 200x150", "Caixa de ferramentas metálica", "Caixa estanque IP65 com 200x150 mm.", True),
    ("racor 1/4 rapido", "Racor instantâneo reto", "Racor.", True),
    ("fonte de alimentação 24V 5A", "Fonte de alimentação DIN", "Fonte.", True),
    ("6EP1333-2BA20", "Fonte SITOP", "Fonte.", True),
])
def test_resultado__linha_comparada_que_nao_confirma_nada_nao_aparece(pedido, nome, pagina, aparece):
    """O que faltava: com a página lida e uma referência, "CASQUILHO E14 P/ABAJUR" para "casquilho duplo 3/4" ainda
    aparecia como Falta confirmar. Uma linha comparada tem a mesma prova das opções, com a página: num tipo que a tabela
    não conhece e num pedido com uma palavra que diz de que tipo é, o nome diz o tipo com outras palavras e nem ele nem
    a página confirmam nada do que o pedido pede. O que confirma alguma coisa, ou só diz o tipo, fica (regra 7.6)."""
    fora, motivos = [], []
    c = candidate(pedido, 1, "ABC-123", None, "Exa · loja.pt", nome, "https://loja.pt/p/1", None, None, 0.5,
                  origem="exa", nota="lido", texto=pagina)
    linhas = rank_candidates([c], pedido, 0, None, "Exa", fora=fora, motivos=motivos)
    assert bool(linhas) is aparece and bool(fora) is (not aparece)
    assert len(motivos) == (0 if aparece else 1)
    assert all(m.startswith(f"https://loja.pt/p/1: nem o nome («{nome}») nem a página confirmam nada do que o pedido "
                            "diz (") for m in motivos)


def test_resultado__linha_comparada_que_nao_confere_continua_a_dizer_nao_serve():
    """Uma linha comparada que contraria o pedido (1/2" para 3/4") continua na tabela como Não serve, com o porquê:
    a regra 7.6 só tira as que têm tudo Por confirmar; e o motivo diz o que o pedido pede (regra 7.6)."""
    from app.dominio.descoberta_web import linha_que_nao_se_mostra
    nome = "Casquilho de redução 1/2"
    medidas = comparar(CASQUILHO, nome, "Casquilho de redução em latão, rosca 1/2.", None, pagina_do_produto=True).medidas
    assert any(m[3] == NAO_CONFERE for m in medidas)
    assert linha_que_nao_se_mostra(CASQUILHO, nome, medidas) is None
    nome = "CASQUILHO E14 P/ABAJUR"
    medidas = comparar(CASQUILHO, nome, "Para abajur.", None, pagina_do_produto=True).medidas
    assert linha_que_nao_se_mostra(CASQUILHO, nome, medidas) == (
        "nem o nome («CASQUILHO E14 P/ABAJUR») nem a página confirmam nada do que o pedido diz (3/4\", duplo)")
    # as palavras do site não dizem o que é: "Casquilho Leroy" de leroy.pt só diz o tipo
    medidas = comparar(CASQUILHO, "Casquilho Leroy", "", None, pagina_do_produto=True).medidas
    assert linha_que_nao_se_mostra(CASQUILHO, "Casquilho Leroy", medidas, "leroy.pt") is None


CASQUILHO_LIXO = [("https://www.festo.com/media/catalogo-casquilhos.pdf", "Catálogo de casquilhos e niples"),
                  ("https://www.smc.eu/pt-pt/casquilho-e14", "CASQUILHO E14 P/ABAJUR"),
                  ("https://www.smc.eu/pt-pt/rotula-dupla", "Double Knuckle Joint")]


def test_exa__casquilho_duplo_sem_catalogos_nem_outros_materiais(store, project, chave_exa, tmp_path):
    """O que aconteceu: para "casquilho duplo 3/4" a tabela mostrava catálogos em PDF, um casquilho de candeeiro e uma
    rótula, e não o niple duplo da Festo. Agora o PDF nem se pede e o outro material não aparece, com o motivo no
    Porquê? (regra 7.6); o "Double nipple E-3/4-3/4-MS" é o mesmo material, noutra língua: Igual (regra 3.18)."""
    from app.dominio.descoberta_web import DOCUMENTO_PDF
    log = []
    res = com_exa_titulos(store, project, CASQUILHO_LIXO, log=log, tmp=tmp_path / "a").procurar_na_web(CASQUILHO)
    assert res.resultados == [] and CASQUILHO_LIXO[0][0] not in log
    porque = "\n".join(res.processo["exa"])
    assert "(«CASQUILHO E14 P/ABAJUR») não confirma nada do que o pedido diz (3/4\", duplo)" in porque
    assert "(«Double Knuckle Joint») não diz «casquilho»: é outro material" in porque and DOCUMENTO_PDF in porque
    assert any(a.startswith("Exa: 2 página(s)") and "Porquê?" in a for a in res.avisos)
    links = [*CASQUILHO_LIXO, ("https://www.festo.com/pt/pt/a/15629", "Double nipple E-3/4-3/4-MS")]
    [r] = com_exa_titulos(store, project, links, tmp=tmp_path / "b").procurar_na_web(CASQUILHO).resultados
    assert (r["referencia"], r["confianca"], r["link"]) == ("E-3/4-3/4-MS", IGUAL, links[-1][0])


def test_exa__nome_do_site_no_titulo_nao_e_outro_material(store, project, chave_exa, tmp_path):
    """O que aconteceu (avaliação, fonte Siemens): "6EP1333-2BA20 - Siemens SiePortal", de sieportal.siemens.com, ficou
    escondida como outro material por causa de "SiePortal". As palavras do endereço da página são do site, não dizem o
    que o produto é: a página fica, com o código do título (regra 7.6)."""
    url = "https://eportal.festo.com/p/qsl-10h"  # não se lê (HTTP 404); o título só tem o código e o nome do site
    res = com_exa_titulos(store, project, [(url, "QSL-10H - Festo Eportal")], tmp=tmp_path).procurar_na_web(
        "racor cotovelo 10mm")
    [r] = res.resultados
    assert (r["referencia"], r["link"], r["opcao"]) == ("QSL-10H", url, True)
    assert not any("outro material" in x for x in res.processo["exa"])


def test_caracteristicas__material_no_codigo_do_fabricante():
    """O que aconteceu (avaliação, eletroválvula Festo): a MN1H-2-3/8-MS ficava em 3.º, com o latão por confirmar; o
    "MS" do código Festo é latão (Messing). Só numa marca da tabela e num pedaço do código depois do primeiro (regra
    3.25)."""
    pedido = "eletroválvula Festo 2/2 vias G3/8 latão"

    def latao(produto, marca):
        return next(m[3] for m in comparar(pedido, produto, "", marca).medidas if m[1] == "latão")
    assert latao("Válvula solenoide MN1H-2-3/8-MS", "Festo") == CONFERE
    assert latao("Festo válvula solenoide MN1H-2-3/8-MS", None) == CONFERE  # a marca escrita no produto
    assert latao("Válvula solenoide MN1H-2-3/8-MS", None) == POR_CONFIRMAR  # sem se saber a marca do produto
    assert latao("Válvula solenoide MN1H-2-3/8", "Festo") == POR_CONFIRMAR
    assert latao("Válvula XYZ-2-3/8-MS", "SMC") == POR_CONFIRMAR  # noutra marca, o "MS" não se sabe o que é
    assert latao("Válvula MS 3/8", "Festo") == POR_CONFIRMAR  # não é um pedaço de um código


def test_resultado__opcoes_do_site_da_marca_primeiro_e_as_que_mudam_depois():
    """O que aconteceu (avaliação, fonte Siemens): a 6EP1333-2BA20 do site da Siemens, com um título só com o código,
    ficava em 4.º, atrás de uma de outra gama (PSU8200) e de outras marcas. Entre as opções, as que mudam alguma coisa
    vão depois; com a marca no pedido, as do site da marca primeiro, mesmo sem dizer o tipo; as linhas comparadas vêm
    sempre antes (regra 5.7)."""
    from app.dominio.descoberta_web import do_site_da_marca
    pedido = "fonte de alimentação Siemens 24 V DC 5 A gama SITOP PSU100S"
    assert do_site_da_marca(pedido, "Siemens") and not do_site_da_marca(pedido, "Festo")
    assert not do_site_da_marca(pedido, None) and not do_site_da_marca("fonte 24V 5A", "Siemens")
    falta = ("corrente", "5 A", "", POR_CONFIRMAR)
    linhas = [
        _l("6EP3333-8SB00-0AY0", FALTA_CONFIRMAR, [("gama", "PSU100S", "PSU8200", MUDA)], opcao=True),
        _l("CS5.241-S1", FALTA_CONFIRMAR, [], opcao=True),
        _l("6EP1333-2BA20", FALTA_CONFIRMAR, [falta, falta], opcao=True, sem_tipo=True, site_da_marca=True),
        _l("COMPARADA", FALTA_CONFIRMAR, [falta, falta, falta]),
    ]
    assert [r["referencia"] for r in ordenar(linhas)] == ["COMPARADA", "6EP1333-2BA20", "CS5.241-S1",
                                                          "6EP3333-8SB00-0AY0"]


@pytest.mark.parametrize("pedido, tipo", [
    ("tubo pneumático 12mm", "tubo pneumático"), ("Tubagem pneumática", "tubo pneumático"),
    ("tubo PU 8 mm", "tubo pneumático"), ("mangueira de ar comprimido 8mm", "tubo pneumático"),
    ("tubo isolante 20mm", None), ("tubo LED T8", None)])
def test_tipos__tubo_pneumatico_escrito_por_extenso(pedido, tipo):
    """O que aconteceu (registo das pesquisas): "tubo pneumático 12mm" não era um tubo pneumático, porque a tabela só
    aceitava a palavra "pneumatic" inteira; só "PU" ou "ar comprimido" o faziam. Tubo isolante e tubo LED continuam a
    não ser (regra 3.18)."""
    t = tipo_do_pedido(pedido)
    assert (t.nome if t else None) == tipo


def test_exa__tipo_por_confirmar_nao_poupa_a_fase_seguinte():
    """Uma linha com o tipo de material por confirmar ("O que é: casquilho") não pára a pesquisa como um Igual nem poupa
    a pesquisa seguinte (regras 6.1, 7.10)."""
    from app.dominio.descoberta_web import falta_o_que_nao_conhece
    r = {**linha(CASQUILHO, FALTA_CONFIRMAR, "VD-3/4"), "medidas": [["o que é", "casquilho", "", POR_CONFIRMAR]]}
    assert falta_o_que_nao_conhece(r) and quando_chamar([r]) == CHAMAR and not linha_comparada(r)
    r["medidas"] = [["polegadas", '3/4"', '3/4"', CONFERE]]
    assert not falta_o_que_nao_conhece(r) and linha_comparada(r)


# ---------------------------------------------------------------- histórico por dias
def _msgs_de_tres_dias():
    import datetime as dt
    hoje = dt.date(2026, 12, 18)
    ts = lambda d, h: dt.datetime(2026, 12, d, h, 5).timestamp()  # noqa: E731
    msgs = [{"papel": "user", "texto": "bateria chumbo 12V", "ts": ts(15, 9)},
            {"papel": "aviso", "texto": "Exa: 7 página(s) não se leram.", "ts": ts(15, 9)},
            {"papel": "user", "texto": "braçadeira inox 55mm", "ts": ts(17, 10)},
            {"papel": "agente", "texto": "15 opções nos sites.", "ts": ts(17, 10)},
            {"papel": "user", "texto": "projetor LED 30W", "ts": ts(18, 14)}]
    return hoje, msgs


def test_historico__agrupa_por_dia_do_mais_recente():
    from app.ui.historico import nome_do_dia, por_dias
    hoje, msgs = _msgs_de_tres_dias()
    dias = por_dias(msgs + [{"papel": "user", "texto": "sem hora", "ts": None}], hoje)
    assert [d.day for d, _ in dias] == [18, 17, 15]
    assert [m["texto"] for m in dias[0][1]] == ["projetor LED 30W", "sem hora"]  # sem hora conta como hoje
    assert [nome_do_dia(d, hoje) for d, _ in dias] == ["Hoje", "Ontem", "15/12/2026"]


def test_historico__so_os_dias_abertos_mostram_as_mensagens():
    from app.ui.historico import html_do_historico
    hoje, msgs = _msgs_de_tres_dias()
    h = html_do_historico(msgs, hoje, {hoje})
    assert "projetor LED 30W" in h and "14:05" in h  # hoje aberto, com a hora de cada pesquisa
    assert "braçadeira" not in h and "bateria" not in h  # os outros dias fechados
    assert "Ontem" in h and "15/12/2026" in h and "1 pesquisa, 1 aviso" in h  # cabeçalhos clicáveis com o resumo
    assert 'href="dia:2026-12-15"' in h and "Abrir todos" in h
    assert "Ainda não há pesquisas" in html_do_historico([], hoje, {hoje})


def test_historico__clicar_no_dia_abre_e_fecha(janela_niveis):
    import datetime as dt
    from PySide6.QtCore import QUrl
    v = janela_niveis.vista()
    antigo = dt.datetime(2026, 1, 5, 9, 30).timestamp()
    v._hist = [{"papel": "user", "texto": "contactor 3P 25A", "ts": antigo}]
    v._dias_abertos = {dt.date.today()}
    v._render_historico()
    assert "05/01/2026" in v.chat.toPlainText() and "contactor" not in v.chat.toPlainText()
    v._ligacao_historico(QUrl("dia:2026-01-05"))
    assert "contactor 3P 25A" in v.chat.toPlainText()
    v._ligacao_historico(QUrl("dia:2026-01-05"))
    assert "contactor" not in v.chat.toPlainText()
    v._ligacao_historico(QUrl("dias:abrir"))
    assert "contactor 3P 25A" in v.chat.toPlainText()
    v._ligacao_historico(QUrl("dias:fechar"))
    v.say("disjuntor 16A", "user")  # o que se diz agora vê-se sempre: o dia de hoje volta a abrir
    assert "disjuntor 16A" in v.chat.toPlainText() and "contactor" not in v.chat.toPlainText()
    assert v.db.chat_history()[-1]["texto"] == "disjuntor 16A"


def test_historico__conta_pesquisas_e_encolhe_avisos_compridos():
    from app.ui.historico import html_do_historico, n_pesquisas, primeira_frase
    hoje, _ = _msgs_de_tres_dias()
    ts = __import__("datetime").datetime(2026, 12, 18, 9, 0).timestamp()
    longo = ("Exa: 7 página(s) não se leram (siemens.com (2 páginas): o site só mostra o conteúdo com JavaScript; "
             "festo.com: o site recusou o acesso (HTTP 403)). Ficam na tabela só com o link.")
    msgs = [{"papel": "user", "texto": "caixa raspberry pi 5", "ts": ts},  # o que se escreveu
            {"papel": "user", "texto": "caixa para Raspberry Pi 5 · Plástico Preto", "ts": ts},  # o pedido completo
            {"papel": "aviso", "texto": longo, "ts": ts},
            {"papel": "user", "texto": "bateria 12V", "ts": ts}]
    assert n_pesquisas(msgs) == 2  # o texto escrito antes das perguntas não conta à parte
    h = html_do_historico(msgs, hoje, {hoje})
    assert "2 pesquisas, 1 aviso" in h and "Escreveu: caixa raspberry pi 5" in h
    assert "Exa: 7 página(s) não se leram" in h and "Ficam na tabela" not in h and 'href="msg:2"' in h and "ver mais" in h
    h = html_do_historico(msgs, hoje, {hoje}, {2})
    assert "Ficam na tabela" in h and "ver menos" in h
    assert primeira_frase("Exa: passaram 20 s. As outras ficaram.") == "Exa: passaram 20 s."
    sem_motor = "Nenhum motor pronto (Claude: falta a chave da API). Os resultados vêm dos sites: confirme-os. " * 2
    h = html_do_historico([{"papel": "aviso", "texto": sem_motor, "ts": ts, "_i": 0}], hoje, {hoje})
    assert "confirme-os" in h and "ver mais" not in h  # só os avisos da Exa encolhem: este diz o que fazer
    # os parênteses dizem o motivo: ficam (caso real: o aviso sem motor perdia "falta a chave da API")
    assert primeira_frase("Nenhum motor pronto (Claude: falta a chave da API). " + "x " * 80) == \
        "Nenhum motor pronto (Claude: falta a chave da API)."


def test_ui__numeros_datas_e_frases_em_portugues():
    """Vírgula decimal, datas dd/mm/aaaa em todos os separadores e frases juntas sem pontos a dobrar."""
    from app.ui.project_view import _data, _frase, _fmt_cost, _num
    assert _num(0.12345, 4) == "0,1235" and _fmt_cost(None) == "-" and _fmt_cost(0.5) == "0,5000 USD"
    assert _data("2026-12-18") == "18/12/2026" and _data("2026-12-18 09:30") == "18/12/2026 09:30" and _data(None) == ""
    assert _frase("Confirme no link se é o material pedido.", "Mais 7 opções") == \
        "Confirme no link se é o material pedido. Mais 7 opções"
    r = ItemResult(pedido="caixa", quantidade=None, n_opcoes=7, resultados=[
        {"referencia": "WXA686N", "marca": "Hager", "confianca": FALTA_CONFIRMAR, "duvida": "Confirme no link."},
        {"referencia": "R2", "marca": None, "confianca": FALTA_CONFIRMAR, "opcao": True, "duvida": None}])
    texto = ProjectView._summary(None, r)
    assert ".." not in texto and "Confirme no link. Mais 7 opções" in texto


def test_ui__comparacoes_so_aparecem_com_comparacoes(janela_niveis):
    v = janela_niveis.vista()
    i = ABAS.index("Comparações")
    assert not v.tabs.isTabVisible(i)  # projeto sem comparações: menos um separador
    v.chk_compare.setChecked(True)
    assert v.tabs.isTabVisible(i)
    v.chk_compare.setChecked(False)
    assert not v.tabs.isTabVisible(i)
    assert v.req_text.placeholderText().startswith("Os rascunhos aparecem aqui")


def test_exa__aviso_das_paginas_nao_lidas_junta_o_mesmo_site():
    from app.servicos.pesquisa_web import aviso_nao_lidas
    js, proibido = "o site só mostra o conteúdo com JavaScript", "o site recusou o acesso (HTTP 403)"
    a = aviso_nao_lidas([("Siemens.com", js), ("siemens.com", js), ("siemens.com", proibido), ("smc.eu", js),
                         ("festo.com", js)])
    assert a == ("Exa: 5 página(s) não se leram (siemens.com (2 páginas): " + js + "; siemens.com: " + proibido +
                 "; smc.eu: " + js + "; e mais 1 site(s)). Ficam na tabela só com o link.")
    assert "...." not in a and ".." not in a.replace("(s)", "")


if __name__ == "__main__":
    sys.exit(pytest.main(["-q", __file__, *sys.argv[1:]]))
