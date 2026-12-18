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
    .venv\\Scripts\\python.exe scripts\\avaliar.py --detalhe 3     o percurso do 3.º caso do ficheiro, passo a passo

Modos: "ambas" (como na app, o habitual), "lojas" (sem a Exa), "exa" (só a pesquisa na Web) e "comparar" (os três,
com o que cada um acertou e gastou). Um modo que nunca correu com --atualizar não tem as respostas gravadas: corra
--modo comparar --atualizar uma vez. Só o modo "ambas" fica em ultima.json (o que melhorou e o que piorou).

--detalhe N mostra o percurso de um caso (N: a ordem do caso no ficheiro, a contar de 1), com o que está gravado: as
pesquisas na Exa e em que sites, os links que deram, as páginas abertas ou saltadas e porquê, os códigos lidos, as
variantes escolhidas, os pedidos HTTP e o resultado de cada linha; no fim, onde aparece a referência certa. Com
--procurar TEXTO diz também onde aparece esse texto (o número do artigo, por exemplo). Não grava ultima.json, e um caso
reservado não se mostra.
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from app.servicos import avaliacao  # noqa: E402

ULTIMA = RAIZ / "data" / "avaliacao" / "ultima.json"


def linhas_do_pedido(searcher, pedido: str, modo: str = avaliacao.AMBAS, itens: list | None = None) -> list[dict]:
    """As linhas da tabela para este pedido: a pesquisa sem motor e sem a base local (as fases 1 e 2 da Exa e a 3, o
    motor de busca, 6.8) e, se ficou o botão "Procurar em MRO" (pedido vago), também o que esse botão daria, por baixo. Modo "exa": só o que a
    pesquisa na Web dá; "lojas": sem ela (o searcher vem com a Exa desligada). itens: se dado, recebe os resultados
    (ItemResult) de cada pesquisa, com o que se fez (--detalhe)."""
    guardar = itens.append if itens is not None else (lambda r: None)
    if modo == avaliacao.EXA:
        web = searcher.procurar_na_web(pedido)
        guardar(web)
        return list(web.resultados)
    res = searcher.search_without_engine(pedido, force_web=True)
    guardar(res)
    if modo == avaliacao.LOJAS:
        return list(res.resultados)
    linhas = list(res.resultados)
    if res.web.get("botao") and not res.web.get("so_fase"):  # o "Procurar sem MRO" já se decidiu sozinho
        ja = {avaliacao.norm(r.get("referencia") or "") for r in linhas if r.get("referencia")}
        web = searcher.procurar_na_web(pedido, ja=ja)
        guardar(web)
        linhas += web.resultados
    return linhas


def pesquisador(pasta_projetos: Path, atualizar: bool, exa: bool = True, refazer: bool = False,
                percurso: Percurso | None = None):
    """Um Searcher como o da app, com as respostas gravadas (TransporteGravado) e um projeto vazio. percurso: se dado,
    guarda as pesquisas na Exa, as páginas lidas e os pedidos HTTP (--detalhe)."""
    from app.dados.projeto_db import ProjectStore
    from app.fontes.exa import Exa
    from app.fontes.registo import Leitor
    from app.infra.config import Config
    from app.infra.gravacao_http import TransporteGravado
    from app.infra.logs import RegistoMetricas
    from app.infra.uso_exa import UsoExa
    from app.servicos.pesquisa import Searcher
    from main import ligacoes

    from app.infra.regras import carregar, juntar_lojas
    regras, _ = carregar()
    cfg = Config.load()
    juntar_lojas(cfg, regras)
    cfg.exa.ativo = exa
    gravado = TransporteGravado(atualizar=atualizar, refazer=refazer,
                                registo=percurso.http if percurso is not None else None)

    def leitor(c):
        w = Leitor(c, transport=gravado)
        if atualizar or refazer:  # na rede, o intervalo de sempre entre pedidos ao mesmo site
            from app.infra.http import MIN_INTERVAL_S
            w.delay = MIN_INTERVAL_S
        return w
    descoberta = Exa(gravado) if percurso is None else ExaComRegisto(Exa(gravado), percurso)
    lig = replace(ligacoes(), novo_leitor=leitor, descoberta=descoberta,
                  # a memória das pesquisas da Exa fica na pasta temporária: cada pesquisa conta (e lê-se das
                  # respostas gravadas, sem créditos)
                  uso_descoberta=UsoExa(pasta_projetos.parent / "exa"),
                  metricas=RegistoMetricas())  # as pesquisas da avaliação não contam na página Uso da app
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


