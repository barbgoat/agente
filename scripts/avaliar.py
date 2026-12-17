"""Avaliação da pesquisa: corre os casos de avaliacao\\avaliacao.csv e diz quantos têm a referência certa.

Cada caso pesquisa-se como na app, sem motor e sem a base local (um projeto vazio, temporário), com a pesquisa na Web
(Exa) ligada. As respostas dos sites e da Exa ficam gravadas em data\\avaliacao\\cache: as avaliações seguintes leem-nas
de lá e dão sempre o mesmo resultado, sem rede nem créditos. Só com --atualizar se vai à rede (gasta créditos da Exa;
a chave vem da variável EXA_API_KEY). A avaliação anterior fica em data\\avaliacao\\ultima.json, para dizer o que
melhorou e o que piorou.

Uso (na pasta AGENT):
    .venv\\Scripts\\python.exe scripts\\avaliar.py                 com o que está gravado
    .venv\\Scripts\\python.exe scripts\\avaliar.py --atualizar     vai à rede e grava (gasta créditos da Exa)
    .venv\\Scripts\\python.exe scripts\\avaliar.py --casos outro.csv
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from app.servicos import avaliacao  # noqa: E402

ULTIMA = RAIZ / "data" / "avaliacao" / "ultima.json"


def linhas_do_pedido(searcher, pedido: str) -> list[dict]:
    """As linhas da tabela para este pedido: a pesquisa sem motor e sem a base local e, se ficou o botão "Procurar
    também na web" (ou "Pesquisar na mesma"), também o que esse botão daria, por baixo."""
    res = searcher.search_without_engine(pedido, force_web=True)
    linhas = list(res.resultados)
    if res.web.get("botao"):
        ja = {avaliacao.norm(r.get("referencia") or "") for r in linhas if r.get("referencia")}
        linhas += searcher.procurar_na_web(pedido, ja=ja).resultados
    return linhas


def pesquisador(pasta_projetos: Path, atualizar: bool):
    """Um Searcher como o da app, com as respostas gravadas (TransporteGravado) e um projeto vazio."""
    from app.dados.projeto_db import ProjectStore
    from app.fontes.exa import Exa
    from app.fontes.registo import Leitor
    from app.infra.config import Config
    from app.infra.gravacao_http import TransporteGravado
    from app.infra.uso_exa import UsoExa
    from app.servicos.pesquisa import Searcher
    from main import ligacoes

    cfg = Config.load()
    cfg.exa.ativo = True
    gravado = TransporteGravado(atualizar=atualizar)

    def leitor(c):
        w = Leitor(c, transport=gravado)
        if atualizar:  # na rede, o intervalo de sempre entre pedidos ao mesmo site
            from app.infra.http import MIN_INTERVAL_S
            w.delay = MIN_INTERVAL_S
        return w
    lig = replace(ligacoes(), novo_leitor=leitor, descoberta=Exa(gravado),
                  uso_descoberta=UsoExa(RAIZ / "data" / "avaliacao" / "exa"))
    store = ProjectStore(pasta_projetos)
    projeto = store.create("Avaliação")
    return Searcher(cfg, store, projeto.id, lig), store, gravado


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Avaliação da pesquisa com os casos de avaliacao.csv")
    ap.add_argument("--atualizar", action="store_true", help="ir à rede e gravar as respostas (gasta créditos da Exa)")
    ap.add_argument("--casos", type=Path, default=avaliacao.CASOS, help="ficheiro dos casos")
    a = ap.parse_args(argv)
    casos = avaliacao.ler_casos(a.casos)
    if not casos:
        print(f"Sem casos em {a.casos}.")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        searcher, store, gravado = pesquisador(Path(tmp) / "projetos", a.atualizar)
        try:
            def pesquisar(pedido: str) -> list[dict]:
                print(f"  {pedido[:70]}", flush=True)
                return linhas_do_pedido(searcher, pedido)
            rel = avaliacao.avaliar(casos, pesquisar, avisar=print)
        finally:
            searcher.fechar()
            store.close_all()
            gravado.fechar()
    anterior = avaliacao.ler_estado(ULTIMA)
    print()
    print(avaliacao.texto(rel, anterior))
    print(f"Respostas: {gravado.da_cache} gravadas, {gravado.da_rede} da rede.")
    avaliacao.guardar_estado(rel.estado(), ULTIMA)
    return 0


if __name__ == "__main__":
    sys.exit(main())
