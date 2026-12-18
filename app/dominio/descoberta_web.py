"""Pesquisa aberta na Web (Exa): as regras, sem rede nem ficheiros.

- Quando se chama: primeiro (6.8: fase 1, MRO; fase 2, sem MRO); o motor de busca é a fase 3. Num pedido vago (2.12)
  não se chama sozinha: fica o botão "Procurar em MRO".
- Por que ordem se pesquisa (7.2): a) o site da marca que o pedido diz, b) os sites dos fabricantes, c) por fim, as
  lojas; em português, e em inglês (glossário fixo, sem motor) só numa pesquisa que sobre. Uma pesquisa só poupa a
  seguinte se tiver dado uma linha comparada (7.10).
- Por que ordem se abrem os links: português, inglês, sem língua conhecida e, no fim, as outras línguas (espanhol,
  francês...). O mesmo artigo em vários países conta uma vez.
- O que se lê de uma página de fabricante: a referência escrita no nome da página (nunca montada), ou a série.
- Os textos que se mostram: porque uma página não se leu, o contador do mês, o pedido vago.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import parse_qsl, unquote, urlencode, urlparse

from .caracteristicas import CONFERE, MUDA, NAO_CONFERE, POR_CONFIRMAR
from .dominios_web import host_of, domain_allowed, normalize_domain
from .modelos import FALTA_CONFIRMAR, IGUAL, MUITO_PARECIDO, nivel
from .regras import code_in_text
from .texto import codigo_modelo, codigo_no_pedido, norm_ref, sem_acentos
from . import parametros

CHAMAR, BOTAO, NAO = "chamar", "botão", "não"
ARTIGO, SERIE, CATEGORIA, PDF, LISTA = "artigo", "série", "categoria", "pdf", "lista"
CODIGO_NO_TITULO = "Código no título; página não verificada"
DOCUMENTO_PDF = "documento PDF (catálogo, folheto ou ficha técnica), não é a página de um produto"  # 7.6
# 6.8: as fases, pela ordem: 1) Exa nos sites MRO (predefinidos), 2) Exa nos sites sem MRO (extra), 3) motor de busca
FASE_MRO, FASE_SEM_MRO, FASE_MOTOR = 1, 2, 3
FASES = {FASE_MRO: "MRO", FASE_SEM_MRO: "sem MRO", FASE_MOTOR: "motor de busca"}
PROCURAR_TAMBEM = PESQUISAR_NA_MESMA = "Procurar em MRO"  # o pedido é vago (2.12): a fase 1 fica à espera do clique
PROCURAR_NOS_EXTRA = "Procurar sem MRO"


def nome_da_fase(n: int) -> str:
    return f"Fase {n} de {len(FASES)}: {FASES[n]}"


def custo_da_web(fase: int = FASE_MRO) -> int:
    """As pesquisas da Exa que um pedido pode gastar nesta fase."""
    return parametros.v().exa_pesquisas_extra if fase == FASE_SEM_MRO else parametros.v().exa_pesquisas


def mensagem_dos_extras(extras: list[str], encontrou: bool = True) -> str:
    """6.8: a fase 1 fez-se e a 2 não: fica o botão. encontrou: a 1 deu algum resultado."""
    mostrar = ", ".join(extras[:3]) + (f" e mais {len(extras) - 3}" if len(extras) > 3 else "")
    n = custo_da_web(FASE_SEM_MRO)
    return (f"Os sites MRO {'já deram' if encontrou else 'não deram'} resultados. A Fase 2 procura sem MRO "
            f"({mostrar}): gasta {n} pesquisa{'' if n == 1 else 's'}.")
DESLIGADA = "A pesquisa na Web (Exa) está desligada: liga-se no botão Web (Exa), na barra de cima."


def mensagem_a_confirmar() -> str:
    """O texto do botão "Procurar em MRO", com as pesquisas que pode gastar (exa_pesquisas, 7.2)."""
    return ("As lojas só deram resultados com características por confirmar. Pode procurar também na Web (Exa): gasta "
            f"até {custo_da_web()} pesquisas do limite do mês.")


def sem_resultado_bom(pedido: str) -> str:
    """O aviso de quando as lojas não deram um Igual e a pesquisa na Web está desligada."""
    return (f"Não há um resultado Igual para \"{pedido}\". A pesquisa na Web (Exa) está desligada: ligue o "
            "botão Web (Exa), na barra de cima, e pesquise outra vez para procurar também nos sites dos fabricantes.")
SO_COM_JAVASCRIPT = "o site só mostra o conteúdo com JavaScript"
TEXTO_MINIMO = 300  # menos texto do que isto: a página só mostra o conteúdo com JavaScript
SERIE_ESCOLHA = "Página da série; escolha o modelo."


# ====================================================================================================== quando
def falta_o_que_nao_conhece(linha: dict) -> bool:
    """O produto não diz uma palavra do pedido que nenhuma regra conhece ("Makita", "Latitude"), ou o tipo de material
    que a tabela dos tipos não conhece ("casquilho", 3.18): pode ser outra coisa. Esta linha não trava a Exa (6.1,
    7.10)."""
    return any(m[0] in ("característica", "compatível com", "o que é") and m[3] == POR_CONFIRMAR
               for m in linha.get("medidas") or [])


def quando_chamar(resultados: list[dict]) -> str:
    """NAO: já há um Igual (6.1: pára no primeiro Igual). BOTAO: só Falta confirmar de linhas comparadas (decide a
    pessoa). CHAMAR: nada disso (as opções do catálogo, que não se compararam, não contam)."""
    niveis = {nivel(r.get("confianca")) for r in resultados if not r.get("opcao") and not falta_o_que_nao_conhece(r)}
    if IGUAL in niveis:
        return NAO
    return BOTAO if FALTA_CONFIRMAR in niveis else CHAMAR


def e_lista(partes: list[str] | tuple[str, ...]) -> str:
    """["a", "b", "c"] -> "a, b e c"."""
    partes = list(partes)
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


def mensagem_do_vago(falta: tuple[str, ...], convem: tuple[str, ...] = ()) -> str:
    texto = f"Pesquisa na Web não feita: falta indicar {e_lista(falta)}."
    if convem:
        texto += f" Convém indicar {e_lista(convem)}."
    return texto + " Não se gastou nenhuma pesquisa."


def contador_texto(usadas: int, limite: int) -> str:
    return f"Exa: {usadas} de {limite} este mês, neste computador."


# ====================================================================================================== línguas
_FRASES = (  # primeiro as expressões, depois as palavras (sem acentos, como fica o pedido)
    ("projetor de video", "video projector"), ("projector de video", "video projector"),
    ("fonte de alimentacao", "power supply"), ("fonte alimentacao", "power supply"),
    ("fonte", "power supply"), ("cilindro pneumatico", "pneumatic cylinder"),
    ("tubo pneumatico", "pneumatic tubing"), ("valvula solenoide", "solenoid valve"),
    ("interruptor inversor", "changeover switch"), ("comutador inversor", "changeover switch"),
    ("sensor indutivo", "inductive sensor"), ("sensor capacitivo", "capacitive sensor"),
    ("sensor fotoeletrico", "photoelectric sensor"), ("sensor magnetico", "magnetic sensor"),
    ("fim de curso", "limit switch"), ("duplo efeito", "double acting"), ("simples efeito", "single acting"),
    ("racor rapido", "push-in fitting"), ("rosca macho", "male thread"), ("rosca femea", "female thread"),
    ("tensao de saida", "output voltage"), ("corrente de saida", "output current"),
    ("contacto auxiliar", "auxiliary contact"), ("botao de pressao", "push button"),
)
_PALAVRAS = {
    "racor": "fitting", "racores": "fittings", "cotovelo": "elbow", "joelho": "elbow", "reto": "straight",
    "direito": "straight", "uniao": "union", "reducao": "reducer", "cilindro": "cylinder", "curso": "stroke",
    "diametro": "diameter", "amortecimento": "cushioning", "eletrovalvula": "solenoid valve",
    "electrovalvula": "solenoid valve", "valvula": "valve", "tubo": "tubing", "mangueira": "hose",
    "pneumatico": "pneumatic", "pneumatica": "pneumatic", "eletrico": "electric", "indutivo": "inductive",
    "capacitivo": "capacitive", "fotoeletrico": "photoelectric", "magnetico": "magnetic", "interruptor": "switch",
    "comutador": "switch", "inversor": "changeover", "disjuntor": "circuit breaker", "rele": "relay",
    "bobina": "coil", "rosca": "thread", "macho": "male", "femea": "female", "alimentacao": "supply",
    "saida": "output", "entrada": "input", "corrente": "current", "tensao": "voltage", "potencia": "power",
    "alcance": "range", "cabo": "cable", "conector": "connector", "ligacao": "connection", "vias": "way",
    "pressostato": "pressure switch", "manometro": "pressure gauge", "regulador": "regulator", "filtro": "filter",
    "silenciador": "silencer", "polegada": "inch", "polegadas": "inch", "azul": "blue", "preto": "black",
    "branco": "white", "vermelho": "red", "verde": "green", "amarelo": "yellow", "transparente": "transparent",
    "latao": "brass", "aco": "steel", "inox": "stainless steel", "plastico": "plastic", "aluminio": "aluminium",
    "projetor": "floodlight", "projector": "floodlight", "tripe": "tripod",
    "polos": "poles", "polo": "pole", "com": "with", "sem": "without", "para": "for", "e": "and",
    "de": "", "do": "", "da": "", "dos": "", "das": "", "em": "", "um": "", "uma": "",  # "a" não: pode ser ampere
}
# uma palavra solta: não faz parte de um código ("QSL-10H") nem de uma medida ("10mm")
_PALAVRA = re.compile(r"(?<![\w/-])[a-z]+(?![\w/-])")


def em_ingles(texto: str) -> str | None:
    """O pedido em inglês, com o glossário: medidas, marcas e códigos ficam como estão, e o que o glossário não conhece
    também. None se nada muda (não vale a pena outra pesquisa)."""
    t = " ".join(sem_acentos(texto).split())
    if not t:
        return None
    en = t
    for pt, ing in _FRASES:
        en = re.sub(rf"(?<![\w/-]){pt}(?![\w/-])", ing, en)
    en = _PALAVRA.sub(lambda m: _PALAVRAS.get(m.group(0), m.group(0)), en)
    en = " ".join(en.replace(" ,", ",").split())
    return en if en and en != t else None


LINGUAS = frozenset("pt en es fr de it nl pl cs sk sv da fi no hu ro tr ru zh ja ko el bg hr sl lt lv et".split())
_PRIORIDADE = {"pt": 0, "en": 1, "": 2}  # as outras línguas: 3
_PAIS_E_LINGUA = re.compile(r"[a-z]{2}")
_LOCALE = re.compile(r"([a-z]{2})[-_][a-z]{2}")
_PARAMETROS_DE_LINGUA = ("lang", "language", "hl", "locale")


def _segmentos(url: str) -> tuple:
    p = urlparse(url)
    return p, [s.lower() for s in unquote(p.path).split("/") if s]


def lingua_do_link(url: str) -> str:
    """A língua da página, pelo endereço: "pt", "en", "es"... ou "" se não se percebe. Nos sites que escrevem o país e a
    língua (/pt/pt/, /us/en/, /ar/es/), a língua é a segunda."""
    p, s = _segmentos(url)
    for k, v in parse_qsl(p.query):
        if k.lower() in _PARAMETROS_DE_LINGUA and v[:2].lower() in LINGUAS:
            return v[:2].lower()
    if len(s) >= 2 and _PAIS_E_LINGUA.fullmatch(s[0]) and s[1] in LINGUAS:
        return s[1]
    for x in s:
        m = _LOCALE.fullmatch(x)  # pt-pt, es-co, en_us
        if m and m.group(1) in LINGUAS:
            return m.group(1)
    for x in s[:2]:
        if x in LINGUAS:  # /en/produtos/..., /global/en/...
            return x
    m = re.search(r"[_-]([a-z]{2})\.pdf$", s[-1]) if s else None  # DSBG_EN.PDF
    return m.group(1) if m and m.group(1) in LINGUAS else ""


def sem_lingua(url: str) -> str:
    """O endereço sem o país e a língua: o mesmo artigo em vários países dá o mesmo."""
    p, s = _segmentos(url)
    if len(s) >= 2 and _PAIS_E_LINGUA.fullmatch(s[0]) and s[1] in LINGUAS:
        s = s[2:]
    s = [x for x in s if not _LOCALE.fullmatch(x)]
    q = urlencode([(k, v) for k, v in parse_qsl(p.query) if k.lower() not in _PARAMETROS_DE_LINGUA])
    return normalize_domain(p.hostname or "") + "/" + "/".join(s) + (f"?{q}" if q else "")


def ordenar_links(links: list, pedido: str = "", extras: tuple | list = ()) -> list:
    """Português primeiro, depois inglês, depois sem língua conhecida e as outras línguas no fim (dentro de cada grupo,
    pela ordem da Exa). O mesmo artigo em vários países fica uma vez, na melhor língua. links: com .url. Com o pedido,
    vão à frente os links cujo título já diz o produto forte e o tipo de material (2.15), destes os que dizem
    a versão pedida ("Pi 5"), os que dizem o tipo e os que não contrariam o pedido ("100 W" para "30 W"), e as lojas
    alternam, um link de cada à vez, antes de contar a língua: só se abrem exa_paginas."""
    from .caracteristicas import comparar, diz_a_versao, serve_para_o_modelo, tem_o_tipo  # aqui: caracteristicas importa este módulo
    vistos, out = set(), []
    for link in sorted(links, key=lambda x: _PRIORIDADE.get(lingua_do_link(x.url), 3)):
        k = sem_lingua(link.url)
        if k not in vistos:
            vistos.add(k)
            out.append(link)
    if not pedido:
        return out
    lojas, voltas, chaves = (*parametros.atual().exa_lojas, *extras), {}, {}
    for x in out:
        grupo = (not serve_para_o_modelo(pedido, x.titulo), not diz_a_versao(pedido, x.titulo),
                 bool(x.titulo) and not tem_o_tipo(pedido, x.titulo), bool(comparar(pedido, x.titulo).diferentes))
        host = host_of(x.url)
        voltas[grupo, host] = voltas.get((grupo, host), 0) + 1
        chaves[id(x)] = (*grupo, voltas[grupo, host] if _na_lista(host, lojas) else 0,
                         _PRIORIDADE.get(lingua_do_link(x.url), 3))
    return sorted(out, key=lambda x: chaves[id(x)])


def alternar_sites(linhas: list[dict]) -> list[dict]:
    """5.7: as linhas da Web que não se compararam, uma de cada site à vez (os sites pela ordem em que apareceram):
    uma loja com muitas páginas não esconde as outras atrás do "mais N"."""
    por_site: dict[str, int] = {}
    voltas = []
    for r in linhas:
        site = r.get("fornecedor") or ""
        por_site[site] = por_site.get(site, 0) + 1
        voltas.append(por_site[site])
    return [r for _, r in sorted(zip(voltas, linhas), key=lambda x: x[0])]


def chave_da_pesquisa(texto: str, sites: list[str], pais: str) -> str:
    """O que torna duas pesquisas iguais (para a cache): o texto, os sites e o país."""
    return f"{' '.join(texto.lower().split())}|{','.join(sorted(sites))}|{pais}"


# ========================================================================================== a ordem das pesquisas
_ONDE = {"a": "no site da marca", "b": "nos sites dos fabricantes", "c": "nas lojas",
         "d": "nos sites extra"}


@dataclass(frozen=True)
class PassoDaExa:
    """Uma pesquisa na Exa (7.2): o passo (a: o site da marca, b: os sites dos fabricantes, c: as lojas, d: os sites
    extra), a língua, o
    texto e os sites."""
    passo: str
    lingua: str
    texto: str
    sites: tuple[str, ...]

    @property
    def fase(self) -> int:
        return FASE_SEM_MRO if self.passo == "d" else FASE_MRO

    @property
    def nome(self) -> str:
        return f"{self.passo}) {_ONDE[self.passo]}, em {self.lingua}"


def _na_lista(site: str, dominios) -> bool:
    return domain_allowed(site, [normalize_domain(d) for d in dominios])


def sites_da_marca(pedido: str, sites: list[str]) -> list[str]:
    """7.2 a): os sites da lista das marcas que o pedido diz, pelo nome de hoje (3.20, 3.22: "Telemecanique" num
    aparelho de comando é Schneider Electric). A ligação entre a marca e o site está no regras.toml ([exa.marcas])."""
    from .caracteristicas import marcas_de_hoje  # aqui: caracteristicas importa este módulo
    marcas = parametros.atual().exa_marcas
    alvos = [marcas[m] for m in marcas_de_hoje(pedido) if m in marcas]
    return [s for s in sites if alvos and _na_lista(s, alvos)]


def passos_da_exa(pedido: str, sites: list[str], en: str | None = None,
                  extras: tuple | list = ()) -> list[PassoDaExa]:
    """7.2: as pesquisas pela ordem, no máximo exa_pesquisas (as em inglês contam). a) Se o pedido diz a marca e ela tem
    site na lista, só esse site; b) os sites dos fabricantes, sem o de a); c) as lojas obrigatórias (os sites da lista que
    estão em [exa] lojas, no regras.toml); d) fase 2: os sites extra (sem MRO, das Definições), a mais das exa_pesquisas, só se as outras não
    deram nada que sirva (algo_serve). Todas em português; a em inglês só ocupa uma pesquisa que sobre, a seguir à
    última dos fabricantes, e nunca tira o lugar às lojas. Um pedido de um aparelho da lista (Raspberry Pi, Arduino...),
    que nenhum fabricante da lista faz, salta a b) e vai logo às lojas. Quando cada uma se faz: linha_comparada (7.10)."""
    from .caracteristicas import de_aparelho  # aqui: caracteristicas importa este módulo
    r = parametros.atual()
    lojas = [s for s in sites if _na_lista(s, r.exa_lojas)]
    extras = [s for s in extras if s not in sites] if r.valores.exa_pesquisas_extra else []
    fabricantes = [s for s in sites if s not in lojas]
    da_marca = sites_da_marca(pedido, fabricantes)
    outros = [] if (lojas or extras) and de_aparelho(pedido) else [s for s in fabricantes if s not in da_marca]
    passos = [PassoDaExa(p, "português", pedido, tuple(ss))
              for p, ss in (("a", da_marca), ("b", outros), ("c", lojas)) if ss]
    maximo = int(r.valores.exa_pesquisas)
    dos_fabricantes = [i for i, p in enumerate(passos) if p.passo != "c"]
    if en and dos_fabricantes and len(passos) < maximo:
        i = dos_fabricantes[-1]
        passos.insert(i + 1, PassoDaExa(passos[i].passo, "inglês", en, passos[i].sites))
    return passos[:maximo] + ([PassoDaExa("d", "português", pedido, tuple(extras))] if extras else [])


def algo_serve(opcoes: list[dict], pedido: str) -> dict | None:
    """7.2 d): a primeira linha que se não pôde comparar (a loja recusa a leitura) mas que serve pelo título: tem um
    código, diz o tipo de material e a versão pedida ("Pi 5"), e nenhuma medida do título contraria o pedido. Poupa a pesquisa nas lojas extra."""
    from .caracteristicas import comparar, diz_a_versao, tem_o_tipo  # aqui: caracteristicas importa este módulo
    for r in opcoes:
        nome = r.get("descricao") or ""
        if (r.get("referencia") and tem_o_tipo(pedido, nome, certeza=True) and diz_a_versao(pedido, nome)
                and not comparar(pedido, nome).diferentes):
            return r
    return None


def linha_comparada(linha: dict) -> bool:
    """7.10: uma linha que poupa a pesquisa seguinte: um produto comparado com o pedido que deu Igual, Muito parecido ou
    Falta confirmar, com o código. Uma opção (série, PDF, categoria, página ou variante que não se leu, código no
    título: só o link ou um código que não se verificou) e um Não serve não contam."""
    if linha.get("opcao") or linha.get("excluido") or not linha.get("referencia") or falta_o_que_nao_conhece(linha):
        return False
    return nivel(linha.get("confianca")) in (IGUAL, FALTA_CONFIRMAR, MUITO_PARECIDO)


def e_pdf(url: str) -> bool:
    p = urlparse(url)
    caminho = unquote(p.path).lower()
    return (caminho.endswith(".pdf") or "/download-document/" in caminho
            or bool(re.search(r"(?:^|&)(?:dl|download)=(?:true|1)(?:&|$)", p.query.lower())))


# ====================================================================================================== páginas
def motivo_nao_lida(erro: str) -> str:
    """O erro do leitor, dito para quem usa o programa."""
    e = erro or ""
    if "robots" in e.lower():
        return "o site não permite leitura automática (robots.txt)"
    m = re.search(r"HTTP (\d{3})", e)
    if m:
        n = m.group(1)
        if n in ("401", "403", "429"):
            return f"o site recusou o acesso (HTTP {n})"
        if n in ("404", "410"):
            return f"a página já não existe (HTTP {n})"
        return f"o site respondeu com um erro (HTTP {n})"
    if "CERTIFICATE" in e.upper() or "SSL" in e.upper():
        return "o certificado de segurança do site não foi verificado"
    if "demasiado grande" in e:
        return "a página é demasiado grande"
    if "não permitido" in e:
        return "o endereço está fora dos sites da pesquisa na Web"
    if "timeout" in e.lower() or "timed out" in e.lower():
        return "o site não respondeu a tempo"
    return f"não foi possível abrir a página ({e[:60] or 'erro desconhecido'})"


_COMPRAR = re.compile(r"^(?:comprar|compre|buy|kaufen|acheter)\s+", re.I)
_ONLINE = re.compile(r"\s+(?:online|en\s+l[ií]nea|en\s+ligne)$", re.I)


def nome_da_pagina(titulo: str) -> str:
    """O nome do produto no título da página: "Comprar Cilindro padronizado DSBC online | Festo PT" -> "Cilindro
    padronizado DSBC"."""
    nome = (titulo or "").split("|")[0].strip()
    nome = _ONLINE.sub("", _COMPRAR.sub("", nome)).strip()
    return " ".join(nome.split())


