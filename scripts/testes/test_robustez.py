"""Eficiência e robustez: repetição em falhas de rede, memória de páginas, isolamento de erros."""
import httpx

from app.extracao.referencias import _last_brand, extract_without_engine
from app.extracao.html import Page
from app.fontes.leitor import WebSearcher

from .fakes import fake_site_transport, make_cfg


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


def test_retries_transient_network_errors():
    for erro in (httpx.ConnectError, httpx.ReadTimeout, 502):
        transport, estado = _flaky(2, erro)
        w = WebSearcher(make_cfg(), transport=transport)
        page, items = w.search_site(make_cfg().sites[0], "tubo")
        assert page is not None and items and estado["n"] == 2  # duas falhas, à terceira funciona


def test_network_failure_is_not_cached():
    transport, estado = _flaky(99)
    w = WebSearcher(make_cfg(), transport=transport)
    page, _ = w.search_site(make_cfg().sites[0], "tubo")
    assert page is None
    estado["n"] = 99 * 2  # a rede voltou
    page, items = w.search_site(make_cfg().sites[0], "tubo")
    assert page is not None and items  # tentou outra vez em vez de usar a falha guardada


def test_pages_are_reused_between_searches():
    log = []
    w = WebSearcher(make_cfg(), transport=fake_site_transport(log))
    w.search(["tubo pneumático 12 mm"], pedido="tubo pneumático 12 mm")
    n = len(log)
    w.search(["tubo pneumático 12 mm"], pedido="tubo pneumático 12 mm")
    assert n > 0 and len(log) == n  # a segunda pesquisa não fez pedidos novos


def test_one_broken_site_does_not_break_the_others():
    cfg = make_cfg()
    from app.dominio.modelos import Site
    cfg.sites.append(Site("fabricante2.com", "https://fabricante2.com/s?q={q}"))
    w = WebSearcher(cfg, transport=fake_site_transport())
    pages = w.search(["tubo pneumático 12 mm"], pedido="tubo pneumático 12 mm")
    assert any(p.domain == "fornecedor1.pt" for p in pages)
    assert any(a.startswith("fabricante2.com:") for a in w.avisos)


def test_brand_without_menu_categories_and_store_code_is_exact():
    assert _last_brand("Reles Protecção Siemens") == "Siemens"
    assert _last_brand("Quadros Schneider Electric") == "Schneider Electric"
    p = Page("https://loja.sonepar.pt/produtos/x_248623", "loja.sonepar.pt",
             titulo="3RT2936-4EA2 CONTACTOR | Sonepar Portugal",
             texto="Reles Protecção Siemens - 3RT2936-4EA2 CONTACTOR Ref. fabricante 3RT29364EA2 Ref. Sonepar 248623")
    r = extract_without_engine([p], "248623")[0]
    assert r["referencia"] == "3RT2936-4EA2" and r["marca"] == "Siemens" and r["confianca"] == "exato"
