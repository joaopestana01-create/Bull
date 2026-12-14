"""Fundamentos de longo prazo: DCF reverso, crescimento histórico e qualidade do negócio.

Funções puras (sem rede, sem Streamlit), testadas em tests/test_fundamentals.py.
Regra do app: quando algo não pode ser calculado, devolve None (a tela mostra "N/D" com o motivo).
"""
from __future__ import annotations

import math

import pandas as pd

from core.metrics import is_num, num, safe_div

DCF_YEARS = 10
GROWTH_LO, GROWTH_HI = -0.50, 1.00   # faixa de busca do crescimento implícito (−50% a +100% ao ano)

# Limites dos indicadores de qualidade: (verde se..., vermelho se...)
ROIC_GOOD, ROIC_BAD = 0.15, 0.08                  # ≥ 15% verde, < 8% vermelho
FCF_CONV_GOOD, FCF_CONV_BAD = 0.90, 0.60          # ≥ 90% verde, < 60% vermelho
NET_DEBT_EBITDA_GOOD, NET_DEBT_EBITDA_BAD = 1.0, 3.0   # ≤ 1x verde, > 3x vermelho
SHARES_GOOD, SHARES_BAD = 0.01, 0.05              # ≤ +1% em 3 anos verde, > +5% vermelho
SPLIT_TOLERANCE = 0.20

REVENUE_ROWS = ("Total Revenue", "Operating Revenue")   # o Yahoo às vezes troca o nome da linha
CASH_ROWS = ("Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents")


# --- leitura dos demonstrativos anuais ------------------------------------------------------------------------
def row(df: pd.DataFrame | None, names) -> pd.Series | None:
    """Primeira linha existente entre `names`, em ordem cronológica (mais antiga primeiro), sem anos vazios."""
    if df is None or df.empty:
        return None
    for name in (names,) if isinstance(names, str) else names:
        if name in df.index:
            s = pd.to_numeric(df.loc[name], errors="coerce").dropna()
            if not s.empty:
                return s.sort_index()
    return None


def _year(ts) -> str:
    return pd.Timestamp(ts).date().isoformat()


def _at(series: pd.Series | None, date) -> float | None:
    value = series.get(date) if series is not None else None
    return float(value) if is_num(value) else None


# --- DCF reverso ----------------------------------------------------------------------------------------------
def dcf_value_per_share(fcf0: float, growth: float, discount: float, terminal: float, net_debt: float,
                        shares: float, years: int = DCF_YEARS) -> float:
    """Valor por ação: FCF cresce `growth` ao ano por `years` anos, depois `terminal` para sempre."""
    pv, fcf = 0.0, fcf0
    for t in range(1, years + 1):
        fcf *= 1 + growth
        pv += fcf / (1 + discount) ** t
    terminal_value = fcf * (1 + terminal) / (discount - terminal)
    pv += terminal_value / (1 + discount) ** years
    return (pv - net_debt) / shares


def implied_growth(price, fcf0, net_debt, shares, discount: float = 0.10, terminal: float = 0.03,
                   years: int = DCF_YEARS) -> dict:
    """Crescimento anual do FCF que faz o DCF valer exatamente o preço atual.

    Devolve {"crescimento": float | None, "motivo": str | None}. O valor do DCF sobe com o crescimento
    (quando o FCF é positivo), então a resposta é única e achada por bissecção.
    """
    if not all(is_num(v) for v in (price, fcf0, net_debt, shares)):
        return {"crescimento": None, "motivo": "faltam dados (preço, FCF TTM, dívida líquida ou nº de ações)."}
    if fcf0 <= 0:
        return {"crescimento": None, "motivo": "FCF TTM negativo ou zero: o DCF reverso não se aplica."}
    if shares <= 0 or price <= 0:
        return {"crescimento": None, "motivo": "preço ou número de ações inválido."}
    if discount <= terminal:
        return {"crescimento": None, "motivo": "a taxa de desconto precisa ser maior que o crescimento na perpetuidade."}

    def gap(g: float) -> float:
        return dcf_value_per_share(fcf0, g, discount, terminal, net_debt, shares, years) - price

    if gap(GROWTH_LO) > 0:
        return {"crescimento": None,
                "motivo": f"mesmo com o FCF caindo {abs(GROWTH_LO):.0%} ao ano o DCF vale mais que o preço."}
    if gap(GROWTH_HI) < 0:
        return {"crescimento": None,
                "motivo": f"nem com o FCF crescendo {GROWTH_HI:.0%} ao ano o DCF chega ao preço atual."}
    lo, hi = GROWTH_LO, GROWTH_HI
    for _ in range(200):
        mid = (lo + hi) / 2
        if gap(mid) > 0:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-7:
            break
    return {"crescimento": (lo + hi) / 2, "motivo": None}