# normas escritas no nome ("Cilindro ISO 15552"): o número não é a referência de nada
_NORMA = re.compile(r"\b(?:ISO|DIN|EN|IEC|VDMA|CETOP)(?:\s+(?:ISO|DIN|EN|IEC))*\s*-?\s*\d[\d.]*(?:-\d+)*")
_CHAVES_DE_CODIGO = ("mlfb", "mlfb1", "ref", "reference", "referencia", "sku", "pn", "partnumber", "part", "code")


def _no_texto(cod: str | None, texto: str, minimo: int = 4) -> str | None:
    if not cod or codigo_modelo(cod) or len(norm_ref(cod)) < minimo:
        return None
    return cod if code_in_text(norm_ref(cod), texto or "") else None


def modelo_no_nome(nome: str) -> str | None:
    """Um modelo de código no nome da página, com campos por preencher ("Cilindro padronizado DSBC-32- -PPVA-N3"): a
    página é da série, e o código nunca é a referência."""
    nome = _NORMA.sub(" ", nome or "")
    cod = codigo_no_pedido(nome)
    if cod and codigo_modelo(cod):
        return cod
    for w in nome.split():
        if codigo_modelo(w) and re.search(r"[A-Za-z]{2}", w) and re.search(r"[\d-]", w):
            return w
    return None


