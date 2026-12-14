"""Validação dos resultados do motor de IA, antes de aparecerem na tabela.

Aplica as regras independentemente do motor:
- links e datasheets só dos domínios permitidos e só se estiverem na fonte citada;
- código tem de estar escrito na fonte citada (senão: marcado "não confirmado", nunca "exato");
- referências rejeitadas nunca reaparecem;
- no máximo N alternativas por material;
- preço, marca e medidas da descrição têm de estar na página (confirmacao.py);
- preço sempre com data da consulta (ou a data em que foi guardado, se vier da base local).
"""
from __future__ import annotations

import re

from .confirmacao import confirmar_descricao, confirmar_marca, confirmar_preco, sem_precos
from .modelos import NAO_ENCONTRADO, today
from .texto import norm_ref, terms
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

        if conf == "alternativa":
            if n_alt >= max_alt:
                continue
            n_alt += 1
        else:
            if main_taken:  # só um resultado principal; os restantes passam a alternativas
                if n_alt >= max_alt:
                    continue
                conf, n_alt = "alternativa", n_alt + 1
            main_taken = True

        c = _confirmar(r, ref, nref, src, sources)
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
            "confianca": conf, "duvida": _one_line(duvida, 240), "origem": (src or {}).get("tipo", "web"),
            "verificado": verificado, "motor": motor,
        })

    if not out:
        if descartados:
            duvidas_nf.append("Nenhum código confirmado nas páginas consultadas.")
        out.append(not_found(pedido, quantidade, _one_line(" ".join(duvidas_nf), 240) or None, motor))
    return out


def candidate(pedido: str, quantidade, ref: str, marca, fornecedor: str, nome: str, link: str,
              datasheet=None, preco=None, score: float = 0.0, origem: str = "web", nota: str = "", estado: str = "") -> dict:
    return {"pedido": pedido, "quantidade": quantidade, "referencia": ref, "marca": marca,
            "fornecedor": fornecedor, "descricao": (nome or "")[:160] or None, "preco": preco,
            "data": today() if preco else None, "datasheet": datasheet, "link": link, "origem": origem,
            "verificado": True, "motor": None, "_score": score, "_nota": nota, "_estado": estado}


def rank_candidates(found: list[dict], pedido: str, max_alt: int = 3, rejected: set[str] | None = None) -> list[dict]:
    """Ordena por semelhança, tira repetidos e rejeitadas, e dá a confiança (nunca "exato" por descrição)."""
    rejected = rejected or set()
    vistos: dict[str, int] = {}
    unicos: list[dict] = []
    for r in sorted(found, key=lambda r: -r["_score"]):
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
    for i, r in enumerate(unicos[: 1 + max_alt]):
        score, nota = r.pop("_score"), r.pop("_nota", "")
        if i == 0 and score > 1.0:
            conf = "exato"  # o pedido trazia exatamente este código
        elif i == 0 and score >= 0.75 and n_termos >= 2:  # uma palavra só ("válvula") é vaga demais
            conf = "provável"
        else:
            conf = "alternativa"
        r["confianca"] = conf
        r["duvida"] = (f"Sem motor: {nota or 'lido da página da loja'} (semelhança com o pedido "
                       f"{min(score, 1):.0%}). Confirme no link se é o material pedido.")
        r["descricao"], r["duvida"] = _com_estado(r["descricao"], r["duvida"], r.pop("_estado", ""))
        out.append(r)
    return out
