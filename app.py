"""Análise de Ações: rode com `streamlit run app.py`.

Cada aba vem de um módulo em analyses/ (registro automático). Para adicionar uma análise nova,
crie um arquivo em analyses/ que exponha `ANALYSIS`; nada aqui precisa mudar.
"""
from __future__ import annotations

import streamlit as st

from analyses import load_all
from core import ai_context, bdr, fmt, glossary, glossary_ui, history, peers, ui
from core.data import Snapshot, TickerNotFound, get_market_strip, get_snapshot

st.set_page_config(page_title="Análise de Ações", page_icon=":material/show_chart:", layout="wide")
ui.inject_css()

ANALYSES = load_all()
BY_KEY = {a.key: a for a in ANALYSES}


def run_tab(analysis, snap: Snapshot) -> dict | None:
    st.caption(analysis.description)
    peer_snaps: list[Snapshot] = []
    if analysis.peer_count:
        suggested = peers.suggest(snap, analysis.peer_count)
        raw = st.text_input(
            analysis.peer_label, value=", ".join(suggested), key=f"pares_{analysis.key}_{snap.symbol}",
            help="Sugestão automática pela indústria/setor do Yahoo Finance. Edite à vontade.")
        if not suggested:
            st.caption("Sem sugestão automática para este ativo: informe os pares manualmente.")
        for symbol in peers.parse(raw, exclude=snap.symbol):
            try:
                peer_snaps.append(get_snapshot(symbol))
            except TickerNotFound as e:
                st.warning(str(e))
    try:
        with st.spinner("Calculando…"):
            result = analysis.run(snap, peer_snaps)
    except Exception as e:  # uma análise com problema não derruba as outras
        st.error(f"Não foi possível executar esta análise: {type(e).__name__}: {e}")
        return None
    ai_context.remember(snap.symbol, analysis.key, result)  # a aba de IA usa os resultados das outras abas
    analysis.render(result, analysis.key)
    return {"titulo": analysis.title, "pares": [s.symbol for s in peer_snaps], "resultado": result}


def history_tab() -> None:
    entries = sorted(history.load(), key=lambda e: e.get("salvo_em", ""), reverse=True)
    if not entries:
        st.info("Nenhuma análise salva ainda. Use o botão **Salvar no histórico**.")
        return
    tickers = sorted({e.get("ticker", "?") for e in entries})
    chosen = st.multiselect("Filtrar por ticker", tickers, placeholder="Todos")
    shown = [e for e in entries if not chosen or e.get("ticker") in chosen]
    ui.table(
        [{"salvo_em": e.get("salvo_em"), "ticker": e.get("ticker"),
          "origem": "Conversa original" if e.get("origem") == "conversa" else "App",
          "analises": ", ".join(clean_title(a.get("titulo", k)) for k, a in e.get("analises", {}).items())}
         for e in shown],
        [("salvo_em", "Data", fmt.date), ("ticker", "Ticker", None), ("origem", "Origem", None),
         ("analises", "Análises", None)],
        key="hist_resumo",
    )
    for e in shown:
        origin = "conversa original" if e.get("origem") == "conversa" else "app"
        with st.expander(f"{fmt.date(e.get('salvo_em'))} · {e.get('ticker')} · {origin}"):
            for key, item in e.get("analises", {}).items():
                st.markdown(f"### {clean_title(item.get('titulo', key))}")
                if item.get("pares"):
                    st.caption("Pares: " + ", ".join(item["pares"]))
                if "resumo_md" in item:
                    st.markdown(item["resumo_md"])
                elif key in BY_KEY and "resultado" in item:
                    BY_KEY[key].render(item["resultado"], f"hist_{e.get('id')}_{key}")
                else:
                    st.json(item)
                st.divider()


def clean_title(title: str) -> str:
    """Títulos salvos em versões antigas do histórico começam com um emoji; mostra só o texto."""
    start = 0
    while start < len(title) and not title[start].isalnum():
        start += 1
    return title[start:] or title


def day_change(snap: Snapshot) -> float | None:
    """Variação do dia para o selo do cabeçalho: preço atual vs. fechamento anterior (só exibição)."""
    prev = snap.info.get("regularMarketPreviousClose") or snap.info.get("previousClose")
    return snap.price / float(prev) - 1 if snap.price is not None and fmt.is_num(prev) and prev else None


