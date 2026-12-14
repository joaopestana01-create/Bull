"""Testes offline das transformações da aba de gráficos."""
import numpy as np
import pandas as pd
import pytest

from core.chartdata import (allocation, convert, history_points, latest_rate, market_open, quarterly_table, rebase,
                            return_correlation, slice_period)


def _daily(values, start="2025-01-01", tz="America/New_York"):
    idx = pd.date_range(start, periods=len(values), freq="D", tz=tz)
    return pd.Series(values, index=idx, dtype=float)


def test_slice_period():
    s = _daily(range(800), start="2024-06-01")
    assert slice_period(s, "Máx") is s
    assert slice_period(s, "1M").index[0] >= s.index[-1] - pd.DateOffset(months=1)
    three = slice_period(s, "3M")
    assert three.index[0] >= s.index[-1] - pd.DateOffset(months=3) > s.index[0]
    assert len(slice_period(s, "1M")) < len(three) < len(slice_period(s, "6M"))
    ytd = slice_period(s, "YTD")
    assert ytd.index[0].month == 1 and ytd.index[0].day == 1 and ytd.index[0].year == s.index[-1].year


def test_period_selector_order():
    from core.chartdata import PERIODS
    assert list(PERIODS)[:7] == ["1D", "1S", "1M", "3M", "6M", "1A", "5A"]
    assert {"YTD", "Máx"} <= set(PERIODS)


def test_rebase():
    assert list(rebase(pd.Series([50.0, 75.0, 25.0]))) == [100, 150, 50]
    assert rebase(pd.Series([], dtype=float)) is None


def test_convert_usd_brl_uses_same_or_previous_day_rate():
    prices = _daily([10.0, 10.0, 10.0], start="2026-11-20")           # 20, 21, 22/11 (NY)
    fx = pd.Series([5.0, 6.0], index=pd.to_datetime(["2026-11-20", "2026-11-22"]).tz_localize("Europe/London"))
    brl = convert(prices, "USD", "BRL", fx)
    assert list(brl) == [50.0, 50.0, 60.0]                               # 21/11 sem cotação → usa a de 20/11
    assert list(convert(brl, "BRL", "USD", fx)) == pytest.approx([10.0, 10.0, 10.0])


def test_convert_unsupported_currency_is_nd():
    assert convert(_daily([1.0]), "EUR", "BRL", pd.Series([5.0], index=pd.to_datetime(["2025-01-01"]))) is None
    assert latest_rate("KRW", "BRL", None) is None
    assert list(convert(_daily([1.0, 2.0]), "USD", "USD", None)) == [1.0, 2.0]


def test_correlation():
    rng = np.random.default_rng(0)
    a = _daily(100 + np.cumsum(rng.normal(size=60)))
    corr = return_correlation({"A": a, "B": a * 2, "C": _daily(100 + np.cumsum(rng.normal(size=60)))})
    assert corr.loc["A", "B"] == pytest.approx(1.0)
    assert abs(corr.loc["A", "C"]) < 0.5
    assert return_correlation({"A": a}) is None
    assert return_correlation({"A": a.iloc[:5], "B": a.iloc[:5]}) is None  # poucos pontos → N/D


def test_quarterly_table_yoy_only_when_prior_year_exists():
    cols = pd.to_datetime(["2025-07-31", "2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31", "2026-10-31"])
    q = pd.DataFrame({c: v for c, v in zip(cols, [[46.7, 26.4], [57.0, 31.9], [68.1, 43.0], [81.6, 58.3],
                                                    [96.2, 59.7], [None, None]])},
                     index=["Total Revenue", "Net Income"])
    rows = quarterly_table(q)
    assert [r["trimestre"] for r in rows] == ["2025-07-31", "2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31"]
    assert rows[-1]["yoy_receita"] == pytest.approx(96.2 / 46.7 - 1)
    assert all(r["yoy_receita"] is None for r in rows[:-1])  # sem o trimestre de 1 ano antes
    assert rows[0]["margem_bruta"] is None                    # sem lucro bruto nos dados


def test_market_open():
    ny = "America/New_York"
    assert market_open(pd.Timestamp("2026-11-23 10:00", tz=ny))       # segunda
    assert not market_open(pd.Timestamp("2026-11-23 16:00", tz=ny))
    assert not market_open(pd.Timestamp("2026-11-22 12:00", tz=ny))   # domingo


def _entry(saved, ticker, price, score):
    return {"salvo_em": saved, "analises": {"valuation": {"resultado": {"linhas": [
        {"ticker": ticker, "preco": price, "score": score, "moeda": "USD"}]}}}}


def test_history_points_keeps_last_of_each_day():
    entries = [_entry("2026-11-20T10:00:00-03:00", "NVDA", 145.0, 0.07),
               _entry("2026-11-20T18:00:00-03:00", "NVDA", 125.5, 0.08),
               _entry("2026-11-23T12:00:00-03:00", "NVDA", 165.0, 0.10),
               _entry("2026-11-23T12:00:00-03:00", "AMD", 400.0, 0.30),
               {"salvo_em": "2026-11-23", "origem": "conversa", "analises": {"valuation": {"resumo_md": "x"}}}]
    pts = history_points(entries, "NVDA")
    assert [(p["data"], p["preco"]) for p in pts] == [("2026-11-20", 125.5), ("2026-11-23", 165.0)]


def test_allocation():
    assert allocation({}, {}) is None
    a = allocation({"NVDA": {"pct_carteira": 20}, "PETR4.SA": {"pct_carteira": 30}, "AMD": {"pct_carteira": None}},
                   {"NVDA": "USD", "PETR4.SA": "BRL"})
    assert a["total"] == 50
    assert {r["rotulo"]: r["pct"] for r in a["por_moeda"]} == {"BRL": 30, "USD": 20, "Não cadastrado": 50}
