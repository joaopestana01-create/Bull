"""Paleta e template Plotly únicos do app (fundo preto, verde/vermelho para alta/queda)."""
from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio

BG = "#000000"
SURFACE = "#1C1C1E"
SEP = "#2C2C2E"
TEXT = "#FFFFFF"
GRAY = "#8E8E93"
GRAY_LIGHT = "#C7C7CC"   # segunda série de um gráfico
GRAY_DARK = "#48484A"    # terceira série / referência
GREEN = "#30D158"
RED = "#FF453A"
BLUE = "#0A84FF"         # só links e aba ativa
FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'

SERIES = [TEXT, GRAY_LIGHT, GRAY, GRAY_DARK]

TEMPLATE_NAME = "acoes"
TEMPLATE = go.layout.Template(layout=dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(family=FONT, color=GRAY, size=13),
    title=dict(font=dict(family=FONT, size=17, color=TEXT), x=0, xanchor="left"),
    colorway=SERIES,
    xaxis=dict(showgrid=False, zeroline=False, showline=False, ticks="", color=GRAY, automargin=True),
    yaxis=dict(showgrid=True, gridcolor=SURFACE, gridwidth=1, zeroline=False, showline=False, ticks="",
               color=GRAY, automargin=True),
    legend=dict(orientation="h", bgcolor="rgba(0,0,0,0)", font=dict(color=GRAY), x=0, xanchor="left"),
    hoverlabel=dict(bgcolor=SURFACE, bordercolor=SEP, font=dict(family=FONT, color=TEXT)),
    coloraxis=dict(colorbar=dict(outlinewidth=0, tickfont=dict(color=GRAY))),
    margin=dict(t=20, b=10, l=10, r=10),
    separators=",.",  # decimais com vírgula e milhar com ponto, como no resto do app
))
pio.templates[TEMPLATE_NAME] = TEMPLATE
pio.templates.default = TEMPLATE_NAME
