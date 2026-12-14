"""Notícias e governança: manchetes recentes do yfinance (.news) para o ativo.

Objetivo: deixar riscos que não aparecem nos números (troca de CEO, investigações, regulação)
ao lado da análise. Cada manchete que cita o ativo é classificada por palavras-chave em
Liderança, Investigação / jurídico e Regulação. A classificação é um PROXY, e o feed traz só as
manchetes que o Yahoo fornece (em geral 10–30 das mais recentes).
"""
from __future__ import annotations

import streamlit as st

from analyses.base import Analysis
from core import ui
from core.data import Snapshot
from core.news import CATEGORIES, parse_items


def run(snap: Snapshot, peers: list[Snapshot]) -> dict:
    items = parse_items(snap.news, snap.symbol, snap.name)
    return {"as_of": snap.as_of(), "ticker": snap.symbol, "noticias": items}


def render(result: dict, key: str) -> None:
    ui.data_caption(result.get("as_of"))
    items = result.get("noticias", [])
    if not items:
        ui.na_note("o yfinance não retornou manchetes para este ativo.")
        return
    relevant = [i for i in items if i["relevante"]]
    flagged = [i for i in relevant if i["governanca"]]

    with ui.section("Sinais de governança", f"{key}_gov"):
        ui.kv_grid([("Manchetes sobre o ativo", str(len(relevant)))]
                   + [(cat, str(sum(1 for i in relevant if cat in i["governanca"]))) for cat in CATEGORIES])
        if flagged:
            ui.news_list(flagged)
        else:
            st.success("Nenhuma manchete recente sobre o ativo menciona liderança, investigações ou regulação.")

    others = [i for i in relevant if not i["governanca"]]
    unrelated = [i for i in items if not i["relevante"]]
    with ui.section("Demais manchetes", f"{key}_outras"):
        if others:
            ui.news_list(others)
        else:
            ui.na_note("nenhuma outra manchete sobre o ativo no feed.")
        if unrelated:
            with st.expander(f"Outras manchetes do feed que não citam o ativo ({len(unrelated)})"):
                ui.news_list(unrelated)
        st.caption("Classificação por palavras-chave (proxy): uma manchete marcada não significa que há um problema. "
                   "Leia a notícia e confirme em fontes oficiais (comunicados, SEC/CVM).")


ANALYSIS = Analysis(
    key="noticias",
    title="Notícias",
    description="Manchetes recentes do Yahoo, com destaque para liderança, investigações e regulação.",
    order=15,
    run=run,
    render=render,
)
