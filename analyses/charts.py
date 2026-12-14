"""Gráficos interativos (Plotly), atualizados ao vivo: preço, desempenho relativo, valuation, resultados
trimestrais, margens, carteira, segmentos, correlação, distância da máxima e histórico salvo.

Os dados de mercado ficam em cache por 5 minutos; o botão "Atualizar" força nova coleta. Os gráficos não são
guardados no histórico (são sempre gerados com os dados do momento).
"""
from __future__ import annotations

import datetime as dt

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf
from plotly.subplots import make_subplots

from analyses import valuation
from analyses.base import Analysis
from core import chartdata as cd
from core import fmt, history, rules, ui
from core import peers as peers_mod
from core.data import Snapshot, TickerNotFound, get_snapshot, invalidate
from core.indicators import drawdown_from_high, sma
from core.metrics import is_num

CACHE_TTL = 5 * 60
AUTO_REFRESH_SECONDS = 5 * 60
BENCHMARK = "^GSPC"
MAX_TICKERS = 8
SYMBOL = {"USD": "US$", "BRL": "R$"}
OHLC = ["Open", "High", "Low", "Close"]
PALETTE = [ui.TEXT, ui.GRAY_LIGHT, ui.GRAY, "#636366", ui.GRAY_DARK, "#AEAEB2", "#7C7C80", "#3A3A3C"]
DASHES = [None, None, "dot", "dash", "dashdot", "longdash", "dot", "dash"]  # distingue séries em tons de cinza


class ND(Exception):
    """Dado indisponível: o gráfico mostra "N/D" com este motivo."""


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# --- coleta (cache de 5 minutos) ------------------------------------------------------------------------------
@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_daily(symbol: str) -> tuple[pd.DataFrame | None, str]:
    try:
        h = yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=True)
    except Exception:
        h = None
    if h is None or h.empty:
        return None, _now_iso()
    return h[OHLC + ["Volume"]].dropna(subset=["Close"]), _now_iso()


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_intraday(symbol: str, period: str, interval: str) -> tuple[pd.DataFrame | None, str]:
    try:
        h = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=True)
    except Exception:
        h = None
    if h is None or h.empty:
        return None, _now_iso()
    return h[OHLC + ["Volume"]].dropna(subset=["Close"]), _now_iso()


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_currency(symbol: str) -> str | None:
    try:
        return yf.Ticker(symbol).fast_info.currency
    except Exception:
        return None


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def fetch_usdbrl() -> tuple[pd.Series | None, str]:
    try:
        h = yf.Ticker("USDBRL=X").history(period="max", interval="1d")
    except Exception:
        h = None
    return (h["Close"].dropna() if h is not None and not h.empty else None), _now_iso()


def _refresh(symbols: list[str]) -> None:
    for f in (fetch_daily, fetch_intraday, fetch_currency, fetch_usdbrl):
        f.clear()
    invalidate(symbols)


def _snapshot(symbol: str) -> Snapshot | None:
    try:
        return get_snapshot(symbol)
    except TickerNotFound:
        return None


# --- séries de preço já na moeda escolhida ----------------------------------------------------------------------
def _prices(symbol: str, period: str, target: str, fx: pd.Series | None) -> tuple[pd.DataFrame, str]:
    """OHLCV do período, convertido para `target`. Lança ND com o motivo se não der."""
    yf_period, interval, intraday = cd.PERIODS[period]
    if intraday:
        df, fetched = fetch_intraday(symbol, yf_period, interval)
    else:
        full, fetched = fetch_daily(symbol)
        df = cd.slice_period(full, period) if full is not None else None
    if df is None or df.empty:
        raise ND(f"Sem preços de {symbol} no período {period}.")
    ccy = fetch_currency(symbol)
    factors = cd.fx_factors(df.index, ccy or "", target, fx)
    if factors is None:
        raise ND(f"{symbol} é cotado em {ccy or 'moeda desconhecida'}; conversão para {target} indisponível.")
    df = df.copy()
    for c in OHLC:
        df[c] = df[c] * factors
    return df, fetched


def _stamp(last, fetched: str) -> str:
    return f"Dados até {fmt.date(last)} · coletados em {fmt.date(fetched)} · Yahoo Finance"


