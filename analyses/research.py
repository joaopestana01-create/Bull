"""Deep Research (prompt original: modelo de negócio, moat, catalisadores, assimetria, NVDA).

O que o yfinance permite automatizar em cada uma das 4 áreas do prompt:
  1. Modelo de negócio → descrição oficial, setor/indústria, receita e margens TTM.
                         Receita por segmento: N/A (só existe no 10-K/release).
  2. Moat              → top 3 concorrentes (sugeridos pela indústria) e indicadores de vantagem
                         (margens, ROE, crescimento) lado a lado. Julgamento qualitativo
                         (patente, custo de troca, efeito de rede): N/A.
  3. Catalisadores     → datas do calendário do Yahoo (resultados, dividendos) e consenso do próximo
                         trimestre. Lançamentos, eventos regulatórios e parcerias: N/A.
  4. Assimetria        → piso = EPS base × (1 − estresse) × múltiplo de piso
                         teto = EPS projetado do próximo ano × múltiplo de teto
                         razão = upside ÷ |downside|. As premissas são ajustáveis nos controles.
                         EPS base = último EPS trimestral ajustado × 4 (run-rate), como na análise original.
                         Cenário "consenso errado": mesmo cálculo com o EPS projetado 20% abaixo do consenso.
"""
from __future__ import annotations

import datetime as dt

import plotly.graph_objects as go
import streamlit as st

from analyses.base import Analysis
from core import ai, ai_context, ai_ui, fmt, fundamentals, ui
from core.data import Snapshot
from core.metrics import asymmetry, asymmetry_verdict, is_num, num, safe_div

DEFAULT_STRESS, DEFAULT_FLOOR_MULTIPLE, DEFAULT_CEILING_MULTIPLE = 0.50, 15.0, 20.0
CONSENSUS_MISS = 0.20  # cenário "consenso errado": EPS projetado 20% abaixo do consenso


def _iso(value) -> str | None:
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return None


def _eps_in_quote_ccy(snap: Snapshot, value, currency=None) -> float | None:
    if value is None:
        return None
    currency = currency or snap.info.get("financialCurrency")
    if not currency or currency == snap.currency:
        return value
    return snap.to_quote_ccy(value)


def _business(snap: Snapshot) -> dict:
    i = snap.info
    return {
        "empresa": snap.name,
        "setor": i.get("sector"),
        "industria": i.get("industry"),
        "pais": i.get("country"),
        "funcionarios": num(i.get("fullTimeEmployees")),
        "site": i.get("website"),
        "descricao": i.get("longBusinessSummary"),
        "receita_ttm": snap.to_quote_ccy(num(i.get("totalRevenue"))),
        "moeda": snap.currency,
        "margem_bruta": safe_div(num(i.get("grossProfits")), num(i.get("totalRevenue"))),
        "margem_operacional": num(i.get("operatingMargins")),
        "margem_liquida": num(i.get("profitMargins")),
    }


def _competitor_row(snap: Snapshot) -> dict:
    i = snap.info
    growth = num(i.get("revenueGrowth"))
    return {
        "ticker": snap.symbol,
        "empresa": snap.name,
        "market_cap": num(i.get("marketCap")),
        "moeda": snap.currency,
        "margem_bruta": safe_div(num(i.get("grossProfits")), num(i.get("totalRevenue"))),
        "margem_operacional": num(i.get("operatingMargins")),
        "roe": num(i.get("returnOnEquity")),
        "cresc_receita": growth * 100 if growth is not None else None,
    }


