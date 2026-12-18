"""Configuração da aplicação (config.json na raiz do projeto)."""
from __future__ import annotations

import json
import logging
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..dominio.niveis import NIVEIS, NIVEL_PADRAO
from ..dominio.dominios_web import normalize_domain
from ..dominio.modelos import MOTORES, Site
from .ficheiros import gravar, ler

log = logging.getLogger(__name__)


def raiz(ficheiro: str | Path = __file__) -> Path:
    """Pasta do programa: a primeira, a subir, que tem o main.py (não depende de onde este módulo está)."""
    for pasta in Path(ficheiro).resolve().parents:
        if (pasta / "main.py").is_file():
            return pasta
    raise RuntimeError(f"Não encontrei a pasta do programa (main.py) a partir de {ficheiro}")


ROOT = raiz()
CONFIG_PATH = ROOT / "config.json"
DATA_DIR = ROOT / "data"
PROJECTS_DIR = DATA_DIR / "projetos"
PROMPTS_DIR = ROOT / "prompts"

NOMES_MOTOR = {"claude": "Claude", "openai": "Compatível OpenAI"}


@dataclass
class OpenAIConfig:
    """Qualquer API compatível com OpenAI (/chat/completions): OpenRouter, Together, Groq, Ollama remoto..."""
    nome: str = "OpenRouter"
    base_url: str = "https://openrouter.ai/api/v1"
    modelo: str = "qwen/qwen-2.5-72b-instruct"
    visao: bool = False                 # o modelo aceita imagens?
    modelo_visao: str = ""              # opcional: outro modelo só para fotos
    modelo_reserva: str = ""            # opcional: mais rápido; nível LOW, e quando o principal falha ou demora
    json_schema: bool = True            # endpoint suporta response_format json_schema?
    preco_input_mtok: float = 0.0
    preco_output_mtok: float = 0.0
    # pedidos por dia que o plano da conta dá (ex: plano gratuito do Gemini), ao modelo principal e ao de reserva:
    # só a referência da página Uso; 0 = não indicado
    limite_dia: int = 0
    limite_dia_reserva: int = 0

    def __post_init__(self):
        self.limite_dia, self.limite_dia_reserva = _limite(self.limite_dia), _limite(self.limite_dia_reserva)


def _limite(v) -> int:
    """Um limite escrito à mão no config.json: um número que não se lê, ou negativo, é "não indicado" (0)."""
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


@dataclass
class ClaudeConfig:
    modelo: str = "claude-opus-5-5"
    visao: bool = True
    preco_input_mtok: float = 4.0
    preco_output_mtok: float = 20.0


@dataclass
class WebConfig:
    paginas_por_site: int = 4
    timeout_s: float = 15
    respeitar_robots: bool = True


@dataclass
class SyncConfig:
    enabled: bool = False
    port: int = 47800
    token: str = field(default="", repr=False)  # fica encriptado à parte (segredos.py), nunca no config.json
    interval_s: int = 60


SITES_EXA = ["festo.com", "smc.eu", "siemens.com", "telemecaniquesensors.com"]
# antes de haver a lista "extras", estes estavam misturados em "sites": ao abrir, passam para ela
_ERAM_EXTRA = ("mauser.pt",)


def _dominios(lista) -> list[str]:
    """Os domínios de uma lista, limpos e sem repetidos."""
    return list(dict.fromkeys(d for x in lista or [] if (d := normalize_domain(str(x)))))


@dataclass
class ExaConfig:
    """Pesquisa aberta na Web (Exa), em sites de fabricantes: desligada por omissão. A chave fica na variável de ambiente
    EXA_API_KEY, nunca aqui. O limite do mês conta-se em cada computador."""
    ativo: bool = False
    sites: list[str] = field(default_factory=lambda: list(SITES_EXA))
    limite_mensal: int = 1000
    extras: list[str] = field(default_factory=list)  # fase 2 (sem MRO): só se a fase 1 (MRO) não der nada que sirva

    @staticmethod
    def ler(d) -> "ExaConfig":
        d = d if isinstance(d, dict) else {}
        sites = _dominios(d.get("sites", SITES_EXA))
        extras = _dominios(d["extras"]) if "extras" in d else [s for s in sites if s in _ERAM_EXTRA]
        sites = [s for s in sites if s not in extras]
        try:
            limite = max(0, int(d.get("limite_mensal", 1000)))
        except (TypeError, ValueError):
            limite = 1000
        return ExaConfig(ativo=d.get("ativo") is True, sites=sites, limite_mensal=limite,
                         extras=extras)


