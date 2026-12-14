"""Sinais de compra e venda: assistente de decisão por REGRAS FIXAS e transparentes, não uma previsão.

Cada sinal é favorável, neutro ou desfavorável segundo uma regra explícita (limites abaixo):
  Valuation    P/S e EV/EBITDA vs. média dos 3 últimos fechamentos de ano fiscal: ≥10% abaixo favorável, ≥10% acima desfavorável.
               Score Valor/Crescimento vs. pares: melhor do grupo favorável, pior desfavorável.
  Tendência    Preço vs. médias móveis de 50 e 200 dias: acima das duas favorável, abaixo das duas desfavorável.
  Momento      RSI de 14 dias (Wilder): < 30 sobrevendido favorável, > 70 sobrecomprado desfavorável.
               Distância da máxima de 52 semanas: < 10% neutro, 10–35% favorável (desconto), > 35% desfavorável (queda forte).
  Fundamentos  Crescimento da receita (YoY, último trimestre): > 10% favorável, < 0% desfavorável.
               Margem bruta nos 4 últimos trimestres completos: ≥ +0,5 pp favorável, ≤ −1 pp desfavorável.
               Revisões do consenso de EPS em 90 dias: alta > 2% favorável, queda > 2% desfavorável.
  Risco        Manchetes de governança (yfinance .news): nenhuma favorável, alguma neutro (revisar), várias desfavorável.
O resumo conta os sinais favoráveis e nunca diz "compre" ou "venda".

Backtest: comprado no dia seguinte a um fechamento acima da média de 200 dias, fora (caixa sem rendimento) no
dia seguinte a um fechamento abaixo; comparado com comprar e segurar nos últimos 5 anos. Preços ajustados por
dividendos e desdobramentos; sem custos, impostos nem rendimento do caixa.
"""
from __future__ import annotations

import datetime as dt

import plotly.graph_objects as go
import streamlit as st

from analyses import valuation
from analyses.base import Analysis
from analyses.red_flags import GOV_RED_CATEGORIES, GOV_RED_HEADLINES
from core import ai, ai_context, ai_ui, fmt, rules, ui
from core.data import Snapshot
from core.indicators import (annual_multiples, average, drawdown_from_high, ma_cross_backtest, rsi, sma)
from core.metrics import num, quarterly_margins, safe_div
from core.news import parse_items

HIST_BAND = 0.10                       # ±10% vs. média histórica
RSI_LOW, RSI_HIGH = 30, 70
DD_NEAR_HIGH, DD_DEEP = -0.10, -0.35
GROWTH_GOOD = 10.0
MARGIN_UP_PP, MARGIN_DOWN_PP = 0.5, -1.0
EPS_REVISION_BAND = 0.02
CHART_DAYS = 252                       # gráfico de médias móveis: último ano
BACKTEST_SAMPLE = 5                    # guarda 1 ponto a cada 5 pregões no histórico (o cálculo usa todos)

LABELS = {"green": ":green[●] favorável", "yellow": "● neutro", "red": ":red[●] desfavorável", "na": ":gray[●] N/A"}
GROUPS = ["Valuation", "Tendência e momento", "Fundamentos", "Risco"]


def _signal(group: str, title: str, status: str, explanation: str, data: list[tuple[str, str]],
            date: str | None) -> dict:
    return {"grupo": group, "titulo": title, "status": status, "explicacao": explanation,
            "dados": [{"rotulo": k, "valor": v} for k, v in data], "data": date}


def _vs_history(title: str, current, history: list[dict], field: str, price_date: str | None) -> dict:
    years = [h for h in history if h.get(field) is not None][:3]
    avg = average([h[field] for h in years])
    data = [(f"{title} atual", fmt.mult(current))]
    data += [(f"Ano fiscal até {fmt.date(h['ano_fiscal'], with_time=False)}", fmt.mult(h[field])) for h in years]
    if len(years) < 2 or avg is None or current is None:
        return _signal("Valuation", f"{title} vs. média de 3 anos", "na",
                       "Histórico insuficiente no yfinance para calcular a média.", data, price_date)
    diff = current / avg - 1
    data += [(f"Média ({len(years)} anos)", fmt.mult(avg)), ("Diferença", fmt.signed_pct(diff))]
    if diff <= -HIST_BAND:
        status, text = "green", f"Está {fmt.pct(-diff, 0)} mais barato que a própria média de {len(years)} anos."
    elif diff >= HIST_BAND:
        status, text = "red", f"Está {fmt.pct(diff, 0)} mais caro que a própria média de {len(years)} anos."
    else:
        status, text = "yellow", "Está perto da própria média histórica."
    return _signal("Valuation", f"{title} vs. média de 3 anos", status, text, data, price_date)


