"""Interfaces que os serviços conhecem. As implementações estão em fontes/, llm/ e dados/."""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterator, Protocol

from .modelos import EntradaCatalogo, Ficha, LinkWeb, PaginaFabricante, Produto, Projeto, Referencia, Resultado, Site


class LLMError(Exception):
    """Falha do motor (rede, chave, quota, resposta inválida...)."""


class MotorSobrecarregado(LLMError):
    """O serviço do motor está sobrecarregado ou não responde a tempo (dois erros 503 seguidos, ou passou o tempo
    máximo do pedido): a pesquisa continua sem motor e não se volta a tentar durante uns minutos."""


@dataclass
class Image:
    data: bytes
    media_type: str = "image/jpeg"


@dataclass
class LLMResult:
    data: dict
    motor: str
    modelo: str
    tempo_s: float
    tokens_in: int = 0
    tokens_out: int = 0
    custo_usd: float | None = None
    aviso: str | None = None
    fallback: bool = False   # respondeu o outro motor, porque o escolhido falhou


@dataclass
class MetricaPedido:
    """Um pedido a um motor. Sem o conteúdo, nem do pedido nem da resposta."""
    modelo: str
    tempo_s: float
    tokens_in: int | None = None
    tokens_out: int | None = None
    erro: str | None = None      # tipo do erro, nunca a mensagem
    http: int | None = None


@dataclass
class MetricaPesquisa:
    """Resumo de uma pesquisa."""
    id: str
    nivel: str
    material: str
    tempo_total_s: float = 0.0
    tempo_motor_s: float = 0.0   # à espera do motor, incluindo tentativas falhadas; o resto é web e base local
    modelo: str | None = None    # None: não se usou o motor
    fallback: bool = False
    motor_falhou: bool = False   # não analisou as páginas: o resultado, se houver, foi lido sem ele
    tokens_in: int | None = None
    tokens_out: int | None = None
    custo_usd: float | None = None
    n_fontes: int = 0
    resultado: str = ""          # confiança do primeiro resultado, ou "erro"


class Metricas(Protocol):
    """Para onde vão as métricas. Nunca lança exceções."""

    def em_pesquisa(self) -> ContextManager[str]:
        """Id da pesquisa em curso: os pedidos ao motor feitos lá dentro ficam associados a ela."""

    def pedido_motor(self, m: MetricaPedido) -> None: ...

    def pesquisa(self, m: MetricaPesquisa) -> None: ...


class SemMetricas:
    """Não regista nada."""

    def em_pesquisa(self) -> ContextManager[str]:
        return nullcontext("")

    def pedido_motor(self, m: MetricaPedido) -> None:
        pass

    def pesquisa(self, m: MetricaPesquisa) -> None:
        pass


SEM_METRICAS = SemMetricas()


class MotorLLM(ABC):
    motor: str = ""          # "claude" | "openai"
    nome: str = ""           # nome visível
    modelo: str = ""

    @abstractmethod
    def supports_vision(self) -> bool: ...

    @abstractmethod
    def configured(self) -> bool:
        """Tem o mínimo para funcionar (chave/endpoint)?"""

    def falta(self) -> str | None:
        """O que falta para o motor funcionar, em texto curto (None = pronto)."""
        return None if self.configured() else "não configurado"

    @abstractmethod
    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = 8000, simples: bool = False) -> LLMResult:
        """Pede uma resposta JSON que cumpra `schema`. Lança LLMError em caso de falha.
        simples: tarefa fácil (ex: termos de pesquisa), que o motor pode fazer da maneira mais rápida."""

    def cost(self, tin: int, tout: int, pin: float, pout: float) -> float | None:
        if not pin and not pout:
            return None
        return round(tin / 1e6 * pin + tout / 1e6 * pout, 6)


class Fonte(Protocol):
    """Um site de um fornecedor."""
    tem_catalogo: bool
    tem_pesquisa: bool
    semelhanca_minima: float
    catalogo_de_codigos: bool
    tem_listagens: bool

    @property
    def dominio(self) -> str: ...

    def afinar(self, pagina): ...

    def ler_produto(self, url: str) -> Produto | None: ...

    def ler_ficha(self, url: str) -> Ficha: ...

    def catalogo(self, progress=None) -> Iterator[EntradaCatalogo]: ...

    def categoria_de(self, url: str) -> str | None: ...

    def listar_categoria(self, cat: str, pagina: int) -> tuple[list[EntradaCatalogo], bool]: ...


