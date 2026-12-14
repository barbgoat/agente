"""Fase 5: fotos (último recurso)."""
import pytest

from app.dominio.portas import Image, LLMError
from app.llm.motor import Engine
from app.servicos.pesquisa import Searcher
from app.fontes.leitor import WebSearcher

from .fakes import FakeProvider, fake_site_transport, make_cfg
from main import ligacoes


def _s(store, project):
    cfg = make_cfg()
    return Searcher(cfg, store, project.id, ligacoes(), web=WebSearcher(cfg, transport=fake_site_transport()))


def test_photo_description_goes_back_to_normal_search(store, project):
    prov = FakeProvider()
    desc, res = _s(store, project).search_photo(Engine(prov), Image(b"img", "image/jpeg"), "tubo da obra")
    assert desc["marca"] == "Festo" and desc["codigos"] == ["PUN-12X2-BL"]
    assert prov.calls == ["foto", "consultas", "extracao"]
    assert "PUN-12X2-BL" in res.pedido and res.resultados[0]["referencia"] == "PUN-12X2-BL"


def test_photo_disabled_without_vision(store, project):
    eng = Engine(FakeProvider(vision=False))
    assert not eng.supports_vision()
    with pytest.raises(LLMError, match="não suporta imagens"):
        _s(store, project).describe_photo(eng, Image(b"x"))


def test_photo_uses_other_engine_if_fallback_has_vision(store, project):
    a = FakeProvider("openai", "OpenRouter", vision=False)
    b = FakeProvider("claude", "Claude", vision=True)
    eng = Engine(a, b, fallback=True)
    assert eng.supports_vision()
    desc, _ = _s(store, project).describe_photo(eng, Image(b"x"))
    assert b.calls == ["foto"] and desc["tipo"] == "tubo pneumático"