# ------------------------------------------------------------------ --detalhe: o percurso de um caso
class Percurso:
    """O que se passou num caso (--detalhe), por ordem: as pesquisas na Exa (com os links que deram), as páginas que a
    pesquisa na Web leu e os pedidos HTTP. Um caso faz no máximo uma pesquisa na Web, com até exa_pesquisas pesquisas
    na Exa. (Sem @dataclass: os testes carregam este ficheiro sem o pôr em sys.modules.)"""

    def __init__(self):
        self.pesquisas: list = []  # (texto, sites, links, erro)
        self.leituras: list = []   # (endereço, PaginaFabricante ou None, erro)
        self.http: list = []       # (método, endereço, de onde veio a resposta)


class ExaComRegisto:
    """A Exa da avaliação, que guarda no percurso cada pesquisa (com os links) e cada página que lê."""

    def __init__(self, exa, percurso: Percurso):
        self._exa, self._percurso = exa, percurso

    def descobrir(self, texto, sites, pais="PT", limite_s=8.0):
        try:
            links = self._exa.descobrir(texto, sites, pais, limite_s)
        except Exception as e:
            self._percurso.pesquisas.append((texto, list(sites), [], str(e) or type(e).__name__))
            raise
        self._percurso.pesquisas.append((texto, list(sites), list(links), None))
        return links

    def ler_pagina(self, leitor, url):
        try:
            pag = self._exa.ler_pagina(leitor, url)
        except Exception as e:
            self._percurso.leituras.append((url, None, f"{type(e).__name__}: {e}"))
            raise
        self._percurso.leituras.append((url, pag, None))
        return pag

    def __getattr__(self, nome):
        return getattr(self._exa, nome)


PAROU = "não se abriu: a pesquisa já tinha parado (uma página deu Igual, ou acabou o tempo)"


def _curto(x, n: int = 160) -> str:
    x = " ".join(str(x or "").split())
    return x if len(x) <= n else x[:n - 3] + "..."


def _pagina(pag, erro) -> str:
    """O que se leu numa página: o tipo, a referência ou a série, ou porque não se leu."""
    if pag is None:
        return f"falhou ({erro})"
    o = [pag.tipo or "sem tipo"]
    if pag.referencia:
        o.append(f"referência {pag.referencia}")
    if pag.serie:
        o.append(f"série {pag.serie}")
    if pag.erro:
        o.append(f"não se leu: {pag.erro}")
    elif not pag.referencia and not pag.serie:
        o.append("sem referência")
    return ", ".join(o)


def _linha(r: dict) -> str:
    from app.dominio.modelos import nivel
    o = [r.get("referencia") or "(sem código)", nivel(r.get("confianca")) or "sem nível"]
    if r.get("excluido"):
        o.append("Não serve, escondida")
    if r.get("opcao"):
        o.append("opção")
    if r.get("verificado") is False:
        o.append("não verificada")
    if r.get("fornecedor"):
        o.append(str(r["fornecedor"]))
    return " | ".join(o)


