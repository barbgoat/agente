"""Os números e as listas das regras de pesquisa (REGRAS.md), lidos do regras.toml.

O domínio não lê ficheiros: quem arranca o programa (main.py, os scripts, os testes) lê o regras.toml com
infra/regras.py e entrega-o aqui com definir(). Não há valores de origem no código: sem regras definidas, atual() falha
com uma mensagem clara, em vez de pesquisar com números que ninguém escolheu.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, fields

from .texto import sem_acentos

FIXA, MINIMA, FLEXIVEL = "fixa", "mínima", "flexível"


@dataclass(frozen=True)
class Valores:
    """[valores] do regras.toml. O sufixo diz a unidade: _s segundos, _pct percentagem, _k kelvin, _dias, _mb."""
    perguntas_de_escrita: int
    marca_letras: int
    marca_palavra_comum: int
    tolerancia_psi_pct: float
    fonte_max_vezes: float
    cor_da_luz_k: float
    lumenes_pct: float
    altura_pct: float
    potencia_iluminacao_pct: float
    ficha_paginas: int
    ficha_mb: float
    ficha_espera_s: float
    ficha_dias: int
    flexiveis_max: int
    mais_proximos: int
    por_grupo: int
    base_espera_s: float
    motor_termos: int
    toda_a_web_pesquisas: int
    exa_pesquisas: int
    exa_pesquisas_extra: int
    exa_paginas: int
    exa_variantes: int
    exa_tempo_s: float
    exa_cache_dias: int
    exa_limite_botao_pct: float
    exa_espera_s: float
    low_motor_s: float
    rondas_max: int
    medium_espera_s: float
    high_espera_s: float
    high_paginas_vezes: int
    motor_modelo_s: float
    motor_total_s: float
    motor_503_seguidos: int
    motor_pausa_minutos: float
    perguntas_max: int
    pesquisas_max: int
    avaliacao_top: int


NOMES_DOS_VALORES = tuple(f.name for f in fields(Valores))


@dataclass(frozen=True)
class Excecao:
    """Um tipo de material com outras regras (3.2): iluminação, cabos, fontes."""
    nome: str
    palavras: tuple[str, ...]
    tipos: dict[str, str] = field(default_factory=dict)    # característica -> fixa | mínima | flexível
    limites: dict[str, str] = field(default_factory=dict)  # característica -> nome do valor
    maximo_vezes: str = ""                                 # nome do valor: uma mínima até este número de vezes


@dataclass(frozen=True)
class Regras:
    valores: Valores
    tipos: dict[str, str]                     # característica (nome no "Porquê?") -> fixa | mínima | flexível
    limites: dict[str, str]                   # flexível -> nome do valor do limite
    excecoes: tuple[Excecao, ...]
    marcas_antigas: dict[str, str]            # nome antigo (minúsculas) -> marca de hoje
    telemecanique_comando: tuple[str, ...]
    telemecanique_sensores: tuple[str, ...]
    lugares_e_usos: tuple[str, ...]
    medidas_de_comprimento: dict[str, tuple[str, ...]]
    estado: dict[str, tuple[str, ...]]        # recondicionado, usado, outlet -> palavras; nao_contam; campos
    fornecedores_habituais: tuple[str, ...]
    exa_lojas: tuple[str, ...]                # 7.1: os sites da lista da Exa que são lojas (os outros: fabricantes)
    exa_marcas: dict[str, str]                # 7.2 a): marca (a primeira palavra, minúsculas, sem acentos) -> site
    aparelhos: tuple[str, ...] = ()           # 2.15: aparelhos para que se compram acessórios ("raspberry pi")

    def valor(self, nome: str) -> float:
        return getattr(self.valores, nome)

    def excecao(self, material: str) -> Excecao | None:
        """A exceção do tipo de material que o pedido nomeia primeiro (material: essa palavra, ou o pedido todo)."""
        m = " ".join(sem_acentos(material or "").lower().split())
        for e in self.excecoes:
            for p in e.palavras:
                if " " in p:
                    if re.search(rf"\b{re.escape(p)}", m):
                        return e
                elif re.match(rf"{re.escape(p)}", m):
                    return e
        return None

    def tipo(self, caracteristica: str, material: str = "") -> str:
        """fixa, mínima ou flexível: a da exceção do material, se a tiver; senão a da tabela; senão fixa (3.3)."""
        e = self.excecao(material) if material else None
        if e and caracteristica in e.tipos:
            return e.tipos[caracteristica]
        return self.tipos.get(caracteristica, FIXA)

    def limite(self, caracteristica: str, material: str = "") -> float | None:
        """O limite de uma flexível (None: qualquer diferença só muda)."""
        e = self.excecao(material) if material else None
        nome = (e.limites.get(caracteristica) if e else None) or self.limites.get(caracteristica)
        return self.valor(nome) if nome else None

    def limite_em_pct(self, caracteristica: str, material: str = "") -> bool:
        """O limite é uma percentagem do valor pedido (os nomes acabados em "_pct"), ou uma diferença na unidade dele."""
        e = self.excecao(material) if material else None
        nome = (e.limites.get(caracteristica) if e else None) or self.limites.get(caracteristica) or ""
        return nome.endswith("_pct")

    def maximo_vezes(self, material: str = "") -> float | None:
        """Numa exceção com máximo (fontes), quantas vezes a pedida pode ser uma mínima."""
        e = self.excecao(material) if material else None
        return self.valor(e.maximo_vezes) if e and e.maximo_vezes else None


_atual: Regras | None = None


def definir(regras: Regras) -> None:
    global _atual
    _atual = regras


def atual() -> Regras:
    if _atual is None:
        raise RuntimeError("As regras de pesquisa (regras.toml) não foram carregadas: chame infra.regras.carregar().")
    return _atual


def valor(nome: str) -> float:
    """Um valor pelo nome ("exa_tempo_s")."""
    return getattr(atual().valores, nome)


def v() -> Valores:
    """Os valores atuais (atalho de atual().valores)."""
    return atual().valores
