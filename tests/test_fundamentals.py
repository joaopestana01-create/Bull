"""DCF reverso, crescimento histórico e indicadores de qualidade (sem rede)."""
import pandas as pd
import pytest

from core import fundamentals as f

YEARS = pd.to_datetime(["2022-01-31", "2023-01-31", "2024-01-31", "2025-01-31", "2026-01-31"])


def _frame(rows: dict) -> pd.DataFrame:
    """Demonstrativo no formato do yfinance: linhas = contas, colunas = datas (mais recente primeiro)."""
    return pd.DataFrame(rows, index=YEARS).T[YEARS[::-1]]


# --- DCF reverso ----------------------------------------------------------------------------------------------
def test_dcf_value_by_hand():
    # 1 ano: FCF 110 → VP 100; perpetuidade 110/0,10 = 1100 → VP 1000; empresa 1100; − dívida 100; ÷ 10 ações
    assert f.dcf_value_per_share(100, 0.10, 0.10, 0.0, 100, 10, years=1) == pytest.approx(100.0)


@pytest.mark.parametrize("growth", [-0.2, 0.0, 0.07, 0.25, 0.6])
def test_implied_growth_recovers_the_growth_used_to_price(growth):
    price = f.dcf_value_per_share(5e9, growth, 0.10, 0.03, -2e9, 1e9)
    out = f.implied_growth(price, 5e9, -2e9, 1e9, 0.10, 0.03)
    assert out["motivo"] is None
    assert out["crescimento"] == pytest.approx(growth, abs=1e-5)


def test_implied_growth_rises_with_price_and_falls_with_discount_rate():
    base = f.implied_growth(100, 5e9, 0, 1e9)["crescimento"]
    assert f.implied_growth(150, 5e9, 0, 1e9)["crescimento"] > base
    assert f.implied_growth(100, 5e9, 0, 1e9, discount=0.08)["crescimento"] < base


@pytest.mark.parametrize("args, fragment", [
    ((100, -1e9, 0, 1e9), "negativo"),
    ((100, None, 0, 1e9), "faltam dados"),
    ((1e-6, 5e9, 0, 1e9), "caindo"),        # preço baixíssimo: nem −50%/ano chega lá
    ((1e9, 5e9, 0, 1e9), "nem com"),        # preço altíssimo
])
def test_implied_growth_nd_cases(args, fragment):
    out = f.implied_growth(*args)
    assert out["crescimento"] is None and fragment in out["motivo"]


def test_implied_growth_requires_discount_above_terminal():
    out = f.implied_growth(100, 5e9, 0, 1e9, discount=0.03, terminal=0.03)
    assert out["crescimento"] is None and "desconto" in out["motivo"]


# --- crescimento histórico ------------------------------------------------------------------------------------
def test_growth_history_uses_operating_revenue_when_total_revenue_is_missing():
    income = _frame({"Operating Revenue": [100, 110, 121, 133.1, 146.41]})
    cash = _frame({"Free Cash Flow": [10, 20, 40, 80, 160]})
    out = f.growth_history(income, cash)
    assert [r["ano_fiscal"] for r in out["anos"]] == [d.date().isoformat() for d in YEARS]
    assert out["anos"][0]["cresc_receita"] is None
    assert out["anos"][1]["cresc_receita"] == pytest.approx(0.10)
    assert out["receita"]["cagr"] == pytest.approx(0.10) and out["receita"]["anos"] == 4
    assert out["fcf"]["cagr"] == pytest.approx(1.0)


def test_growth_history_skips_years_without_data_and_negative_cagr_base():
    income = _frame({"Total Revenue": [None, 100, 120, 150, 200]})
    cash = _frame({"Operating Cash Flow": [5, -10, 20, 30, 50], "Capital Expenditure": [-1, -1, -2, -3, -5]})
    out = f.growth_history(income, cash)
    assert out["receita"]["anos"] == 3 and out["receita"]["cagr"] == pytest.approx((200 / 100) ** (1 / 3) - 1)
    assert out["anos"][1]["fcf"] == -11 and out["anos"][2]["cresc_fcf"] is None  # base negativa: sem taxa
    assert f.cagr(-5, 10, 2) is None and f.cagr(10, 10, 0) is None


