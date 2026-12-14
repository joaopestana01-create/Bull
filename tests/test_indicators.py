"""Testes offline dos indicadores, múltiplos históricos e backtest."""
import numpy as np
import pandas as pd
import pytest

from core.indicators import annual_multiples, drawdown_from_high, ma_cross_backtest, rsi, sma


def _series(values, start="2020-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_sma():
    s = sma(_series([1, 2, 3, 4, 5]), 3)
    assert s.isna().sum() == 2 and s.iloc[-1] == pytest.approx(4.0)


def test_rsi_extremes_and_known_value():
    assert rsi(_series(range(1, 40))).iloc[-1] == pytest.approx(100.0)   # só altas
    assert rsi(_series(range(40, 1, -1))).iloc[-1] == pytest.approx(0.0)  # só quedas
    # Exemplo clássico de Wilder (StockCharts): 14 variações → RSI 70,46 no 15º fechamento
    # (a tabela publicada mostra 70,53 porque arredonda as médias para 0,24 e 0,10 antes de dividir)
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    assert rsi(_series(closes)).iloc[-1] == pytest.approx(70.46, abs=0.01)


def test_drawdown_from_high():
    d = drawdown_from_high(_series([100, 200, 150]))
    assert d["maxima"] == 200 and d["queda"] == pytest.approx(-0.25)


def test_backtest_has_no_lookahead():
    # Sobe 1%/dia por 300 dias, cai 30% num único dia. A regra só sai NO DIA SEGUINTE ao fechamento abaixo
    # da média, então leva a queda inteira, igual a comprar e segurar.
    prices = list(100 * 1.01 ** np.arange(300)) + [100 * 1.01 ** 299 * 0.7]
    r = ma_cross_backtest(_series(prices), window=200, years=5)
    assert r["estrategia"][-1] == pytest.approx(r["comprar_e_segurar"][-1])


def test_backtest_avoids_a_slow_decline():
    prices = list(100 * 1.01 ** np.arange(300)) + list(100 * 1.01 ** 299 * 0.99 ** np.arange(1, 301))
    r = ma_cross_backtest(_series(prices), window=200, years=5)
    stats = r["estatisticas"]
    assert stats["estrategia"]["retorno_total"] > stats["comprar_e_segurar"]["retorno_total"]
    assert stats["estrategia"]["max_drawdown"] > stats["comprar_e_segurar"]["max_drawdown"]  # menos negativo
    assert 0 < stats["estrategia"]["tempo_comprado"] < 1


def test_backtest_needs_enough_history():
    assert ma_cross_backtest(_series(range(1, 100)), window=200) is None


def _frames(shares_old=24.9e9):
    cols = pd.to_datetime(["2026-01-31", "2025-01-31"])
    income = pd.DataFrame({cols[0]: [200.0e9, 140.0e9, 24.5e9], cols[1]: [130.0e9, 85.0e9, shares_old]},
                          index=["Total Revenue", "EBITDA", "Diluted Average Shares"])
    balance = pd.DataFrame({cols[0]: [10e9, 60e9], cols[1]: [9e9, 40e9]},
                           index=["Total Debt", "Cash Cash Equivalents And Short Term Investments"])
    close = _series([100.0] * 600, start="2023-06-01")
    return income, balance, close


def test_annual_multiples():
    income, balance, close = _frames()
    rows = annual_multiples(income, balance, close)
    assert [r["ano_fiscal"] for r in rows] == ["2026-01-31", "2025-01-31"]
    assert rows[0]["ps"] == pytest.approx(100 * 24.5e9 / 200e9)
    assert rows[0]["ev_ebitda"] == pytest.approx((100 * 24.5e9 + 10e9 - 60e9) / 140e9)


def test_annual_multiples_guards_against_unadjusted_split():
    income, balance, close = _frames(shares_old=2.49e9)  # contagem antiga 10x menor
    rows = annual_multiples(income, balance, close)
    assert rows[1]["ps"] is None and rows[1]["aviso"]
