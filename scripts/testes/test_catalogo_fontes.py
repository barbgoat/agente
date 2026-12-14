"""Módulos de fontes (um por site) e índice local do catálogo, com uma Sonepar simulada (sem internet)."""
import json
import sqlite3
import threading
import zlib

import httpx
import pytest

import app.dados.catalogo_db as catalogo_mod
import app.sync.catalogo as atualizacao_mod
from app.dados.catalogo_db import Catalogo, EXISTE, INEXISTENTE
from app.dominio.medidas import pontuar, tokens
from app.extracao.referencias import ref_from_datasheet
from app.extracao.pdf import texto_pdf
from app.infra.config import Config, Site
from app.fontes.base import Fonte
from app.fontes.registo import fonte_para, MODULOS
from app.dominio.modelos import EntradaCatalogo
from app.fontes.sonepar import Sonepar
from app.servicos.pesquisa import Searcher
from app.fontes.leitor import WebSearcher
from main import ligacoes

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
def test_registry_picks_site_module_or_generic():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    assert isinstance(fonte_para(Site("loja.sonepar.pt"), web), Sonepar) and "loja.sonepar.pt" in MODULOS
    outro = fonte_para(Site("outra-loja.pt"), web)
    assert type(outro) is Fonte and not outro.tem_catalogo


def test_sonepar_catalog_from_sitemap_with_category_names():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    entradas = list(Sonepar(sonepar_cfg().sites[0], web).catalogo())
    assert len(entradas) == 4  # a página inicial do mapa não é produto
    e = next(x for x in entradas if x.codigo_loja == "103522")
    assert e.nome == "disjuntor 16 a curva c 6 ka 1p" and e.categoria == "Disjuntores Modulares"


def test_sonepar_product_reads_manufacturer_ref_brand_and_shop_code():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    p = Sonepar(sonepar_cfg().sites[0], web).ler_produto(S + "/produtos/w03/02/01/tomada-schuko-branca_804280")
    assert p.referencia == "37131CBR" and p.marca == "Efapel" and p.codigo_loja == "804280"
    assert p.datasheet.endswith("MD22_804280.pdf")


# ---------------------------------------------------------------- índice local
def test_tokens_keep_measures_curves_and_codes():
    assert tokens("Disjuntor 1P 16 A curva C") == ["disjuntor", "1p", "16a", "curvac"]
    assert tokens("contactor 9A 24 VDC") == ["contactor", "9a", "24v", "dc"]
    assert "h07vk" in tokens("cabo H07V-K") and "h07vk" in tokens("cabo h07v k fv 25")  # K (flexível) conta
    assert tokens("cabo XV 3G2,5 0,6/1kV") == ["cabo", "xv", "3g25", "061kv"]
    assert "3g25" in tokens("cabo-xv-3g25-cr-061kv-bobina-cpr")  # endereço da loja: sem vírgula


def test_decimal_measures_match_addresses_without_comma():
    pedido = tokens("fio H07V-K 2,5mm2 azul")
    endereco = pontuar(pedido, set(tokens("cabo h07v k fv 25 azul bobina cpr")))  # sem vírgula: 2,5 ou 25?
    assert 0.75 <= endereco < 1.0
    assert pontuar(pedido, set(tokens("Fio H07V-K FV 2,5 Azul CPR")), so_endereco=False) == 1.0
    assert pontuar(pedido, set(tokens("Fio H07V-U V 2,5 Azul")), so_endereco=False) < 1.0  # rígido não é flexível


def test_full_names_tell_2_5_from_25():
    p25, p2 = tokens("cabo H07V-K 25mm2"), tokens("cabo H07V-K 2,5mm2")
    n25, n2 = set(tokens("Cabo H07V-K FV 25 Azul")), set(tokens("Fio H07V-K FV 2,5 Azul"))
    assert pontuar(p25, n25, so_endereco=False) == 1.0 and pontuar(p25, n2, so_endereco=False) < 0.75
    assert pontuar(p2, n2, so_endereco=False) == 1.0 and pontuar(p2, n25, so_endereco=False) < 0.75


def test_scoring_penalizes_different_measure_and_curve():
    pedido = tokens("disjuntor 1P 16A curva C")
    certo = pontuar(pedido, set(tokens("disjuntor 16 a curva c 6 ka 1p")))
    outra_corrente = pontuar(pedido, set(tokens("disjuntor 25 a curva c 6 ka 1p")))
    outra_curva = pontuar(pedido, set(tokens("disjuntor 16 a curva d 6 ka 1p")))
    assert certo == 1.0 and outra_corrente < certo and outra_curva < certo
    assert pontuar(tokens("disjuntor"), set(tokens("disj 10ka 1p 16a"))) == 1.0  # abreviatura da loja


