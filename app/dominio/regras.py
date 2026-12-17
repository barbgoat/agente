"""Validação dos resultados do motor de IA, antes de aparecerem na tabela.

Aplica as regras independentemente do motor:
- links e datasheets só dos domínios permitidos e só se estiverem na fonte citada;
- código tem de estar escrito na fonte citada, senão o resultado não aparece;
- "exato" só quando o pedido traz o código e a referência é essa. De uma descrição, por melhor que seja, há quase sempre
  mais do que uma peça que a cumpre: fica "provável" se todas as medidas pedidas conferem, "a confirmar" se nenhuma
  contradiz mas falta confirmar alguma, ou "alternativa" se alguma for outra. "a confirmar" dá-o o código, não o motor;
- o código pedido fica "exato" mesmo que uma medida do pedido o contradiga, mas com um aviso bem visível;
- referências rejeitadas nunca reaparecem;
- no máximo N alternativas por material;
- preço, marca e medidas da descrição têm de estar na página (confirmacao.py);
- preço sempre com data da consulta (ou a data em que foi guardado, se vier da base local).
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from .caracteristicas import comparar, Comparacao, o_que_distingue
from .confirmacao import confirmar_descricao, confirmar_marca, confirmar_preco, sem_precos
from .modelos import A_CONFIRMAR, NAO_ENCONTRADO, ORDEM_CONFIANCAS, today
from .texto import codigo_modelo, codigo_no_pedido, looks_like_code, norm_ref
from .tipos import mesmo_material
from .dominios_web import url_allowed

CONFIANCAS = ("exato", "provável", "alternativa", NAO_ENCONTRADO)  # as que o motor pode propor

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
            proposta: str, ref: str | None = None, texto: str = "") -> dict:
    """A confiança de uma referência e porquê: {"confianca", "duvida", "alerta", "motivo"}. proposta: a que o motor ou a
    semelhança lhe dão; aqui só desce, ou passa a "exato" se for o código pedido.
    - "provável": todas as medidas pedidas conferem;
    - "a confirmar": nenhuma contradiz, mas falta confirmar pelo menos uma (diz qual na dúvida);
    - "alternativa": pelo menos uma é diferente;
    - "exato": o código pedido é o deste produto, com medidas por confirmar; se uma medida do pedido o contradisser,
      continua "exato", com um aviso (alerta): o código ou a medida do pedido pode estar errado.
    ref, texto: a referência encontrada e o que o produto diz (nome e página). Se o pedido traz um código e a referência é
    outra (codigo_trocado), fica no máximo "alternativa", e a dúvida mostra os dois códigos."""
    partes, alerta = [], None
    if c.diferentes and e_este:
        alerta = (f"Atenção: o código pedido é o deste produto, mas o pedido diz outra coisa ({'; '.join(c.diferentes)}). "
                  "O código ou a medida do pedido pode estar errado.")
        partes.append(alerta)
    elif c.diferentes:
        partes.append(f"Diferente do pedido: {'; '.join(c.diferentes)}.")
        if c.pode_servir:  # fonte com a tensão certa e mais corrente: continua alternativa, mas diz-se
            partes.append(c.pode_servir[0].upper() + c.pode_servir[1:] + ".")
    if c.em_falta and not e_este:
        partes.append(f"Por confirmar: {', '.join(c.em_falta)}.")
    if e_este:
        conf = "exato"
        motivo = "Exato: o código pedido é o deste produto."
    elif variante:  # completa o código pedido: o sufixo tem de ser confirmado, nunca passa de "a confirmar"
        conf = "alternativa" if n_variantes > 1 or c.diferentes else A_CONFIRMAR
        partes.insert(0, f"Pediu {codigo}, encontrei {ref or 'um código que começa assim'}; confirme o sufixo."
                      + (" Há mais do que um código que começa assim." if n_variantes > 1 else ""))
        motivo = (f"O código {codigo} do pedido não está completo"
                  + ("; há mais do que um que começa assim." if n_variantes > 1 else
                     "; este é o único que começa assim, mas o sufixo tem de ser confirmado."))
    elif so_codigo:
        conf = "alternativa"
        partes.insert(0, f"Não é o código pedido ({codigo}).")
        motivo = f"Alternativa: não é o código pedido ({codigo})."
    else:
        conf = "alternativa" if c.diferentes else "provável" if proposta == "exato" else proposta
        motivo = ("Alternativa: o pedido é vago ou o produto é pouco parecido com ele." if conf == "alternativa"
                  else "A confirmar: o pedido não diz características que se possam comparar com o produto (medidas, "
                       "tipo, saída...); confirme no link se é o material pedido." if conf == A_CONFIRMAR
                  else "Provável: corresponde à descrição do pedido.")
    if c.diferentes and not e_este:
        motivo = f"Alternativa: pelo menos uma medida é diferente ({'; '.join(c.diferentes)})."
    elif conf == A_CONFIRMAR and variante and c.em_falta:
        motivo += f" Por confirmar também: {', '.join(c.em_falta)}."
    elif conf == "provável" and c.em_falta:
        conf = A_CONFIRMAR
        motivo = (f"A confirmar: nenhuma medida contradiz o pedido, mas falta confirmar {', '.join(c.em_falta)} "
                  "(não está no nome nem na página do produto).")
    elif conf == "provável":
        motivo += " Todas as medidas pedidas conferem." if c.medidas else " O pedido não diz medidas para comparar."
    elif e_este and c.em_falta:
        motivo += f" Por confirmar: {', '.join(c.em_falta)}."
    if not e_este and not variante and codigo_trocado(codigo, ref, texto):
        conf = "alternativa"
        partes = [p for p in partes if not p.startswith("Não é o código pedido")]
        partes.insert(0, f"Pediu {codigo}, encontrei {ref}; confirme o código.")
        motivo = f"Alternativa: o código encontrado ({ref}) não é o pedido ({codigo})."
    if alerta:
        motivo += " " + alerta
    if c.nota:  # bobina AC ou DC sem o pedido o dizer: só se avisa, a confiança fica
        partes.append(c.nota + ".")
    return {"confianca": conf, "duvida": " ".join(partes) or None, "alerta": alerta, "motivo": motivo}


def varios_servem(pedido: str, produtos: list[tuple[str, str | None]]) -> str:
    """Vários produtos conferem em tudo o que o pedido diz ("fonte 24V 5A"): nenhum é mais provável do que os outros.
    produtos: (nome, marca) de cada um. Diz quantos são e o que os distingue (o_que_distingue)."""
    d = o_que_distingue(pedido, produtos)
    return (f"{len(produtos)} produtos servem; indique mais características"
            + (f" (distinguem-se por: {', '.join(d)})." if d else " (pelo nome não se vê o que os distingue: veja os links)."))


def _empatado(decisao: dict, empate: str) -> dict:
    """Um dos produtos que conferem em tudo, quando há mais do que um: "a confirmar", com o empate na dúvida."""
    return {**decisao, "confianca": A_CONFIRMAR, "duvida": " ".join(x for x in (empate, decisao["duvida"]) if x),
            "motivo": f"A confirmar: todas as medidas pedidas conferem, mas {empate[0].lower()}{empate[1:]}"}


def com_processo(r: dict, c: Comparacao, decisao: dict) -> dict:
    """Junta à linha o que explica o resultado: cada medida (pedido, encontrado, estado), o aviso e porque ficou com esta
    confiança. Tudo em listas e textos, para ir para JSON com a comparação."""
    r["medidas"] = [list(m) for m in c.medidas]
    r["porque"] = decisao["motivo"]
    if decisao["alerta"]:
        r["alerta"] = decisao["alerta"]
    return r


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
    """
    raw: resultados do motor (com "fonte" = índice 1..N em `sources`).
    sources: [{"tipo": "web"|"local", "url", "fornecedor", "texto", "pdfs", "ref": dict|None,
               "lista": é uma lista de resultados?, "nome": título da página}]
    """
    out: list[dict] = []
    seen: set[str] = set()
    n_alt = 0
    main_taken = False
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
        decisao = decidir(codigo, e_este, nref in variantes, len(variantes), bool(da_loja) or looks_like_code(pedido),
                          comp, conf, ref, f"{nome or ''} {provas}")
        conf, porque = decisao["confianca"], decisao["duvida"]
        duvida = " ".join(x for x in (porque, duvida) if x) or None
        if conf == "alternativa" or main_taken:  # só um resultado principal; os restantes são alternativas
            if n_alt >= max_alt:
                continue
            if conf != "alternativa":
                decisao = {**decisao, "motivo": "Alternativa: já há um resultado principal para este pedido. "
                           + decisao["motivo"]}
            conf, n_alt = "alternativa", n_alt + 1
        else:
            main_taken = True
        if c["retirado"]:
            duvida = " ".join(x for x in (f"Não confirmado na página, por isso retirado: {', '.join(c['retirado'])}.",
                                          duvida) if x)
        descricao, duvida = _com_estado(_one_line(c["descricao"]), duvida, src.get("estado") or "")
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
            "verificado": verificado, "motor": motor,
        })
        com_processo(out[-1], comp, decisao)
        out[-1]["_ordem"] = (len(comp.diferentes), not comp.pode_servir)
        out[-1]["_serve"] = decisao  # "provável" antes de passar a alternativa: confere em tudo
    # vários produtos conferem em tudo: nenhum é "provável", ficam todos "a confirmar" com o que os distingue
    servem = [r for r in out if r["_serve"]["confianca"] == "provável"]
    empate = varios_servem(pedido, [(r["descricao"] or "", r["marca"]) for r in servem]) if len(servem) > 1 else ""
    for r in out:
        decisao = r.pop("_serve")
        if empate and any(r is s for s in servem):
            decisao = _empatado(decisao, empate)
            r["confianca"], r["porque"] = A_CONFIRMAR, decisao["motivo"]
            r["duvida"] = _one_line(" ".join(x for x in (empate, r["duvida"]) if x), 300)
    # o resultado principal primeiro; nas alternativas, primeiro as que têm menos características diferentes e, entre
    # essas, as que podem servir (fonte com mais corrente)
    out.sort(key=lambda r: (_ORDEM[r["confianca"]], r.pop("_ordem")))

    if not out:
        if descartados:
            duvidas_nf.append("Nenhum código confirmado nas páginas consultadas.")
        out.append(not_found(pedido, quantidade, _one_line(" ".join(duvidas_nf), 240) or None, motor))
    return out


def candidate(pedido: str, quantidade, ref: str, marca, fornecedor: str, nome: str, link: str,
              datasheet=None, preco=None, score: float = 0.0, origem: str = "web", nota: str = "", estado: str = "",
              e_este: bool = False, texto: str = "") -> dict:
    """e_este: o código pedido é o deste produto (mesmo que seja o código da loja e não a referência). texto: o da página
    do produto, onde se confirmam as medidas que o nome não diz."""
    return {"pedido": pedido, "quantidade": quantidade, "referencia": ref, "marca": marca,
            "fornecedor": fornecedor, "descricao": (nome or "")[:160] or None, "preco": preco,
            "data": today() if preco else None, "datasheet": datasheet, "link": link, "origem": origem,
            "verificado": True, "motor": None, "_score": score, "_nota": nota, "_estado": estado, "_este": e_este,
            "_texto": texto}


def rank_candidates(found: list[dict], pedido: str, max_alt: int = 3, rejected: set[str] | None = None,
                    prefixo: str = "Sem motor", fora: list[str] | None = None) -> list[dict]:
    """Ordena (o código pedido, depois o que não contradiz o pedido, depois a semelhança), tira repetidos e rejeitadas, e dá
    a confiança (nunca "exato" por descrição). Tira também o que não é do material pedido (tipos.mesmo_material: outro
    tipo, ou só um número igual), menos o código pedido e os que o completam; fora: recebe as referências tiradas."""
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
        r["_pagina"] = texto
    def diferenca(c: Comparacao) -> tuple:
        """Menos características diferentes primeiro; com as mesmas, as que podem servir (fonte com mais corrente) e as
        que têm menos por confirmar, primeiro do pedido inicial (as respostas às perguntas só afinam). A semelhança das
        palavras só desempata."""
        return len(c.diferentes), bool(c.diferentes) and not c.pode_servir, len(c.obrigatorias), len(c.em_falta)
    for r in sorted(found, key=lambda r: (not r["_este"], diferenca(r["_comparacao"]), -r["_score"])):
        n = norm_ref(r["referencia"])
        pagina = r.pop("_pagina", "")
        if n in rejected or codigo_modelo(r["referencia"]) and not r["_este"]:  # um modelo nunca é uma referência
            continue
        completa = bool(ncod) and n != ncod and n.startswith(ncod)
        if not r["_este"] and not completa and not mesmo_material(pedido, r["descricao"] or "", pagina, r["marca"],
                                                                  so_tipo=bool(codigo)):
            if fora is not None:
                fora.append(r["referencia"])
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

    def decisao_de(r: dict) -> dict:
        # o nível vem das características (decidir): todas conferem, "provável"; alguma por confirmar, "a confirmar";
        # alguma diferente, "alternativa". A semelhança das palavras só ordena. Um pedido sem nada que se compare (só o
        # nome do material, ou só a marca) fica "a confirmar"
        c = r["_comparacao"]
        proposta = "provável" if any(m[0] != "marca" for m in c.medidas) else A_CONFIRMAR
        return decidir(codigo, r["_este"], norm_ref(r["referencia"]) in variantes, len(variantes),
                       ha_este or looks_like_code(pedido), c, proposta, r["referencia"], r["_no_produto"])
    decisoes = [decisao_de(r) for r in unicos]
    # vários produtos conferem em tudo ("fonte 24V 5A"): nenhum é "provável"; ficam todos "a confirmar", com quantos são
    # e o que os distingue. Os que conferem vêm primeiro (a ordem acima)
    servem = [i for i, d in enumerate(decisoes) if d["confianca"] == "provável"]
    empate = varios_servem(pedido, [(unicos[i]["descricao"] or "", unicos[i]["marca"]) for i in servem]) \
        if len(servem) > 1 else ""
    for i, r in enumerate(unicos[: 1 + max_alt]):
        score, nota, este, c = r.pop("_score"), r.pop("_nota", ""), r.pop("_este"), r.pop("_comparacao")
        r.pop("_no_produto", "")
        decisao = _empatado(decisoes[i], empate) if empate and i in servem else decisoes[i]
        conf, porque = decisao["confianca"], decisao["duvida"]
        empatado = bool(empate) and i in servem
        if i and conf != "alternativa" and not empatado:
            decisao = {**decisao, "motivo": "Alternativa: já há um resultado principal para este pedido. " + decisao["motivo"]}
        r["confianca"] = conf if i == 0 or empatado else "alternativa"
        com_processo(r, c, decisao)
        r["duvida"] = " ".join(x for x in (porque, (
            f"{prefixo}: {nota or 'lido da página da loja'} (semelhança com o pedido {min(score, 1):.0%}). "
            "Confirme no link se é o material pedido.")) if x)
        r["descricao"], r["duvida"] = _com_estado(r["descricao"], r["duvida"], r.pop("_estado", ""))
        out.append(r)
    return out
