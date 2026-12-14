"""Testes offline das fórmulas, usando os números da análise original (NVDA vs AMD vs AVGO, 20/11/2026)."""
import math

import pandas as pd
import pytest

from core import fmt
from core.metrics import (asymmetry, eps_gap_series, latest_complete_quarters, quarterly_margins, safe_div,
                          value_growth_score)


def test_value_growth_score_matches_original_table():
    assert value_growth_score(8.37, 103.2) == pytest.approx(0.0811, abs=1e-4)   # NVDA
    assert value_growth_score(15.46, 44.7) == pytest.approx(0.3459, abs=1e-4)   # AMD
    assert value_growth_score(16.69, 85.5) == pytest.approx(0.1952, abs=1e-4)   # AVGO


@pytest.mark.parametrize("growth", [0, -5.0, None, math.nan])
def test_score_is_undefined_without_positive_growth(growth):
    assert value_growth_score(10.0, growth) is None


def test_safe_div_never_invents_values():
    assert safe_div(None, 2) is None
    assert safe_div(1, 0) is None
    assert safe_div(1, math.nan) is None
    assert safe_div(6, 3) == 2


def _quarters(values: dict[str, list], dates: list[str]) -> pd.DataFrame:
    return pd.DataFrame(values, index=pd.to_datetime(dates)).T


def test_latest_complete_quarters_skips_half_published_quarter():
    # Como a NVDA no Yahoo: o trimestre mais recente só tem o EPS preenchido.
    df = _quarters(
        {"Total Revenue": [None, 96.2, 81.6, 68.1, 57.0], "Gross Profit": [None, 72.1, 61.2, 51.1, 41.8],
         "Operating Income": [None, 63.7, 53.5, 44.3, 36.0]},
        ["2026-10-31", "2026-07-31", "2026-04-30", "2026-01-31", "2025-10-31"],
    )
    q = latest_complete_quarters(df, ["Total Revenue", "Gross Profit"])
    assert [c.date().isoformat() for c in q.columns] == ["2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31"]
    margins = quarterly_margins(df)
    assert margins[-1]["margem_bruta"] == pytest.approx(72.1 / 96.2)


def test_latest_complete_quarters_rejects_gaps():
    df = _quarters({"Total Revenue": [10, 10, 10, 10]}, ["2026-10-31", "2026-07-31", "2026-04-30", "2025-07-31"])
    assert latest_complete_quarters(df, ["Total Revenue"]) is None


def test_eps_gap_series_pairs_quarters():
    income = _quarters({"Diluted EPS": [2.70, 2.46, 2.39, 1.76]},
                       ["2026-10-31", "2026-07-31", "2026-04-30", "2026-01-31"])
    history = pd.DataFrame({"epsActual": [1.62, 1.87, 2.22, 2.68]},
                           index=pd.to_datetime(["2026-01-31", "2026-04-30", "2026-07-31", "2026-10-31"]))
    rows = eps_gap_series(income, history)
    assert [round(r["gap"], 3) for r in rows] == [0.086, 0.278, 0.108, 0.007]


def test_asymmetry_floor_and_ceiling():
    r = asymmetry(price=125.53, base_eps=10.72, stress=0.5, floor_multiple=15, fwd_eps=16.6, ceiling_multiple=20)
    assert r["piso"] == pytest.approx(80.4)
    assert r["teto"] == pytest.approx(332.0)
    assert r["razao"] == pytest.approx((332 / 125.53 - 1) / (1 - 80.4 / 125.53))


def test_asymmetry_with_missing_eps_is_na():
    r = asymmetry(price=100, base_eps=None, stress=0.5, floor_multiple=15, fwd_eps=5, ceiling_multiple=20)
    assert r["piso"] is None and r["razao"] is None


def test_formatting_is_pt_br_and_na():
    assert fmt.mult(8.3746) == "8,4x"
    assert fmt.pct(0.74921) == "74,9%"
    assert fmt.money(3.031e12, "USD") == "USD 3,03 tri"
    assert fmt.mult(None) == fmt.pct(math.nan) == fmt.money(None) == "N/A"