def _valuation_signals(snap: Snapshot, peers: list[Snapshot]) -> list[dict]:
    rel = valuation.run(snap, peers)
    me = rel["linhas"][0]
    price_date = me.get("preco_em")
    history = annual_multiples(snap.income_annual, snap.balance_annual, snap.long_history)
    out = [_vs_history("P/S", me.get("ps_ttm"), history, "ps", price_date),
           _vs_history("EV/EBITDA", me.get("ev_ebitda"), history, "ev_ebitda", price_date)]

    scored = sorted((r for r in rel["linhas"] if r.get("score") is not None), key=lambda r: r["score"])
    data = [(r["ticker"], fmt.score(r["score"])) for r in rel["linhas"]]
    title = "Score Valor/Crescimento vs. pares"
    if me.get("score") is None or len(scored) < 2:
        out.append(_signal("Valuation", title, "na", "Score indisponível para o ativo ou para os pares.", data,
                           price_date))
    elif scored[0]["ticker"] == me["ticker"]:
        out.append(_signal("Valuation", title, "green", "Entrega mais crescimento por unidade de valuation que os "
                           "pares escolhidos.", data, price_date))
    elif scored[-1]["ticker"] == me["ticker"]:
        out.append(_signal("Valuation", title, "red", "É o mais caro do grupo em relação ao crescimento.", data,
                           price_date))
    else:
        out.append(_signal("Valuation", title, "yellow", "Fica no meio do grupo de pares.", data, price_date))
    return out


def _trend_signals(snap: Snapshot) -> tuple[list[dict], dict | None]:
    close = snap.long_history
    group = "Tendência e momento"
    if close is None or len(close) < 200:
        na = "Histórico de preços insuficiente no yfinance."
        return [_signal(group, t, "na", na, [], None) for t in
                ("Preço vs. médias de 50 e 200 dias", "RSI (14 dias)", "Distância da máxima de 52 semanas")], None
    ma50, ma200 = sma(close, 50), sma(close, 200)
    last_date = close.index[-1].date().isoformat()
    price, m50, m200 = float(close.iloc[-1]), float(ma50.iloc[-1]), float(ma200.iloc[-1])
    data = [("Último fechamento", fmt.number(price)), ("Média de 50 dias", fmt.number(m50)),
            ("Média de 200 dias", fmt.number(m200))]
    if price > m50 and price > m200:
        ma_sig = _signal(group, "Preço vs. médias de 50 e 200 dias", "green",
                         "Preço acima das duas médias: tendência de alta.", data, last_date)
    elif price < m50 and price < m200:
        ma_sig = _signal(group, "Preço vs. médias de 50 e 200 dias", "red",
                         "Preço abaixo das duas médias: tendência de baixa.", data, last_date)
    else:
        ma_sig = _signal(group, "Preço vs. médias de 50 e 200 dias", "yellow",
                         "Preço entre as médias: tendência indefinida.", data, last_date)

    r = float(rsi(close).iloc[-1])
    if r < RSI_LOW:
        rsi_sig = _signal(group, "RSI (14 dias)", "green", f"RSI {fmt.number(r, 1)}: sobrevendido (abaixo de "
                          f"{RSI_LOW}); a queda recente pode ter sido exagerada.", [("RSI", fmt.number(r, 1))], last_date)
    elif r > RSI_HIGH:
        rsi_sig = _signal(group, "RSI (14 dias)", "red", f"RSI {fmt.number(r, 1)}: sobrecomprado (acima de "
                          f"{RSI_HIGH}); a alta recente pode ter sido exagerada.", [("RSI", fmt.number(r, 1))], last_date)
    else:
        rsi_sig = _signal(group, "RSI (14 dias)", "yellow", f"RSI {fmt.number(r, 1)}: zona neutra "
                          f"({RSI_LOW}–{RSI_HIGH}).", [("RSI", fmt.number(r, 1))], last_date)

    dd = drawdown_from_high(close)
    data = [("Último fechamento", fmt.number(dd["preco"])),
            (f"Máxima de 52 semanas ({fmt.date(dd['data_maxima'], with_time=False)})", fmt.number(dd["maxima"])),
            ("Abaixo da máxima", fmt.signed_pct(dd["queda"]))]
    if dd["queda"] > DD_NEAR_HIGH:
        dd_sig = _signal(group, "Distância da máxima de 52 semanas", "yellow",
                         "Perto da máxima: sem desconto em relação ao último ano.", data, last_date)
    elif dd["queda"] > DD_DEEP:
        dd_sig = _signal(group, "Distância da máxima de 52 semanas", "green",
                         "Desconto moderado em relação à máxima do último ano.", data, last_date)
    else:
        dd_sig = _signal(group, "Distância da máxima de 52 semanas", "red",
                         "Queda forte desde a máxima: algo pode ter mudado; investigue o motivo.", data, last_date)

    recent = close.iloc[-CHART_DAYS:]
    chart = {"datas": [d.date().isoformat() for d in recent.index], "preco": [float(v) for v in recent],
             "mm50": [num(v) for v in ma50.iloc[-CHART_DAYS:]], "mm200": [num(v) for v in ma200.iloc[-CHART_DAYS:]]}
    return [ma_sig, rsi_sig, dd_sig], chart