class Catalogo(Protocol):
    """Índice local dos produtos de um site."""

    def total(self) -> int: ...

    def precisa_atualizar(self, max_dias: float = ...) -> bool: ...

    def atualizar(self, fonte: Fonte, progress=None) -> int: ...

    def proxima_pagina(self, cat: str, max_dias: float = ...) -> int | None: ...

    def guardar_listagem(self, cat: str, pagina: int, entradas: list, tem_mais: bool) -> int: ...

    def categorias_por_ler(self, max_dias: float = ...) -> list[str]: ...

    def estado(self) -> dict: ...

    def atualizado_em(self) -> float | None: ...

    def aprender_marca(self, url: str, marca: str) -> None: ...

    def marcas_em(self, texto: str) -> list[str]: ...

    def marcar_inexistente(self, url: str) -> None: ...

    def pesquisar(self, texto: str, limite: int = ..., candidatos: int = ...) -> list[dict]: ...

    def opcoes(self, texto: str, limite: int = ...) -> tuple[list[dict], int]: ...

    def por_referencia(self, ref: str, limite: int = ...) -> list[dict]: ...

    def por_codigo(self, codigo: str, limite: int = ...) -> list[dict]: ...


class RepositorioProjeto(Protocol):
    """Dados de um projeto."""

    def save_reference(self, item: dict) -> str: ...

    def references(self) -> list[Referencia]: ...

    def reject(self, item: dict) -> None: ...

    def rejected_set(self) -> set[str]: ...

    def save_comparison(self, grupo: str, pedido: str, motor: str, modelo: str, tempo_s: float,
                        custo_usd: float | None, resultados: list[Resultado], erro: str | None) -> str: ...

    def mark_comparison(self, cid: str, validado: bool) -> None: ...

    def project_info(self) -> dict | None: ...

    def set_project(self, pid: str, nome: str) -> None: ...

    def search_local(self, text: str, limit: int = ...) -> list[Referencia]: ...

    def update_reference(self, rid: str, **fields) -> None: ...

    def delete_reference(self, rid: str) -> None: ...

    def save_request(self, fornecedor: str, corpo: str) -> str: ...

    def requests(self) -> list[dict]: ...

    def delete_request(self, rid: str) -> None: ...

    def comparisons(self) -> list[dict]: ...

    def engine_stats(self) -> list[dict]: ...

    def add_chat(self, papel: str, texto: str) -> None: ...

    def chat_history(self) -> list[dict]: ...

    def changes_since(self, since: float) -> dict[str, list[dict]]: ...

    def merge_rows(self, table: str, rows: list[dict]) -> int: ...


class Repositorio(Protocol):
    """Todos os projetos. Cada um pode estar numa pasta escolhida pelo utilizador."""

    def list(self) -> list[Projeto]: ...

    def create(self, nome: str, pid: str | None = ..., pasta: Path | None = ...) -> Projeto: ...

    def abrir_pasta(self, pasta: Path) -> Projeto | None: ...

    def mover(self, pid: str, pasta: Path) -> Projeto: ...

    def soltar(self, pid: str) -> None: ...

    def pasta_dos_projetos(self) -> Path | None: ...

    def lembrar_aberto(self, pid: str) -> None: ...

    def ultimo_aberto(self) -> str | None: ...

    def delete(self, pid: str) -> None: ...

    def close_all(self) -> None: ...

    def exists(self, pid: str) -> bool: ...

    def db(self, pid: str) -> RepositorioProjeto: ...

    def deleted(self, pid: str) -> bool: ...

    def receive(self, pid: str) -> RepositorioProjeto | None: ...

    def search_all(self, text: str, limit: int = ...) -> list[Referencia]: ...

    def rejected_elsewhere(self, pid: str) -> dict[str, list[str]]: ...


class OpcoesWeb(Protocol):
    paginas_por_site: int


