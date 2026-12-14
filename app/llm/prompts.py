"""Prompts guardados em ficheiros (prompts/*.txt), iguais para todos os motores."""
from __future__ import annotations

from functools import lru_cache

from ..infra.config import PROMPTS_DIR


@lru_cache(maxsize=None)
def _load(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8")


def system() -> str:
    return _load("sistema")


def render(name: str, **kwargs) -> str:
    return _load(name).format(**kwargs)


def reload() -> None:
    _load.cache_clear()