# --- gráficos ----------------------------------------------------------------------------------------------------
def _daily_close(sym: str, target: str, fx: pd.Series | None) -> pd.Series | None:
    full, _ = fetch_daily(sym)
    if full is None:
        return None
    factors = cd.fx_factors(full.index, fetch_currency(sym) or "", target, fx)
    return full["Close"] * factors if factors is not None else None


def _previous_close(daily: pd.Series | None, first) -> float | None:
    """Fechamento do último pregão antes do primeiro ponto do período (a linha tracejada)."""
    if daily is None or daily.empty:
        return None
    before = daily[daily.index.date < pd.Timestamp(first).date()]
    return float(before.iloc[-1]) if len(before) else None


def _chart_price(ctx: dict, key: str) -> str:
    sym, period, target, fx = ctx["foco"], ctx["periodo"], ctx["moeda"], ctx["fx"]
    df, fetched = _prices(sym, period, target, fx)
    intraday = cd.PERIODS[period][2]
    daily = _daily_close(sym, target, fx)
    prev = _previous_close(daily, df.index[0])
    last = float(df["Close"].iloc[-1])
    base = prev if prev is not None else float(df["Close"].iloc[0])
    change = last / base - 1 if base else None
    up = change is None or change >= 0
    color, rgb = (ui.GREEN, "48,209,88") if up else (ui.RED, "255,69,58")

    lo = float((df["Low"] if ctx["velas"] else df["Close"]).min())
    hi = float((df["High"] if ctx["velas"] else df["Close"]).max())
    lo, hi = min(lo, base), max(hi, base)
    pad = (hi - lo) * 0.08 or abs(hi) * 0.01 or 1.0
    floor = lo - pad

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.8, 0.2], vertical_spacing=0.04)
    if ctx["velas"]:
        fig.add_trace(go.Candlestick(x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
                                     name=sym, increasing_line_color=ui.GREEN, decreasing_line_color=ui.RED,
                                     increasing_fillcolor=ui.GREEN, decreasing_fillcolor=ui.RED), row=1, col=1)
    else:
        # base invisível no rodapé do gráfico: o degradê preenche só entre ela e a linha de preço
        fig.add_trace(go.Scatter(x=df.index, y=[floor] * len(df), mode="lines", line=dict(width=0),
                                 hoverinfo="skip", showlegend=False), row=1, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df["Close"], name=sym, mode="lines", line=dict(color=color, width=2),
                                 fill="tonexty",
                                 fillgradient=dict(type="vertical", start=floor, stop=hi,
                                                   colorscale=[[0, f"rgba({rgb},0)"], [1, f"rgba({rgb},0.30)"]]),
                                 hovertemplate="%{y:,.2f}<extra></extra>"), row=1, col=1)
    one_day = period == "1D"
    if prev is not None:
        label = "Fech. anterior" if one_day else "Fech. antes do período"
        fig.add_hline(y=prev, line_dash="dash", line_color=ui.GRAY, line_width=1, row=1, col=1,
                      annotation_text=f"{label} {fmt.number(prev)}", annotation_position="bottom left",
                      annotation_font=dict(color=ui.GRAY, size=11))
    notes = []
    if ctx["medias"]:
        if intraday:
            notes.append("Médias móveis de 50/200 dias não se aplicam a gráficos intradiários.")
        elif daily is not None:
            for window, mcolor, dash in ((50, ui.GRAY_LIGHT, None), (200, ui.GRAY, "dash")):
                ma = sma(daily, window).reindex(df.index)
                if ma.notna().any():
                    fig.add_trace(go.Scatter(x=df.index, y=ma, name=f"Média {window} dias",
                                             line=dict(color=mcolor, width=1.3, dash=dash)), row=1, col=1)
                else:
                    notes.append(f"Média de {window} dias N/D: só há {len(daily)} pregões de histórico.")
    fig.add_trace(go.Bar(x=df.index, y=df["Volume"], name="Volume", showlegend=False, marker_color=ui.GRAY_DARK,
                         marker_line_width=0, hovertemplate="Volume %{y:,.0f}<extra></extra>"), row=2, col=1)
    breaks = [dict(bounds=["sat", "mon"])] + ([dict(bounds=[16, 9.5], pattern="hour")] if intraday else [])
    fig.update_xaxes(rangebreaks=breaks, rangeslider_visible=False)
    fig.update_yaxes(range=[floor, hi + pad], side="right", row=1, col=1)
    fig.update_yaxes(showticklabels=False, showgrid=False, row=2, col=1)
    fig.update_layout(height=440, margin=dict(t=10, b=10, l=10, r=10), showlegend=ctx["medias"] and not intraday,
                      legend=dict(orientation="h", y=1.06), hovermode="x unified")
    st.markdown(f"<div class='chart-head'><span class='chart-px'>{SYMBOL[target]} {fmt.number(last)}</span>"
                f"{ui.pill(change)}<span class='gray'>{'hoje' if one_day else 'em ' + period}</span></div>",
                unsafe_allow_html=True)
    ui.chart(fig, key)
    for n in notes:
        st.caption(n)
    return _stamp(df.index[-1], fetched)


