"""Contrato de uma análise. Cada prompt vira um módulo em analyses/ que expõe `ANALYSIS`."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from core.data import Snapshot


@dataclass(frozen=True)
class Analysis:
    key: str            # identificador estável (usado no dados.json)
    title: str          # nome da aba
    description: str    # uma linha exibida no topo da aba
    order: int          # posição da aba
    # run(ativo, pares) -> resultado JSON-serializável, sempre com "as_of" (data/hora dos dados)
    run: Callable[[Snapshot, list[Snapshot]], dict]
    # render(resultado, chave_unica) desenha a seção; também é usado para reexibir o histórico
    render: Callable[[dict, str], None]
    peer_count: int = 0          # quantos pares sugerir (0 = análise sem comparação)
    peer_label: str = "Pares"
