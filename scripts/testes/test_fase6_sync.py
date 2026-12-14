"""Fase 6: sincronização P2P (dois e três "PCs" na mesma máquina, sem mDNS)."""
import time

import httpx
import pytest

from app.infra.config import SyncConfig
from app.dados.projeto_db import ProjectStore
from app.sync.lan import sign, SyncService, verify
from app.servicos.validacao import reject, validate

REF = {"pedido": "p", "referencia": "PUN-12X2-BL", "marca": "Festo", "fornecedor": "fornecedor1.pt",
       "descricao": "Tubo", "confianca": "exato"}


@pytest.fixture
def nodes(tmp_path):
    made = []

    def make(name, token="segredo"):
        store = ProjectStore(tmp_path / name / "projetos")
        svc = SyncService(store, SyncConfig(enabled=True, port=0, token=token, interval_s=3600),
                          state_path=tmp_path / name / "estado.json", use_mdns=False)
        svc.start()
        made.append(svc)
        return svc
    yield make
    for s in made:
        s.stop()
        s.store.close_all()


def test_hmac():
    ts = str(time.time())
    assert verify("t", ts, "/a", sign("t", ts, "/a"))
    assert not verify("t", ts, "/a", sign("outro", ts, "/a"))
    assert not verify("t", str(time.time() - 3600), "/a", sign("t", str(time.time() - 3600), "/a"))


def test_two_peers_sync_both_ways(nodes):
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra Partilhada")
    validate(a.store.db(p.id), REF)
    assert b.pull_from("127.0.0.1", a.port) >= 2
    assert b.store.exists(p.id)
    assert b.store.db(p.id).references()[0]["referencia"] == "PUN-12X2-BL"
    # índice local (FTS/embeddings) reconstruído no par
    assert b.store.db(p.id).search_local("tubo festo")[0]["referencia"] == "PUN-12X2-BL"
    # alteração em B volta para A
    reject(b.store.db(p.id), dict(REF, referencia="XYZ-1"))
    assert a.pull_from("127.0.0.1", b.port) >= 1
    assert "XYZ1" in a.store.db(p.id).rejected_set()
    # nada de novo -> 0 (idempotente, cursor guardado)
    assert a.pull_from("127.0.0.1", b.port) == 0


def test_last_writer_wins_and_delete(nodes):
    a, b = nodes("A"), nodes("B")
    p = a.store.create("Obra")
    rid = validate(a.store.db(p.id), REF)
    b.pull_from("127.0.0.1", a.port)
    time.sleep(0.01)
    b.store.db(p.id).update_reference(rid, preco="9 €")
    time.sleep(0.01)
    a.store.db(p.id).update_reference(rid, preco="7 €")   # mais recente ganha
    a.pull_from("127.0.0.1", b.port)
    b.pull_from("127.0.0.1", a.port)
    assert a.store.db(p.id).references()[0]["preco"] == "7 €" == b.store.db(p.id).references()[0]["preco"]
    a.store.db(p.id).delete_reference(rid)
    b.pull_from("127.0.0.1", a.port)
    assert b.store.db(p.id).references() == []


def test_relay_through_third_peer(nodes):
    """A -> B -> C: alterações retransmitidas não se perdem (cursor por changed_at local)."""
    a, b, c = nodes("A"), nodes("B"), nodes("C")
    p = a.store.create("Obra")
    c.pull_from("127.0.0.1", b.port)  # C já sincronizou com B (vazio) -> cursor avança
    time.sleep(0.01)
    validate(a.store.db(p.id), REF)  # alteração antiga de A...
    time.sleep(1.2)
    b.pull_from("127.0.0.1", a.port)  # ...só chega a B mais tarde
    c.pull_from("127.0.0.1", b.port)
    assert c.store.exists(p.id) and c.store.db(p.id).references()[0]["referencia"] == "PUN-12X2-BL"


def test_wrong_token_refused(nodes):
    a = nodes("A")
    b = nodes("B", token="outro")
    a.store.create("Obra")
    with pytest.raises(httpx.HTTPStatusError):
        b.pull_from("127.0.0.1", a.port)


def test_no_token_no_sync(tmp_path):
    svc = SyncService(ProjectStore(tmp_path / "p"), SyncConfig(token=""), state_path=tmp_path / "s.json",
                      use_mdns=False)
    with pytest.raises(ValueError):
        svc.start()
