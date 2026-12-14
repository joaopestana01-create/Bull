"""Valuation relativo: 1 ativo + pares (prompt original: NVDA vs AMD vs AVGO).

Fórmulas, iguais às do prompt original:
  P/S TTM          = market cap ÷ receita TTM
  P/S forward      = market cap ÷ receita estimada do próximo ano fiscal (consenso, período "+1y")
  P/FCF            = market cap ÷ (fluxo de caixa operacional − capex), soma dos 4 últimos trimestres completos
  EV/EBITDA        = (market cap + dívida total − caixa) ÷ EBITDA TTM
  Margem bruta     = lucro bruto TTM ÷ receita TTM
  Cresc. receita   = variação anual (YoY) da receita do último trimestre
  Score            = P/S TTM ÷ crescimento da receita (%) → o MENOR é o que entrega mais crescimento
                     por unidade de valuation
  Score forward    = P/S forward ÷ crescimento estimado da receita no próximo ano (%)

Como na análise original, cada número do Yahoo é recalculado a partir dos componentes e,
quando a fonte diverge de si mesma, a divergência aparece como aviso.
"""
from __future__ import annotations

import plotly.express as px
import streamlit as st

from analyses.base import Analysis
from core import fmt, fundamentals, ui
from core.data import Snapshot
from core.metrics import is_num, latest_complete_quarters, num, rel_diff, safe_div, value_growth_score

DCF_DISCOUNT, DCF_TERMINAL = 0.10, 0.03   # padrões editáveis na tela
TOLERANCE = 0.05          # divergência relativa que gera aviso (market cap, EV, FCO)
MARGIN_TOLERANCE = 0.02   # 2 p.p. de diferença na margem bruta
OCF, CAPEX = "Operating Cash Flow", "Capital Expenditure"


def _estimate_in_quote_ccy(snap: Snapshot, value, currency) -> float | None:
    if value is None:
        return None
    if not currency or currency == snap.currency:
        return value
    if currency == snap.info.get("financialCurrency"):
        return snap.to_quote_ccy(value)
    return None


