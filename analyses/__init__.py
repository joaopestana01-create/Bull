"""Registro automático: todo módulo deste pacote que define `ANALYSIS` vira uma aba do app."""
from __future__ import annotations

import importlib
import pkgutil

from analyses.base import Analysis


def load_all() -> list[Analysis]:
    found = []
    for module in pkgutil.iter_modules(__path__):
        if module.name.startswith("_") or module.name == "base":
            continue
        mod = importlib.import_module(f"{__name__}.{module.name}")
        analysis = getattr(mod, "ANALYSIS", None)
        if isinstance(analysis, Analysis):
            found.append(analysis)
    return sorted(found, key=lambda a: a.order)