def _chart_relative(ctx: dict, key: str) -> str:
    fig, starts, missing, last, fetched = go.Figure(), {}, [], None, None
    for i, sym in enumerate(ctx["ativos"] + [BENCHMARK]):
        try:
            df, fetched = _prices(sym, ctx["periodo"], ctx["moeda"], ctx["fx"])
        except ND:
            missing.append(sym)
            continue
        line = cd.rebase(df["Close"])
        if line is None:
            missing.append(sym)
            continue
        starts[sym] = line.index[0]
        last = line.index[-1]
        bench = sym == BENCHMARK
        fig.add_trace(go.Scatter(x=line.index, y=line, name="S&P 500 (^GSPC)" if bench else sym,
                                 line=dict(color=ui.GRAY_DARK if bench else PALETTE[i % len(PALETTE)],
                                           width=1.4 if bench else 2,
                                           dash="dash" if bench else DASHES[i % len(DASHES)]),
                                 hovertemplate="%{y:.1f}"))
    if not [s for s in starts if s != BENCHMARK]:
        raise ND("Sem preços para os ativos selecionados neste período.")
    fig.add_hline(y=100, line_dash="dot", line_color=ui.GRAY_DARK)
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_layout(height=400, margin=dict(t=10, b=10, l=10, r=10), yaxis_title="Base 100",
                      legend=dict(orientation="h", y=1.1), hovermode="x unified")
    ui.chart(fig, key)
    first = min(starts.values())
    late = [f"{s} desde {fmt.date(d)}" for s, d in starts.items() if d > first + pd.Timedelta(days=3)]
    if late:
        st.caption("Cada linha começa em 100 no primeiro pregão disponível: " + "; ".join(late) + ".")
    if missing:
        st.caption("N/D: " + ", ".join(missing) + ".")
    return _stamp(last, fetched)


def _chart_valuation(ctx: dict, key: str) -> str:
    snaps = [s for s in (_snapshot(t) for t in ctx["ativos"]) if s is not None]
    if not snaps:
        raise ND("Nenhum ativo válido selecionado.")
    rows = valuation.run(snaps[0], snaps[1:])["linhas"]
    metrics = [("ps_ttm", "P/S TTM"), ("ev_ebitda", "EV/EBITDA"), ("p_fcf", "P/FCF")]
    fig, missing = go.Figure(), []
    for i, r in enumerate(rows):
        ys = [r.get(k) for k, _ in metrics]
        missing += [f"{r['ticker']} {label}" for (_, label), y in zip(metrics, ys) if y is None]
        fig.add_trace(go.Bar(x=[label for _, label in metrics], y=ys, name=r["ticker"],
                             marker_color=PALETTE[i % len(PALETTE)],
                             text=[fmt.mult(y) if y is not None else "" for y in ys], textposition="outside",
                             hovertemplate="%{x}: %{y:.1f}x"))
    fig.update_layout(barmode="group", height=380, margin=dict(t=20, b=10, l=10, r=10), yaxis_title="múltiplo (x)",
                      legend=dict(orientation="h", y=1.12))
    ui.chart(fig, key)
    if missing:
        st.caption("N/D: " + ", ".join(missing) + ".")
    return f"Cotações de {fmt.date(rows[0].get('preco_em'))} · coletadas em {fmt.date(snaps[0].as_of()['coletado_em'])}"


