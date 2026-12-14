"""Aba Glossário: busca, termos por categoria e exemplos com os números do ticker atual."""
from __future__ import annotations

import html

import streamlit as st

from core import ai_context, fmt, glossary, ui

SEARCH_KEY = "gl_busca"


def _rates() -> dict:
    """CDI e Selic (Banco Central) e dólar (Yahoo) de hoje. Falhas viram N/D, sem derrubar a aba."""
    from analyses import charts, portfolio_cdi  # import tardio: só quando a aba é desenhada

    def safe(fn):
        try:
            return fn()
        except Exception:
            return None

    return glossary.rates_from(safe(lambda: portfolio_cdi.fetch_sgs_last(12)),
                               safe(lambda: portfolio_cdi.fetch_sgs_last(432, 1)),
                               safe(lambda: charts.fetch_usdbrl()[0]))


def _go_to(name: str) -> None:
    st.session_state[SEARCH_KEY] = name


def _md(text: str) -> str:
    return (text or "").replace("$", "\\$")  # no Markdown do Streamlit, "$...$" viraria fórmula


def _term(t: dict, values: dict, ticker: str | None, by_id: dict, key: str) -> None:
    st.markdown(f"<div class='gl-def'>{html.escape(t['definicao'])}</div>", unsafe_allow_html=True)
    st.markdown("<div class='gl-label'>Fórmula</div>"
                f"<div class='gl-formula'>{html.escape(t['formula'])}</div>", unsafe_allow_html=True)
    if t.get("exemplo"):
        st.markdown(f"<div class='gl-label'>Exemplo com {html.escape(ticker or 'o ativo atual')}</div>",
                    unsafe_allow_html=True)
        st.markdown(_md(glossary.fill(t["exemplo"], values)))
    else:
        st.markdown("<div class='gl-label'>Exemplo</div>", unsafe_allow_html=True)
        st.markdown(_md(t.get("exemplo_fixo", "")))
    st.markdown("<div class='gl-label'>Como interpretar</div>", unsafe_allow_html=True)
    st.markdown(_md(t["interpretar"]))
    st.markdown("<div class='gl-label'>Pegadinha</div>", unsafe_allow_html=True)
    st.markdown(f"<div class='gl-trap'>{html.escape(t['pegadinha'])}</div>", unsafe_allow_html=True)
    related = [by_id[r] for r in t.get("relacionados", []) if r in by_id]
    if related:
        st.markdown("<div class='gl-label'>Veja também</div>", unsafe_allow_html=True)
        with st.container(horizontal=True, gap="small"):
            for r in related:
                st.button(r["curto"], key=f"{key}_rel_{r['id']}", type="tertiary", on_click=_go_to,
                          args=(r["curto"],), help=r["definicao"])


def render(snap) -> None:
    data = glossary.load()
    problems = glossary.validate(data)
    if problems:  # erro de edição no glossario.json: mostra o que corrigir, sem quebrar o app
        st.warning("O glossario.json tem problemas: " + "; ".join(problems[:5]))

    focus = st.query_params.get("termo")
    if focus in data["por_id"] and not st.session_state.get("gl_foco_aplicado"):
        st.session_state[SEARCH_KEY] = data["por_id"][focus]["curto"]  # veio de um "saiba mais"
        st.session_state["gl_foco_aplicado"] = True

    st.caption("Termos financeiros explicados do zero, com exemplos usando os números do ativo escolhido no topo. "
               "Para mudar os textos, edite o arquivo glossario.json.")
    query = st.text_input("Buscar no glossário", key=SEARCH_KEY, label_visibility="collapsed",
                          placeholder="Buscar termo: P/L, margem, dívida, dólar, CDI…")
    terms = glossary.search(data, query)
    if not terms:
        ui.nd_note(f"nenhum termo encontrado para \"{query}\". Tente outra palavra.")
        return
    if query:
        st.caption(f"{len(terms)} termo(s) encontrado(s).")
        st.button("Limpar busca", key="gl_limpar", type="tertiary", on_click=_go_to, args=("",))

    values, ticker = {}, None
    if snap is not None:
        ticker = snap.symbol
        with st.spinner("Preparando os exemplos…"):
            values = glossary.live_values(snap, ai_context.collected(snap.symbol), _rates())
        st.caption(f"Exemplos com {ticker}: dados coletados em {fmt.date(snap.fetched_at.isoformat())}; CDI e Selic do "
                   "Banco Central; câmbio USDBRL=X do Yahoo. \"N/D\" = dado indisponível.")

    by_id = data["por_id"]
    open_all = len(terms) <= 2
    for cat in data["categorias"]:
        group = [t for t in terms if t["categoria"] == cat]
        if not group:
            continue
        with ui.section(f"{cat} ({len(group)})", f"gl_{cat}"):
            for t in group:
                with st.expander(t["nome"], expanded=open_all or t["id"] == focus and query == by_id[focus]["curto"]):
                    _term(t, values, ticker, by_id, f"gl_{t['id']}")
