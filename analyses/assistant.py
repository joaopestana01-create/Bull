"""Assistente IA: chat com o Claude sobre o ativo atual, usando os dados que as outras abas calcularam.

Cada pergunta vai junto com um retrato compacto dos dados do app (valuation, red flags, sinais,
manchetes, negócio). A IA é instruída a usar só esses dados e a nunca dar ordem de compra/venda.
A conversa fica só na sessão do navegador (não vai para o dados.json).
"""
from __future__ import annotations

import streamlit as st

from analyses.base import Analysis
from core import ai, ai_context, ai_ui, ui
from core.data import Snapshot

STARTERS = [
    "O que esses números dizem sobre a empresa, em resumo?",
    "Quais são os maiores riscos que aparecem nos dados?",
    "Ela está cara ou barata em relação aos pares? Por quê?",
    "Explique os sinais desfavoráveis em linguagem simples.",
]
_CHAT_KEY = "ia_chat"
USER_AVATAR, AI_AVATAR = ":material/person:", ":material/auto_awesome:"


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    return {"as_of": snap.as_of(), "ticker": snap.symbol}


def _chat(ticker: str) -> list[dict]:
    return st.session_state.setdefault(_CHAT_KEY, {}).setdefault(ticker, [])


def _show(message: dict) -> None:
    with st.chat_message(message["role"], avatar=USER_AVATAR if message["role"] == "user" else AI_AVATAR):
        st.markdown(ai_ui.md_safe(message["content"]))
        if message.get("uso_linha"):
            st.caption(message["uso_linha"])


def _ask(ticker: str, question: str, context: str) -> None:
    history = _chat(ticker)
    history.append({"role": "user", "content": question})
    _show(history[-1])
    with st.chat_message("assistant", avatar=AI_AVATAR):
        out = ai_ui.run_stream(context, [{"role": m["role"], "content": m["content"]} for m in history])
        if out.get("erro") or not out.get("texto"):
            history.pop()  # pergunta sem resposta não fica na conversa (a API exige alternância usuário/IA)
            return
        line = ai_ui.usage_line(out)
        st.caption(line)
    history.append({"role": "assistant", "content": out["texto"], "uso_linha": line})


def render(result: dict, key: str) -> None:
    if key.startswith("hist_"):
        st.info("As conversas com a IA não são salvas no histórico; abra a aba ao vivo para conversar.")
        return
    ticker = result["ticker"]
    ui.data_caption(result.get("as_of"))
    st.caption(f"Respostas do Claude ({ai.MODEL}) baseadas só nos dados do app. Não é recomendação de "
               "investimento: a IA mostra argumentos dos dois lados e a decisão é sua.")
    if not ai.api_key():
        ai_ui.setup_box()
        return

    context = ai_context.build(ai_context.collected(ticker), ticker)
    with st.expander("O que a IA está vendo (dados enviados junto com cada pergunta)"):
        st.code(context, language=None, wrap_lines=True)

    with ui.section(None, f"{key}_chat"):
        history = _chat(ticker)
        for message in history:
            _show(message)
        picked = None
        if not history:
            st.markdown("##### Sugestões para começar")
            cols = st.columns(2)
            for i, text in enumerate(STARTERS):
                if cols[i % 2].button(text, key=f"{key}_sug{i}_{ticker}", width="stretch"):
                    picked = text
        question = st.chat_input(f"Pergunte sobre {ticker}…", key=f"{key}_input_{ticker}") or picked
        if question:
            _ask(ticker, question.strip(), context)

    c1, c2 = st.columns([1, 3], vertical_alignment="center")
    if c1.button("Limpar conversa", key=f"{key}_limpar_{ticker}", disabled=not _chat(ticker)):
        _chat(ticker).clear()
        st.rerun()
    with c2:
        ai_ui.total_caption()


ANALYSIS = Analysis(
    key="assistente",
    title="Assistente IA",
    description="Converse com o Claude sobre o ativo. Ele usa os dados das outras abas e não dá ordens de compra/venda.",
    order=45,
    run=run,
    render=render,
)
