"""Sugestão automática de pares pela indústria (ou setor) do Yahoo Finance."""
from __future__ import annotations

import yfinance as yf

from core.data import Snapshot

_cache: dict[str, list[str]] = {}


def _ranked_companies(snap: Snapshot) -> list[str]:
    if snap.symbol in _cache:
        return _cache[snap.symbol]
    found: list[str] = []
    for info_key, cls in (("industryKey", yf.Industry), ("sectorKey", yf.Sector)):
        key = snap.info.get(info_key)
        if not key:
            continue
        try:
            df = cls(key).top_companies
        except Exception:
            continue
        if df is not None and not df.empty:
            found = [s for s in df.index if isinstance(s, str) and s.upper() != snap.symbol]
            if found:
                break
    _cache[snap.symbol] = found
    return found


def suggest(snap: Snapshot, n: int) -> list[str]:
    """Os `n` maiores pares da mesma indústria por peso de mercado (lista vazia se não houver)."""
    return _ranked_companies(snap)[:n]


def parse(raw: str, exclude: str = "") -> list[str]:
    """'amd, avgo  intc' → ['AMD', 'AVGO', 'INTC'] (sem repetidos nem o próprio ativo)."""
    out: list[str] = []
    for token in raw.replace(";", ",").replace(" ", ",").split(","):
        t = token.strip().upper()
        if t and t != exclude.upper() and t not in out:
            out.append(t)
    return out
