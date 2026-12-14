"""Red flags de um vendedor a descoberto (prompt original: "skeptical short-seller", NVDA).

Verificações do prompt original e como cada uma é feita com o yfinance:
  1. Concentração de clientes (> 25% da receita no 10-K)  → N/A: só existe no texto do 10-K (link para a SEC).
  2. Compressão de margem bruta E operacional (4 trimestres) → demonstrativos trimestrais completos.
  3. Venda de insiders fora de plano 10b5-1 (Form 4)         → vendas dos últimos 12 meses; o status
                                                              10b5-1 não vem no yfinance (N/A + link Form 4).
  4. Gap GAAP vs. non-GAAP aumentando                         → PROXY: EPS GAAP diluído vs. EPS "ajustado"
                                                              que o Yahoo usa para comparar com analistas.
  5. Cortes de guidance nos últimos 12 meses                  → PROXY: revisões das estimativas dos analistas
                                                              (o guidance da própria empresa não está no yfinance).
  6. Notícias de governança (extra)                           → PROXY: manchetes recentes do yfinance que citam
                                                              liderança, investigações ou regulação.
As verificações são ranqueadas por gravidade (0–100); as 3 mais graves com status vermelho/amarelo
são os red flags.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analyses.base import Analysis
from core import fmt, ui
from core.data import Snapshot
from core.metrics import eps_gap_series, num, quarterly_margins, safe_div
from core.news import parse_items

CONCENTRATION_LIMIT = 0.25
MARGIN_RED_PP, MARGIN_YELLOW_PP = 3.0, 1.0          # queda em pontos percentuais em 4 trimestres
INSIDER_RED_SHARE_OF_MCAP = 0.001                    # vendas ≥ 0,1% do market cap em 12 meses
INSIDER_LARGE_SINGLE_SELLER = 250e6                  # um único insider vendendo ≥ 250 milhões (amarelo)
GAP_RED, GAP_YELLOW, GAP_PEAK_YELLOW = 0.20, 0.10, 0.15
GAP_WIDENING_PP = 0.05                               # alta de 5 p.p. no |gap| entre o 1º e o último trimestre
ESTIMATE_RED_CUT, ESTIMATE_YELLOW_CUT = -0.10, -0.02  # variação do consenso de EPS em 90 dias
GOV_RED_CATEGORIES, GOV_RED_HEADLINES = 2, 3          # manchetes de governança que viram alerta vermelho


def _edgar(symbol: str, form: str) -> str:
    return (f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={symbol}"
            f"&type={form}&dateb=&owner=include&count=40")


def _check(key, title, status, severity, summary, details=None, source="", proxy=False) -> dict:
    return {"chave": key, "titulo": title, "status": status, "gravidade": severity, "resumo": summary,
            "detalhes": details or [], "fonte": source, "proxy": proxy}


def _concentration(snap: Snapshot) -> dict:
    return _check(
        "concentracao", "Concentração de clientes", "na", 0,
        f"Não disponível no yfinance. Procure no último 10-K a nota de concentração de receita "
        f"('Concentration of Revenue', clientes ≥ 10%) e verifique se algum passa de "
        f"{fmt.pct(CONCENTRATION_LIMIT, 0)}.",
        source=_edgar(snap.symbol, "10-K"),
    )


def _margins(snap: Snapshot) -> dict:
    rows = quarterly_margins(snap.q_income)
    title = "Compressão de margens (bruta e operacional)"
    if not rows:
        return _check("margens", title, "na", 0, "Menos de 4 trimestres completos de receita, lucro bruto e "
                      "lucro operacional no yfinance.")
    first, last = rows[0], rows[-1]
    deltas = {}
    for field, label in (("margem_bruta", "bruta"), ("margem_operacional", "operacional")):
        if first[field] is not None and last[field] is not None:
            deltas[label] = (last[field] - first[field]) * 100
    if not deltas:
        return _check("margens", title, "na", 0, "Margens não calculáveis com os dados disponíveis.", rows)
    worst_label, worst = min(deltas.items(), key=lambda kv: kv[1])
    parts = ", ".join(f"{k} {'+' if v >= 0 else ''}{fmt.number(v, 1)} pp" for k, v in deltas.items())
    summary = (f"De {fmt.date(first['trimestre'])} a {fmt.date(last['trimestre'])}: {parts}. "
               f"Bruta {fmt.pct(first['margem_bruta'])} → {fmt.pct(last['margem_bruta'])}; operacional "
               f"{fmt.pct(first['margem_operacional'])} → {fmt.pct(last['margem_operacional'])}.")
    if worst <= -MARGIN_RED_PP:
        status, severity = "red", min(95, 60 + abs(worst) * 3)
    elif worst <= -MARGIN_YELLOW_PP:
        status, severity = "yellow", 30 + abs(worst) * 5
    else:
        status, severity = "green", 0
        summary += " Sem compressão nos últimos 4 trimestres completos."
    return _check("margens", title, status, severity, summary, rows)


def _insiders(snap: Snapshot) -> dict:
    title = "Venda de insiders (Form 4)"
    df = snap.insider_transactions
    source = _edgar(snap.symbol, "4")
    if df is None or not {"Text", "Value", "Start Date"}.issubset(df.columns):
        return _check("insiders", title, "na", 0, "Transações de insiders indisponíveis no yfinance.", source=source)
    df = df.copy()
    df["Start Date"] = pd.to_datetime(df["Start Date"], errors="coerce")
    cutoff = pd.Timestamp(snap.fetched_at.replace(tzinfo=None) - timedelta(days=365))
    df = df[df["Start Date"] >= cutoff]
    text = df["Text"].astype(str)
    sales = df[text.str.startswith("Sale")]
    buys = df[text.str.startswith("Purchase")]
    total_sales = float(pd.to_numeric(sales["Value"], errors="coerce").sum())
    total_buys = float(pd.to_numeric(buys["Value"], errors="coerce").sum())
    if sales.empty:
        return _check("insiders", title, "green", 0,
                      f"Nenhuma venda nos últimos 12 meses (compras: {fmt.money(total_buys)}).", source=source)
    by_insider = (sales.assign(Value=pd.to_numeric(sales["Value"], errors="coerce"))
                  .groupby(["Insider", "Position"], as_index=False)
                  .agg(valor=("Value", "sum"), acoes=("Shares", "sum"), transacoes=("Value", "size"),
                       ultima=("Start Date", "max"))
                  .sort_values("valor", ascending=False))
    details = [{"insider": r.Insider, "cargo": r.Position, "valor_vendido": float(r.valor),
                "acoes": float(r.acoes), "transacoes": int(r.transacoes),
                "ultima_venda": r.ultima.date().isoformat(), "plano_10b5_1": None}
               for r in by_insider.itertuples()]
    mcap = num(snap.info.get("marketCap"))
    share = safe_div(total_sales, mcap)
    top = details[0]
    summary = (f"Vendas de {fmt.money(total_sales)} em 12 meses ({fmt.pct(share, 3)} do market cap) por "
               f"{len(details)} insider(s); compras de {fmt.money(total_buys)}. Maior vendedor: {top['insider']} "
               f"({top['cargo']}), {fmt.money(top['valor_vendido'])}. Status 10b5-1: N/A no yfinance; confira "
               "o campo 'Rule 10b5-1' de cada Form 4 na SEC.")
    # Sem o status 10b5-1, um único grande vendedor fica em amarelo: pode ser venda pré-programada.
    if share is not None and share >= INSIDER_RED_SHARE_OF_MCAP:
        status, severity = "red", 70
    elif top["valor_vendido"] >= INSIDER_LARGE_SINGLE_SELLER:
        status, severity = "yellow", 50
        summary += " Venda individual grande: se não estiver em plano 10b5-1, trate como alerta vermelho."
    elif total_sales > total_buys:
        status, severity = "yellow", 35
    else:
        status, severity = "green", 0
    return _check("insiders", title, status, severity, summary, details, source)


def _gaap_gap(snap: Snapshot) -> dict:
    title = "Gap GAAP vs. ajustado (non-GAAP)"
    rows = eps_gap_series(snap.q_income, snap.earnings_history)[-4:]
    rows = [r for r in rows if r["gap"] is not None]
    if len(rows) < 2:
        return _check("gap_gaap", title, "na", 0, "Menos de 2 trimestres com EPS GAAP e ajustado pareados.",
                      proxy=True)
    first, last = abs(rows[0]["gap"]), abs(rows[-1]["gap"])
    peak = max(rows, key=lambda r: abs(r["gap"]))
    widening = last - first >= GAP_WIDENING_PP
    trend = "aumentando" if widening else ("diminuindo" if first - last >= GAP_WIDENING_PP else "estável")
    direction = ("GAAP acima do ajustado: ganhos não operacionais (ex.: marcação de investimentos) inflando o "
                 "lucro contábil" if rows[-1]["gap"] > 0 else "GAAP abaixo do ajustado: a empresa exclui custos "
                 "relevantes do número ajustado")
    summary = (f"Gap {trend}: {fmt.pct(rows[0]['gap'])} em {fmt.date(rows[0]['trimestre'])} → "
               f"{fmt.pct(rows[-1]['gap'])} em {fmt.date(rows[-1]['trimestre'])} (pico {fmt.pct(peak['gap'])} em "
               f"{fmt.date(peak['trimestre'])}). {direction}. PROXY: o EPS 'ajustado' é a base que o Yahoo usa "
               "para comparar com os analistas, não necessariamente o non-GAAP oficial da empresa.")
    if last >= GAP_RED and widening:
        status, severity = "red", 65
    elif last >= GAP_YELLOW or widening or abs(peak["gap"]) >= GAP_PEAK_YELLOW:
        status, severity = "yellow", 40
    else:
        status, severity = "green", 0
    return _check("gap_gaap", title, status, severity, summary, rows, proxy=True)


def _estimate_cuts(snap: Snapshot) -> dict:
    title = "Cortes de guidance / estimativas"
    trend = snap.eps_trend
    if trend is None or not {"current", "90daysAgo"}.issubset(trend.columns):
        return _check("estimativas", title, "na", 0, "Tendência das estimativas indisponível no yfinance.",
                      proxy=True)
    labels = {"0q": "trimestre atual", "+1q": "próximo trimestre", "0y": "ano fiscal atual", "+1y": "próximo ano"}
    details = []
    for period, label in labels.items():
        if period in trend.index:
            cur, old = num(trend.at[period, "current"]), num(trend.at[period, "90daysAgo"])
            details.append({"periodo": label, "eps_atual": cur, "eps_90d_atras": old,
                            "variacao": safe_div(cur - old, abs(old)) if cur is not None and old else None})
    changes = [d["variacao"] for d in details if d["variacao"] is not None]
    if not changes:
        return _check("estimativas", title, "na", 0, "Sem estimativas comparáveis.", proxy=True)
    worst = min(changes)
    rev = snap.eps_revisions
    down = up = 0
    if rev is not None and {"upLast30days", "downLast30days"}.issubset(rev.columns):
        up = int(pd.to_numeric(rev["upLast30days"], errors="coerce").fillna(0).sum())
        down = int(pd.to_numeric(rev["downLast30days"], errors="coerce").fillna(0).sum())
    summary = (f"Pior variação do consenso de EPS em 90 dias: {fmt.signed_pct(worst)}. Revisões em 30 dias: "
               f"{up} para cima, {down} para baixo. PROXY: o guidance oficial da empresa não está no yfinance; "
               "confira o release de resultados.")
    if worst <= ESTIMATE_RED_CUT:
        status, severity = "red", min(90, 60 + abs(worst) * 100)
    elif worst <= ESTIMATE_YELLOW_CUT or down > up:
        status, severity = "yellow", 35
    else:
        status, severity = "green", 0
    return _check("estimativas", title, status, severity, summary, details, proxy=True)


def _governance_news(snap: Snapshot) -> dict:
    title = "Notícias de governança"
    items = [i for i in parse_items(snap.news, snap.symbol, snap.name) if i["relevante"]]
    if not items:
        return _check("noticias", title, "na", 0, "O yfinance não retornou manchetes sobre o ativo.", proxy=True)
    flagged = [i for i in items if i["governanca"]]
    categories = {cat for i in flagged for cat in i["governanca"]}
    details = [{"data": i["data"], "titulo": i["titulo"], "categorias": ", ".join(i["governanca"]),
                "fonte": i["fonte"], "url": i["url"]} for i in flagged]
    if flagged:
        summary = (f"{len(flagged)} de {len(items)} manchetes recentes sobre o ativo citam "
                   f"{', '.join(sorted(categories)).lower()}. ")
    else:
        summary = f"Nenhuma das {len(items)} manchetes recentes sobre o ativo cita temas de governança. "
    summary += "PROXY por palavras-chave: leia as manchetes (aba Notícias e governança)."
    if len(categories) >= GOV_RED_CATEGORIES or len(flagged) >= GOV_RED_HEADLINES:
        status, severity = "red", 75
    elif flagged:
        status, severity = "yellow", 45
    else:
        status, severity = "green", 0
    return _check("noticias", title, status, severity, summary, details, proxy=True)


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    checks = [_concentration(snap), _margins(snap), _insiders(snap), _gaap_gap(snap), _estimate_cuts(snap),
              _governance_news(snap)]
    flagged = sorted((c for c in checks if c["status"] in ("red", "yellow")), key=lambda c: -c["gravidade"])
    return {"as_of": snap.as_of(), "ticker": snap.symbol, "verificacoes": checks,
            "top3": [c["chave"] for c in flagged[:3]]}


DETAIL_COLUMNS = {
    "margens": [("trimestre", "Trimestre", fmt.date), ("receita", "Receita", fmt.money),
                ("margem_bruta", "Margem bruta", fmt.pct), ("margem_operacional", "Margem operacional", fmt.pct)],
    "insiders": [("insider", "Insider", None), ("cargo", "Cargo", None), ("valor_vendido", "Valor vendido", fmt.money),
                 ("acoes", "Ações", lambda v: fmt.number(v, 0)), ("transacoes", "Nº vendas", None),
                 ("ultima_venda", "Última venda", fmt.date), ("plano_10b5_1", "Plano 10b5-1?", None)],
    "gap_gaap": [("trimestre", "Trimestre", fmt.date), ("eps_gaap", "EPS GAAP", fmt.number),
                 ("eps_ajustado", "EPS ajustado", fmt.number), ("gap", "Gap", fmt.signed_pct)],
    "noticias": [("data", "Data", fmt.date), ("titulo", "Manchete", None), ("categorias", "Temas", None),
                 ("fonte", "Fonte", None)],
    "estimativas": [("periodo", "Período", None), ("eps_atual", "EPS consenso hoje", fmt.number),
                    ("eps_90d_atras", "EPS há 90 dias", fmt.number), ("variacao", "Variação", fmt.signed_pct)],
}


def _margin_chart(rows: list[dict], key: str) -> None:
    fig = go.Figure()
    x = [fmt.date(r["trimestre"]) for r in rows]
    for (field, name), color in zip((("margem_bruta", "Margem bruta"), ("margem_operacional", "Margem operacional")),
                                    (ui.TEXT, ui.GRAY)):
        fig.add_trace(go.Scatter(x=x, y=[(r[field] or 0) * 100 for r in rows], name=name, mode="lines+markers",
                                 line=dict(color=color, width=2), marker=dict(size=6)))
    fig.update_layout(height=280, margin=dict(t=20, b=10, l=10, r=10), yaxis_title="%",
                      legend=dict(orientation="h", y=-0.25))
    ui.chart(fig, key)


def _details(check: dict, key: str) -> None:
    if check["detalhes"] and check["chave"] in DETAIL_COLUMNS:
        if check["chave"] == "margens":
            _margin_chart(check["detalhes"], f"{key}_chart")
        ui.table(check["detalhes"], DETAIL_COLUMNS[check["chave"]], key=f"{key}_det")
    if check["fonte"]:
        st.markdown(f"Fonte para verificação: [SEC EDGAR]({check['fonte']})")


def render(result: dict, key: str) -> None:
    ui.data_caption(result.get("as_of"))
    checks = {c["chave"]: c for c in result.get("verificacoes", [])}
    top = [checks[k] for k in result.get("top3", []) if k in checks]

    with ui.section("Os red flags mais graves", f"{key}_top"):
        for rank, c in enumerate(top, 1):
            with ui.card(f"{key}_{c['chave']}"):
                st.markdown(f"#### {rank}. {c['titulo']}")
                st.markdown(f"{ui.status_label(c['status'])} · gravidade {fmt.number(c['gravidade'], 0)}/100"
                            + (" · *proxy*" if c["proxy"] else ""))
                st.write(c["resumo"])
                _details(c, f"{key}_{c['chave']}")
        if len(top) < 3:
            missing = [c["titulo"] for c in checks.values() if c["status"] == "na"]
            st.info(f"Com os dados disponíveis no yfinance, foram encontrados {len(top)} de 3 red flags. "
                    + (f"Itens N/A que exigem verificação manual (10-K, Form 4, notícias): {', '.join(missing)}. "
                       if missing else "")
                    + "A checagem de notícias cobre só as manchetes recentes do Yahoo; investigações antigas ou "
                      "pouco noticiadas podem não aparecer.")

    with ui.section("Checklist completo", f"{key}_checklist_sec"):
        ui.table(list(checks.values()), [
            ("titulo", "Verificação", None),
            ("status", "Status", ui.status_text),
            ("gravidade", "Gravidade", lambda v: fmt.number(v, 0)),
            ("resumo", "Resultado", None),
        ], key=f"{key}_checklist", status=["status"])
        for c in checks.values():
            if c["chave"] in result.get("top3", []):
                continue
            with st.expander(f"{ui.status_label(c['status'])} · {c['titulo']}"):
                st.write(c["resumo"])
                _details(c, f"{key}_{c['chave']}")

        with st.expander("Metodologia e limites"):
            st.markdown(__doc__.split("Verificações do prompt original")[1])


ANALYSIS = Analysis(
    key="red_flags",
    title="Red flags",
    description="Visão cética de vendedor a descoberto: concentração, margens, insiders, GAAP vs. ajustado e "
                "estimativas.",
    order=30,
    run=run,
    render=render,
)