def serie_do_modelo(modelo: str) -> str | None:
    """"DSBC-32- -PPVA-N3" -> "DSBC": o começo do modelo, antes do primeiro campo."""
    m = re.match(r"\s*([A-Za-z][A-Za-z0-9]*)", modelo or "")
    return m.group(1).upper() if m and len(re.sub(r"[^A-Za-z]", "", m.group(1))) >= 2 else None


def referencia_na_pagina(nome: str, texto: str) -> str | None:
    """A referência escrita no nome da página, se também estiver no texto dela. Nunca se monta a partir de nada: é o
    código inteiro do nome ("Racor rápido acodado QSL-10H"), ou a palavra do nome que é um código ("Racor rápido
    QS-12"); as normas ("ISO 15552") não contam."""
    nome = _NORMA.sub(" ", nome or "")
    cod = _no_texto(codigo_no_pedido(nome), texto, 3)
    if cod:
        return cod
    soltos = [_no_texto(codigo_no_pedido(w.strip(".,;:()\"'")), texto) for w in nome.split()]
    return max((c for c in soltos if c), key=lambda c: len(norm_ref(c)), default=None)


_COMPARAR = re.compile(r"compar|vergleich")


def varios_produtos_no_endereco(url: str) -> bool:
    """O endereço é de uma página com vários produtos: uma comparação ("?MLFB1=6EP1336-1LB00&MLFB2=6EP1333-2BA20",
    ".../compare/...") ou uma lista de códigos ("?mlfbs=A,B"). Não é a página de nenhum deles."""
    p, s = _segmentos(url)
    valores = {v.strip().upper() for k, v in parse_qsl(p.query)
               if re.sub(r"\d+$", "", k.lower()) in _CHAVES_DE_CODIGO + ("mlfbs", "refs", "skus") and v.strip()}
    if len(valores) > 1 or any(len([x for x in re.split(r"[,;|]", v) if x.strip()]) > 1 for v in valores):
        return True
    return any(_COMPARAR.search(x) for x in s)


