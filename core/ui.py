"""Componentes visuais compartilhados. O estilo fica em style.css; as cores e o template Plotly, em core/theme.py."""
from __future__ import annotations

import datetime as dt
import html
import textwrap
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Callable

import pandas as pd
import streamlit as st

from core import fmt, glossary, theme
from core.theme import GRAY, GRAY_DARK, GRAY_LIGHT, GREEN, RED, SEP, SURFACE, TEXT  # noqa: F401 (reexportados)

STYLE_FILE = Path(__file__).resolve().parent.parent / "style.css"

HIGHLIGHT_CSS = f"background-color: {SEP}; font-weight: 700"

STATUS = {
    "red": ("red", "Alerta"),
    "yellow": ("yellow", "Atenção"),
    "green": ("green", "OK"),
    "na": ("na", "N/A"),
}
_MD_COLOR = {"red": ":red[●]", "yellow": "●", "green": ":green[●]", "na": ":gray[●]"}
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
          "novembro", "dezembro"]


@lru_cache(maxsize=1)
def _css() -> str:
    return STYLE_FILE.read_text(encoding="utf-8")


def inject_css() -> None:
    st.markdown(f"<style>{_css()}</style>", unsafe_allow_html=True)


def large_title(title: str, subtitle: str | None = None) -> None:
    sub = f"<div class='large-sub'>{html.escape(subtitle)}</div>" if subtitle else ""
    st.markdown(f"<div class='large-title'>{html.escape(title)}</div>{sub}", unsafe_allow_html=True)


