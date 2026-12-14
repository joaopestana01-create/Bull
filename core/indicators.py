"""Indicadores técnicos, múltiplos históricos e backtest: funções puras, sem rede nem Streamlit."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from core.metrics import is_num, safe_div

TRADING_DAYS_YEAR = 252
SPLIT_GUARD = 1.8  # contagem de ações 1,8x diferente da atual: possível desdobramento não ajustado → N/A


def sma(close: pd.Series, window: int) -> pd.Series:
    return close.rolling(window, min_periods=window).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """RSI de Wilder: médias iniciais simples das primeiras `period` variações, depois
    média = (média anterior × (period − 1) + valor atual) ÷ period."""
    delta = close.diff().to_numpy()
    gains, losses = np.clip(delta, 0, None), np.clip(-delta, 0, None)
    out = np.full(len(close), np.nan)
    if len(close) <= period:
        return pd.Series(out, index=close.index)
    avg_gain, avg_loss = gains[1:period + 1].mean(), losses[1:period + 1].mean()
    for i in range(period, len(close)):
        if i > period:
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return pd.Series(out, index=close.index)


def drawdown_from_high(close: pd.Series, window: int = TRADING_DAYS_YEAR) -> dict | None:
    """Quanto o último fechamento está abaixo da máxima de fechamento da janela (52 semanas)."""
    recent = close.dropna().iloc[-window:]
    if recent.empty:
        return None
    high_date = recent.idxmax()
    high, last = float(recent.max()), float(recent.iloc[-1])
    return {"preco": last, "data_preco": _iso(recent.index[-1]), "maxima": high, "data_maxima": _iso(high_date),
            "queda": safe_div(last - high, high)}


def _iso(ts) -> str:
    return pd.Timestamp(ts).date().isoformat()


def _row(df: pd.DataFrame | None, names: list[str], col) -> float | None:
    if df is None or col not in df.columns:
        return None
    for name in names:
        if name in df.index:
            v = pd.to_numeric(df.at[name, col], errors="coerce")
            if is_num(v):
                return float(v)
    return None


def annual_multiples(income: pd.DataFrame | None, balance: pd.DataFrame | None, close: pd.Series | None) -> list[dict]:
    """P/S e EV/EBITDA em cada fechamento de ano fiscal (mais recente primeiro).

    market cap = preço de fechamento no fim do ano fiscal × ações diluídas médias do ano
    EV         = market cap + dívida total − caixa e aplicações de curto prazo
    """
    if income is None or close is None or close.empty:
        return []
    close = close.dropna()
    idx = close.index.tz_localize(None) if close.index.tz is not None else close.index
    close = pd.Series(close.values, index=idx)
    shares_latest = None
    out = []
    for col in sorted(income.columns, reverse=True):
        revenue = _row(income, ["Total Revenue"], col)
        shares = _row(income, ["Diluted Average Shares", "Basic Average Shares"], col)
        if revenue is None or shares is None:
            continue
        shares_latest = shares_latest or shares
        prior = close[close.index <= pd.Timestamp(col)]
        if prior.empty:
            continue
        price = float(prior.iloc[-1])
        row = {"ano_fiscal": _iso(col), "data_preco": _iso(prior.index[-1]), "preco": price, "acoes": shares,
               "receita": revenue, "ps": None, "ev_ebitda": None, "aviso": None}
        if max(shares, shares_latest) / min(shares, shares_latest) > SPLIT_GUARD:
            row["aviso"] = "contagem de ações incompatível (possível desdobramento não ajustado)"
            out.append(row)
            continue
        mcap = price * shares
        row["ps"] = safe_div(mcap, revenue)
        debt = _row(balance, ["Total Debt"], col)
        cash = _row(balance, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"], col)
        ebitda = _row(income, ["EBITDA", "Normalized EBITDA"], col)
        if debt is not None and cash is not None and ebitda is not None and ebitda > 0:
            row["ev_ebitda"] = safe_div(mcap + debt - cash, ebitda)
        out.append(row)
    return out


def average(values: list) -> float | None:
    nums = [float(v) for v in values if is_num(v)]
    return sum(nums) / len(nums) if nums else None


def max_drawdown(curve: pd.Series) -> float | None:
    if curve is None or curve.empty:
        return None
    return float((curve / curve.cummax() - 1).min())


def cagr(curve: pd.Series) -> float | None:
    if curve is None or len(curve) < 2 or curve.iloc[0] <= 0:
        return None
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    if years <= 0:
        return None
    return float((curve.iloc[-1] / curve.iloc[0]) ** (1 / years) - 1)


def ma_cross_backtest(close: pd.Series, window: int = 200, years: int = 5, base: float = 100.0) -> dict | None:
    """Regra: comprado no dia seguinte a um fechamento acima da média de `window` dias; fora (caixa, sem rendimento)
    no dia seguinte a um fechamento abaixo. Comparada com comprar e segurar. Sem custos nem impostos.

    O sinal de hoje só vale a partir de amanhã (shift de 1 dia), para não usar informação do futuro.
    """
    close = close.dropna()
    if len(close) < window + 2:
        return None
    ma = sma(close, window)
    signal = (close > ma).astype(float).where(ma.notna())
    position = signal.shift(1)
    start = close.index[-1] - pd.DateOffset(years=years)
    mask = (close.index >= start) & position.notna()
    if mask.sum() < 2:
        return None
    rets = close.pct_change()[mask]
    pos = position[mask]
    first_day = rets.index[0]
    rets.iloc[0] = 0.0  # a curva começa em `base` no primeiro dia
    hold = base * (1 + rets).cumprod()
    strategy = base * (1 + rets * pos).cumprod()
    trades = int((pos.diff().fillna(0) != 0).sum()) + int(pos.iloc[0] == 1)
    return {
        "inicio": _iso(first_day),
        "fim": _iso(rets.index[-1]),
        "janela": window,
        "datas": [_iso(d) for d in rets.index],
        "estrategia": [float(v) for v in strategy],
        "comprar_e_segurar": [float(v) for v in hold],
        "estatisticas": {
            "estrategia": _stats(strategy, base) | {"operacoes": trades, "tempo_comprado": float(pos.mean())},
            "comprar_e_segurar": _stats(hold, base) | {"operacoes": 1, "tempo_comprado": 1.0},
        },
    }


def _stats(curve: pd.Series, base: float) -> dict:
    total = curve.iloc[-1] / base - 1
    return {"retorno_total": float(total) if math.isfinite(total) else None, "cagr": cagr(curve),
            "max_drawdown": max_drawdown(curve), "valor_final": float(curve.iloc[-1])}