def _quarterly(ctx: dict) -> tuple[Snapshot, list[dict], float]:
    snap = _snapshot(ctx["foco"])
    if snap is None:
        raise ND(f"{ctx['foco']} não encontrado.")
    rows = cd.quarterly_table(snap.q_income, 8)
    if not rows:
        raise ND(f"O yfinance não tem demonstrativos trimestrais de {snap.symbol}.")
    rate = cd.latest_rate(snap.currency, ctx["moeda"], ctx["fx"])
    to_quote = snap.fx_rate
    if rate is None or not is_num(to_quote):
        raise ND(f"Conversão de {snap.info.get('financialCurrency')} para {ctx['moeda']} indisponível.")
    return snap, rows, rate * to_quote


def _chart_revenue(ctx: dict, key: str) -> str:
    snap, rows, factor = _quarterly(ctx)
    x = [fmt.date(r["trimestre"], with_time=False) for r in rows]
    fig = go.Figure()
    for field, yoy, name, color in (("receita", "yoy_receita", "Receita", ui.TEXT),
                                    ("lucro", "yoy_lucro", "Lucro líquido", ui.GRAY)):
        ys = [r[field] * factor / 1e9 if is_num(r[field]) else None for r in rows]
        labels = [f"YoY {fmt.signed_pct(r[yoy], 0)}" if r[yoy] is not None else "YoY N/D" for r in rows]
        fig.add_trace(go.Bar(x=x, y=ys, name=name, marker_color=color, text=labels, textposition="outside",
                             textangle=0, cliponaxis=False, textfont=dict(size=11),
                             hovertemplate=f"{name}: %{{y:,.2f}} bi<extra></extra>"))
    fig.update_layout(uniformtext=dict(minsize=10, mode="show"))
    fig.update_layout(barmode="group", height=380, margin=dict(t=20, b=10, l=10, r=10),
                      yaxis_title=f"{SYMBOL[ctx['moeda']]} bilhões", legend=dict(orientation="h", y=1.12))
    ui.chart(fig, key)
    st.caption(f"{snap.symbol}: o yfinance fornece {len(rows)} trimestre(s) com receita; YoY só aparece quando o "
               "trimestre de um ano antes está nos dados.")
    return f"Trimestres até {fmt.date(rows[-1]['trimestre'])} · coletados em {fmt.date(snap.as_of()['coletado_em'])}"


def _chart_margins(ctx: dict, key: str) -> str:
    snap, rows, _ = _quarterly(ctx)
    pts = [r for r in rows if r["margem_bruta"] is not None or r["margem_operacional"] is not None]
    if not pts:
        raise ND(f"Sem lucro bruto/operacional trimestral de {snap.symbol} no yfinance.")
    x = [fmt.date(r["trimestre"], with_time=False) for r in pts]
    fig = go.Figure()
    for field, name, color in (("margem_bruta", "Margem bruta", ui.TEXT),
                               ("margem_operacional", "Margem operacional", ui.GRAY)):
        ys = [r[field] * 100 if r[field] is not None else None for r in pts]
        fig.add_trace(go.Scatter(x=x, y=ys, name=name, mode="lines+markers+text", line=dict(color=color, width=2),
                                 text=[fmt.pct_value(y) if y is not None else "" for y in ys],
                                 textposition="top center", hovertemplate=f"{name}: %{{y:.1f}}%<extra></extra>"))
    fig.update_layout(height=380, margin=dict(t=20, b=10, l=10, r=10), yaxis_title="%",
                      legend=dict(orientation="h", y=1.12))
    ui.chart(fig, key)
    return f"Trimestres até {fmt.date(pts[-1]['trimestre'])} · coletados em {fmt.date(snap.as_of()['coletado_em'])}"