def _variantes(p, pedido: str, pag, por_ler: dict, linhas: list[dict]) -> None:
    """As variantes de uma página de série: as que lá estão, as pistas do pedido e as que se escolheram (abertas ou
    não), como em pesquisa_web._variantes."""
    from app.dominio.descoberta_web import escolher_variantes
    if not pag.variantes:
        p("         a página não lista variantes com código: nenhuma se abre")
        return
    abrir, empatadas, pistas = escolher_variantes(pag.variantes, pedido)
    codigos = [c for c, _ in pag.variantes]
    p(f"         {len(codigos)} variantes na página: {', '.join(codigos[:30])}" + (", ..." if len(codigos) > 30 else ""))
    p(f"         pistas do pedido: {', '.join(sorted(pistas)) or 'nenhuma'}")
    if not abrir and not empatadas:
        p("         nenhuma variante tem no código o que o pedido diz: nenhuma se abriu")
    if empatadas:
        p(f"         {len(empatadas)} empatadas, nenhuma se abre (ficam opções): "
          + ", ".join(c for c, _ in empatadas[:10]) + (", ..." if len(empatadas) > 10 else ""))
    for cod, url in abrir:
        lidas = por_ler.get(url)
        if lidas:
            pag2, erro = lidas.pop(0)
            p(f"         variante escolhida {cod}: aberta, {_pagina(pag2, erro)} ({url})")
        else:
            p(f"         variante escolhida {cod}: não se abriu, já nos resultados, rejeitada ou sem tempo ({url})")
        for r in linhas:
            if r.get("link") == url:
                p(f"           na tabela: {_linha(r)}")


