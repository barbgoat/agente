"""Validação dos resultados do motor de IA, antes de aparecerem na tabela.

Aplica as regras independentemente do motor:
- links e datasheets só dos domínios permitidos e só se estiverem na fonte citada;
- código tem de estar escrito na fonte citada, senão o resultado não aparece;
- "exato" só quando o pedido traz o código e a referência é essa. De uma descrição, por melhor que seja, há quase sempre
  mais do que uma peça que a cumpre: fica "provável", ou "alternativa" se alguma característica for outra;
- referências rejeitadas nunca reaparecem;
- no máximo N alternativas por material;
- preço, marca e medidas da descrição têm de estar na página (confirmacao.py);
- preço sempre com data da consulta (ou a data em que foi guardado, se vier da base local).
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from .caracteristicas import comparar, Comparacao
from .confirmacao import confirmar_descricao, confirmar_marca, confirmar_preco, sem_precos
from .modelos import NAO_ENCONTRADO, today
from .texto import codigo_no_pedido, looks_like_code, norm_ref, terms
from .dominios_web import url_allowed

CONFIANCAS = ("exato", "provável", "alternativa", NAO_ENCONTRADO)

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


def _confianca(codigo: str | None, e_este: bool, variante: bool, n_variantes: int, so_codigo: bool, c: Comparacao,
               proposta: str) -> tuple[str, str | None]:
    """(confiança, porquê) de uma referência. proposta: a que o motor ou a semelhança lhe dão; aqui só desce, ou passa a
    "exato" se for o código pedido."""
    partes = []
    if c.diferentes:
        partes.append(f"Diferente do pedido: {'; '.join(c.diferentes)}.")
    if c.em_falta and not e_este:
        partes.append(f"Por confirmar: {', '.join(c.em_falta)}.")
    if e_este:
        conf = "provável" if c.diferentes else "exato"
    elif variante:
        conf = "alternativa" if n_variantes > 1 or c.diferentes else "provável"
        partes.insert(0, f"O código {codigo} não está completo" + (": há mais do que um que começa assim." if n_variantes > 1 else "."))
    elif so_codigo:
        conf = "alternativa"
        partes.insert(0, f"Não é o código pedido ({codigo}).")
    else:
        conf = "alternativa" if c.diferentes else "provável" if proposta == "exato" else proposta
    return conf, " ".join(partes) or None


_ORDEM = {c: i for i, c in enumerate(CONFIANCAS)}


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
        conf, porque = _confianca(codigo, e_este, nref in variantes, len(variantes), bool(da_loja) or looks_like_code(pedido),
                                  comparar(pedido, nome or c["descricao"] or "", provas, c["marca"]), conf)
        duvida = " ".join(x for x in (porque, duvida) if x) or None
        if conf == "alternativa" or main_taken:  # só um resultado principal; os restantes são alternativas
            if n_alt >= max_alt:
                continue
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
    out.sort(key=lambda r: _ORDEM[r["confianca"]])  # o resultado principal primeiro

    if not out:
        if descartados:
            duvidas_nf.append("Nenhum código confirmado nas páginas consultadas.")
        out.append(not_found(pedido, quantidade, _one_line(" ".join(duvidas_nf), 240) or None, motor))
    return out


def candidate(pedido: str, quantidade, ref: str, marca, fornecedor: str, nome: str, link: str,
              datasheet=None, preco=None, score: float = 0.0, origem: str = "web", nota: str = "", estado: str = "",
              e_este: bool = False) -> dict:
    """e_este: o código pedido é o deste produto (mesmo que seja o código da loja e não a referência)."""
    return {"pedido": pedido, "quantidade": quantidade, "referencia": ref, "marca": marca,
            "fornecedor": fornecedor, "descricao": (nome or "")[:160] or None, "preco": preco,
            "data": today() if preco else None, "datasheet": datasheet, "link": link, "origem": origem,
            "verificado": True, "motor": None, "_score": score, "_nota": nota, "_estado": estado, "_este": e_este}


def rank_candidates(found: list[dict], pedido: str, max_alt: int = 3, rejected: set[str] | None = None) -> list[dict]:
    """Ordena (o código pedido, depois o que não contradiz o pedido, depois a semelhança), tira repetidos e rejeitadas, e dá
    a confiança (nunca "exato" por descrição)."""
    rejected = rejected or set()
    codigo = codigo_no_pedido(pedido)
    ncod = norm_ref(codigo or "")
    vistos: dict[str, int] = {}
    unicos: list[dict] = []
    for r in found:
        r["_este"] = bool(codigo) and (r.get("_este", False) or norm_ref(r["referencia"]) == ncod)
        r["_comparacao"] = comparar(pedido, r["descricao"] or "", marca=r["marca"])
    for r in sorted(found, key=lambda r: (not r["_este"], bool(r["_comparacao"].diferentes), -r["_score"])):
        n = norm_ref(r["referencia"])
        if n in rejected:
            continue
        if n in vistos:
            antes = unicos[vistos[n]]
            if antes.get("_estado") and not r.get("_estado"):  # a mesma referência, nova noutra loja: fica essa
                unicos[vistos[n]] = {**r, "_score": antes["_score"]}
            continue
        vistos[n] = len(unicos)
        unicos.append(r)
    out = []
    n_termos = len(terms(pedido))
    ha_este = any(r["_este"] for r in unicos)
    variantes = {norm_ref(r["referencia"]) for r in unicos if codigo and norm_ref(r["referencia"]).startswith(ncod)} if not ha_este else set()
    for i, r in enumerate(unicos[: 1 + max_alt]):
        score, nota, este, c = r.pop("_score"), r.pop("_nota", ""), r.pop("_este"), r.pop("_comparacao")
        # uma palavra só ("válvula") é vaga demais para ter uma resposta provável
        proposta = "provável" if score >= 0.75 and n_termos >= 2 else "alternativa"
        conf, porque = _confianca(codigo, este, norm_ref(r["referencia"]) in variantes, len(variantes),
                                  ha_este or looks_like_code(pedido), c, proposta)
        r["confianca"] = conf if i == 0 else "alternativa"
        r["duvida"] = " ".join(x for x in (porque, (
            f"Sem motor: {nota or 'lido da página da loja'} (semelhança com o pedido {min(score, 1):.0%}). "
            "Confirme no link se é o material pedido.")) if x)
        r["descricao"], r["duvida"] = _com_estado(r["descricao"], r["duvida"], r.pop("_estado", ""))
        out.append(r)
    return out