def _chart_portfolio(ctx: dict, key: str) -> str:
    positions = rules.load().get("posicoes", {})
    currencies = {t: fetch_currency(t) for t in positions}
    alloc = cd.allocation(positions, currencies)
    if alloc is None:
        raise ND("Nenhuma posição cadastrada. Informe o '% da minha carteira' de cada ativo na aba Sinais, em "
                 "Minhas regras (ou direto em rules.json).")
    fig = make_subplots(rows=1, cols=2, specs=[[{"type": "domain"}, {"type": "domain"}]],
                        subplot_titles=["Por ativo", "Por moeda"])
    for col, part in ((1, "por_ativo"), (2, "por_moeda")):
        items = alloc[part]
        colors = [ui.SURFACE if it["rotulo"] == "Não cadastrado" else PALETTE[i % len(PALETTE)]
                  for i, it in enumerate(items)]
        fig.add_trace(go.Pie(labels=[it["rotulo"] for it in items], values=[it["pct"] for it in items], hole=0.55,
                             marker=dict(colors=colors), textinfo="label+percent", sort=False,
                             hovertemplate="%{label}: %{value:.1f}% da carteira<extra></extra>"), 1, col)
    fig.update_layout(height=360, margin=dict(t=30, b=10, l=10, r=10), showlegend=False)
    ui.chart(fig, key)
    if alloc["total"] > 100:
        st.caption(f"Atenção: os percentuais cadastrados somam {fmt.pct_value(alloc['total'])}; revise o rules.json.")
    return f"Fonte: rules.json (lido em {fmt.date(_now_iso())}); moeda = moeda de cotação no Yahoo"


def _chart_segments(ctx: dict, key: str) -> str:
    raise ND("Receita por segmento não está disponível no yfinance. Consulte o 10-K ou o release de resultados.")


def _chart_correlation(ctx: dict, key: str) -> str:
    closes, fetched, last = {}, None, None
    for sym in ctx["ativos"]:
        try:
            df, fetched = _prices(sym, ctx["periodo"], ctx["moeda"], ctx["fx"])
        except ND:
            continue
        closes[sym] = df["Close"]
        last = df.index[-1]
    corr = cd.return_correlation(closes)
    if corr is None:
        raise ND("São necessários ao menos 2 ativos com 10 ou mais retornos em comum no período.")
    fig = px.imshow(corr, text_auto=".2f", zmin=-1, zmax=1, aspect="auto",
                    color_continuous_scale=[[0, ui.RED], [0.5, ui.SEP], [1, ui.GREEN]])
    fig.update_layout(height=380, margin=dict(t=10, b=10, l=10, r=10), coloraxis_colorbar=dict(title="ρ"))
    ui.chart(fig, key)
    kind = "intradiários" if cd.PERIODS[ctx["periodo"]][2] else "diários"
    st.caption(f"{corr.attrs.get('pontos')} retornos {kind} em comum. Perto de 1 = andam juntos; perto de 0 = "
               "independentes; negativo = em direções opostas.")
    return _stamp(last, fetched)


def _chart_drawdown(ctx: dict, key: str) -> str:
    rows, fetched, missing = [], None, []
    for sym in ctx["ativos"]:
        full, fetched = fetch_daily(sym)
        factors = (cd.fx_factors(full.index, fetch_currency(sym) or "", ctx["moeda"], ctx["fx"])
                   if full is not None else None)
        dd = drawdown_from_high(full["Close"] * factors) if factors is not None else None
        if dd is None or dd["queda"] is None:
            missing.append(sym)
            continue
        rows.append((sym, dd))
    if not rows:
        raise ND("Sem histórico de preços para os ativos selecionados.")
    fig = go.Figure(go.Bar(
        x=[s for s, _ in rows], y=[d["queda"] * 100 for _, d in rows],
        marker_color=[ui.RED if d["queda"] < -0.001 else ui.GREEN for _, d in rows],
        text=[fmt.signed_pct(d["queda"]) for _, d in rows], textposition="outside",
        customdata=[[fmt.number(d["maxima"]), fmt.date(d["data_maxima"]), fmt.number(d["preco"])] for _, d in rows],
        hovertemplate="%{x}: %{y:.1f}%<br>Máxima %{customdata[0]} em %{customdata[1]}<br>Último %{customdata[2]}"
                      "<extra></extra>"))
    fig.update_layout(height=360, margin=dict(t=20, b=10, l=10, r=10), yaxis_title="% abaixo da máxima")
    ui.chart(fig, key)
    if missing:
        st.caption("N/D: " + ", ".join(missing) + ".")
    return _stamp(max(d["data_preco"] for _, d in rows), fetched) + " · janela fixa de 52 semanas"