def _row(snap: Snapshot) -> dict:
    i = snap.info
    warnings: list[str] = []
    cur = snap.currency

    # Market cap: preço × ações (o Yahoo às vezes mantém o market cap de antes de uma queda forte).
    price, shares, mcap_yahoo = snap.price, num(i.get("sharesOutstanding")), num(i.get("marketCap"))
    mcap_calc = price * shares if price is not None and shares is not None else None
    mcap = mcap_calc if mcap_calc is not None else mcap_yahoo
    diff = rel_diff(mcap_yahoo, mcap_calc)
    if diff is not None and diff > TOLERANCE:
        warnings.append(f"Market cap do Yahoo ({fmt.money(mcap_yahoo, cur)}) difere de preço × ações "
                        f"({fmt.money(mcap_calc, cur)}) em {fmt.pct(diff)}; usado preço × ações.")
    if snap.fx_rate is None:
        warnings.append("Demonstrativos em outra moeda e câmbio indisponível: múltiplos N/A.")
    elif snap.fx_rate != 1.0:
        warnings.append(f"Demonstrativos em {i.get('financialCurrency')} convertidos para {cur} "
                        f"(câmbio {fmt.number(snap.fx_rate, 4)}).")

    # P/S TTM e forward
    revenue = snap.to_quote_ccy(num(i.get("totalRevenue")))
    ps_ttm = safe_div(mcap, revenue)
    fwd_revenue = fwd_growth = None
    est = snap.revenue_estimate
    if est is not None and "+1y" in est.index:
        currency = est.at["+1y", "currency"] if "currency" in est.columns else None
        fwd_revenue = _estimate_in_quote_ccy(snap, num(est.at["+1y", "avg"]), currency)
        g = num(est.at["+1y", "growth"]) if "growth" in est.columns else None
        fwd_growth = g * 100 if g is not None else None
    else:
        warnings.append("Sem consenso de receita para o próximo ano fiscal: P/S forward N/A.")
    ps_fwd = safe_div(mcap, fwd_revenue)

    # P/FCF com FCF = FCO − capex dos mesmos 4 trimestres
    p_fcf = fcf = fcf_until = None
    q = latest_complete_quarters(snap.q_cashflow, [OCF, CAPEX])
    if q is None:
        warnings.append("Fluxo de caixa trimestral incompleto (menos de 4 trimestres): P/FCF N/A.")
    else:
        ocf_sum, capex_sum = float(q.loc[OCF].sum()), abs(float(q.loc[CAPEX].sum()))
        fcf = snap.to_quote_ccy(ocf_sum - capex_sum)
        fcf_until = q.columns[-1].date().isoformat()
        if fcf is not None and fcf <= 0:
            warnings.append("FCF TTM negativo: P/FCF N/A.")
        else:
            p_fcf = safe_div(mcap, fcf)
        ocf_yahoo = num(i.get("operatingCashflow"))
        diff = rel_diff(ocf_yahoo, ocf_sum)
        if diff is not None and diff > TOLERANCE:
            alt = safe_div(mcap, snap.to_quote_ccy(ocf_yahoo - capex_sum))
            warnings.append(
                f"FCO TTM do Yahoo ({fmt.money(ocf_yahoo)}) difere da soma dos 4 trimestres até "
                f"{fmt.date(fcf_until)} ({fmt.money(ocf_sum)}), provavelmente por trimestre ainda não "
                f"publicado no demonstrativo. P/FCF alternativo com o FCO do Yahoo: {fmt.mult(alt)}.")

    # EV/EBITDA com EV recalculado
    debt, cash = snap.to_quote_ccy(num(i.get("totalDebt"))), snap.to_quote_ccy(num(i.get("totalCash")))
    ev_yahoo = num(i.get("enterpriseValue"))
    ev = mcap + debt - cash if None not in (mcap, debt, cash) else ev_yahoo
    diff = rel_diff(ev_yahoo, ev)
    if diff is not None and diff > TOLERANCE:
        warnings.append(f"EV do Yahoo ({fmt.money(ev_yahoo, cur)}) difere do recalculado "
                        f"({fmt.money(ev, cur)}); usado o recalculado.")
    ebitda = snap.to_quote_ccy(num(i.get("ebitda")))
    ev_ebitda = safe_div(ev, ebitda) if ebitda is not None and ebitda > 0 else None
    if ebitda is not None and ebitda <= 0:
        warnings.append("EBITDA negativo: EV/EBITDA N/A.")

    # Margem bruta (componentes TTM), conferida contra a soma dos demonstrativos trimestrais
    gross_margin = safe_div(num(i.get("grossProfits")), num(i.get("totalRevenue")))
    if gross_margin is None:
        gross_margin = num(i.get("grossMargins"))
    q = latest_complete_quarters(snap.q_income, ["Total Revenue", "Gross Profit"])
    if q is not None and gross_margin is not None:
        gm_stmt = safe_div(q.loc["Gross Profit"].sum(), q.loc["Total Revenue"].sum())
        if gm_stmt is not None and abs(gross_margin - gm_stmt) > MARGIN_TOLERANCE:
            warnings.append(
                f"Margem bruta do Yahoo ({fmt.pct(gross_margin)}) difere da soma dos demonstrativos "
                f"trimestrais até {fmt.date(q.columns[-1])} ({fmt.pct(gm_stmt)}); a diferença costuma vir de "
                "amortização de intangíveis de aquisições (GAAP vs. ajustado).")

    growth = num(i.get("revenueGrowth"))
    growth = growth * 100 if growth is not None else None
    if growth is not None and growth <= 0:
        warnings.append("Crescimento da receita ≤ 0: Score N/A (a fórmula só faz sentido com crescimento).")

    return {
        "ticker": snap.symbol,
        "empresa": snap.name,
        "moeda": cur,
        "preco": price,
        "preco_em": snap.as_of()["preco_em"],
        "market_cap": mcap,
        "ps_ttm": ps_ttm,
        "ps_fwd": ps_fwd,
        "p_fcf": p_fcf,
        "fcf_ttm": fcf,
        "fcf_ate": fcf_until,
        "ev_ebitda": ev_ebitda,
        "margem_bruta": gross_margin,
        "cresc_receita": growth,
        "score": value_growth_score(ps_ttm, growth),
        "cresc_fwd": fwd_growth,
        "score_fwd": value_growth_score(ps_fwd, fwd_growth),
        "avisos": warnings,
        "alerta_preco": snap.price_check["mensagem"],
    }


def _best(rows: list[dict], field: str) -> str | None:
    scored = [r for r in rows if r.get(field) is not None]
    return min(scored, key=lambda r: r[field])["ticker"] if scored else None


def _quote(snap: Snapshot) -> dict:
    """Só para a lista de ativos no topo: fechamentos do último mês (já coletados na checagem de preço)."""
    closes = snap.recent_closes
    series = [float(v) for v in closes] if closes is not None else []
    if series and snap.price is not None and snap.price != series[-1]:
        series.append(snap.price)  # pregão em andamento: termina na cotação atual
    first = series[0] if series else None
    change = snap.price / first - 1 if snap.price is not None and first else None
    return {"simbolo": snap.symbol, "nome": snap.name, "valor": snap.price, "variacao": change,
            "serie": series, "anterior": first}