# --- qualidade ------------------------------------------------------------------------------------------------
def test_roic_formula():
    income = _frame({"EBIT": [100, 100, 100, 100, 200], "Tax Rate For Calcs": [0.2, 0.2, 0.2, 0.2, 0.25]})
    balance = _frame({"Total Debt": [50] * 5, "Stockholders Equity": [600] * 5,
                      "Cash Cash Equivalents And Short Term Investments": [150] * 5})
    hist = f.roic_history(income, balance)
    assert len(hist) == 5
    assert hist[0]["roic"] == pytest.approx(100 * 0.8 / 500)
    assert hist[-1]["roic"] == pytest.approx(200 * 0.75 / 500)


def test_roic_uses_tax_provision_and_skips_nonpositive_capital():
    income = _frame({"EBIT": [100] * 5, "Tax Provision": [30] * 5, "Pretax Income": [100] * 5})
    balance = _frame({"Total Debt": [0] * 5, "Stockholders Equity": [100, 100, 100, 100, 50],
                      "Cash And Cash Equivalents": [0, 0, 0, 0, 80]})
    hist = f.roic_history(income, balance)
    assert hist[0]["roic"] == pytest.approx(0.70)
    assert hist[-1]["roic"] is None  # capital investido negativo: ROIC sem sentido


def test_fcf_conversion_last_year_and_three_year_sum():
    income = _frame({"Net Income": [10, 100, 100, 100, 200]})
    cash = _frame({"Free Cash Flow": [5, 80, 90, 100, 150]})
    out = f.fcf_conversion(income, cash)
    assert out["ultimo"] == pytest.approx(0.75)
    assert out["media"] == pytest.approx((90 + 100 + 150) / (100 + 100 + 200))
    loss = f.fcf_conversion(_frame({"Net Income": [1, 1, 1, 1, -5]}), cash)
    assert loss["ultimo"] is None


def test_net_debt_to_ebitda():
    assert f.net_debt_to_ebitda(300, 100, 100)["razao"] == pytest.approx(2.0)
    net_cash = f.net_debt_to_ebitda(10, 100, 50)
    assert net_cash["razao"] < 0 and f.status(net_cash["razao"], 1, 3, higher_is_better=False) == "green"
    assert f.net_debt_to_ebitda(300, 100, -5)["razao"] is None


def test_share_change_and_split_adjustment():
    balance = _frame({"Ordinary Shares Number": [None, 100, 99, 98, 97]})
    out = f.share_change(balance)
    assert out["variacao"] == pytest.approx(-0.03) and out["de"] == "2023-01-31"
    # contagem antiga não ajustada por um desdobramento 10:1 no meio do caminho
    raw = _frame({"Ordinary Shares Number": [None, 100, 100, 1000, 1010]})
    splits = pd.Series([10.0], index=pd.to_datetime(["2024-06-10"]).tz_localize("America/New_York"))
    adj = f.share_change(raw, splits)
    assert adj["variacao"] == pytest.approx(0.01) and "10:1" in adj["nota"]
    assert f.share_change(_frame({"Ordinary Shares Number": [None, None, None, 1, 1]}))["variacao"] is None


@pytest.mark.parametrize("value, expected", [(0.20, "green"), (0.10, "yellow"), (0.05, "red"), (None, "na")])
def test_status_higher_is_better(value, expected):
    assert f.status(value, f.ROIC_GOOD, f.ROIC_BAD) == expected


@pytest.mark.parametrize("value, expected", [(-0.02, "green"), (0.03, "yellow"), (0.08, "red")])
def test_status_lower_is_better(value, expected):
    assert f.status(value, f.SHARES_GOOD, f.SHARES_BAD, higher_is_better=False) == expected
