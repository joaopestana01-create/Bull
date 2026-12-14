"""Simulador de cenários: até 3 carteiras × cenários hipotéticos definidos pelo usuário.

Cálculo:
  valor final  = Σ (valor investido × peso do ativo) × (1 + variação do ativo no cenário)
  ganho/perda  = valor final − valor investido (em US$ e em %)
  em reais     = valores em US$ × cotação USD/BRL informada (opcional)

Valores iniciais da tabela de cenários = coluna "Mercado (%)" × beta do ativo no Yahoo (sem beta,
assume 1,0 e avisa). É só um ponto de partida: todas as células são editáveis. Célula vazia resulta
em N/A (não se assume 0%).

Diferente das outras análises, esta é interativa: `render` grava o que foi digitado em
result["entradas"] e os resultados em result["saidas"], para o botão "Salvar no histórico".
"""
from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

from analyses.base import Analysis
from core import fmt, ui
from core.data import Snapshot, TickerNotFound, get_snapshot
from core.metrics import is_num, num, portfolio_scenario

DEFAULT_AMOUNT = 500.0
MAX_PORTFOLIOS = 3
SUM_TOLERANCE = 0.01
SCENARIO_COL, MARKET_COL = "Cenário", "Mercado (%)"
DEFAULT_SCENARIOS = [("Boom da IA", 30.0), ("Neutro", 0.0), ("Correção da IA", -20.0), ("Crise severa", -40.0)]


def _usd_brl() -> dict:
    try:
        info = yf.Ticker("USDBRL=X").info
    except Exception:
        return {"taxa": None, "em": None}
    rate, ts = num(info.get("regularMarketPrice")), info.get("regularMarketTime")
    when = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(None) if is_num(ts) else None
    return {"taxa": rate, "em": when.isoformat() if when is not None else None}


def _equal_weights(tickers: list[str]) -> list[dict]:
    base = round(100 / len(tickers), 2)
    weights = [base] * len(tickers)
    weights[-1] = round(100 - base * (len(tickers) - 1), 2)
    return [{"Ticker": t, "%": w} for t, w in zip(tickers, weights)]


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    tickers = [snap.symbol, *[p.symbol for p in peers]]
    portfolios = [{"nome": f"Só {snap.symbol}", "ativa": True, "ativos": [{"Ticker": snap.symbol, "%": 100.0}]}]
    if len(tickers) > 1:
        portfolios.append({"nome": "Diversificada", "ativa": True, "ativos": _equal_weights(tickers)})
    return {
        "as_of": snap.as_of(),
        "valor": DEFAULT_AMOUNT,
        "carteiras": portfolios,
        "betas": {s.symbol: num(s.info.get("beta")) for s in [snap, *peers]},
        "usd_brl": _usd_brl(),
    }


def parse_portfolio(df: pd.DataFrame) -> tuple[list[tuple[str, float]], str | None]:
    """Linhas válidas (ticker, peso%) e uma mensagem de erro, se houver."""
    holdings: list[tuple[str, float]] = []
    for _, row in df.iterrows():
        ticker = str(row.get("Ticker") or "").strip().upper()
        if not ticker or ticker in ("NAN", "NONE"):
            continue
        weight = num(row.get("%"))
        if weight is None:
            return holdings, f"Informe o % de {ticker}."
        holdings.append((ticker, weight))
    if not holdings:
        return holdings, "Adicione ao menos um ticker."
    tickers = [t for t, _ in holdings]
    duplicated = sorted({t for t in tickers if tickers.count(t) > 1})
    if duplicated:
        return holdings, f"Ticker repetido: {', '.join(duplicated)}."
    total = sum(w for _, w in holdings)
    if abs(total - 100) > SUM_TOLERANCE:
        return holdings, f"A soma é {fmt.pct_value(total, 2)}; precisa ser 100%."
    return holdings, None


def scenario_frame(tickers: list[str], previous: pd.DataFrame | None, betas: dict[str, float | None]) -> pd.DataFrame:
    """Tabela cenário × ticker. Preserva o que já foi digitado; ticker novo = mercado × beta."""
    if previous is not None and not previous.empty and SCENARIO_COL in previous.columns:
        base = previous[[SCENARIO_COL, MARKET_COL]].copy() if MARKET_COL in previous.columns else \
            previous[[SCENARIO_COL]].assign(**{MARKET_COL: None})
    else:
        base = pd.DataFrame(DEFAULT_SCENARIOS, columns=[SCENARIO_COL, MARKET_COL])
    base = base.reset_index(drop=True)
    market = pd.to_numeric(base[MARKET_COL], errors="coerce")
    for t in tickers:
        if previous is not None and t in previous.columns:
            base[t] = pd.to_numeric(previous[t].reset_index(drop=True), errors="coerce")
        else:
            beta = betas.get(t) if is_num(betas.get(t)) else 1.0
            base[t] = (market * beta).round(1)
    base[MARKET_COL] = market
    return base


