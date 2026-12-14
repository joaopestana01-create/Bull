"""Testes offline do simulador de cenários."""
import pandas as pd
import pytest

from analyses.simulator import MARKET_COL, SCENARIO_COL, parse_portfolio, scenario_frame
from core.metrics import portfolio_scenario


def test_portfolio_scenario_math():
    r = portfolio_scenario(500, [("NVDA", 50), ("AMD", 50)], {"NVDA": 40, "AMD": -10})
    assert r["final"] == pytest.approx(250 * 1.4 + 250 * 0.9)   # 575
    assert r["ganho"] == pytest.approx(75)
    assert r["ganho_pct"] == pytest.approx(0.15)


def test_portfolio_scenario_missing_change_is_na_not_zero():
    r = portfolio_scenario(500, [("NVDA", 50), ("AMD", 50)], {"NVDA": 40, "AMD": None})
    assert r == {"final": None, "ganho": None, "ganho_pct": None}


def test_total_loss_floor():
    assert portfolio_scenario(500, [("X", 100)], {"X": -100})["final"] == 0


@pytest.mark.parametrize("rows, error", [
    ([("NVDA", 60), ("AMD", 40)], None),
    ([("nvda", 33.33), ("AMD", 33.33), ("AVGO", 33.34)], None),
    ([("NVDA", 60), ("AMD", 30)], "precisa ser 100%"),
    ([("NVDA", 50), ("NVDA", 50)], "repetido"),
    ([("NVDA", None)], "Informe o %"),
    ([], "ao menos um ticker"),
])
def test_parse_portfolio(rows, error):
    df = pd.DataFrame(rows, columns=["Ticker", "%"])
    holdings, msg = parse_portfolio(df)
    if error is None:
        assert msg is None and holdings[0][0] == holdings[0][0].upper()
    else:
        assert error in msg


def test_scenario_frame_defaults_use_beta_and_keep_edits():
    first = scenario_frame(["NVDA"], None, {"NVDA": 2.0})
    boom = first[first[SCENARIO_COL] == "Boom da IA"].iloc[0]
    assert boom["NVDA"] == pytest.approx(boom[MARKET_COL] * 2.0)

    first.loc[0, "NVDA"] = 99.0                       # edição do usuário
    second = scenario_frame(["NVDA", "XYZ"], first, {"NVDA": 2.0})  # XYZ sem beta → 1,0
    assert second.loc[0, "NVDA"] == 99.0
    assert second.loc[0, "XYZ"] == pytest.approx(second.loc[0, MARKET_COL])