def _catalysts(snap: Snapshot) -> list[dict]:
    cal = snap.calendar or {}
    today = snap.fetched_at.date()
    events = []
    for d in cal.get("Earnings Date") or []:
        if isinstance(d, dt.date) and d < today:
            # O Yahoo demora a publicar a próxima data; o consenso exibido já seria do trimestre seguinte.
            events.append({"evento": "Último resultado divulgado", "data": _iso(d),
                           "detalhe": "Próxima data de resultados ainda não publicada no Yahoo (N/A)."})
            continue
        detail = (f"Consenso: EPS {fmt.number(cal.get('Earnings Average'))} "
                  f"(faixa {fmt.number(cal.get('Earnings Low'))}–{fmt.number(cal.get('Earnings High'))}); "
                  f"receita {fmt.money(cal.get('Revenue Average'))}")
        events.append({"evento": "Divulgação de resultados", "data": _iso(d), "detalhe": detail})
    if cal.get("Ex-Dividend Date"):
        events.append({"evento": "Data ex-dividendo", "data": _iso(cal["Ex-Dividend Date"]), "detalhe": ""})
    if cal.get("Dividend Date"):
        events.append({"evento": "Pagamento de dividendo", "data": _iso(cal["Dividend Date"]), "detalhe": ""})
    return sorted(events, key=lambda e: e["data"] or "")


def _asymmetry_inputs(snap: Snapshot) -> dict:
    hist = snap.earnings_history
    base_eps, base_source = None, None
    if hist is not None and "epsActual" in hist.columns:
        eps = hist["epsActual"].dropna()
        if not eps.empty:
            last = num(eps.sort_index().iloc[-1])
            if last is not None:
                base_eps = _eps_in_quote_ccy(snap, last * 4)
                base_source = (f"EPS ajustado do último trimestre ({fmt.number(last)} em "
                               f"{fmt.date(eps.sort_index().index[-1])}) × 4")
    if base_eps is None and num(snap.info.get("trailingEps")) is not None:
        base_eps = _eps_in_quote_ccy(snap, num(snap.info.get("trailingEps")))
        base_source = "EPS GAAP dos últimos 12 meses (trailingEps)"

    fwd_eps, fwd_source = None, None
    est = snap.earnings_estimate
    if est is not None and "+1y" in est.index:
        currency = est.at["+1y", "currency"] if "currency" in est.columns else None
        fwd_eps = _eps_in_quote_ccy(snap, num(est.at["+1y", "avg"]), currency)
        n = num(est.at["+1y", "numberOfAnalysts"]) if "numberOfAnalysts" in est.columns else None
        fwd_source = f"Consenso de EPS do próximo ano fiscal ({fmt.number(n, 0)} analistas)"
    targets = snap.price_targets or {}
    return {
        "preco": snap.price,
        "moeda": snap.currency,
        "eps_base": base_eps,
        "eps_base_fonte": base_source,
        "eps_projetado": fwd_eps,
        "eps_projetado_fonte": fwd_source,
        "alvos": {k: num(targets.get(k)) for k in ("low", "median", "mean", "high")},
        "padroes": {"estresse": DEFAULT_STRESS, "multiplo_piso": DEFAULT_FLOOR_MULTIPLE,
                    "multiplo_teto": DEFAULT_CEILING_MULTIPLE},
    }


def _quality(snap: Snapshot) -> dict:
    """Qualidade do negócio: ROIC, conversão de caixa, alavancagem e variação do nº de ações."""
    i = snap.info
    roic = fundamentals.roic_history(snap.income_annual, snap.balance_annual)
    last_roic = next((r for r in reversed(roic) if r["roic"] is not None), None)
    conversion = fundamentals.fcf_conversion(snap.income_annual, snap.cashflow_annual)
    conv_value = conversion["media"] if conversion["media"] is not None else conversion["ultimo"]
    leverage = fundamentals.net_debt_to_ebitda(num(i.get("totalDebt")), num(i.get("totalCash")), num(i.get("ebitda")))
    shares = fundamentals.share_change(snap.balance_annual, snap.splits)
    f = fundamentals
    return {
        "roic": {"anos": roic, "ultimo": last_roic["roic"] if last_roic else None,
                 "ano_fiscal": last_roic["ano_fiscal"] if last_roic else None,
                 "status": f.status(last_roic["roic"] if last_roic else None, f.ROIC_GOOD, f.ROIC_BAD)},
        "conversao": {**conversion, "status": f.status(conv_value, f.FCF_CONV_GOOD, f.FCF_CONV_BAD)},
        "alavancagem": {**leverage, "moeda": i.get("financialCurrency") or snap.currency,
                        "status": f.status(leverage["razao"], f.NET_DEBT_EBITDA_GOOD, f.NET_DEBT_EBITDA_BAD,
                                           higher_is_better=False)},
        "acoes": {**shares, "status": f.status(shares["variacao"], f.SHARES_GOOD, f.SHARES_BAD,
                                               higher_is_better=False)},
    }


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    return {
        "as_of": snap.as_of(),
        "qualidade": _quality(snap),
        "ticker": snap.symbol,
        "negocio": _business(snap),
        "concorrentes": [_competitor_row(s) for s in [snap, *peers]],
        "catalisadores": _catalysts(snap),
        "assimetria": _asymmetry_inputs(snap),
    }