def _beta_for(ticker: str, betas: dict) -> float | None:
    if ticker not in betas:
        try:
            betas[ticker] = num(get_snapshot(ticker).info.get("beta"))
        except TickerNotFound:
            betas[ticker] = None
    return betas[ticker]


def _portfolio_inputs(result: dict, saved: dict, key: str) -> tuple[list[dict], list[dict]]:
    """Desenha as carteiras; devolve (válidas para o cálculo, todas como digitadas)."""
    base = saved.get("carteiras") or result.get("carteiras", [])
    valid, entered = [], []
    for idx, col in enumerate(st.columns(MAX_PORTFOLIOS)):
        p = base[idx] if idx < len(base) else {"nome": f"Carteira {idx + 1}", "ativa": False, "ativos": []}
        with col, ui.card(f"{key}_c{idx}"):
            active = st.checkbox("Incluir na simulação", value=p.get("ativa", True), key=f"{key}_c{idx}_on")
            name = st.text_input("Nome", value=p["nome"], key=f"{key}_c{idx}_nome").strip() or f"Carteira {idx + 1}"
            df = pd.DataFrame(p["ativos"]) if p["ativos"] else pd.DataFrame(
                {"Ticker": pd.Series(dtype="str"), "%": pd.Series(dtype="float")})
            edited = st.data_editor(
                df, num_rows="dynamic", hide_index=True, width="stretch", key=f"{key}_c{idx}_ativos",
                column_config={
                    "Ticker": st.column_config.TextColumn("Ticker", required=True),
                    "%": st.column_config.NumberColumn("% alocado", min_value=0.0, max_value=100.0, step=0.5,
                                                       format="%.2f%%"),
                })
            holdings, error = parse_portfolio(edited)
            total = sum(w for _, w in holdings)
            if active:
                if error:
                    st.error(error)
                else:
                    st.caption(f"Soma: {fmt.pct_value(total, 2)}")
                    valid.append({"nome": name, "ativos": holdings})
            entered.append({"nome": name, "ativa": active,
                            "ativos": [{"Ticker": t, "%": w} for t, w in holdings]})
    names = [p["nome"] for p in valid]
    if len(set(names)) < len(names):
        st.warning("Há carteiras com o mesmo nome; dê nomes diferentes para distinguir no gráfico.")
    return valid, entered


def _scenario_inputs(tickers: list[str], saved: dict, betas: dict, key: str) -> pd.DataFrame:
    state = st.session_state.setdefault(f"{key}_cenarios", {"tickers": None, "base": None, "versao": 0,
                                                            "editado": None})
    if state["tickers"] != tickers:
        previous = state["editado"]
        if previous is None and saved.get("cenarios"):
            previous = pd.DataFrame(saved["cenarios"])
        state["base"] = scenario_frame(tickers, previous, betas)
        state["tickers"] = tickers
        state["versao"] += 1  # novo editor: a estrutura de colunas mudou
    config = {SCENARIO_COL: st.column_config.TextColumn(SCENARIO_COL, required=True),
              MARKET_COL: st.column_config.NumberColumn(MARKET_COL, format="%.1f%%",
                                                        help="Referência usada só nos valores iniciais.")}
    for t in tickers:
        config[t] = st.column_config.NumberColumn(t, min_value=-100.0, step=1.0, format="%.1f%%")
    edited = st.data_editor(state["base"], num_rows="dynamic", hide_index=True, width="stretch",
                            column_config=config, key=f"{key}_cen_v{state['versao']}")
    state["editado"] = edited
    return edited


def _simulate(amount: float, portfolios: list[dict], scenarios: pd.DataFrame, fx: float | None) -> list[dict]:
    rows = []
    for p in portfolios:
        for _, sc in scenarios.iterrows():
            name = str(sc.get(SCENARIO_COL) or "").strip()
            if not name or name.lower() == "nan":
                continue
            r = portfolio_scenario(amount, p["ativos"], {t: num(sc.get(t)) for t, _ in p["ativos"]})
            rows.append({
                "carteira": p["nome"], "cenario": name, "valor_final": r["final"], "ganho": r["ganho"],
                "ganho_pct": r["ganho_pct"],
                "valor_final_brl": r["final"] * fx if is_num(r["final"]) and is_num(fx) else None,
                "ganho_brl": r["ganho"] * fx if is_num(r["ganho"]) and is_num(fx) else None,
            })
    return rows