# os títulos das zonas de uma página que falam de outros produtos (sem acentos, em minúsculas)
_OUTROS_PRODUTOS = re.compile(
    r"^(?:produtos?\s+(?:relacionad|semelhant|similar|recomendad|alternativ|compativ|associad|sugerid)\w*|"
    r"(?:related|similar|recommended|alternative|compatible|associated|suggested|matching)\s+(?:products?|items?|articles?)|"
    r"acessorios(?:\s+(?:e\s+)?\w+)?|accessories(?:\s+\w+)?|zubehor|clientes\s+(?:que\s+)?(?:tambem|compraram)\b.*|"
    r"customers\s+(?:also|who)\b.*|you\s+may\s+also\b.*|(?:tambem\s+)?(?:lhe\s+)?pode(?:ra)?\s+(?:tambem\s+)?"
    r"(?:gostar|interessar)\b.*|vistos?\s+recentemente|recently\s+viewed\b.*|frequently\s+bought\b.*|"
    r"comprad[oa]s?\s+(?:juntos|em\s+conjunto)|(?:comparar|compare)\s+(?:produtos?|products?)|"
    r"(?:mais|outros)\s+produtos\b.*|(?:more|other)\s+products\b.*|produits\s+(?:associes|similaires))\W*$")


def zona_do_produto(texto: str, referencia: str | None = None) -> str:
    """Só a parte da página que é do produto: corta no primeiro título de uma zona com outros produtos (relacionados,
    acessórios, "clientes também compraram"...) que vem depois da linha com a referência (ou do começo). As medidas de
    outros produtos nunca confirmam as deste."""
    linhas = (texto or "").splitlines()
    nref = norm_ref(referencia or "")
    inicio = next((i for i, ln in enumerate(linhas) if nref and code_in_text(nref, ln)), 0)
    for i in range(inicio + 1, len(linhas)):
        ln = " ".join(sem_acentos(linhas[i]).split())
        if ln and len(ln) <= 60 and _OUTROS_PRODUTOS.match(ln):
            return "\n".join(linhas[:i])
    return texto or ""