COMPETITOR_COLUMNS = [
    ("ticker", "Ticker", None),
    ("empresa", "Empresa", None),
    ("market_cap", "Market cap", fmt.money),
    ("moeda", "Moeda", None),
    ("margem_bruta", "Margem bruta", fmt.pct),
    ("margem_operacional", "Margem operacional", fmt.pct),
    ("roe", "ROE", fmt.pct),
    ("cresc_receita", "Cresc. receita YoY", fmt.pct_value),
]


def _render_business(b: dict, ticker: str | None, live: bool) -> None:
    text, is_pt = (ai_ui.translated(b.get("descricao"), ticker) if live and ticker
                   else (b.get("descricao"), False))
    if text:
        ui.clamp_text(text)
        st.caption("Descrição do Yahoo Finance, traduzida pela IA." if is_pt
                   else "Descrição do Yahoo Finance (original em inglês).")
    else:
        ui.na_note("o Yahoo não traz descrição para esta empresa.")
    ui.kv_grid([
        ("Receita TTM", fmt.money(b.get("receita_ttm"), b.get("moeda", ""))),
        ("Setor", b.get("setor") or fmt.NA),
        ("Margem bruta", fmt.pct(b.get("margem_bruta"))),
        ("Indústria", b.get("industria") or fmt.NA),
        ("Margem operacional", fmt.pct(b.get("margem_operacional"))),
        ("País", b.get("pais") or fmt.NA),
        ("Margem líquida", fmt.pct(b.get("margem_liquida"))),
        ("Funcionários", fmt.number(b.get("funcionarios"), 0)),
    ])
    ui.na_note("receita por segmento e explicação 'em português claro' do produto exigem o 10-K / release.")


