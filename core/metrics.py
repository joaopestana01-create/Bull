"""Fórmulas puras: sem rede e sem Streamlit, para poderem ser testadas isoladamente.

Convenção: qualquer entrada ausente/inválida produz None (exibido como "N/A").
Nunca se inventa um valor para preencher lacunas.
"""
from __future__ import annotations

import math
import numbers

import pandas as pd

# Quatro trimestres consecutivos cobrem ~273 dias entre o primeiro e o último fechamento.
MAX_SPAN_4Q_DAYS = 300


def is_num(x) -> bool:
    return isinstance(x, numbers.Real) and not isinstance(x, bool) and math.isfinite(float(x))


def num(x) -> float | None:
    return float(x) if is_num(x) else None


def safe_div(a, b) -> float | None:
    if not is_num(a) or not is_num(b) or b == 0:
        return None
    return float(a) / float(b)


def rel_diff(a, b) -> float | None:
    """Diferença relativa |a − b| ÷ |b|."""
    if not is_num(a) or not is_num(b) or b == 0:
        return None
    return abs(float(a) - float(b)) / abs(float(b))


def value_growth_score(ps_ttm, growth_pct) -> float | None:
    """Score Valor/Crescimento = P/S TTM ÷ crescimento da receita em % (menor = melhor).

    Indefinido com crescimento zero ou negativo: o quociente perderia o sentido.
    """
    if not is_num(ps_ttm) or not is_num(growth_pct) or growth_pct <= 0:
        return None
    return float(ps_ttm) / float(growth_pct)


def latest_complete_quarters(df: pd.DataFrame | None, rows: list[str], n: int = 4) -> pd.DataFrame | None:
    """As `n` colunas (trimestres) mais recentes em que todas as `rows` têm valor.

    Devolve as colunas em ordem cronológica, ou None se não houver `n` trimestres
    consecutivos completos (o Yahoo às vezes publica o trimestre mais recente pela metade).
    """
    if df is None or df.empty or any(r not in df.index for r in rows):
        return None
    sub = df.loc[rows].apply(pd.to_numeric, errors="coerce")
    cols = [c for c in sorted(sub.columns, reverse=True) if sub[c].notna().all()][:n]
    if len(cols) < n:
        return None
    cols = sorted(cols)
    if (pd.Timestamp(cols[-1]) - pd.Timestamp(cols[0])).days > MAX_SPAN_4Q_DAYS * n / 4:
        return None
    return sub[cols]


def quarterly_margins(q_income: pd.DataFrame | None, n: int = 4) -> list[dict] | None:
    """Margem bruta e operacional dos últimos `n` trimestres completos, em ordem cronológica."""
    q = latest_complete_quarters(q_income, ["Total Revenue", "Gross Profit", "Operating Income"], n)
    if q is None:
        return None
    out = []
    for col in q.columns:
        revenue = q.at["Total Revenue", col]
        out.append({
            "trimestre": pd.Timestamp(col).date().isoformat(),
            "receita": float(revenue),
            "margem_bruta": safe_div(q.at["Gross Profit", col], revenue),
            "margem_operacional": safe_div(q.at["Operating Income", col], revenue),
        })
    return out


def eps_gap_series(q_income: pd.DataFrame | None, earnings_history: pd.DataFrame | None,
                   max_days: int = 20) -> list[dict]:
    """EPS GAAP diluído (demonstrativo) vs EPS "ajustado" (base dos analistas no Yahoo), por trimestre.

    gap = (GAAP − ajustado) ÷ |ajustado|. Os trimestres são pareados pela data de fechamento
    mais próxima, com tolerância de `max_days`.
    """
    if (q_income is None or earnings_history is None or "Diluted EPS" not in q_income.index
            or "epsActual" not in earnings_history.columns):
        return []
    gaap = pd.to_numeric(q_income.loc["Diluted EPS"], errors="coerce").dropna()
    adjusted = pd.to_numeric(earnings_history["epsActual"], errors="coerce").dropna()
    rows = []
    for adj_date, adj_value in adjusted.items():
        candidates = [(abs((pd.Timestamp(d) - pd.Timestamp(adj_date)).days), d) for d in gaap.index]
        if not candidates:
            continue
        days, gaap_date = min(candidates)
        if days > max_days:
            continue
        gaap_value = float(gaap[gaap_date])
        rows.append({
            "trimestre": pd.Timestamp(adj_date).date().isoformat(),
            "eps_gaap": gaap_value,
            "eps_ajustado": float(adj_value),
            "gap": safe_div(gaap_value - float(adj_value), abs(float(adj_value))),
        })
    return sorted(rows, key=lambda r: r["trimestre"])


