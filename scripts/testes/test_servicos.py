"""Serviços de projetos e de definições: sem janela, com pastas temporárias e peças simuladas."""
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from app.dados.projeto_db import ProjectStore  # noqa: E402
from app.dominio.modelos import Site  # noqa: E402
from app.infra.config import Config  # noqa: E402
from app.servicos.projetos import Projetos  # noqa: E402
from main import definicoes  # noqa: E402


class Motor:
    def __init__(self, motor, pronto):
        self.motor, self.nome, self.pronto = motor, motor, pronto

    def configured(self):
        return self.pronto

    def falta(self):
        return None if self.pronto else "falta a chave da API"


def com_motores(cfg, **prontos):
    s = definicoes(cfg)
    s.lig = replace(s.lig, novo_motor=lambda c, m: Motor(m, prontos[m]))
    return s


def test_projetos_criar_mudar_o_nome_e_apagar(tmp_path):
    ps = Projetos(ProjectStore(tmp_path))
    p = ps.criar("Obra A")
    ps.mudar_nome(p.id, "Obra B")
    assert [x.nome for x in ps.lista()] == ["Obra B"] and ps.obter(p.id).nome == "Obra B"
    ps.dados(p.id).add_chat("utilizador", "olá")
    assert ps.dados(p.id).chat_history()[0]["texto"] == "olá"
    ps.apagar(p.id)
    assert ps.lista() == [] and not (tmp_path / p.id).exists()
    ps.fechar()


@pytest.mark.parametrize("claude, openai, fallback, ha_motor", [
    (True, False, False, True), (False, True, True, True), (False, True, False, False), (False, False, True, False)])
def test_motor_a_usar(claude, openai, fallback, ha_motor):
    m = com_motores(Config(fallback=fallback), claude=claude, openai=openai).motor_a_usar("claude")
    assert (m is not None) == ha_motor
    if m:
        assert m.motor == "claude" and m.fallback == fallback


def test_motores_prontos_e_em_falta():
    s = com_motores(Config(), claude=False, openai=True)
    assert [m.motor for m in s.motores_prontos()] == ["openai"]
    assert s.motores_em_falta() == "Claude: falta a chave da API"


def test_testar_um_site_usa_so_esse_site_e_fecha_o_leitor():
    visto = []

    class Leitor:
        def __init__(self, cfg):
            visto.append([x.domain for x in cfg.sites])

        def test_site(self, site):
            raise OSError("sem rede")

        def close(self):
            visto.append("fechado")

    cfg = Config(sites=[Site("a.pt"), Site("b.pt")])
    s = definicoes(cfg)
    s.lig = replace(s.lig, novo_leitor=Leitor)
    with pytest.raises(OSError):
        s.teste_site(cfg, cfg.sites[1])()
    assert visto == [["b.pt"], "fechado"] and len(cfg.sites) == 2


def test_iniciar_partilha():
    chamadas = []

    class Partilha:
        def __init__(self, repositorio, cfg, on_event):
            chamadas.append((repositorio, cfg.token))

        def start(self):
            chamadas.append("start")

    cfg = Config()
    s = definicoes(cfg)
    assert not s.partilha_ligada()
    cfg.sync.enabled = True
    assert not s.partilha_ligada()  # sem token não arranca
    cfg.sync.token = "teste"
    assert s.partilha_ligada()
    s.lig = replace(s.lig, nova_partilha=Partilha)
    s.iniciar_partilha("repositório", print)
    assert chamadas == [("repositório", "teste"), "start"]


def test_a_rede_local_so_se_carrega_quando_e_precisa():
    codigo = ("import sys; from main import definicoes; from app.infra.config import Config; definicoes(Config()); "
              "print('app.sync.lan' in sys.modules, 'anthropic' in sys.modules)")
    r = subprocess.run([sys.executable, "-B", "-c", codigo], cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.stdout.split() == ["False", "False"], r.stderr
