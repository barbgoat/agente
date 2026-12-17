"""Definições do programa: guardar, chaves, motor a usar, testes de ligação, rede local e uso (motores e Exa)."""
from __future__ import annotations

import copy
from datetime import date
from typing import Callable

from ..dominio.modelos import MOTORES, Site, outro_motor
from ..dominio.portas import (DefinicoesPrograma, LigacoesDefinicoes, LLMResult, Motor, MotorLLM, Partilha,
                              Repositorio)
from .uso import resumir, ResumoUso


class ServicoDefinicoes:
    def __init__(self, cfg: DefinicoesPrograma, ligacoes: LigacoesDefinicoes):
        self.cfg = cfg
        self.lig = ligacoes
        self._token_guardado = cfg.sync.token

    def guardar(self, cfg: DefinicoesPrograma) -> None:
        self.cfg = cfg
        self.cfg.save()
        self._guardar_token()

    def _guardar_token(self) -> None:
        """O token da rede local fica encriptado, como as chaves; o config.json nunca o leva."""
        token = self.cfg.sync.token
        if token == self._token_guardado:
            return
        if token:
            self.lig.chaves.save_api_key("partilha", token)
        else:
            self.lig.chaves.delete_api_key("partilha")
        self._token_guardado = token

    def mudar_nivel(self, nivel: str) -> None:
        self.cfg.nivel = nivel
        self.cfg.save()

    def mudar_exa(self, ativo: bool) -> None:
        """Liga ou desliga a pesquisa na Web (Exa): fica guardado no config.json ("exa": {"ativo": ...})."""
        self.cfg.exa.ativo = bool(ativo)
        self.cfg.save()

    # ------------------------------------------------------------------ chaves
    def tem_chave(self, motor: str) -> bool:
        return bool(self.lig.chaves.load_api_key(motor))

    def guardar_chave(self, motor: str, chave: str) -> None:
        self.lig.chaves.save_api_key(motor, chave)

    def apagar_chave(self, motor: str) -> None:
        self.lig.chaves.delete_api_key(motor)

    # ------------------------------------------------------------------ motores
    def nome_motor(self, motor: str | None) -> str:
        if motor == "openai":
            return self.cfg.openai.nome or "Compatível OpenAI"
        if motor == "claude":
            return "Claude"
        return "base local" if motor is None else str(motor)

    def motor(self, motor: str) -> MotorLLM:
        return self.lig.novo_motor(self.cfg, motor)

    def motor_a_usar(self, motor: str) -> Motor | None:
        """O motor escolhido, com o outro como alternativa se as definições o pedirem. None: nenhum está pronto."""
        prim = self.motor(motor)
        sec = self.motor(outro_motor(motor))
        if not prim.configured() and not (self.cfg.fallback and sec.configured()):
            return None
        return self.lig.com_alternativa(prim, sec, self.cfg.fallback)

    def motores_prontos(self) -> list[Motor]:
        out = []
        for m in MOTORES:
            p = self.motor(m)
            if p.configured():
                out.append(self.lig.com_alternativa(p))
        return out

    def motores_em_falta(self) -> str:
        """O que falta a cada motor, ex: "Claude: falta a chave da API · OpenRouter: falta a chave da API"."""
        partes = []
        for m in MOTORES:
            p = self.motor(m)
            if not p.configured():
                partes.append(f"{self.nome_motor(m)}: {p.falta() or 'não configurado'}")
        return " · ".join(partes)

    # ------------------------------------------------------------------ testes de ligação
    def teste_motor(self, cfg: DefinicoesPrograma, motor: str) -> tuple[str, Callable[[], LLMResult]]:
        """(nome do motor, função que lhe faz um pedido mínimo), com definições ainda por guardar."""
        cfg = copy.deepcopy(cfg)  # cópia: pode-se continuar a editar durante o teste
        cfg.nivel = "medium"  # testa o modelo principal, mesmo com o nível LOW escolhido (que usa a reserva)
        p = self.lig.novo_motor(cfg, motor)
        return p.nome, lambda: p.complete_json(
            "Responde só com JSON.", 'Devolve {"ok": true}.',
            {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}, max_tokens=2000)

    def teste_site(self, cfg: DefinicoesPrograma, site: Site) -> Callable[[], str]:
        """Função que experimenta a pesquisa do site e devolve o diagnóstico."""
        cfg = copy.deepcopy(cfg)
        cfg.sites = [site]

        def testar() -> str:
            web = self.lig.novo_leitor(cfg)
            try:
                return web.test_site(site)
            finally:
                web.close()
        return testar

    # ------------------------------------------------------------------ uso
    def uso(self, cfg: DefinicoesPrograma | None = None, hoje: date | None = None) -> ResumoUso:
        """Os pedidos aos motores (com os tokens) e as pesquisas na Exa, por período, para a página Uso.
        cfg: as definições de onde vêm os limites (as da janela, mesmo ainda por guardar); sem ela, as guardadas."""
        cfg = cfg or self.cfg
        motores, exa = self.lig.uso_motores, self.lig.uso_descoberta
        o = getattr(cfg, "openai", None)
        nome = getattr(o, "nome", "") or "Compatível OpenAI"
        limites = [(f"{nome}, modelo principal", getattr(o, "modelo", ""), getattr(o, "limite_dia", 0)),
                   (f"{nome}, modelo de reserva", getattr(o, "modelo_reserva", ""), getattr(o, "limite_dia_reserva", 0))]
        return resumir(motores.dias() if motores is not None else {}, exa.dias() if exa is not None else {},
                       hoje or date.today(), exa_mes=exa.usadas() if exa is not None else 0,
                       exa_limite=getattr(getattr(cfg, "exa", None), "limite_mensal", 0), limites=limites,
                       horas=getattr(motores, "horas", dict)() if motores is not None else {})

    # ------------------------------------------------------------------ rede local
    def partilha_ligada(self) -> bool:
        return bool(self.cfg.sync.enabled and self.cfg.sync.token)

    def iniciar_partilha(self, repositorio: Repositorio, ao_acontecer: Callable[[str], None]) -> Partilha:
        partilha = self.lig.nova_partilha(repositorio, self.cfg.sync, on_event=ao_acontecer)
        partilha.start()
        return partilha
