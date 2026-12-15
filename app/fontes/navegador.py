"""Pesquisa normal num motor de pesquisa, aberta no navegador da pessoa ("Ver no Google").

O programa só escreve o endereço da pesquisa, com as especificações das perguntas. Quem abre os resultados e os lê é a
pessoa, no navegador dela: as condições de uso do Google não deixam um programa ler as páginas de resultados, por
isso o programa nunca as pede.
"""
from __future__ import annotations

from urllib.parse import urlencode


class Google:
    nome = "Google"

    def endereco(self, texto: str) -> str:
        """Pesquisa em português de Portugal, com as páginas de Portugal primeiro."""
        return "https://www.google.pt/search?" + urlencode({"q": " ".join(texto.split()), "hl": "pt-PT", "gl": "pt"})
