"""Confirmar na ficha técnica (PDF) as medidas que ficaram "Por confirmar".

A ficha só confirma: o que ela diz nunca põe uma medida em "Não confere". Se disser outro valor, a medida fica "Por
confirmar" com "a ficha indica X" à vista, e o resultado não pode ser Igual (3.23).

Regras (todas têm de se cumprir, senão a medida fica como estava):
- a referência exata do produto tem de estar escrita na ficha;
- uma ficha com vários modelos não serve (não se sabe de qual é cada valor);
- cada valor vem de uma linha com um único rótulo e um único valor dessa grandeza ("Tensão de saída 24 V"; nas fichas
  Siemens o rótulo está na linha de cima e o valor numa linha com "●"). Um valor sem rótulo nunca confirma nada;
- num contactor, a tensão pedida só se confirma na linha da tensão de comando, nunca nas da tensão de serviço (AC-3,
  da potência) nem nas dos contactos auxiliares; se o pedido disser AC ou DC, a linha também tem de o dizer;
- o poder de corte mostra a tensão a que se aplica; com vários valores e sem a tensão no pedido, fica por confirmar;
- num diferencial, um poder de corte pedido sem rótulo pode confirmar-se com o Inc (mostra-se "Inc").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .caracteristicas import (_F, _FAMILIA, _N, _ROTULO_CHAVE, _TOL, _tol_psi, _UN_CHAVE, _UNIDADES, _contexto, _dentro,
                              _escrever, _escrito, _mostrar, _n, _num, caracteristicas, CONFERE, e_contactor,
                              MUDA, nome_da_medida, NAO_CONFERE, nota_bobina, POR_CONFIRMAR)
from .modelos import FALTA_CONFIRMAR, IGUAL, MUITO_PARECIDO
from .regras import code_in_text
from .texto import norm_ref, sem_acentos

MIN_TEXTO = 50     # menos do que isto em todas as páginas: a ficha é uma imagem (não se faz OCR)
MAX_EXCERTO = 160

# rótulos escritos como símbolo (com maiúsculas, no texto original). "ldn": a Hager escreve IΔn assim
_SIMBOLO = re.compile(r"(?<![A-Za-z0-9])\[?(IΔn|I∆n|Idn|ldn|Icu|Icn|Ics|Icw|Inc|Idm|Imax|Iimp|In|Ie|Ue|Un|Uimp|Ui|Up|Uc)"
                      r"\]?(?![A-Za-z0-9])")
_DO_SIMBOLO = {"IΔn": "mA", "I∆n": "mA", "Idn": "mA", "ldn": "mA", "Icu": "Icu", "Icn": "Icn", "Inc": "Inc",
               "Imax": "Imax", "Iimp": "Iimp", "In": "A", "Ie": "A", "Ue": "V", "Un": "V", "Ui": "Ui", "Uimp": "Uimp",
               "Ics": "_I", "Icw": "_I", "Idm": "_I", "Up": "_U", "Uc": "_U"}  # "_": reconhecido e posto de parte
# rótulos escritos por extenso (sem acentos, em minúsculas). A ordem não conta: conta quantos há
_PALAVRAS = tuple((k, re.compile(p)) for k, p in (
    ("Inc", r"curto-?circuito condicional"),
    ("A", r"corrente nominal(?! de (?:descarga|curto))|intensidade nominal|corrente estipulada|\bcalibre\b"
          r"|corrente de saida"),
    ("mA", r"sensibilidade|corrente (?:de funcionamento )?(?:diferencial|residual)"),
    ("_I", r"poder de corte de servico|\bpdc de servico|capacidade de rutura e de abertura"),
    ("kA", r"poder de corte(?! de servico)|\bpdc\b(?! de servico)|capacidade de (?:interrupcao|corte)"),
    ("Imax", r"corrente maxima de descarga|maximum discharge current"),
    ("In descarga", r"corrente nominal de descarga|nominal discharge current"),
    ("Iimp", r"corrente de impulso|impulse current"),
    ("Vcomando", r"tensao (?:de alimentacao )?de comando|tensao (?:nominal )?da bobina|tensao de control[oe]"),
    ("Ui", r"tensao (?:nominal )?de isolamento"),
    ("Uimp", r"tensao (?:nominal )?de (?:resistencia a )?impulsos?"),
    ("V", r"tensao (?:nominal )?de (?:funcionamento|servico|emprego)"
          r"|tensao nominal(?! de (?:isolamento|resistencia|impulso))|tensao de saida"),
    ("_U", r"tensao maxima|nivel de protecao|protection level"),
    ("_", r"auxiliar"),  # contactos auxiliares: nenhuma medida se confirma nessas linhas
    ("W", r"potencia (?:nominal|de saida|util)"),
    ("bar", r"\bpressao"),
))
_FAM = {"A": "I", "mA": "I", "kA": "I", "Icu": "I", "Icn": "I", "Inc": "I", "Imax": "I", "Iimp": "I", "In descarga": "I",
        "_I": "I", "V": "U", "Vcomando": "U", "Ui": "U", "Uimp": "U", "_U": "U", "W": "P", "bar": "p", "_": "*"}
_ESPECIFICOS = ("Icu", "Icn", "Inc")  # "capacidade de interrupção (Icn)": o rótulo genérico dá lugar ao específico
_VALOR = re.compile(rf"(?<![\w.,])({_N})\s*(?:(-|\.\.+|a)\s*({_N})\s*)?(ma|ka|a|kv|v|kw|w|bar|mpa|kpa|psi)(?![a-z0-9])")
_AC = re.compile(r"(?<![a-z])(?:ca|ac|c\.a\.?)(?![a-z])")
_DC = re.compile(r"(?<![a-z])(?:cc|dc|c\.c\.?)(?![a-z])")
_CODIGO = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]{3,}[A-Za-z0-9]")


@dataclass(frozen=True)
class _Linha:
    """Um valor aceite: a grandeza do rótulo, o valor na unidade dela e de onde veio."""
    pagina: int
    excerto: str
    chave: str                           # "V", "Vcomando", "kA", "Icn", "Inc", "mA"...
    valor: tuple[float, float]
    tensao: tuple[float, float] | None   # num poder de corte: a tensão a que se aplica (V)
    corrente: str | None                 # "AC" ou "DC", se a linha (ou o título dela) o disser


@dataclass
class Achado:
    estado: str             # CONFERE, ou POR_CONFIRMAR se a ficha disser outro valor
    encontrado: str         # o valor, a página e o excerto
    indica: str = ""        # o que a ficha diz, quando é outro valor
    varios: bool = False    # o poder de corte tem vários valores conforme a tensão, e o pedido não diz a tensão


@dataclass
class NaFicha:
    """O que a ficha confirmou: {(nome da medida, pedido como se mostra): Achado}, e o aviso se não se pôde usar."""
    achados: dict = field(default_factory=dict)
    aviso: str = ""
    nota: str = ""   # contactor: "Bobina 24 V AC; o pedido não indica AC ou DC" (só informa)


def _unidade(chave: str) -> str:
    return "V" if chave == "Vcomando" else _UN_CHAVE.get(chave) or chave


def _rotulos(original: str, t: str, spd: bool) -> set[str]:
    out = set()
    for m in _SIMBOLO.finditer(original):
        k = _DO_SIMBOLO[m[1]]
        out.add("In descarga" if k == "A" and m[1] == "In" and spd else k)
    out |= {k for k, p in _PALAVRAS if p.search(t)}
    return out


def _linhas(paginas: list[str], spd: bool) -> list[_Linha]:
    """Os valores com rótulo de todas as páginas. Uma linha com "●" herda o título da linha de cima; uma com "—", também
    o da linha "●" de cima (como nas fichas Siemens)."""
    out = []
    for n, pagina in enumerate(paginas, 1):
        titulo = subtitulo = ""
        for linha in pagina.splitlines():
            s = linha.strip()
            if not s:
                continue
            if s[0] in "●•":
                cabeca, subtitulo = titulo, s
            elif s[0] in "—–":
                cabeca = f"{titulo} {subtitulo}".strip()
            else:
                cabeca, titulo, subtitulo = "", s, ""
            original = f"{cabeca} {s}".strip()
            t = sem_acentos(original)
            valores = [(_UNIDADES[m[4]], m) for m in _VALOR.finditer(sem_acentos(s))]
            if not valores:
                continue
            rotulos = _rotulos(original, t, spd)
            corrente = "AC" if _AC.search(t) else "DC" if _DC.search(t) else None
            for fam in {_FAMILIA[u] for u, _ in valores}:
                deste = [(u, m) for u, m in valores if _FAMILIA[u] == fam]
                rot = {k for k in rotulos if _FAM[k] in (fam, "*")}
                if rot & set(_ESPECIFICOS):
                    rot.discard("kA")
                if len(deste) != 1 or len(rot) != 1 or next(iter(rot)).startswith("_"):
                    continue  # sem rótulo, mais do que um rótulo ou mais do que um valor: não se sabe
                chave = rot.pop()
                u, m = deste[0]
                f = _F[u] / _F[_unidade(chave)]
                a, b = _num(m[1]), _num(m[3]) if m[3] else None
                valor = (a * f, b * f) if b is not None and a <= b else (a * f, a * f)
                tensao = None
                if fam == "I":
                    tv = next((m2 for u2, m2 in valores if _FAMILIA[u2] == "U"), None)
                    if tv is not None:
                        x = _num(tv[1]) * _F[_UNIDADES[tv[4]]]
                        tensao = (x, x)
                excerto = " ".join(original.split())
                if len(excerto) > MAX_EXCERTO:
                    excerto = "…" + excerto[-(MAX_EXCERTO - 1):]
                out.append(_Linha(n, excerto, chave, valor, tensao, corrente))
    return out


def _outros_modelos(nref: str, texto: str) -> list[str]:
    """Outros códigos da mesma família que o da referência (mesmo início, tamanho parecido): a ficha é de vários."""
    out = []
    for tok in _CODIGO.findall(texto):
        n = norm_ref(tok)
        if (len(n) >= 5 and n != nref and n[:3] == nref[:3] and abs(len(n) - len(nref)) <= 3 and n not in nref
                and nref not in n and re.search(r"\d", n) and re.search(r"[A-Z]", n) and tok not in out):
            out.append(tok)
    return out


def _serve(tipo: str, chave: str, dif: bool, contactor: bool) -> bool:
    """A linha (com este rótulo) pode confirmar o que se pede deste tipo? Num contactor, a tensão só na linha da tensão
    de comando: as de serviço (AC-3, da potência) e as dos contactos auxiliares não contam."""
    if tipo == "kA":
        return chave in ("kA", "Icu", "Icn") or (dif and chave == "Inc")
    if tipo == "V":
        return chave == "Vcomando" if contactor else chave in ("V", "Vcomando")
    return tipo == chave


def _valor(tipo: str, ln: _Linha, un: str | None) -> str:
    txt = _escrever(ln.chave if ln.chave in _UN_CHAVE else tipo, ln.valor, un)
    if ln.chave != tipo and ln.chave in _ROTULO_CHAVE:
        txt += f" ({_ROTULO_CHAVE[ln.chave]})"
    if ln.chave == "Vcomando":
        txt += f" {ln.corrente}, tensão de comando" if ln.corrente else ", tensão de comando"
    if ln.tensao is not None:
        txt += f" a {_n(ln.tensao[0])} V"
    return txt


def _onde(ln: _Linha) -> str:
    return f"ficha técnica, pág. {ln.pagina}: «{ln.excerto}»"


def _indica(tipo: str, linhas: list[_Linha], un: str | None) -> Achado:
    vistos = list(dict.fromkeys(_valor(tipo, ln, un) for ln in linhas))
    indica = "; ".join(vistos)
    onde = _onde(linhas[0]) if len(linhas) == 1 else f"ficha técnica, pág. {linhas[0].pagina}"
    return Achado(POR_CONFIRMAR, f"a ficha indica {indica} ({onde})", indica)


def confirmar_na_ficha(pedido: str, produto: str, referencia: str | None, paginas: list[str]) -> NaFicha:
    """O que a ficha técnica (o texto de cada página) confirma das medidas do pedido. produto: o nome dele."""
    texto = "\n".join(paginas)
    if len(texto.strip()) < MIN_TEXTO:
        return NaFicha(aviso="A ficha técnica é só imagem (sem texto): não foi lida.")
    nref = norm_ref(referencia or "")
    if not nref or not code_in_text(nref, texto):
        return NaFicha(aviso=f"A ficha técnica não tem escrita a referência {referencia or ''}: não se usou.".replace(
            "referência :", "referência:"))
    outros = _outros_modelos(nref, texto)
    if outros:
        return NaFicha(aviso=f"A ficha técnica tem vários modelos ({', '.join(outros[:3])}): não se usou.")
    ctx = _contexto(pedido) | _contexto(produto)
    dif, contactor = "dif" in ctx, e_contactor(pedido, produto)  # só os contactores têm bobina
    quer = caracteristicas(pedido, ctx)
    linhas = _linhas(paginas, "spd" in ctx)
    pedidas_v = quer.get("V", set())
    pedida_ac = quer.get("corrente", set())
    psi = any(e[0] == "bar" and e[2] == "psi" for e in quer.get("_escrito", ()))
    out = NaFicha()
    for tipo, valores in quer.items():
        if tipo.startswith("_") or (tipo not in _UN_CHAVE and tipo != "corrente") or tipo == "descarga":
            continue
        if tipo == "corrente":  # AC/DC: só na linha da tensão de comando de um contactor
            if not contactor:
                continue
            comando = [ln for ln in linhas if ln.chave == "Vcomando" and ln.corrente
                       and (not pedidas_v or any(_dentro(q, ln.valor) for q in pedidas_v))]
            for q in valores:
                if not comando:
                    continue
                certa = next((ln for ln in comando if ln.corrente == q), None)
                chave = (nome_da_medida(tipo), q)
                out.achados[chave] = (Achado(CONFERE, f"{q} ({_onde(certa)})") if certa else
                                      _indica("V", comando, "V"))
            continue
        tol = _tol_psi() if tipo == "bar" and psi else _TOL
        un = next((u for u in (_escrito(quer, tipo, v)[0] for v in valores) if u), None)
        cands = [ln for ln in linhas if _serve(tipo, ln.chave, dif, contactor)]
        if not cands:
            continue
        for q in valores:
            chave = (nome_da_medida(tipo), _mostrar(tipo, q, quer))
            usar = cands
            if tipo in ("kA", "Icu", "Icn"):  # o poder de corte depende da tensão
                if pedidas_v:
                    usar = [ln for ln in cands if ln.tensao and any(_dentro(ln.tensao, v) for v in pedidas_v)]
                    if not usar:
                        continue
                if len({ln.valor for ln in usar}) > 1:
                    a = _indica(tipo, usar, un)
                    if any(_dentro(q, ln.valor) for ln in usar):  # o valor pedido também lá está: falta a tensão
                        a = Achado(POR_CONFIRMAR, f"a ficha tem vários valores conforme a tensão: {a.indica} "
                                                  f"(ficha técnica, pág. {usar[0].pagina})", a.indica, varios=True)
                    out.achados[chave] = a
                    continue
            certas = [ln for ln in usar if _dentro(q, ln.valor, tol)]
            if tipo == "V" and pedida_ac and contactor:  # a linha de comando tem de dizer o mesmo AC/DC
                certas = [ln for ln in certas if ln.chave != "Vcomando" or ln.corrente in pedida_ac]
            if certas:
                out.achados[chave] = Achado(CONFERE, f"{_valor(tipo, certas[0], un)} ({_onde(certas[0])})")
                if certas[0].chave == "Vcomando" and certas[0].corrente and not pedida_ac and contactor:
                    out.nota = nota_bobina([chave[1]], certas[0].corrente)
            else:
                out.achados[chave] = _indica(tipo, usar, un)
    return out


def _por_confirmar(linha: list) -> str:
    return {"número sem unidade": f"número {linha[1]}", "marca": f"marca {linha[1]}"}.get(linha[0], linha[1])


def _frase(texto: str) -> str:
    return texto[:1].upper() + texto[1:] + "."


def aplicar_ficha(r: dict, na_ficha: NaFicha) -> None:
    """Muda a linha de resultado com o que a ficha confirmou: as medidas, a dúvida e, se agora tudo confere, o resultado
    (3.23: Falta confirmar passa a Igual, ou a Muito parecido se alguma muda). Se a ficha diz outro valor, fica Falta
    confirmar, com "a ficha técnica indica X". Uma linha que fica Falta confirmar por outra razão (teto: outro código, a
    página não lida) não sobe."""
    if not na_ficha.achados and not na_ficha.aviso:
        return  # a ficha não diz nada destas medidas: a linha fica como estava
    medidas = r.get("medidas") or []
    indicas, varios = [], []
    for linha in medidas:
        a = na_ficha.achados.get((linha[0], linha[1])) if linha[3] == POR_CONFIRMAR else None
        if a is None:
            continue
        linha[2], linha[3] = a.encontrado, a.estado
        if a.varios:  # não é outro valor: falta saber a tensão
            varios.append(f"{linha[0]} {linha[1]}: a ficha técnica tem vários valores conforme a tensão ({a.indica}); "
                          "indique a tensão")
        elif a.indica:
            indicas.append(f"{linha[0]} {linha[1]}, a ficha técnica indica {a.indica}")
    restantes = [_por_confirmar(m) for m in medidas if m[3] == POR_CONFIRMAR]
    duvida = re.sub(r"(?:Falta|Por) confirmar: [^.]*\.\s?", "", r.get("duvida") or "").strip()
    nota = na_ficha.nota + "." if na_ficha.nota and na_ficha.nota not in duvida else ""  # a página pode já o ter dito
    partes = [f"Atenção: {'; '.join(indicas)}." if indicas else "",
              f"Falta confirmar: {', '.join(restantes)}." if restantes else "",
              _frase("; ".join(varios)) if varios else "", duvida, nota, na_ficha.aviso]
    r["duvida"] = " ".join(p for p in partes if p) or None
    if indicas and r.get("confianca") in (IGUAL, MUITO_PARECIDO):
        r["confianca"] = FALTA_CONFIRMAR
    if (r.get("confianca") == FALTA_CONFIRMAR and not restantes and not r.get("teto")
            and not any(m[3] == NAO_CONFERE for m in medidas)):
        muda = [f"{m[0]} {m[2]}" for m in medidas if m[3] == MUDA]
        r["confianca"] = MUITO_PARECIDO if muda else IGUAL
        r["porque"] = (f"Muito parecido: muda {'; '.join(muda)}." if muda else
                       "Igual: todas as características pedidas conferem (as que o nome não dizia, na ficha técnica).")
    elif r.get("confianca") == FALTA_CONFIRMAR and restantes:
        porque = re.sub(r"\s?Falta confirmar: [^.]*\.", "", r.get("porque") or "").strip()
        r["porque"] = (f"Falta confirmar: {', '.join(restantes)}"
                       + (" (a ficha técnica indica outro valor)." if indicas else
                          " (a ficha técnica tem vários valores conforme a tensão)." if varios else
                          " (não está no nome, na página nem na ficha técnica).")
                       + (f" {porque}" if r.get("teto") and porque and not porque.startswith("Falta confirmar") else ""))