def _dcf_inputs(snap: Snapshot, row: dict) -> dict:
    """Entradas do DCF reverso (todas na moeda da cotação) e o crescimento histórico para comparar."""
    i = snap.info
    debt, cash = snap.to_quote_ccy(num(i.get("totalDebt"))), snap.to_quote_ccy(num(i.get("totalCash")))
    inputs = {
        "preco": snap.price, "preco_em": snap.as_of()["preco_em"], "moeda": snap.currency,
        "fcf_ttm": row.get("fcf_ttm"), "fcf_ate": row.get("fcf_ate"),
        "divida_liquida": debt - cash if debt is not None and cash is not None else None,
        "acoes": num(i.get("sharesOutstanding")),
        "moeda_demonstrativos": i.get("financialCurrency") or snap.currency,
        "historico": fundamentals.growth_history(snap.income_annual, snap.cashflow_annual),
    }
    inputs["padrao"] = _dcf_result(inputs, DCF_DISCOUNT, DCF_TERMINAL)
    return inputs


def _dcf_result(d: dict, discount: float, terminal: float) -> dict:
    out = fundamentals.implied_growth(d.get("preco"), d.get("fcf_ttm"), d.get("divida_liquida"), d.get("acoes"),
                                      discount, terminal)
    return {**out, "desconto": discount, "perpetuidade": terminal, "anos": fundamentals.DCF_YEARS}


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    rows = [_row(s) for s in [snap, *peers]]
    return {
        "as_of": snap.as_of(),
        "cotacoes": [_quote(s) for s in [snap, *peers]],
        "linhas": rows,
        "melhor": _best(rows, "score"),
        "melhor_fwd": _best(rows, "score_fwd"),
        "dcf": _dcf_inputs(snap, rows[0]),
    }


COLUMNS = [
    ("ticker", "Ticker", None),
    ("empresa", "Empresa", None),
    ("moeda", "Moeda", None),
    ("preco", "Preço", fmt.number),
    ("market_cap", "Market cap", fmt.money),
    ("ps_ttm", "P/S TTM", fmt.mult),
    ("ps_fwd", "P/S forward", fmt.mult),
    ("p_fcf", "P/FCF", fmt.mult),
    ("ev_ebitda", "EV/EBITDA", fmt.mult),
    ("margem_bruta", "Margem bruta", fmt.pct),
    ("cresc_receita", "Cresc. receita YoY", fmt.pct_value),
    ("score", "Score Valor/Cresc.", fmt.score),
]

FORWARD_COLUMNS = [
    ("ticker", "Ticker", None),
    ("ps_fwd", "P/S forward", fmt.mult),
    ("cresc_fwd", "Cresc. estimado próx. ano", fmt.pct_value),
    ("score_fwd", "Score forward", fmt.score),
]


def _bar(rows: list[dict], field: str, best: str | None, title: str, key: str) -> None:
    data = [r for r in rows if r.get(field) is not None]
    if not data:
        return
    fig = px.bar(
        x=[r["ticker"] for r in data], y=[r[field] for r in data], text=[fmt.score(r[field]) for r in data],
        color=["Menor score" if r["ticker"] == best else "Demais" for r in data],
        color_discrete_map={"Menor score": ui.TEXT, "Demais": ui.GRAY_DARK},
        labels={"x": "", "y": "Score", "color": ""}, title=title,
    )
    fig.update_traces(textfont=dict(color=ui.TEXT), textposition="outside", cliponaxis=False)
    fig.update_layout(height=340, margin=dict(t=50, b=40, l=55, r=10), showlegend=False)
    ui.chart(fig, key)


