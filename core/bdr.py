"""BDRs (B3): os fundamentos vêm do ativo-objeto americano; o BDR fornece só a cotação em BRL."""
from __future__ import annotations

import re

import yfinance as yf

# Código B3 de BDR: 4 caracteres + 31..35 (ex.: NVDC34.SA). Ações locais (PETR4) e units (TAEE11) não casam.
BDR_PATTERN = re.compile(r"^[A-Z0-9]{4}3[1-5]\.SA$")

# Mapeamentos fixos para os casos mais comuns; os demais são resolvidos pela busca do Yahoo.
KNOWN = {
    "NVDC34.SA": "NVDA",
    "AAPL34.SA": "AAPL",
    "MSFT34.SA": "MSFT",
    "AMZO34.SA": "AMZN",
    "GOGL34.SA": "GOOGL",
    "TSLA34.SA": "TSLA",
}

US_EXCHANGES = {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS"}


def is_bdr(symbol: str) -> bool:
    return bool(BDR_PATTERN.match(symbol.strip().upper()))


def resolve(symbol: str, quote_info: dict) -> str | None:
    """Encontra o ticker americano do ativo-objeto; None se não houver correspondência segura."""
    symbol = symbol.strip().upper()
    if symbol in KNOWN:
        return KNOWN[symbol]
    name = quote_info.get("longName") or quote_info.get("shortName")
    if not name:
        return None
    try:
        quotes = yf.Search(name, max_results=8).quotes
    except Exception:
        return None
    for q in quotes:
        if q.get("quoteType") == "EQUITY" and q.get("exchange") in US_EXCHANGES:
            return q.get("symbol")
    return None
