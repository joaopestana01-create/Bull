"""Carteira em reais vs. CDI e S&P 500: funções puras (sem rede, sem Streamlit), testadas em tests/test_portfolio.py.

Convenções:
- Séries diárias com índice de datas sem fuso (`daily`), para alinhar bolsa americana, câmbio e CDI.
- CDI: série 12 do SGS do Banco Central = taxa do dia em % (ex.: 0,050788 = 0,050788% no dia).
  O fator acumulado de um período multiplica (1 + taxa/100) de cada dia útil DEPOIS da data inicial
  até a data final, inclusive.
- Retorno em R$ de um ativo em dólar: (1 + ação) × (1 + câmbio) − 1. A diferença entre esse total e a
  soma ação + câmbio é o "efeito combinado" (ação × câmbio).
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from core.metrics import is_num

BASE = 100.0


def daily(series: pd.Series | None) -> pd.Series | None:
    """Mesma série indexada por data (sem fuso, sem hora), ordenada, um valor por dia."""
    if series is None or len(series) == 0:
        return None
    s = pd.to_numeric(series, errors="coerce").dropna()
    idx = pd.DatetimeIndex(s.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    s.index = idx.normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s if not s.empty else None


def parse_sgs(records: list[dict]) -> pd.Series | None:
    """Resposta JSON do SGS ([{"data": "dd/mm/aaaa", "valor": "0.05"}]) → série de taxas diárias em %."""
    rows = {}
    for r in records or []:
        try:
            rows[pd.Timestamp(dt.datetime.strptime(r["data"], "%d/%m/%Y"))] = float(r["valor"])
        except (KeyError, TypeError, ValueError):
            continue
    return daily(pd.Series(rows, dtype=float)) if rows else None


def value_on(series: pd.Series | None, date) -> float | None:
    """Último valor da série na data ou antes dela (fins de semana e feriados usam o dia útil anterior)."""
    if series is None:
        return None
    before = series[series.index <= pd.Timestamp(date)]
    return float(before.iloc[-1]) if len(before) else None


def cdi_factor(rates: pd.Series | None, start, end) -> float | None:
    """Fator acumulado do CDI entre `start` (exclusive) e `end` (inclusive). 1,10 = +10%."""
    if rates is None:
        return None
    window = rates[(rates.index > pd.Timestamp(start)) & (rates.index <= pd.Timestamp(end))]
    if window.empty:
        return None
    return float((1 + window / 100).prod())


def cdi_index(rates: pd.Series | None, dates: pd.DatetimeIndex, start) -> pd.Series | None:
    """CDI acumulado desde `start`, base 100, nas `dates` pedidas (dias sem taxa repetem o anterior)."""
    if rates is None:
        return None
    window = rates[rates.index > pd.Timestamp(start)]
    if window.empty:
        return None
    acc = BASE * (1 + window / 100).cumprod()
    acc.loc[pd.Timestamp(start)] = BASE
    return acc.sort_index().reindex(dates, method="ffill")


def to_brl(prices: pd.Series | None, currency: str | None, usdbrl: pd.Series | None) -> pd.Series | None:
    """Preços em R$: BRL fica como está; USD × câmbio do mesmo dia (ou do dia útil anterior); outras = None."""
    if prices is None:
        return None
    if currency == "BRL":
        return prices
    if currency != "USD" or usdbrl is None:
        return None
    fx = usdbrl.reindex(prices.index.union(usdbrl.index)).ffill().reindex(prices.index)
    out = (prices * fx).dropna()
    return out if not out.empty else None


def buy_and_hold(prices: dict[str, pd.Series], weights: dict[str, float], start) -> pd.Series | None:
    """Carteira comprada em `start` com os pesos dados (normalizados para somar 100%), sem rebalancear. Base 100.

    `prices` já em R$. Ativos sem preço na data inicial ficam de fora (e os pesos dos demais são renormalizados).
    """
    start = pd.Timestamp(start)
    usable = {t: s for t, s in prices.items() if s is not None and weights.get(t, 0) > 0
              and value_on(s, start) is not None}
    if not usable:
        return None
    total = sum(weights[t] for t in usable)
    dates = sorted(set().union(*(s.index[s.index >= start] for s in usable.values())) | {start})
    idx = pd.DatetimeIndex(dates)
    value = pd.Series(0.0, index=idx)
    for t, s in usable.items():
        path = s.reindex(s.index.union(idx)).ffill().reindex(idx)
        value += weights[t] / total * path / value_on(s, start)
    return BASE * value


def split_return(p0, p1, fx0=None, fx1=None) -> dict:
    """Retorno em R$ separado em ação (moeda original) e câmbio. Sem câmbio (ativo em R$), câmbio = 0."""
    if not all(is_num(v) and v > 0 for v in (p0, p1)):
        return {"acao": None, "cambio": None, "combinado": None, "total": None}
    stock = p1 / p0 - 1
    if fx0 is None and fx1 is None:
        fx = 0.0
    elif is_num(fx0) and is_num(fx1) and fx0 > 0:
        fx = fx1 / fx0 - 1
    else:
        return {"acao": stock, "cambio": None, "combinado": None, "total": None}
    total = (1 + stock) * (1 + fx) - 1
    return {"acao": stock, "cambio": fx, "combinado": total - stock - fx, "total": total}


def period_return(index: pd.Series | None) -> float | None:
    if index is None:
        return None
    s = index.dropna()
    return float(s.iloc[-1] / s.iloc[0] - 1) if len(s) >= 2 and s.iloc[0] else None


def sgs_windows(start: dt.date, end: dt.date, years: int = 5) -> list[tuple[dt.date, dt.date]]:
    """Janelas para consultar o SGS (séries diárias aceitam no máximo 10 anos por consulta)."""
    out, cur = [], start
    while cur <= end:
        stop = min(dt.date(cur.year + years, cur.month, min(cur.day, 28)) - dt.timedelta(days=1), end)
        out.append((cur, stop))
        cur = stop + dt.timedelta(days=1)
    return out