def _fundamental_signals(snap: Snapshot) -> list[dict]:
    group = "Fundamentos"
    out = []
    growth = num(snap.info.get("revenueGrowth"))
    ts = snap.info.get("mostRecentQuarter")
    quarter = dt.datetime.fromtimestamp(ts).date().isoformat() if isinstance(ts, (int, float)) else None
    title = "Crescimento da receita"
    if growth is None:
        out.append(_signal(group, title, "na", "Crescimento da receita indisponível no yfinance.", [], quarter))
    else:
        g = growth * 100
        data = [("Receita do último trimestre vs. um ano antes", fmt.pct_value(g))]
        status = "green" if g > GROWTH_GOOD else "red" if g < 0 else "yellow"
        text = {"green": "A receita cresce em ritmo forte.", "red": "A receita está encolhendo.",
                "yellow": "A receita cresce pouco."}[status]
        out.append(_signal(group, title, status, text, data, quarter))

    margins = quarterly_margins(snap.q_income)
    title = "Tendência da margem bruta (4 trimestres)"
    if not margins or margins[0]["margem_bruta"] is None or margins[-1]["margem_bruta"] is None:
        out.append(_signal(group, title, "na", "Menos de 4 trimestres completos no yfinance.", [], None))
    else:
        delta = (margins[-1]["margem_bruta"] - margins[0]["margem_bruta"]) * 100
        data = [(fmt.date(m["trimestre"], with_time=False), fmt.pct(m["margem_bruta"])) for m in margins]
        data.append(("Variação", f"{'+' if delta >= 0 else ''}{fmt.number(delta, 1)} pp"))
        status = "green" if delta >= MARGIN_UP_PP else "red" if delta <= MARGIN_DOWN_PP else "yellow"
        text = {"green": "Margem bruta subindo: mais poder de preço ou custos menores.",
                "red": "Margem bruta caindo: pressão de preço ou de custos.",
                "yellow": "Margem bruta estável."}[status]
        out.append(_signal(group, title, status, text, data, margins[-1]["trimestre"]))

    trend = snap.eps_trend
    title = "Revisões do EPS pelos analistas (90 dias)"
    changes = {}
    if trend is not None and {"current", "90daysAgo"}.issubset(trend.columns):
        for period, label in (("0y", "Ano fiscal atual"), ("+1y", "Próximo ano fiscal")):
            if period in trend.index:
                cur, old = num(trend.at[period, "current"]), num(trend.at[period, "90daysAgo"])
                if cur is not None and old:
                    changes[label] = (cur, old, safe_div(cur - old, abs(old)))
    if not changes:
        out.append(_signal(group, title, "na", "Tendência das estimativas indisponível no yfinance.", [],
                           snap.as_of()["coletado_em"]))
    else:
        data = [(f"{k}: {fmt.number(o)} → {fmt.number(c)}", fmt.signed_pct(ch)) for k, (c, o, ch) in changes.items()]
        values = [ch for _, _, ch in changes.values()]
        if min(values) < -EPS_REVISION_BAND:
            status, text = "red", "Analistas cortaram as estimativas de lucro."
        elif min(values) > EPS_REVISION_BAND:
            status, text = "green", "Analistas elevaram as estimativas de lucro."
        else:
            status, text = "yellow", "Estimativas de lucro praticamente estáveis."
        out.append(_signal(group, title, status, text, data, snap.as_of()["coletado_em"]))
    return out