def _chart_history(ctx: dict, key: str) -> str:
    snap = _snapshot(ctx["foco"])
    symbol = snap.symbol if snap else ctx["foco"]
    pts = cd.history_points(history.load(), symbol)
    if len(pts) < 2:
        raise ND(f"Há {len(pts)} dia(s) com análise salva de {symbol}. Use 'Salvar no histórico' em dias diferentes "
                 "para ver a evolução.")
    idx = pd.to_datetime([p["data"] for p in pts])
    prices = pd.Series([p["preco"] for p in pts], index=idx, dtype=float)
    ccy = pts[-1].get("moeda") or "USD"
    prices = cd.convert(prices, ccy, ctx["moeda"], ctx["fx"])
    if prices is None:
        raise ND(f"Conversão de {ccy} para {ctx['moeda']} indisponível.")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=idx, y=prices, name=f"Preço ({SYMBOL[ctx['moeda']]})", mode="lines+markers",
                             line=dict(color=ui.TEXT, width=2)), secondary_y=False)
    fig.add_trace(go.Scatter(x=idx, y=[p["score"] for p in pts], name="Score Valor/Crescimento",
                             mode="lines+markers", line=dict(color=ui.GRAY, width=1.5, dash="dash")), secondary_y=True)
    fig.update_yaxes(title_text=SYMBOL[ctx["moeda"]], secondary_y=False)
    fig.update_yaxes(title_text="Score (menor = melhor)", secondary_y=True, showgrid=False)
    fig.update_layout(height=360, margin=dict(t=10, b=10, l=10, r=10), legend=dict(orientation="h", y=1.12))
    ui.chart(fig, key)
    return f"{len(pts)} dias com análise salva · última em {fmt.date(pts[-1]['salvo_em'])} · fonte: dados.json"


CHARTS = [
    ("Preço e médias móveis", "Velas (ou linha) do ativo em foco, médias de 50/200 dias e volume.", _chart_price),
    ("Desempenho relativo", "Todos começam em 100 no início do período; o S&P 500 é a referência.",
     _chart_relative),
    ("Valuation comparado", "P/S, EV/EBITDA e P/FCF lado a lado (mesmas fórmulas da aba Valuation).",
     _chart_valuation),
    ("Receita e lucro por trimestre", "Receita e lucro líquido do ativo em foco, com o crescimento anual (YoY).",
     _chart_revenue),
    ("Tendência das margens", "Margem bruta e operacional do ativo em foco, trimestre a trimestre.", _chart_margins),
    ("Minha carteira", "Alocação cadastrada em rules.json, por ativo e por moeda.", _chart_portfolio),
    ("Receita por segmento", "Quanto cada linha de negócio contribui para a receita.", _chart_segments),
    ("Correlação dos retornos", "Mostra se os ativos selecionados costumam subir e cair juntos.",
     _chart_correlation),
    ("Distância da máxima de 52 semanas", "Quanto cada ativo está abaixo do maior fechamento do último ano.",
     _chart_drawdown),
    ("Histórico das análises salvas", "Preço e Score Valor/Crescimento do ativo em foco a cada análise salva.",
     _chart_history),
]


def _card(title: str, explanation: str, draw, ctx: dict, key: str) -> None:
    with st.container(key=f"chartcard-{key}"):
        st.markdown(f"<div class='chart-title'>{title}{ui.help_html(title)}</div>", unsafe_allow_html=True)
        st.caption(explanation)
        try:
            stamp = draw(ctx, key)
        except ND as e:
            ui.nd_chart(str(e), f"{key}_nd")
            stamp = None
        except Exception as e:  # um gráfico com problema não derruba os outros
            ui.nd_chart(f"Erro ao montar o gráfico ({type(e).__name__}).", f"{key}_err")
            stamp = None
        st.caption(stamp or "Dados: N/D")