def render(result: dict, key: str) -> None:
    rows, best = result.get("linhas", []), result.get("melhor")
    ui.data_caption(result.get("as_of"))
    for r in rows[1:]:  # o alerta do ativo principal já aparece na legenda acima
        if r.get("alerta_preco"):
            ui.price_alert(r["alerta_preco"])

    if result.get("cotacoes"):  # análises salvas antes desta versão não têm a lista
        with ui.section("Ativos comparados", f"{key}_lista"):
            ui.quote_list(result["cotacoes"], "Preço atual e variação no último mês (fechamentos diários).")

    with ui.section("Tabela comparativa", f"{key}_tabela"):
        ui.table(rows, COLUMNS, highlight=lambda r: r["ticker"] == best, key=f"{key}_tab")
        if best:
            st.markdown(f"**Menor Score Valor/Crescimento: {best}**. Mais crescimento de receita por unidade "
                        "de valuation (P/S TTM ÷ crescimento %).")
        else:
            ui.na_note("nenhum ativo tem dados suficientes para calcular o score.")

    with ui.section("Comparação visual", f"{key}_graficos"):
        col1, col2 = st.columns(2)
        with col1:
            _bar(rows, "score", best, "Score Valor/Crescimento (menor = melhor)", f"{key}_score")
        with col2:
            data = [r for r in rows if r.get("ps_ttm") is not None and r.get("cresc_receita") is not None]
            if data:
                fig = px.scatter(
                    x=[r["cresc_receita"] for r in data], y=[r["ps_ttm"] for r in data],
                    text=[r["ticker"] for r in data], size=[max(r.get("market_cap") or 0, 1) for r in data],
                    labels={"x": "Crescimento da receita YoY (%)", "y": "P/S TTM"},
                    title="Preço vs. crescimento (abaixo e à direita = mais barato)",
                )
                fig.update_traces(textposition="top center", textfont=dict(color=ui.TEXT),
                                  marker=dict(color=ui.GRAY_LIGHT, opacity=0.6, line=dict(width=0)))
                fig.update_layout(height=340, margin=dict(t=50, b=45, l=55, r=10))
                ui.chart(fig, f"{key}_scatter")

    if result.get("dcf"):  # análises salvas antes desta versão não têm o DCF reverso
        with ui.section("DCF reverso", f"{key}_dcf"):
            _reverse_dcf(result, key)

    with ui.section("Detalhes", f"{key}_detalhes"):
        _details(result, rows, key)


GROWTH_COLUMNS = [("ano_fiscal", "Ano fiscal até", lambda v: fmt.date(v, with_time=False)),
                  ("receita", "Receita", fmt.money), ("cresc_receita", "Cresc. receita", fmt.signed_pct),
                  ("fcf", "FCF", fmt.money), ("cresc_fcf", "Cresc. FCF", fmt.signed_pct)]