def _risk_signals(snap: Snapshot) -> list[dict]:
    items = [i for i in parse_items(snap.news, snap.symbol, snap.name) if i["relevante"]]
    title = "Manchetes recentes (revisão manual)"
    if not items:
        return [_signal("Risco", title, "na", "O yfinance não retornou manchetes sobre o ativo.", [], None)]
    flagged = [i for i in items if i["governanca"]]
    categories = {c for i in flagged for c in i["governanca"]}
    data = [(fmt.date(i["data"]), i["titulo"]) for i in flagged[:5]]
    latest = items[0]["data"]
    if len(categories) >= GOV_RED_CATEGORIES or len(flagged) >= GOV_RED_HEADLINES:
        status = "red"
        text = f"{len(flagged)} manchetes citam {', '.join(sorted(categories)).lower()}. Leia antes de decidir."
    elif flagged:
        status, text = "yellow", "Há manchete de governança; revise manualmente."
    else:
        status, text = "green", f"Nenhuma das {len(items)} manchetes recentes cita temas de governança."
    return [_signal("Risco", title, status, text, data, latest)]


def summarize(signals: list[dict]) -> dict:
    valid = [s for s in signals if s["status"] != "na"]
    fav = [s["titulo"] for s in valid if s["status"] == "green"]
    unf = [s["titulo"] for s in valid if s["status"] == "red"]
    total = len(valid)
    if total and len(fav) > len(unf) and len(fav) >= total / 2:
        verdict = "Sinais majoritariamente favoráveis: revise sua tese antes de decidir."
    elif total and len(unf) > len(fav) and len(unf) >= total / 2:
        verdict = "Sinais majoritariamente desfavoráveis: revise sua tese antes de decidir."
    else:
        verdict = "Sinais mistos: revise sua tese antes de decidir."
    return {"favoraveis": fav, "desfavoraveis": unf, "neutros": len(valid) - len(fav) - len(unf),
            "total": total, "na": len(signals) - total, "veredito": verdict}


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    trend, chart = _trend_signals(snap)
    signals = _valuation_signals(snap, peers) + trend + _fundamental_signals(snap) + _risk_signals(snap)
    bt = ma_cross_backtest(snap.long_history) if snap.long_history is not None else None
    if bt:  # amostra semanal para o histórico não crescer demais; as estatísticas usam todos os pregões
        keep = list(range(0, len(bt["datas"]), BACKTEST_SAMPLE)) + [len(bt["datas"]) - 1]
        for k in ("datas", "estrategia", "comprar_e_segurar"):
            bt[k] = [bt[k][i] for i in sorted(set(keep))]
    all_rules = rules.load()
    return {
        "as_of": snap.as_of(), "ticker": snap.symbol, "preco": snap.price, "moeda": snap.currency,
        "sinais": signals, "resumo": summarize(signals), "grafico_mm": chart, "backtest": bt,
        "regras": {k: all_rules[k] for k in ("max_posicao_pct", "stop_revisao_pct", "realizacao_revisao_pct")},
        "posicao": rules.position(all_rules, snap.symbol),
    }


# --- exibição -------------------------------------------------------------------------------------------------
def _signal_card(s: dict, key: str) -> None:
    with ui.card(key):
        st.markdown(f"**{s['titulo']}**{ui.help_html(s['titulo'])} · {LABELS[s['status']]}", unsafe_allow_html=True)
        st.write(s["explicacao"])
        if s["dados"]:
            ui.kv_grid([(d["rotulo"], d["valor"]) for d in s["dados"]])
        st.caption(f"Data dos dados: {fmt.date(s['data'])} · fonte: Yahoo Finance")


def _summary(result: dict, key: str) -> None:  # noqa: ARG001 (key mantido por compatibilidade)
    summary = result["resumo"]
    pos = result.get("posicao") or {}
    st.markdown(f"<div class='big-stat'>{len(summary['favoraveis'])} de {summary['total']}"
                "<span class='big-stat-sub'>sinais favoráveis</span></div>", unsafe_allow_html=True)
    st.markdown(f"**{summary['veredito']}**")
    st.caption(f"{summary['neutros']} neutro(s) · {summary['na']} sem dados (N/A, fora da conta)")
    c1, c2 = st.columns(2)
    c1.markdown("##### Favoráveis\n\n" + ("  \n".join(f":green[●] {t}" for t in summary["favoraveis"]) or "nenhum"))
    c2.markdown("##### Desfavoráveis\n\n"
                + ("  \n".join(f":red[●] {t}" for t in summary["desfavoraveis"]) or "nenhum"))
    st.markdown("##### Minha tese")
    st.write(pos.get("tese") or "Ainda não escrita. Use a seção *Minhas regras* abaixo.")