# --- crescimento histórico ------------------------------------------------------------------------------------
def free_cash_flow(cashflow: pd.DataFrame | None) -> pd.Series | None:
    """FCF anual: a linha do Yahoo ou, sem ela, fluxo operacional − |capex|."""
    fcf = row(cashflow, "Free Cash Flow")
    if fcf is not None:
        return fcf
    ocf, capex = row(cashflow, "Operating Cash Flow"), row(cashflow, "Capital Expenditure")
    if ocf is None or capex is None:
        return None
    both = pd.concat([ocf, capex.abs()], axis=1, join="inner").dropna()
    return (both.iloc[:, 0] - both.iloc[:, 1]) if not both.empty else None


def cagr(first, last, years: float) -> float | None:
    if not (is_num(first) and is_num(last)) or first <= 0 or last <= 0 or years <= 0:
        return None
    return float((last / first) ** (1 / years) - 1)


def growth_history(income: pd.DataFrame | None, cashflow: pd.DataFrame | None) -> dict:
    """Receita e FCF por ano fiscal, crescimento anual e CAGR do período disponível (até 5 anos)."""
    revenue, fcf = row(income, REVENUE_ROWS), free_cash_flow(cashflow)
    dates = sorted(set(revenue.index if revenue is not None else []) | set(fcf.index if fcf is not None else []))
    rows = []
    for i, d in enumerate(dates):
        prev = dates[i - 1] if i else None
        rev = revenue.get(d) if revenue is not None else None
        cash = fcf.get(d) if fcf is not None else None
        rev_prev = revenue.get(prev) if revenue is not None and prev is not None else None
        cash_prev = fcf.get(prev) if fcf is not None and prev is not None else None
        rows.append({
            "ano_fiscal": _year(d), "receita": num(rev), "fcf": num(cash),
            "cresc_receita": cagr(rev_prev, rev, 1) if prev is not None else None,
            "cresc_fcf": cagr(cash_prev, cash, 1) if prev is not None else None,
        })

    def period_cagr(series: pd.Series | None) -> dict:
        if series is None or len(series) < 2:
            return {"cagr": None, "anos": 0}
        years = (series.index[-1] - series.index[0]).days / 365.25
        return {"cagr": cagr(series.iloc[0], series.iloc[-1], round(years)), "anos": round(years),
                "de": _year(series.index[0]), "ate": _year(series.index[-1])}

    return {"anos": rows, "receita": period_cagr(revenue), "fcf": period_cagr(fcf)}


# --- qualidade do negócio -------------------------------------------------------------------------------------
def status(value, good, bad, higher_is_better: bool = True) -> str:
    if not is_num(value):
        return "na"
    if higher_is_better:
        return "green" if value >= good else "red" if value < bad else "yellow"
    return "green" if value <= good else "red" if value > bad else "yellow"