def _reverse_dcf(result: dict, key: str) -> None:
    d = result["dcf"]
    cur = d.get("moeda") or ""
    st.caption(f"FCF TTM = 4 trimestres até {fmt.nd(fmt.date(d.get('fcf_ate'), with_time=False))} · cotação de "
               f"{fmt.nd(fmt.date(d.get('preco_em')))} · dívida, caixa e nº de ações do Yahoo Finance")
    live = not key.startswith("hist_")
    saved = d.get("resultado") or d.get("padrao") or {}
    discount, terminal = saved.get("desconto", DCF_DISCOUNT), saved.get("perpetuidade", DCF_TERMINAL)
    if live:
        c1, c2 = st.columns(2)
        discount = c1.number_input("Taxa de desconto (% ao ano)", 1.0, 30.0, float(discount * 100), 0.5,
                                   format="%.1f", key=f"{key}_dcf_r",
                                   help=ui.help_md("dcf", "O retorno anual que você exige. Mais alta = futuro vale "
                                                          "menos hoje.")) / 100
        terminal = c2.number_input("Crescimento na perpetuidade (% ao ano)", -2.0, 6.0, float(terminal * 100), 0.5,
                                   format="%.1f", key=f"{key}_dcf_g",
                                   help=ui.help_md("dcf", "Quanto o FCF cresce para sempre depois dos 10 "
                                                          "anos.")) / 100
    out = _dcf_result(d, discount, terminal)
    result["dcf"]["resultado"] = out  # o que for salvo no histórico (e enviado à IA) reflete a tela

    g = out["crescimento"]
    if g is not None:
        css = "up-text" if g > 0 else "down-text" if g < 0 else ""
        st.markdown(f"<div class='lead'>O preço atual implica crescimento do FCF de <span class='{css}'>"
                    f"{fmt.pct(g)}</span> ao ano por {out['anos']} anos.</div>", unsafe_allow_html=True)
    else:
        ui.nd_note(out["motivo"])
    ui.kv_grid([
        ("Preço", fmt.nd(f"{cur} {fmt.number(d.get('preco'))}" if is_num(d.get("preco")) else fmt.NA)),
        ("FCF TTM", fmt.nd(fmt.money(d.get("fcf_ttm"), cur))),
        ("Dívida líquida", fmt.nd(fmt.money(d.get("divida_liquida"), cur))),
        ("Nº de ações", fmt.nd(fmt.money(d.get("acoes")).strip())),
        ("Taxa de desconto", fmt.pct(discount)),
        ("Perpetuidade", fmt.pct(terminal)),
    ])
    if is_num(d.get("divida_liquida")) and d["divida_liquida"] < 0:
        st.caption("Dívida líquida negativa = caixa maior que a dívida (soma ao valor da empresa).")

    hist = d.get("historico") or {}
    st.markdown("#### Para comparar: crescimento real")
    years = hist.get("anos") or []
    if years:
        ui.table(years, GROWTH_COLUMNS, key=f"{key}_dcf_hist", signed=["cresc_receita", "cresc_fcf"], na=fmt.ND)
        rev, fcf = hist.get("receita", {}), hist.get("fcf", {})
        ui.kv_grid([
            (f"Receita: CAGR de {rev.get('anos', 0)} anos", fmt.nd(fmt.signed_pct(rev.get("cagr")))),
            (f"FCF: CAGR de {fcf.get('anos', 0)} anos", fmt.nd(fmt.signed_pct(fcf.get("cagr")))),
        ])
        st.caption(f"Valores anuais em {d.get('moeda_demonstrativos') or cur}, dos demonstrativos do Yahoo "
                   "(até 5 anos fiscais). CAGR = crescimento médio composto por ano.")
        if g is not None and is_num(fcf.get("cagr")):
            diff = "acima" if g > fcf["cagr"] else "abaixo"
            st.markdown(f"O crescimento implícito ({fmt.pct(g)}) está **{diff}** do crescimento médio do FCF nos "
                        f"últimos {fcf['anos']} anos ({fmt.signed_pct(fcf['cagr'])}). Crescimento passado não garante "
                        "o futuro, especialmente depois de anos excepcionais.")
    else:
        ui.nd_note("o yfinance não trouxe demonstrativos anuais de receita e FCF para este ativo.")

    with st.expander("Como funciona o DCF reverso"):
        st.markdown(
            "O DCF (fluxo de caixa descontado) diz quanto vale uma empresa somando o caixa livre que ela vai "
            "gerar no futuro, trazido a valor de hoje pela **taxa de desconto**. O DCF *reverso* faz a conta "
            "ao contrário: parte do **preço atual** e descobre qual crescimento do caixa livre o mercado já está "
            "pagando.\n\n"
            f"1. Parte do FCF dos últimos 12 meses e o faz crescer **g** ao ano por {fundamentals.DCF_YEARS} anos.\n"
            "2. Depois disso, o FCF cresce para sempre à taxa da **perpetuidade** (valor terminal = FCF do ano 10 × "
            "(1 + perpetuidade) ÷ (desconto − perpetuidade)).\n"
            "3. Soma tudo a valor presente, subtrai a dívida líquida e divide pelo nº de ações.\n"
            "4. Procura o **g** que deixa esse valor por ação igual ao preço de hoje.\n\n"
            "**Como ler:** se o crescimento implícito é bem maior do que a empresa já entregou, o preço embute "
            "expectativas altas; se é menor, o mercado espera desaceleração. O resultado muda bastante com a taxa "
            "de desconto e a perpetuidade, então teste valores diferentes. Não funciona com FCF negativo.")


def _details(result: dict, rows: list[dict], key: str) -> None:
    with st.expander("Versão forward (P/S forward ÷ crescimento estimado do próximo ano)"):
        best_fwd = result.get("melhor_fwd")
        ui.table(rows, FORWARD_COLUMNS, highlight=lambda r: r["ticker"] == best_fwd, key=f"{key}_fwd")
        st.caption("Os anos fiscais diferem entre empresas; o período '+1y' do Yahoo é o próximo ano fiscal "
                   "de cada uma.")

    warnings = [(r["ticker"], w) for r in rows for w in r.get("avisos", [])]
    with st.expander(f"Verificações de consistência dos dados ({len(warnings)})"):
        if not warnings:
            st.write("Nenhuma divergência encontrada.")
        for ticker, w in warnings:
            st.markdown(f"- **{ticker}**: {w}")
        for r in rows:
            if r.get("fcf_ate"):
                st.caption(f"{r['ticker']}: FCF TTM = 4 trimestres até {fmt.date(r['fcf_ate'])}; "
                           f"cotação de {fmt.date(r.get('preco_em'))}.")

    with st.expander("Metodologia"):
        st.markdown(__doc__.split("Fórmulas, iguais às do prompt original:")[1])


ANALYSIS = Analysis(
    key="valuation",
    title="Valuation",
    description="Compara o ativo com pares: P/S, P/FCF, EV/EBITDA, margem bruta, crescimento e o Score "
                "Valor/Crescimento.",
    order=20,
    run=run,
    render=render,
    peer_count=2,
    peer_label="Pares para comparar (separados por vírgula)",
)