def today_label(now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    return f"{now.day} de {MONTHS[now.month - 1]}"


# --- ajuda do glossário ("?") ------------------------------------------------------
def _term(label_or_id: str | None) -> dict | None:
    data = glossary.load()
    tid = label_or_id if label_or_id in data["por_id"] else glossary.term_for(label_or_id)
    return data["por_id"].get(tid) if tid else None


def glossary_link(term_id: str) -> str:
    """Abre a aba Glossário nesse termo, numa nova aba do navegador (a página atual fica como está)."""
    from urllib.parse import urlencode
    params = {"termo": term_id}
    if st.session_state.get("gl_ticker"):
        params["ticker"] = st.session_state["gl_ticker"]
    return "?" + urlencode(params)


def help_html(label_or_id: str | None) -> str:
    """Ícone "?" com a definição do glossário ao passar o mouse (ou tocar) e o link "saiba mais". "" sem termo."""
    t = _term(label_or_id)
    if not t:
        return ""
    return (f"<span class='gl-help' tabindex='0' role='button' aria-label='O que é {html.escape(t['curto'])}?'>?"
            f"<span class='gl-tip'><b>{html.escape(t['curto'])}:</b> {html.escape(t['definicao'])} "
            f"<a href='{html.escape(glossary_link(t['id']), quote=True)}' target='_blank' rel='noopener'>"
            "saiba mais</a></span></span>")


def help_md(label_or_id: str | None, extra: str = "") -> str | None:
    """Texto para o parâmetro `help` dos widgets do Streamlit (Markdown, com link)."""
    t = _term(label_or_id)
    if not t:
        return extra or None
    return f"{extra + ' ' if extra else ''}{t['definicao']} [Saiba mais]({glossary_link(t['id'])})"


# --- peças pequenas ---------------------------------------------------------------
def pill(change, large: bool = False) -> str:
    """Selo de variação: verde (alta), vermelho (queda) ou cinza (N/A ou zero)."""
    css = "pill" + (" lg" if large else "")
    if fmt.is_num(change) and change != 0:
        css += " up" if change > 0 else " down"
    return f"<span class='{css}'>{fmt.signed_pct(change, 2)}</span>"


def sparkline_svg(values: list[float] | None, baseline: float | None = None, width: int = 84,
                  height: int = 34) -> str:
    """Minigráfico em SVG: linha verde/vermelha conforme o último valor vs. a referência (tracejada)."""
    pts = [float(v) for v in (values or []) if fmt.is_num(v)]
    if len(pts) < 2:
        return f"<svg class='spark' viewBox='0 0 {width} {height}'></svg>"
    ref = float(baseline) if fmt.is_num(baseline) else pts[0]
    lo, hi = min(pts + [ref]), max(pts + [ref])
    span = (hi - lo) or 1.0
    pad = 2

    def y(v: float) -> float:
        return round(pad + (hi - v) / span * (height - 2 * pad), 2)

    step = width / (len(pts) - 1)
    line = " ".join(f"{round(i * step, 2)},{y(v)}" for i, v in enumerate(pts))
    color = GREEN if pts[-1] >= ref else RED
    return (f"<svg class='spark' viewBox='0 0 {width} {height}' preserveAspectRatio='none'>"
            f"<line x1='0' x2='{width}' y1='{y(ref)}' y2='{y(ref)}' stroke='{GRAY_DARK}' stroke-width='1' "
            f"stroke-dasharray='2 3'/>"
            f"<polyline points='{line}' fill='none' stroke='{color}' stroke-width='1.6' stroke-linejoin='round' "
            f"stroke-linecap='round' vector-effect='non-scaling-stroke'/></svg>")


def status_dot(status: str) -> str:
    """HTML: ponto colorido + rótulo (para st.markdown com unsafe_allow_html)."""
    css, label = STATUS.get(status, STATUS["na"])
    return f"<span class='dot {css}'></span>{label}"


def status_label(status: str) -> str:
    """Markdown do Streamlit (vale também em rótulos de expansores): ponto colorido + rótulo."""
    _, label = STATUS.get(status, STATUS["na"])
    return f"{_MD_COLOR.get(status, _MD_COLOR['na'])} {label}"


def status_text(status: str) -> str:
    """Só o rótulo (para tabelas)."""
    return STATUS.get(status, STATUS["na"])[1]


# --- blocos -----------------------------------------------------------------------
def quote_list(quotes: list[dict], foot: str | None = None) -> None:
    """Lista de cotações: ticker e nome à esquerda, minigráfico no meio, preço e selo à direita.

    quotes = [{simbolo, nome, valor, variacao, serie, anterior}]
    """
    rows = []
    for q in quotes:
        rows.append(
            "<div class='list-row'>"
            f"<div class='list-l'><div class='list-sym'>{html.escape(str(q['simbolo']).lstrip('^'))}</div>"
            f"<div class='list-name'>{html.escape(q.get('nome') or '')}</div></div>"
            f"{sparkline_svg(q.get('serie'), q.get('anterior'))}"
            f"<div class='list-r'><div class='list-px'>{fmt.number(q.get('valor'))}</div>{pill(q.get('variacao'))}</div>"
            "</div>")
    foot_html = f"<div class='list-foot'>{html.escape(foot)}</div>" if foot else ""
    st.markdown(f"<div class='list'>{''.join(rows)}</div>{foot_html}", unsafe_allow_html=True)


def market_list(quotes: list[dict], fetched_at: str | None) -> None:
    quote_list(quotes, f"Índices: variação do dia · atualizado em {fmt.date(fetched_at)}" if fetched_at else None)


def quote_header(symbol: str, name: str, price, currency: str, change, meta: str) -> None:
    st.markdown(
        "<div class='quote-head'>"
        f"<div class='qh-top'><span class='qh-sym'>{html.escape(symbol)}</span>"
        f"<span class='qh-name'>{html.escape(name)}</span></div>"
        f"<div class='qh-price'><span class='qh-val'>{fmt.number(price)}</span>"
        f"<span class='qh-ccy'>{html.escape(currency)}</span>{pill(change, large=True)}</div>"
        f"<div class='qh-meta'>{html.escape(meta)}</div></div>", unsafe_allow_html=True)


def kv_grid(items: list[tuple], dense: bool = False) -> None:
    """Grade chave/valor em duas colunas (rótulo cinza, valor branco); no celular vira uma coluna,
    exceto com dense=True (valores curtos, como os dados do dia no cabeçalho).

    Cada item é (rótulo, valor) ou (rótulo, valor, variação); a variação aparece em verde/vermelho ao lado.
    """
    cells = []
    for item in items:
        label, value = item[0], item[1]
        change = item[2] if len(item) > 2 else None
        extra = ""
        if fmt.is_num(change):
            css = "up-text" if change > 0 else "down-text" if change < 0 else "gray"
            extra = f" <span class='{css}'>{fmt.signed_pct(change)}</span>"
        cells.append(f"<div class='kv-item'><span class='kv-k'>{html.escape(label)}{help_html(label)}</span>"
                     f"<span class='kv-v'>{html.escape(value)}{extra}</span></div>")
    st.markdown(f"<div class='kv{' dense' if dense else ''}'>{''.join(cells)}</div>", unsafe_allow_html=True)


def clamp_text(text: str, more: str = "Mais") -> None:
    """Texto longo mostrando só 3 linhas; "Mais" expande (sem JavaScript)."""
    st.markdown(f"<details class='clamp'><summary><span class='clamp-text'>{html.escape(text)}</span>"
                f"<span class='clamp-more'>{html.escape(more)}</span></summary></details>", unsafe_allow_html=True)


def news_list(items: list[dict]) -> None:
    """Lista de notícias: fonte em versalete cinza, manchete em negrito, resumo e "há 1 dia"."""
    rows = []
    for item in items:
        title = html.escape(item.get("titulo") or fmt.NA)
        if str(item.get("url") or "").startswith(("https://", "http://")):  # só links web
            title = f"<a href='{html.escape(item['url'], quote=True)}' target='_blank' rel='noopener'>{title}</a>"
        tags = " · ".join(f"{html.escape(cat)}: {html.escape(', '.join(terms))}"
                          for cat, terms in (item.get("governanca") or {}).items())
        summary = (f"<div class='news-sum'>{html.escape(item['resumo'])}</div>" if item.get("resumo") else "")
        meta = html.escape(fmt.ago(item.get("data"))) + (f" · <span class='news-tag'>{tags}</span>" if tags else "")
        rows.append(f"<div class='news-item'><div class='news-src'>{html.escape(item.get('fonte') or fmt.NA)}</div>"
                    f"<div class='news-title'>{title}</div>{summary}<div class='news-time'>{meta}</div></div>")
    st.markdown(f"<div class='news-list'>{''.join(rows)}</div>", unsafe_allow_html=True)


@contextmanager
def section(title: str | None, key: str, tone: str = "light"):  # noqa: ARG001 (tone mantido por compatibilidade)
    """Bloco de conteúdo com título; separado do anterior por uma linha fina."""
    with st.container(key=f"sec-{key}"):
        if title:
            st.markdown(f"<div class='section-title'>{html.escape(title)}{help_html(title)}</div>",
                        unsafe_allow_html=True)
        yield


def card(key: str):
    """Bloco plano com linha fina embaixo (usar com `with`)."""
    return st.container(key=f"card-{key}")


def chart(fig, key: str, dark: bool = False) -> None:  # noqa: ARG001 (dark mantido por compatibilidade)
    """Aplica o template do app e desenha o gráfico."""
    fig.update_layout(template=theme.TEMPLATE, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family=theme.FONT, color=GRAY))
    fig.update_xaxes(showgrid=False, zeroline=False, showline=False, automargin=True)
    fig.update_yaxes(gridcolor=SURFACE, zeroline=False, showline=False, automargin=True)
    st.plotly_chart(fig, width="stretch", key=key, theme=None, config={"displayModeBar": False})