def texto_do_percurso(caso, percurso: Percurso, itens: list, linhas: list[dict], veredicto: str = "",
                      procurar: Iterable[str] = ()) -> str:
    """O percurso de um caso, para ler: o que a app registou, cada pesquisa na Exa com os links (abertos ou saltados, e
    porquê), o que cada página tinha (códigos, variantes escolhidas), os pedidos HTTP, as linhas da tabela e onde
    aparece a referência certa (e os textos de procurar). Abertas são as páginas que se leram; os motivos de um link
    não se abrir recalculam-se com as regras de pesquisa_web._paginas (os sites do passo, a mesma página noutra língua,
    exa_paginas por pesquisa)."""
    from app.dominio import parametros
    from app.dominio.caracteristicas import outra_versao
    from app.dominio.descoberta_web import SERIE, codigo_no_titulo, ordenar_links, sem_lingua
    from app.dominio.dominios_web import url_allowed
    from app.infra.config import Config

    out: list[str] = []
    p = out.append
    p(f"Pedido: {caso.pedido}")
    p(f"Certa: {', '.join(caso.certas) or avaliacao.NENHUMA}" + (f" ({caso.notas})" if caso.notas else ""))
    if veredicto:
        p(f"Avaliação: {veredicto}")

    p("")
    p("== O que a app registou (Como se chegou a este resultado)")
    for item in itens:
        p("-- " + ("botão da pesquisa na Web" if (item.web or {}).get("na_web") else "pesquisa sem motor (lojas)"))
        for c in getattr(item, "consultas", None) or []:
            p(f"   consulta: {c}")
        for a in item.avisos:
            p(f"   aviso: {_curto(a, 400)}")
        for k, v in (item.processo or {}).items():
            if isinstance(v, dict):
                p(f"   {k}: " + "; ".join(f"{a}={b}" for a, b in v.items() if b not in (None, "", [], {}, ())))
            elif isinstance(v, (list, tuple)):
                for x in v:
                    p(f"   {k}: {_curto(x, 400)}")
            else:
                p(f"   {k}: {_curto(v, 400)}")

    p("")
    p("== Pesquisas na Exa")
    if not percurso.pesquisas:
        p("   nenhuma (ver acima porquê)")
    maximo = parametros.v().exa_paginas
    por_ler: dict[str, list] = {}
    for url, pag, erro in percurso.leituras:
        por_ler.setdefault(url, []).append((pag, erro))
    vistos: set[str] = set()
    for k, (texto, sites, links, erro) in enumerate(percurso.pesquisas, 1):
        p(f"Pesquisa {k}: «{texto}» em {', '.join(sites)}: " + (f"falhou ({erro})" if erro else f"{len(links)} links"))
        ordem = ordenar_links([x for x in links if url_allowed(x.url, list(sites))], caso.pedido, Config.load().exa.extras)
        destino: dict[int, object] = {}
        n, parou = 0, False
        for link in ordem:  # como em pesquisa_web._paginas
            chave = sem_lingua(link.url)
            if parou:
                destino[id(link)] = PAROU
            elif n >= maximo:
                destino[id(link)] = f"não se abriu: já se abriram {maximo} páginas nesta pesquisa (exa_paginas)"
            elif chave in vistos:
                destino[id(link)] = "não se abriu: a mesma página já se viu numa pesquisa anterior"
            elif versao := outra_versao(caso.pedido, link.titulo):
                vistos.add(chave)
                destino[id(link)] = f"não se abriu: outro modelo pelo título ({versao})"
            elif not por_ler.get(link.url):
                parou = True
                destino[id(link)] = PAROU
            else:
                vistos.add(chave)
                n += 1
                destino[id(link)] = por_ler[link.url].pop(0)
        ficou = {sem_lingua(x.url): x.url for x in ordem}
        for j, link in enumerate(links, 1):
            p(f"  {j:>2}. {link.url}")
            if link.titulo:
                p(f"      título: {_curto(link.titulo)}")
            d = destino.get(id(link))
            if not url_allowed(link.url, list(sites)):
                p("      -> não se abriu: fora dos sites desta pesquisa")
            elif d is None:
                p(f"      -> não se abriu: a mesma página noutra língua, ou repetida (abre-se {ficou.get(sem_lingua(link.url))})")
            elif isinstance(d, str):
                p(f"      -> {d}")
            else:
                pag, err = d
                p(f"      -> aberta: {_pagina(pag, err)}")
                if pag is None:
                    continue
                if pag.nome:
                    p(f"         nome: {_curto(pag.nome)}")
                if pag.erro and (cod := codigo_no_titulo(link.titulo) or codigo_no_titulo(pag.nome or "")):
                    p(f"         código no título: {cod} (página não verificada)")
                if versao := outra_versao(caso.pedido, f"{link.titulo} {pag.nome}"):
                    p(f"         escondida: outro modelo pelo título ({versao})")
                if pag.tipo == SERIE and not pag.erro:
                    _variantes(p, caso.pedido, pag, por_ler, linhas)
                for r in linhas:
                    if r.get("link") == link.url:
                        p(f"         na tabela: {_linha(r)}")

    contas = Counter(como.split(" (")[0] for _, _, como in percurso.http)
    p("")
    p(f"== Pedidos HTTP ({len(percurso.http)}" + "".join(f", {n} {c}" for c, n in contas.items()) + ")")
    for metodo, url, como in percurso.http:
        p(f"   {metodo} {_curto(url, 150)}: {como}")

    p("")
    p(f"== Linhas da tabela ({len(linhas)})")
    for i, r in enumerate(linhas, 1):
        p(f"  {i}. {_linha(r)}")
        if r.get("link"):
            p(f"     link: {r['link']}")
        if r.get("porque"):
            p(f"     porquê: {_curto(r['porque'], 500)}")
        if r.get("duvida"):
            p(f"     dúvida: {_curto(r['duvida'], 300)}")

    termos = []
    for c in caso.certas:
        termos.append(c)
        peca = re.split(r"[-\s/]", c.strip())[0]  # a série: "MN1H" de "MN1H-2-3/8-MS"
        if len(avaliacao.norm(peca)) >= 3 and avaliacao.norm(peca) != avaliacao.norm(c):
            termos.append(peca)
    termos += [t.strip() for t in procurar if t.strip()]
    if termos:
        p("")
        p("== Onde aparece a certa" + (" (e o que se pediu com --procurar)" if procurar else ""))
    for t in termos:
        n = avaliacao.norm(t)
        onde = []
        for k, (_, _, links, _) in enumerate(percurso.pesquisas, 1):
            for j, link in enumerate(links, 1):
                if n in avaliacao.norm(link.url) or n in avaliacao.norm(link.titulo):
                    onde.append(f"pesquisa {k}, link {j}")
        for url, pag, _ in percurso.leituras:
            if pag is None:
                continue
            if n in avaliacao.norm(pag.referencia or ""):
                onde.append(f"referência lida em {url}")
            elif n in avaliacao.norm(f"{pag.serie or ''} {pag.nome or ''}"):
                onde.append(f"nome ou série de {url}")
            var = [c for c, u in pag.variantes if n in avaliacao.norm(c) or n in avaliacao.norm(u)]
            if var:
                onde.append(f"variantes de {url}: {', '.join(var[:5])}" + (", ..." if len(var) > 5 else ""))
            if n in avaliacao.norm(pag.texto or ""):
                onde.append(f"texto de {url}")
        for i, r in enumerate(linhas, 1):
            if any(n in avaliacao.norm(str(r.get(x) or "")) for x in ("referencia", "link", "descricao")):
                onde.append(f"linha {i} da tabela")
        p(f"   {t}: " + ("; ".join(onde) if onde else "em nenhum link, página ou linha"))
    return "\n".join(out)


