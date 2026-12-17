"""Experiência com a pesquisa da Exa (API REST), sem alterar a app.

Para cada pedido, faz UMA pesquisa na Exa só nos sites desse pedido e mostra os 5 primeiros links.
- Com referência esperada: a posição do primeiro resultado que a tem (no título, no endereço ou no texto) e, para esse
  resultado, se o leitor da app abre a página (robots.txt, bloqueio, JavaScript) e se encontra a ficha técnica.
- Sem referência: o título e um excerto com a medida pedida de cada um dos 5 primeiros, para avaliar "útil" ou
  "não útil" (há uma coluna "avaliacao" no CSV para isso).
No fim, um resumo e um CSV em data\\ (fora do git). Um pedido que falha não para os outros.

A chave vem da variável de ambiente EXA_API_KEY: nunca se mostra nem se grava.

Uso (na pasta AGENT):
    .venv\\Scripts\\python.exe scripts\\testar_exa.py
    .venv\\Scripts\\python.exe scripts\\testar_exa.py --pedidos data\\exa_pedidos.txt --sites festo.com

Ficheiro de pedidos (por omissão data\\exa_pedidos.txt), um por linha:
    descrição | referência esperada (pode ficar vazia) | sites separados por vírgulas (vazio: os de --sites)
"""
from __future__ import annotations

import argparse
import copy
import csv
import os
import re
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import httpx  # noqa: E402

from app.dominio.modelos import Site  # noqa: E402
from app.dominio.regras import code_in_text  # noqa: E402
from app.dominio.texto import norm_ref, sem_acentos  # noqa: E402
from app.extracao.referencias import datasheet_of  # noqa: E402
from app.fontes.base import Fonte  # noqa: E402
from app.fontes.leitor import WebSearcher  # noqa: E402
from app.infra.config import Config, DATA_DIR  # noqa: E402
from app.infra.regras import carregar  # noqa: E402

carregar()  # os números das regras de pesquisa (regras.toml)

EXA_URL = "https://api.exa.ai/search"
NUM_RESULTADOS = 10
TIMEOUT_EXA_S = 30
MOSTRAR = 5
TEXTO_CURTO = 300   # menos do que isto: a página quase não tem texto sem JavaScript
EXCERTO = 90        # carateres de cada lado da medida
PEDIDOS_OMISSAO = DATA_DIR / "exa_pedidos.txt"
MODELO_PEDIDOS = """# Pedidos para scripts\\testar_exa.py, um por linha:
#   descrição | referência esperada (pode ficar vazia) | sites separados por vírgulas
# As linhas que começam por # não contam. Exemplo do formato:
# cilindro pneumático 32 mm curso 100 | REFERENCIA-ESPERADA | festo.com
"""


def limpar_dominio(s: str) -> str:
    return s.strip().lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").strip("/")


def ler_pedidos(caminho: Path, sites_omissao: list[str]) -> list[tuple[str, str, list[str]]]:
    """[(descrição, referência ou "", sites)]."""
    out = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        partes = [x.strip() for x in linha.split("|")]
        desc = partes[0]
        ref = partes[1] if len(partes) > 1 else ""
        sites = [limpar_dominio(s) for s in (partes[2] if len(partes) > 2 else "").split(",") if s.strip()]
        sites = sites or sites_omissao
        if not desc:
            continue
        if not sites:
            print(f"  (pedido ignorado, sem sites: {desc})")
            continue
        out.append((desc, ref, sites))
    return out


def dominio_existe(d: str) -> bool:
    for h in (d, "www." + d):
        try:
            socket.getaddrinfo(h, 443)
            return True
        except OSError:
            pass
    return False


class ExaRecusou(RuntimeError):
    """Chave inválida, sem créditos ou acesso recusado: os pedidos seguintes falhariam todos da mesma forma."""