def codigo_no_titulo(titulo: str) -> str | None:
    """O código escrito no título de uma página que não se conseguiu ler ("6EP1333-2BA20 - Siemens SiePortal"): nunca
    um modelo com campos por preencher, uma norma ou uma gama, e com pelo menos 5 letras e algarismos."""
    nome = _NORMA.sub(" ", nome_da_pagina(titulo))
    cod = codigo_no_pedido(nome)
    return cod if cod and not codigo_modelo(cod) and len(norm_ref(cod)) >= 5 else None


_ROTULO_DA_LOJA = re.compile(
    r"\b(?:refer[êe]ncia|reference|ref\.?|sku|(?:c[óo]digo|c[óo]d\.?)(?:\s+(?:do\s+|de\s+)?(?:artigo|produto))?|"
    r"art(?:icle|igo)?\.?\s*-?\s*(?:n[ro.º]*|number))\s*[:#]?\s*([A-Z0-9][A-Z0-9./-]{2,30}[A-Z0-9])(?![\w-])", re.I)
PERTO_ANTES, PERTO_DEPOIS = 600, 1500  # o texto à volta do código da loja, onde está a descrição do produto


def codigo_da_loja(texto: str, url: str = "") -> str | None:
    """O código que a loja dá ao produto, escrito com um rótulo ("Referência: AB54168", "Reference ELETR0384", "SKU").
    Com vários na página, só o que também está no endereço. Não é a referência do fabricante (1.7)."""
    achados: dict[str, str] = {}
    for m in _ROTULO_DA_LOJA.finditer(texto or ""):
        n = norm_ref(m[1])
        if len(n) >= 5 and re.search(r"\d", n) and not _NORMA.match(m[1]):
            achados.setdefault(n, m[1])
    if len(achados) == 1:
        return next(iter(achados.values()))
    no_endereco = norm_ref(unquote(urlparse(url).path).rstrip("/").rsplit("/", 1)[-1])
    return next((c for n, c in achados.items() if no_endereco.endswith(n)), None)


