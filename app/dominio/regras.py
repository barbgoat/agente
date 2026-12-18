"""Validação dos resultados do motor de IA, antes de aparecerem na tabela.

Aplica as regras independentemente do motor:
- links e datasheets só dos domínios permitidos e só se estiverem na fonte citada;
- código tem de estar escrito na fonte citada, senão o resultado não aparece;
- o resultado de cada linha (Igual, Falta confirmar, Muito parecido, Não serve) dá-o a comparação das características
  (REGRAS.md, secção 4), nunca o motor nem a semelhança das palavras;
- o código pedido nunca é Não serve: com uma característica que não confere fica Falta confirmar, com um aviso;
- referências rejeitadas nunca reaparecem;
- a ordem é a da secção 5 (ordenar), com no máximo `por_grupo` linhas à vista por grupo;
- preço, marca e medidas da descrição têm de estar na página (confirmacao.py);
- preço sempre com data da consulta (ou a data em que foi guardado, se vier da base local).
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from . import parametros
from .caracteristicas import comparar, Comparacao, estado_lido, MUDA, o_que_distingue, POR_CONFIRMAR, serve_para_o_modelo
from .confirmacao import confirmar_descricao, confirmar_marca, confirmar_preco, sem_precos
from .modelos import (FALTA_CONFIRMAR, IGUAL, MUITO_PARECIDO, NAO_ENCONTRADO, NAO_SERVE, nivel, ORDEM_CONFIANCAS,
                      seccao_da_linha, today)
from .texto import codigo_modelo, codigo_no_pedido, looks_like_code, norm_ref
from .tipos import mesmo_material
from .dominios_web import url_allowed

CONFIANCAS = ("exato", "provável", "alternativa", NAO_ENCONTRADO)  # as que o motor pode propor (não decidem: 4.7)

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "resultados": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "referencia": {"type": "string"},
                    "marca": {"type": ["string", "null"]},
                    "descricao": {"type": ["string", "null"]},
                    "preco": {"type": ["string", "null"]},
                    "datasheet": {"type": ["string", "null"]},
                    "fonte": {"type": "integer"},
                    "confianca": {"type": "string", "enum": list(CONFIANCAS)},
                    "duvida": {"type": ["string", "null"]},
                },
                "required": ["referencia", "fonte", "confianca"],
            },
        },
        "resumo": {"type": "string"},
    },
    "required": ["resultados"],
}

QUERIES_SCHEMA = {
    "type": "object",
    "properties": {"consultas": {"type": "array", "items": {"type": "string"}}},
    "required": ["consultas"],
}

PHOTO_SCHEMA = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string"},
        "marca": {"type": ["string", "null"]},
        "codigos": {"type": "array", "items": {"type": "string"}},
        "caracteristicas": {"type": ["string", "null"]},
        "descricao_pesquisa": {"type": "string"},
    },
    "required": ["tipo", "codigos", "descricao_pesquisa"],
}


def code_in_text(nref: str, texto: str) -> bool:
    """O código aparece no texto como termo inteiro (aceita separadores diferentes: "PUN 12X2" = "PUN-12X2").
    Um código cortado ("5SY4116" quando o texto diz "5SY4116-7") não conta."""
    if not nref:
        return False
    toks = [norm_ref(t) for t in re.split(r"[\s;:()\[\]{}|\"'<>«»“”]+", texto or "")]
    toks = [t for t in toks if t]
    for i in range(len(toks)):
        acc = ""
        for j in range(i, min(i + 4, len(toks))):
            acc += toks[j]
            if acc == nref:
                return True
            if len(acc) >= len(nref):
                break
    return False


_ROTULO = re.compile(r"\b(ref(?:\.|er[êe]ncia)|c[óo]digo|gtin\d*|ean|sku|mpn)\W{0,4}([^\W\d]+)?", re.I)


def codigo_da_pagina(codigo: str, texto: str) -> bool:
    """O código é o deste produto: vem na página com um rótulo ("Ref. Sonepar 218905", GTIN...). Um código solto pode ser o de
    outra peça de que a página fala, por isso de cada rótulo só conta a primeira vez."""
    nref, vistos = norm_ref(codigo), set()
    for m in _ROTULO.finditer(texto or ""):
        rotulo = m[0].lower()
        if rotulo in vistos:
            continue
        vistos.add(rotulo)
        toks = [t for t in re.split(r"[\s;:,()\[\]{}|\"']+", texto[m.end(1): m.end(1) + 70]) if norm_ref(t)]
        for i in range(min(3, len(toks))):
            if i and not toks[i - 1].isalpha():
                break  # entre o rótulo e o código só há palavras: "Referência do fabricante: ..."
            if any(norm_ref("".join(toks[i:j])) == nref for j in range(i + 1, i + 5)):
                return True
    return False


def variantes_do_codigo(codigo: str, textos: Iterable[str]) -> dict[str, str]:
    """Os códigos que começam pelo que se pediu e continuam ("5SY4116" -> 5SY4116-5, 5SY4116-7...): {sem separadores: como
    está escrito}."""
    nref, out = norm_ref(codigo), {}
    for texto in textos:
        for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*[A-Za-z0-9]", re.sub(r"https?://\S+", " ", texto or "")):
            n = norm_ref(w)
            if n != nref and n.startswith(nref) and len(n) <= len(nref) + 10 and len(w) > len(out.get(n, "")):
                out[n] = w
    return out


def codigo_trocado(codigo: str | None, ref: str | None, texto: str = "") -> bool:
    """O pedido traz um código e a referência encontrada é outra, mesmo que só numa letra ("MNH1H-2-3/8-MS" e
    "MN1H-2-3/8-MS"). Não contam: espaços, hífenes e maiúsculas; uma referência que completa o código pedido ("5SY4116"
    e "5SY4116-7", ver decidir); e um código pedido que está escrito no próprio produto, em `texto` (uma gama, "S7-1200")."""
    if not codigo or not ref or ref == NAO_ENCONTRADO:
        return False
    nc, nr = norm_ref(codigo), norm_ref(ref)
    return bool(nc and nr) and nr != nc and not nr.startswith(nc) and not code_in_text(nc, texto)


def decidir(codigo: str | None, e_este: bool, variante: bool, n_variantes: int, so_codigo: bool, c: Comparacao,
            proposta: str = "", ref: str | None = None, texto: str = "", estado: str = "",
            pagina_lida: bool = True) -> dict:
    """O resultado de uma referência e porquê (REGRAS.md, secção 4): {"confianca", "duvida", "alerta", "motivo"}. Pela
    ordem, pára no primeiro que se verificar:
    - Não serve: uma característica não confere, mudam mais de `flexiveis_max`, ou o estado do produto não serve (4.1,
      4.11). O código pedido nunca é Não serve: fica Falta confirmar, com aviso (4.6);
    - Falta confirmar: alguma característica por confirmar, ou a página não foi lida (4.2);
    - Muito parecido: mudam de 1 a `flexiveis_max` (4.3);
    - Igual: tudo confere (4.4).
    No máximo Falta confirmar (4.5): um código diferente do pedido (codigo_trocado, so_codigo), um código com um sufixo
    a mais (variante) e um estado que não se sabe. Um pedido sem nada que se compare (só o nome do material ou a marca)
    também fica Falta confirmar: não se pode dizer que tudo confere. proposta: não conta (o motor não decide o
    resultado). ref, texto: a referência encontrada e o que o produto diz. estado: o do produto, se não for novo."""
    partes, alerta = [], None
    maximo = parametros.v().flexiveis_max
    trocado = not e_este and not variante and codigo_trocado(codigo, ref, texto)
    excluido = estado in ESTADOS_QUE_NAO_SERVEM
    if variante:
        partes.append(f"Pediu {codigo}, encontrei {ref or 'um código que começa assim'}; confirme o sufixo."
                      + (" Há mais do que um código que começa assim." if n_variantes > 1 else ""))
    elif trocado:
        partes.append(f"Pediu {codigo}, encontrei {ref}; confirme o código.")
    elif so_codigo and not e_este:
        partes.append(f"Não é o código pedido ({codigo}).")
    if e_este and (c.diferentes or len(c.muda) > maximo):
        alerta = (f"Atenção: o código pedido é o deste produto, mas o pedido diz outra coisa "
                  f"({'; '.join((*c.diferentes, *c.muda))}). O código ou a medida do pedido pode estar errado.")
        partes.append(alerta)
    elif c.diferentes:
        partes.append(f"Não serve: {'; '.join(c.diferentes)}.")
    if c.em_falta:
        partes.append(f"Falta confirmar: {', '.join(c.em_falta)}.")
    if c.muda:
        partes.append(f"Muda: {'; '.join(c.muda)}.")
    if c.acima:
        partes.append(f"{'; '.join(c.acima)}.")
    partes += [f"{a}." for a in c.avisos]
    comparavel = e_este or any(m[0] != "marca" for m in c.medidas)

    if excluido and not e_este:
        conf, motivo = NAO_SERVE, f"Não serve: o produto é {estado} e o pedido não o diz."
        partes.insert(0, f"Produto {estado}.")
    elif c.diferentes and not e_este:
        conf, motivo = NAO_SERVE, f"Não serve: pelo menos uma característica não confere ({'; '.join(c.diferentes)})."
    elif len(c.muda) > maximo and not e_este:
        conf = NAO_SERVE
        motivo = f"Não serve: mudam {len(c.muda)} características, mais do que {maximo} ({'; '.join(c.muda)})."
        partes.insert(0, f"Não serve: mudam {len(c.muda)} características, mais do que {maximo}.")
    elif alerta:
        conf, motivo = FALTA_CONFIRMAR, f"Falta confirmar: é o código pedido. {alerta}"
    elif c.em_falta:
        conf, motivo = FALTA_CONFIRMAR, f"Falta confirmar: {', '.join(c.em_falta)} (não está no nome nem na página)."
    elif not pagina_lida and not (e_este and not any(m[0] != "marca" for m in c.medidas)):
        # (o código pedido sem mais nada que se compare não precisa da página: o código diz que é este)
        conf, motivo = FALTA_CONFIRMAR, "Falta confirmar: a página do produto não foi lida; confirme no link."
        partes.append("A página do produto não foi lida: confirme no link.")
    elif not comparavel:
        conf = FALTA_CONFIRMAR
        motivo = ("Falta confirmar: o pedido não diz características que se possam comparar com o produto (medidas, "
                  "tipo, saída...); confirme no link se é o material pedido.")
    elif c.muda:
        conf, motivo = MUITO_PARECIDO, f"Muito parecido: muda {'; '.join(c.muda)}."
    else:
        conf = IGUAL
        motivo = ("Igual: é o código pedido." if e_este else "Igual: todas as características pedidas conferem."
                  if c.medidas else "Igual: o pedido não diz características para comparar.")
    if conf != NAO_SERVE and (variante or trocado or (so_codigo and not e_este) or estado):
        # 4.5: no máximo Falta confirmar, e o motivo começa pelo porquê
        porque = ("o sufixo tem de ser confirmado (o código tem um sufixo a mais do que o pedido)" if variante else
                  f"o código encontrado ({ref}) não é o pedido ({codigo})" if trocado or so_codigo else
                  f"o estado do produto: {estado}")
        conf, motivo = FALTA_CONFIRMAR, f"Falta confirmar: {porque}. " + motivo.split(": ", 1)[-1]
    if c.nota:  # bobina AC ou DC sem o pedido o dizer: só se avisa, o resultado fica
        partes.append(c.nota + ".")
    # teto: fica Falta confirmar por outra razão que não as características (uma ficha técnica não o faz subir)
    teto = bool(alerta or conf == FALTA_CONFIRMAR and not pagina_lida or not comparavel or variante or trocado or (so_codigo and not e_este)
                or estado)
    return {"confianca": conf, "duvida": " ".join(partes) or None, "alerta": alerta, "motivo": motivo, "teto": teto}


# o estado do produto que o exclui (4.11); outro estado que não se sabe ("confirme na página") fica Falta confirmar
ESTADOS_QUE_NAO_SERVEM = ("recondicionado", "usado", "outlet")


def estado_do_produto(dado: str, nome: str, zona: str, pedido: str) -> str:
    """O estado do produto (4.11): o que a loja diz (dado: "recondicionado", "novo ou recondicionado, confirme na
    página") ou o que se lê no nome e na zona dele (estado_lido). Vazio se for novo ou se o pedido pedir esse estado."""
    lido = estado_lido(nome, zona, pedido)
    if lido or not dado:
        return lido or ""
    conhecido = estado_lido(dado, "", "")
    if conhecido and not estado_lido(dado, "", pedido):
        return ""  # o pedido pede esse estado
    return conhecido if conhecido and dado.strip().lower() == conhecido else dado


def varios_servem(pedido: str, produtos: list[tuple[str, str | None]]) -> str:
    """Vários produtos são Igual ("fonte 24V 5A"): todos ficam Igual, com quantos são e o que os distingue (4.4)."""
    d = o_que_distingue(pedido, produtos)
    return (f"{len(produtos)} produtos servem; indique mais características"
            + (f" (distinguem-se por: {', '.join(d)})." if d else " (pelo nome não se vê o que os distingue: veja os links)."))


def _empatado(decisao: dict, empate: str) -> dict:
    """Um dos produtos Igual, quando há mais do que um: continua Igual, com o empate na dúvida (4.4)."""
    return {**decisao, "duvida": " ".join(x for x in (empate, decisao["duvida"]) if x),
            "motivo": f"{decisao['motivo']} {empate}"}


def _empates(linhas: list[dict], pedido: str) -> None:
    """Vários Igual (que não são o código pedido): todos continuam Igual, com o que os distingue (4.4)."""
    iguais = [r for r in linhas if r["confianca"] == IGUAL and not r.get("este")]
    if len(iguais) < 2:
        return
    empate = varios_servem(pedido, [(r["descricao"] or "", r["marca"]) for r in iguais])
    for r in iguais:
        r["duvida"] = _one_line(" ".join(x for x in (empate, r.get("duvida")) if x), 300)
        r["porque"] = f"{r.get('porque') or ''} {empate}".strip()


def com_processo(r: dict, c: Comparacao, decisao: dict) -> dict:
    """Junta à linha o que explica o resultado: cada característica (pedido, encontrado, estado), o aviso e porque
    ficou com este resultado. Tudo em listas e textos, para ir para JSON com a comparação."""
    r["medidas"] = [list(m) for m in c.medidas]
    r["porque"] = decisao["motivo"]
    if decisao["alerta"]:
        r["alerta"] = decisao["alerta"]
    if decisao.get("teto"):
        r["teto"] = True
    return r


def chave_ordem(r: dict) -> tuple:
    """A ordem das linhas (secção 5): primeiro o código pedido; depois os grupos Igual, Falta confirmar, Muito
    parecido (os Não serve no fim, escondidos); em cada grupo, no fim os esgotados e depois as linhas sem código; antes
    disso, menos por confirmar, menos características que mudam, o valor exato antes do superior e o fornecedor
    habitual. A semelhança das palavras desempata (a ordem em que as linhas chegam: a ordenação é estável)."""
    medidas = r.get("medidas") or []
    habituais = parametros.atual().fornecedores_habituais
    fornecedor = (r.get("fornecedor") or "").lower()
    habitual = next((i for i, f in enumerate(habituais) if f in fornecedor), len(habituais))
    ref = r.get("referencia")
    fim = 2 if not ref or ref == NAO_ENCONTRADO else 1 if r.get("esgotado") else 0
    # as opções (produtos do catálogo que não se compararam) depois das linhas comparadas; as que não dizem o tipo, no
    # fim do grupo. As rejeitadas noutro projeto, no fim de tudo (10.2)
    opcao = 2 if r.get("sem_tipo") else 1 if r.get("opcao") else 0
    # 5.7: entre as opções, as que já mudam alguma coisa do pedido ("PSU8200" para "PSU100S") depois das que não
    # mudam nada; e, se o pedido diz a marca, primeiro as do site da marca, mesmo com um título que não diz o tipo
    # ("6EP1333-2BA20 - Siemens SiePortal"). As linhas comparadas continuam antes de todas as opções
    muda_ja = bool(r.get("opcao")) and any(m[3] == MUDA for m in medidas)
    fora_da_marca = bool(r.get("opcao")) and not r.get("site_da_marca")
    return (not r.get("este"), bool(r.get("rejeitada_noutro")), _ORDEM.get(nivel(r.get("confianca")), len(_ORDEM)),
            fim, muda_ja, fora_da_marca, opcao, sum(m[3] == POR_CONFIRMAR for m in medidas),
            sum(m[3] == MUDA for m in medidas),
            any(", pediu " in str(m[2]) for m in medidas), habitual)


def ordenar(linhas: list[dict]) -> list[dict]:
    """As linhas pela ordem da secção 5, e no máximo `por_grupo` à vista por grupo: as outras ficam com "mais": True
    (a tabela mostra "mais N"). Os Não serve ficam no fim, com "excluido": True (não aparecem na tabela)."""
    out = sorted(linhas, key=chave_ordem)
    por_grupo = parametros.v().por_grupo
    vistos: dict[tuple, int] = {}
    for r in out:
        g = nivel(r.get("confianca"))
        r["confianca"] = g
        if g == NAO_SERVE:
            r["excluido"] = True
            continue
        if r.get("este") or g == NAO_ENCONTRADO:
            continue
        chave = (seccao_da_linha(r), g)  # cada fase tem a sua secção na tabela (6.8)
        vistos[chave] = vistos.get(chave, 0) + 1
        if vistos[chave] > por_grupo:
            r["mais"] = True
        else:
            r.pop("mais", None)
    return out


_ORDEM = {c: i for i, c in enumerate(ORDEM_CONFIANCAS)}


def _s(v) -> str | None:
    if v is None:
        return None
    s = " ".join(str(v).split())
    return s or None


def _one_line(s: str | None, maxlen: int = 140) -> str | None:
    if not s:
        return s
    return s if len(s) <= maxlen else s[: maxlen - 1] + "…"


def _com_estado(descricao: str | None, duvida: str | None, estado: str) -> tuple[str | None, str | None]:
    """Uma peça que não é nova tem de se notar em todo o lado: na tabela, na validação e nos emails."""
    if not estado:
        return descricao, duvida
    marca = f"({estado})"
    if marca not in (descricao or ""):
        descricao = f"{(descricao or '')[:150 - len(marca)].strip()} {marca}".strip()
    return descricao, " ".join(x for x in (f"Atenção ao estado do produto: {estado}.", duvida) if x)


def not_found(pedido: str, quantidade=None, duvida: str | None = None, motor: str | None = None) -> dict:
    return {"pedido": pedido, "quantidade": quantidade, "referencia": NAO_ENCONTRADO, "marca": None,
            "fornecedor": None, "descricao": None, "preco": None, "data": None, "datasheet": None,
            "link": None, "confianca": NAO_ENCONTRADO, "duvida": duvida, "origem": None,
            "verificado": True, "motor": motor}


def _provas(nref: str, src: dict, sources: list[dict]) -> tuple[str, str]:
    """(texto onde se confirma o que se diz do produto, nome que a loja lhe dá): a página citada e as linhas dele nas
    listas do mesmo fornecedor. De uma lista só contam essas linhas: as outras são de outros produtos."""
    linhas = [ln.lstrip("- ") for s in sources if s.get("lista") and s.get("fornecedor") == src.get("fornecedor")
              for ln in s.get("texto", "").splitlines()
              if code_in_text(nref, ln) or (not src.get("lista") and src.get("url") and ln.endswith(f"| {src['url']}"))]
    if not src.get("lista"):
        return "\n".join([src.get("texto", ""), *linhas]), src.get("nome") or ""
    return "\n".join([src.get("fornecedor") or "", *linhas]), sem_precos(linhas[0].rsplit(" | ", 1)[0]) if linhas else ""


def _confirmar(r: dict, ref: str, nref: str, src: dict, sources: list[dict]) -> dict:
    """Marca, descrição e preço do motor, só com o que a fonte confirma. "retirado": o que não se confirmou."""
    local = src.get("ref") if src.get("tipo") == "local" else None
    marca, descricao, preco = _s(r.get("marca")), _s(r.get("descricao")), _s(r.get("preco"))
    if local:  # já validada pelo utilizador: vale o que está guardado, com a data em que se guardou
        return {"marca": local.get("marca"), "descricao": local.get("descricao") or descricao,
                "preco": local.get("preco"), "data": local.get("data") if local.get("preco") else None, "retirado": []}
    provas, nome = _provas(nref, src, sources)
    retirado = []
    if marca and not confirmar_marca(marca, provas):
        marca = None
        retirado.append("marca")
    if descricao and not confirmar_descricao(descricao, provas, ref, nome):
        descricao = _s(nome)
    visto, certo = confirmar_preco(preco, provas)
    if not certo:
        retirado.append("unidade ou IVA do preço" if visto else "preço")
    return {"marca": marca, "descricao": descricao, "preco": visto, "data": today() if visto else None,
            "retirado": retirado}


def postprocess(raw: list[dict], *, pedido: str, quantidade, sources: list[dict], allowed: list[str],
                rejected: set[str], max_alt: int = 3, motor: str | None = None) -> list[dict]:
    """O resultado de cada linha dá-o decidir (o que o motor propõe não conta: 4.7); max_alt já não limita (5.6: a
    tabela mostra `por_grupo` por grupo e "mais N").

    raw: resultados do motor (com "fonte" = índice 1..N em `sources`).
    sources: [{"tipo": "web"|"local", "url", "fornecedor", "texto", "pdfs", "ref": dict|None,
               "lista": é uma lista de resultados?, "nome": título da página}]
    """
    out: list[dict] = []
    seen: set[str] = set()
    duvidas_nf: list[str] = []
    descartados = 0
    textos = [s.get("texto", "") for s in sources]
    codigo = codigo_no_pedido(pedido)
    ncod = norm_ref(codigo or "")
    da_loja = {i for i, t in enumerate(textos) if codigo and not sources[i].get("lista") and codigo_da_pagina(codigo, t)}
    variantes = {} if not codigo or da_loja else variantes_do_codigo(codigo, textos)

    for r in raw or []:
        if not isinstance(r, dict):
            continue
        ref = _s(r.get("referencia")) or NAO_ENCONTRADO
        conf = (_s(r.get("confianca")) or "").lower().replace("provavel", "provável").replace("nao ", "não ")
        if conf not in CONFIANCAS:
            conf = "provável"
        if ref.lower() in (NAO_ENCONTRADO, "nao encontrado", "n/a", "-", "") or conf == NAO_ENCONTRADO:
            if _s(r.get("duvida")):
                duvidas_nf.append(_s(r.get("duvida")))
            continue
        nref = norm_ref(ref)
        if not nref or nref in rejected or nref in seen:
            continue
        if codigo_modelo(ref) and nref != ncod:  # um modelo com campos vazios ("DSBC-32- -PPVA-N3") nunca é uma
            # referência, a não ser que seja exatamente o código pedido (há lojas que vendem códigos com "XX")
            descartados += 1
            continue

        try:
            idx = int(r.get("fonte") or 0)
        except (TypeError, ValueError):
            idx = 0
        src = sources[idx - 1] if 1 <= idx <= len(sources) else None
        # o código tem de estar na fonte citada; se não estiver, procura em qualquer fonte
        if src is None or not code_in_text(nref, src.get("texto", "")):
            src = next((s for s in sources if code_in_text(nref, s.get("texto", ""))), None)
        seen.add(nref)
        if src is None:
            # regra: nunca inventar códigos -> o que não está escrito numa fonte não é mostrado
            descartados += 1
            continue
        verificado = True
        duvida = _s(r.get("duvida"))

        link = src.get("url") if src else None
        if link and not url_allowed(link, allowed):
            link = None
        datasheet = _s(r.get("datasheet"))
        if datasheet and (not url_allowed(datasheet, allowed) or not src or
                          (datasheet not in src.get("pdfs", []) and datasheet not in src.get("texto", ""))):
            datasheet = None
        local = src.get("ref") if src and src.get("tipo") == "local" else None

        c = _confirmar(r, ref, nref, src, sources)
        provas, nome = ((src.get("texto", ""), local.get("descricao") or "") if local else _provas(nref, src, sources))
        e_este = bool(codigo) and (nref == ncod or (src.get("url") and any(sources[i] is src for i in da_loja)))
        zona = not local and not src.get("lista") and bool(src.get("medidas"))
        if zona:  # numa página, as medidas só no que é do produto (e aí também contradizem)
            provas = _provas(nref, {**src, "texto": src["medidas"]}, sources)[0]
        comp = comparar(pedido, nome or c["descricao"] or "", provas, c["marca"], pagina_do_produto=zona)
        estado = estado_do_produto(src.get("estado") or "", nome or c["descricao"] or "", provas if zona else "",
                                   pedido)
        # a página do produto leu-se se a fonte é ela (uma lista de resultados não é a página dele) ou se é da base
        decisao = decidir(codigo, e_este, nref in variantes, len(variantes), bool(da_loja) or looks_like_code(pedido),
                          comp, conf, ref, f"{nome or ''} {provas}", estado,
                          pagina_lida=bool(local) or not src.get("lista"))
        conf, porque = decisao["confianca"], decisao["duvida"]
        duvida = " ".join(x for x in (porque, duvida) if x) or None
        if c["retirado"]:
            duvida = " ".join(x for x in (f"Não confirmado na página, por isso retirado: {', '.join(c['retirado'])}.",
                                          duvida) if x)
        descricao, duvida = _com_estado(_one_line(c["descricao"]), duvida, estado)
        out.append({
            "pedido": pedido, "quantidade": quantidade, "referencia": ref,
            "marca": c["marca"],
            "fornecedor": (src or {}).get("fornecedor"),
            "descricao": descricao,
            "preco": c["preco"],
            "data": c["data"],
            "datasheet": datasheet or (local or {}).get("datasheet"),
            "link": link or (local or {}).get("link"),
            "confianca": conf, "duvida": _one_line(duvida, 300), "origem": (src or {}).get("tipo", "web"),
            "verificado": verificado, "motor": motor, "este": e_este,
        })
        com_processo(out[-1], comp, decisao)
    _empates(out, pedido)
    out = ordenar(out)

    if not out:
        if descartados:
            duvidas_nf.append("Nenhum código confirmado nas páginas consultadas.")
        out.append(not_found(pedido, quantidade, _one_line(" ".join(duvidas_nf), 240) or None, motor))
    return out


def candidate(pedido: str, quantidade, ref: str, marca, fornecedor: str, nome: str, link: str,
              datasheet=None, preco=None, score: float = 0.0, origem: str = "web", nota: str = "", estado: str = "",
              e_este: bool = False, texto: str = "", lida: bool = True) -> dict:
    """e_este: o código pedido é o deste produto (mesmo que seja o código da loja e não a referência). texto: o da página
    do produto, onde se confirmam as medidas que o nome não diz. lida: a página do produto abriu-se (False: só o nome da
    lista da loja; fica no máximo Falta confirmar, 4.2)."""
    return {"pedido": pedido, "quantidade": quantidade, "referencia": ref, "marca": marca,
            "fornecedor": fornecedor, "descricao": (nome or "")[:160] or None, "preco": preco,
            "data": today() if preco else None, "datasheet": datasheet, "link": link, "origem": origem,
            "verificado": True, "motor": None, "_score": score, "_nota": nota, "_estado": estado, "_este": e_este,
            "_texto": texto, "_lida": lida}


def rank_candidates(found: list[dict], pedido: str, max_alt: int = 3, rejected: set[str] | None = None,
                    prefixo: str = "Sem motor", fora: list[str] | None = None,
                    motivos: list[str] | None = None) -> list[dict]:
    """Tira repetidos e rejeitadas, dá o resultado de cada linha (decidir) e ordena (ordenar). Tira também o que não é
    do material pedido (tipos.mesmo_material: outro tipo, ou só um número igual) e o que diz o tipo e nada do que o
    pedido pede (7.6, linha_que_nao_se_mostra), menos o código pedido e os que o completam; fora: recebe as referências
    tiradas; motivos: "link: motivo" das tiradas pela 7.6. max_alt já não limita (5.6)."""
    from .descoberta_web import linha_que_nao_se_mostra  # aqui: descoberta_web importa este módulo
    from .dominios_web import host_of
    rejected = rejected or set()
    codigo = codigo_no_pedido(pedido)
    ncod = norm_ref(codigo or "")
    vistos: dict[str, int] = {}
    unicos: list[dict] = []
    for r in found:
        texto = r.pop("_texto", "") or ""
        r["_este"] = bool(codigo) and (r.get("_este", False) or norm_ref(r["referencia"]) == ncod)
        # o texto é só o da zona do produto (texto_produto, ou a zona da página do fabricante): também contradiz
        r["_comparacao"] = comparar(pedido, r["descricao"] or "", texto, marca=r["marca"], pagina_do_produto=True)
        r["_no_produto"] = f"{r['descricao'] or ''} {texto}"
        r["_pagina"] = r["_pagina_lida"] = texto  # (a zona do produto)
    for r in sorted(found, key=lambda r: -r["_score"]):  # a semelhança desempata a ordem final (ordenar)
        n = norm_ref(r["referencia"])
        pagina = r.pop("_pagina", "")
        if n in rejected or codigo_modelo(r["referencia"]) and not r["_este"]:  # um modelo nunca é uma referência
            continue
        completa = bool(ncod) and n != ncod and n.startswith(ncod)
        if not r["_este"] and not completa and not serve_para_o_modelo(pedido, f"{r['descricao'] or ''} {pagina}"):
            if fora is not None:  # 2.15: "Caixa Raspberry Pi5" e o produto não diz o Raspberry e o tipo (caixa, case)
                fora.append(r["referencia"])
            continue
        if not r["_este"] and not completa and not mesmo_material(pedido, r["descricao"] or "", pagina, r["marca"],
                                                                  so_tipo=bool(codigo)):
            if fora is not None:
                fora.append(r["referencia"])
            continue
        site = f"{(r.get('fornecedor') or '').removeprefix('Exa · ')} {host_of(r.get('link') or '')}"
        if not r["_este"] and not completa and (motivo := linha_que_nao_se_mostra(
                pedido, r["descricao"] or "", r["_comparacao"].medidas, site, r["marca"])):
            if fora is not None:
                fora.append(r["referencia"])
            if motivos is not None:
                motivos.append(f"{r.get('link') or r['referencia']}: {motivo}")
            continue
        if n in vistos:
            antes = unicos[vistos[n]]
            if antes.get("_estado") and not r.get("_estado"):  # a mesma referência, nova noutra loja: fica essa
                unicos[vistos[n]] = {**r, "_score": antes["_score"]}
            continue
        vistos[n] = len(unicos)
        unicos.append(r)
    out = []
    ha_este = any(r["_este"] for r in unicos)
    variantes = {norm_ref(r["referencia"]) for r in unicos if codigo and norm_ref(r["referencia"]).startswith(ncod)} if not ha_este else set()
    for r in unicos:
        score, nota, este, c = r.pop("_score"), r.pop("_nota", ""), r.pop("_este"), r.pop("_comparacao")
        no_produto, pagina, lida = r.pop("_no_produto", ""), r.pop("_pagina_lida", ""), r.pop("_lida", True)
        estado = estado_do_produto(r.pop("_estado", ""), r["descricao"] or "", pagina, pedido)
        # o resultado vem das características (decidir); a semelhança das palavras só ordena. Sem a página do produto
        # lida (só o nome da lista da loja), fica no máximo Falta confirmar (4.2)
        decisao = decidir(codigo, este, norm_ref(r["referencia"]) in variantes, len(variantes),
                          ha_este or looks_like_code(pedido), c, "", r["referencia"], no_produto, estado,
                          pagina_lida=lida or r.get("origem") == "local")
        r["confianca"], r["este"] = decisao["confianca"], este
        com_processo(r, c, decisao)
        r["duvida"] = " ".join(x for x in (decisao["duvida"], (
            f"{prefixo}: {nota or 'lido da página da loja'} (semelhança com o pedido {min(score, 1):.0%}). "
            "Confirme no link se é o material pedido.")) if x)
        r["descricao"], r["duvida"] = _com_estado(r["descricao"], r["duvida"], estado)
        out.append(r)
    _empates(out, pedido)
    return ordenar(out)