def nd_chart(reason: str, key: str, height: int = 300) -> None:
    """Área de gráfico vazia com "N/D" e o motivo; nunca um gráfico com dados inventados."""
    import plotly.graph_objects as go

    fig = go.Figure()
    fig.add_annotation(text="<b>N/D</b>", x=0.5, y=0.58, xref="paper", yref="paper", showarrow=False,
                       font=dict(size=36, color=GRAY_DARK))
    wrapped = "<br>".join(textwrap.wrap(html.escape(reason), 58))
    fig.add_annotation(text=wrapped, x=0.5, y=0.36, xref="paper", yref="paper", showarrow=False,
                       font=dict(size=13, color=GRAY))
    fig.update_layout(height=height, margin=dict(t=10, b=10, l=10, r=10), xaxis=dict(visible=False),
                      yaxis=dict(visible=False))
    chart(fig, key)


def data_caption(as_of: dict | None, extra: str = "") -> None:
    as_of = as_of or {}
    text = (f"Dados coletados em {fmt.date(as_of.get('coletado_em'))} · "
            f"cotação de {fmt.date(as_of.get('preco_em'))} · fonte: Yahoo Finance (yfinance)")
    st.caption(text + (f" · {extra}" if extra else ""))
    if as_of.get("alerta_preco"):
        price_alert(as_of["alerta_preco"])


def price_alert(message: str) -> None:
    st.markdown(f"<div class='price-alert'><span class='dot red'></span>{html.escape(message)}</div>",
                unsafe_allow_html=True)