def roic_history(income: pd.DataFrame | None, balance: pd.DataFrame | None) -> list[dict]:
    """ROIC por ano = EBIT × (1 − alíquota efetiva) ÷ (dívida + patrimônio − caixa), saldos do fim do ano."""
    ebit = row(income, "EBIT")
    if ebit is None:
        ebit = row(income, "Operating Income")
    tax_rate = row(income, "Tax Rate For Calcs")
    provision, pretax = row(income, "Tax Provision"), row(income, "Pretax Income")
    debt, equity = row(balance, "Total Debt"), row(balance, ("Stockholders Equity", "Common Stock Equity"))
    cash = row(balance, CASH_ROWS)
    if ebit is None or equity is None:
        return []
    out = []
    for d, e in ebit.items():
        rate = _at(tax_rate, d)
        if rate is None:
            rate = safe_div(_at(provision, d), _at(pretax, d))
        rate = min(max(rate, 0.0), 0.5) if is_num(rate) else None
        eq = _at(equity, d)
        capital = eq + (_at(debt, d) or 0.0) - (_at(cash, d) or 0.0) if eq is not None else None
        nopat = e * (1 - rate) if rate is not None else None
        roic = nopat / capital if nopat is not None and capital and capital > 0 else None
        out.append({"ano_fiscal": _year(d), "nopat": nopat, "capital_investido": capital, "aliquota": rate,
                    "roic": roic})
    return out


def fcf_conversion(income: pd.DataFrame | None, cashflow: pd.DataFrame | None, years: int = 3) -> dict:
    """FCF ÷ lucro líquido: do último ano fiscal e somando os últimos `years` anos (suaviza oscilações)."""
    fcf, net = free_cash_flow(cashflow), row(income, "Net Income")
    if fcf is None or net is None:
        return {"ultimo": None, "media": None, "anos": []}
    both = pd.concat([fcf.rename("fcf"), net.rename("lucro")], axis=1, join="inner").dropna().sort_index()
    if both.empty:
        return {"ultimo": None, "media": None, "anos": []}
    rows = [{"ano_fiscal": _year(d), "fcf": float(r.fcf), "lucro": float(r.lucro),
             "conversao": float(r.fcf / r.lucro) if r.lucro > 0 else None} for d, r in both.iterrows()]
    last = both.iloc[-1]
    window = both.iloc[-years:]
    return {"ultimo": float(last.fcf / last.lucro) if last.lucro > 0 else None,
            "media": float(window.fcf.sum() / window.lucro.sum())
            if window.lucro.sum() > 0 and len(window) == years else None,
            "ano_fiscal": _year(both.index[-1]), "anos": rows}


def net_debt_to_ebitda(total_debt, cash, ebitda) -> dict:
    if not (is_num(total_debt) and is_num(cash)):
        return {"divida_liquida": None, "razao": None, "motivo": "dívida ou caixa indisponível."}
    net_debt = float(total_debt) - float(cash)
    if not is_num(ebitda) or ebitda <= 0:
        return {"divida_liquida": net_debt, "razao": None, "motivo": "EBITDA negativo ou indisponível."}
    return {"divida_liquida": net_debt, "razao": net_debt / float(ebitda), "motivo": None}


def share_change(balance: pd.DataFrame | None, splits: pd.Series | None = None, years: int = 3) -> dict:
    """Variação do nº de ações em `years` anos fiscais. Positivo = diluição; negativo = recompras.

    Se a contagem antiga não estiver ajustada por um desdobramento ocorrido no meio do caminho (a variação
    bate com o fator do desdobramento), o fator é descontado.
    """
    shares = row(balance, ("Ordinary Shares Number", "Share Issued"))
    if shares is None or len(shares) < years + 1:
        return {"variacao": None, "motivo": f"menos de {years + 1} anos com nº de ações no yfinance."}
    start_d, end_d = shares.index[-1 - years], shares.index[-1]
    start, end = float(shares.iloc[-1 - years]), float(shares.iloc[-1])
    if start <= 0:
        return {"variacao": None, "motivo": "nº de ações inválido."}
    ratio, note = end / start, None
    if splits is not None and len(splits):
        idx = pd.DatetimeIndex(splits.index)
        idx = idx.tz_localize(None) if idx.tz is not None else idx
        window = [float(v) for d, v in zip(idx, splits.values) if pd.Timestamp(start_d) < d <= pd.Timestamp(end_d)]
        factor = math.prod(window) if window else 1.0
        if factor != 1.0 and abs(ratio / factor - 1) < SPLIT_TOLERANCE:
            ratio, note = ratio / factor, f"ajustado pelo desdobramento de {factor:g}:1"
    return {"variacao": ratio - 1, "de": _year(start_d), "ate": _year(end_d), "acoes_inicio": start,
            "acoes_fim": end, "nota": note, "motivo": None}
