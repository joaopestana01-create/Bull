"""Minha carteira vs. CDI: retorno em reais das posições salvas em rules.json, comparado com o CDI acumulado
(Banco Central, SGS série 12) e com o S&P 500 convertido para reais.

- Preços: fechamentos diários do Yahoo, ajustados por dividendos e desdobramentos (o gráfico reflete o
  retorno total da ação). Posições em US$ viram reais pela cotação USDBRL=X do mesmo dia.
- Gráfico: carteira comprada no início do período com os pesos atuais ("% da carteira", renormalizados
  para somar 100%), sem rebalancear. É uma aproximação: não considera aportes em datas diferentes.
- Tabela: cada posição desde a sua data da compra (com o preço médio, se informado), separando o retorno
  em ação (moeda original) e câmbio. Total em R$ = (1 + ação) × (1 + câmbio) − 1; o "efeito combinado" é
  a diferença entre o total e a soma ação + câmbio.
- CDI: taxa diária da série 12, acumulada nos dias úteis depois da data inicial até hoje.
- S&P 500 (^GSPC) é o índice de preço, sem dividendos.
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.request

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from analyses import charts
from analyses.base import Analysis
from core import fmt, rules, ui
from core import portfolio as p

SGS_URL = ("https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados?formato=json"
           "&dataInicial={ini}&dataFinal={fim}")
PERIODS = {"Desde a compra": None, "1A": 1, "2A": 2, "5A": 5}
BENCHMARK = "^GSPC"


# --- coleta -----------------------------------------------------------------------------------------------------
@st.cache_data(ttl=60 * 60, show_spinner=False)
def fetch_cdi(start_iso: str, end_iso: str) -> tuple[list[dict], str]:
    """Taxas diárias do CDI (SGS 12) entre as datas. Erros sobem (e não ficam no cache)."""
    records = []
    for ini, fim in p.sgs_windows(dt.date.fromisoformat(start_iso), dt.date.fromisoformat(end_iso)):
        url = SGS_URL.format(ini=ini.strftime("%d/%m/%Y"), fim=fim.strftime("%d/%m/%Y"))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (URL fixa do Banco Central)
            records += json.loads(resp.read().decode("utf-8"))
    return records, dt.datetime.now().astimezone().isoformat(timespec="seconds")


@st.cache_data(ttl=60 * 60, show_spinner=False)
def fetch_sgs_last(code: int, count: int = 5) -> list[dict]:
    """Últimos `count` valores de uma série do SGS (12 = CDI diário, 432 = meta da Selic). Erros sobem."""
    url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{int(code)}/dados/ultimos/{int(count)}?formato=json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 (URL fixa do Banco Central)
        return json.loads(resp.read().decode("utf-8"))


def _cdi(start: dt.date, end: dt.date) -> tuple[pd.Series | None, str | None, str | None]:
    """(taxas, coletado_em, erro)."""
    try:
        records, fetched = fetch_cdi(start.isoformat(), end.isoformat())
    except Exception as e:  # o Banco Central fora do ar não derruba a aba
        return None, None, f"Banco Central indisponível ({type(e).__name__})."
    rates = p.parse_sgs(records)
    return rates, fetched, None if rates is not None else "o Banco Central não retornou taxas para o período."


def _closes(ticker: str) -> tuple[pd.Series | None, str | None]:
    df, _ = charts.fetch_daily(ticker)
    return (p.daily(df["Close"]) if df is not None else None), charts.fetch_currency(ticker)


# --- posições -----------------------------------------------------------------------------------------------------
def _positions_editor(key: str) -> dict:
    stored = rules.load()
    positions = stored.get("posicoes", {})
    df = pd.DataFrame([{"Ticker": t, "% da carteira": v.get("pct_carteira"), "Preço médio": v.get("preco_medio"),
                        "Data da compra": pd.to_datetime(v.get("data_compra")).date() if v.get("data_compra") else None}
                       for t, v in positions.items()],
                      columns=["Ticker", "% da carteira", "Preço médio", "Data da compra"])
    df["Data da compra"] = pd.to_datetime(df["Data da compra"])  # vazio vira NaT (célula em branco, não "None")
    edited = st.data_editor(
        df, num_rows="dynamic", hide_index=True, width="stretch", key=f"{key}_posicoes",
        column_config={
            "Ticker": st.column_config.TextColumn("Ticker", required=True),
            "% da carteira": st.column_config.NumberColumn("% da carteira", min_value=0.0, max_value=100.0,
                                                           step=0.5, format="%.1f%%"),
            "Preço médio": st.column_config.NumberColumn("Preço médio (moeda do ativo)", min_value=0.0,
                                                         format="%.2f"),
            "Data da compra": st.column_config.DateColumn("Data da compra", format="DD/MM/YYYY",
                                                          max_value=dt.date.today()),
        })
    current = {}
    for _, r in edited.iterrows():
        ticker = str(r.get("Ticker") or "").strip().upper()
        if not ticker or ticker == "NAN":
            continue
        old = positions.get(ticker, {})
        bought = r.get("Data da compra")
        current[ticker] = {**rules.EMPTY_POSITION, **old,
                           "pct_carteira": float(r["% da carteira"]) if pd.notna(r.get("% da carteira")) else None,
                           "preco_medio": float(r["Preço médio"]) if pd.notna(r.get("Preço médio")) else None,
                           "data_compra": pd.Timestamp(bought).date().isoformat() if pd.notna(bought) else None}
    c1, c2 = st.columns([1, 3], vertical_alignment="center")
    if c1.button("Salvar posições", key=f"{key}_salvar", type="primary"):
        stored["posicoes"] = current
        rules.save(stored)
        st.toast("Posições salvas em rules.json.")
    c2.caption("As mesmas posições de Sinais → Minhas regras (a tese de cada ativo é preservada). Preço médio na "
               "moeda do ativo; deixe a data em branco se não souber.")
    return current


# --- cálculo --------------------------------------------------------------------------------------------------------
def _years_ago(today: dt.date, years: int) -> dt.date:
    return (pd.Timestamp(today) - pd.DateOffset(years=years)).date()  # 29/02 vira 28/02


def _start_date(choice: str, positions: dict, today: dt.date) -> tuple[dt.date, str | None]:
    years = PERIODS[choice]
    if years:
        return _years_ago(today, years), None
    dates = [dt.date.fromisoformat(v["data_compra"]) for v in positions.values()
             if v.get("data_compra") and (v.get("pct_carteira") or 0) > 0]
    if dates:
        return min(dates), None
    return _years_ago(today, 1), "Nenhuma posição tem data da compra: mostrando o último ano."


def _position_row(ticker: str, pos: dict, close, ccy, fx, rates, chart_start: dt.date, today: dt.date) -> dict:
    bought = pos.get("data_compra")
    start = dt.date.fromisoformat(bought) if bought else chart_start
    row = {"ticker": ticker, "moeda": ccy, "desde": start.isoformat(),
           "base": "preço médio" if bought and pos.get("preco_medio") else "fechamento",
           "sem_data": not bought, "pct": pos.get("pct_carteira")}
    if close is None:
        return {**row, "motivo": "sem preços no Yahoo"}
    p0 = pos.get("preco_medio") if bought and pos.get("preco_medio") else p.value_on(close, start)
    p1 = float(close.iloc[-1])
    if ccy == "BRL":
        split = p.split_return(p0, p1)
    elif ccy == "USD":
        split = p.split_return(p0, p1, p.value_on(fx, start), p.value_on(fx, today))
    else:
        split = {"acao": p.split_return(p0, p1)["acao"], "cambio": None, "combinado": None, "total": None}
    factor = p.cdi_factor(rates, start, today)
    return {**row, "preco_inicial": p0, "preco_atual": p1, **split,
            "cdi": factor - 1 if factor is not None else None, "ate": close.index[-1].date().isoformat()}


def compute(positions: dict, choice: str, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    start, note = _start_date(choice, positions, today)
    usd, fx_time = charts.fetch_usdbrl()
    fx = p.daily(usd)
    starts = [start] + [dt.date.fromisoformat(v["data_compra"]) for v in positions.values() if v.get("data_compra")]
    rates, cdi_time, cdi_error = _cdi(min(starts), today)

    prices_brl, weights, rows = {}, {}, []
    for ticker, pos in positions.items():
        close, ccy = _closes(ticker)
        rows.append(_position_row(ticker, pos, close, ccy, fx, rates, start, today))
        if (pos.get("pct_carteira") or 0) > 0:
            prices_brl[ticker] = p.to_brl(close, ccy, fx)
            weights[ticker] = pos["pct_carteira"]
    port = p.buy_and_hold(prices_brl, weights, start)
    left_out = [t for t in weights if prices_brl.get(t) is None or p.value_on(prices_brl[t], start) is None]

    bench, _ = _closes(BENCHMARK)
    bench_brl = p.to_brl(bench, "USD", fx)
    lines = {"Carteira em R$": port}
    if port is not None:
        if bench_brl is not None and p.value_on(bench_brl, start):
            lines["S&P 500 em R$"] = (p.BASE * bench_brl / p.value_on(bench_brl, start)).reindex(
                bench_brl.index.union(port.index)).ffill().reindex(port.index)
        lines["CDI"] = p.cdi_index(rates, port.index, start)
    return {
        "inicio": start.isoformat(), "fim": port.index[-1].date().isoformat() if port is not None else None,
        "nota_inicio": note, "linhas": lines, "posicoes": rows, "fora": left_out,
        "retornos": {name: p.period_return(s) for name, s in lines.items()},
        "cdi_coletado_em": cdi_time, "cdi_erro": cdi_error, "cambio_coletado_em": fx_time,
        "cambio_atual": p.value_on(fx, today) if fx is not None else None,
        "pesos": {t: w for t, w in weights.items() if t not in left_out},
    }


# --- exibição -------------------------------------------------------------------------------------------------------
ROW_COLUMNS = [
    ("ticker", "Ticker", None), ("moeda", "Moeda", None),
    ("desde", "Desde", lambda v: fmt.date(v, with_time=False)), ("base", "Base", None),
    ("preco_inicial", "Preço inicial", fmt.number), ("preco_atual", "Preço atual", fmt.number),
    ("acao", "Ação", fmt.signed_pct), ("cambio", "Câmbio", fmt.signed_pct),
    ("combinado", "Combinado", fmt.signed_pct), ("total", "Total em R$", fmt.signed_pct),
    ("cdi", "CDI", fmt.signed_pct),
]


def _chart(lines: dict, key: str) -> None:
    fig = go.Figure()
    styles = {"Carteira em R$": dict(color=ui.TEXT, width=2.4), "CDI": dict(color=ui.GRAY_LIGHT, width=1.6),
              "S&P 500 em R$": dict(color=ui.GRAY, width=1.6, dash="dash")}
    for name, s in lines.items():
        if s is None:
            continue
        s = s.dropna()
        fig.add_trace(go.Scatter(x=s.index, y=s, name=name, mode="lines", line=styles.get(name, {}),
                                 hovertemplate=f"{name}: %{{y:,.1f}}<extra></extra>"))
    fig.add_hline(y=p.BASE, line_dash="dot", line_color=ui.GRAY_DARK)
    fig.update_yaxes(side="right", title_text=None)
    fig.update_layout(height=380, margin=dict(t=30, b=10, l=10, r=10), legend=dict(orientation="h", y=1.1),
                      hovermode="x unified")
    ui.chart(fig, f"{key}_linhas")


def _summary(out: dict) -> None:
    r = out["retornos"]
    port, cdi = r.get("Carteira em R$"), r.get("CDI")
    if port is not None and cdi is not None:
        css = "up-text" if port >= cdi else "down-text"
        st.markdown(f"<div class='lead'>Desde {fmt.date(out['inicio'], with_time=False)}, a carteira rendeu "
                    f"<span class='{css}'>{fmt.signed_pct(port)}</span> em reais, contra {fmt.signed_pct(cdi)} do "
                    "CDI.</div>", unsafe_allow_html=True)
    ui.kv_grid([("Carteira em R$", fmt.nd(fmt.signed_pct(port))), ("CDI", fmt.nd(fmt.signed_pct(cdi))),
                ("S&P 500 em R$", fmt.nd(fmt.signed_pct(r.get("S&P 500 em R$")))),
                ("Período", f"{fmt.nd(fmt.date(out['inicio'], with_time=False))} a "
                            f"{fmt.nd(fmt.date(out['fim'], with_time=False))}")])


def _saved_view(result: dict, key: str) -> None:
    saved = result.get("carteira")
    if not saved:
        st.info("A comparação com o CDI é calculada ao vivo; abra a aba Carteira vs. CDI para vê-la.")
        return
    st.caption(f"Retrato salvo: período de {fmt.date(saved['inicio'], with_time=False)} a "
               f"{fmt.date(saved['fim'], with_time=False)}.")
    _summary(saved)
    ui.table(saved["posicoes"], ROW_COLUMNS, key=f"{key}_tab", signed=["acao", "cambio", "combinado", "total", "cdi"],
             na=fmt.ND)


def render(result: dict, key: str) -> None:
    if key.startswith("hist_"):
        _saved_view(result, key)
        return
    st.caption("Retorno em reais das posições salvas, comparado com o CDI e com o S&P 500 em reais. Não é "
               "recomendação de investimento.")
    with ui.section("Minhas posições", f"{key}_pos"):
        positions = _positions_editor(key)
    if not positions:
        ui.nd_note("nenhuma posição cadastrada. Adicione os ativos na tabela acima e salve.")
        return

    with ui.section("Minha carteira vs. CDI", f"{key}_cmp"):
        with st.container(key=f"periods-{key}_cdi"):
            choice = st.segmented_control("Período", list(PERIODS), default="Desde a compra",
                                          key=f"{key}_periodo", label_visibility="collapsed") or "Desde a compra"
        with st.spinner("Buscando preços, câmbio e CDI…"):
            out = compute(positions, choice)
        if out["nota_inicio"]:
            st.caption(out["nota_inicio"])
        if out["linhas"]["Carteira em R$"] is None:
            ui.nd_note("nenhuma posição com % da carteira e preço em R$ na data inicial.")
        else:
            _summary(out)
            _chart(out["linhas"], key)
        if out["cdi_erro"]:
            ui.nd_note(f"CDI: {out['cdi_erro']}")
        if out["fora"]:
            st.caption("Fora do gráfico (sem preço em reais na data inicial ou moeda não suportada): "
                       + ", ".join(out["fora"]) + ".")
        weights = out["pesos"]
        total = sum(weights.values())
        if weights:
            st.caption("Pesos usados (renormalizados para 100%): " + " · ".join(
                f"{t} {fmt.pct(w / total)}" for t, w in weights.items())
                + (f". Cadastrado: {fmt.pct_value(total)} da carteira; o restante não entra na conta."
                   if total < 99.5 else "."))
        st.caption(f"Preços do Yahoo (ajustados por dividendos e desdobramentos) até "
                   f"{fmt.nd(fmt.date(out['fim'], with_time=False))} · câmbio USDBRL=X "
                   f"{fmt.nd(fmt.number(out['cambio_atual'], 4))} coletado em "
                   f"{fmt.nd(fmt.date(out['cambio_coletado_em']))} · CDI: Banco Central (SGS 12) coletado em "
                   f"{fmt.nd(fmt.date(out['cdi_coletado_em']))}")

    with ui.section("Retorno por posição: ação e câmbio", f"{key}_split"):
        ui.table(out["posicoes"], ROW_COLUMNS, key=f"{key}_tab",
                 signed=["acao", "cambio", "combinado", "total", "cdi"], na=fmt.ND)
        if any(r.get("sem_data") for r in out["posicoes"]):
            st.caption("Posições sem data da compra são medidas desde o início do período, pelo fechamento daquele "
                       "dia. Informe a data (e o preço médio) na tabela de posições para medir desde a compra.")
        st.caption("Ação = variação do preço na moeda original. Câmbio = variação do dólar em reais (0 para ativos em "
                   "reais). Total em R\\$ = (1 + ação) × (1 + câmbio) − 1; combinado = total − ação − câmbio. "
                   "Com preço médio, a ação considera só o preço (sem dividendos).")
        with st.expander("Metodologia"):
            st.markdown(__doc__.split("\n\n", 1)[1].replace("\n  ", " "))

    # o que for salvo no histórico: retrato dos números (sem as séries)
    result["carteira"] = {k: out[k] for k in ("inicio", "fim", "posicoes", "retornos")}


ANALYSIS = Analysis(
    key="carteira_cdi",
    title="Carteira vs. CDI",
    description="Suas posições em reais vs. CDI acumulado e S&P 500 em reais, com o retorno separado em ação e câmbio.",
    order=42,
    run=lambda snap, peers: {"as_of": snap.as_of(), "ticker": snap.symbol},
    render=render,
)
