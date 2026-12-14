"""Fase 3: validação + base de dados + exportação."""
import csv

import pytest
from openpyxl import load_workbook

from app.dominio.modelos import NAO_ENCONTRADO
from app.servicos.exportacao import export
from app.llm.motor import Engine
from app.servicos.pesquisa import Searcher
from app.servicos.validacao import reject, validate
from app.fontes.leitor import WebSearcher

from .fakes import FakeProvider, fake_site_transport, make_cfg
from main import ligacoes

REF = {"pedido": "tubo pneumático 12 mm", "quantidade": 10, "referencia": "PUN-12X2-BL", "marca": "Festo",
       "fornecedor": "fornecedor1.pt", "descricao": "Tubo PU 12x8 azul", "preco": None, "data": None,
       "datasheet": None, "link": "https://www.fornecedor1.pt/p/1", "confianca": "exato", "motor": "claude"}


def test_only_marked_saved_and_tables_exist(store, project):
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


def test_rejected_not_suggested_again(store, project):
    cfg = make_cfg()
    db = store.db(project.id)
    reject(db, REF)
    assert "PUN12X2BL" in db.rejected_set()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    res = s.search_item(Engine(FakeProvider()), "tubo 12 mm")
    assert all(r["referencia"] != "PUN-12X2-BL" for r in res.resultados)
    validate(db, REF)  # validar depois anula a rejeição
    assert "PUN12X2BL" not in db.rejected_set()


def test_local_db_first_without_ai(store, project):
    cfg = make_cfg()
    db = store.db(project.id)
    validate(db, dict(REF, link="https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul"))
    prov = FakeProvider()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    res = s.search_item(Engine(prov), "tubo pneumatico PU 12mm Festo")
    assert prov.calls == []  # resolvido com a base local, sem IA; a página só se lê para confirmar
    assert res.resultados[0]["origem"] == "local" and res.resultados[0]["referencia"] == "PUN-12X2-BL"


def test_local_search_fts_and_similarity(store, project):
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


def test_delete_and_edit_reference(store, project):
    db = store.db(project.id)
    rid = validate(db, REF)
    db.update_reference(rid, quantidade=25, descricao="Tubo azul")
    assert db.references()[0]["quantidade"] == 25
    db.delete_reference(rid)
    assert db.references() == [] and db.search_local("tubo azul") == []


@pytest.mark.parametrize("ext", [".csv", ".xlsx", ".pdf"])
def test_export(tmp_path, ext):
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