class OpcoesExa(Protocol):
    """A pesquisa aberta na Web (Exa): ligada ou não, em que sites e quantas pesquisas por mês."""
    ativo: bool
    sites: list[str]
    limite_mensal: int
    extras: list[str]


class Definicoes(Protocol):
    """As definições de que a pesquisa precisa."""
    sites: list[Site]
    nivel: str
    web: OpcoesWeb
    max_alternativas: int
    limiar_local: float
    exa: OpcoesExa

    @property
    def allowed_domains(self) -> list[str]: ...


class DefinicoesPrograma(Definicoes, Protocol):
    """Todas as definições do programa."""
    motor_padrao: str
    fallback: bool
    openai: Any
    claude: Any
    sync: Any

    def save(self) -> None: ...


class Pagina(Protocol):
    """Uma página lida de um site."""
    url: str
    domain: str
    titulo: str
    is_search: bool      # lista de resultados da pesquisa do site
    pdfs: list[str]
    estado: str          # vazio, ou o que o produto tem de diferente de um novo (ex: recondicionado)
    erro: str | None
    texto_produto: str | None  # só o do próprio produto: onde se confirmam as medidas (None: não se separou)

    def as_source(self, terms: list[str] | None = None) -> str: ...


class LeitorWeb(Protocol):
    """Pesquisa nos sites permitidos e leitura das páginas."""
    avisos: list[str]

    def adiantar(self, query: str, sites: list[Site] | None = None) -> None: ...

    def search(self, queries: list[str], progress=None, pedido: str = "", sites: list[Site] | None = None,
               paginas: int | None = None) -> list[Pagina]: ...

    def test_site(self, site: Site) -> str: ...

    def ler_paginas(self, urls: list[str], progress=None) -> list[Pagina]: ...

    def close(self) -> None: ...


class Motor(Protocol):
    """O motor escolhido, com a alternativa já tratada."""
    primary: MotorLLM

    @property
    def motor(self) -> str: ...

    def supports_vision(self) -> bool: ...

    def complete_json(self, system: str, user: str, schema: dict, image: Image | None = None,
                      max_tokens: int = ..., simples: bool = False) -> LLMResult: ...

    def sem_alternativa(self) -> Motor: ...


class Prompts(Protocol):
    def system(self) -> str: ...

    def render(self, name: str, **kwargs) -> str: ...


class Catalogos(Protocol):
    """Índices locais dos sites, mantidos em dia."""

    def abrir(self, fonte: Fonte, progress: Callable[[str], None], avisos: list[str]) -> Catalogo | None: ...

    def completar_agora(self, fonte: Fonte, cat: Catalogo, cats: dict[str, str],
                        progress: Callable[[str], None]) -> bool: ...

    def completar_depois(self, pendentes: list[tuple], parar: threading.Event) -> None: ...

    def em_pesquisa(self) -> ContextManager[None]: ...

    def manter_em_dia(self, fontes: Callable[[], list[Fonte]], parar: threading.Event) -> None: ...

    def estado(self, fonte: Fonte) -> dict | None: ...


class PesquisaNoNavegador(Protocol):
    """Uma pesquisa normal num motor de pesquisa, aberta no navegador da pessoa: o programa só escreve o endereço e
    nunca lê os resultados."""
    nome: str

    def endereco(self, texto: str) -> str: ...


class ErroDescoberta(Exception):
    """A pesquisa na Web falhou: sem chave, chave recusada, sem créditos, sem rede ou demorou demais. A mensagem é curta,
    em português, e nunca leva a chave. contou: o pedido chegou à Exa e pode ter sido cobrado (conta para o limite)."""

    def __init__(self, mensagem: str, contou: bool = False):
        super().__init__(mensagem)
        self.contou = contou


class DescobertaWeb(Protocol):
    """Pesquisa aberta na Web (Exa): só descobre links nos sites indicados; as páginas lê-as a app, com o leitor de
    sempre (só esses sites, com o robots.txt)."""
    nome: str

    def descobrir(self, texto: str, sites: list[str], pais: str, limite_s: float) -> list[LinkWeb]:
        """Os links que a pesquisa encontra. Lança ErroDescoberta se falhar."""

    def ler_pagina(self, leitor: LeitorWeb, url: str) -> PaginaFabricante: ...