def perto_do_codigo(texto: str, codigo: str | None) -> str:
    """O texto à volta do código da loja com o rótulo: o resto da página (menus, avaliações, outros produtos) não conta."""
    m = next((m for m in _ROTULO_DA_LOJA.finditer(texto or "") if codigo and m[1] == codigo), None)
    return zona_do_produto(texto[max(0, m.start() - PERTO_ANTES):m.end() + PERTO_DEPOIS]) if m else ""


def medidas_por_confirmar(pedido: str, titulo: str, texto: str = "") -> tuple[list[list[str]], tuple[str, ...]]:
    """4.10: as características do pedido numa página sem referência ou que não se leu: (medidas, as que o título
    contraria). Conta o título; o que ele não diz procura-se no texto à volta do código da loja, que só confirma: aí,
    um valor diferente mostra-se, mas fica por confirmar."""
    from .caracteristicas import comparar  # aqui: caracteristicas importa este módulo
    c = comparar(pedido, titulo or "")
    no_texto = {m[:2]: m for m in comparar(pedido, titulo or "", texto, pagina_do_produto=True).medidas} if texto else {}
    out = []
    for m in c.medidas:
        if m[3] == POR_CONFIRMAR and m[:2] in no_texto:
            m = no_texto[m[:2]]
        out.append([*m[:3], POR_CONFIRMAR if m[3] == NAO_CONFERE else m[3]])
    return out, c.diferentes


# 7.6: palavras de um título que não dizem o que o produto é: as da página e da loja
_DA_PAGINA = frozenset("pagina paginas page pages produto produtos product products artigo artigos article articles "
                       "item items loja shop store portugal espana spain comprar compre buy online".split())


@lru_cache(maxsize=1)
def _marcas_inteiras() -> re.Pattern:
    """Os nomes das marcas de mais de uma palavra ("mean well", "phoenix contact"), sem acentos: no título, a segunda
    palavra também é da marca."""
    from .medidas import MARCAS_POR_AREA, OUTRAS_MARCAS
    nomes = {" ".join(sem_acentos(m).lower().split()) for m in (*(m for v in MARCAS_POR_AREA.values() for m in v),
                                                                *OUTRAS_MARCAS)}
    varias = sorted((n for n in nomes if " " in n), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(re.escape(n) for n in varias) + r")\b" if varias else r"(?!)")