def detalhe(caso, modo: str, pasta: Path, atualizar: bool = False, refazer: bool = False,
            procurar: Iterable[str] = ()) -> str:
    """O percurso de um caso (--detalhe): pesquisa-o como a avaliação, com o que está gravado, e diz o que se passou."""
    percurso = Percurso()
    searcher, store, gravado = pesquisador(pasta / "projetos", atualizar, exa=modo != avaliacao.LOJAS, refazer=refazer,
                                           percurso=percurso)
    itens: list = []
    falhou = ""
    try:
        linhas = linhas_do_pedido(searcher, caso.pedido, modo, itens)
    except Exception as e:  # noqa: BLE001  como na avaliação: um caso que falha diz porquê
        linhas, falhou = [], f"falhou: {type(e).__name__}: {e}"
    finally:
        searcher.fechar()
        store.close_all()
        gravado.fechar()
    if gravado.sem_resposta:
        veredicto = avaliacao.SEM_RESPOSTA
    else:
        a = avaliacao.avaliar_caso(caso, linhas)
        veredicto = a.causa or f"certa, na posição {a.posicao}"
    return texto_do_percurso(caso, percurso, itens, linhas, f"{veredicto} (modo {modo})" + (f"; {falhou}" if falhou else ""),
                             procurar)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Avaliação da pesquisa com os casos de avaliacao.csv")
    ap.add_argument("--atualizar", action="store_true",
                    help="ir à rede pelo que ainda não está gravado, e gravar (gasta créditos da Exa)")
    ap.add_argument("--refazer", action="store_true",
                    help="voltar a pedir tudo à rede, mesmo o que já está gravado (gasta mais créditos)")
    ap.add_argument("--casos", type=Path, default=avaliacao.CASOS, help="ficheiro dos casos")
    ap.add_argument("--modo", choices=[*avaliacao.MODOS, "comparar"], default=avaliacao.AMBAS,
                    help="onde se pesquisa: lojas, exa, ambas (como na app) ou comparar (os três)")
    ap.add_argument("--detalhe", type=int, metavar="N",
                    help="o percurso do caso N (a ordem no ficheiro, a contar de 1): pesquisas e sites, links, páginas "
                         "abertas ou saltadas e porquê, códigos lidos, variantes escolhidas e o resultado de cada linha")
    ap.add_argument("--procurar", action="append", default=[], metavar="TEXTO",
                    help="com --detalhe: diz também onde aparece este texto (o número do artigo, por exemplo)")
    a = ap.parse_args(argv)
    casos = avaliacao.ler_casos(a.casos)
    if not casos:
        print(f"Sem casos em {a.casos}.")
        return 1
    if a.detalhe is not None:
        if not 1 <= a.detalhe <= len(casos):
            print(f"--detalhe: o caso tem de ser de 1 a {len(casos)}.")
            return 1
        if a.modo == "comparar":
            print("--detalhe: escolha um modo de cada vez (ambas, lojas ou exa).")
            return 1
        caso = casos[a.detalhe - 1]
        if caso.reservado:
            print(f"--detalhe: o caso {a.detalhe} é reservado (não serve para afinar as regras): não se mostra.")
            return 1
        if hasattr(sys.stdout, "reconfigure"):  # na consola do Windows, um carácter que não há não pára o relatório
            sys.stdout.reconfigure(errors="replace")
        with tempfile.TemporaryDirectory() as tmp:
            print(detalhe(caso, a.modo, Path(tmp), a.atualizar, a.refazer, a.procurar))
        return 0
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