def pesquisar_exa(cliente: httpx.Client, chave: str, texto: str, sites: list[str]) -> tuple[list[dict], float | None]:
    """(resultados, custo em dólares se a Exa o disser). Levanta RuntimeError com uma mensagem curta (sem a chave)."""
    corpo = {"query": texto, "includeDomains": sites, "numResults": NUM_RESULTADOS, "contents": {"text": True}}
    try:
        r = cliente.post(EXA_URL, json=corpo, headers={"x-api-key": chave, "Content-Type": "application/json"})
    except httpx.TimeoutException:
        raise RuntimeError(f"a Exa não respondeu em {TIMEOUT_EXA_S} s") from None
    except httpx.HTTPError as e:
        raise RuntimeError(f"sem ligação à Exa ({type(e).__name__})") from None
    if r.status_code != 200:
        motivo = {401: "chave inválida", 402: "sem créditos", 403: "acesso recusado", 429: "demasiados pedidos"}
        erro = ExaRecusou if r.status_code in (401, 402, 403) else RuntimeError
        raise erro(f"HTTP {r.status_code} ({motivo.get(r.status_code, 'erro')}): {r.text[:160]}")
    dados = r.json()
    custo = (dados.get("costDollars") or {}).get("total")
    return list(dados.get("results") or []), custo


def onde_esta(nref: str, res: dict) -> str:
    """Onde aparece a referência neste resultado: "título", "endereço", "texto" ou ""."""
    if code_in_text(nref, res.get("title") or ""):
        return "título"
    if nref in norm_ref(res.get("url") or "") or code_in_text(nref, res.get("url") or ""):
        return "endereço"
    if code_in_text(nref, res.get("text") or ""):
        return "texto"
    return ""


def medidas_do_pedido(pedido: str) -> list[re.Pattern]:
    """As medidas escritas no pedido ("10mm", "1/4\"", "230V", "24V"), como padrões que aceitam um espaço entre o número
    e a unidade e a vírgula ou o ponto decimal."""
    out = []
    for tok in re.findall(r"\d+(?:[.,/]\d+)?\s*(?:\"|''|mm|cm|m|v|a|ma|ka|w|kw|bar|mpa)?(?![\w/])", sem_acentos(pedido)):
        m = re.match(r"(\d+)(?:([.,/])(\d+))?\s*(.*)", tok.strip())
        if not m:
            continue
        num = m[1] + (("[.,]" if m[2] in ".," else "/") + m[3] if m[2] else "")
        if m[4] in ('"', "''"):  # polegadas: "G 1/4" também conta, sem as aspas
            out.append(re.compile(rf"(?<![\d.,/]){num}(?![\d/])", re.I))
            continue
        un = re.escape(m[4]) if m[4] else ""
        out.append(re.compile(rf"(?<![\d.,]){num}\s?{un}" + (r"(?![a-z])" if un and un[-1].isalpha() else r"(?![\d.,])"),
                              re.I))
    return out


def excerto(texto: str, padroes: list[re.Pattern]) -> str:
    """O trecho à volta da primeira medida do pedido que aparece no texto, ou "" se nenhuma aparece."""
    plano = " ".join((texto or "").split())
    if not padroes:  # o pedido não diz medidas: o início do texto
        return plano[:2 * EXCERTO] + ("…" if len(plano) > 2 * EXCERTO else "")
    base = sem_acentos(plano)
    for p in padroes:
        m = p.search(base)
        if m:
            a, b = max(0, m.start() - EXCERTO), min(len(plano), m.end() + EXCERTO)
            return ("…" if a else "") + plano[a:b] + ("…" if b < len(plano) else "")
    return ""