def opcao_que_nao_se_mostra(pedido: str, titulos: list[str], medidas: list[list[str]], site: str = "",
                            marca: str | None = None, serie_do_fabricante: bool = False) -> str | None:
    """7.6: porque é que uma opção (uma página que não se comparou com o pedido: não se leu, não mostra a referência, é
    uma série, uma categoria ou uma lista) não aparece; None se aparece. titulos: o que a Exa e a página dizem dela;
    medidas: as do pedido no título (medidas_por_confirmar). Com um código no pedido, aparece (o código decide).
    Só se esconde com prova; o que não se sabe fica Falta confirmar:
    - O título diz outro material: tem palavras que dizem o que é, nenhuma diz o tipo do pedido, e não confirma tudo o
      que o pedido pede ("Double Knuckle Joint" para "casquilho duplo 3/4"). Um título só com um código, a marca ou
      palavras da página ("Produto 1") não diz nada; um que confirma tudo pode dizer o tipo noutra língua ("Double
      nipple E-3/4-3/4-MS"), a não ser que diga outro tipo da tabela ("Eletroválvula 1/4" para "racor 1/4"): ficam.
    - Num tipo que a tabela dos tipos não conhece, o título diz o tipo, com outras palavras, e nada do que o pedido
      pede, num pedido com uma palavra que diz de que tipo é ("CASQUILHO E14 P/ABAJUR" para "casquilho duplo 3/4"):
      essa palavra é o que distingue um casquilho de outro. Ficam: um tipo da tabela (tem as regras dele), a série de
      um fabricante (depende do modelo), um título só com o tipo ("Casquilhos": a página pode dizer o resto) e um
      pedido só com medidas ("Parafusos de cabeça sextavada" para "parafuso M8x30": podem estar na página)."""
    from .caracteristicas import _PALAVRAS_DOS_TIPOS, tem_o_tipo  # aqui: caracteristicas importa este módulo
    from .medidas import MARCAS_COMUNS, marca_reconhecida
    from .texto import terms
    from .tipos import e_do_tipo, palavras_do_material, tipo_do_pedido, tipo_do_produto
    # o título todo: há lojas que escrevem o código antes do "|" e o nome depois ("SC0748 | Fuente de alimentación")
    titulos = list(dict.fromkeys(t for x in titulos if (t := " ".join((x or "").split()))))
    if codigo_no_pedido(pedido) or not titulos:
        return None
    texto = " ".join(titulos)
    tipo = tipo_do_pedido(pedido)

    def do_tipo(t: str) -> bool:
        """O texto diz o tipo: pela tabela dos tipos ou como o tipo se escreve noutras línguas ("Fuente para
        Raspberry Pi"); o que faz dele outra coisa ("cilindro de fechadura") não."""
        if tipo is not None:
            if e_do_tipo(tipo, t, "", marca) or (" " not in t and t in _PALAVRAS_DOS_TIPOS):
                return True
            if tipo.nao and tipo.nao.search(" ".join(sem_acentos(t).lower().split())):
                return False
        return tem_o_tipo(pedido, t, certeza=True)
    codigos = [c for t in titulos if (c := codigo_no_titulo(t))]
    nome = nome_da_pagina(titulos[-1])
    mostrar = (titulos[-1] if not nome or nome in codigos else nome)[:80]  # o da página; "K-0532 | Caja...": todo
    resto = _NORMA.sub(" ", texto)
    for c in codigos:
        resto = resto.replace(c, " ")
    da_loja = set(terms((site or "").replace(".", " "))) | _DA_PAGINA
    # as palavras que dizem o que é (sem números, unidades, cores, marcas nem as da loja e da página)
    resto = _marcas_inteiras().sub(" ", " ".join(sem_acentos(resto).lower().split()))
    palavras = [w for w in palavras_do_material(resto) if w.isalpha() and w not in da_loja
                and w not in MARCAS_COMUNS and not marca_reconhecida(w)]
    pedidas = [m for m in medidas if m[0] != "o que é"]
    if not do_tipo(texto):
        if not palavras:
            return None
        if tipo_do_produto(texto, marca) is None and pedidas and all(m[3] == CONFERE for m in pedidas):
            return None  # confirma tudo: pode dizer o tipo noutra língua
        return f"o título («{mostrar}») não diz {_o_tipo_do_pedido(pedido)}: é outro material"
    if not pedidas or serie_do_fabricante or any(m[3] in (CONFERE, MUDA) for m in pedidas):
        return None
    # um tipo da tabela tem as regras dele (a primeira parte); só medidas por confirmar, ou só o tipo: o resto pode
    # estar na página
    if tipo is not None or not any(m[0] == "característica" for m in pedidas) or all(do_tipo(w) for w in palavras):
        return None
    return f"o título («{mostrar}») não confirma nada do que o pedido diz ({', '.join(m[1] for m in pedidas[:3])})"


def _o_tipo_do_pedido(pedido: str) -> str:
    """O tipo do pedido numa frase: "que é um racor" (o da tabela dos tipos) ou "«casquilho»" (a palavra do pedido)."""
    from .caracteristicas import _como_no_pedido, o_que_se_pede, pedido_inicial
    from .tipos import tipo_do_pedido, um
    tipo = tipo_do_pedido(pedido)
    if tipo is not None:
        return f"que é {um(tipo.nome)}"
    o_que = o_que_se_pede(pedido_inicial(pedido))
    return f"«{_como_no_pedido(o_que, pedido)}»" if o_que else "o tipo de material"


def resumo_das_medidas(medidas: list[list[str]]) -> str:
    """"Confere: IP65, 30 W. Muda: 6500 K (pediu 6000 K). Por confirmar: tripé." Vazio se nada se encontrou."""
    confere = [m[1] for m in medidas if m[3] == CONFERE]
    muda = [f"{m[2]} (pediu {m[1]})" for m in medidas if m[3] == MUDA]
    if not confere and not muda:
        return ""
    falta = [m[1] for m in medidas if m[3] == POR_CONFIRMAR and m[0] != "marca"]  # a do site já se vê na linha
    return " ".join(f"{nome}: {', '.join(x)}." for nome, x in (("Confere", confere), ("Muda", muda),
                                                              ("Por confirmar", falta)) if x)


def referencia_no_endereco(url: str, texto: str) -> str | None:
    """O código que vem no endereço da página (".../product/reference/XT218A1PCM12", "?MLFB1=6EP1336-3BA10",
    ".../a/153059"), só se também estiver escrito no texto da página."""
    p, s = _segmentos(url)
    valores = [v for k, v in parse_qsl(p.query) if k.lower() in _CHAVES_DE_CODIGO]
    valores += [unquote(p.path).rstrip("/").rsplit("/", 1)[-1]] if s else []
    for v in valores:
        cod = _no_texto(codigo_no_pedido(v.strip()), texto)
        if cod:
            return cod
    return None


# normas, unidades e designações em maiúsculas que não são o nome de uma série
NAO_SERIE = frozenset("ISO DIN EN IEC VDMA NPT BSP BSPP BSPT PNP NPN AC DC CC CA NA NF NO NC LED USB PDF PU PA PE PP "
                      "PVC IP UV DUO OEM CE UL RAL".split())


def serie_no_nome(nome: str, marca: str | None = None) -> str | None:
    """O nome da série escrito no nome da página ("Cilindro padronizado DSBC" -> "DSBC"): uma palavra em maiúsculas
    com pelo menos duas letras, que não é uma norma, uma unidade nem a marca."""
    marca = norm_ref(marca or "")
    for w in re.findall(r"(?<![\w-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*(?![\w-])", nome or ""):
        if len(re.sub(r"[^A-Z]", "", w)) >= 2 and w not in NAO_SERIE and (not marca or norm_ref(w) != marca):
            return w
    return None