def key_stats(snap: Snapshot) -> list[tuple[str, str]]:
    """Dados do dia que o Yahoo já entrega prontos (nenhum cálculo)."""
    i = snap.info
    return [
        ("Abertura", fmt.number(i.get("regularMarketOpen") or i.get("open"))),
        ("Volume", fmt.money(i.get("regularMarketVolume") or i.get("volume"), dec=1)),
        ("Máxima", fmt.number(i.get("dayHigh") or i.get("regularMarketDayHigh"))),
        ("Vol. médio", fmt.money(i.get("averageVolume"), dec=1)),
        ("Mínima", fmt.number(i.get("dayLow") or i.get("regularMarketDayLow"))),
        ("Valor de mercado", fmt.money(i.get("marketCap"), dec=1)),
        ("Máx. 52 sem.", fmt.number(i.get("fiftyTwoWeekHigh"))),
        ("P/L", fmt.number(i.get("trailingPE"))),
        ("Mín. 52 sem.", fmt.number(i.get("fiftyTwoWeekLow"))),
        ("Beta", fmt.number(i.get("beta"))),
    ]


ui.large_title("Ações", ui.today_label())

snap = None
fetch_error = None
col_ticker, col_save = st.columns([4, 1.4], vertical_alignment="bottom")
col_bdr = col_ticker
ticker = col_ticker.text_input("Ticker", value=st.query_params.get("ticker", "NVDA"), label_visibility="collapsed",
                               placeholder="Buscar ticker: NVDA, AAPL, PETR4.SA, NVDC34.SA").strip().upper()
st.session_state["gl_ticker"] = ticker  # os links "saiba mais" do glossário abrem com o mesmo ticker
underlying = None
if ticker and bdr.is_bdr(ticker):
    underlying = col_bdr.text_input("Ativo-objeto do BDR (opcional)", placeholder="Ativo-objeto do BDR (automático)",
                                    label_visibility="collapsed",
                                    help="Os fundamentos de um BDR vêm da empresa americana.").strip().upper() or None
save_clicked = col_save.button("Salvar no histórico", width="stretch", type="primary")

st.markdown("<div class='section-title' style='margin-top:18px'>Mercado</div>", unsafe_allow_html=True)
ui.market_list(*get_market_strip())

if ticker:
    try:
        with st.spinner(f"Buscando dados de {ticker}…"):
            snap = get_snapshot(ticker, underlying)
    except TickerNotFound as e:
        fetch_error = str(e)

if fetch_error:
    st.error(fetch_error)

if snap:
    meta = [f"cotação de {fmt.date(snap.price_time)}"]
    if snap.info.get("fullExchangeName"):
        meta.append(snap.info["fullExchangeName"])
    if snap.bdr_quote:
        quote = snap.bdr_quote
        meta.append(f"BDR {snap.input_symbol}: {quote.get('currency') or ''} "
                    f"{fmt.number(quote.get('currentPrice') or quote.get('regularMarketPrice'))}")
    ui.quote_header(snap.symbol, snap.name, snap.price, snap.currency, day_change(snap), " · ".join(meta))
    ui.kv_grid(key_stats(snap), dense=True)
    if snap.bdr_quote:
        st.info(f"As análises usam os fundamentos de **{snap.symbol}** ({snap.name}). Se não for o ativo-objeto "
                "correto do BDR, corrija no campo ao lado da busca.")
    check = snap.price_check
    if check["alerta"]:
        st.error(f"**Checagem de preço:** {check['mensagem']}")
    with st.expander("Checagem de preço: últimos pontos do yfinance"):
        ui.table([{"data": d, "preco": p} for d, p in check["pontos"]],
                 [("data", "Data", lambda v: fmt.date(v, with_time=False)), ("preco", "Preço", fmt.number)],
                 key="checagem_preco")
        st.caption("Alerta vermelho quando a variação entre os dois últimos pontos passa de 10%. Pode ser um "
                   "movimento real (resultado, notícia) ou erro de dado; confirme em outra fonte.")

GLOSSARY_TAB = "Glossário"
opens_glossary = st.query_params.get("termo") in glossary.load()["por_id"]  # veio de um link "saiba mais"
tabs = st.tabs([a.title for a in ANALYSES] + ["Histórico", GLOSSARY_TAB],
               default=GLOSSARY_TAB if opens_glossary else None)
results: dict[str, dict] = {}
if snap:
    for analysis, tab in zip(ANALYSES, tabs):
        with tab:
            out = run_tab(analysis, snap)
            if out:
                results[analysis.key] = out
    if snap.errors:
        with st.expander("Dados que o Yahoo não retornou"):
            for err in snap.errors:
                st.caption(err)

if save_clicked:
    if results:
        entry = history.save_entry(snap.input_symbol, snap.symbol, results)
        st.toast(f"Análise de {snap.input_symbol} salva no histórico ({fmt.date(entry['salvo_em'])}).")
    else:
        st.toast("Nada para salvar: busque um ticker válido primeiro.")

with tabs[-2]:
    history_tab()

with tabs[-1]:
    glossary_ui.render(snap)

ui.disclaimer()
