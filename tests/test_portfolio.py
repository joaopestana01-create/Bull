"""Carteira em R$ vs. CDI: acumulação do CDI, conversão de moeda, buy-and-hold e separação ação/câmbio."""
import datetime as dt

import pandas as pd
import pytest

from core import portfolio as p


def _s(values, start="2026-01-05", tz=None):
    idx = pd.bdate_range(start, periods=len(values), tz=tz)
    return pd.Series(values, index=idx, dtype=float)


def test_parse_sgs_and_bad_rows():
    rates = p.parse_sgs([{"data": "02/01/2026", "valor": "0.05"}, {"data": "05/01/2026", "valor": "0.06"},
                         {"data": "xx", "valor": "1"}, {"valor": "2"}])
    assert list(rates.index.date) == [dt.date(2026, 1, 2), dt.date(2026, 1, 5)]
    assert rates.iloc[1] == pytest.approx(0.06)
    assert p.parse_sgs([]) is None


def test_cdi_factor_compounds_days_after_start_through_end():
    rates = _s([0.05, 0.05, 0.05, 0.05])  # 05 a 08/01
    assert p.cdi_factor(rates, "2026-01-05", "2026-01-08") == pytest.approx(1.0005 ** 3)
    assert p.cdi_factor(rates, "2026-01-04", "2026-01-08") == pytest.approx(1.0005 ** 4)
    assert p.cdi_factor(rates, "2026-01-08", "2026-01-08") is None


def test_cdi_index_base_100_and_forward_fill_on_weekends():
    rates = _s([0.1, 0.1, 0.1])  # seg a qua
    dates = pd.DatetimeIndex(pd.date_range("2026-01-05", "2026-01-10"))
    idx = p.cdi_index(rates, dates, "2026-01-05")
    assert idx.iloc[0] == pytest.approx(100.0)
    assert idx.loc["2026-01-07"] == pytest.approx(100 * 1.001 ** 2)
    assert idx.loc["2026-01-10"] == idx.loc["2026-01-07"]  # sábado repete quarta


def test_daily_drops_timezone_and_time():
    s = p.daily(pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-01-05 09:30", "2026-01-06 09:30"]).tz_localize(
        "America/New_York")))
    assert s.index.tz is None and s.index[0] == pd.Timestamp("2026-01-05")


def test_to_brl_uses_same_or_previous_day_rate():
    prices = _s([10.0, 11.0, 12.0])               # 05, 06, 07/01
    fx = pd.Series([5.0, 5.5], index=pd.to_datetime(["2026-01-05", "2026-01-07"]))
    brl = p.to_brl(prices, "USD", fx)
    assert list(brl) == [50.0, 55.0, 66.0]        # 06/01 usa o câmbio de 05/01
    assert p.to_brl(prices, "BRL", None).equals(prices)
    assert p.to_brl(prices, "EUR", fx) is None


def test_buy_and_hold_weights_and_renormalization():
    a, b = _s([10, 20, 20]), _s([10, 10, 5])
    idx = p.buy_and_hold({"A": a, "B": b}, {"A": 60, "B": 40}, "2026-01-05")
    assert idx.iloc[0] == pytest.approx(100)
    assert idx.iloc[-1] == pytest.approx(100 * (0.6 * 2 + 0.4 * 0.5))
    only_a = p.buy_and_hold({"A": a, "B": None}, {"A": 30, "B": 70}, "2026-01-05")
    assert only_a.iloc[-1] == pytest.approx(200)  # B sem preço: A vira 100% da carteira
    assert p.buy_and_hold({"A": a}, {"A": 0}, "2026-01-05") is None


def test_split_return_stock_and_currency():
    r = p.split_return(100, 120, 5.0, 5.5)
    assert r["acao"] == pytest.approx(0.20) and r["cambio"] == pytest.approx(0.10)
    assert r["total"] == pytest.approx(1.2 * 1.1 - 1)
    assert r["combinado"] == pytest.approx(0.02)
    brl = p.split_return(30, 27)
    assert brl["cambio"] == 0 and brl["total"] == pytest.approx(-0.10)
    assert p.split_return(None, 10, 5, 5)["total"] is None
    assert p.split_return(10, 12, None, 5.0)["acao"] == pytest.approx(0.2)


def test_position_row_with_and_without_purchase_date():
    from analyses.portfolio_cdi import _position_row
    close = _s([100, 110, 120, 130])               # 05 a 08/01
    fx = _s([5.0, 5.0, 5.2, 5.5])
    rates = _s([0.05, 0.05, 0.05, 0.05])
    today, chart_start = dt.date(2026, 1, 8), dt.date(2026, 1, 6)
    bought = _position_row("X", {"preco_medio": 104.0, "data_compra": "2026-01-05", "pct_carteira": 50},
                           close, "USD", fx, rates, chart_start, today)
    assert bought["base"] == "preço médio" and bought["preco_inicial"] == 104.0
    assert bought["acao"] == pytest.approx(130 / 104 - 1) and bought["cambio"] == pytest.approx(0.10)
    assert bought["cdi"] == pytest.approx(1.0005 ** 3 - 1)
    no_date = _position_row("X", {"preco_medio": 104.0, "pct_carteira": 50}, close, "USD", fx, rates,
                            chart_start, today)
    assert no_date["sem_data"] and no_date["base"] == "fechamento" and no_date["preco_inicial"] == 110
    b3 = _position_row("PETR4.SA", {"pct_carteira": 10}, close, "BRL", fx, rates, chart_start, today)
    assert b3["cambio"] == 0 and b3["total"] == pytest.approx(130 / 110 - 1)
    missing = _position_row("ZZZ", {}, None, None, fx, rates, chart_start, today)
    assert missing["motivo"]


def test_period_return_and_sgs_windows():
    assert p.period_return(pd.Series([100.0, 110.0])) == pytest.approx(0.10)
    wins = p.sgs_windows(dt.date(2014, 3, 1), dt.date(2026, 12, 11))
    assert wins[0][0] == dt.date(2014, 3, 1) and wins[-1][1] == dt.date(2026, 12, 11)
    assert all((b - a).days < 366 * 5 for a, b in wins)
    assert all(wins[i][1] + dt.timedelta(days=1) == wins[i + 1][0] for i in range(len(wins) - 1))