# ====================================================================================================== séries
VARIANTE_NAO_LIDA = "Variante da série; página do artigo não lida."
# a abreviatura do material que os fabricantes escrevem no código (Festo: "MS" = Messing, latão)
_MATERIAL_NO_CODIGO = {"latao": ("MS",), "inox": ("V", "VA", "SS"), "aluminio": ("AL",)}
# a rosca como os fabricantes a escrevem num pedaço do código (7.5): "G38" é G3/8 e "N38" é 3/8 NPT
_FRACAO_NO_CODIGO = {"1/8": "18", "1/4": "14", "3/8": "38", "1/2": "12", "3/4": "34"}
_ROSCA_NO_CODIGO = re.compile(r"([GN])(18|14|38|12|34)")
_SEM_FAMILIA = re.compile(r'^[GR]|"|\s?NPT$')


def _roscas_em_polegadas(c: dict) -> list[tuple[str, str]]:
    """As roscas em polegadas do pedido: (a fração, a família). A família (3.17): N (NPT), R (R, Rc, Rp, BSPT) ou G
    (G, BSP, BSPP, e "rosca 3/8" sem família, que aceita G)."""
    return [(_SEM_FAMILIA.sub("", r), "N" if r.endswith("NPT") else "R" if r.startswith("R") else "G")
            for r in c.get("rosca", ()) if not re.match(r"M\d", r)]


def variantes_da_serie(links: list[tuple[str, str]], serie: str) -> list[tuple[str, str]]:
    """As variantes que uma página de série lista: [(código, link)], só os códigos escritos no texto de um link
    ("Válvula solenoide MN1H-2-3/8-MS 161727"), da série, completos (nunca um modelo com campos por preencher) e
    nunca montados. Uma vez cada código."""
    if not serie:
        return []
    padrao = re.compile(rf"(?<![\w-]){re.escape(serie)}(?:[-/.]\w[\w/.]*)+(?:\s\d+/\d+(?:-\w[\w/.]*)*)?(?![-/.\w])", re.I)  # "MN1H-2- -MS": incompleto
    out: dict[str, tuple[str, str]] = {}
    for url, texto in links:
        for m in padrao.finditer(texto or ""):
            cod = m[0]
            if len(norm_ref(cod)) > len(norm_ref(serie)) and not codigo_modelo(cod):
                out.setdefault(norm_ref(cod), (cod, url))
    return list(out.values())


def pistas_do_pedido(pedido: str) -> set[str]:
    """O que do pedido se pode reconhecer num pedaço de código: a rosca sem a família ("3/8", "M12") e como os
    fabricantes a escrevem no código ("G38" para G3/8, "N38" para 3/8 NPT), os diâmetros e cursos ("32", "100") e a
    abreviatura do material ("MS" para latão). Só servem para escolher que variantes abrir: a página do artigo é que
    confirma (o "3/8" de um código não diz se a rosca é G ou NPT)."""
    from .caracteristicas import caracteristicas  # aqui: caracteristicas importa este módulo
    c = caracteristicas(pedido)
    out = {_SEM_FAMILIA.sub("", r) for r in c.get("rosca", ())}
    out |= {f + _FRACAO_NO_CODIGO[x] for x, f in _roscas_em_polegadas(c) if f != "R" and x in _FRACAO_NO_CODIGO}
    for k in ("diâmetro", "curso"):
        out |= {f"{v[0]:g}" for v in c.get(k, ()) if v[0] == v[1]}
    t = sem_acentos(pedido.lower())
    for material, abrevs in _MATERIAL_NO_CODIGO.items():
        if re.search(rf"\b{material}\b", t):
            out |= set(abrevs)
    return {x.upper() for x in out if x}


def escolher_variantes(variantes: list[tuple[str, str]], pedido: str, maximo: int | None = None
                       ) -> tuple[list[tuple[str, str]], list[tuple[str, str]], set[str]]:
    """(as que se abrem, as empatadas que não se abrem, as pistas). As variantes com mais pistas do pedido nos pedaços
    do código ("MN1H-2-3/8-MS": "MN1H", "2", "3/8", "MS"); abrem-se se forem até `maximo`. Mais do que isso empatadas:
    nenhuma se abre (ficam opções). Nenhuma pista em nenhuma: nada. Uma variante com a rosca de outra família no código
    ("N38" num pedido de G3/8, "G38" num de 3/8 NPT) nunca se escolhe (7.5)."""
    from .caracteristicas import caracteristicas  # aqui: caracteristicas importa este módulo
    pistas = pistas_do_pedido(pedido)
    familias = {f for _, f in _roscas_em_polegadas(caracteristicas(pedido))}

    def outra_familia(cod: str) -> bool:
        return any((m := _ROSCA_NO_CODIGO.fullmatch(x.upper())) and m[1] not in familias for x in cod.split("-"))

    variantes = [(cod, url) for cod, url in variantes if not (familias and outra_familia(cod))]
    if not pistas or not variantes:
        return [], [], pistas
    pontos = [(len(pistas & {x.upper() for x in re.split(r"-", cod)}), cod, url) for cod, url in variantes]
    melhor = max(p for p, _, _ in pontos)
    if melhor == 0:
        return [], [], pistas
    escolhidas = [(cod, url) for p, cod, url in pontos if p == melhor]
    return (escolhidas, [], pistas) if len(escolhidas) <= (maximo or parametros.v().exa_variantes) else ([], escolhidas, pistas)