class UsoDescoberta(Protocol):
    """As pesquisas na Web guardadas (iguais não se pagam outra vez) e quantas se fizeram este mês, neste computador."""

    def guardada(self, chave: str) -> list[LinkWeb] | None: ...

    def guardar(self, chave: str, links: list[LinkWeb]) -> None: ...

    def usadas(self) -> int: ...

    def contar(self) -> int:
        """Mais uma pesquisa este mês; devolve quantas vão."""

    def dias(self) -> dict[str, int]:
        """Pesquisas feitas por dia ("2026-12-17": 3), para a página Uso das Definições."""


class PerguntasGuardadas(Protocol):
    """9.7: as perguntas que o motor fez a cada pedido escrito, neste computador. Nunca lança exceções."""

    def ler(self, chave: str) -> tuple[dict, str] | None:
        """(o questionário como o motor o devolveu, o dia "2026-12-17" em que o fez), ou None."""

    def guardar(self, chave: str, dados: dict) -> None: ...


class UsoMotores(Protocol):
    """Os pedidos aos motores (com os tokens) e as pesquisas feitas na aplicação, contados por dia neste computador:
    a referência da página Uso das Definições. Nunca lança exceções."""

    def pedido(self, modelo: str, entrada: int | None, saida: int | None, falhou: bool,
               sobrecarga: bool = False) -> None:
        """Mais um pedido (cada tentativa conta, também as que falham). entrada, saida: tokens (None: não se sabe).
        sobrecarga: o serviço não deu conta do pedido (503, tempo esgotado), e não o limite da conta."""

    def pesquisa(self) -> None:
        """Mais uma pesquisa feita na aplicação."""

    def dias(self) -> dict[str, dict]:
        """Por dia: {"2026-12-17": {"pesquisas": 3, "modelos": {modelo: {"pedidos", "falhados", "entrada",
        "saida"}}}}."""

    def horas(self) -> dict[str, dict]:
        """Por hora UTC: {"2026-12-17T09Z": {modelo: {"pedidos": 3, "sobrecarga": 1}}}."""


@dataclass(frozen=True)
class Ligacoes:
    """Implementações usadas pela pesquisa. Escolhidas num só sítio: main.py."""
    novo_leitor: Callable[[Definicoes], LeitorWeb]
    fonte_para: Callable[[Site, LeitorWeb], Fonte]
    catalogos: Catalogos
    candidatos_das_paginas: Callable[..., list[dict]]
    prompts: Prompts
    metricas: Metricas = SEM_METRICAS
    navegador: PesquisaNoNavegador | None = None  # "Ver no Google" (sem ele, o botão não aparece)
    descoberta: DescobertaWeb | None = None       # pesquisa aberta na Web (Exa); sem ela, não se procura na Web
    uso_descoberta: UsoDescoberta | None = None   # cache e contador do mês dessa pesquisa
    perguntas: PerguntasGuardadas | None = None   # as perguntas do motor, para quando ele falha (9.7)


class Chaves(Protocol):
    """Chaves dos motores e token da rede local ("partilha"), guardados encriptados."""

    def load_api_key(self, motor: str) -> str | None: ...

    def save_api_key(self, motor: str, key: str) -> None: ...

    def delete_api_key(self, motor: str) -> None: ...


class Partilha(Protocol):
    """Partilha de projetos com outros PCs da rede local."""
    peers: dict

    def start(self) -> None: ...

    def stop(self) -> None: ...


@dataclass(frozen=True)
class LigacoesDefinicoes:
    """Implementações usadas pelas definições. Escolhidas num só sítio: main.py."""
    novo_motor: Callable[[DefinicoesPrograma, str], MotorLLM]
    com_alternativa: Callable[..., Motor]                     # (principal, outro, usar o outro se falhar?)
    chaves: Chaves
    novo_leitor: Callable[[DefinicoesPrograma], LeitorWeb]
    nova_partilha: Callable[..., Partilha]
    uso_motores: UsoMotores | None = None        # para a página Uso (sem ele, os motores aparecem a zero)
    uso_descoberta: UsoDescoberta | None = None  # idem, para a pesquisa na Web (Exa)
