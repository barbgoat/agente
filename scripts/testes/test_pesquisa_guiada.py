"""Pesquisa guiada: tipos, materiais, medidas/requisitos/marca em caixas de seleção."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.dominio.medidas import pontuar, simplify_query, tokens  # noqa: E402
from app.ui.familias import (AUTOMACAO, compor, compor_livre, ELETRICO, familia, FAMILIAS, familias_dos_tipos, MARCA,  # noqa: E402
                             MAX_PESQUISAS, MEDIDAS, PNEUMATICO, REQUISITOS, total)
from app.ui.pesquisa_guiada import TODOS, PainelGuiado  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- dados
def test_every_material_has_type_sections_and_unique_options():
    assert {f.tipo for f in FAMILIAS} == {ELETRICO, AUTOMACAO, PNEUMATICO}
    for f in FAMILIAS:
        assert f.grupos and all(g.secao in (MEDIDAS, REQUISITOS, MARCA) and g.opcoes for g in f.grupos)
        assert len({g.nome for g in f.grupos}) == len(f.grupos)
        for g in f.grupos:
            assert len(set(g.opcoes)) == len(g.opcoes)
            assert not any("—" in o for o in g.opcoes)  # estilo dos textos


def test_compose_one_search_per_combination_in_shop_order():
    d = familia("Disjuntor")
    esc = {"Polos": ["1P"], "Corrente": ["16A", "20A"], "Curva": ["curva C"], "Marca": ["ABB"]}
    assert compor(d, esc) == ["disjuntor 1P 16A curva C ABB", "disjuntor 1P 20A curva C ABB"]
    assert compor(d, {}, "Hager") == ["disjuntor Hager"]
    assert total(d, esc) == 2
    assert compor_livre("tomada schuko", ["Efapel", "Legrand"]) == ["tomada schuko Efapel", "tomada schuko Legrand"]
    assert compor_livre("", ["Efapel"]) == []
    assert [f.nome for f in familias_dos_tipos([PNEUMATICO])][:2] == ["Tubo pneumático", "Racor pneumático"]


def test_composed_text_is_understood_by_the_index():
    q = compor(familia("Diferencial"), {"Polos": ["2P"], "Corrente": ["40A"], "Sensibilidade": ["30mA"],
                                        "Tipo": ["tipo A"]})[0]
    assert simplify_query(q) == q  # nada se perde na simplificação ("tipo A" incluído)
    certo = set(tokens("Interruptor diferencial 2p, tipo A, 40 A 30 mA"))
    errado = set(tokens("Interruptor diferencial 2p, tipo AC, 40 A 30 mA"))
    assert pontuar(tokens(q), certo, False) == 1.0 > pontuar(tokens(q), errado, False)


# ---------------------------------------------------------------- painel
def test_panel_types_filter_materials_and_sections(qapp):
    p = PainelGuiado()
    assert all(c.isChecked() for c in p.caixas_tipo.values())
    p.caixas_tipo[ELETRICO].setChecked(False)
    assert not p.caixas_tipo[TODOS].isChecked() and not p.botoes["Disjuntor"].isVisibleTo(p)
    assert p.botoes["Cilindro pneumático"].isVisibleTo(p)
    p.caixas_tipo[TODOS].setChecked(True)
    assert all(c.isChecked() for c in p.caixas_tipo.values()) and p.botoes["Disjuntor"].isVisibleTo(p)

    p.escolher_familia("Disjuntor")
    p.caixa("Polos", "1P").setChecked(True)
    p.caixa("Corrente", "16A").setChecked(True)
    p.caixa("Corrente", "20A").setChecked(True)
    p.caixa("Curva", "curva C").setChecked(True)
    assert p.pesquisas() == ["disjuntor 1P 16A curva C", "disjuntor 1P 20A curva C"]
    p.atualizar_resumo("")
    assert p.resumo.text().startswith("Vai pesquisar 2 materiais")
    p.caixas_tipo[ELETRICO].setChecked(False)  # o material escolhido sai dos tipos marcados
    assert p.familia_atual() is None
    p.limpar()
    assert all(c.isChecked() for c in p.caixas_tipo.values()) and p.familia_atual() is None
    p.deleteLater()


def test_panel_brands_join_free_text_and_limit(qapp):
    p = PainelGuiado()
    assert p.caixa_marca_livre("Festo") is not None  # sem material: marcas de todos os tipos marcados
    p.caixa_marca_livre("Festo").setChecked(True)
    assert not p.tem_escolhas("") and p.tem_escolhas("cilindro 32mm")
    assert p.pesquisas("cilindro 32mm") == ["cilindro 32mm Festo"]
    p.escolher_familia("Disjuntor")
    for c in ("6A", "10A", "16A", "20A", "25A", "32A", "40A"):
        p.caixa("Corrente", c).setChecked(True)
    p.caixa("Polos", "1P").setChecked(True)
    p.caixa("Polos", "2P").setChecked(True)
    assert p.n_pesquisas() == 14 > MAX_PESQUISAS
    p.atualizar_resumo("")
    assert "máximo" in p.resumo.text()
    p.deleteLater()


def test_every_brand_in_the_panel_is_recognized_by_the_index():
    from app.dominio.medidas import chave_marca, MARCAS_COMUNS
    from app.ui.familias import MARCAS_POR_TIPO
    marcas = {m for f in FAMILIAS for g in f.grupos if g.secao == MARCA for m in g.opcoes}
    marcas |= {m for v in MARCAS_POR_TIPO.values() for m in v}
    assert {m for m in marcas if chave_marca(m) not in MARCAS_COMUNS} == set()


def test_named_brand_pushes_other_brands_down(tmp_path):
    from app.dados.catalogo_db import Catalogo
    from app.dominio.modelos import EntradaCatalogo
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "contactor 3P 9A 24VDC", "1", marca="Hager"),
                    EntradaCatalogo("https://x/b_2", "contactor TeSys D 3P 9A 24VDC", "2", marca="Schneider Electric")])
    top = cat.pesquisar("contactor 9A 24V DC Schneider")
    assert top[0]["codigo_loja"] == "2" and top[1]["score"] < top[0]["score"] / 2
    assert cat.pesquisar("contactor 9A 24V DC")[0]["score"] == 1.0  # sem marca pedida, nada muda
    cat.close()


def test_unknown_brand_is_neutral_not_punished(tmp_path):
    from app.dados.catalogo_db import Catalogo
    from app.dominio.modelos import EntradaCatalogo
    cat = Catalogo("loja.teste", tmp_path)
    cat.substituir([EntradaCatalogo("https://x/a_1", "mcn116 disj 6ka 1p 16a curva c", "1"),     # marca por saber
                    EntradaCatalogo("https://x/b_2", "Disjuntor 16 A, curva C, 1p", "2", marca="ABB")])
    top = cat.pesquisar("disjuntor 1P 16A curva C Hager")
    assert top[0]["codigo_loja"] == "1" and 0.8 < top[0]["score"] < 1.0  # pode ser Hager: fica à frente do ABB
    cat.close()


def test_portuguese_vcc_vca_are_dc_ac():
    assert pontuar(tokens("contactor 9A 24V DC"), set(tokens("contactor tesys 9a 24vcc"))) == 1.0
    assert pontuar(tokens("bobina 230V AC"), set(tokens("bobina 230Vca"))) == 1.0