# --- aba -------------------------------------------------------------------------------------------------------------
def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    suggested = [s for s in peers_mod.suggest(snap, 2) if s != snap.input_symbol]
    return {"as_of": snap.as_of(), "ticker": snap.input_symbol, "tickers": [snap.input_symbol, *suggested]}


def _controls(result: dict, key: str) -> dict:
    base = result["tickers"]
    saved = list(rules.load().get("posicoes", {}))
    k = f"{key}_{result['ticker']}"
    c1, c2 = st.columns([3, 2])
    chosen = c1.multiselect("Ativos", options=list(dict.fromkeys(base + saved + [BENCHMARK])), default=base,
                            accept_new_options=True, max_selections=MAX_TICKERS, key=f"{k}_ativos",
                            placeholder="Digite um ticker e tecle Enter")
    chosen = list(dict.fromkeys(t.strip().upper() for t in chosen if t.strip())) or base
    focus = c2.selectbox("Ativo em foco (gráficos de um ativo só)", chosen, key=f"{k}_foco")
    with st.container(key=f"periods-{k}"):
        period = st.segmented_control("Período", list(cd.PERIODS), default="6M", key=f"{k}_periodo",
                                      label_visibility="collapsed") or "6M"
    c4, c5, c6, c7, c8 = st.columns([1, 1, 1.3, 1.6, 1.2], vertical_alignment="center")
    target = "BRL" if c4.toggle("Em R$", key=f"{k}_brl", help="Converte valores em US$ pela cotação USDBRL=X") \
        else "USD"
    candles = c5.toggle("Velas", key=f"{k}_velas", help="Ligue para ver o preço em velas (abertura, máxima, mínima "
                                                       "e fechamento)")
    averages = c6.toggle("Médias 50/200", key=f"{k}_medias", help="Médias móveis de 50 e 200 dias no gráfico de preço")
    auto = c7.toggle("Auto (5 min, pregão)", key=f"{k}_auto",
                     help="Atualiza sozinho a cada 5 minutos enquanto a bolsa de Nova York estiver aberta")
    if c8.button("Atualizar", key=f"{k}_atualizar", width="stretch"):
        _refresh(chosen + [focus, BENCHMARK])
        st.toast("Dados atualizados.")
    return {"ativos": chosen, "foco": focus, "periodo": period, "moeda": target, "velas": candles,
            "medias": averages, "auto": auto}


def render(result: dict, key: str) -> None:
    if key.startswith("hist_"):  # o app usa este prefixo ao reexibir o histórico
        st.info("Os gráficos são gerados ao vivo e não ficam salvos no histórico. Abra a aba Gráficos para vê-los.")
        return
    ui.data_caption(result.get("as_of"))
    ctx = _controls(result, key)
    is_open = cd.market_open(pd.Timestamp.now(tz="America/New_York"))
    if ctx["auto"]:
        st.caption("Atualização automática a cada 5 minutos." if is_open else
                   "Bolsa de Nova York fechada agora (pregão 9h30–16h, seg–sex; feriados não considerados): a "
                   "atualização automática volta no próximo pregão.")

    @st.fragment(run_every=AUTO_REFRESH_SECONDS if ctx["auto"] and is_open else None)
    def grid() -> None:
        fx, fx_time = fetch_usdbrl()
        ctx["fx"] = fx
        if ctx["moeda"] == "BRL":
            st.caption(f"Valores em R$ pela cotação USDBRL=X do dia de cada ponto (última: "
                       f"{fmt.number(fx.iloc[-1] if fx is not None else None, 4)}, coletada em {fmt.date(fx_time)}).")
        st.caption(f"Gráficos montados em {fmt.date(_now_iso())}. Passe o mouse para ver valores, arraste para dar "
                   "zoom (duplo clique volta) e clique na legenda para esconder séries.")
        for i, (title, explanation, draw) in enumerate(CHARTS):
            _card(title, explanation, draw, ctx, f"{key}_c{i}")

    grid()
    st.caption("Material de estudo; não é recomendação de investimento.")


ANALYSIS = Analysis(
    key="graficos",
    title="Gráficos",
    description="Gráficos interativos de preço, desempenho, valuation, resultados, carteira e correlação.",
    order=37,
    run=run,
    render=render,
)
