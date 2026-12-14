"""Transformações de dados para a aba de gráficos: funções puras (sem rede, sem Streamlit), testáveis.

Regra: quando algo não pode ser calculado, devolve None; o gráfico mostra "N/D".
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from core.metrics import is_num, safe_div

# rótulo → (period do yfinance, interval, é intradiário?)
PERIODS = {
    "1D": ("1d", "5m", True),
    "1S": ("5d", "30m", True),   # uma semana = 5 pregões
    "1M": (None, "1d", False),
    "3M": (None, "1d", False),
    "6M": (None, "1d", False),
    "1A": (None, "1d", False),
    "5A": (None, "1d", False),
    "YTD": (None, "1d", False),
    "Máx": (None, "1d", False),
}
SUPPORTED_CCY = {"USD", "BRL"}
MIN_CORR_POINTS = 10
NYSE_OPEN, NYSE_CLOSE = dt.time(9, 30), dt.time(16, 0)


def slice_period(df: pd.DataFrame | pd.Series, label: str):
    """Recorta uma série diária para o período escolhido (1M, 3M, 6M, YTD, 1A, 5A, Máx)."""
    if df is None or len(df) == 0 or label == "Máx":
        return df
    end = df.index[-1]
    offsets = {"1M": pd.DateOffset(months=1), "3M": pd.DateOffset(months=3), "6M": pd.DateOffset(months=6),
               "1A": pd.DateOffset(years=1), "5A": pd.DateOffset(years=5)}
    if label == "YTD":
        start = pd.Timestamp(year=end.year, month=1, day=1, tz=end.tz)
    else:
        start = end - offsets[label]
    return df[df.index >= start]


def rebase(series: pd.Series, base: float = 100.0) -> pd.Series | None:
    s = series.dropna()
    if s.empty or s.iloc[0] == 0:
        return None
    return base * s / s.iloc[0]


def _dates(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    idx = index.tz_localize(None) if index.tz is not None else index
    return pd.DatetimeIndex(idx).normalize()


def fx_factors(index: pd.DatetimeIndex, from_ccy: str, to_ccy: str, usdbrl: pd.Series | None) -> pd.Series | None:
    """Multiplicador para levar valores de `from_ccy` para `to_ccy` em cada ponto do índice (só USD↔BRL).

    usdbrl: fechamentos diários de USDBRL=X (reais por dólar). Usa a cotação do mesmo dia ou a anterior.
    """
    if from_ccy == to_ccy:
        return pd.Series(1.0, index=index)
    if {from_ccy, to_ccy} != SUPPORTED_CCY or usdbrl is None or usdbrl.dropna().empty:
        return None
    fx = usdbrl.dropna()
    fx = pd.Series(fx.values, index=_dates(fx.index)).groupby(level=0).last()
    target = _dates(index)
    rate = fx.reindex(fx.index.union(target)).ffill().bfill().reindex(target)
    rate = pd.Series(rate.values, index=index)
    return rate if from_ccy == "USD" else 1 / rate


def convert(series: pd.Series, from_ccy: str, to_ccy: str, usdbrl: pd.Series | None) -> pd.Series | None:
    factors = fx_factors(series.index, from_ccy, to_ccy, usdbrl)
    return None if factors is None else series * factors


def latest_rate(from_ccy: str, to_ccy: str, usdbrl: pd.Series | None) -> float | None:
    if from_ccy == to_ccy:
        return 1.0
    if {from_ccy, to_ccy} != SUPPORTED_CCY or usdbrl is None or usdbrl.dropna().empty:
        return None
    last = float(usdbrl.dropna().iloc[-1])
    return last if from_ccy == "USD" else 1 / last


def return_correlation(closes: dict[str, pd.Series]) -> pd.DataFrame | None:
    """Correlação dos retornos entre ativos, só nos instantes em que todos têm preço."""
    if len(closes) < 2:
        return None
    frame = pd.concat({k: v.pct_change() for k, v in closes.items()}, axis=1, join="inner").dropna()
    if len(frame) < MIN_CORR_POINTS:
        return None
    corr = frame.corr()
    corr.attrs["pontos"] = len(frame)
    return corr


def quarterly_table(q_income: pd.DataFrame | None, n: int = 8) -> list[dict]:
    """Receita, lucro líquido e margens dos até `n` últimos trimestres com receita, em ordem cronológica.

    yoy_* = variação vs. o trimestre ~1 ano antes (None se esse trimestre não estiver nos dados).
    """
    if q_income is None or "Total Revenue" not in q_income.index:
        return []
    def row(name, col):
        if name not in q_income.index:
            return None
        v = pd.to_numeric(q_income.at[name, col], errors="coerce")
        return float(v) if is_num(v) else None
    cols = sorted(c for c in q_income.columns if row("Total Revenue", c) is not None)
    data = {c: {"trimestre": pd.Timestamp(c).date().isoformat(), "receita": row("Total Revenue", c),
                "lucro": row("Net Income", c), "bruto": row("Gross Profit", c),
                "operacional": row("Operating Income", c)} for c in cols}
    out = []
    for c in cols[-n:]:
        d = dict(data[c])
        prior = [p for p in cols if 345 <= (pd.Timestamp(c) - pd.Timestamp(p)).days <= 385]
        p = data[prior[0]] if prior else None
        d["yoy_receita"] = safe_div(d["receita"] - p["receita"], abs(p["receita"])) if p and p["receita"] else None
        d["yoy_lucro"] = (safe_div(d["lucro"] - p["lucro"], abs(p["lucro"]))
                          if p and is_num(p["lucro"]) and is_num(d["lucro"]) and p["lucro"] else None)
        d["margem_bruta"] = safe_div(d["bruto"], d["receita"])
        d["margem_operacional"] = safe_div(d["operacional"], d["receita"])
        out.append(d)
    return out


def market_open(now_ny: pd.Timestamp) -> bool:
    """Pregão regular da NYSE (seg–sex, 9h30–16h de Nova York). Não considera feriados."""
    return now_ny.weekday() < 5 and NYSE_OPEN <= now_ny.time() < NYSE_CLOSE


def history_points(entries: list[dict], ticker: str) -> list[dict]:
    """Preço e Score Valor/Crescimento de `ticker` em cada dia com análise salva (a última do dia vale)."""
    by_day: dict[str, dict] = {}
    for e in sorted(entries, key=lambda e: e.get("salvo_em", "")):
        rows = (((e.get("analises") or {}).get("valuation") or {}).get("resultado") or {}).get("linhas") or []
        for r in rows:
            if r.get("ticker") == ticker and (is_num(r.get("preco")) or is_num(r.get("score"))):
                day = (e.get("salvo_em") or "")[:10]
                by_day[day] = {"data": day, "preco": r.get("preco"), "score": r.get("score"),
                               "moeda": r.get("moeda"), "salvo_em": e.get("salvo_em")}
    return [by_day[d] for d in sorted(by_day)]


def allocation(positions: dict, currencies: dict[str, str | None]) -> dict | None:
    """Alocação a partir do % da carteira cadastrado em rules.json. None se nada foi cadastrado."""
    items = [(t, float(p["pct_carteira"])) for t, p in (positions or {}).items()
             if is_num(p.get("pct_carteira")) and p["pct_carteira"] > 0]
    if not items:
        return None
    total = sum(v for _, v in items)
    by_stock = [{"rotulo": t, "pct": v} for t, v in sorted(items, key=lambda x: -x[1])]
    by_ccy: dict[str, float] = {}
    for t, v in items:
        ccy = currencies.get(t) or "N/D"
        by_ccy[ccy] = by_ccy.get(ccy, 0) + v
    by_currency = [{"rotulo": c, "pct": v} for c, v in sorted(by_ccy.items(), key=lambda x: -x[1])]
    if total < 100:
        rest = {"rotulo": "Não cadastrado", "pct": 100 - total}
        by_stock.append(rest)
        by_currency.append(dict(rest))
    return {"por_ativo": by_stock, "por_moeda": by_currency, "total": total}
