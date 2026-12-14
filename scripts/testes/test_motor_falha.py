"""O motor falha a meio da pesquisa: os resultados leem-se das páginas, sem ele."""
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.dados.catalogo_db as catalogo_mod  # noqa: E402
import app.sync.catalogo as atualizacao_mod  # noqa: E402
from app.dominio.modelos import NAO_ENCONTRADO  # noqa: E402
from app.dominio.portas import LLMError  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402
from app.llm.motor import Engine  # noqa: E402
from app.servicos.pesquisa import Searcher  # noqa: E402
from app.ui.project_view import ProjectView  # noqa: E402
from main import ligacoes  # noqa: E402
from .fakes import FakeProvider, fake_site_transport, make_cfg  # noqa: E402
from .test_catalogo_fontes import sonepar_cfg, sonepar_transport  # noqa: E402


class FalhaAAnalisar(FakeProvider):
    """Propõe os termos, mas falha na análise (ex: acabou a quota entre os dois pedidos)."""

    def complete_json(self, system, user, schema, *a, **k):
        if "resultados" in schema["properties"]:
            raise LLMError("Falso: limite de pedidos atingido.")
        return super().complete_json(system, user, schema, *a, **k)


def pesquisador(store, project, nivel="medium", log=None):
    cfg = replace(make_cfg(), nivel=nivel)
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport(log)))


@pytest.mark.parametrize("nivel", ["low", "medium", "high"])
@pytest.mark.parametrize("motor", [FakeProvider(fail=True), FalhaAAnalisar()])
def test_da_o_que_as_paginas_mostram(store, project, nivel, motor):
    log = []
    r = pesquisador(store, project, nivel, log).search_item(Engine(motor), "tubo pneumático 12 mm", 3)
    top = r.resultados[0]
    assert (top["referencia"], top["marca"], top["quantidade"]) == ("PUN-12X2-BL", "Festo", 3)
    assert top["pedido"] == "tubo pneumático 12 mm" and top["link"] and top["confianca"] != "exato"
    assert top["motor"] is None and r.motor is None and r.erro is None
    assert [a for a in r.avisos if a.startswith("O motor falhou: Falso:") and "sem motor" in a and ".." not in a]
    assert len(log) == len(set(log))  # nenhuma página pedida duas vezes
    assert "PUN-12X2-BL" in ProjectView._summary(None, r)


def test_igual_ao_modo_sem_motor(store, project):
    a = pesquisador(store, project).search_item(Engine(FakeProvider(fail=True)), "tubo pneumático 12 mm")
    b = pesquisador(store, project).search_without_engine("tubo pneumático 12 mm")
    assert a.resultados == b.resultados


def test_o_custo_do_que_o_motor_chegou_a_fazer_conta(store, project):
    assert pesquisador(store, project).search_item(Engine(FalhaAAnalisar(cost=0.02)), "tubo 12 mm").custo_usd == 0.02


def test_se_nada_se_encontra_mostra_o_erro_do_motor(store, project):
    s = pesquisador(store, project)
    for x in s.search_without_engine("tubo 12 mm").resultados:  # há páginas, mas nenhuma referência que sirva
        store.db(project.id).reject(x)
    r = s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm")
    assert r.resultados[0]["referencia"] == NAO_ENCONTRADO and "Erro do motor" in r.resultados[0]["duvida"]
    assert r.erro and not [a for a in r.avisos if a.startswith("O motor falhou")]


def test_se_a_leitura_tambem_rebentar_mostra_o_erro_do_motor(store, project, monkeypatch):
    s = pesquisador(store, project)
    monkeypatch.setattr(s, "_sem_motor", lambda *a, **k: 1 / 0)
    r = s.search_item(Engine(FakeProvider(fail=True)), "tubo 12 mm")
    assert "falha simulada" in r.erro and not r.encontrado


def test_rejeitadas_nao_voltam(store, project):
    store.db(project.id).reject({"referencia": "PUN-12X2-BL"})
    r = pesquisador(store, project).search_item(Engine(FakeProvider(fail=True)), "tubo pneumático 12 mm")
    assert "PUN-12X2-BL" not in [x["referencia"] for x in r.resultados]


def test_sem_os_termos_do_motor_usa_as_palavras_das_lojas(store, project):
    r = pesquisador(store, project).search_item(Engine(FakeProvider(fail=True)), "tubo de 12 milímetros")
    assert r.consultas == ["tubo de 12 milímetros", "tubo 12mm"]


def test_na_comparacao_a_falha_conta_como_erro(store, project):
    a, b = pesquisador(store, project).compare_item(
        [Engine(FakeProvider("claude")), Engine(FakeProvider("openai", fail=True))], "tubo pneumático 12 mm")
    assert a.encontrado and b.erro and not b.encontrado and b.motor == "openai"


@pytest.mark.parametrize("nivel, agora, depois", [("high", 1, 0), ("medium", 0, 1)])
def test_o_catalogo_so_se_completa_uma_vez(store, project, tmp_path, monkeypatch, nivel, agora, depois):
    monkeypatch.setattr(catalogo_mod, "CATALOGOS_DIR", tmp_path / "catalogos")
    monkeypatch.setattr(atualizacao_mod, "_CATALOGOS", {})
    cfg = replace(sonepar_cfg(), nivel=nivel)
    s = Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=sonepar_transport()))
    vezes, original = [], s.lig.catalogos.completar_agora
    monkeypatch.setattr(s.lig.catalogos, "completar_agora", lambda *a: (vezes.append(1), original(*a))[1])
    r = s.search_item(Engine(FakeProvider(fail=True)), "disjuntor 16A curva C")
    assert r.encontrado and r.motor is None
    assert (len(vezes), len(s._por_completar)) == (agora, depois)