def _chart(rows: list[dict], amount: float, key: str) -> None:
    data = [r for r in rows if r["valor_final"] is not None]
    if not data:
        return
    df = pd.DataFrame(data)
    fig = px.bar(df, x="cenario", y="valor_final", color="carteira", barmode="group",
                 color_discrete_sequence=[ui.TEXT, ui.GRAY_LIGHT, ui.GRAY],
                 text=[fmt.money(v, "US$") for v in df["valor_final"]],
                 labels={"cenario": "", "valor_final": "Valor final (US$)", "carteira": "Carteira"},
                 title="Valor final de cada carteira por cenário")
    fig.add_hline(y=amount, line_dash="dash", line_color=ui.GRAY,
                  annotation_text=f"Investido: {fmt.money(amount, 'US$')}", annotation_position="top left")
    fig.update_traces(textposition="outside", cliponaxis=False, textfont=dict(color=ui.TEXT), marker_line_width=0)
    fig.update_layout(height=420, margin=dict(t=60, b=10, l=70, r=10), legend=dict(orientation="h", y=-0.12))
    ui.chart(fig, f"{key}_chart")


def render(result: dict, key: str) -> None:
    ui.data_caption(result.get("as_of"))
    st.warning("Cenários **hipotéticos**, definidos por você. Não são previsões nem recomendação de investimento.")
    saved = result.get("entradas") or {}

    with ui.section("Valor e carteiras", f"{key}_carteiras"):
        amount = st.number_input("Valor total investido (US$)", min_value=1.0, step=50.0, format="%.2f",
                                 value=float(saved.get("valor", result.get("valor", DEFAULT_AMOUNT))),
                                 key=f"{key}_valor")
        st.caption("Até 3 carteiras; cada uma precisa somar 100%.")
        portfolios, entered = _portfolio_inputs(result, saved, key)

    with ui.section("Cenários: variação de cada ativo (%)", f"{key}_cenarios_sec"):
        betas = dict(result.get("betas", {}))
        tickers = list(dict.fromkeys(t for p in portfolios for t, _ in p["ativos"]))
        for t in tickers:
            _beta_for(t, betas)
        scenarios = _scenario_inputs(tickers, saved, betas, key)
        if tickers:
            st.caption("Valores iniciais = Mercado (%) × beta: " + " · ".join(
                f"{t} {fmt.number(betas.get(t))}" + ("" if is_num(betas.get(t)) else " (beta N/A, assumido 1,0)")
                for t in tickers) + ". Edite qualquer célula; adicione ou remova cenários na última linha.")

        fx_info = result.get("usd_brl") or {}
        show_brl = st.toggle("Mostrar também em reais (R$)", value=bool(saved.get("mostrar_brl", False)),
                             key=f"{key}_brl_on")
        fx = None
        if show_brl:
            default_fx = saved.get("usd_brl", fx_info.get("taxa"))
            fx = st.number_input("Cotação USD/BRL", min_value=0.0001, step=0.05, format="%.4f",
                                 value=float(default_fx) if is_num(default_fx) else None, key=f"{key}_fx")
            st.caption(f"Cotação do Yahoo (USDBRL=X): {fmt.number(fx_info.get('taxa'), 4)} em "
                       f"{fmt.date(fx_info.get('em'))} (UTC). Edite para simular outro câmbio.")

    rows = _simulate(amount, portfolios, scenarios, fx) if portfolios else []
    result["entradas"] = {"valor": amount, "carteiras": entered, "cenarios": scenarios.to_dict("records"),
                          "mostrar_brl": show_brl, "usd_brl": fx}
    result["saidas"] = rows

    with ui.section("Resultado", f"{key}_resultado"):
        if not rows:
            ui.na_note("inclua ao menos uma carteira válida (somando 100%) e um cenário.")
            return
        _chart(rows, amount, key)
        columns = [("carteira", "Carteira", None), ("cenario", "Cenário", None),
                   ("valor_final", "Valor final (US$)", lambda v: fmt.money(v, "US$")),
                   ("ganho", "Ganho/perda (US$)", lambda v: fmt.money(v, "US$")),
                   ("ganho_pct", "Ganho/perda (%)", fmt.signed_pct)]
        if show_brl:
            columns += [("valor_final_brl", "Valor final (R$)", lambda v: fmt.money(v, "R$")),
                        ("ganho_brl", "Ganho/perda (R$)", lambda v: fmt.money(v, "R$"))]
        ui.table(rows, columns, key=f"{key}_tab", signed=["ganho", "ganho_pct", "ganho_brl"])
        if any(r["valor_final"] is None for r in rows):
            st.caption("N/A = falta a variação de algum ativo da carteira nesse cenário.")
        st.caption("As variações são aplicadas ao valor em US$; para ativos cotados em outra moeda, inclua o efeito "
                   "do câmbio na própria variação.")

        with st.expander("Metodologia"):
            st.markdown(__doc__.split("Cálculo:")[1].split("Diferente das outras")[0])


ANALYSIS = Analysis(
    key="simulador",
    title="Simulador",
    description="Compara até 3 carteiras em cenários hipotéticos definidos por você.",
    order=40,
    run=run,
    render=render,
    peer_count=2,
    peer_label="Ativos sugeridos para a carteira diversificada (separados por vírgula)",
)