@dataclass
class Config:
    sites: list[Site] = field(default_factory=list)
    motor_padrao: str = "claude"
    nivel: str = NIVEL_PADRAO           # nível de pesquisa (ver niveis.py)
    fallback: bool = True
    openai: OpenAIConfig = field(default_factory=OpenAIConfig)
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    web: WebConfig = field(default_factory=WebConfig)
    max_alternativas: int = 3
    limiar_local: float = 0.75
    sync: SyncConfig = field(default_factory=SyncConfig)
    exa: ExaConfig = field(default_factory=ExaConfig)

    @property
    def allowed_domains(self) -> list[str]:
        return [s.domain for s in self.sites]

    @staticmethod
    def load(path: Path = CONFIG_PATH) -> "Config":
        raw = json.loads(ler(path)) if Path(path).exists() else {}

        def sub(cls, key):
            d = raw.get(key) or {}
            return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

        sites = []
        for s in raw.get("sites", []):
            if isinstance(s, str):
                s = {"domain": s}
            dom = normalize_domain(s.get("domain", ""))
            if dom and dom not in [x.domain for x in sites]:
                sites.append(Site(dom, (s.get("search_url") or "").strip()))
        cfg = Config(
            sites=sites,
            motor_padrao=raw.get("motor_padrao") if raw.get("motor_padrao") in MOTORES else "claude",
            nivel=raw.get("nivel") if raw.get("nivel") in NIVEIS else NIVEL_PADRAO,
            fallback=bool(raw.get("fallback", True)),
            openai=sub(OpenAIConfig, "openai"),
            claude=sub(ClaudeConfig, "claude"),
            web=sub(WebConfig, "web"),
            max_alternativas=int(raw.get("max_alternativas", 3)),
            limiar_local=float(raw.get("limiar_local", 0.75)),
            sync=sub(SyncConfig, "sync"),
            exa=ExaConfig.ler(raw.get("exa")),
        )
        return cfg

    def save(self, path: Path = CONFIG_PATH) -> None:
        dados = asdict(self)
        dados["sync"]["token"] = ""  # este ficheiro vai para o Git: o token guarda-se encriptado (segredos.py)
        gravar(path, json.dumps(dados, indent=2, ensure_ascii=False))


def abrir(path: Path = CONFIG_PATH, pasta: Path = DATA_DIR) -> tuple[Config, str | None]:
    """As definições, no arranque. Se o ficheiro estiver estragado, usa as da última vez que abriu bem, guardadas em
    `pasta`, e devolve também um aviso para mostrar."""
    copia, estragado = pasta / "config.anterior.json", pasta / "config.estragado.json"
    try:
        cfg = Config.load(path)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        log.error("config.json ilegível: %s", type(e).__name__)
        try:
            cfg = Config.load(copia) if copia.exists() else None
        except (OSError, ValueError, TypeError, AttributeError):
            cfg = None
        aviso = ("As definições não abriram. Estão a ser usadas as da última vez que o programa abriu bem." if cfg else
                 "As definições não abriram e não há cópia delas. Veja os sites e os motores no menu Definições.")
        if not isinstance(e, OSError):  # se só não se conseguiu ler, o ficheiro pode estar bom: não se mexe
            try:
                pasta.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, estragado)
                if cfg:
                    cfg.save(path)
                aviso += f" O ficheiro estragado ficou em {estragado}."
            except OSError as e2:
                log.error("não consegui repor o config.json: %s", type(e2).__name__)
        return cfg or Config(), aviso
    if Path(path).exists():
        try:
            cfg.save(copia)
        except OSError as e:
            log.warning("não consegui guardar a cópia das definições: %s", type(e).__name__)
    return cfg, None
