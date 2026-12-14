"""Configuração da aplicação (config.json na raiz do projeto)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..dominio.niveis import NIVEIS, NIVEL_PADRAO
from ..dominio.dominios_web import normalize_domain
from ..dominio.modelos import MOTORES, Site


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

    @property
    def allowed_domains(self) -> list[str]:
        return [s.domain for s in self.sites]

    @staticmethod
    def load(path: Path = CONFIG_PATH) -> "Config":
        raw = json.loads(path.read_text(encoding="utf-8")) if Path(path).exists() else {}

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
        )
        return cfg

    def save(self, path: Path = CONFIG_PATH) -> None:
        dados = asdict(self)
        dados["sync"]["token"] = ""  # este ficheiro vai para o Git: o token guarda-se encriptado (segredos.py)
        Path(path).write_text(json.dumps(dados, indent=2, ensure_ascii=False), encoding="utf-8")