def _render_asymmetry(a: dict, key: str) -> None:
    defaults = a.get("padroes", {})
    c = st.columns(3)
    stress = c[0].slider("Estresse no lucro (queda do EPS)", 0, 90, int(defaults.get("estresse", 0.5) * 100), 5,
                         format="%d%%", key=f"{key}_stress") / 100
    floor_mult = c[1].slider("Múltiplo P/L do piso", 3.0, 40.0, float(defaults.get("multiplo_piso", 15.0)), 0.5,
                             key=f"{key}_floor")
    ceil_mult = c[2].slider("Múltiplo P/L do teto", 5.0, 60.0, float(defaults.get("multiplo_teto", 20.0)), 0.5,
                            key=f"{key}_ceil")
    price, cur = a.get("preco"), a.get("moeda", "")
    r = asymmetry(price, a.get("eps_base"), stress, floor_mult, a.get("eps_projetado"), ceil_mult)

    targets = a.get("alvos", {})
    ui.kv_grid([
        ("Preço atual", f"{cur} {fmt.number(price)}"),
        ("Razão alta/queda", fmt.number(r["razao"], 1) + ("x" if r["razao"] is not None else "")),
        ("Piso estimado", f"{cur} {fmt.number(r['piso'])}", r["downside"]),
        ("Alvo médio analistas", f"{cur} {fmt.number(targets.get('mean'))}"),
        ("Teto estimado", f"{cur} {fmt.number(r['teto'])}", r["upside"]),
    ])
    st.info(asymmetry_verdict(r))

    fwd_eps = a.get("eps_projetado")
    wrong_eps = fwd_eps * (1 - CONSENSUS_MISS) if is_num(fwd_eps) else None
    w = asymmetry(price, a.get("eps_base"), stress, floor_mult, wrong_eps, ceil_mult)
    st.markdown("#### Cenário \"consenso errado\"")
    st.markdown(f"EPS projetado {fmt.pct(CONSENSUS_MISS, 0)} abaixo do consenso "
                f"({fmt.number(fwd_eps)} → {fmt.number(wrong_eps)}), mesmo piso e mesmo múltiplo de teto.")
    ui.kv_grid([
        ("Teto (consenso −20%)", f"{cur} {fmt.number(w['teto'])}", w["upside"]),
        ("Razão alta/queda", fmt.number(w["razao"], 1) + ("x" if w["razao"] is not None else "")),
        ("Teto perdido vs. consenso", f"{cur} {fmt.number(w['teto'] - r['teto'])}"
         if is_num(w["teto"]) and is_num(r["teto"]) else fmt.NA),
    ])
    st.info(asymmetry_verdict(w))

    points = [("Piso", r["piso"], ui.RED), ("Preço", price, ui.TEXT), ("Teto", r["teto"], ui.GREEN),
              ("Teto (consenso −20%)", w["teto"], ui.GRAY_LIGHT)]
    points += [(f"Alvo {lbl}", targets.get(k), ui.GRAY) for k, lbl in
               (("low", "mín."), ("mean", "médio"), ("high", "máx."))]
    points = [p for p in points if p[1] is not None]
    if len(points) >= 2:
        fig = go.Figure()
        values = [p[1] for p in points]
        fig.add_shape(type="line", x0=min(values), x1=max(values), y0=0, y1=0, line=dict(color=ui.SEP, width=4))
        # Rótulos alternados acima/abaixo da linha para não se sobreporem quando os valores são próximos
        for idx, (label, value, color) in enumerate(sorted(points, key=lambda p: p[1])):
            fig.add_trace(go.Scatter(x=[value], y=[0], mode="markers+text", text=[f"{label}<br>{fmt.number(value)}"],
                                     textposition="top center" if idx % 2 == 0 else "bottom center",
                                     textfont=dict(color=ui.TEXT, size=12),
                                     marker=dict(size=12, color=color), showlegend=False))
        fig.update_layout(height=230, margin=dict(t=20, b=10, l=10, r=10),
                          yaxis=dict(visible=False, range=[-2, 2]), xaxis_title=cur)
        ui.chart(fig, f"{key}_range")
    st.caption(f"EPS base: {fmt.number(a.get('eps_base'))} ({a.get('eps_base_fonte') or fmt.NA}). "
               f"EPS projetado: {fmt.number(a.get('eps_projetado'))} ({a.get('eps_projetado_fonte') or fmt.NA}). "
               f"Piso = EPS base × (1 − estresse) × múltiplo do piso; teto = EPS projetado × múltiplo do teto.")


QUALITY_LABELS = {"green": ":green[●] bom", "yellow": ":yellow[●] atenção", "red": ":red[●] fraco",
                  "na": ":gray[●] N/D"}
ROIC_COLUMNS = [("ano_fiscal", "Ano fiscal até", lambda v: fmt.date(v, with_time=False)),
                ("nopat", "Lucro operacional após IR", fmt.money), ("capital_investido", "Capital investido", fmt.money),
                ("roic", "ROIC", fmt.pct)]


def _quality_item(title: str, status: str, value: str, explanation: str, date_note: str, key: str) -> None:
    with ui.card(key):
        st.markdown(f"**{title}**{ui.help_html(title)} · {QUALITY_LABELS.get(status, QUALITY_LABELS['na'])}",
                    unsafe_allow_html=True)
        st.markdown(f"<div class='lead'>{value}</div>", unsafe_allow_html=True)
        st.write(explanation)
        st.caption(date_note)