def _challenge_thesis(result: dict, thesis: str, key: str) -> None:
    """Botão "Desafie minha tese": a IA lista os contra-argumentos mais fortes, com os dados do app."""
    ticker = result["ticker"]
    with st.container(key=f"sub-{key}_desafio_box"):
        st.markdown("#### Desafie minha tese")
        if not thesis.strip():
            st.caption("Escreva sua tese no campo acima para a IA apontar os contra-argumentos.")
            return
        ai_ui.generate_panel(
            kind="tese", ticker=ticker, prompt=ai.THESIS_PROMPT.format(ticker=ticker, tese=thesis.strip()),
            key=f"{key}_desafio",
            context_fn=lambda: ai_context.build({**ai_context.collected(ticker), "sinais": result}, ticker),
            label="Desafie minha tese",
            help_text="O Claude faz o papel de quem discorda de você, usando os dados do app. Mesmo texto da tese "
                      "no mesmo dia = resposta guardada, sem custo.")


def _parse_date(value) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _rules_section(result: dict, key: str) -> None:
    """Edita as regras pessoais na aba ao vivo; no histórico mostra só o retrato salvo."""
    live = not key.startswith("hist_")  # o app usa o prefixo "hist_" ao reexibir análises salvas
    saved_rules, pos = result["regras"], dict(result.get("posicao") or rules.EMPTY_POSITION)
    current = dict(saved_rules)
    if live:
        c = st.columns(3)
        current["max_posicao_pct"] = c[0].number_input("Máximo da carteira em um ativo (%)", 1.0, 100.0,
                                                       float(saved_rules["max_posicao_pct"]), 1.0, key=f"{key}_max")
        current["stop_revisao_pct"] = c[1].number_input("Revisar se cair do preço médio (%)", -99.0, -1.0,
                                                        float(saved_rules["stop_revisao_pct"]), 1.0, key=f"{key}_stop")
        current["realizacao_revisao_pct"] = c[2].number_input("Revisar se subir do preço médio (%)", 1.0, 1000.0,
                                                              float(saved_rules["realizacao_revisao_pct"]), 5.0,
                                                              key=f"{key}_take")
        c = st.columns(3)
        as_float = lambda v: float(v) if v is not None else None  # noqa: E731 (o JSON pode guardar inteiros)
        pos["preco_medio"] = c[0].number_input(f"Meu preço médio em {result['ticker']} ({result.get('moeda', '')})",
                                               min_value=0.0, value=as_float(pos.get("preco_medio")), step=1.0,
                                               key=f"{key}_pm", placeholder="Não informado")
        pos["pct_carteira"] = c[1].number_input(f"% da minha carteira em {result['ticker']}", min_value=0.0,
                                                max_value=100.0, value=as_float(pos.get("pct_carteira")), step=1.0,
                                                key=f"{key}_pct", placeholder="Não informado")
        bought = c[2].date_input("Data da compra (opcional)", value=_parse_date(pos.get("data_compra")),
                                 min_value=dt.date(1990, 1, 1), max_value=dt.date.today(), format="DD/MM/YYYY",
                                 key=f"{key}_data", help="Usada na aba Minha carteira vs. CDI para medir o retorno "
                                                         "em R$ (ação e câmbio) desde a compra.")
        pos["data_compra"] = bought.isoformat() if bought else None
        pos["tese"] = st.text_area("Minha tese: por que comprei (ou quero comprar)", value=pos.get("tese") or "",
                                   key=f"{key}_tese_txt", height=100)
        if st.button("Salvar minhas regras", key=f"{key}_salvar", type="primary"):
            stored = rules.load()
            stored.update({k: current[k] for k in ("max_posicao_pct", "stop_revisao_pct", "realizacao_revisao_pct")})
            stored.setdefault("posicoes", {})[result["ticker"]] = pos
            rules.save(stored)
            st.toast("Regras salvas em rules.json.")
        result["regras"], result["posicao"] = current, pos  # o que for salvo no histórico reflete a tela
        _challenge_thesis(result, pos.get("tese") or "", key)
    else:
        st.caption(f"Regras no momento da análise: máximo {fmt.pct_value(current['max_posicao_pct'])} por ativo; "
                   f"revisar em {fmt.pct_value(current['stop_revisao_pct'])} / "
                   f"+{fmt.pct_value(current['realizacao_revisao_pct'])}.")
    for idx, alert in enumerate(rules.evaluate(current, pos, result.get("preco"))):
        with ui.card(f"{key}_alerta{idx}"):
            st.markdown(f"**{alert['titulo']}** · {ui.status_label(alert['status'])}")
            st.write(alert["mensagem"])


