"""As referências guardadas só se sugerem depois de confirmadas na página da loja."""
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.servicos.pesquisa as pesquisa_mod  # noqa: E402
from app.dominio.confirmacao import comparar_preco  # noqa: E402
from app.dominio.modelos import NAO_ENCONTRADO, today  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402
from app.llm.motor import Engine  # noqa: E402
from app.servicos.pesquisa import Searcher  # noqa: E402
from main import ligacoes  # noqa: E402
from .fakes import FakeProvider, fake_site_transport, make_cfg  # noqa: E402

BOA = "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-12mm-azul"  # PUN-12X2-BL, 3.20 EUR
MORTA = "https://www.fornecedor1.pt/p/acabou"
PEDIDO = "tubo pneumático PU 12 mm azul"


def guardar(store, project, **campos):
    store.db(project.id).save_reference({
        "referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt", "descricao": PEDIDO,
        "link": BOA, "preco": "3,20 €", "data": "2025-01-02", **campos})


def pesquisador(store, project, transport=None, log=None):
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


def test_confirmada_com_o_mesmo_preco(store, project, pesquisar):
    guardar(store, project)
    log = []
    r, calls = pesquisar(pesquisador(store, project, log=log))
    top = r.resultados[0]
    assert (top["origem"], top["preco"], top["data"], top["quantidade"]) == ("local", "3,20 €", today(), 5)
    assert "Confirmada na loja." in top["duvida"] and not r.avisos and calls == [] and r.motor is None
    assert [u for u in log if "robots" not in u] == [BOA]  # só a página dela


def test_o_preco_mudou(store, project, pesquisar):
    guardar(store, project, preco="2,90 €")
    r, _ = pesquisar(pesquisador(store, project))
    top = r.resultados[0]
    assert (top["preco"], top["data"]) == ("3.20 EUR", today())
    assert "estava guardado 2,90 € (2025-01-02)" in top["duvida"]
    assert r.avisos == ["PUN-12X2-BL: o preço mudou de 2,90 € (2025-01-02) para 3.20 EUR."]
    (g,) = store.db(project.id).references()
    assert (g["preco"], g["data"]) == ("2,90 €", "2025-01-02")  # a base só muda quando se grava


def test_ja_nao_existe_procura_se_outra_vez(store, project, pesquisar):
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    r, _ = pesquisar(pesquisador(store, project))
    assert "VELHA-1: a página guardada já não existe em fornecedor1.pt." in r.avisos
    assert r.resultados[0]["referencia"] == "PUN-12X2-BL" and r.resultados[0]["origem"] == "web"
    assert "VELHA-1" not in [x["referencia"] for x in r.resultados]
    assert len(store.db(project.id).references()) == 1  # não se apaga nada


def test_so_uma_das_guardadas_acabou(store, project, pesquisar):
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    guardar(store, project, descricao=PEDIDO + " rolo")
    r, calls = pesquisar(pesquisador(store, project))
    assert [x["referencia"] for x in r.resultados] == ["PUN-12X2-BL"]
    assert r.resultados[0]["confianca"] != "alternativa" and calls == [] and len(r.avisos) == 1


def test_o_motor_nao_recebe_as_que_acabaram(store, project):
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    pedidos = []

    class Motor(FakeProvider):
        def complete_json(self, system, user, *a, **k):
            pedidos.append(user)
            return super().complete_json(system, user, *a, **k)
    pesquisador(store, project).search_item(Engine(Motor()), PEDIDO)
    assert pedidos and "VELHA-1" not in "".join(pedidos)


@pytest.mark.parametrize("campos, nota", [
    ({"link": None}, "Sem página da loja para confirmar."),
    ({"link": "https://outra.pt/p/1"}, "Não foi possível confirmar na loja."),
    ({"link": "https://www.fornecedor1.pt/p/tubo-pneumatico-pu-8mm"}, "já não mostra esta referência")])
def test_sem_confirmacao_fica_como_estava_guardada(store, project, pesquisar, campos, nota):
    guardar(store, project, **campos)
    r, calls = pesquisar(pesquisador(store, project))
    top = r.resultados[0]
    assert nota in top["duvida"] and (top["preco"], top["data"]) == ("3,20 €", "2025-01-02") and calls == []


def test_sem_rede_responde_na_mesma(store, project, pesquisar):
    def sem_rede(req):
        raise httpx.ConnectError("sem rede")
    guardar(store, project)
    r, _ = pesquisar(pesquisador(store, project, httpx.MockTransport(sem_rede)))
    assert r.encontrado and "Não foi possível confirmar" in r.resultados[0]["duvida"]


def test_loja_lenta_nao_prende_a_resposta(store, project, pesquisar, monkeypatch):
    monkeypatch.setattr(pesquisa_mod, "LIMITE_CONFIRMAR_S", 0.2)
    solta = threading.Event()

    def lento(req):
        solta.wait(5)
        return httpx.Response(404)
    guardar(store, project)
    t0 = time.perf_counter()
    r, _ = pesquisar(pesquisador(store, project, httpx.MockTransport(lento)))
    assert time.perf_counter() - t0 < 2 and "Não foi possível confirmar" in r.resultados[0]["duvida"]
    solta.set()


def test_as_que_o_motor_escolhe_tambem_se_confirmam(store, project):
    """Com "procurar nos sites", o motor recebe as guardadas como fonte e pode devolvê-las."""
    guardar(store, project, preco="2,90 €")
    motor = FakeProvider(extraction={"resultados": [{"referencia": "PUN-12X2-BL", "fonte": 1, "confianca": "exato"}]})
    top = pesquisador(store, project).search_item(Engine(motor), PEDIDO, force_web=True).resultados[0]
    assert top["origem"] == "local" and top["preco"] == "3.20 EUR" and "estava guardado 2,90 €" in top["duvida"]
    assert "nota" not in top
    store.db(project.id).delete_reference(store.db(project.id).references()[0]["id"])
    guardar(store, project, referencia="VELHA-1", link=MORTA)
    motor.extraction = {"resultados": [{"referencia": "VELHA-1", "fonte": 1, "confianca": "exato"}]}
    r = pesquisador(store, project).search_item(Engine(motor), PEDIDO, force_web=True)
    assert r.resultados[0]["referencia"] == NAO_ENCONTRADO and "já não existe" in r.resultados[0]["duvida"]


@pytest.mark.parametrize("guardado, da_loja, texto, estado", [
    ("3,20 €", "3.20 EUR", "", "igual"), ("3,20 €/m s/IVA", "3.20", "", "igual"),
    ("10,00 € s/IVA", "12.30 EUR", "10,00 € s/IVA 12,30 € c/IVA", "igual"),  # a loja mostra os dois
    ("10,00 €", "12.30 EUR", "12,30 €", "mudou"),
    ("5,00 €", "4.00 EUR", "antes 5,00 € agora 4,00 €", "mudou"),            # o antigo ainda lá está riscado
    ("5,00 €", None, "PVP 5,00 €", "igual"), ("5,00 €", None, "inicie sessão", "sem preço"),
    (None, "4.00 EUR", "", "novo"), (None, None, "", "sem preço"), ("sob consulta", "4.00 EUR", "", "novo")])
def test_comparar_preco(guardado, da_loja, texto, estado):
    assert comparar_preco(guardado, da_loja, texto) == estado