def _render_quality(q: dict, as_of: dict, key: str) -> None:
    f = fundamentals
    pct = lambda v: fmt.nd(fmt.pct(v))  # noqa: E731
    fy = lambda v: fmt.nd(fmt.date(v, with_time=False))  # noqa: E731

    roic = q.get("roic") or {}
    _quality_item(
        "ROIC (retorno sobre o capital investido)", roic.get("status", "na"), pct(roic.get("ultimo")),
        f"Lucro operacional depois do IR ÷ (dívida + patrimônio − caixa): quanto o negócio rende sobre o dinheiro "
        f"aplicado nele. Verde a partir de {f.ROIC_GOOD:.0%}; vermelho abaixo de {f.ROIC_BAD:.0%}.",
        f"Ano fiscal até {fy(roic.get('ano_fiscal'))} · demonstrativos anuais do Yahoo Finance", f"{key}_q_roic")
    years = [r for r in roic.get("anos") or [] if r.get("roic") is not None or r.get("nopat") is not None]
    if years:
        with st.expander(f"Histórico do ROIC ({len(years)} anos)"):
            ui.table(years, ROIC_COLUMNS, key=f"{key}_q_roic_tab", na=fmt.ND)
            st.caption("Saldos de fim de ano fiscal; alíquota efetiva de IR do Yahoo (limitada a 0–50%). "
                       "Capital investido negativo (caixa maior que dívida + patrimônio) deixa o ROIC N/D.")
    elif not roic.get("anos"):
        ui.nd_note("o yfinance não trouxe EBIT e balanço anuais para calcular o ROIC.")

    conv = q.get("conversao") or {}
    value = pct(conv.get("media") if conv.get("media") is not None else conv.get("ultimo"))
    _quality_item(
        "Conversão de caixa (FCF ÷ lucro líquido)", conv.get("status", "na"),
        f"{value} <span class='gray' style='font-size:15px;font-weight:600'>soma de 3 anos · último ano "
        f"{pct(conv.get('ultimo'))}</span>",
        f"Quanto do lucro contábil vira caixa livre de verdade. Verde a partir de {f.FCF_CONV_GOOD:.0%}; vermelho "
        f"abaixo de {f.FCF_CONV_BAD:.0%} (lucro que não vira caixa merece desconfiança).",
        f"Ano fiscal até {fy(conv.get('ano_fiscal'))} · demonstrativos anuais do Yahoo Finance", f"{key}_q_conv")

    lev = q.get("alavancagem") or {}
    ratio = lev.get("razao")
    lev_value = fmt.ND if ratio is None else ("caixa líquido" if ratio < 0 else fmt.mult(ratio))
    _quality_item(
        "Dívida líquida ÷ EBITDA", lev.get("status", "na"),
        f"{lev_value} <span class='gray' style='font-size:15px;font-weight:600'>dívida líquida "
        f"{fmt.nd(fmt.money(lev.get('divida_liquida'), lev.get('moeda') or ''))}</span>",
        f"Quantos anos de geração de caixa operacional (EBITDA) pagariam a dívida. Verde até "
        f"{f.NET_DEBT_EBITDA_GOOD:g}x ou com caixa líquido; vermelho acima de {f.NET_DEBT_EBITDA_BAD:g}x."
        + (f" ({lev['motivo']})" if lev.get("motivo") else ""),
        f"Dívida e caixa do último balanço; EBITDA dos últimos 12 meses · coletado em "
        f"{fmt.nd(fmt.date(as_of.get('coletado_em')))}", f"{key}_q_lev")

    sh = q.get("acoes") or {}
    change = sh.get("variacao")
    sh_value = fmt.ND if change is None else fmt.signed_pct(change)
    meaning = "" if change is None else (" · recompras" if change < -0.001 else " · diluição" if change > 0.001
                                          else " · estável")
    _quality_item(
        "Nº de ações em 3 anos", sh.get("status", "na"),
        f"{sh_value}<span class='gray' style='font-size:15px;font-weight:600'>{meaning}</span>",
        f"Queda = a empresa recomprou ações (cada ação fica com um pedaço maior do lucro); alta = diluição "
        f"(emissões, remuneração em ações). Verde até +{f.SHARES_GOOD:.0%} em 3 anos; vermelho acima de "
        f"+{f.SHARES_BAD:.0%}." + (f" N/D: {sh['motivo']}" if sh.get("motivo") else "")
        + (f" Contagem {sh['nota']}." if sh.get("nota") else ""),
        f"Anos fiscais de {fy(sh.get('de'))} a {fy(sh.get('ate'))} · balanços anuais do Yahoo Finance", f"{key}_q_acoes")