def asymmetry(price, base_eps, stress, floor_multiple, fwd_eps, ceiling_multiple) -> dict:
    """Piso = EPS base × (1 − estresse) × múltiplo de piso; teto = EPS projetado × múltiplo de teto.

    razão = upside ÷ |downside| (quanto se pode ganhar por unidade de perda).
    """
    floor = None
    if all(is_num(v) for v in (base_eps, stress, floor_multiple)):
        floor = base_eps * (1 - stress) * floor_multiple
    ceiling = fwd_eps * ceiling_multiple if is_num(fwd_eps) and is_num(ceiling_multiple) else None
    downside = safe_div(floor - price, price) if is_num(floor) and is_num(price) else None
    upside = safe_div(ceiling - price, price) if is_num(ceiling) and is_num(price) else None
    ratio = None
    if is_num(upside) and is_num(downside) and downside < 0:
        ratio = upside / abs(downside)
    return {"piso": floor, "teto": ceiling, "downside": downside, "upside": upside, "razao": ratio}


def price_jumps(points: list[tuple[str, float]], threshold: float = 0.10) -> dict:
    """Variação entre pontos de preço consecutivos (data, preço), em ordem cronológica.

    alerta = |variação entre os dois últimos pontos| > threshold.
    """
    changes = []
    for (d0, p0), (d1, p1) in zip(points, points[1:]):
        change = safe_div(p1 - p0, p0) if is_num(p0) and is_num(p1) else None
        changes.append({"de": d0, "para": d1, "preco_de": p0, "preco_para": p1, "variacao": change})
    last = changes[-1] if changes else None
    alert = bool(last and is_num(last["variacao"]) and abs(last["variacao"]) > threshold)
    jumps = [c for c in changes if is_num(c["variacao"]) and abs(c["variacao"]) > threshold]
    return {"ultima": last, "alerta": alert, "saltos": jumps}


def portfolio_scenario(amount, holdings: list[tuple[str, float]], changes: dict[str, float | None]) -> dict:
    """Valor final = Σ valor × peso% × (1 + variação% do ativo no cenário).

    holdings = [(ticker, peso em %)]; changes = {ticker: variação em %}.
    Se faltar a variação de qualquer ativo, o resultado é None (não se assume 0%).
    """
    empty = {"final": None, "ganho": None, "ganho_pct": None}
    if not is_num(amount) or not holdings:
        return empty
    final = 0.0
    for ticker, weight in holdings:
        change = changes.get(ticker)
        if not is_num(weight) or not is_num(change):
            return empty
        final += amount * weight / 100 * (1 + change / 100)
    gain = final - amount
    return {"final": final, "ganho": gain, "ganho_pct": safe_div(gain, amount)}


def asymmetry_verdict(result: dict) -> str:
    ratio, downside, upside = result.get("razao"), result.get("downside"), result.get("upside")
    if is_num(downside) and downside >= 0:
        return "Piso estimado acima do preço atual: as premissas indicam pouca perda, revise o estresse."
    if not is_num(ratio):
        return "N/A: dados insuficientes para estimar piso e teto."
    if is_num(upside) and upside <= 0:
        return "Desfavorável: o teto estimado está abaixo do preço atual."
    if ratio >= 2:
        return f"Assimetria favorável: cerca de {ratio:.1f} unidades de alta para cada unidade de queda.".replace(".", ",", 1)
    if ratio >= 1:
        return f"Equilibrada: cerca de {ratio:.1f} de alta para cada 1 de queda.".replace(".", ",", 1)
    return f"Desfavorável: só {ratio:.1f} de alta para cada 1 de queda.".replace(".", ",", 1)