def test_catalog_build_search_and_keeps_old_index_if_new_is_empty(tmp_path):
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


def test_sonepar_reads_category_listing_with_manufacturer_ref():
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


def test_listing_completes_index_and_marks_missing_products(tmp_path):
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


def test_empty_listing_never_marks_whole_category_missing(tmp_path):
    cat = _indice_do_mapa(tmp_path)
    cat.guardar_listagem("w02/01/01", 1, [], tem_mais=False)
    assert not cat.conn.execute("SELECT COUNT(*) FROM produtos WHERE estado=?", (INEXISTENTE,)).fetchone()[0]
    cat.close()


def test_old_index_is_migrated_and_rebuilt(tmp_path):
    con = sqlite3.connect(tmp_path / "loja.teste.db")
    con.executescript("CREATE TABLE produtos(url TEXT PRIMARY KEY, nome TEXT, codigo_loja TEXT, categoria TEXT, "
                      "marca TEXT, termos TEXT); CREATE TABLE meta(chave TEXT PRIMARY KEY, valor TEXT);"
                      "INSERT INTO produtos VALUES('u','n','1','','','n'); INSERT INTO meta VALUES('atualizado','9e99');")
    con.close()
    cat = Catalogo("loja.teste", tmp_path)
    assert cat.precisa_atualizar()  # colunas novas: o índice é refeito na próxima pesquisa
    cat.close()


# ---------------------------------------------------------------- ficha técnica (PDF)
def test_pdf_text_and_ref_only_when_unambiguous():
    texto = texto_pdf(pdf_com(b"BT (Part number: 5SY4116-7) Tj (Lote 20240117) Tj ET"))
    assert "5SY4116-7" in texto
    assert ref_from_datasheet(texto, "Disjuntor", "https://x/p_1") == "5SY4116-7"  # com rótulo
    cab = texto_pdf(pdf_com(b"BT (3RT29364EA2) Tj (P\\341gina 1/2) Tj (ABC12345X) Tj ET"))
    url = S + SEM_REF
    assert ref_from_datasheet(cab, "3RT2936-4EA2 CONTACTOR", url) == "3RT29364EA2"  # igual ao nome/endereço
    assert ref_from_datasheet(cab, "Contactor", "https://x/contactor_1") is None  # nada confirma: não inventa
    assert texto_pdf(b"isto nao e um pdf") == ""


def test_product_without_ref_on_page_uses_datasheet():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    p = Sonepar(sonepar_cfg().sites[0], web).ler_produto(S + SEM_REF)
    assert p.referencia == "3RT29364EA2" and p.ref_da_ficha


def test_missing_product_page_is_flagged():
    web = WebSearcher(sonepar_cfg(), transport=sonepar_transport())
    p = Sonepar(sonepar_cfg().sites[0], web).ler_produto(S + "/produtos/w02/01/01/ja-nao-existe_1")
    assert p is not None and p.inexistente and not p.referencia


# ---------------------------------------------------------------- pesquisa sem chave com catálogo
def test_search_without_engine_uses_site_catalog(store, project, tmp_path, monkeypatch):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    log = []
    cfg = sonepar_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=sonepar_transport(log)))
    r = s.search_without_engine("disjuntor de um polo de 16 amperes curva C", 4)
    top = r.resultados[0]
    assert top["referencia"] == "2CDS211001R0164" and top["marca"] == "ABB" and top["confianca"] == "provável"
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
    assert r.resultados[0]["referencia"] == "2CDS211001R0164" and r.resultados[0]["confianca"] == "exato"
    s.web.close()


def test_full_listing_name_replaces_ambiguous_address_name(tmp_path):
    cat = Catalogo("loja.teste", tmp_path)
    url = S + "/produtos/w02/01/01/smissline-disjuntor-16-a-curva-c_9"  # o endereço perdeu a vírgula de "1,6 A"
    cat.substituir([EntradaCatalogo(url, "smissline disjuntor 16 a curva c", "9", cat="w02/01/01")])
    assert cat.pesquisar("disjuntor 16A curva C")[0]["score"] == 1.0
    cat.guardar_listagem("w02/01/01", 1, [EntradaCatalogo(url, "SmissLine - Disjuntor, 1,6 A, curva C", "9",
                                                          referencia="2CCS571001R0974")], tem_mais=False)
    assert not any(h["score"] == 1.0 for h in cat.pesquisar("disjuntor 16A curva C"))
    cat.close()
