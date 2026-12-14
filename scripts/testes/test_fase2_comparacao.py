"""Fase 2: modo comparação."""
from app.llm.motor import Engine
from app.servicos.pesquisa import Searcher
from app.servicos.validacao import reject, validate
from app.fontes.leitor import WebSearcher

from .fakes import FakeProvider, fake_site_transport, make_cfg
from main import ligacoes


def test_compare_both_engines_side_by_side(store, project):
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


def test_validations_measure_accuracy(store, project):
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


def test_compare_records_engine_error(store, project):
    cfg = make_cfg()
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))
    ok, bad = FakeProvider("claude", "Claude"), FakeProvider("openai", "OpenRouter", fail=True)
    ra, rb = s.compare_item([Engine(ok), Engine(bad)], "tubo 12 mm")
    assert ra.encontrado and not rb.encontrado and rb.erro
    stats = {x["motor"]: x for x in store.db(project.id).engine_stats()}
    assert stats["openai"]["erros"] == 1