def _ai_summary(result: dict, key: str) -> None:
    ticker = result.get("ticker")
    with ui.section("Resumo IA", f"{key}_ia"):
        ai_ui.generate_panel(
            kind="resumo", ticker=ticker, prompt=ai.SUMMARY_PROMPT.format(ticker=ticker), key=f"{key}_ia",
            context_fn=lambda: ai_context.build({**ai_context.collected(ticker), "research": result}, ticker),
            label="Resumo IA",
            help_text="Pontos fortes, riscos e o que acompanhar, escritos pelo Claude com os dados de todas as abas. "
                      "Fica guardado até o fim do dia: clicar de novo não gera custo.")


def render(result: dict, key: str) -> None:
    ui.data_caption(result.get("as_of"))
    live = not key.startswith("hist_")  # no histórico, só os dados salvos (sem IA)
    with ui.section("Modelo de negócio", f"{key}_negocio"):
        _render_business(result.get("negocio", {}), result.get("ticker"), live)
    if live:
        _ai_summary(result, key)

    with ui.section("Moat e concorrentes", f"{key}_moat"):
        rows = result.get("concorrentes", [])
        ticker = result.get("ticker")
        ui.table(rows, COMPETITOR_COLUMNS, highlight=lambda r: r["ticker"] == ticker, key=f"{key}_comp")
        st.caption("Margens e ROE acima dos concorrentes são um *indício* de vantagem durável (preço ou custo), "
                   "não uma prova.")
        ui.na_note("a avaliação qualitativa do moat (patentes, custo de troca, efeito de rede, estrutura de custos) "
                   "não está disponível via yfinance.")

    if result.get("qualidade"):  # análises salvas antes desta versão não têm a seção
        with ui.section("Qualidade do negócio", f"{key}_qualidade"):
            _render_quality(result["qualidade"], result.get("as_of") or {}, key)

    with ui.section("Catalisadores (próximos 12 meses)", f"{key}_catalisadores"):
        events = result.get("catalisadores", [])
        if events:
            ui.table(events, [("data", "Data", lambda v: fmt.date(v, with_time=False)), ("evento", "Evento", None),
                              ("detalhe", "Detalhe", None)], key=f"{key}_cat")
        else:
            ui.na_note("nenhuma data no calendário do Yahoo para este ativo.")
        ui.na_note("lançamentos de produto, eventos regulatórios e parcerias não estão disponíveis via yfinance.")

    with ui.section("Assimetria: piso baixo vs. teto alto?", f"{key}_assimetria"):
        _render_asymmetry(result.get("assimetria", {}), key)
        with st.expander("Metodologia e limites"):
            st.markdown(__doc__.split("O que o yfinance permite automatizar em cada uma das 4 áreas do prompt:")[1])


ANALYSIS = Analysis(
    key="research",
    title="Deep Research",
    description="Modelo de negócio, moat vs. top 3 concorrentes, catalisadores e assimetria piso/teto.",
    order=10,
    run=run,
    render=render,
    peer_count=3,
    peer_label="Top 3 concorrentes (separados por vírgula)",
)
