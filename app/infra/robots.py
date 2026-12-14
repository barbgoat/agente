"""Leitura do robots.txt pela norma RFC 9309 (o urllib.robotparser do Python ignora os "*" e "$" dos caminhos).

- Vale o grupo com o nome do programa, se existir; senão o grupo "*".
- Entre as regras que servem ao endereço ganha a mais comprida; em caso de empate, a que permite.
"""
from __future__ import annotations

import re
from urllib.parse import quote, unquote, urlsplit


def _igual(caminho: str) -> str:
    """Mesma escrita para caminhos iguais: "ç" e "%C3%A7", "%7e" e "~"."""
    return quote(unquote(caminho), safe="/?&=+:;,@!$'()*~")


class Robots:
    def __init__(self, texto: str):
        self._grupos: dict[str, list[tuple[int, bool, re.Pattern]]] = {}  # programa -> (comprimento, permite, regra)
        nomes: list[str] = []
        em_regras = True
        for linha in texto.lstrip("﻿").splitlines():
            chave, sep, valor = linha.split("#", 1)[0].partition(":")
            chave, valor = chave.strip().lower(), valor.strip()
            if not sep:
                continue
            if chave == "user-agent":
                if em_regras:  # começa outro grupo (vários nomes seguidos partilham as mesmas regras)
                    nomes, em_regras = [], False
                nome = valor.split("/")[0].strip().lower()
                nomes.append(nome)
                self._grupos.setdefault(nome, [])
            elif chave in ("allow", "disallow"):
                em_regras = True
                if valor:  # "Disallow:" vazio não proíbe nada
                    regra = self._regra(valor)
                    for n in nomes:
                        self._grupos[n].append((len(valor), chave == "allow", regra))

    @staticmethod
    def _regra(valor: str) -> re.Pattern:
        fim = valor.endswith("$")
        partes = [re.escape(_igual(p)) for p in valor.removesuffix("$").split("*")]
        return re.compile(".*".join(partes) + ("$" if fim else ""), re.S)

    def permite(self, programa: str, url: str) -> bool:
        u = urlsplit(url)
        caminho = _igual((u.path or "/") + (f"?{u.query}" if u.query else ""))
        if caminho == "/robots.txt":
            return True
        regras = self._grupos.get(programa.lower(), self._grupos.get("*", []))
        servem = [(tamanho, permite) for tamanho, permite, regra in regras if regra.match(caminho)]
        return max(servem)[1] if servem else True
