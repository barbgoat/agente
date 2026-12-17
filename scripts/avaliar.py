"""Avaliação da pesquisa: corre os casos de avaliacao\\avaliacao.csv e diz quantos têm a referência certa.

Cada caso pesquisa-se como na app, sem motor e sem a base local (um projeto vazio, temporário), com a pesquisa na Web
(Exa) ligada. As respostas dos sites e da Exa ficam gravadas em data\\avaliacao\\cache: as avaliações seguintes leem-nas
de lá e dão sempre o mesmo resultado, sem rede nem créditos. Só com --atualizar se vai à rede, e só pelo que ainda
não está gravado (os casos novos); --refazer volta a pedir tudo (gasta créditos da Exa; a chave vem da variável
EXA_API_KEY). A avaliação anterior fica em data\\avaliacao\\ultima.json, para dizer o que
melhorou e o que piorou.

Uso (na pasta AGENT):
    .venv\\Scripts\\python.exe scripts\\avaliar.py                 com o que está gravado
    .venv\\Scripts\\python.exe scripts\\avaliar.py --atualizar     vai à rede pelo que falta e grava (gasta créditos da Exa)
    .venv\\Scripts\\python.exe scripts\\avaliar.py --refazer       volta a pedir tudo à rede (os sites mudaram)
    .venv\\Scripts\\python.exe scripts\\avaliar.py --casos outro.csv
    .venv\\Scripts\\python.exe scripts\\avaliar.py --modo comparar   só lojas, só Exa e as duas, numa tabela

Modos: "ambas" (como na app, o habitual), "lojas" (sem a Exa), "exa" (só a pesquisa na Web) e "comparar" (os três,
com o que cada um acertou e gastou). Um modo que nunca correu com --atualizar não tem as respostas gravadas: corra
--modo comparar --atualizar uma vez. Só o modo "ambas" fica em ultima.json (o que melhorou e o que piorou).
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


def linhas_do_pedido(searcher, pedido: str, modo: str = avaliacao.AMBAS) -> list[dict]:
    """As linhas da tabela para este pedido: a pesquisa sem motor e sem a base local e, se ficou o botão "Procurar
    também na web" (ou "Pesquisar na mesma"), também o que esse botão daria, por baixo. Modo "exa": só o que a
    pesquisa na Web dá; "lojas": sem ela (o searcher vem com a Exa desligada)."""
    if modo == avaliacao.EXA:
        return list(searcher.procurar_na_web(pedido).resultados)
    res = searcher.search_without_engine(pedido, force_web=True)
    if modo == avaliacao.LOJAS:
        return list(res.resultados)
    linhas = list(res.resultados)
    if res.web.get("botao"):
        ja = {avaliacao.norm(r.get("referencia") or "") for r in linhas if r.get("referencia")}
        linhas += searcher.procurar_na_web(pedido, ja=ja).resultados
    return linhas


def pesquisador(pasta_projetos: Path, atualizar: bool, exa: bool = True, refazer: bool = False):
    """Um Searcher como o da app, com as respostas gravadas (TransporteGravado) e um projeto vazio."""
    from app.dados.projeto_db import ProjectStore
    from app.fontes.exa import Exa
    from app.fontes.registo import Leitor
    from app.infra.config import Config
    from app.infra.gravacao_http import TransporteGravado
    from app.infra.uso_exa import UsoExa
    from app.servicos.pesquisa import Searcher
    from main import ligacoes

    from app.infra.regras import carregar
    carregar()
    cfg = Config.load()
    cfg.exa.ativo = exa
    gravado = TransporteGravado(atualizar=atualizar, refazer=refazer)

    def leitor(c):
        w = Leitor(c, transport=gravado)
        if atualizar or refazer:  # na rede, o intervalo de sempre entre pedidos ao mesmo site
            from app.infra.http import MIN_INTERVAL_S
            w.delay = MIN_INTERVAL_S
        return w
    lig = replace(ligacoes(), novo_leitor=leitor, descoberta=Exa(gravado),
                  # a memória das pesquisas da Exa fica na pasta temporária: cada pesquisa conta (e lê-se das
                  # respostas gravadas, sem créditos)
                  uso_descoberta=UsoExa(pasta_projetos.parent / "exa"))
    store = ProjectStore(pasta_projetos)
    projeto = store.create("Avaliação")
    return Searcher(cfg, store, projeto.id, lig), store, gravado


def correr(casos, modo: str, pasta: Path, atualizar: bool, refazer: bool = False):
    """Os casos num modo: (relatório, gasto)."""
    searcher, store, gravado = pesquisador(pasta / "projetos", atualizar, exa=modo != avaliacao.LOJAS, refazer=refazer)
    try:
        def pesquisar(pedido: str) -> list[dict]:
            print(f"  [{modo}] {pedido[:64]}", flush=True)
            return linhas_do_pedido(searcher, pedido, modo)
        rel = avaliacao.avaliar(casos, pesquisar, avisar=print, sem_resposta=lambda: gravado.sem_resposta)
    finally:
        searcher.fechar()
        store.close_all()
        gravado.fechar()
    print(f"  [{modo}] respostas: {gravado.da_cache} gravadas, {gravado.da_rede} da rede.")
    return rel, avaliacao.Gasto.de(gravado.por_host, gravado.por_host_rede)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Avaliação da pesquisa com os casos de avaliacao.csv")
    ap.add_argument("--atualizar", action="store_true",
                    help="ir à rede pelo que ainda não está gravado, e gravar (gasta créditos da Exa)")
    ap.add_argument("--refazer", action="store_true",
                    help="voltar a pedir tudo à rede, mesmo o que já está gravado (gasta mais créditos)")
    ap.add_argument("--casos", type=Path, default=avaliacao.CASOS, help="ficheiro dos casos")
    ap.add_argument("--modo", choices=[*avaliacao.MODOS, "comparar"], default=avaliacao.AMBAS,
                    help="onde se pesquisa: lojas, exa, ambas (como na app) ou comparar (os três)")
    a = ap.parse_args(argv)
    casos = avaliacao.ler_casos(a.casos)
    if not casos:
        print(f"Sem casos em {a.casos}.")
        return 1
    modos = avaliacao.MODOS if a.modo == "comparar" else (a.modo,)
    feitos = {}
    for modo in modos:
        with tempfile.TemporaryDirectory() as tmp:
            feitos[modo] = correr(casos, modo, Path(tmp), a.atualizar, a.refazer)
    print()
    if avaliacao.AMBAS in feitos and len(feitos) == 1:
        rel = feitos[avaliacao.AMBAS][0]
        print(avaliacao.texto(rel, avaliacao.ler_estado(ULTIMA)))
        avaliacao.guardar_estado(rel.estado(), ULTIMA)
    elif len(feitos) == 1:
        print(avaliacao.texto(feitos[modos[0]][0]))
    if len(feitos) > 1 or a.modo != avaliacao.AMBAS:
        print()
        print(avaliacao.tabela_modos(feitos))
    return 0


if __name__ == "__main__":
    sys.exit(main())