def ler_com_a_app(web: WebSearcher, url: str, nref: str, res: dict) -> tuple[str, str, str]:
    """(leitura, ficha, link da ficha) da página com o leitor da app."""
    if not web._robots_ok(url):
        return "bloqueada pelo robots.txt", "não verificada", ""
    p = web.fetch_page(url)
    if p.erro:
        return f"não abre ({p.erro})", "não verificada", ""
    texto = f"{p.titulo} {p.texto}"
    if len(p.texto) < TEXTO_CURTO:
        leitura = f"quase sem texto ({len(p.texto)} carateres): precisa de JavaScript?"
    elif code_in_text(nref, texto):
        leitura = "legível, com a referência"
    elif code_in_text(nref, res.get("text") or ""):
        leitura = "legível, mas sem a referência no HTML (a Exa viu-a: JavaScript?)"
    else:
        leitura = "legível, sem a referência"
    ds = datasheet_of(p) or next(iter(p.pdfs), None)
    if not ds:
        return leitura, "não encontrada na página", ""
    dominio = next((d for d in web.allowed if p.domain == d or p.domain.endswith("." + d)), p.domain)
    ficha = Fonte(Site(dominio), web).ler_ficha(ds)
    if ficha.erro:
        return leitura, f"não lida ({ficha.erro})", ds
    tem = code_in_text(nref, "\n".join(ficha.paginas))
    return leitura, ("sim, com a referência" if tem else "sim, sem a referência") + f" ({len(ficha.paginas)} pág.)", ds


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Experiência com a pesquisa da Exa (gasta uma pesquisa por pedido).")
    ap.add_argument("--sites", default="", help="sites dos pedidos que não dizem os seus, separados por vírgulas")
    ap.add_argument("--pedidos", type=Path, default=PEDIDOS_OMISSAO, help="ficheiro de pedidos")
    args = ap.parse_args()

    if not args.pedidos.exists():
        args.pedidos.parent.mkdir(parents=True, exist_ok=True)
        args.pedidos.write_text(MODELO_PEDIDOS, encoding="utf-8")
        print(f"Criei {args.pedidos}: escreva lá os pedidos e corra outra vez.")
        return 1
    pedidos = ler_pedidos(args.pedidos, [limpar_dominio(s) for s in args.sites.split(",") if s.strip()])
    if not pedidos:
        print(f"{args.pedidos} não tem pedidos.")
        return 1
    chave = os.environ.get("EXA_API_KEY", "").strip()
    if not chave:
        print("Falta a variável EXA_API_KEY nesta janela do terminal.")
        return 1

    todos = list(dict.fromkeys(d for _, _, sites in pedidos for d in sites))
    errados = [d for d in todos if not dominio_existe(d)]
    print(f"Sites: {', '.join(todos)}")
    if errados:
        print(f"ATENÇÃO: estes domínios não existem (sem DNS): {', '.join(errados)}")
    print(f"{len(pedidos)} pedido(s): {len(pedidos)} pesquisa(s) da Exa no máximo\n")

    cfg = copy.deepcopy(Config.load())  # só em memória: o config.json não se altera
    cfg.sites = [Site(d) for d in todos]
    web = WebSearcher(cfg)
    linhas_csv: list[dict] = []
    gastas, custo_total, falhadas = 0, 0.0, 0
    com_ref = {"total": 0, "encontrados": 0, "no_top": 0, "legiveis": 0, "com_ficha": 0}
    sem_ref = {"total": 0, "com_excerto": 0}
    with httpx.Client(timeout=TIMEOUT_EXA_S) as cliente:
        for i, (desc, ref, sites) in enumerate(pedidos, 1):
            print("=" * 100)
            print(f"[{i}/{len(pedidos)}] {desc} | " + (f"esperada: {ref}" if ref else "sem referência (para avaliar)")
                  + f" | sites: {', '.join(sites)}")
            base = {"pedido": desc, "referencia_esperada": ref, "sites": ", ".join(sites), "erro": "",
                    "tempo_exa_s": "", "n_resultados": 0}
            (com_ref if ref else sem_ref)["total"] += 1
            t0 = time.perf_counter()
            try:
                resultados, custo = pesquisar_exa(cliente, chave, desc, sites)
                gastas += 1
            except ExaRecusou as e:  # a Exa recusou a chave: não gasta créditos e os outros falhariam igual
                base["erro"] = str(e)[:200]
                print(f"  ERRO: {base['erro']}")
                print("  Parei aqui: os pedidos seguintes falhariam da mesma forma. Nenhuma pesquisa foi gasta.")
                linhas_csv.append(base)
                break
            except Exception as e:  # um pedido que falha não para os outros
                falhadas += 1
                gastas += 1  # pode ter chegado à Exa
                base["erro"] = str(e)[:200]
                print(f"  ERRO: {base['erro']}")
                linhas_csv.append(base)
                continue
            base["tempo_exa_s"] = f"{time.perf_counter() - t0:.1f}"
            base["n_resultados"] = len(resultados)
            custo_total += custo or 0.0
            print(f"  {len(resultados)} resultado(s) em {base['tempo_exa_s']} s")

            if not ref:  # para avaliar: os 5 primeiros, com título e o excerto da medida pedida
                padroes = medidas_do_pedido(desc)
                algum = False
                for n, r in enumerate(resultados[:MOSTRAR], 1):
                    ex = excerto(r.get("text") or "", padroes)
                    algum = algum or bool(ex)
                    print(f"  {n}. {r.get('url')}")
                    print(f"     título: {(r.get('title') or '')[:100]}")
                    print(f"     excerto: {ex or '(a medida pedida não aparece no texto)'}")
                    linhas_csv.append({**base, "posicao": n, "link": r.get("url") or "", "titulo": r.get("title") or "",
                                       "excerto": ex, "avaliacao": ""})
                sem_ref["com_excerto"] += algum
                if not resultados:
                    linhas_csv.append(base)
                continue

            nref = norm_ref(ref)
            for n, r in enumerate(resultados[:MOSTRAR], 1):
                print(f"  {n}. {r.get('url')}  ({(r.get('title') or '')[:70]})")
            pos = next(((n, onde_esta(nref, r), r) for n, r in enumerate(resultados, 1) if onde_esta(nref, r)), None)
            if pos is None:
                print(f"  Referência {ref}: não aparece em nenhum dos {len(resultados)} resultados.")
                padroes = medidas_do_pedido(desc)  # guarda os 5 primeiros no CSV, para se ver o que veio
                for n, r in enumerate(resultados[:MOSTRAR], 1):
                    linhas_csv.append({**base, "posicao": n, "onde": "sem a referência", "link": r.get("url") or "",
                                       "titulo": r.get("title") or "", "excerto": excerto(r.get("text") or "", padroes)})
                if not resultados:
                    linhas_csv.append(base)
                continue
            n, onde, r = pos
            com_ref["encontrados"] += 1
            com_ref["no_top"] += n <= MOSTRAR
            print(f"  Referência {ref}: posição {n} (no {onde}) -> {r.get('url')}")
            try:
                leitura, ficha, link_ficha = ler_com_a_app(web, r.get("url") or "", nref, r)
            except Exception as e:
                leitura, ficha, link_ficha = f"erro do leitor ({type(e).__name__}: {str(e)[:80]})", "não verificada", ""
            com_ref["legiveis"] += leitura.startswith("legível")
            com_ref["com_ficha"] += ficha.startswith("sim")
            print(f"  Leitor da app: {leitura}")
            print(f"  Ficha técnica: {ficha}" + (f" -> {link_ficha}" if link_ficha else ""))
            linhas_csv.append({**base, "posicao": n, "onde": onde, "link": r.get("url") or "", "titulo": r.get("title") or "",
                               "leitura": leitura, "ficha": ficha, "link_ficha": link_ficha})
    web.close()

    print("=" * 100)
    print(f"COM REFERÊNCIA: {com_ref['total']} pedido(s)")
    print(f"  encontrou a referência: {com_ref['encontrados']} ({com_ref['no_top']} nos {MOSTRAR} primeiros); "
          f"não encontrou: {com_ref['total'] - com_ref['encontrados']}")
    print(f"  páginas legíveis pela app: {com_ref['legiveis']} de {com_ref['encontrados']}; "
          f"com ficha técnica: {com_ref['com_ficha']} de {com_ref['encontrados']}")
    print(f"SEM REFERÊNCIA (para avaliar no CSV, coluna 'avaliacao': útil / não útil): {sem_ref['total']} pedido(s), "
          f"{sem_ref['com_excerto']} com a medida pedida em pelo menos um dos {MOSTRAR} primeiros")
    print(f"Pesquisas gastas: {gastas}" + (f" ({falhadas} falharam)" if falhadas else "")
          + (f"; custo indicado pela Exa: {custo_total:.4f} USD" if custo_total else ""))
    destino = DATA_DIR / f"exa_teste_{datetime.now():%Y%m%d_%H%M%S}.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)
    campos = ["pedido", "referencia_esperada", "sites", "erro", "tempo_exa_s", "n_resultados", "posicao", "onde", "link",
              "titulo", "excerto", "avaliacao", "leitura", "ficha", "link_ficha"]
    with open(destino, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas_csv)
    print(f"CSV: {destino}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