def na_note(text: str) -> None:
    st.markdown(f"<div class='na-note'>N/A: {html.escape(text)}</div>", unsafe_allow_html=True)


def nd_note(text: str) -> None:
    st.markdown(f"<div class='na-note'>{fmt.ND}: {html.escape(text)}</div>", unsafe_allow_html=True)


def _sign_color(value) -> str:
    if not fmt.is_num(value) or value == 0:
        return ""
    return f"color: {GREEN if value > 0 else RED}; font-weight: 600"


STATUS_CELL = {"red": f"color: {RED}; font-weight: 700", "green": f"color: {GREEN}; font-weight: 700",
               "yellow": f"color: {TEXT}; font-weight: 700", "na": f"color: {GRAY}"}


def table(rows: list[dict], columns: list[tuple[str, str, Callable | None]],
          highlight: Callable[[dict], bool] | None = None, key: str | None = None,
          signed: list[str] | None = None, status: list[str] | None = None, na: str = fmt.NA) -> None:
    """Tabela ordenável: valores numéricos ficam intactos (ordenação correta), a exibição é formatada.

    columns = [(chave_no_dict, rótulo, formatador ou None)]; `signed` = chaves pintadas de verde (>0) ou
    vermelho (<0); `status` = chaves com códigos de status (red/yellow/green/na), pintados conforme o código
    (use status_text como formatador).
    """
    if not rows:
        na_note("sem dados para exibir.")
        return
    raw = pd.DataFrame([{label: r.get(k) for k, label, _ in columns} for r in rows])

    def missing(v) -> bool:
        return v is None or (isinstance(v, float) and v != v)  # None ou NaN

    def shown(f, v) -> str:
        text = fmt.NA if missing(v) else f(v)
        return na if text == fmt.NA else text

    # Colunas sem lacunas ficam numéricas (ordenação correta) e o Styler formata a exibição. A grade do
    # Streamlit ignora o texto de "valor ausente" do Styler (mostraria "None"), então colunas com lacunas e
    # colunas de texto recebem o texto já formatado.
    df = raw.copy()
    formatters, as_text = {}, []
    for _, label, f in columns:
        if f is None:
            df[label] = [na if missing(v) else v for v in raw[label]]
        elif any(missing(v) for v in raw[label]):
            df[label] = [shown(f, v) for v in raw[label]]
            as_text.append(label)
        else:
            formatters[label] = (lambda v, f=f: shown(f, v))
    styler = df.style.format(formatters)
    if as_text:
        styler = styler.set_properties(subset=as_text, **{"text-align": "right"})
    if highlight:
        flags = [highlight(r) for r in rows]
        styler = styler.apply(lambda row: [HIGHLIGHT_CSS if flags[row.name] else "" for _ in row], axis=1)
    # cores calculadas sobre os valores originais (antes de virarem texto)
    if signed:
        labels = [label for k, label, _ in columns if k in signed]
        styler = styler.apply(lambda col: [_sign_color(v) for v in raw[col.name]], subset=labels)
    if status:
        labels = [label for k, label, _ in columns if k in status]
        styler = styler.apply(lambda col: [STATUS_CELL.get(v, "") for v in raw[col.name]], subset=labels)
    # "?" do glossário: definição no cabeçalho da coluna (texto simples) + links "saiba mais" embaixo da tabela
    terms = {label: _term(label) for _, label, _ in columns}
    config = {label: st.column_config.Column(help=t["definicao"]) for label, t in terms.items() if t}
    st.dataframe(styler, hide_index=True, width="stretch", key=key, column_config=config or None)
    unique = list({t["id"]: t for t in terms.values() if t}.values())
    if unique:
        links = " · ".join(f"<a href='{html.escape(glossary_link(t['id']), quote=True)}' target='_blank' "
                           f"rel='noopener'>{html.escape(t['curto'])}</a>" for t in unique)
        st.markdown(f"<div class='gl-terms'>Termos desta tabela: {links}</div>", unsafe_allow_html=True)


def disclaimer() -> None:
    st.markdown(
        "<div class='disclaimer'>Material de estudo gerado a partir de dados públicos do Yahoo Finance. "
        "Não é recomendação de investimento. Os dados podem conter atrasos ou erros; confira sempre "
        "nas fontes oficiais (RI da empresa, SEC/CVM).</div>",
        unsafe_allow_html=True,
    )
