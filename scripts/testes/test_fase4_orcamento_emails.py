"""Fase 4: orçamento.txt + rascunhos de email."""
from app.servicos.pedidos import build_drafts, items_without_price
from app.llm.motor import Engine
from app.servicos.orcamento import parse_line, parse_text, read_file
from app.servicos.pesquisa import Searcher
from app.servicos.validacao import validate
from app.fontes.leitor import WebSearcher

from .fakes import FakeProvider, fake_site_transport, make_cfg
from main import ligacoes


def test_parse_lines():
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


def test_read_file_encodings(tmp_path):
    p = tmp_path / "orçamento.txt"
    p.write_bytes("tubo pneumático 12 mm ; 10\n\n# nota\ndisjuntor 16A\n".encode("cp1252"))
    assert read_file(p) == [{"descricao": "tubo pneumático 12 mm", "quantidade": 10},
                            {"descricao": "disjuntor 16A", "quantidade": None}]


def test_whole_list_processed(store, project):
    cfg = make_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    itens = parse_text("10 x tubo pneumático 12 mm\n4 x tubo 8mm\nabraçadeira 20mm")
    seen = []
    res = s.search_items(Engine(FakeProvider()), itens, on_item=seen.append)
    assert len(res) == 3 and len(seen) == 3
    assert res[0].resultados[0]["quantidade"] == 10 and res[1].pedido == "tubo 8mm"


def test_email_drafts_only_validated_without_price(store, project):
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