def _ma_chart(chart: dict, key: str) -> None:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=chart["datas"], y=chart["preco"], name="Preço", line=dict(color=ui.TEXT, width=2)))
    fig.add_trace(go.Scatter(x=chart["datas"], y=chart["mm50"], name="Média 50 dias",
                             line=dict(color=ui.GRAY_LIGHT, width=1.5)))
    fig.add_trace(go.Scatter(x=chart["datas"], y=chart["mm200"], name="Média 200 dias",
                             line=dict(color=ui.GRAY, width=1.5, dash="dash")))
    fig.update_layout(height=340, margin=dict(t=40, b=10, l=10, r=10), title="Preço e médias móveis (último ano)",
                      legend=dict(orientation="h", y=-0.15))
    ui.chart(fig, f"{key}_mm")


def _backtest(bt: dict | None, key: str) -> None:
    st.warning("**Resultado passado não garante resultado futuro.** Simulação sem custos, impostos nem rendimento "
               "do caixa; preços ajustados por dividendos e desdobramentos.")
    if not bt:
        ui.na_note("histórico de preços insuficiente para o backtest de 5 anos.")
        return
    stats = bt["estatisticas"]
    rows = [{"estrategia": name, **stats[k]} for k, name in
            (("estrategia", f"Regra: acima/abaixo da média de {bt['janela']} dias"),
             ("comprar_e_segurar", "Comprar e segurar"))]
    ui.table(rows, [("estrategia", "Estratégia", None),
                    ("valor_final", "100 viraram", lambda v: fmt.number(v)),
                    ("retorno_total", "Retorno total", fmt.signed_pct),
                    ("cagr", "Retorno anual (CAGR)", fmt.signed_pct),
                    ("max_drawdown", "Pior queda (máx. drawdown)", fmt.signed_pct),
                    ("operacoes", "Operações", lambda v: fmt.number(v, 0)),
                    ("tempo_comprado", "Tempo comprado", fmt.pct)],
             key=f"{key}_bt_tab", signed=["retorno_total", "cagr", "max_drawdown"])
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=bt["datas"], y=bt["comprar_e_segurar"], name="Comprar e segurar",
                             line=dict(color=ui.GRAY, width=1.5)))
    fig.add_trace(go.Scatter(x=bt["datas"], y=bt["estrategia"], name=f"Regra da média de {bt['janela']} dias",
                             line=dict(color=ui.TEXT, width=2)))
    fig.update_layout(height=360, margin=dict(t=40, b=10, l=10, r=10), yaxis_title="Valor (base 100)",
                      title=f"De {fmt.date(bt['inicio'], with_time=False)} a {fmt.date(bt['fim'], with_time=False)}",
                      legend=dict(orientation="h", y=-0.15))
    ui.chart(fig, f"{key}_bt")


def render(result: dict, key: str) -> None:
    ui.data_caption(result.get("as_of"))
    st.caption("Assistente de decisão por regras fixas e transparentes. Não é previsão nem recomendação de "
               "investimento; é material de estudo.")
    with ui.section("Resumo", f"{key}_resumo_sec"):
        _summary(result, key)
    with ui.section("Minhas regras", f"{key}_regras"):
        _rules_section(result, key)

    signals = result.get("sinais", [])
    for idx, group in enumerate(GROUPS):
        group_signals = [s for s in signals if s["grupo"] == group]
        with ui.section(group, f"{key}_g{idx}"):
            if group == "Tendência e momento" and result.get("grafico_mm"):
                _ma_chart(result["grafico_mm"], key)
            for j, s in enumerate(group_signals):
                _signal_card(s, f"{key}_s{idx}_{j}")

    with ui.section("Backtest: regra simples vs. comprar e segurar (5 anos)", f"{key}_backtest"):
        _backtest(result.get("backtest"), key)
        with st.expander("Regras e limites de cada sinal"):
            st.markdown(__doc__.split("Cada sinal é")[1].replace("\n  ", "\n- "))


ANALYSIS = Analysis(
    key="sinais",
    title="Sinais",
    description="Sinais por regras transparentes, suas regras pessoais e um backtest simples. Não é previsão.",
    order=35,
    run=run,
    render=render,
    peer_count=2,
    peer_label="Pares para o Score Valor/Crescimento (separados por vírgula)",
)
