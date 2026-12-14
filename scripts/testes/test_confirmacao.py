"""Preço, marca e descrição do motor só ficam se a página os mostrar."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.dominio.confirmacao import confirmar_descricao, confirmar_marca, confirmar_preco  # noqa: E402
from app.dominio.modelos import today  # noqa: E402
from app.dominio.regras import postprocess  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402
from app.llm.motor import Engine  # noqa: E402
from app.servicos.pesquisa import Searcher  # noqa: E402
from main import ligacoes  # noqa: E402
from .fakes import FakeProvider, fake_site_transport, make_cfg  # noqa: E402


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
def test_preco_confirmado(preco, pagina):
    assert confirmar_preco(preco, pagina) == (preco, True)


@pytest.mark.parametrize("preco, pagina", [
    ("3,20 €", "Preço sob consulta"),
    ("3,20 €", "Preço 3,25 €"),
    ("16 €", "Disjuntor 16 A 4,10 €"),       # o número existe, mas não é um preço
    ("16 €", "Preço 4,10 € 16 A curva C"),
    ("32,00 €", "3,20 €"), ("1234,50 €", "234,50 €"),
    ("3,20 € (antes 5,00 €)", "3,20 €"),
])
def test_preco_que_a_pagina_nao_mostra(preco, pagina):
    assert confirmar_preco(preco, pagina) == (None, False)


@pytest.mark.parametrize("preco, pagina", [
    ("3,20 € c/IVA", "3,20 € s/IVA"), ("3,20 € s/IVA", "3,20 €"), ("3,20 €/m", "3,20 € cada rolo"),
    ("3,20 €/m", "3,20 € / 100 m")])
def test_unidade_ou_iva_errados_fica_so_o_valor(preco, pagina):
    assert confirmar_preco(preco, pagina) == ("3,20 €", False)


@pytest.mark.parametrize("preco", [None, "", "sob consulta", "n/d"])
def test_sem_preco_nao_e_um_erro(preco):
    assert confirmar_preco(preco, "3,20 €") == (None, True)


# ---------------------------------------------------------------------- marca e descrição
@pytest.mark.parametrize("marca, pagina, ok", [
    ("Festo", "Tubo FESTO PUN", True), ("Weidmüller", "weidmuller", True), ("Pepperl+Fuchs", "Pepperl + Fuchs", True),
    ("Schneider Electric", "Schneider Acti9", True), ("Efapel", "URL: https://www.efapel.pt/p/1", True),
    ("Siemens", "ABB - Disjuntor", False), ("ABB", "Cabbage", False), ("Top Cable", "top de vendas", False),
    ("", "ABB", False)])
def test_marca(marca, pagina, ok):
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
def test_descricao(descricao, pagina, ok):
    assert confirmar_descricao(descricao, pagina, "5SY4116-7") == ok


@pytest.mark.parametrize("nome, certa, errada", [
    ("TUBO VD 20 MM - PRETO", "Tubo VD 20mm preto", "Tubo VD 25mm"),
    ("Contactor 3P +1 NA 9A 24 VDC", "Contactor 9A 24Vdc 6kA", "Contactor 9A 230Vac"),
    ("Fio H07V-K FV 2,5 Azul", "Cabo H07V-K 2,5mm2", "Cabo H05V-K 2,5mm2"),
    ("Disjuntor 16 A, curva C, 1p", "Disjuntor 1P 16A curva C 6kA", "Disjuntor 1P 16A curva D")])
def test_o_nome_do_produto_vale_mais_do_que_a_ficha(nome, certa, errada):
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


def test_o_que_a_pagina_mostra_fica_igual():
    r = resultado([PAGINA], referencia="ABC-123", marca="ABB", descricao="Disjuntor 16A curva D", preco="4,10 €")
    assert (r["marca"], r["descricao"], r["preco"], r["data"], r["duvida"]) == (
        "ABB", "Disjuntor 16A curva D", "4,10 €", today(), None)


def test_o_que_nao_mostra_sai_e_avisa():
    r = resultado([PAGINA], referencia="ABC-123", marca="Siemens", descricao="Disjuntor 16A curva C", preco="5,00 €",
                  duvida="Ver calibre.")
    assert r["referencia"] == "ABC-123" and r["confianca"] == "exato"  # o código está lá: o resultado fica
    assert (r["marca"], r["preco"], r["data"]) == (None, None, None)
    assert r["descricao"] == "Disjuntor 16 A curva D"  # o nome que a loja lhe dá
    assert r["duvida"] == "Não confirmado na página, por isso retirado: marca, preço. Ver calibre."


def test_numa_lista_so_conta_a_linha_do_produto():
    r = resultado([LISTA], referencia="XYZ-1", marca="Siemens", descricao="Disjuntor 16A", preco="9,90 €")
    assert r["marca"] is None and r["preco"] is None
    assert r["descricao"] == "Hager Disjuntor 10 A XYZ-1"
    r = resultado([LISTA], referencia="QWE-77", marca="Siemens", descricao="Disjuntor 16A", preco="9,90 €")
    assert (r["marca"], r["preco"], r["duvida"]) == ("Siemens", "9,90 €", None)


def test_a_marca_pode_estar_so_na_lista():
    pagina = dict(PAGINA, url="https://a.pt/p/2", texto="DISJ 16A QWE-77")
    assert resultado([pagina, LISTA], referencia="QWE-77", marca="Siemens")["marca"] == "Siemens"
    outra_loja = dict(LISTA, fornecedor="b.pt")
    assert resultado([pagina, outra_loja], referencia="QWE-77", marca="Siemens", preco="9,90 €")["preco"] is None


def test_da_base_local_vale_o_que_esta_guardado():
    """O preço guardado aparece com a data em que se guardou, mesmo que o motor o repita."""
    ref = {"referencia": "ABC-123", "marca": "ABB", "descricao": "Disjuntor", "preco": "4,10 €", "data": "2025-01-02"}
    local = {"tipo": "local", "url": None, "fornecedor": "a.pt", "texto": "ABC-123 ABB Disjuntor 4,10 €", "pdfs": [], "ref": ref}
    r = resultado([local], referencia="ABC-123", marca="Siemens", preco="4,10 €")
    assert (r["marca"], r["preco"], r["data"]) == ("ABB", "4,10 €", "2025-01-02")
    local["ref"] = dict(ref, preco=None)
    assert resultado([local], referencia="ABC-123", preco="4,10 €")["preco"] is None


def test_numa_pesquisa_completa(store, project):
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
